import { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertOctagon, Camera, MessageSquare, Music2, Settings2, TvMinimalPlay, X,
} from 'lucide-react';
import { getStoredToken, setStoredToken, yunaApi } from './api/client';
import { YunaCrystalCrest } from './components/YunaCrystalCrest';
import { FaceTrackingProvider, useFaceTrackingController } from './hooks/useFaceTracking';
import { useMindStream } from './hooks/useMindStream';
import type { AutonomyLevel } from './types/yuna';

const TransparentStageView = lazy(() =>
  import('./views/TransparentStageView').then((m) => ({ default: m.TransparentStageView }))
);
const StudioMindView = lazy(() =>
  import('./views/StudioMindView').then((m) => ({ default: m.StudioMindView }))
);
const OsuGameDeckView = lazy(() =>
  import('./views/OsuGameDeckView').then((m) => ({ default: m.OsuGameDeckView }))
);
const AutonomySafetyView = lazy(() =>
  import('./views/AutonomySafetyView').then((m) => ({ default: m.AutonomySafetyView }))
);
const ChatDrawer = lazy(() =>
  import('./components/ChatDrawer').then((m) => ({ default: m.ChatDrawer }))
);

const TABS = [
  { id: 'mind', label: 'Sân khấu', icon: TvMinimalPlay },
  { id: 'osu', label: 'osu!', icon: Music2 },
] as const;
type StudioTab = typeof TABS[number]['id'];

const connectionLabels = {
  live: 'Đã kết nối', connecting: 'Đang kết nối', reconnecting: 'Đang nối lại', auth_required: 'Cần mã truy cập',
};

function HeaderCamPill() {
  const { running, fps } = useFaceTrackingController();
  if (!running) return null;
  return (
    <span className="tag mint" title="Camera Face Tracking đang chạy trực tiếp">
      <Camera size={12} />
      Camera · {fps} FPS
    </span>
  );
}

