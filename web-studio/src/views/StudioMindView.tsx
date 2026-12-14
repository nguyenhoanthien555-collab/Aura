import { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  AppWindow,
  Check,
  Copy,
  Cpu,
  MessageSquare,
  Music2,
  PauseCircle,
  PlayCircle,
  Radio,
  Send,
  ShieldCheck,
  Sparkles,
  Square,
  Volume2,
  Wrench,
  X,
  Zap,
} from 'lucide-react';
import { yunaApi } from '../api/client';
import { AvatarCuePad } from '../components/AvatarCuePad';
import { CameraTrackerPanel } from '../components/CameraTrackerPanel';
import { Yuna2DAvatar } from '../components/Yuna2DAvatar';
import { DEMO_LIP_SYNC_TEXT, buildSpeechCadenceFrames } from '../utils/lipSync';
import type {
  AcpStatusResponse,
  AffectState,
  ImpulsePriority,
  InnerMindEvent,
  LocalLlmStatusResponse,
  MindSnapshotPayload,
  OsuLiveGameplayMode,
  OsuSkillTier,
  OsuStatusResponse,
  StageLaunchRequest,
  StageWindowStatus,
  StreamLiveStatusResponse,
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

const STAGE_PREFS = 'yuna.studio.stage';

function readStagePrefs() {
  try {
    return JSON.parse(localStorage.getItem(STAGE_PREFS) ?? '{}') ?? {};
  } catch {
    return {};
  }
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
  const [saved] = useState(readStagePrefs);
  const [stageMode, setStageMode] = useState<'2d' | '3d'>(saved.mode === '3d' ? '3d' : '2d');
  const [stageBg, setStageBg] = useState<'transparent' | 'chroma-green' | 'chroma-magenta'>(
    saved.bg === 'chroma-green' || saved.bg === 'chroma-magenta' ? saved.bg : 'transparent',
  );
  const [stageCamera, setStageCamera] = useState<'portrait' | 'full'>(saved.camera === 'full' ? 'full' : 'portrait');
  const [stageFps, setStageFps] = useState<'30' | '60'>(saved.fps === '30' ? '30' : '60');
  const [stageAlwaysOnTop, setStageAlwaysOnTop] = useState(saved.top === true);
  useEffect(() => {
    try {
      localStorage.setItem(STAGE_PREFS, JSON.stringify({
        mode: stageMode, bg: stageBg, camera: stageCamera, fps: stageFps, top: stageAlwaysOnTop,
      }));
    } catch {
      // Storage may be unavailable in embedded browsers.
    }
  }, [stageMode, stageBg, stageCamera, stageFps, stageAlwaysOnTop]);
  const [stageStatus, setStageStatus] = useState<StageWindowStatus | null>(null);
  const [stageBusy, setStageBusy] = useState(false);
  const [stageError, setStageError] = useState<string | null>(null);
  const [previewPaused, setPreviewPaused] = useState(false);
  const [copiedStageUrl, setCopiedStageUrl] = useState(false);
  const [acpStatus, setAcpStatus] = useState<AcpStatusResponse | null>(null);
  const [localLlmStatus, setLocalLlmStatus] = useState<LocalLlmStatusResponse | null>(null);
  const [osuStatus, setOsuStatus] = useState<OsuStatusResponse | null>(null);
  const [liveStatus, setLiveStatus] = useState<StreamLiveStatusResponse | null>(null);
  const [liveTiktokUser, setLiveTiktokUser] = useState('');
  const [liveSkillTier, setLiveSkillTier] = useState<OsuSkillTier>('expert_7_to_8_star');
  const [liveGameplayMode, setLiveGameplayMode] =
    useState<OsuLiveGameplayMode>('auto_dj_and_takeover');
  const [profileInitialized, setProfileInitialized] = useState(false);
  const [goLiveBusy, setGoLiveBusy] = useState(false);
  const [preflightFixing, setPreflightFixing] = useState(false);
  const [goLiveFeedback, setGoLiveFeedback] = useState<{ ok: boolean; text: string } | null>(null);
  const [bargingIn, setBargingIn] = useState(false);
  const [bargeInNote, setBargeInNote] = useState<string | null>(null);
  const bargeInTimerRef = useRef<number | null>(null);

  const loadHybridTelemetry = useCallback(async (): Promise<void> => {
    const [acpResult, localResult, stageResult, osuResult, streamResult] = await Promise.allSettled(
      [
        yunaApi.getAcpStatus(token),
        yunaApi.getLocalLlmStatus(token),
        yunaApi.getStageStatus(token),
        yunaApi.getOsuStatus(token),
        yunaApi.getStreamLiveStatus(token),
      ],
    );
    setAcpStatus(acpResult.status === 'fulfilled' ? acpResult.value : null);
    setLocalLlmStatus(localResult.status === 'fulfilled' ? localResult.value : null);
    if (stageResult.status === 'fulfilled') {
      setStageStatus(stageResult.value);
    }
    if (osuResult.status === 'fulfilled') {
      setOsuStatus(osuResult.value);
    }
    if (streamResult.status === 'fulfilled') {
      const nextLive = streamResult.value;
      setLiveStatus(nextLive);
      if (!profileInitialized && nextLive.profile) {
        setLiveTiktokUser(nextLive.profile.tiktok_username || '');
        setLiveSkillTier(nextLive.profile.skill_tier);
        setLiveGameplayMode(nextLive.profile.gameplay_mode);
        setProfileInitialized(true);
      }
    }
  }, [profileInitialized, token]);

  useEffect(() => {
    let active = true;
    const poll = async () => {
      if (!active) return;
      await loadHybridTelemetry();
    };
    void poll();
    const pollMs = liveStatus?.is_live || liveStatus?.osu.live_playing ? 2500 : 8000;
    const timer = window.setInterval(() => {
      void poll();
    }, pollMs);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [liveStatus?.is_live, liveStatus?.osu.live_playing, loadHybridTelemetry]);

  const stageRequest: StageLaunchRequest = {
    mode: stageMode,
    bg: stageBg,
    camera: stageCamera,
    fps: stageFps === '60' ? 60 : 30,
    width: 540,
    height: 810,
    always_on_top: stageAlwaysOnTop,
  };

  const handleGoLive = async () => {
    setGoLiveBusy(true);
    setGoLiveFeedback(null);
    try {
      const resp = await yunaApi.goLive(
        {
          tiktok_username: liveTiktokUser.trim().replace(/^@+/, ''),
          skill_tier: liveSkillTier,
          gameplay_mode: liveGameplayMode,
          humanize_enabled: true,
          auto_launch_osu: true,
          auto_launch_stage: true,
          stage: stageRequest,
          auto_start_tts: true,
          auto_connect_tiktok: liveTiktokUser.trim().length > 0,
          viewer_requests_enabled: true,
          guest_offline_confirmed: true,
        },
        token,
      );
      setLiveStatus(resp.live_status);
      setGoLiveFeedback({
        ok: true,
        text:
          liveGameplayMode === 'auto_dj_and_takeover'
            ? 'Yuna ĐÃ LÊN SÓNG! Tự mở osu!lazer, Stage, TTS và bắt đầu Auto-DJ + Tự bắt nhịp!'
            : 'Yuna ĐÃ LÊN SÓNG (Chế độ Tự Bắt Nhịp)! Anh mở bài nào trong osu!lazer là Yuna tự đánh ngay.',
      });
      await loadHybridTelemetry();
    } catch (err) {
      setGoLiveFeedback({
        ok: false,
        text: err instanceof Error ? err.message : 'Không thể bắt đầu phiên Live osu!lazer.',
      });
    } finally {
      setGoLiveBusy(false);
    }
  };

  const handleStopLive = async (mode: 'soft_outro' | 'hard_stop') => {
    setGoLiveBusy(true);
    setGoLiveFeedback(null);
    try {
      const resp = await yunaApi.stopLive(mode, token);
      setLiveStatus(resp.live_status);
      setGoLiveFeedback({
        ok: true,
        text:
          mode === 'soft_outro'
            ? resp.outro?.outro_spoken_vi ||
              'Đã dừng chơi game (F9) — Yuna giữ mic & Stage để chào khán giả.'
            : 'Đã dừng khẩn cấp toàn bộ game, giọng nói và cầu chat.',
      });
      await loadHybridTelemetry();
    } catch (err) {
      setGoLiveFeedback({
        ok: false,
        text: err instanceof Error ? err.message : 'Lỗi dừng phiên Live.',
      });
    } finally {
      setGoLiveBusy(false);
    }
  };

  const handleFixPreflight = async () => {
    setPreflightFixing(true);
    setGoLiveFeedback(null);
    try {
      const resp = await yunaApi.applyOsuPreflightFix(token);
      setGoLiveFeedback({
        ok: true,
        text: `Đã tối ưu framework.ini (${resp.fix.changes.join(', ')}) và lưu backup tự động!`,
      });
      await loadHybridTelemetry();
    } catch (err) {
      setGoLiveFeedback({
        ok: false,
        text:
          err instanceof Error
            ? err.message
            : 'Cần đóng osu!lazer trước khi tự động sửa framework.ini.',
      });
    } finally {
      setPreflightFixing(false);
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
      const next = await yunaApi.launchStageWindow(stageRequest, token);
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

  const isLive = liveStatus?.is_live ?? false;
  const preflight = liveStatus?.preflight ?? null;
  const telem = liveStatus?.telemetry ?? null;
  const director = liveStatus?.director ?? null;
  const preflightBlockers = (preflight?.issues ?? [])
    .filter((i) => i.severity === 'blocker' && i.code !== 'osu_not_installed')
    .map((i) => i.message_vi);
  const preflightWarnings = (preflight?.issues ?? [])
    .filter((i) => i.severity !== 'blocker')
    .map((i) => i.message_vi);
  const canAutoFixPreflight = (preflight?.issues ?? []).some((i) => i.auto_fixable);
  const hasRealTosu = telem?.connected && telem.source === 'tosu_websocket';
  const banchoBlocked = Boolean(telem?.bancho_logged_in) || preflight?.guest_offline_verified === false;
  const liveSongTitle =
    (telem?.connected && telem.beatmap_title) ||
    liveStatus?.osu.current_song?.title ||
    osuStatus?.loaded_beatmap?.title ||
    null;

  return (
    <div className="mind-layout">
      {/* 1-Click Live Stream Command Hero */}
      <section
        className={`go-live-hero ${isLive ? 'is-live' : ''}`}
        aria-label="Điều khiển Live Stream osu!lazer 1 nút bấm"
      >
        <div className="go-live-hero-top">
          <div className="go-live-brand-col">
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <span className="kicker">ONE-CLICK VTUBER STREAM COMMAND · OSU!LAZER LIVE</span>
              {isLive && (
                <span className="tag sakura" style={{ fontWeight: 700 }}>
                  <span className="stream-dot live" />
                  ON AIR · LIVE
                </span>
              )}
              {liveStatus?.osu.live_playing && (
                <span className="tag mint" style={{ fontWeight: 700 }}>
                  ĐANG ĐIỀU KHIỂN CHUỘT &amp; Z/X
                </span>
              )}
            </div>
            <h2 className="go-live-heading">
              {isLive
                ? 'Yuna Đang Livestream Chơi osu!lazer'
                : 'Bấm 1 Nút Để Yuna Lên Sóng Chơi osu!lazer'}
            </h2>
            <p className="go-live-sub">
              Tự động mở osu!lazer (Guest/Offline), bật Stage, giọng nói TTS và đọc chat TikTok.{' '}
              {hasRealTosu
                ? 'Yuna canh nhịp theo đồng hồ nhạc của tosu.'
                : 'Khi tự chọn bài, hãy bật Yuna trước khi vào bài và giữ nguyên đoạn mở đầu. Cần tosu để tiếp quản giữa bài.'}{' '}
              Nhấn <strong>F9</strong> bất cứ lúc nào để nghỉ game, <strong>Ctrl+Shift+Y</strong> để dừng khẩn.
            </p>
          </div>

          <div className="go-live-cta-col">
            {!isLive ? (
              <button
                type="button"
                className="go-live-primary-btn"
                onClick={() => void handleGoLive()}
                disabled={goLiveBusy || killActive || preflightBlockers.length > 0}
              >
                <Radio size={18} />
                {goLiveBusy ? 'Đang khởi chạy hệ thống...' : 'BẮT ĐẦU LIVE CHƠI OSU!'}
              </button>
            ) : (
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <button
                  type="button"
                  className="go-live-softstop-btn"
                  onClick={() => void handleStopLive('soft_outro')}
                  disabled={goLiveBusy}
                >
                  <Square size={15} />
                  {goLiveBusy ? 'Đang dừng...' : 'F9 · NGHỈ GAME & CHÀO VIEWERS'}
                </button>
                <button
                  type="button"
                  className="icon-btn barge-in-btn"
                  onClick={() => void handleStopLive('hard_stop')}
                  disabled={goLiveBusy}
                  title="Dừng ngay cả osu!, giọng TTS và cầu chat TikTok"
                >
                  <X size={14} />
                  Dừng Khẩn
                </button>
              </div>
            )}
          </div>
        </div>

        {/* Compact Persisted Stream Config Row */}
        <div className="go-live-config-row">
          <label className="go-live-field">
            <span>Kênh TikTok Live</span>
            <input
              type="text"
              className="field-input"
              placeholder="@tiktok_id (tùy chọn)"
              value={liveTiktokUser}
              onChange={(e) => setLiveTiktokUser(e.target.value)}
              disabled={isLive || goLiveBusy}
            />
          </label>
          <label className="go-live-field">
            <span>Trình độ Yuna</span>
            <select
              className="field-select"
              value={liveSkillTier}
              onChange={(e) => setLiveSkillTier(e.target.value as OsuSkillTier)}
              disabled={goLiveBusy}
            >
              <option value="casual_5_star">5★ Giải trí</option>
              <option value="expert_7_to_8_star">7★–8★ Cao thủ</option>
              <option value="challenge_8_plus">8★+ Thử thách</option>
            </select>
          </label>
          <label className="go-live-field">
            <span>Kiểu chơi Live</span>
            <select
              className="field-select"
              value={liveGameplayMode}
              onChange={(e) => setLiveGameplayMode(e.target.value as OsuLiveGameplayMode)}
              disabled={goLiveBusy}
            >
              <option value="auto_dj_and_takeover">Auto-DJ + Tự Bắt Nhịp (Khuyên dùng)</option>
              <option value="takeover_only">Chỉ Tự Bắt Nhịp (Anh chọn bài)</option>
            </select>
          </label>
          <div className="go-live-quick-links">
            <button
              type="button"
              className="btn-secondary"
              style={{ padding: '8px 13px', fontSize: 12 }}
              onClick={onOpenOsuDeck}
            >
              <Music2 size={14} />
              Chọn Bài &amp; Calib ({liveStatus?.osu.library_local_count ?? osuStatus?.library_count ?? 0})
            </button>
          </div>
        </div>

        {/* 6 Live Readiness Pills */}
        <div className="readiness-pills" role="status" aria-label="Trạng thái sẵn sàng livestream">
          <span className={`tag ${preflight?.osu_running ? 'mint' : preflight?.osu_installed || osuStatus?.osu_install_detected ? 'sky' : 'amber'}`}>
            osu!lazer: {preflight?.osu_running ? 'Đang mở' : preflight?.osu_installed || osuStatus?.osu_install_detected ? 'Sẵn sàng tự mở' : 'Chưa thấy'}
          </span>
          <span className={`tag ${hasRealTosu ? 'mint' : 'sky'}`}>
            Sync: {hasRealTosu ? 'tosu · đồng hồ nhạc' : 'Ước lượng theo cửa sổ'}
          </span>
          <span className={`tag ${stageStatus?.running ? 'mint' : ''}`}>
            Stage: {stageStatus?.running ? 'Đang mở' : 'Tự mở khi Live'}
          </span>
          <span className={`tag ${director?.tts_ready ? 'mint' : 'amber'}`}>
            Voice TTS: {director?.tts_ready ? director.tts_backend || 'Ready' : 'Tự bật khi Live'}
          </span>
          <span className={`tag ${liveStatus?.tiktok.running ? 'mint' : ''}`}>
            TikTok: {liveStatus?.tiktok.running ? `@${liveStatus.tiktok.username}` : 'Chưa nối'}
          </span>
          <span className={`tag ${banchoBlocked ? 'danger' : 'mint'}`}>
            <ShieldCheck size={11} />
            {banchoBlocked ? 'BLOCKED · Bancho Online' : 'Guest / Offline Safe'}
          </span>
        </div>

        {/* Live Telemetry Bar when active */}
        {(isLive || liveStatus?.osu.live_playing || hasRealTosu) && (
          <div className="live-telemetry-bar">
            <div className="live-telemetry-metric">
              <span className="flag-label">Bài hiện tại</span>
              <span className="live-telemetry-value">
                {liveSongTitle ? `${liveSongTitle}${telem?.beatmap_version ? ` [${telem.beatmap_version}]` : ''}` : 'Đang chờ bài...'}
              </span>
            </div>
            <div className="live-telemetry-metric">
              <span className="flag-label">Cảnh</span>
              <span className="live-telemetry-value">{(telem?.scene ?? 'unknown').toUpperCase()}</span>
            </div>
            <div className="live-telemetry-metric">
              <span className="flag-label">Combo / Acc</span>
              <span className="live-telemetry-value">
                {hasRealTosu ? `${telem.combo}x · ${telem.accuracy_pct.toFixed(1)}%` : 'Visual Mode'}
              </span>
            </div>
            <div className="live-telemetry-metric">
              <span className="flag-label">HP / Miss</span>
              <span className="live-telemetry-value">
                {hasRealTosu ? `${Math.round(telem.hp_pct)}% · ${telem.misses} miss` : '—'}
              </span>
            </div>
            {director?.last_spoken_text && (
              <div className="live-telemetry-metric" style={{ flex: '1 1 260px' }}>
                <span className="flag-label">Yuna vừa nói</span>
                <span className="live-telemetry-value" style={{ fontWeight: 500 }}>
                  &ldquo;{director.last_spoken_text}&rdquo;
                </span>
              </div>
            )}
          </div>
        )}

        {/* Preflight Blockers / Warnings + 1-Click Config Auto-Fix */}
        {(preflightBlockers.length > 0 || preflightWarnings.length > 0) && (
          <div className={`preflight-banner ${preflightBlockers.length > 0 ? 'blocker' : 'warning'}`}>
            <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8, flex: 1 }}>
              <AlertTriangle size={15} style={{ flexShrink: 0, marginTop: 2 }} />
              <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                {preflightBlockers.map((b, i) => (
                  <div key={`blk-${i}`} style={{ fontWeight: 700 }}>
                    Chặn an toàn: {b}
                  </div>
                ))}
                {preflightWarnings.map((w, i) => (
                  <div key={`warn-${i}`}>{w}</div>
                ))}
              </div>
            </div>
            {canAutoFixPreflight && (
              <button
                type="button"
                className="btn-secondary"
                style={{ padding: '7px 11px', fontSize: 12, whiteSpace: 'nowrap' }}
                onClick={() => void handleFixPreflight()}
                disabled={preflightFixing}
              >
                <Wrench size={13} />
                {preflightFixing ? 'Đang sửa...' : 'Tự chỉnh tối ưu osu!'}
              </button>
            )}
          </div>
        )}

        {(goLiveFeedback || liveStatus?.osu.last_error) && (
          <div
            className={`go-live-feedback ${
              goLiveFeedback ? (goLiveFeedback.ok ? 'ok' : 'err') : 'err'
            }`}
          >
            {goLiveFeedback ? goLiveFeedback.text : liveStatus?.osu.last_error}
          </div>
        )}
      </section>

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
                  token={token}
                  targetFps={Number(stageFps)}
                  cameraMode={stageCamera}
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
                  cameraMode={stageCamera}
                  targetFps={Number(stageFps)}
                  token={token}
                />
              </Suspense>
            )}
          </div>

          <AvatarCuePad token={token} stopped={killActive} />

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

      {/* Right Column: Camera Face Tracking -> Dedicated TikTok Stage -> Hybrid Brain Telemetry -> Inner Thought Stream -> Collapsible Dev Tick */}
      <div className="mind-right-stack">
        <CameraTrackerPanel token={token} />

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
