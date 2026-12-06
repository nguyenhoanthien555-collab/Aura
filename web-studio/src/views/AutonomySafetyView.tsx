import { useState } from 'react';
import { AlertOctagon, CheckCircle2, ShieldAlert, ShieldCheck } from 'lucide-react';
import { yunaApi } from '../api/client';
import type { AutonomyLevel, KillSignal } from '../types/yuna';

interface AutonomySafetyViewProps {
  currentLevel: AutonomyLevel;
  killSwitch: KillSignal;
  token: string;
  onLevelChanged: (level: AutonomyLevel) => void;
  onKillChanged: (kill: KillSignal) => void;
}

interface LevelMeta {
  level: AutonomyLevel;
  name: string;
  summary: string;
  speech: string;
  safeRead: string;
  sensitive: string;
  dangerous: string;
}

const LEVELS: LevelMeta[] = [
  {
    level: 'L0',
    name: 'Observe Only',
    summary: 'Silent monitoring. Zero proactive speech and zero autonomous tool execution.',
    speech: 'Blocked',
    safeRead: 'Blocked',
    sensitive: 'Blocked',
    dangerous: 'Blocked',
  },
  {
    level: 'L1',
    name: 'Companion Default',
    summary: 'Proactive speech allowed when unsuppressed, plus Safe Read-Only tools.',
    speech: 'Allowed',
    safeRead: 'Auto-Run',
    sensitive: 'Blocked',
    dangerous: 'Blocked',
  },
  {
    level: 'L2',
    name: 'Co-Pilot',
    summary: 'Proposes Safe & Sensitive actions; Sensitive tools pause for explicit confirmation.',
    speech: 'Allowed',
    safeRead: 'Auto-Run',
    sensitive: 'Confirm',
    dangerous: 'Blocked',
  },
  {
    level: 'L3',
    name: 'Trusted Workflow',
    summary: 'Auto-executes allowlisted Safe & Sensitive tools; Dangerous tools still blocked.',
    speech: 'Allowed',
    safeRead: 'Auto-Run',
    sensitive: 'Auto-Run',
    dangerous: 'Blocked',
  },
  {
    level: 'L4',
    name: 'Full Companion',
    summary: 'Full autonomous execution within ToolPolicy allowlist and active Kill-Switch.',
    speech: 'Allowed',
    safeRead: 'Auto-Run',
    sensitive: 'Auto-Run',
    dangerous: 'Confirm',
  },
];

