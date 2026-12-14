import type {
  AcpStatusResponse,
  AutonomyLevel,
  AutonomyLevelResponse,
  ChatResponse,
  CoreBlock,
  CoreBlocksResponse,
  CoreBlockUpdateRequest,
  DiaryResponse,
  FaceTrackingFrame,
  GoLiveRequest,
  HealthResponse,
  KillSwitchResponse,
  LocalLlmStatusResponse,
  MindSnapshotPayload,
  MindTickRequest,
  MindTickResponse,
  NeuroDispatchResponse,
  NeuroHubSnapshot,
  OsuActivateRequest,
  OsuBeatmapSummary,
  OsuCalibrationConfig,
  OsuCalibrationProbeResult,
  OsuCatalogEntry,
  OsuConfigFixReport,
  OsuDownloadRequest,
  OsuDownloadResponse,
  OsuInGameImportStatus,
  OsuLoadBeatmapRequest,
  OsuOpenInGameRequest,
  OsuPlayRequest,
  OsuPreflightReport,
  OsuSimulateRequest,
  OsuSimulationReport,
  OsuSoftStopResponse,
  OsuSongRequestItem,
  OsuStatusResponse,
  ReadyResponse,
  RuntimeResponse,
  SongFilterDecision,
  StageLaunchRequest,
  StageWindowStatus,
  StreamLiveStatusResponse,
  StreamProfile,
  TemporalGraphResponse,
  TikTokBridgeStatus,
  TrackingStatusResponse,
  VoiceBargeInResponse,
} from '../types/yuna';

const TOKEN_STORAGE_KEY = 'yuna.studio.token';

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export function getStoredToken(): string {
  try {
    const params = new URLSearchParams(window.location.search);
    const urlToken = params.get('token');
    if (urlToken && urlToken.trim()) {
      window.localStorage.setItem(TOKEN_STORAGE_KEY, urlToken.trim());
      return urlToken.trim();
    }
    return window.localStorage.getItem(TOKEN_STORAGE_KEY) ?? '';
  } catch {
    return '';
  }
}

