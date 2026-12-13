import { Suspense, lazy, useCallback, useEffect, useState } from 'react';
import {
  AlertOctagon,
  Brain,
  Camera,
  Database,
  Gamepad2,
  KeyRound,
  MessageSquare,
  Music2,
  Shield,
} from 'lucide-react';
import { getStoredToken, setStoredToken, yunaApi } from './api/client';
import { YunaCrystalCrest } from './components/YunaCrystalCrest';
import { FaceTrackingProvider, useFaceTrackingController } from './hooks/useFaceTracking';
import { useMindStream } from './hooks/useMindStream';
import type { AutonomyLevel, InnerMindEvent, KillSignal, MindSnapshotPayload } from './types/yuna';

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
const MemoryAtlasView = lazy(() =>
  import('./views/MemoryAtlasView').then((m) => ({ default: m.MemoryAtlasView }))
);
const NeuroTelemetryView = lazy(() =>
  import('./views/NeuroTelemetryView').then((m) => ({ default: m.NeuroTelemetryView }))
);
const ChatDrawer = lazy(() =>
  import('./components/ChatDrawer').then((m) => ({ default: m.ChatDrawer }))
);

type StudioTab = 'mind' | 'osu' | 'autonomy' | 'memory' | 'neuro';

const TABS: { id: StudioTab; label: string; icon: typeof Brain }[] = [
  { id: 'mind', label: 'Live Studio', icon: Brain },
  { id: 'osu', label: 'osu! & Chọn Bài', icon: Music2 },
  { id: 'autonomy', label: 'An Toàn & Tự Chủ', icon: Shield },
  { id: 'memory', label: 'Ký Ức', icon: Database },
  { id: 'neuro', label: 'Hệ Thống', icon: Gamepad2 },
];

