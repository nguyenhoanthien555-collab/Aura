import { useCallback, useEffect, useState } from 'react';
import {
  Cpu,
  Gamepad2,
  Music2,
  Play,
  Radio,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Square,
} from 'lucide-react';
import { ApiError, yunaApi } from '../api/client';
import type {
  HealthResponse,
  NeuroHubSnapshot,
  OsuSimulateRequest,
  OsuSimulationReport,
  OsuStatusResponse,
  ReadyResponse,
  RuntimeResponse,
} from '../types/yuna';

interface NeuroTelemetryViewProps {
  token: string;
}

export function NeuroTelemetryView({ token }: NeuroTelemetryViewProps) {
  const [neuro, setNeuro] = useState<NeuroHubSnapshot | null>(null);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [ready, setReady] = useState<ReadyResponse | null>(null);
  const [runtime, setRuntime] = useState<RuntimeResponse | null>(null);
  const [osuStatus, setOsuStatus] = useState<OsuStatusResponse | null>(null);
  const [osuReport, setOsuReport] = useState<OsuSimulationReport | null>(null);
  const [osuFault, setOsuFault] = useState<NonNullable<OsuSimulateRequest['inject_fault']>>('none');
  const [beatmapPath, setBeatmapPath] = useState('');
  const [showPathLoader, setShowPathLoader] = useState(false);
  const [osuBusy, setOsuBusy] = useState(false);
  const [osuNotice, setOsuNotice] = useState<{ ok: boolean; text: string } | null>(null);

  const [actionName, setActionName] = useState('');
  const [argsJson, setArgsJson] = useState('{}');
  const [dispatching, setDispatching] = useState(false);
  const [dispatchResult, setDispatchResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const loadAll = useCallback(async () => {
    setRefreshing(true);
    try {
      const [n, h, rt, osu] = await Promise.all([
        yunaApi.getNeuroStatus(token).catch(() => null),
        yunaApi.getHealth(token).catch(() => null),
        yunaApi.getRuntime(token).catch(() => null),
        yunaApi.getOsuStatus(token).catch(() => null),
      ]);
      setNeuro(n);
      setHealth(h);
      setRuntime(rt);
      if (osu) {
        setOsuStatus(osu);
        if (osu.last_simulation) {
          setOsuReport(osu.last_simulation);
        }
      }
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

  const handleLoadDemoBeatmap = async () => {
    setOsuBusy(true);
    setOsuNotice(null);
    try {
      const res = await yunaApi.loadOsuBeatmap({ source: 'demo' }, token);
      setOsuNotice({
        ok: true,
        text: `Loaded "${res.beatmap.artist} - ${res.beatmap.title} [${res.beatmap.version}]" (${res.beatmap.total_objects} objects)`,
      });
      await loadAll();
    } catch (err) {
      setOsuNotice({
        ok: false,
        text: err instanceof Error ? err.message : 'Failed to load demo beatmap',
      });
    } finally {
      setOsuBusy(false);
    }
  };

  const handleLoadPathBeatmap = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!beatmapPath.trim()) return;
    setOsuBusy(true);
    setOsuNotice(null);
    try {
      const res = await yunaApi.loadOsuBeatmap({ path: beatmapPath.trim() }, token);
      setOsuNotice({
        ok: true,
        text: `Parsed .osu file: ${res.beatmap.title} (${res.beatmap.circles} circles, ${res.beatmap.sliders} sliders, ${res.beatmap.spinners} spinners)`,
      });
      setShowPathLoader(false);
      await loadAll();
    } catch (err) {
      setOsuNotice({
        ok: false,
        text: err instanceof Error ? err.message : 'Failed to parse .osu file path',
      });
    } finally {
      setOsuBusy(false);
    }
  };

  const handleRunHeadlessTest = async () => {
    setOsuBusy(true);
    setOsuNotice(null);
    try {
      const res = await yunaApi.runOsuSimulation(
        {
          inject_fault: osuFault,
          fault_at_ms: 2000,
          use_demo_if_empty: true,
        },
        token,
      );
      setOsuReport(res.report);
      setOsuNotice({
        ok: true,
        text: res.report.completed
          ? `Headless playtest passed (${res.report.accuracy_pct.toFixed(1)}% · ${res.report.max_combo}x max combo · 0 real OS input)`
          : `Safety guard aborted simulation as expected: ${res.report.aborted_reason ?? 'guard triggered'}`,
      });
      await loadAll();
    } catch (err) {
      setOsuNotice({
        ok: false,
        text: err instanceof Error ? err.message : 'Headless playtest failed',
      });
    } finally {
      setOsuBusy(false);
    }
  };

  const handleStopOsu = async () => {
    setOsuBusy(true);
    setOsuNotice(null);
    try {
      await yunaApi.stopOsuSession(token);
      setOsuNotice({ ok: true, text: 'osu! controller disarmed & all keys released.' });
      await loadAll();
    } catch (err) {
      setOsuNotice({
        ok: false,
        text: err instanceof Error ? err.message : 'Failed to disarm osu! session',
      });
    } finally {
      setOsuBusy(false);
    }
  };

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

      {/* Bottom Full-Width: osu! Deterministic Rust Engine & Headless Test Harness */}
      <section
        className="panel"
        aria-label="osu! Engine and Headless Test"
        style={{ gridColumn: '1 / -1' }}
      >
        <div className="panel-header">
          <div className="panel-title-group">
            <span className="kicker">DETERMINISTIC RUST OSU! ENGINE · HEADLESS VERIFICATION</span>
            <h2 className="panel-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Music2 size={17} color="#9CE2C1" />
              osu! Gameplay Setup &amp; Headless Test
            </h2>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span className={`tag ${osuStatus?.osu_install_detected ? 'mint' : 'amber'}`}>
              {osuStatus?.osu_install_detected ? 'osu!lazer Installed' : 'osu! Not Found'}
            </span>
            <span className={`tag ${osuStatus?.live_window?.focused ? 'violet' : ''}`}>
              Window: {osuStatus?.live_window?.valid ? (osuStatus.live_window.focused ? 'Focused' : 'Detected') : 'Standby'}
            </span>
            <span className={`tag ${osuStatus?.armed ? 'sakura' : 'mint'}`}>
              <ShieldCheck size={11} />
              {osuStatus?.armed ? 'ARMED LIVE' : 'DISARMED (SAFE)'}
            </span>
          </div>
        </div>

        <div className="panel-body" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {/* Beatmap Summary + Headless Action Bar */}
          <div
            style={{
              display: 'flex',
              flexWrap: 'wrap',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 12,
              padding: '12px 14px',
              borderRadius: 12,
              border: '1px solid var(--border-hairline)',
              background: 'var(--bg-sunken)',
            }}
          >
            <div style={{ display: 'flex', flexDirection: 'column', gap: 4, minWidth: 240 }}>
              <span className="kicker">LOADED BEATMAP</span>
              {osuStatus?.loaded_beatmap ? (
                <>
                  <strong style={{ fontSize: 13.5, color: 'var(--text-primary)' }}>
                    {osuStatus.loaded_beatmap.artist} - {osuStatus.loaded_beatmap.title} [
                    {osuStatus.loaded_beatmap.version}]
                  </strong>
                  <div className="thought-tags">
                    <span className="tag violet">
                      {osuStatus.loaded_beatmap.circles} Circles · {osuStatus.loaded_beatmap.sliders}{' '}
                      Sliders · {osuStatus.loaded_beatmap.spinners} Spinner
                    </span>
                    <span className="tag">
                      CS {osuStatus.loaded_beatmap.cs} · AR {osuStatus.loaded_beatmap.ar} · OD{' '}
                      {osuStatus.loaded_beatmap.od}
                    </span>
                    <span className="tag sky">
                      {(osuStatus.loaded_beatmap.duration_ms / 1000).toFixed(1)}s
                    </span>
                  </div>
                </>
              ) : (
                <span style={{ fontSize: 12.5, color: 'var(--text-secondary)' }}>
                  No beatmap loaded yet (clicking Run Headless Playtest auto-loads the built-in calibration map).
                </span>
              )}
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => void handleLoadDemoBeatmap()}
                disabled={osuBusy}
              >
                Load Demo Beatmap
              </button>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => setShowPathLoader((prev) => !prev)}
                disabled={osuBusy}
              >
                {showPathLoader ? 'Hide .osu Path' : 'Load .osu Path'}
              </button>
              <select
                className="field-select"
                aria-label="Headless fault injection mode"
                style={{ width: 'auto', minWidth: 190 }}
                value={osuFault}
                onChange={(e) =>
                  setOsuFault(
                    e.target.value as NonNullable<OsuSimulateRequest['inject_fault']>,
                  )
                }
              >
                <option value="none">Headless: Clean Full Run</option>
                <option value="unfocus">Fault Test: Window Unfocus</option>
                <option value="kill_switch">Fault Test: Kill-Switch</option>
                <option value="stale_frame">Fault Test: Stale Frame (&gt;30ms)</option>
                <option value="emergency_stop">Fault Test: Emergency F9/Esc</option>
              </select>
              <button
                type="button"
                className="btn-primary"
                onClick={() => void handleRunHeadlessTest()}
                disabled={osuBusy}
              >
                <Play size={14} />
                {osuBusy ? 'Running...' : 'Run Headless Playtest'}
              </button>
              <button
                type="button"
                className="icon-btn barge-in-btn"
                onClick={() => void handleStopOsu()}
                disabled={osuBusy}
              >
                <Square size={12} />
                Disarm / Stop
              </button>
            </div>
          </div>

          {showPathLoader && (
            <form
              onSubmit={handleLoadPathBeatmap}
              style={{ display: 'flex', gap: 8, alignItems: 'center' }}
            >
              <input
                type="text"
                className="field-input mono"
                placeholder="Path to a local .osu beatmap file (e.g., D:/osu-songs/map.osu)"
                value={beatmapPath}
                onChange={(e) => setBeatmapPath(e.target.value)}
                aria-label="Local .osu file path"
              />
              <button
                type="submit"
                className="btn-secondary"
                disabled={osuBusy || !beatmapPath.trim()}
              >
                Parse .osu
              </button>
            </form>
          )}

          {osuNotice && (
            <div className={`alert-inline ${osuNotice.ok ? 'mint' : ''}`}>{osuNotice.text}</div>
          )}

          {osuReport && (
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 14 }}>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                <div className="gauge-group-title">Headless Playtest Telemetry</div>
                <div className="telemetry-kv">
                  <div className="kv-cell">
                    <span className="flag-label">Accuracy / Status</span>
                    <span className="flag-val">
                      {osuReport.accuracy_pct.toFixed(1)}% ·{' '}
                      {osuReport.completed ? 'COMPLETED' : 'SAFE ABORT'}
                    </span>
                  </div>
                  <div className="kv-cell">
                    <span className="flag-label">Max Combo / Score</span>
                    <span className="flag-val">
                      {osuReport.max_combo}x · {osuReport.score.toLocaleString()}
                    </span>
                  </div>
                  <div className="kv-cell">
                    <span className="flag-label">Judgements (300/100/50/X)</span>
                    <span className="flag-val">
                      {osuReport.hits_300} / {osuReport.hits_100} / {osuReport.hits_50} /{' '}
                      {osuReport.misses}
                    </span>
                  </div>
                  <div className="kv-cell">
                    <span className="flag-label">Cursor / Z-X Events</span>
                    <span className="flag-val">
                      {osuReport.cursor_moves} moves · {osuReport.key_presses}/
                      {osuReport.key_releases} keys
                    </span>
                  </div>
                </div>
                <div className="thought-tags">
                  <span className={`tag ${osuReport.safety_audit.zero_real_os_input ? 'mint' : 'amber'}`}>
                    Zero Real OS Input: {osuReport.safety_audit.zero_real_os_input ? 'OK' : 'FAIL'}
                  </span>
                  <span className={`tag ${osuReport.safety_audit.cursor_within_viewport ? 'mint' : 'amber'}`}>
                    Viewport Clamped: {osuReport.safety_audit.cursor_within_viewport ? 'OK' : 'FAIL'}
                  </span>
                  <span className={`tag ${osuReport.safety_audit.keys_released_on_exit ? 'mint' : 'amber'}`}>
                    Keys Released: {osuReport.safety_audit.keys_released_on_exit ? 'OK' : 'FAIL'}
                  </span>
                  <span className={`tag ${osuReport.safety_audit.disarmed_by_default ? 'mint' : 'amber'}`}>
                    Disarmed Default: {osuReport.safety_audit.disarmed_by_default ? 'OK' : 'FAIL'}
                  </span>
                </div>
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                <div className="gauge-group-title">
                  Summarized Events &rarr; Yuna Cloud Brain ({osuReport.brain_prompts.length})
                </div>
                <div
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 6,
                    maxHeight: 168,
                    overflowY: 'auto',
                  }}
                >
                  {osuReport.brain_prompts.map((prompt, idx) => (
                    <div
                      key={`${idx}-${prompt.slice(0, 24)}`}
                      className="mono"
                      style={{
                        fontSize: 11.5,
                        padding: '7px 10px',
                        borderRadius: 8,
                        background: 'var(--bg-sunken)',
                        border: '1px solid var(--border-hairline)',
                        color: 'var(--text-secondary)',
                      }}
                    >
                      {prompt}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          <div className="stage-guide-note">
            <strong>Live Play Safety Note:</strong> Detected{' '}
            <code>{osuStatus?.osu_install_path ?? 'osu!lazer'}</code>. When ready for live play,
            open osu! in <strong>Guest / Offline</strong> mode only — pressing{' '}
            <code>F9</code>, <code>Esc</code>, or <code>Ctrl+Shift+Y</code> immediately disarms
            Yuna and releases Z/X keys.
          </div>
        </div>
      </section>
    </div>
  );
}