export function setStoredToken(token: string): void {
  try {
    const cleaned = token.trim();
    if (cleaned) {
      window.localStorage.setItem(TOKEN_STORAGE_KEY, cleaned);
    } else {
      window.localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignore storage errors in restricted contexts.
  }
}

export function buildMindStreamUrl(token: string): string {
  const cleaned = token.trim();
  if (!cleaned) {
    return '/api/brain/mind-stream';
  }
  return `/api/brain/mind-stream?token=${encodeURIComponent(cleaned)}`;
}

export function buildTrackingWsUrl(
  token: string,
  role: 'publisher' | 'subscriber' | 'both' = 'both',
): string {
  const cleaned = token.trim();
  const isHttps = typeof window !== 'undefined' && window.location?.protocol === 'https:';
  const proto = isHttps ? 'wss:' : 'ws:';
  const host =
    typeof window !== 'undefined' && window.location?.host
      ? window.location.host
      : '127.0.0.1:8012';
  const params = new URLSearchParams();
  params.set('role', role);
  if (cleaned) {
    params.set('token', cleaned);
  }
  return `${proto}//${host}/ws/tracking?${params.toString()}`;
}

async function requestJson<T>(
  path: string,
  init: RequestInit = {},
  token?: string,
): Promise<T> {
  const auth = (token ?? getStoredToken()).trim();
  const headers = new Headers(init.headers);
  if (init.body !== undefined && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  if (auth && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${auth}`);
  }

  const resp = await fetch(path, {
    ...init,
    headers,
  });

  const text = await resp.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = { message: text };
    }
  }

  if (!resp.ok) {
    const obj = (parsed ?? {}) as Record<string, unknown>;
    const detail = obj.detail as Record<string, unknown> | string | undefined;
    const code =
      (typeof obj.error === 'string' && obj.error) ||
      (typeof detail === 'object' && detail && typeof detail.error === 'string' && detail.error) ||
      `http_${resp.status}`;
    const message =
      (typeof obj.message === 'string' && obj.message) ||
      (typeof detail === 'object' && detail && typeof detail.message === 'string' && detail.message) ||
      (typeof detail === 'string' && detail) ||
      `Request failed (${resp.status})`;
    throw new ApiError(resp.status, code, message);
  }

  return parsed as T;
}

export const yunaApi = {
  getMindState(token?: string): Promise<MindSnapshotPayload> {
    return requestJson('/api/brain/mind-state', { method: 'GET' }, token);
  },

  setBrainMood(
    mood: string,
    token?: string,
  ): Promise<{ mood: string; previous?: string; changed?: boolean }> {
    return requestJson(
      '/api/brain/mood',
      { method: 'POST', body: JSON.stringify({ mood }) },
      token,
    );
  },

  triggerMindTick(body: MindTickRequest, token?: string): Promise<MindTickResponse> {
    return requestJson(
      '/api/brain/mind-tick',
      { method: 'POST', body: JSON.stringify(body) },
      token,
    );
  },

  setAutonomyLevel(level: AutonomyLevel, token?: string): Promise<AutonomyLevelResponse> {
    return requestJson(
      '/api/autonomy/level',
      { method: 'POST', body: JSON.stringify({ level }) },
      token,
    );
  },

  setKillSwitch(
    payload: { active: boolean; action?: 'reset'; reason?: string },
    token?: string,
  ): Promise<KillSwitchResponse> {
    return requestJson(
      '/api/autonomy/kill',
      { method: 'POST', body: JSON.stringify(payload) },
      token,
    );
  },

  pushAvatarCue(cue: import('../utils/avatarPerformance').AvatarCue, token?: string): Promise<{ receivers: number }> {
    return requestJson('/api/avatar/cue', { method: 'POST', body: JSON.stringify({ cue }) }, token);
  },

  pushLipSync(
    payload: { frames: number[]; frame_ms?: number; source?: string },
    token?: string,
  ): Promise<{ broadcast: boolean; frame_count: number; frame_ms: number; duration_ms: number }> {
    return requestJson(
      '/api/voice/lip-sync',
      { method: 'POST', body: JSON.stringify(payload) },
      token,
    );
  },

  getCoreBlocks(token?: string): Promise<CoreBlocksResponse> {
    return requestJson('/api/memory/core-blocks', { method: 'GET' }, token);
  },

  updateCoreBlock(
    key: string,
    payload: CoreBlockUpdateRequest,
    token?: string,
  ): Promise<{ block: CoreBlock }> {
    return requestJson(
      `/api/memory/core-blocks/${encodeURIComponent(key)}`,
      { method: 'PUT', body: JSON.stringify(payload) },
      token,
    );
  },

  getTemporalGraph(
    params?: {
      entities?: string;
      valid_at?: string;
      known_at?: string;
      history_source?: string;
      history_relation?: string;
      limit?: number;
    },
    token?: string,
  ): Promise<TemporalGraphResponse> {
    const qs = new URLSearchParams();
    if (params?.entities?.trim()) qs.set('entities', params.entities.trim());
    if (params?.valid_at?.trim()) qs.set('valid_at', params.valid_at.trim());
    if (params?.known_at?.trim()) qs.set('known_at', params.known_at.trim());
    if (params?.history_source?.trim()) qs.set('history_source', params.history_source.trim());
    if (params?.history_relation?.trim()) qs.set('history_relation', params.history_relation.trim());
    if (params?.limit) qs.set('limit', String(params.limit));
    const query = qs.toString();
    return requestJson(
      `/api/memory/temporal-graph${query ? `?${query}` : ''}`,
      { method: 'GET' },
      token,
    );
  },

  getDiary(
    params?: { limit?: number; digest_limit?: number; seed_limit?: number },
    token?: string,
  ): Promise<DiaryResponse> {
    const qs = new URLSearchParams();
    if (params?.limit) qs.set('limit', String(params.limit));
    if (params?.digest_limit) qs.set('digest_limit', String(params.digest_limit));
    if (params?.seed_limit) qs.set('seed_limit', String(params.seed_limit));
    const query = qs.toString();
    return requestJson(`/api/memory/diary${query ? `?${query}` : ''}`, { method: 'GET' }, token);
  },

  getNeuroStatus(token?: string): Promise<NeuroHubSnapshot> {
    return requestJson('/api/world/neuro/status', { method: 'GET' }, token);
  },

  dispatchNeuroAction(
    name: string,
    args?: unknown,
    token?: string,
  ): Promise<NeuroDispatchResponse> {
    return requestJson(
      '/api/world/neuro/dispatch',
      {
        method: 'POST',
        body: JSON.stringify({
          name,
          ...(args !== undefined ? { arguments: args } : {}),
        }),
      },
      token,
    );
  },

  sendChat(
    message: string,
    sessionId?: string,
    token?: string,
  ): Promise<ChatResponse> {
    return requestJson(
      '/api/chat',
      {
        method: 'POST',
        body: JSON.stringify({
          message,
          session_id: sessionId || 'web-studio',
          conversation_id: sessionId || 'web-studio',
          context: { client: 'yuna-web-studio' },
        }),
      },
      token,
    );
  },

  getHealth(token?: string): Promise<HealthResponse> {
    return requestJson('/api/health', { method: 'GET' }, token);
  },

  getReady(token?: string): Promise<ReadyResponse> {
    return requestJson('/api/ready', { method: 'GET' }, token);
  },

  getRuntime(token?: string): Promise<RuntimeResponse> {
    return requestJson('/api/brain/runtime', { method: 'GET' }, token);
  },

  getAcpStatus(token?: string): Promise<AcpStatusResponse> {
    return requestJson('/api/acp/status', { method: 'GET' }, token);
  },

  getLocalLlmStatus(token?: string): Promise<LocalLlmStatusResponse> {
    return requestJson('/api/local-llm/status', { method: 'GET' }, token);
  },

  triggerVoiceBargeIn(token?: string): Promise<VoiceBargeInResponse> {
    return requestJson('/api/voice/barge-in', { method: 'POST' }, token);
  },

  getStageStatus(token?: string): Promise<StageWindowStatus> {
    return requestJson('/api/stage/status', { method: 'GET' }, token);
  },

  launchStageWindow(
    payload: StageLaunchRequest,
    token?: string,
  ): Promise<StageWindowStatus> {
    return requestJson(
      '/api/stage/launch',
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
      token,
    );
  },

  closeStageWindow(token?: string): Promise<StageWindowStatus> {
    return requestJson('/api/stage/close', { method: 'POST' }, token);
  },

  getOsuStatus(token?: string): Promise<OsuStatusResponse> {
    return requestJson('/api/game/osu/status', { method: 'GET' }, token);
  },

  loadOsuBeatmap(
    payload: OsuLoadBeatmapRequest,
    token?: string,
  ): Promise<{ ok: boolean; beatmap: OsuBeatmapSummary }> {
    return requestJson(
      '/api/game/osu/beatmap/load',
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
      token,
    );
  },

  runOsuSimulation(
    payload: OsuSimulateRequest = {},
    token?: string,
  ): Promise<{ ok: boolean; report: OsuSimulationReport }> {
    return requestJson(
      '/api/game/osu/simulate',
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
      token,
    );
  },

  stopOsuSession(
    token?: string,
  ): Promise<{ ok: boolean; armed: boolean; mode: string }> {
    return requestJson('/api/game/osu/stop', { method: 'POST' }, token);
  },

  softStopOsuForOutro(token?: string): Promise<OsuSoftStopResponse> {
    return requestJson('/api/game/osu/soft-stop', { method: 'POST' }, token);
  },

  getTikTokBridgeStatus(token?: string): Promise<TikTokBridgeStatus> {
    return requestJson('/api/stream/tiktok/status', { method: 'GET' }, token);
  },

  connectTikTokBridge(
    username: string,
    token?: string,
  ): Promise<TikTokBridgeStatus & { ok?: boolean; status?: TikTokBridgeStatus }> {
    return requestJson(
      '/api/stream/tiktok/connect',
      { method: 'POST', body: JSON.stringify({ username }) },
      token,
    );
  },

  disconnectTikTokBridge(
    token?: string,
  ): Promise<TikTokBridgeStatus & { ok?: boolean; status?: TikTokBridgeStatus }> {
    return requestJson('/api/stream/tiktok/disconnect', { method: 'POST' }, token);
  },

  searchOsuSongs(
    query: string,
    includeOnline = false,
    limit = 12,
    token?: string,
    liveOnly = false,
  ): Promise<{ ok: boolean; query: string; include_online: boolean; results: OsuCatalogEntry[] }> {
    const qs = new URLSearchParams({
      q: query,
      online: includeOnline ? 'true' : 'false',
      limit: String(limit),
      ...(liveOnly ? { live_only: 'true' } : {}),
    });
    return requestJson(`/api/game/osu/songs/search?${qs.toString()}`, { method: 'GET' }, token);
  },

  scanOsuLibrary(
    dir?: string,
    token?: string,
  ): Promise<{ ok: boolean; indexed_total: number; newly_added: number; scanned_dirs: string[] }> {
    return requestJson(
      '/api/game/osu/library/scan',
      {
        method: 'POST',
        body: JSON.stringify(dir?.trim() ? { dir: dir.trim() } : {}),
      },
      token,
    );
  },

  getOsuQueue(token?: string): Promise<{
    viewer_requests_enabled: boolean;
    auto_pick_enabled: boolean;
    pending: number;
    items: OsuSongRequestItem[];
  }> {
    return requestJson('/api/game/osu/queue', { method: 'GET' }, token);
  },

  requestOsuSong(
    payload: {
      requester?: string;
      query: string;
      from_chat?: boolean;
      include_online?: boolean;
      force_accept?: boolean;
    },
    token?: string,
  ): Promise<{
    ok: boolean;
    ignored?: boolean;
    declined?: boolean;
    query?: string;
    matched?: OsuCatalogEntry | null;
    item: OsuSongRequestItem | null;
    decision?: SongFilterDecision | null;
  }> {
    return requestJson(
      '/api/game/osu/queue/request',
      { method: 'POST', body: JSON.stringify(payload) },
      token,
    );
  },

  approveOsuQueueItem(
    id: string,
    token?: string,
  ): Promise<{ ok: boolean; id: string; item?: OsuSongRequestItem }> {
    return requestJson(
      `/api/game/osu/queue/${encodeURIComponent(id)}/approve`,
      { method: 'POST' },
      token,
    );
  },

  autoPickOsuSong(
    moodHint?: string,
    token?: string,
  ): Promise<{ ok: boolean; item: OsuSongRequestItem }> {
    return requestJson(
      '/api/game/osu/queue/auto-pick',
      {
        method: 'POST',
        body: JSON.stringify(moodHint ? { mood_hint: moodHint } : {}),
      },
      token,
    );
  },

  skipOsuQueueItem(id: string, token?: string): Promise<{ ok: boolean; id: string }> {
    return requestJson(
      `/api/game/osu/queue/${encodeURIComponent(id)}/skip`,
      { method: 'POST' },
      token,
    );
  },

  removeOsuQueueItem(id: string, token?: string): Promise<{ ok: boolean; id: string }> {
    return requestJson(
      `/api/game/osu/queue/${encodeURIComponent(id)}`,
      { method: 'DELETE' },
      token,
    );
  },

  activateOsuMode(
    payload: OsuActivateRequest,
    token?: string,
  ): Promise<{ ok: boolean; status: Record<string, unknown> }> {
    return requestJson(
      '/api/game/osu/activate',
      { method: 'POST', body: JSON.stringify(payload) },
      token,
    );
  },

  playOsuSong(
    payload: OsuPlayRequest,
    token?: string,
  ): Promise<{
    ok: boolean;
    started?: boolean;
    async_job?: boolean;
    played_entry?: OsuCatalogEntry;
    request_id?: string | null;
    report?: OsuSimulationReport;
  }> {
    return requestJson(
      '/api/game/osu/play',
      { method: 'POST', body: JSON.stringify(payload) },
      token,
    );
  },

  getOsuPreflight(token?: string): Promise<{ ok: boolean; preflight: OsuPreflightReport }> {
    return requestJson('/api/game/osu/preflight', { method: 'GET' }, token);
  },

  applyOsuPreflightFix(
    token?: string,
  ): Promise<{ ok: boolean; fix: OsuConfigFixReport; preflight: OsuPreflightReport }> {
    return requestJson('/api/game/osu/preflight/fix', { method: 'POST' }, token);
  },

  getOsuCalibration(token?: string): Promise<{ ok: boolean; calibration: OsuCalibrationConfig }> {
    return requestJson('/api/game/osu/calibrate', { method: 'GET' }, token);
  },

  calibrateOsu(
    payload: Partial<OsuCalibrationConfig> & { run_probe?: boolean },
    token?: string,
  ): Promise<{
    ok: boolean;
    calibration: OsuCalibrationConfig;
    probe: OsuCalibrationProbeResult | null;
  }> {
    return requestJson(
      '/api/game/osu/calibrate',
      { method: 'POST', body: JSON.stringify(payload) },
      token,
    );
  },

  getStreamLiveStatus(token?: string): Promise<StreamLiveStatusResponse> {
    return requestJson('/api/stream/live-status', { method: 'GET' }, token);
  },

  goLive(
    payload: GoLiveRequest = {},
    token?: string,
  ): Promise<{
    ok: boolean;
    is_live: boolean;
    steps: Array<Record<string, unknown>>;
    live_status: StreamLiveStatusResponse;
  }> {
    return requestJson(
      '/api/stream/go-live',
      { method: 'POST', body: JSON.stringify(payload) },
      token,
    );
  },

  stopLive(
    mode: 'soft_outro' | 'hard_stop' = 'soft_outro',
    token?: string,
  ): Promise<{
    ok: boolean;
    mode: string;
    is_live: boolean;
    outro?: OsuSoftStopResponse;
    live_status: StreamLiveStatusResponse;
  }> {
    return requestJson(
      '/api/stream/stop-live',
      { method: 'POST', body: JSON.stringify({ mode }) },
      token,
    );
  },

  getStreamProfile(token?: string): Promise<{ ok: boolean; profile: StreamProfile }> {
    return requestJson('/api/stream/profile', { method: 'GET' }, token);
  },

  saveStreamProfile(
    profile: StreamProfile,
    token?: string,
  ): Promise<{ ok: boolean; profile: StreamProfile }> {
    return requestJson(
      '/api/stream/profile',
      { method: 'PUT', body: JSON.stringify(profile) },
      token,
    );
  },

  downloadOsuBeatmap(
    payload: OsuDownloadRequest,
    token?: string,
  ): Promise<OsuDownloadResponse> {
    return requestJson(
      '/api/game/osu/beatmap/download',
      { method: 'POST', body: JSON.stringify(payload) },
      token,
    );
  },

  openOsuInGame(
    payload: OsuOpenInGameRequest,
    token?: string,
  ): Promise<{ ok: boolean; in_game_import: OsuInGameImportStatus }> {
    return requestJson(
      '/api/game/osu/open-in-game',
      { method: 'POST', body: JSON.stringify(payload) },
      token,
    );
  },

  ingestStreamChat(
    username: string,
    message: string,
    token?: string,
  ): Promise<{
    outcome: unknown;
    song_request: OsuSongRequestItem | null;
    song_filter_decision?: SongFilterDecision | null;
    song_request_declined?: boolean;
  }> {
    return requestJson(
      '/api/stream/chat/ingest',
      {
        method: 'POST',
        body: JSON.stringify({
          id: `studio-chat-${Date.now()}`,
          user: username,
          name: username,
          text: message,
          kind: 'comment',
          source: 'studio_sim',
        }),
      },
      token,
    );
  },

  getTrackingStatus(token?: string): Promise<TrackingStatusResponse> {
    return requestJson('/api/tracking/status', { method: 'GET' }, token);
  },

  pushTrackingFrame(
    frame: FaceTrackingFrame,
    token?: string,
  ): Promise<{ ok: boolean; frame: FaceTrackingFrame; status: TrackingStatusResponse }> {
    return requestJson(
      '/api/tracking/frame',
      { method: 'POST', body: JSON.stringify(frame) },
      token,
    );
  },
};
