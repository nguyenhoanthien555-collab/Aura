import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  BookOpen,
  CalendarClock,
  GitBranch,
  History,
  Layers,
  RefreshCw,
  Save,
  Search,
  Sparkles,
} from 'lucide-react';
import { ApiError, yunaApi } from '../api/client';
import type {
  CoreBlock,
  DailyDigest,
  DiaryEntry,
  GoalSeed,
  SubgraphTriple,
  TemporalRelation,
} from '../types/yuna';

interface MemoryAtlasViewProps {
  token: string;
}

type EditMode = 'content' | 'append' | 'replace';
type DiaryTab = 'entries' | 'digests' | 'seeds';

interface NodePos {
  name: string;
  x: number;
  y: number;
}

function layoutGraphNodes(triples: SubgraphTriple[]): Record<string, NodePos> {
  const names: string[] = [];
  const degree: Record<string, number> = {};
  for (const t of triples) {
    if (!names.includes(t.source)) names.push(t.source);
    if (!names.includes(t.target)) names.push(t.target);
    degree[t.source] = (degree[t.source] ?? 0) + 1;
    degree[t.target] = (degree[t.target] ?? 0) + 1;
  }

  // Place highest-degree hub near center, others on balanced elliptical orbit
  const sorted = [...names].sort((a, b) => (degree[b] ?? 0) - (degree[a] ?? 0));
  const out: Record<string, NodePos> = {};
  const cx = 340;
  const cy = 190;

  if (sorted.length === 1) {
    out[sorted[0]] = { name: sorted[0], x: cx, y: cy };
    return out;
  }

  if (sorted.length > 3) {
    out[sorted[0]] = { name: sorted[0], x: cx, y: cy };
    const ring = sorted.slice(1);
    ring.forEach((name, i) => {
      const angle = (i / ring.length) * Math.PI * 2 - Math.PI / 2;
      const rx = 225;
      const ry = 128;
      out[name] = {
        name,
        x: cx + Math.cos(angle) * rx,
        y: cy + Math.sin(angle) * ry,
      };
    });
  } else {
    sorted.forEach((name, i) => {
      const angle = (i / Math.max(1, sorted.length)) * Math.PI * 2 - Math.PI / 2;
      out[name] = {
        name,
        x: cx + Math.cos(angle) * 165,
        y: cy + Math.sin(angle) * 105,
      };
    });
  }

  return out;
}