export function AutonomySafetyView({
  currentLevel,
  killSwitch,
  token,
  onLevelChanged,
  onKillChanged,
}: AutonomySafetyViewProps) {
  const [busyLevel, setBusyLevel] = useState(false);
  const [busyKill, setBusyKill] = useState(false);
  const [reasonInput, setReasonInput] = useState('operator_studio_panic');
  const [statusNote, setStatusNote] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const activeIndex = LEVELS.findIndex((item) => item.level === currentLevel);
  const activeMeta = LEVELS[activeIndex >= 0 ? activeIndex : 1];

  const handleSelectLevel = async (level: AutonomyLevel) => {
    setBusyLevel(true);
    setErrorMsg(null);
    setStatusNote(null);
    try {
      const resp = await yunaApi.setAutonomyLevel(level, token);
      onLevelChanged(resp.autonomy_level);
      setStatusNote(`Dial updated to ${resp.autonomy_level}: ${resp.label}`);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to update autonomy level');
    } finally {
      setBusyLevel(false);
    }
  };

  const handleToggleKill = async () => {
    setBusyKill(true);
    setErrorMsg(null);
    setStatusNote(null);
    try {
      const nextActive = !killSwitch.active;
      const resp = await yunaApi.setKillSwitch(
        nextActive
          ? { active: true, reason: reasonInput.trim() || 'operator_studio_panic' }
          : { active: false, action: 'reset' },
        token,
      );
      onKillChanged(resp.kill_switch);
      setStatusNote(
        resp.kill_switch.active
          ? `Kill-Switch engaged (gen #${resp.kill_switch.generation})`
          : `Kill-Switch reset (gen #${resp.kill_switch.generation})`,
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to toggle kill-switch');
    } finally {
      setBusyKill(false);
    }
  };

  // Arc dial geometry (-135deg to +135deg across L0..L4)
  const angleDeg = -135 + (Math.max(0, activeIndex) / 4) * 270;
  const polarToXY = (deg: number, r: number) => {
    const rad = ((deg - 90) * Math.PI) / 180;
    return {
      x: 130 + r * Math.cos(rad),
      y: 130 + r * Math.sin(rad),
    };
  };

  return (
    <div className="autonomy-layout">
      {/* Tactile L0-L4 Autonomy Dial */}
      <section className="panel" aria-label="Autonomy Level Dial">
        <div className="panel-header">
          <div className="panel-title-group">
            <span className="kicker">YUNA-AGENT POLICY DIAL</span>
            <h2 className="panel-title">Autonomy Level (L0–L4)</h2>
          </div>
          <span className="tag violet">POST /api/autonomy/level</span>
        </div>

        <div className="panel-body">
          <div className="dial-stage">
            {/* Interactive Rotary SVG Dial */}
            <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 8 }}>
              <svg width="260" height="245" viewBox="0 0 260 245" role="img" aria-label={`Autonomy dial at ${currentLevel}`}>
                <defs>
                  <linearGradient id="dialArcGrad" x1="25" y1="200" x2="235" y2="40" gradientUnits="userSpaceOnUse">
                    <stop offset="0%" stopColor="#8AB3DA" />
                    <stop offset="50%" stopColor="#B79EEB" />
                    <stop offset="100%" stopColor="#D99BBE" />
                  </linearGradient>
                </defs>

                {/* Base outer track */}
                <path
                  d="M 55 205 A 106 106 0 1 1 205 205"
                  fill="none"
                  stroke="#3D374D"
                  strokeWidth="10"
                  strokeLinecap="round"
                />

                {/* Active arc */}
                <path
                  d="M 55 205 A 106 106 0 1 1 205 205"
                  fill="none"
                  stroke="url(#dialArcGrad)"
                  strokeWidth="10"
                  strokeLinecap="round"
                  strokeDasharray="499"
                  strokeDashoffset={499 - (Math.max(0, activeIndex) / 4) * 499}
                />

                {/* Step detents */}
                {LEVELS.map((meta, idx) => {
                  const deg = -135 + (idx / 4) * 270;
                  const tickPt = polarToXY(deg, 106);
                  const labelPt = polarToXY(deg, 82);
                  const isActive = meta.level === currentLevel;
                  return (
                    <g
                      key={meta.level}
                      onClick={() => !busyLevel && void handleSelectLevel(meta.level)}
                      style={{ cursor: 'pointer' }}
                    >
                      <circle
                        cx={tickPt.x}
                        cy={tickPt.y}
                        r={isActive ? 7.5 : 5}
                        fill={isActive ? '#F2EEF9' : '#171421'}
                        stroke={isActive ? '#B79EEB' : '#6A6284'}
                        strokeWidth="2"
                      />
                      <text
                        x={labelPt.x}
                        y={labelPt.y + 4}
                        textAnchor="middle"
                        fill={isActive ? '#F2EEF9' : '#847C9C'}
                        fontSize="12"
                        fontWeight={isActive ? '700' : '600'}
                        fontFamily="JetBrains Mono, monospace"
                      >
                        {meta.level}
                      </text>
                    </g>
                  );
                })}

                {/* Center rotary hub */}
                <circle cx="130" cy="130" r="46" fill="#171421" stroke="#3D374D" strokeWidth="1.5" />
                <g transform={`rotate(${angleDeg} 130 130)`}>
                  <line x1="130" y1="84" x2="130" y2="66" stroke="#B79EEB" strokeWidth="3" strokeLinecap="round" />
                  <circle cx="130" cy="64" r="3.8" fill="#D99BBE" />
                </g>
                <text
                  x="130"
                  y="131"
                  textAnchor="middle"
                  fill="#F2EEF9"
                  fontSize="24"
                  fontWeight="800"
                  fontFamily="Manrope, sans-serif"
                >
                  {currentLevel}
                </text>
                <text
                  x="130"
                  y="150"
                  textAnchor="middle"
                  fill="#8AB3DA"
                  fontSize="10"
                  fontFamily="JetBrains Mono, monospace"
                >
                  {activeMeta.name.toUpperCase()}
                </text>
              </svg>
            </div>

            {/* Step Selector Rail */}
            <div className="level-list">
              {LEVELS.map((item) => {
                const active = item.level === currentLevel;
                return (
                  <button
                    key={item.level}
                    type="button"
                    className={`level-row ${active ? 'active' : ''}`}
                    disabled={busyLevel}
                    onClick={() => void handleSelectLevel(item.level)}
                  >
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                        <span className="mono" style={{ fontWeight: 700, color: active ? 'var(--accent-violet)' : 'var(--text-primary)' }}>
                          {item.level}
                        </span>
                        <span style={{ fontWeight: 700, fontSize: 13.5 }}>{item.name}</span>
                      </div>
                      <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                        {item.summary}
                      </span>
                    </div>
                    {active && <CheckCircle2 size={18} color="#B79EEB" style={{ flexShrink: 0 }} />}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="permission-matrix">
            <div className="perm-cell">
              <span className="flag-label">Proactive Speech</span>
              <span className="flag-val">{activeMeta.speech}</span>
            </div>
            <div className="perm-cell">
              <span className="flag-label">Safe Read-Only</span>
              <span className="flag-val">{activeMeta.safeRead}</span>
            </div>
            <div className="perm-cell">
              <span className="flag-label">Sensitive Tools</span>
              <span className="flag-val">{activeMeta.sensitive}</span>
            </div>
            <div className="perm-cell">
              <span className="flag-label">Dangerous Tools</span>
              <span className="flag-val">{activeMeta.dangerous}</span>
            </div>
          </div>

          {statusNote && (
            <div className="alert-inline mint" style={{ marginTop: 14 }}>
              {statusNote}
            </div>
          )}
          {errorMsg && (
            <div className="alert-inline" style={{ marginTop: 14 }}>
              {errorMsg}
            </div>
          )}
        </div>
      </section>

      {/* Global Kill-Switch Panic Console */}
      <section className="panel kill-console" aria-label="Global Kill-Switch Console">
        <div className="panel-header">
          <div className="panel-title-group">
            <span className="kicker" style={{ color: 'var(--accent-danger)' }}>
              EMERGENCY CIRCUIT BREAKER
            </span>
            <h2 className="panel-title">Global Kill-Switch</h2>
          </div>
          <span className={`tag ${killSwitch.active ? 'danger' : 'mint'}`}>
            {killSwitch.active ? 'ENGAGED' : 'ARMED'} · GEN #{killSwitch.generation}
          </span>
        </div>

        <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div className="panic-pad">
            {killSwitch.active ? (
              <ShieldAlert size={40} color="#EC6F88" />
            ) : (
              <ShieldCheck size={40} color="#7AD0A7" />
            )}

            <div>
              <div style={{ fontSize: 17, fontWeight: 800, marginBottom: 4 }}>
                {killSwitch.active
                  ? 'All Autonomy Halted (< 5ms Watch Broadcast)'
                  : 'Autonomy Circuit Healthy'}
              </div>
              <p style={{ margin: 0, fontSize: 12.5, color: 'var(--text-secondary)' }}>
                {killSwitch.active
                  ? `Active reason: "${killSwitch.reason || 'api_panic_kill'}". InnerMindEngine, ToolPolicy, and Neuro-SDK outbound dispatch are locked.`
                  : 'Pressing Engage immediately halts proactive ticks, tool execution, and Neuro-SDK game actions across all tasks.'}
              </p>
            </div>

            <button
              type="button"
              className={`panic-button ${killSwitch.active ? 'active' : ''}`}
              disabled={busyKill}
              onClick={() => void handleToggleKill()}
            >
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                <AlertOctagon size={18} />
                {busyKill
                  ? 'Applying...'
                  : killSwitch.active
                    ? 'Reset Kill-Switch & Resume'
                    : 'ENGAGE KILL-SWITCH'}
              </span>
            </button>

            <div className="kbd-hint">
              Global hotkey:
              <span className="kbd">Ctrl</span>+<span className="kbd">Shift</span>+
              <span className="kbd">Y</span>
            </div>
          </div>

          <div>
            <label
              htmlFor="kill-reason-input"
              className="flag-label"
              style={{ display: 'block', marginBottom: 6 }}
            >
              Panic Reason Tag
            </label>
            <input
              id="kill-reason-input"
              type="text"
              className="field-input mono"
              value={reasonInput}
              onChange={(e) => setReasonInput(e.target.value)}
              placeholder="operator_studio_panic"
            />
          </div>
        </div>
      </section>
    </div>
  );
}
