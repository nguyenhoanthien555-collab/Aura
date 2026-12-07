import { useCallback, useEffect, useState } from 'react';
import { Cpu, Gamepad2, Music2, Play, Radio, RefreshCw, ShieldAlert } from 'lucide-react';
import { ApiError, yunaApi } from '../api/client';
import type {
  HealthResponse,
  NeuroHubSnapshot,
  ReadyResponse,
  RuntimeResponse,
} from '../types/yuna';

interface NeuroTelemetryViewProps {
  token: string;
  onOpenOsuDeck?: () => void;
}

export function NeuroTelemetryView({ token, onOpenOsuDeck }: NeuroTelemetryViewProps) {
  const [neuro, setNeuro] = useState<NeuroHubSnapshot | null>(null);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [ready, setReady] = useState<ReadyResponse | null>(null);
  const [runtime, setRuntime] = useState<RuntimeResponse | null>(null);

  const [actionName, setActionName] = useState('');
  const [argsJson, setArgsJson] = useState('{}');
  const [dispatching, setDispatching] = useState(false);
  const [dispatchResult, setDispatchResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const loadAll = useCallback(async () => {
    setRefreshing(true);
    try {
      const [n, h, rt] = await Promise.all([
        yunaApi.getNeuroStatus(token).catch(() => null),
        yunaApi.getHealth(token).catch(() => null),
        yunaApi.getRuntime(token).catch(() => null),
      ]);
      setNeuro(n);
      setHealth(h);
      setRuntime(rt);
      if (n && n.registered_actions.length > 0 && !actionName) {
        setActionName(n.registered_actions[0].name);
      }
      try {
        const rd = await yunaApi.getReady(token);
        setReady(rd);
      } catch (err) {
        if (err instanceof ApiError) {
          setReady({ ready: false, llm_provider: 'unavailable', problems: [err.message] });
        }
      }
    } finally {
      setRefreshing(false);
    }
  }, [actionName, token]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleDispatch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!actionName.trim()) return;
    setDispatching(true);
    setDispatchResult(null);

    let parsedArgs: unknown = undefined;
    const raw = argsJson.trim();
    if (raw && raw !== '{}') {
      try {
        parsedArgs = JSON.parse(raw);
      } catch {
        setDispatchResult({ ok: false, text: 'Arguments must be valid JSON.' });
        setDispatching(false);
        return;
      }
    } else if (raw === '{}') {
      parsedArgs = {};
    }

    try {
      const resp = await yunaApi.dispatchNeuroAction(actionName.trim(), parsedArgs, token);
      setDispatchResult({
        ok: true,
        text: `Dispatched ${resp.dispatched.data.name} (id=${resp.dispatched.data.id})`,
      });
      await loadAll();
    } catch (err) {
      setDispatchResult({
        ok: false,
        text: err instanceof Error ? err.message : 'Dispatch failed',
      });
    } finally {
      setDispatching(false);
    }
  };

  return (
    <div className="neuro-layout">
      {onOpenOsuDeck && (
        <section
          className="panel"
          aria-label="osu! Game Deck Shortcut"
          style={{ gridColumn: '1 / -1' }}
        >
          <div className="panel-body" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', padding: '12px 18px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <Music2 size={17} color="#9CE2C1" />
              <span style={{ fontSize: 13.5, color: 'var(--text-primary)' }}>
                <strong>osu! &amp; Tìm Bài Hát</strong> đã được chuyển sang tab riêng để thao tác nhanh khi đang stream.
              </span>
            </div>
            <button type="button" className="btn-primary" style={{ padding: '7px 14px', fontSize: 12.5 }} onClick={onOpenOsuDeck}>
              Mở Tab osu! &amp; Chọn Bài
            </button>
          </div>
        </section>
      )}

      {/* Left: VedalAI/neuro-sdk Bridge & Manual Dispatch */}
      <section className="panel" aria-label="Neuro-SDK Bridge">
        <div className="panel-header">
          <div className="panel-title-group">
            <span className="kicker">VEDALAI / NEURO-SDK · WS /ws/neuro</span>
            <h2 className="panel-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Gamepad2 size={17} color="#B79EEB" />
              Neuro-SDK Game Bridge
            </h2>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span className={`tag ${neuro?.connected ? 'mint' : 'amber'}`}>
              <Radio size={11} />
              {neuro?.connected ? `${neuro.game || 'Game'} · ${neuro.session_state}` : 'Disconnected'}
            </span>
            <button type="button" className="icon-btn" onClick={() => void loadAll()} disabled={refreshing}>
              <RefreshCw size={13} />
              Refresh
            </button>
          </div>
        </div>

        <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          {neuro?.pending_force && (
            <div className="alert-inline" style={{ borderColor: 'rgba(217, 155, 190, 0.5)', background: 'rgba(217, 155, 190, 0.12)', color: '#FCE7F2' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, marginBottom: 4 }}>
                <strong style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                  <ShieldAlert size={14} />
                  FORCED ACTION REQUEST ({neuro.pending_force.priority.toUpperCase()})
                </strong>
                <span className="tag sakura">
                  {neuro.pending_force.ephemeral_context ? 'ephemeral' : 'persistent'}
                </span>
              </div>
              <div style={{ fontSize: 12.5 }}>{neuro.pending_force.query}</div>
              <div className="thought-tags" style={{ marginTop: 6 }}>
                {neuro.pending_force.action_names.map((name) => (
                  <button
                    key={name}
                    type="button"
                    className="tag violet"
                    onClick={() => setActionName(name)}
                    style={{ cursor: 'pointer' }}
                  >
                    force: {name}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Registered Action Schemas */}
          <div>
            <div className="gauge-group-title">
              Registered Actions ({neuro?.registered_actions.length ?? 0})
            </div>
            {!neuro || neuro.registered_actions.length === 0 ? (
              <div className="empty-state">
                No game actions registered yet. Connect a Neuro-SDK client to <code>/ws/neuro</code>.
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {neuro.registered_actions.map((act) => (
                  <div key={act.name} className="action-card">
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                      <span className="mono" style={{ fontWeight: 700, color: 'var(--accent-violet)' }}>
                        {act.name}
                      </span>
                      <button
                        type="button"
                        className="btn-secondary"
                        style={{ padding: '4px 9px', fontSize: 11.5 }}
                        onClick={() => setActionName(act.name)}
                      >
                        Load in Dispatch
                      </button>
                    </div>
                    <div style={{ fontSize: 12.5, color: 'var(--text-secondary)' }}>{act.description}</div>
                    {act.schema && (
                      <pre
                        className="mono"
                        style={{
                          margin: 0,
                          padding: 8,
                          borderRadius: 6,
                          background: 'var(--bg-panel)',
                          fontSize: 11,
                          overflowX: 'auto',
                          color: 'var(--text-muted)',
                        }}
                      >
                        {JSON.stringify(act.schema, null, 2)}
                      </pre>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Manual Dispatch Test Panel */}
          <form
            onSubmit={handleDispatch}
            style={{
              padding: 14,
              borderRadius: 12,
              border: '1px solid var(--border-hairline)',
              background: 'var(--bg-sunken)',
              display: 'flex',
              flexDirection: 'column',
              gap: 10,
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span className="kicker">MANUAL DISPATCH TEST</span>
              <span className="tag sky">POST /api/world/neuro/dispatch</span>
            </div>
            <input
              type="text"
              className="field-input mono"
              placeholder="Action name (e.g., attack_target)"
              value={actionName}
              onChange={(e) => setActionName(e.target.value)}
              aria-label="Neuro action name"
            />
            <textarea
              rows={3}
              className="field-textarea"
              value={argsJson}
              onChange={(e) => setArgsJson(e.target.value)}
              aria-label="Neuro action JSON arguments"
            />
            <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
              <button type="submit" className="btn-primary" disabled={dispatching || !actionName.trim()}>
                <Play size={14} />
                {dispatching ? 'Dispatching...' : 'Dispatch Action'}
              </button>
            </div>
            {dispatchResult && (
              <div className={`alert-inline ${dispatchResult.ok ? 'mint' : ''}`}>
                {dispatchResult.text}
              </div>
            )}
          </form>

          {/* Recent Events */}
          {neuro && neuro.recent_events.length > 0 && (
            <div>
              <div className="gauge-group-title">Recent Protocol Events</div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxHeight: 160, overflowY: 'auto' }}>
                {[...neuro.recent_events].reverse().map((ev, idx) => (
                  <div
                    key={`${ev.timestamp_ms}-${idx}`}
                    className="mono"
                    style={{
                      fontSize: 11.5,
                      padding: '6px 10px',
                      borderRadius: 8,
                      background: 'var(--bg-sunken)',
                      border: '1px solid var(--border-hairline)',
                    }}
                  >
                    <span style={{ color: 'var(--accent-sky)' }}>[{ev.kind}]</span>{' '}
                    <span style={{ color: 'var(--text-secondary)' }}>{JSON.stringify(ev.detail)}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </section>

      {/* Right: LLM & Runtime Telemetry */}
      <section className="panel" aria-label="LLM and Runtime Telemetry">
        <div className="panel-header">
          <div className="panel-title-group">
            <span className="kicker">RUST-FIRST TRANSPORT HEALTH</span>
            <h2 className="panel-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Cpu size={17} color="#8AB3DA" />
              LLM &amp; Runtime Telemetry
            </h2>
          </div>
          <span className={`tag ${ready?.ready ? 'mint' : 'amber'}`}>
            {ready?.ready ? 'READY' : 'DEGRADED'}
          </span>
        </div>

        <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div className="telemetry-kv">
            <div className="kv-cell">
              <span className="flag-label">Runtime</span>
              <span className="flag-val">{runtime?.runtime ?? '—'}</span>
            </div>
            <div className="kv-cell">
              <span className="flag-label">Version / Uptime</span>
              <span className="flag-val">
                {health ? `v${health.version} · ${Math.round(health.uptime_seconds)}s` : '—'}
              </span>
            </div>
            <div className="kv-cell">
              <span className="flag-label">Primary Provider</span>
              <span className="flag-val">
                {runtime ? `${runtime.provider.id} (${runtime.provider.model})` : '—'}
              </span>
            </div>
            <div className="kv-cell">
              <span className="flag-label">Fallback</span>
              <span className="flag-val">
                {runtime?.fallback ? `${runtime.fallback.id} (${runtime.fallback.model})` : 'none'}
              </span>
            </div>
          </div>

          {ready && !ready.ready && ready.problems.length > 0 && (
            <div className="alert-inline">
              Readiness check: {ready.problems.join(', ')}
            </div>
          )}

          <div>
            <div className="gauge-group-title">Brain &amp; Agent Subsystems</div>
            <div className="thought-tags">
              <span className={`tag ${runtime?.brain.enabled ? 'mint' : ''}`}>
                NativeBrain: {runtime?.brain.enabled ? 'ON' : 'OFF'}
              </span>
              <span className={`tag ${runtime?.brain.memory_recall_enabled ? 'mint' : ''}`}>
                FTS5 Recall: {runtime?.brain.memory_recall_enabled ? 'ON' : 'OFF'}
              </span>
              <span className={`tag ${runtime?.agent.enabled ? 'mint' : ''}`}>
                TaskRuntime: {runtime?.agent.enabled ? 'ON' : 'OFF'}
              </span>
              <span className={`tag ${runtime?.provider.vision ? 'sky' : ''}`}>
                Vision: {runtime?.provider.vision ? 'ENABLED' : 'DISABLED'}
              </span>
            </div>
          </div>

          {runtime && runtime.agent.allowed_tools.length > 0 && (
            <div>
              <div className="gauge-group-title">Allowed Native Agent Tools</div>
              <div className="thought-tags">
                {runtime.agent.allowed_tools.map((tool) => (
                  <span key={tool} className="tag violet">
                    {tool}
                  </span>
                ))}
              </div>
            </div>
          )}

          {runtime && (
            <div>
              <div className="gauge-group-title">Rust-Native Route Ownership</div>
              <div className="thought-tags">
                {runtime.ownership.rust_native.map((route) => (
                  <span key={route} className="tag">
                    {route}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