export function App() {
  const isOutputStage =
    typeof window !== 'undefined' &&
    new URLSearchParams(window.location.search).has('output');
  if (isOutputStage) {
    return (
      <Suspense fallback={null}>
        <TransparentStageView />
      </Suspense>
    );
  }

  const [activeTab, setActiveTab] = useState<StudioTab>('mind');
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [activeTab]);
  const [token, setToken] = useState<string>(() => getStoredToken());
  const [tokenDraft, setTokenDraft] = useState<string>(() => getStoredToken());
  const settings = useRef<HTMLDialogElement>(null);
  const [chatOpen, setChatOpen] = useState(false);
  const [killBannerError, setKillBannerError] = useState<string | null>(null);

  const { snapshot, status, errorMessage, applySnapshot, refreshSnapshot } =
    useMindStream(token);

  const killActive = snapshot?.kill_switch.active ?? false;
  useEffect(() => {
    if (killActive) {
      settings.current?.close();
      setChatOpen(false);
    }
  }, [killActive]);
  const autonomyLevel: AutonomyLevel = snapshot?.autonomy_level ?? 'L1';

  const handleToggleKill = useCallback(async () => {
    setKillBannerError(null);
    try {
      const nextActive = !killActive;
      const resp = await yunaApi.setKillSwitch(
        nextActive
          ? { active: true, reason: 'ctrl_shift_y_studio' }
          : { active: false, action: 'reset' },
        token,
      );
      if (snapshot) {
        applySnapshot((current) => current && resp.kill_switch.generation >= current.kill_switch.generation
          ? { ...current, kill_switch: resp.kill_switch }
          : current);
      } else {
        await refreshSnapshot();
      }
    } catch (err) {
      setKillBannerError(err instanceof Error ? err.message : 'Kill-Switch request failed');
    }
  }, [applySnapshot, killActive, refreshSnapshot, snapshot, token]);

  // Global Ctrl+Shift+Y hotkey synced with Kill-Switch
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (!e.repeat && e.ctrlKey && e.shiftKey && e.key.toUpperCase() === 'Y') {
        e.preventDefault();
        void handleToggleKill();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [handleToggleKill]);

  const handleLevelChanged = (level: AutonomyLevel) => {
    if (snapshot) {
      applySnapshot((current) => current && { ...current, autonomy_level: level });
    } else {
      void refreshSnapshot();
    }
  };

  const openSettings = () => {
    setTokenDraft(token);
    settings.current?.showModal();
  };

  const handleSaveToken = (e: React.FormEvent) => {
    e.preventDefault();
    setStoredToken(tokenDraft);
    setToken(tokenDraft.trim());
    settings.current?.close();
  };

  return (
    <FaceTrackingProvider token={token}>
      <div className="studio-shell">
        <header className="studio-header">
          <div className="brand-cluster">
            <YunaCrystalCrest size={38} paused={killActive} />
            <h1>Yuna <span>Studio</span></h1>
          </div>
          <nav className="nav-rail" aria-label="Điều hướng">
            {TABS.map(({ id, label, icon: Icon }) => (
              <button key={id} type="button" className="nav-tab"
                aria-current={activeTab === id ? 'page' : undefined}
                onClick={() => setActiveTab(id)}>
                <Icon size={18} />{label}
              </button>
            ))}
          </nav>
          <div className="header-actions">
            <HeaderCamPill />
            <span className="connection" role="status" title={connectionLabels[status]}>
              <span className={`stream-dot ${status === 'live' ? 'live' : ''}`} />
              <span>{connectionLabels[status]}</span>
            </span>
            <button type="button" className="tool" onClick={() => setChatOpen(true)} aria-label="Trò chuyện với Yuna" title="Trò chuyện với Yuna">
              <MessageSquare size={17} /><span>Chat</span>
            </button>
            <button type="button" className="tool" onClick={openSettings} aria-label="Cài đặt" title="Cài đặt">
              <Settings2 size={18} />
            </button>
            <button type="button" className="stop-now" aria-keyshortcuts="Control+Shift+Y"
              onClick={() => void handleToggleKill()} title="Ctrl + Shift + Y">
              <AlertOctagon size={16} />{killActive ? 'Gỡ dừng khẩn' : 'Dừng khẩn'}
            </button>
          </div>
        </header>
        {killActive && <div className="kill-banner" role="alert">Đang dừng khẩn. Chọn “Gỡ dừng khẩn” để cho phép Yuna hoạt động lại.</div>}
        {(errorMessage || killBannerError) && (
          <div className="alert-inline" role="alert">
            {killBannerError || errorMessage}
            {status === 'auth_required' && <button type="button" className="btn-secondary" onClick={openSettings}>Nhập mã truy cập</button>}
          </div>
        )}
        <main className="studio-main">
          <Suspense fallback={<p role="status">Đang mở sân khấu…</p>}>
            <StudioMindView key={token} snapshot={snapshot} token={token} visible={activeTab === 'mind'}
              onOpenOsuDeck={() => setActiveTab('osu')} />
          </Suspense>
          {activeTab === 'osu' && (
            <Suspense fallback={<p role="status">Đang tải thư viện…</p>}>
              <OsuGameDeckView token={token} />
            </Suspense>
          )}
        </main>
        <Suspense fallback={null}>
          <ChatDrawer key={token} open={chatOpen} token={token} onClose={() => setChatOpen(false)} />
        </Suspense>
        <dialog className="settings-sheet" ref={settings} aria-labelledby="settings-title">
          <div className="section-title">
            <h2 id="settings-title">Cài đặt Studio</h2>
            <button type="button" className="tool" aria-label="Đóng cài đặt" onClick={() => settings.current?.close()}><X size={18} /></button>
          </div>
          <form className="access-settings" onSubmit={handleSaveToken}>
            <label>Mã truy cập
              <input type="password" className="field-input" autoComplete="off" placeholder="Để trống nếu máy không yêu cầu"
                value={tokenDraft} onChange={(e) => setTokenDraft(e.target.value)} />
            </label>
            <button type="submit" className="btn-secondary">Lưu mã</button>
          </form>
          <small>Mã được lưu trong trình duyệt này và có trong liên kết OBS. Chỉ chia sẻ liên kết với người tin cậy.</small>
          {snapshot && (
            <Suspense fallback={null}>
              <AutonomySafetyView key={autonomyLevel} currentLevel={autonomyLevel} token={token}
                onLevelChanged={handleLevelChanged} />
            </Suspense>
          )}
        </dialog>
      </div>
    </FaceTrackingProvider>
  );
}

export default App;