export function MemoryAtlasView({ token }: MemoryAtlasViewProps) {
  // Core blocks state
  const [blocksEnabled, setBlocksEnabled] = useState(true);
  const [blocks, setBlocks] = useState<CoreBlock[]>([]);
  const [selectedKey, setSelectedKey] = useState<string>('');
  const [editMode, setEditMode] = useState<EditMode>('content');
  const [draftContent, setDraftContent] = useState('');
  const [appendText, setAppendText] = useState('');
  const [oldText, setOldText] = useState('');
  const [newText, setNewText] = useState('');
  const [savingBlock, setSavingBlock] = useState(false);
  const [blockMessage, setBlockMessage] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);

  // Temporal graph state
  const [graphEnabled, setGraphEnabled] = useState(true);
  const [triples, setTriples] = useState<SubgraphTriple[]>([]);
  const [historyRows, setHistoryRows] = useState<TemporalRelation[] | null>(null);
  const [entitiesFilter, setEntitiesFilter] = useState('');
  const [validAtFilter, setValidAtFilter] = useState('');
  const [knownAtFilter, setKnownAtFilter] = useState('');
  const [selectedTriple, setSelectedTriple] = useState<SubgraphTriple | null>(null);
  const [nodePositions, setNodePositions] = useState<Record<string, NodePos>>({});
  const [graphError, setGraphError] = useState<string | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);
  const draggingNodeRef = useRef<string | null>(null);

  // Diary & Goal seeds state
  const [diaryEnabled, setDiaryEnabled] = useState(true);
  const [entries, setEntries] = useState<DiaryEntry[]>([]);
  const [digests, setDigests] = useState<DailyDigest[]>([]);
  const [goalSeeds, setGoalSeeds] = useState<GoalSeed[]>([]);
  const [diaryTab, setDiaryTab] = useState<DiaryTab>('entries');
  const [diaryError, setDiaryError] = useState<string | null>(null);

  const selectedBlock = useMemo(
    () => blocks.find((b) => b.label === selectedKey) ?? blocks[0] ?? null,
    [blocks, selectedKey],
  );

  const loadCoreBlocks = useCallback(async () => {
    try {
      const resp = await yunaApi.getCoreBlocks(token);
      setBlocksEnabled(resp.enabled);
      setBlocks(resp.blocks);
      if (resp.blocks.length > 0) {
        setSelectedKey((prev) => {
          const exists = resp.blocks.some((b) => b.label === prev);
          const nextKey = exists ? prev : resp.blocks[0].label;
          const target = resp.blocks.find((b) => b.label === nextKey);
          if (target) setDraftContent(target.content);
          return nextKey;
        });
      }
    } catch (err) {
      setBlockMessage({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Failed to load core blocks',
      });
    }
  }, [token]);

  const loadGraph = useCallback(
    async (overrides?: { entities?: string; validAt?: string; knownAt?: string }) => {
      setGraphError(null);
      setHistoryRows(null);
      try {
        const resp = await yunaApi.getTemporalGraph(
          {
            entities: overrides?.entities ?? entitiesFilter,
            valid_at: overrides?.validAt ?? validAtFilter,
            known_at: overrides?.knownAt ?? knownAtFilter,
            limit: 60,
          },
          token,
        );
        setGraphEnabled(resp.enabled);
        const rows = resp.triples ?? [];
        setTriples(rows);
        setNodePositions(layoutGraphNodes(rows));
        setSelectedTriple(rows[0] ?? null);
      } catch (err) {
        setGraphError(err instanceof Error ? err.message : 'Failed to query temporal graph');
      }
    },
    [entitiesFilter, knownAtFilter, token, validAtFilter],
  );

  const loadDiary = useCallback(async () => {
    setDiaryError(null);
    try {
      const resp = await yunaApi.getDiary({ limit: 20, digest_limit: 7, seed_limit: 12 }, token);
      setDiaryEnabled(resp.enabled);
      setEntries(resp.entries);
      setDigests(resp.digests);
      setGoalSeeds(resp.pending_goal_seeds);
    } catch (err) {
      setDiaryError(err instanceof Error ? err.message : 'Failed to load diary');
    }
  }, [token]);

  useEffect(() => {
    void loadCoreBlocks();
    void loadGraph();
    void loadDiary();
  }, [loadCoreBlocks, loadGraph, loadDiary]);

  const handleSelectBlock = (block: CoreBlock) => {
    setSelectedKey(block.label);
    setDraftContent(block.content);
    setBlockMessage(null);
  };

  const handleSaveBlock = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedBlock) return;
    setSavingBlock(true);
    setBlockMessage(null);
    try {
      const payload =
        editMode === 'content'
          ? { content: draftContent }
          : editMode === 'append'
            ? { append: appendText }
            : { old_text: oldText, new_text: newText };

      const resp = await yunaApi.updateCoreBlock(selectedBlock.label, payload, token);
      setBlocks((prev) => prev.map((b) => (b.label === resp.block.label ? resp.block : b)));
      setDraftContent(resp.block.content);
      if (editMode === 'append') setAppendText('');
      if (editMode === 'replace') {
        setOldText('');
        setNewText('');
      }
      setBlockMessage({
        kind: 'ok',
        text: `Saved '${resp.block.label}' (${resp.block.char_count}/${resp.block.char_limit} chars)`,
      });
    } catch (err) {
      const detail =
        err instanceof ApiError
          ? `${err.code}: ${err.message}`
          : err instanceof Error
            ? err.message
            : 'Update failed';
      setBlockMessage({ kind: 'err', text: detail });
    } finally {
      setSavingBlock(false);
    }
  };

  const handleLoadRelationHistory = async (triple: SubgraphTriple) => {
    setGraphError(null);
    try {
      const resp = await yunaApi.getTemporalGraph(
        {
          history_source: triple.source,
          history_relation: triple.relation,
        },
        token,
      );
      setHistoryRows(resp.history ?? []);
    } catch (err) {
      setGraphError(err instanceof Error ? err.message : 'History lookup failed');
    }
  };

  const handleSvgPointerMove = (e: React.PointerEvent<SVGSVGElement>) => {
    const dragging = draggingNodeRef.current;
    if (!dragging || !svgRef.current) return;
    const rect = svgRef.current.getBoundingClientRect();
    const x = Math.max(48, Math.min(632, ((e.clientX - rect.left) / rect.width) * 680));
    const y = Math.max(36, Math.min(344, ((e.clientY - rect.top) / rect.height) * 380));
    setNodePositions((prev) => ({
      ...prev,
      [dragging]: { name: dragging, x, y },
    }));
  };

  const stopDragging = () => {
    draggingNodeRef.current = null;
  };

  return (
    <div className="memory-layout">
      {/* Top: Letta Core Memory Blocks Live Editor */}
      <section className="panel" aria-label="Letta Core Memory Blocks">
        <div className="panel-header">
          <div className="panel-title-group">
            <span className="kicker">LETTA CORE MEMORY · SECRETSANITIZER GUARDED</span>
            <h2 className="panel-title">Core Memory Blocks</h2>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span className={`tag ${blocksEnabled ? 'mint' : 'amber'}`}>
              {blocksEnabled ? `${blocks.length} blocks online` : 'YUNA_MIND_DB disabled'}
            </span>
            <button type="button" className="icon-btn" onClick={() => void loadCoreBlocks()}>
              <RefreshCw size={13} />
              Refresh
            </button>
          </div>
        </div>

        {blocks.length === 0 ? (
          <div className="panel-body">
            <div className="empty-state">
              {blocksEnabled
                ? 'No Core Memory Blocks present in SQLite yet.'
                : 'Core Memory Store is not configured on this yuna-transport instance (set YUNA_MIND_DB).'}
            </div>
          </div>
        ) : (
          <div className="core-blocks-grid">
            <div className="block-sidebar" role="tablist" aria-label="Core Memory Block List">
              {blocks.map((block) => {
                const active = selectedBlock?.label === block.label;
                const ratio = block.char_limit > 0 ? block.char_count / block.char_limit : 0;
                return (
                  <button
                    key={block.label}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    className={`block-tab ${active ? 'active' : ''}`}
                    onClick={() => handleSelectBlock(block)}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                      <span className="mono" style={{ fontSize: 12, fontWeight: 700, color: active ? 'var(--accent-violet)' : 'var(--text-primary)' }}>
                        {block.label}
                      </span>
                      <span className="mono" style={{ fontSize: 10.5, color: 'var(--text-muted)' }}>
                        {block.char_count}/{block.char_limit}
                      </span>
                    </div>
                    <div className="gauge-track" style={{ height: 4 }}>
                      <div
                        className="gauge-fill-unit"
                        style={{
                          width: `${Math.min(100, ratio * 100).toFixed(1)}%`,
                          background: ratio > 0.85 ? '#EC6F88' : '#B79EEB',
                        }}
                      />
                    </div>
                  </button>
                );
              })}
            </div>

            {selectedBlock && (
              <form className="panel-body" onSubmit={handleSaveBlock} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, flexWrap: 'wrap' }}>
                  <div>
                    <div className="mono" style={{ fontSize: 13.5, fontWeight: 700 }}>
                      {selectedBlock.label}
                    </div>
                    <div style={{ fontSize: 12.5, color: 'var(--text-secondary)', marginTop: 2 }}>
                      {selectedBlock.description}
                    </div>
                  </div>
                  <div style={{ display: 'flex', gap: 4, background: 'var(--bg-sunken)', padding: 3, borderRadius: 8, border: '1px solid var(--border-hairline)' }}>
                    {(['content', 'append', 'replace'] as EditMode[]).map((mode) => (
                      <button
                        key={mode}
                        type="button"
                        className={`nav-tab ${editMode === mode ? 'active' : ''}`}
                        style={{ padding: '4px 10px', fontSize: 11.5 }}
                        onClick={() => setEditMode(mode)}
                      >
                        {mode === 'content' ? 'Replace All' : mode === 'append' ? 'Append' : 'Find & Replace'}
                      </button>
                    ))}
                  </div>
                </div>

                {editMode === 'content' && (
                  <textarea
                    rows={7}
                    className="field-textarea"
                    value={draftContent}
                    onChange={(e) => setDraftContent(e.target.value)}
                    aria-label="Core block content editor"
                  />
                )}

                {editMode === 'append' && (
                  <textarea
                    rows={4}
                    className="field-textarea"
                    placeholder="Text to append cleanly to this core block..."
                    value={appendText}
                    onChange={(e) => setAppendText(e.target.value)}
                    aria-label="Append snippet"
                  />
                )}

                {editMode === 'replace' && (
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                    <textarea
                      rows={4}
                      className="field-textarea"
                      placeholder="Exact old_text to replace..."
                      value={oldText}
                      onChange={(e) => setOldText(e.target.value)}
                      aria-label="Old text"
                    />
                    <textarea
                      rows={4}
                      className="field-textarea"
                      placeholder="New replacement text..."
                      value={newText}
                      onChange={(e) => setNewText(e.target.value)}
                      aria-label="New text"
                    />
                  </div>
                )}

                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
                  <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                    Updated: {selectedBlock.updated_at || 'seed'} · Budget: {selectedBlock.char_count}/{selectedBlock.char_limit} chars
                  </span>
                  <button type="submit" className="btn-primary" disabled={savingBlock}>
                    <Save size={14} />
                    {savingBlock ? 'Saving...' : 'Commit Block Edit'}
                  </button>
                </div>

                {blockMessage && (
                  <div className={`alert-inline ${blockMessage.kind === 'ok' ? 'mint' : ''}`}>
                    {blockMessage.text}
                  </div>
                )}
              </form>
            )}
          </div>
        )}
      </section>

      {/* Bottom Split: Bi-Temporal Knowledge Graph + Diary & Goal Seeds */}
      <div className="memory-lower-grid">
        {/* Bi-Temporal Knowledge Graph Viewer */}
        <section className="panel" aria-label="Bi-Temporal Knowledge Graph">
          <div className="panel-header">
            <div className="panel-title-group">
              <span className="kicker">ZEP / GRAPHITI BI-TEMPORAL GRAPH</span>
              <h2 className="panel-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <GitBranch size={16} color="#8AB3DA" />
                Temporal Knowledge Graph
              </h2>
            </div>
            <span className="tag sky">{triples.length} active edges</span>
          </div>

          <div className="panel-body">
            <form
              className="graph-toolbar"
              onSubmit={(e) => {
                e.preventDefault();
                void loadGraph();
              }}
            >
              <input
                type="text"
                className="field-input"
                style={{ flex: '1 1 160px' }}
                placeholder="Entities (e.g., Yuna,Hoan Thien)"
                value={entitiesFilter}
                onChange={(e) => setEntitiesFilter(e.target.value)}
                aria-label="Entity filter"
              />
              <input
                type="text"
                className="field-input mono"
                style={{ flex: '1 1 130px' }}
                placeholder="valid_at ISO"
                value={validAtFilter}
                onChange={(e) => setValidAtFilter(e.target.value)}
                aria-label="valid_at timestamp"
              />
              <input
                type="text"
                className="field-input mono"
                style={{ flex: '1 1 130px' }}
                placeholder="known_at ISO"
                value={knownAtFilter}
                onChange={(e) => setKnownAtFilter(e.target.value)}
                aria-label="known_at timestamp"
              />
              <button type="submit" className="btn-secondary">
                <Search size={13} />
                Query
              </button>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => {
                  setEntitiesFilter('');
                  setValidAtFilter('');
                  setKnownAtFilter('');
                  void loadGraph({ entities: '', validAt: '', knownAt: '' });
                }}
              >
                Reset
              </button>
            </form>

            {graphError && (
              <div className="alert-inline" style={{ marginBottom: 10 }}>
                {graphError}
              </div>
            )}

            {triples.length === 0 ? (
              <div className="empty-state">
                {graphEnabled
                  ? 'No temporal triples match the current filter.'
                  : 'Temporal graph store is not attached.'}
              </div>
            ) : (
              <>
                <div className="graph-svg-box">
                  <svg
                    ref={svgRef}
                    viewBox="0 0 680 380"
                    width="100%"
                    height="100%"
                    onPointerMove={handleSvgPointerMove}
                    onPointerUp={stopDragging}
                    onPointerLeave={stopDragging}
                    role="img"
                    aria-label="Interactive Knowledge Graph"
                  >
                    <defs>
                      <marker
                        id="arrowActive"
                        viewBox="0 0 10 10"
                        refX="22"
                        refY="5"
                        markerWidth="6"
                        markerHeight="6"
                        orient="auto-start-reverse"
                      >
                        <path d="M 0 1 L 10 5 L 0 9 z" fill="#8AB3DA" />
                      </marker>
                      <marker
                        id="arrowSelected"
                        viewBox="0 0 10 10"
                        refX="22"
                        refY="5"
                        markerWidth="6"
                        markerHeight="6"
                        orient="auto-start-reverse"
                      >
                        <path d="M 0 1 L 10 5 L 0 9 z" fill="#D99BBE" />
                      </marker>
                    </defs>

                    {/* Edges */}
                    {triples.map((triple, idx) => {
                      const src = nodePositions[triple.source];
                      const tgt = nodePositions[triple.target];
                      if (!src || !tgt) return null;
                      const selected = selectedTriple?.id === triple.id;
                      const mx = (src.x + tgt.x) / 2;
                      const my = (src.y + tgt.y) / 2 - ((idx % 2 === 0 ? 1 : -1) * 14);
                      const invalidated = Boolean(triple.invalidated_at || triple.valid_to);
                      return (
                        <g
                          key={triple.id}
                          onClick={() => {
                            setSelectedTriple(triple);
                            setHistoryRows(null);
                          }}
                          style={{ cursor: 'pointer' }}
                        >
                          <path
                            d={`M ${src.x} ${src.y} Q ${mx} ${my} ${tgt.x} ${tgt.y}`}
                            fill="none"
                            stroke={selected ? '#D99BBE' : invalidated ? '#6F6887' : '#8AB3DA'}
                            strokeWidth={selected ? 2.4 : 1.5}
                            strokeOpacity={invalidated ? 0.55 : 0.85}
                            strokeDasharray={invalidated ? '4 4' : undefined}
                            markerEnd={selected ? 'url(#arrowSelected)' : 'url(#arrowActive)'}
                          />
                          <rect
                            x={mx - 44}
                            y={my - 9}
                            width="88"
                            height="18"
                            rx="9"
                            fill="#171421"
                            stroke={selected ? '#D99BBE' : '#3D374D'}
                            strokeWidth="1"
                          />
                          <text
                            x={mx}
                            y={my + 3.5}
                            textAnchor="middle"
                            fill={selected ? '#F7DCE9' : '#B7B0CC'}
                            fontSize="9.5"
                            fontFamily="JetBrains Mono, monospace"
                          >
                            {triple.relation.slice(0, 13)}
                          </text>
                        </g>
                      );
                    })}

                    {/* Nodes */}
                    {Object.values(nodePositions).map((node) => {
                      const isEndpoint =
                        selectedTriple?.source === node.name || selectedTriple?.target === node.name;
                      return (
                        <g
                          key={node.name}
                          transform={`translate(${node.x}, ${node.y})`}
                          onPointerDown={() => {
                            draggingNodeRef.current = node.name;
                          }}
                          style={{ cursor: 'grab' }}
                        >
                          <circle
                            r={isEndpoint ? 22 : 18}
                            fill="#282436"
                            stroke={isEndpoint ? '#B79EEB' : '#8AB3DA'}
                            strokeWidth={isEndpoint ? 2.2 : 1.4}
                          />
                          <circle r="4.5" fill={isEndpoint ? '#D99BBE' : '#B79EEB'} />
                          <text
                            y="34"
                            textAnchor="middle"
                            fill="#F2EEF9"
                            fontSize="11.5"
                            fontWeight="600"
                            fontFamily="Manrope, sans-serif"
                          >
                            {node.name}
                          </text>
                        </g>
                      );
                    })}
                  </svg>
                </div>

                {selectedTriple && (
                  <div
                    style={{
                      marginTop: 12,
                      padding: 12,
                      borderRadius: 10,
                      border: '1px solid var(--border-hairline)',
                      background: 'var(--bg-sunken)',
                      display: 'flex',
                      flexDirection: 'column',
                      gap: 8,
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                      <div className="mono" style={{ fontSize: 12.5 }}>
                        <span style={{ color: 'var(--accent-violet)' }}>{selectedTriple.source}</span>{' '}
                        <span style={{ color: 'var(--accent-sakura)' }}>—[{selectedTriple.relation}]→</span>{' '}
                        <span style={{ color: 'var(--accent-sky)' }}>{selectedTriple.target}</span>
                      </div>
                      <button
                        type="button"
                        className="btn-secondary"
                        style={{ padding: '4px 10px', fontSize: 11.5 }}
                        onClick={() => void handleLoadRelationHistory(selectedTriple)}
                      >
                        <History size={12} />
                        Relation History
                      </button>
                    </div>
                    <div className="thought-tags">
                      <span className="tag">confidence {(selectedTriple.confidence * 100).toFixed(0)}%</span>
                      <span className="tag">valid_from: {selectedTriple.valid_from || '—'}</span>
                      <span className="tag">valid_to: {selectedTriple.valid_to || 'active'}</span>
                      {selectedTriple.supersedes_id && (
                        <span className="tag amber">supersedes #{selectedTriple.supersedes_id}</span>
                      )}
                    </div>

                    {historyRows && (
                      <div style={{ borderTop: '1px solid var(--border-hairline)', paddingTop: 8, display: 'flex', flexDirection: 'column', gap: 6 }}>
                        <span className="kicker">TIMELINE FOR {selectedTriple.source} · {selectedTriple.relation}</span>
                        {historyRows.map((row) => (
                          <div key={row.id} className="mono" style={{ fontSize: 11.5, color: row.invalidated_at ? 'var(--text-muted)' : 'var(--accent-mint)' }}>
                            #{row.id} → {row.target_name} · valid_from={row.valid_from || '—'} ·{' '}
                            {row.invalidated_at ? `invalidated=${row.invalidated_at}` : 'ACTIVE'}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </>
            )}
          </div>
        </section>

        {/* Yuna Diary + Digests + Goal Seeds */}
        <section className="panel" aria-label="Yuna Diary and Goal Seeds">
          <div className="panel-header">
            <div className="panel-title-group">
              <span className="kicker">INNER REFLECTION JOURNAL</span>
              <h2 className="panel-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <BookOpen size={16} color="#D99BBE" />
                Yuna Diary &amp; Goal Seeds
              </h2>
            </div>
            <div style={{ display: 'flex', gap: 4, background: 'var(--bg-sunken)', padding: 3, borderRadius: 8, border: '1px solid var(--border-hairline)' }}>
              <button
                type="button"
                className={`nav-tab ${diaryTab === 'entries' ? 'active' : ''}`}
                style={{ padding: '4px 9px', fontSize: 11.5 }}
                onClick={() => setDiaryTab('entries')}
              >
                Diary ({entries.length})
              </button>
              <button
                type="button"
                className={`nav-tab ${diaryTab === 'digests' ? 'active' : ''}`}
                style={{ padding: '4px 9px', fontSize: 11.5 }}
                onClick={() => setDiaryTab('digests')}
              >
                Digests ({digests.length})
              </button>
              <button
                type="button"
                className={`nav-tab ${diaryTab === 'seeds' ? 'active' : ''}`}
                style={{ padding: '4px 9px', fontSize: 11.5 }}
                onClick={() => setDiaryTab('seeds')}
              >
                Seeds ({goalSeeds.length})
              </button>
            </div>
          </div>

          <div className="panel-body">
            {diaryError && <div className="alert-inline">{diaryError}</div>}

            {!diaryEnabled ? (
              <div className="empty-state">Diary store is not attached on this transport instance.</div>
            ) : diaryTab === 'entries' ? (
              <div className="diary-list">
                {entries.length === 0 ? (
                  <div className="empty-state">No diary entries recorded yet.</div>
                ) : (
                  entries.map((entry) => (
                    <article key={entry.id} className="diary-item">
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                        <strong style={{ fontSize: 13.5 }}>{entry.title || `Entry #${entry.id}`}</strong>
                        <div style={{ display: 'flex', gap: 6 }}>
                          <span className="tag sakura">{entry.mood}</span>
                          <span className="tag">{entry.entry_date}</span>
                        </div>
                      </div>
                      <p style={{ margin: 0, fontSize: 12.5, color: 'var(--text-secondary)' }}>
                        {entry.reflection}
                      </p>
                      {entry.highlights.length > 0 && (
                        <div className="thought-tags">
                          {entry.highlights.map((h, i) => (
                            <span key={i} className="tag mint">
                              + {h}
                            </span>
                          ))}
                        </div>
                      )}
                      {entry.friction && (
                        <div className="mono" style={{ fontSize: 11, color: 'var(--accent-amber)' }}>
                          Friction: {entry.friction}
                        </div>
                      )}
                    </article>
                  ))
                )}
              </div>
            ) : diaryTab === 'digests' ? (
              <div className="diary-list">
                {digests.length === 0 ? (
                  <div className="empty-state">No daily digests synthesized yet.</div>
                ) : (
                  digests.map((d) => (
                    <article key={d.digest_date} className="diary-item">
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                        <span className="mono" style={{ fontWeight: 700, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                          <CalendarClock size={14} color="#8AB3DA" />
                          {d.digest_date}
                        </span>
                        <div style={{ display: 'flex', gap: 6 }}>
                          <span className="tag violet">{d.dominant_mood}</span>
                          <span className="tag">{d.entry_count} entries</span>
                        </div>
                      </div>
                      <p style={{ margin: 0, fontSize: 12.5, color: 'var(--text-secondary)' }}>
                        {d.summary}
                      </p>
                    </article>
                  ))
                )}
              </div>
            ) : (
              <div className="diary-list">
                {goalSeeds.length === 0 ? (
                  <div className="empty-state">No pending goal seeds waiting for adoption.</div>
                ) : (
                  goalSeeds.map((seed) => (
                    <article key={seed.seed_id} className="diary-item">
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                        <strong style={{ fontSize: 13.5, display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                          <Sparkles size={13} color="#B79EEB" />
                          {seed.title}
                        </strong>
                        <span className="tag violet">
                          <Layers size={10} />
                          P{seed.priority} · {String(seed.status)}
                        </span>
                      </div>
                      <p style={{ margin: 0, fontSize: 12.5, color: 'var(--text-secondary)' }}>
                        {seed.rationale}
                      </p>
                      <div className="mono" style={{ fontSize: 11.5, color: 'var(--accent-sky)' }}>
                        Next: {seed.suggested_next_action}
                      </div>
                    </article>
                  ))
                )}
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
