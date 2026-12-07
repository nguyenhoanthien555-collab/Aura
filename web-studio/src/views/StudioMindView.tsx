import { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react';
import {
  Activity,
  AppWindow,
  Check,
  Copy,
  Cpu,
  MessageSquare,
  Music2,
  PauseCircle,
  Play,
  PlayCircle,
  Send,
  Sparkles,
  Square,
  Volume2,
  X,
  Zap,
} from 'lucide-react';
import { yunaApi } from '../api/client';
import { Yuna2DAvatar } from '../components/Yuna2DAvatar';
import { DEMO_LIP_SYNC_TEXT, buildSpeechCadenceFrames } from '../utils/lipSync';
import type {
  AcpStatusResponse,
  AffectState,
  ImpulsePriority,
  InnerMindEvent,
  LocalLlmStatusResponse,
  MindSnapshotPayload,
  OsuStatusResponse,
  StageWindowStatus,
} from '../types/yuna';

const YunaCompanionAura = lazy(() =>
  import('../components/YunaCompanionAura').then((m) => ({ default: m.YunaCompanionAura }))
);

interface StudioMindViewProps {
  snapshot: MindSnapshotPayload | null;
  events: InnerMindEvent[];
  token: string;
  onTickSuccess: (next: MindSnapshotPayload, ev?: InnerMindEvent) => void;
  onOpenChat: () => void;
  onOpenOsuDeck: () => void;
}

const DEFAULT_AFFECT: AffectState = {
  pad: { pleasure: 0, arousal: 0, dominance: 0 },
  drives: { boredom: 0.1, curiosity: 0.35, social_energy: 0.75, playfulness: 0.3 },
};

function formatTime(ms: number): string {
  try {
    return new Date(ms).toLocaleTimeString([], {
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    });
  } catch {
    return String(ms);
  }
}

function formatSigned(val: number): string {
  const clamped = Math.max(-1, Math.min(1, val));
  return `${clamped >= 0 ? '+' : ''}${clamped.toFixed(2)}`;
}

function truncateSessionId(sessionId: string | null): string {
  if (!sessionId) return 'no session';
  if (sessionId.length <= 14) return sessionId;
  return `${sessionId.slice(0, 8)}…${sessionId.slice(-4)}`;
}

function formatLocalLlmBadge(status: LocalLlmStatusResponse | null): {
  label: string;
  tone: '' | 'mint' | 'amber' | 'sky' | 'danger';
} {
  if (!status) {
    return { label: 'Unavailable', tone: '' };
  }
  const normalized = status.state.trim().toLowerCase();
  if (normalized === 'unloaded') {
    return { label: 'Unloaded · 0 MB VRAM', tone: 'sky' };
  }
  const prettyState =
    normalized.length > 0
      ? normalized.charAt(0).toUpperCase() + normalized.slice(1)
      : 'Active';
  const vramText = status.free_vram_mb !== null ? ` · ${status.free_vram_mb} MB VRAM` : '';
  const tone =
    normalized === 'ready'
      ? 'mint'
      : normalized === 'error'
        ? 'danger'
        : 'amber';
  return { label: `${prettyState}${vramText}`, tone };
}

function BipolarGauge({
  label,
  value,
  positiveColor,
  negativeColor,
}: {
  label: string;
  value: number;
  positiveColor: string;
  negativeColor: string;
}) {
  const clamped = Math.max(-1, Math.min(1, value));
  const pct = Math.abs(clamped) * 50;
  const left = clamped >= 0 ? 50 : 50 - pct;
  const color = clamped >= 0 ? positiveColor : negativeColor;

  return (
    <div className="gauge-row">
      <span className="gauge-name">{label}</span>
      <div className="gauge-track" aria-label={`${label}: ${clamped.toFixed(2)}`}>
        <div className="gauge-center-tick" />
        <div
          className="gauge-fill-bipolar"
          style={{
            left: `${left}%`,
            width: `${pct}%`,
            background: color,
          }}
        />
      </div>
      <span className="gauge-val">{formatSigned(clamped)}</span>
    </div>
  );
}

function UnitGauge({
  label,
  value,
  color,
}: {
  label: string;
  value: number;
  color: string;
}) {
  const clamped = Math.max(0, Math.min(1, value));
  return (
    <div className="gauge-row">
      <span className="gauge-name">{label}</span>
      <div className="gauge-track" aria-label={`${label}: ${Math.round(clamped * 100)}%`}>
        <div
          className="gauge-fill-unit"
          style={{
            width: `${(clamped * 100).toFixed(1)}%`,
            background: color,
          }}
        />
      </div>
      <span className="gauge-val">{Math.round(clamped * 100)}%</span>
    </div>
  );
}

export function StudioMindView({
  snapshot,
  events,
  token,
  onTickSuccess,
  onOpenChat,
  onOpenOsuDeck,
}: StudioMindViewProps) {
  const [impulseSummary, setImpulseSummary] = useState('');
  const [impulsePriority, setImpulsePriority] = useState<ImpulsePriority>('normal');
  const [screenDelta, setScreenDelta] = useState(0.25);
  const [contextNote, setContextNote] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [tickError, setTickError] = useState<string | null>(null);
  const [tickComposerOpen, setTickComposerOpen] = useState(false);
  const [stageMode, setStageMode] = useState<'2d' | '3d'>('2d');
  const [stageBg, setStageBg] = useState<'transparent' | 'chroma-green' | 'chroma-magenta'>(
    'transparent',
  );
  const [stageCamera, setStageCamera] = useState<'portrait' | 'full'>('portrait');
  const [stageFps, setStageFps] = useState<'30' | '60'>('30');
  const [stageAlwaysOnTop, setStageAlwaysOnTop] = useState(false);
  const [stageStatus, setStageStatus] = useState<StageWindowStatus | null>(null);
  const [stageBusy, setStageBusy] = useState(false);
  const [stageError, setStageError] = useState<string | null>(null);
  const [previewPaused, setPreviewPaused] = useState(false);
  const [copiedStageUrl, setCopiedStageUrl] = useState(false);
  const [acpStatus, setAcpStatus] = useState<AcpStatusResponse | null>(null);
  const [localLlmStatus, setLocalLlmStatus] = useState<LocalLlmStatusResponse | null>(null);
  const [osuStatus, setOsuStatus] = useState<OsuStatusResponse | null>(null);
  const [osuQuickBusy, setOsuQuickBusy] = useState(false);
  const [bargingIn, setBargingIn] = useState(false);
  const [bargeInNote, setBargeInNote] = useState<string | null>(null);
  const bargeInTimerRef = useRef<number | null>(null);

  const loadHybridTelemetry = useCallback(async (): Promise<void> => {
    const [acpResult, localResult, stageResult, osuResult] = await Promise.allSettled([
      yunaApi.getAcpStatus(token),
      yunaApi.getLocalLlmStatus(token),
      yunaApi.getStageStatus(token),
      yunaApi.getOsuStatus(token),
    ]);
    setAcpStatus(acpResult.status === 'fulfilled' ? acpResult.value : null);
    setLocalLlmStatus(localResult.status === 'fulfilled' ? localResult.value : null);
    if (stageResult.status === 'fulfilled') {
      setStageStatus(stageResult.value);
    }
    if (osuResult.status === 'fulfilled') {
      setOsuStatus(osuResult.value);
    }
  }, [token]);

  useEffect(() => {
    let active = true;
    const poll = async () => {
      const [acpResult, localResult, stageResult, osuResult] = await Promise.allSettled([
        yunaApi.getAcpStatus(token),
        yunaApi.getLocalLlmStatus(token),
        yunaApi.getStageStatus(token),
        yunaApi.getOsuStatus(token),
      ]);
      if (!active) return;
      setAcpStatus(acpResult.status === 'fulfilled' ? acpResult.value : null);
      setLocalLlmStatus(localResult.status === 'fulfilled' ? localResult.value : null);
      if (stageResult.status === 'fulfilled') {
        setStageStatus(stageResult.value);
      }
      if (osuResult.status === 'fulfilled') {
        setOsuStatus(osuResult.value);
      }
    };
    void poll();
    const timer = window.setInterval(() => {
      void poll();
    }, 10000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [token]);

  const handleQuickActivateOsu = async () => {
    setOsuQuickBusy(true);
    try {
      if (osuStatus?.game_mode_active) {
        await yunaApi.stopOsuSession(token);
      } else {
        await yunaApi.activateOsuMode(
          {
            active: true,
            mode: 'headless',
            viewer_requests_enabled: true,
            auto_pick_enabled: true,
          },
          token,
        );
      }
      await loadHybridTelemetry();
    } finally {
      setOsuQuickBusy(false);
    }
  };

  useEffect(() => {
    return () => {
      if (bargeInTimerRef.current !== null) {
        window.clearTimeout(bargeInTimerRef.current);
      }
    };
  }, []);

  const origin =
    typeof window !== 'undefined' && window.location?.origin
      ? window.location.origin
      : 'http://127.0.0.1:8012';
  const stageUrl = `${origin}/studio?output=${stageBg}&mode=${stageMode}&camera=${stageCamera}&fps=${stageFps}${
    token.trim() ? `&token=${encodeURIComponent(token.trim())}` : ''
  }`;

  const handleCopyStageUrl = async () => {
    try {
      await navigator.clipboard.writeText(stageUrl);
      setCopiedStageUrl(true);
      window.setTimeout(() => setCopiedStageUrl(false), 1800);
    } catch {
      setCopiedStageUrl(false);
    }
  };

  const handleLaunchStageWindow = async () => {
    setStageBusy(true);
    setStageError(null);
    try {
      const next = await yunaApi.launchStageWindow(
        {
          mode: stageMode,
          bg: stageBg,
          camera: stageCamera,
          fps: Number(stageFps) === 60 ? 60 : 30,
          width: 540,
          height: 810,
          always_on_top: stageAlwaysOnTop,
        },
        token,
      );
      setStageStatus(next);
    } catch (err) {
      setStageError(err instanceof Error ? err.message : 'Không mở được cửa sổ Yuna riêng');
    } finally {
      setStageBusy(false);
    }
  };

  const handleCloseStageWindow = async () => {
    setStageBusy(true);
    setStageError(null);
    try {
      const next = await yunaApi.closeStageWindow(token);
      setStageStatus(next);
    } catch (err) {
      setStageError(err instanceof Error ? err.message : 'Không đóng được cửa sổ Yuna');
    } finally {
      setStageBusy(false);
    }
  };

  const handleTestLipSync = async () => {
    const frames = buildSpeechCadenceFrames(DEMO_LIP_SYNC_TEXT, 20);
    if (frames.length === 0) return;
    // Always animate local preview immediately, and broadcast over SSE to TikTok stage.
    window.postMessage({ type: 'yuna_lip_sync', frames, frameMs: 20, source: 'studio_test' }, '*');
    try {
      await yunaApi.pushLipSync({ frames, frame_ms: 20, source: 'studio_test' }, token);
    } catch {
      // Offline / unauthenticated preview still animates locally.
    }
  };

  const handleVoiceBargeIn = async () => {
    setBargingIn(true);
    if (bargeInTimerRef.current !== null) {
      window.clearTimeout(bargeInTimerRef.current);
    }
    try {
      const resp = await yunaApi.triggerVoiceBargeIn(token);
      setBargeInNote(
        resp.cancelled_acp
          ? `Interrupted · ACP turn cancelled (gen #${resp.generation})`
          : `Voice stopped · ${resp.voice_state} (gen #${resp.generation})`,
      );
      void loadHybridTelemetry();
    } catch {
      setBargeInNote('Barge-in endpoint unavailable');
    } finally {
      setBargingIn(false);
      bargeInTimerRef.current = window.setTimeout(() => {
        setBargeInNote(null);
      }, 2600);
    }
  };

  const localLlmBadge = formatLocalLlmBadge(localLlmStatus);
  const acpConnected = acpStatus?.connected ?? false;

  const affect = snapshot?.affect ?? DEFAULT_AFFECT;
  const mood = snapshot?.mood ?? 'neutral';
  const killActive = snapshot?.kill_switch.active ?? false;

  const handleSubmitTick = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setTickError(null);
    try {
      const resp = await yunaApi.triggerMindTick(
        {
          ...(impulseSummary.trim() ? { impulse_summary: impulseSummary.trim() } : {}),
          impulse_priority: impulsePriority,
          screen_delta: screenDelta,
          ...(contextNote.trim() ? { recent_context_note: contextNote.trim() } : {}),
        },
        token,
      );
      onTickSuccess(resp.state, resp.state.last_event ?? undefined);
      setImpulseSummary('');
      setContextNote('');
    } catch (err) {
      setTickError(err instanceof Error ? err.message : 'Mind tick failed');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="mind-layout">
      {/* Top 3-Step Streamer Launch Bar */}
      <div className="launch-stepper" aria-label="Quy trình lên sóng nhanh">
        <div className="launch-step-card">
          <div className="launch-step-meta">
            <span className="kicker">BƯỚC 1 · TIKTOK STAGE</span>
            <span className="launch-step-title">Cửa sổ Yuna (No-BG)</span>
            <span className="launch-step-sub">
              {stageStatus?.running ? 'Đang mở · Sẵn sàng Window Capture' : 'Chưa mở · Bấm để share lên TikTok'}
            </span>
          </div>
          <button
            type="button"
            className="btn-primary stage-launch-btn"
            onClick={() => void handleLaunchStageWindow()}
            disabled={stageBusy}
          >
            <AppWindow size={14} />
            {stageStatus?.running ? 'Cập Nhật' : 'Mở Cửa Sổ'}
          </button>
        </div>

        <div className="launch-step-card">
          <div className="launch-step-meta">
            <span className="kicker">BƯỚC 2 · VIEWER REQUEST &amp; SEARCH</span>
            <span className="launch-step-title">Chọn &amp; Tìm Bài osu!</span>
            <span className="launch-step-sub">
              {osuStatus
                ? `${osuStatus.queue_pending} bài đang chờ · ${osuStatus.library_count} bài thư viện`
                : 'Hỗ trợ !req từ chat & tự tìm bài'}
            </span>
          </div>
          <button
            type="button"
            className="btn-secondary"
            style={{ padding: '7px 12px', fontSize: 12 }}
            onClick={onOpenOsuDeck}
          >
            <Music2 size={14} />
            Mở Chọn Bài
          </button>
        </div>

        <div className="launch-step-card">
          <div className="launch-step-meta">
            <span className="kicker">BƯỚC 3 · OSU! GAME ENGINE</span>
            <span className="launch-step-title">Chế Độ Chơi Game</span>
            <span className="launch-step-sub">
              {osuStatus?.game_mode_active
                ? `Đang bật (${osuStatus.play_mode === 'live' ? 'LIVE' : 'HEADLESS SAFE'})`
                : osuStatus?.osu_install_detected
                  ? 'osu!lazer Ready · Đang tắt input'
                  : 'Sẵn sàng Headless Test'}
            </span>
          </div>
          <button
            type="button"
            className={osuStatus?.game_mode_active ? 'icon-btn barge-in-btn' : 'btn-primary stage-launch-btn'}
            onClick={() => void handleQuickActivateOsu()}
            disabled={osuQuickBusy}
          >
            <Play size={13} />
            {osuStatus?.game_mode_active ? 'Tắt Game' : 'Kích Hoạt'}
          </button>
        </div>
      </div>

      {/* Left Visual Anchor: Companion Aura + PAD & 4-Drive Telemetry */}
      <section className="panel" aria-label="Yuna Companion Aura and Affect">
        <div className="companion-stage">
          <div className="companion-meta-row">
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span className="kicker">INNER PRESENCE</span>
              <span className={`tag ${killActive ? 'danger' : 'violet'}`}>
                <Sparkles size={11} />
                {killActive ? 'SUSPENDED' : mood.toUpperCase()}
              </span>
            </div>
            <button
              type="button"
              className="icon-btn"
              onClick={onOpenChat}
              title="Open Yuna Chat Drawer"
            >
              <MessageSquare size={14} />
              Chat
            </button>
          </div>

          <div className="companion-canvas-wrap">
            {stageMode === '2d' && !previewPaused ? (
              <div
                style={{
                  width: '100%',
                  maxWidth: 340,
                  height: 242,
                  margin: '0 auto',
                  borderRadius: 12,
                  overflow: 'hidden',
                  background:
                    'radial-gradient(circle at 50% 42%, rgba(183,158,235,0.18) 0%, rgba(30,27,41,0.08) 64%, transparent 100%)',
                }}
              >
                <Yuna2DAvatar
                  mood={mood}
                  pleasure={affect.pad.pleasure}
                  arousal={affect.pad.arousal}
                  killActive={killActive}
                  latestSpoken={
                    events[0]?.outcome.status === 'thought_applied'
                      ? events[0].outcome.spoken_text
                      : null
                  }
                  targetFps={30}
                  cameraMode="portrait"
                  compact
                />
              </div>
            ) : (
              <Suspense fallback={null}>
                <YunaCompanionAura
                  affect={affect}
                  mood={mood}
                  killActive={killActive}
                  inFocusMode={snapshot?.in_focus_mode ?? false}
                  inVoiceCall={snapshot?.in_voice_call ?? false}
                  previewPaused={previewPaused}
                />
              </Suspense>
            )}
          </div>

          <div className="companion-flags">
            <div className="flag-cell">
              <span className="flag-label">Ticks</span>
              <span className="flag-val">{snapshot?.tick_count ?? 0}</span>
            </div>
            <div className="flag-cell">
              <span className="flag-label">Impulses</span>
              <span className="flag-val">{snapshot?.pending_impulses ?? 0}</span>
            </div>
            <div className="flag-cell">
              <span className="flag-label">Focus</span>
              <span className="flag-val">{snapshot?.in_focus_mode ? 'ACTIVE' : 'OPEN'}</span>
            </div>
            <div className="flag-cell">
              <span className="flag-label">Voice</span>
              <span className="flag-val">{snapshot?.in_voice_call ? 'CALLING' : 'IDLE'}</span>
            </div>
          </div>
        </div>

        <div className="gauges-section">
          <div>
            <div className="gauge-group-title">PAD Affect Vector (-1.0 to +1.0)</div>
            <BipolarGauge
              label="Pleasure"
              value={affect.pad.pleasure}
              positiveColor="#D99BBE"
              negativeColor="#EC6F88"
            />
            <BipolarGauge
              label="Arousal"
              value={affect.pad.arousal}
              positiveColor="#B79EEB"
              negativeColor="#8AB3DA"
            />
            <BipolarGauge
              label="Dominance"
              value={affect.pad.dominance}
              positiveColor="#7AD0A7"
              negativeColor="#E8BA78"
            />
          </div>

          <div style={{ paddingTop: 12, borderTop: '1px solid var(--border-hairline)' }}>
            <div className="gauge-group-title">Motivational Drives (0% to 100%)</div>
            <UnitGauge label="Boredom" value={affect.drives.boredom} color="#E8BA78" />
            <UnitGauge label="Curiosity" value={affect.drives.curiosity} color="#8AB3DA" />
            <UnitGauge label="Social Energy" value={affect.drives.social_energy} color="#7AD0A7" />
            <UnitGauge label="Playfulness" value={affect.drives.playfulness} color="#D99BBE" />
          </div>
        </div>
      </section>

      {/* Right Column: Dedicated TikTok Stage -> Hybrid Brain Telemetry -> Inner Thought Stream -> Collapsible Dev Tick */}
      <div className="mind-right-stack">
        <section className="panel" aria-label="Dedicated Yuna Live Stage Window">
          <div className="panel-header">
            <div className="panel-title-group">
              <span className="kicker">DEDICATED STAGE WINDOW · TIKTOK WINDOW CAPTURE</span>
              <h2 className="panel-title">Cửa sổ Yuna riêng (Share TikTok)</h2>
            </div>
            <span className={`tag ${stageStatus?.running ? 'mint' : ''}`}>
              {stageStatus?.running
                ? stageStatus.backend === 'tauri_transparent'
                  ? 'Window Open · Tauri No-BG'
                  : 'Window Open · App Mode'
                : 'Closed'}
            </span>
          </div>
          <div className="panel-body tiktok-output-body">
            <div className="tiktok-controls-row">
              <div className="tiktok-select-row">
                <select
                  className="field-select"
                  value={stageMode}
                  onChange={(e) => setStageMode(e.target.value as '2d' | '3d')}
                  aria-label="Avatar renderer mode"
                >
                  <option value="2d">2.5D Anime</option>
                  <option value="3d">3D VRM</option>
                </select>
                <select
                  className="field-select"
                  value={stageBg}
                  onChange={(e) =>
                    setStageBg(e.target.value as 'transparent' | 'chroma-magenta' | 'chroma-green')
                  }
                  aria-label="Output background mode"
                >
                  <option value="transparent">No-BG (Trong suốt)</option>
                  <option value="chroma-magenta">Chroma Magenta</option>
                  <option value="chroma-green">Chroma Green</option>
                </select>
                <select
                  className="field-select"
                  value={stageCamera}
                  onChange={(e) => setStageCamera(e.target.value as 'portrait' | 'full')}
                  aria-label="Output camera framing"
                >
                  <option value="portrait">Portrait</option>
                  <option value="full">Full Body</option>
                </select>
                <select
                  className="field-select"
                  value={stageFps}
                  onChange={(e) => setStageFps(e.target.value as '30' | '60')}
                  aria-label="Output frame rate"
                >
                  <option value="30">30 FPS</option>
                  <option value="60">60 FPS</option>
                </select>
              </div>

              <div className="tiktok-actions-row">
                <button
                  type="button"
                  className="btn-primary stage-launch-btn"
                  onClick={() => void handleLaunchStageWindow()}
                  disabled={stageBusy}
                  title="Mở cửa sổ Yuna không nền riêng để chọn Window Capture trong TikTok Live Studio"
                >
                  <AppWindow size={14} />
                  {stageBusy
                    ? 'Đang xử lý...'
                    : stageStatus?.running
                      ? 'Cập Nhật Cửa Sổ'
                      : 'Mở Cửa Sổ Yuna'}
                </button>
                {stageStatus?.running && (
                  <button
                    type="button"
                    className="icon-btn"
                    onClick={() => void handleCloseStageWindow()}
                    disabled={stageBusy}
                    title="Đóng cửa sổ Yuna riêng"
                  >
                    <X size={13} />
                    Đóng Cửa Sổ
                  </button>
                )}
                <label className="stage-checkbox-pill" title="Luôn nổi cửa sổ Yuna trên các ứng dụng khác">
                  <input
                    type="checkbox"
                    checked={stageAlwaysOnTop}
                    onChange={(e) => setStageAlwaysOnTop(e.target.checked)}
                  />
                  <span>Always on Top</span>
                </label>
                <button
                  type="button"
                  className="icon-btn"
                  onClick={() => void handleTestLipSync()}
                  title="Broadcast live RMS lip-sync pulse to Studio and YUNA Live Stage"
                >
                  <Volume2 size={13} />
                  Test Voice
                </button>
                <button
                  type="button"
                  className="icon-btn barge-in-btn"
                  onClick={() => void handleVoiceBargeIn()}
                  disabled={bargingIn}
                  title="Stop TTS playback immediately and cancel active ACP turn"
                >
                  <Square size={12} />
                  {bargingIn ? 'Stopping...' : 'Stop / Barge-In'}
                </button>
                <button
                  type="button"
                  className="icon-btn"
                  onClick={() => setPreviewPaused((v) => !v)}
                  title="Pause Studio preview renderer to save resources while streaming"
                >
                  {previewPaused ? <PlayCircle size={13} /> : <PauseCircle size={13} />}
                  {previewPaused ? 'Resume' : 'Save VRAM'}
                </button>
                <button
                  type="button"
                  className="icon-btn"
                  onClick={() => void handleCopyStageUrl()}
                  title="Copy loopback stage URL (for OBS Browser Source)"
                >
                  {copiedStageUrl ? <Check size={13} /> : <Copy size={13} />}
                  {copiedStageUrl ? 'Copied' : 'Copy Link'}
                </button>
              </div>
            </div>

            {bargeInNote && <div className="barge-in-note">{bargeInNote}</div>}
            {stageError && <div className="alert-inline">{stageError}</div>}

            <div className="stage-guide-note">
              TikTok Live Studio: <strong>Thêm nguồn → Chụp cửa sổ (Window Capture) → chọn &quot;YUNA Live Stage&quot;</strong>. Nếu Windows Capture bị nền đen ở chế độ Trong suốt, chuyển sang <strong>Chroma Magenta</strong> và bật Chroma Key trong TikTok.
            </div>
          </div>
        </section>

        <section className="panel" aria-label="Hybrid Brain Telemetry">
          <div className="hybrid-telemetry-strip">
            <div className="hybrid-telemetry-cards">
              <div className="telemetry-pill-card">
                <div className="telemetry-pill-meta">
                  <span className="kicker">PRIMARY BRAIN</span>
                  <div className="telemetry-pill-title">
                    <Sparkles size={13} color="#B79EEB" />
                    <span>Antigravity ACP</span>
                  </div>
                  <div className="telemetry-pill-sub">
                    <span>{acpStatus?.model_id || 'Standby'}</span>
                    <span aria-hidden="true">·</span>
                    <span
                      className="telemetry-session-id"
                      title={acpStatus?.active_session_id ?? 'No active ACP session'}
                    >
                      {truncateSessionId(acpStatus?.active_session_id ?? null)}
                    </span>
                  </div>
                </div>
                <span
                  className={`tag ${
                    acpConnected ? 'mint' : acpStatus?.enabled ? 'amber' : ''
                  }`}
                  title={acpStatus?.last_error ?? undefined}
                >
                  <span className={`stream-dot ${acpConnected ? 'live' : ''}`} />
                  {acpConnected ? 'Connected' : 'Standby'}
                </span>
              </div>

              <div className="telemetry-pill-card">
                <div className="telemetry-pill-meta">
                  <span className="kicker">LOCAL FALLBACK</span>
                  <div className="telemetry-pill-title">
                    <Cpu size={13} color="#8AB3DA" />
                    <span>Local LLM</span>
                  </div>
                  <div className="telemetry-pill-sub">
                    <span>
                      {localLlmStatus
                        ? `${localLlmStatus.active_inferences} active`
                        : 'Telemetry offline'}
                    </span>
                  </div>
                </div>
                <span className={`tag ${localLlmBadge.tone}`}>{localLlmBadge.label}</span>
              </div>
            </div>
          </div>
        </section>

        <section className="panel" aria-label="Live Inner Thought Stream">
          <div className="panel-header">
            <div className="panel-title-group">
              <span className="kicker">SSE /api/brain/mind-stream</span>
              <h2 className="panel-title">Inner Thought Stream</h2>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <button
                type="button"
                className="icon-btn"
                onClick={() => setTickComposerOpen((v) => !v)}
              >
                <Zap size={12} />
                {tickComposerOpen ? 'Ẩn Test Nội Tâm' : 'Mở Test Nội Tâm'}
              </button>
              <span className="tag violet">
                <Activity size={11} />
                {events.length} events
              </span>
            </div>
          </div>

          {tickComposerOpen && (
            <form
              className="panel-body"
              style={{ borderBottom: '1px solid var(--border-hairline)' }}
              onSubmit={handleSubmitTick}
            >
              <div className="composer-grid">
                <input
                  type="text"
                  className="field-input"
                  placeholder="Impulse summary (e.g., Viewer vừa !req Sakura)"
                  value={impulseSummary}
                  onChange={(e) => setImpulseSummary(e.target.value)}
                  aria-label="Impulse summary"
                />
                <select
                  className="field-select"
                  value={impulsePriority}
                  onChange={(e) => setImpulsePriority(e.target.value as ImpulsePriority)}
                  aria-label="Impulse priority"
                >
                  <option value="ambient">Ambient</option>
                  <option value="normal">Normal</option>
                  <option value="high">High</option>
                  <option value="critical">Critical</option>
                </select>
              </div>

              <div className="composer-subgrid">
                <input
                  type="text"
                  className="field-input"
                  placeholder="Recent context note (optional)"
                  value={contextNote}
                  onChange={(e) => setContextNote(e.target.value)}
                  aria-label="Recent context note"
                />
                <label className="range-wrap" title="Screen pixel delta threshold">
                  <span className="mono" style={{ fontSize: 11, color: 'var(--text-secondary)', whiteSpace: 'nowrap' }}>
                    Delta {screenDelta.toFixed(2)}
                  </span>
                  <input
                    type="range"
                    min="0"
                    max="1"
                    step="0.05"
                    value={screenDelta}
                    onChange={(e) => setScreenDelta(Number(e.target.value))}
                    aria-label="Screen delta"
                  />
                </label>
                <button type="submit" className="btn-primary" disabled={submitting}>
                  <Zap size={15} />
                  {submitting ? 'Ticking...' : 'Send Tick'}
                </button>
              </div>

              {tickError && (
                <div className="alert-inline" style={{ marginTop: 10 }}>
                  {tickError}
                </div>
              )}
            </form>
          )}

          <div className="thought-feed">
            {events.length === 0 ? (
              <div className="panel-body">
                <div className="empty-state">
                  Waiting for inner monologue ticks. Send a stimulus tick above or wait for the
                  heartbeat stream.
                </div>
              </div>
            ) : (
              events.map((ev) => {
                const { outcome } = ev;
                return (
                  <article key={`${ev.tick_index}-${ev.now_ms}`} className="thought-item">
                    <div className="thought-top">
                      <div className="thought-tags">
                        <span className="tag violet">#{ev.tick_index}</span>
                        <span className="tag">{ev.autonomy_level}</span>
                        <span className="tag sky">{ev.mood}</span>
                        {outcome.status === 'thought_applied' && (
                          <span
                            className={`tag ${
                              outcome.effective_intent === 'speak'
                                ? 'sakura'
                                : outcome.effective_intent === 'use_tool'
                                  ? 'amber'
                                  : 'mint'
                            }`}
                          >
                            {outcome.effective_intent}
                          </span>
                        )}
                        {outcome.status === 'tier0_skipped' && (
                          <span className="tag">tier0_skipped</span>
                        )}
                        {outcome.status === 'killed' && (
                          <span className="tag danger">killed</span>
                        )}
                      </div>
                      <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                        {formatTime(ev.now_ms)}
                      </span>
                    </div>

                    {outcome.status === 'thought_applied' ? (
                      <>
                        <p className="thought-text">{outcome.thought.inner_thought}</p>
                        {outcome.spoken_text && (
                          <div className="spoken-callout">
                            <span className="kicker" style={{ color: 'var(--accent-sakura)', marginRight: 8 }}>
                              SPOKEN
                            </span>
                            {outcome.spoken_text}
                          </div>
                        )}
                        <div className="thought-tags">
                          <span className="tag">
                            ΔP {formatSigned(outcome.thought.pad_delta.pleasure)}
                          </span>
                          <span className="tag">
                            ΔA {formatSigned(outcome.thought.pad_delta.arousal)}
                          </span>
                          <span className="tag">
                            ΔD {formatSigned(outcome.thought.pad_delta.dominance)}
                          </span>
                          {outcome.suppression_reason && (
                            <span className="tag amber">
                              suppressed: {outcome.suppression_reason}
                            </span>
                          )}
                          {outcome.approved_tool && (
                            <span className="tag mint">tool: {outcome.approved_tool.tool}</span>
                          )}
                        </div>
                      </>
                    ) : (
                      <p className="thought-text muted">
                        <Send size={12} style={{ verticalAlign: 'middle', marginRight: 6 }} />
                        {outcome.reason}
                      </p>
                    )}
                  </article>
                );
              })
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
