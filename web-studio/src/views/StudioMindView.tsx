import { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertTriangle, AppWindow, Check, Copy, ExternalLink, Mic, Music2, Pause,
  Play, Radio, SlidersHorizontal, Square, Volume2, Wrench, X,
} from 'lucide-react';
import { yunaApi } from '../api/client';
import { AvatarCuePad } from '../components/AvatarCuePad';
import { CameraTrackerPanel } from '../components/CameraTrackerPanel';
import { Yuna2DAvatar } from '../components/Yuna2DAvatar';
import { DEMO_LIP_SYNC_TEXT, buildSpeechCadenceFrames } from '../utils/lipSync';
import type {
  AffectState,
  MindSnapshotPayload,
  OsuLiveGameplayMode,
  OsuSkillTier,
  StageLaunchRequest,
  StageWindowStatus,
  StreamLiveStatusResponse,
} from '../types/yuna';

const YunaCompanionAura = lazy(() =>
  import('../components/YunaCompanionAura').then((m) => ({ default: m.YunaCompanionAura }))
);

interface StudioMindViewProps {
  snapshot: MindSnapshotPayload | null;
  token: string;
  visible: boolean;
  onOpenOsuDeck: () => void;
}

const DEFAULT_AFFECT: AffectState = {
  pad: { pleasure: 0, arousal: 0, dominance: 0 },
  drives: { boredom: 0.1, curiosity: 0.35, social_energy: 0.75, playfulness: 0.3 },
};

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
  visible,
  token,
  onOpenOsuDeck,
}: StudioMindViewProps) {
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
  const [liveStatus, setLiveStatus] = useState<StreamLiveStatusResponse | null>(null);
  const [liveTiktokUser, setLiveTiktokUser] = useState('');
  const [liveSkillTier, setLiveSkillTier] = useState<OsuSkillTier>('expert_7_to_8_star');
  const [liveGameplayMode, setLiveGameplayMode] =
    useState<OsuLiveGameplayMode>('auto_dj_and_takeover');
  const profileLoaded = useRef(false);
  const [goLiveBusy, setGoLiveBusy] = useState(false);
  const [preflightFixing, setPreflightFixing] = useState(false);
  const [goLiveFeedback, setGoLiveFeedback] = useState<{ ok: boolean; text: string } | null>(null);
  const [bargingIn, setBargingIn] = useState(false);
  const [bargeInNote, setBargeInNote] = useState<string | null>(null);
  const bargeInTimerRef = useRef<number | null>(null);

  const [statusError, setStatusError] = useState(false);
  const loadStatus = useCallback(async () => {
    try {
      const nextLive = await yunaApi.getStreamLiveStatus(token);
      setStatusError(false);
      setLiveStatus(nextLive);
      setStageStatus(nextLive.stage);
      if (!profileLoaded.current && nextLive.profile) {
        setLiveTiktokUser(nextLive.profile.tiktok_username || '');
        setLiveSkillTier(nextLive.profile.skill_tier);
        setLiveGameplayMode(nextLive.profile.gameplay_mode);
        profileLoaded.current = true;
      }
    } catch {
      setStatusError(true);
    }
  }, [token]);

  useEffect(() => {
    if (!visible) return;
    void loadStatus();
    const pollMs = liveStatus?.is_live || liveStatus?.osu.live_playing ? 2500 : 8000;
    const timer = window.setInterval(loadStatus, pollMs);
    return () => window.clearInterval(timer);
  }, [visible, liveStatus?.is_live, liveStatus?.osu.live_playing, loadStatus]);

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
    if (cannotStart || goLiveBusy) return;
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
        ok: resp.is_live,
        text: resp.is_live ? 'Đã bắt đầu phiên osu!' : 'Phiên chưa bắt đầu. Hãy kiểm tra cấu hình osu!',
      });
      await loadStatus();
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
              'Yuna đã nghỉ game và vẫn có thể chào khán giả.'
            : 'Đã dừng khẩn cấp toàn bộ game, giọng nói và cầu chat.',
      });
      await loadStatus();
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
      await loadStatus();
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
      setStageError(null);
      await navigator.clipboard.writeText(stageUrl);
      setCopiedStageUrl(true);
      window.setTimeout(() => setCopiedStageUrl(false), 1800);
    } catch {
      setCopiedStageUrl(false);
      setStageError('Trình duyệt chưa cho phép sao chép liên kết.');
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
      await yunaApi.triggerVoiceBargeIn(token);
      setBargeInNote('Đã ngắt lời Yuna.');
      void loadStatus();
    } catch {
      setBargeInNote('Chưa ngắt được lời Yuna. Kiểm tra kết nối.');
    } finally {
      setBargingIn(false);
      bargeInTimerRef.current = window.setTimeout(() => {
        setBargeInNote(null);
      }, 2600);
    }
  };

  const affect = snapshot?.affect ?? DEFAULT_AFFECT;
  const mood = snapshot?.mood ?? 'neutral';
  const killActive = snapshot?.kill_switch.active ?? liveStatus?.kill_switch_active ?? false;

  const isLive = liveStatus?.is_live ?? false;
  const preflight = liveStatus?.preflight ?? null;
  const telem = liveStatus?.telemetry ?? null;
  const director = liveStatus?.director ?? null;
  const preflightBlockers = (preflight?.issues ?? [])
    .filter((i) => i.severity === 'blocker' && i.code !== 'bancho_logged_in')
    .map((i) => i.message_vi);
  const preflightWarnings = (preflight?.issues ?? [])
    .filter((i) => i.severity !== 'blocker' && i.code !== 'tosu_disconnected')
    .map((i) => i.message_vi);
  const canAutoFixPreflight = (preflight?.issues ?? []).some((i) => i.auto_fixable);
  const hasRealTosu = telem?.connected && telem.source === 'tosu_websocket';
  const banchoBlocked = Boolean(telem?.bancho_logged_in) || preflight?.guest_offline_verified === false;
  const liveSongTitle =
    (telem?.connected && telem.beatmap_title) ||
    liveStatus?.osu.current_song?.title ||
    null;

  const stageOpen = Boolean(stageStatus?.running);
  const cannotStart = !liveStatus || statusError || killActive || banchoBlocked || preflightBlockers.length > 0;
  const stageName = stageMode === '2d' ? '2.5D Anime' : '3D VRM';
  const checkCount = preflightWarnings.length + Number(!hasRealTosu);
  if (!visible) return null;

  return (
    <div className="desk">
      <section className="preview-panel" aria-label="Sân khấu Yuna">
        <div className="preview-scene">
          {previewPaused ? (
            <button className="resume-preview" type="button" onClick={() => setPreviewPaused(false)}>
              <Play size={16} /> Tiếp tục xem trước
            </button>
          ) : stageMode === '2d' ? (
            <Yuna2DAvatar mood={mood} pleasure={affect.pad.pleasure} arousal={affect.pad.arousal}
              killActive={killActive} token={token} targetFps={Number(stageFps)} cameraMode={stageCamera} />
          ) : (
            <Suspense fallback={null}>
              <YunaCompanionAura affect={affect} mood={mood} killActive={killActive}
                cameraMode={stageCamera} targetFps={Number(stageFps)} token={token} />
            </Suspense>
          )}
          <div className="preview-bar">
            <span><i />{previewPaused ? 'Đã tạm dừng' : 'Xem trước'}</span>
            <button type="button" onClick={() => setPreviewPaused(!previewPaused)}
              aria-label={previewPaused ? 'Tiếp tục xem trước' : 'Tạm dừng xem trước'}
              title="Chỉ ảnh hưởng đến hình xem trước trong Studio">
              {previewPaused ? <Play size={16} /> : <Pause size={16} />}
            </button>
          </div>
          <span className="preview-mode">{stageName} · {stageFps} FPS</span>
        </div>
        <AvatarCuePad token={token} stopped={killActive} />
      </section>

      <div className="control-stack">
        <section className="control-card" aria-label="Điều khiển VTuber">
          <div className="section-title">
            <h2><AppWindow /> Cửa sổ Yuna</h2>
            <span className={stageOpen ? 'positive' : ''}>{stageOpen ? 'Đang mở' : 'Chưa mở'}</span>
          </div>
          <div className="stage-fields">
            <label>Nhân vật
              <select className="field-select" value={stageMode}
                onChange={(e) => setStageMode(e.target.value as typeof stageMode)}>
                <option value="2d">2.5D Anime</option><option value="3d">3D VRM</option>
              </select>
            </label>
            <label>Phông nền
              <select className="field-select" value={stageBg}
                onChange={(e) => setStageBg(e.target.value as typeof stageBg)}>
                <option value="transparent">Trong suốt</option>
                <option value="chroma-green">Xanh lá</option>
                <option value="chroma-magenta">Hồng tím</option>
              </select>
            </label>
          </div>
          <div className="action-pair">
            <button type="button" className="launch" onClick={() => void handleLaunchStageWindow()} disabled={stageBusy}>
              <ExternalLink size={17} />{stageBusy ? 'Đang xử lý…' : stageOpen ? 'Cập nhật cửa sổ' : 'Mở cửa sổ Yuna'}
            </button>
            <button type="button" className="tool" onClick={() => void handleCopyStageUrl()}
              title={token ? 'Liên kết chứa mã truy cập riêng của bạn' : 'Sao chép liên kết cho nguồn trình duyệt OBS'}>
              {copiedStageUrl ? <Check size={16} /> : <Copy size={16} />}{copiedStageUrl ? 'Đã sao chép' : 'Sao chép liên kết OBS'}
            </button>
            {stageOpen && <button type="button" className="tool" disabled={stageBusy} aria-label="Đóng cửa sổ Yuna"
              title="Đóng cửa sổ Yuna" onClick={() => void handleCloseStageWindow()}><X size={17} /></button>}
          </div>
          {stageError && <div role="alert" className="alert-inline">{stageError}</div>}
          <details className="tune">
            <summary><SlidersHorizontal size={16} /> Khung hình và hiển thị</summary>
            <div className="stage-fields">
              <label>Khung hình
                <select className="field-select" value={stageCamera}
                  onChange={(e) => setStageCamera(e.target.value as typeof stageCamera)}>
                  <option value="portrait">Chân dung</option><option value="full">Toàn thân</option>
                </select>
              </label>
              <label>Tốc độ hình
                <select className="field-select" value={stageFps}
                  onChange={(e) => setStageFps(e.target.value as typeof stageFps)}>
                  <option value="30">30 FPS</option><option value="60">60 FPS</option>
                </select>
              </label>
            </div>
            <label><input type="checkbox" checked={stageAlwaysOnTop}
              onChange={(e) => setStageAlwaysOnTop(e.target.checked)} /> Luôn nổi trên các cửa sổ khác</label>
            <p>Trong TikTok Live Studio, chọn Chụp cửa sổ → YUNA Live Stage. Với OBS, dán liên kết vào nguồn Trình duyệt.</p>
          </details>
          <CameraTrackerPanel />
          <div className="control-line">
            <span><Mic size={17} />Giọng nói</span>
            <button type="button" className="tool" disabled={killActive} onClick={() => void handleTestLipSync()}>
              <Volume2 size={15} />Thử khẩu hình
            </button>
            <button type="button" className="tool" disabled={bargingIn} onClick={() => void handleVoiceBargeIn()}>
              <Square size={13} />Ngắt lời
            </button>
          </div>
          {bargeInNote && <small role="status">{bargeInNote}</small>}
        </section>

        <section className="control-card" aria-label="Livestream osu!">
          <div className="section-title">
            <h2><Radio /> Live osu!</h2>
            <button type="button" className="link-button" onClick={onOpenOsuDeck}><Music2 size={15} /> Chọn bài</button>
          </div>
          {!isLive ? (
            <>
              <div className="stage-fields">
                <label>Chọn nhạc
                  <select className="field-select" value={liveGameplayMode} disabled={goLiveBusy || !liveStatus}
                    onChange={(e) => setLiveGameplayMode(e.target.value as OsuLiveGameplayMode)}>
                    <option value="takeover_only">Tôi chọn bài</option>
                    <option value="auto_dj_and_takeover">Yuna tự chọn</option>
                  </select>
                </label>
                <label>Độ khó
                  <select className="field-select" value={liveSkillTier} disabled={goLiveBusy || !liveStatus}
                    onChange={(e) => setLiveSkillTier(e.target.value as OsuSkillTier)}>
                    <option value="casual_5_star">5★ Giải trí</option>
                    <option value="expert_7_to_8_star">7–8★ Cao thủ</option>
                    <option value="challenge_8_plus">8★+ Thử thách</option>
                  </select>
                </label>
              </div>
              <input className="field-input" aria-label="Kênh TikTok Live" placeholder="@Tên TikTok để đọc chat (tùy chọn)"
                value={liveTiktokUser} onChange={(e) => setLiveTiktokUser(e.target.value)} disabled={goLiveBusy || !liveStatus} />
            </>
          ) : (
            <div className="live-readout">
              <strong>{liveStatus?.osu.live_playing ? 'Đang điều khiển chuột và phím Z/X' : 'Phiên đang chạy'}</strong>
              <span>{liveSongTitle || 'Đang chờ bài…'}</span>
              {hasRealTosu && <span>{telem.combo}x · {telem.accuracy_pct.toFixed(1)}% · Trượt {telem.misses} nốt</span>}
              <span>{director?.tts_ready ? 'Giọng nói đã bật' : 'Giọng nói chưa sẵn sàng'} · {liveStatus?.tiktok.running ? '@' + liveStatus.tiktok.username : 'Chưa nối TikTok'}</span>
              {director?.last_spoken_text && <q>{director.last_spoken_text}</q>}
            </div>
          )}
          {statusError && <span role="alert">Chưa đọc được trạng thái phiên. Đang thử lại…</span>}
          {banchoBlocked && <div className="notice-line" role="alert"><AlertTriangle size={16} />Đăng xuất osu! và dùng chế độ khách để chơi trực tiếp.</div>}
          {preflightBlockers.map((b) => <div className="notice-line" key={b} role="alert">{b}</div>)}
          {liveStatus && checkCount > 0 && (
            <details className="tune game-hints">
              <summary>Kiểm tra trước khi chơi ({checkCount})</summary>
              {!hasRealTosu && <p>Chưa kết nối tosu. Bật Yuna trước khi vào bài và giữ nguyên đoạn mở đầu.</p>}
              {preflightWarnings.map((w) => <p key={w}>{w}</p>)}
              {canAutoFixPreflight && <button type="button" className="tool" onClick={() => void handleFixPreflight()} disabled={preflightFixing}>
                <Wrench size={15} />{preflightFixing ? 'Đang chỉnh…' : 'Tự chỉnh cấu hình osu!'}
              </button>}
            </details>
          )}
          {!isLive ? (
            <button type="button" className="start-session" onClick={() => void handleGoLive()} disabled={goLiveBusy || cannotStart}
              title="Mở osu!lazer, cửa sổ Yuna, giọng nói và kết nối chat nếu đã điền tên TikTok">
              <Radio size={18} />{goLiveBusy ? 'Đang mở phiên…' : !liveStatus && !statusError ? 'Đang kiểm tra osu!…' : 'Bắt đầu live osu!'}
            </button>
          ) : (
            <div className="action-pair">
              <button type="button" className="tool" onClick={() => void handleStopLive('soft_outro')} disabled={goLiveBusy}>Nghỉ game · F9</button>
              <button type="button" className="stop-now" onClick={() => void handleStopLive('hard_stop')} disabled={goLiveBusy}>Kết thúc phiên</button>
            </div>
          )}
          {goLiveFeedback && <div role="status" className={goLiveFeedback.ok ? 'positive' : 'alert-inline'}>{goLiveFeedback.text}</div>}
          {liveStatus?.osu.last_error && <div role="alert" className="alert-inline">{liveStatus.osu.last_error}</div>}
        </section>
      </div>
    </div>
  );
}