function HeaderCamPill() {
  const { running, fps } = useFaceTrackingController();
  if (!running) return null;
  return (
    <span className="tag mint" title="Camera Face Tracking đang chạy trực tiếp">
      <Camera size={12} />
      CAM LIVE · {fps}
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
  const [token, setToken] = useState<string>(() => getStoredToken());
  const [tokenDraft, setTokenDraft] = useState<string>(() => getStoredToken());
  const [tokenModalOpen, setTokenModalOpen] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);
  const [killBannerError, setKillBannerError] = useState<string | null>(null);

  const { snapshot, events, status, errorMessage, applySnapshot, pushEvent, refreshSnapshot } =
    useMindStream(token);

  const killActive = snapshot?.kill_switch.active ?? false;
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
        applySnapshot({ ...snapshot, kill_switch: resp.kill_switch });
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
      if (e.ctrlKey && e.shiftKey && e.key.toUpperCase() === 'Y') {
        e.preventDefault();
        void handleToggleKill();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [handleToggleKill]);

  const handleTickSuccess = (next: MindSnapshotPayload, ev?: InnerMindEvent) => {
    applySnapshot(next);
    if (ev) pushEvent(ev);
  };

  const handleLevelChanged = (level: AutonomyLevel) => {
    if (snapshot) {
      applySnapshot({ ...snapshot, autonomy_level: level });
    } else {
      void refreshSnapshot();
    }
  };

  const handleKillChanged = (kill: KillSignal) => {
    if (snapshot) {
      applySnapshot({ ...snapshot, kill_switch: kill });
    } else {
      void refreshSnapshot();
    }
  };

  const handleSaveToken = (e: React.FormEvent) => {
    e.preventDefault();
    setStoredToken(tokenDraft);
    setToken(tokenDraft.trim());
    setTokenModalOpen(false);
  };

  return (
    <FaceTrackingProvider token={token}>
      <div className="studio-shell">
        <header className="studio-header">
          <div className="brand-cluster">
            <YunaCrystalCrest size={30} paused={killActive} />
            <div className="brand-title-group">
              <div className="brand-name">
                YUNA STUDIO
                <span className="stream-badge" title={`Mind stream: ${status}`}>
                  <span
                    className={`stream-dot ${
                      status === 'live' ? 'live' : status === 'auth_required' ? 'error' : ''
                    }`}
                  />
                  {status === 'live' ? 'LIVE SSE' : status.toUpperCase()}
                </span>
              </div>
              <span className="brand-sub">PRISMA v3.0 · RUST-FIRST OBSERVATORY</span>
            </div>
          </div>

          <nav className="nav-rail" aria-label="Studio Sections">
            {TABS.map((tab) => {
              const Icon = tab.icon;
              const active = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  className={`nav-tab ${active ? 'active' : ''}`}
                  onClick={() => setActiveTab(tab.id)}
                >
                  <Icon size={15} />
                  {tab.label}
                </button>
              );
            })}
          </nav>

          <div className="header-actions">
            <HeaderCamPill />
            <button
              type="button"
              className="autonomy-pill"
              onClick={() => setActiveTab('autonomy')}
              title="Current Autonomy Level"
            >
              {autonomyLevel}
            </button>

          <button
            type="button"
            className={`kill-pill ${killActive ? 'armed' : ''}`}
            onClick={() => void handleToggleKill()}
            title="Toggle Global Kill-Switch (Ctrl+Shift+Y)"
          >
            <AlertOctagon size={14} />
            {killActive ? 'KILL ACTIVE' : 'KILL-SWITCH'}
          </button>

          <button
            type="button"
            className={`icon-btn ${chatOpen ? 'active' : ''}`}
            onClick={() => setChatOpen((o) => !o)}
            aria-label="Toggle Yuna Chat Drawer"
          >
            <MessageSquare size={15} />
            Chat
          </button>

          <button
            type="button"
            className="icon-btn"
            onClick={() => {
              setTokenDraft(token);
              setTokenModalOpen(true);
            }}
            title="Configure Transport Bearer Token"
            aria-label="Configure auth token"
          >
            <KeyRound size={15} />
          </button>
        </div>
      </header>

      {killActive && (
        <div className="kill-banner" role="alert">
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <AlertOctagon size={16} />
            <span>
              <strong>Global Kill-Switch Active</strong> (gen #{snapshot?.kill_switch.generation}):{' '}
              {snapshot?.kill_switch.reason || 'operator_panic'} — proactive ticks &amp; neuro
              dispatch halted.
            </span>
          </div>
          <button
            type="button"
            className="btn-secondary"
            style={{ padding: '4px 12px', fontSize: 12 }}
            onClick={() => void handleToggleKill()}
          >
            Reset (Ctrl+Shift+Y)
          </button>
        </div>
      )}

      {(errorMessage || killBannerError) && (
        <div className="studio-main" style={{ paddingBottom: 0 }}>
          <div className="alert-inline" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12 }}>
            <span>{killBannerError || errorMessage}</span>
            {status === 'auth_required' && (
              <button
                type="button"
                className="btn-secondary"
                style={{ padding: '4px 10px', fontSize: 12 }}
                onClick={() => setTokenModalOpen(true)}
              >
                Set Token
              </button>
            )}
          </div>
        </div>
      )}

      <main className="studio-main">
        <Suspense fallback={<div className="panel" style={{ padding: 24 }}>Loading view...</div>}>
          {activeTab === 'mind' && (
            <StudioMindView
              snapshot={snapshot}
              events={events}
              token={token}
              onTickSuccess={handleTickSuccess}
              onOpenChat={() => setChatOpen(true)}
              onOpenOsuDeck={() => setActiveTab('osu')}
            />
          )}
          {activeTab === 'osu' && <OsuGameDeckView token={token} />}
          {activeTab === 'autonomy' && (
            <AutonomySafetyView
              currentLevel={autonomyLevel}
              killSwitch={snapshot?.kill_switch ?? { active: false, reason: '', generation: 0 }}
              token={token}
              onLevelChanged={handleLevelChanged}
              onKillChanged={handleKillChanged}
            />
          )}
          {activeTab === 'memory' && <MemoryAtlasView token={token} />}
          {activeTab === 'neuro' && (
            <NeuroTelemetryView token={token} onOpenOsuDeck={() => setActiveTab('osu')} />
          )}
        </Suspense>
      </main>

      {chatOpen && (
        <Suspense fallback={null}>
          <ChatDrawer open={chatOpen} token={token} onClose={() => setChatOpen(false)} />
        </Suspense>
      )}

      {tokenModalOpen && (
        <div
          className="modal-backdrop"
          onClick={() => setTokenModalOpen(false)}
          role="dialog"
          aria-label="Transport Authentication Token"
        >
          <form
            className="modal-card"
            onClick={(e) => e.stopPropagation()}
            onSubmit={handleSaveToken}
          >
            <div className="panel-title-group">
              <span className="kicker">YUNA_TRANSPORT_TOKEN</span>
              <h2 className="panel-title">Transport Bearer Token</h2>
            </div>
            <p style={{ margin: 0, fontSize: 12.5, color: 'var(--text-secondary)' }}>
              Optional when running locally without <code>YUNA_TRANSPORT_TOKEN</code>. Stored in{' '}
              <code>localStorage</code> and passed as <code>Authorization: Bearer</code> + SSE{' '}
              <code>?token=</code>.
            </p>
            <input
              type="password"
              className="field-input mono"
              placeholder="Paste YUNA_TRANSPORT_TOKEN..."
              value={tokenDraft}
              onChange={(e) => setTokenDraft(e.target.value)}
            />
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => setTokenModalOpen(false)}
              >
                Cancel
              </button>
              <button type="submit" className="btn-primary">
                Save Token
              </button>
            </div>
          </form>
        </div>
      )}
      </div>
    </FaceTrackingProvider>
  );
}

export default App;
