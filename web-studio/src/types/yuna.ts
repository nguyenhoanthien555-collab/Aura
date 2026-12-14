export type AutonomyLevel = 'L0' | 'L1' | 'L2' | 'L3' | 'L4';

export type ImpulsePriority = 'ambient' | 'normal' | 'high' | 'critical';

export interface KillSignal {
  active: boolean;
  reason: string;
  generation: number;
}

export interface PadState {
  pleasure: number;
  arousal: number;
  dominance: number;
}

export interface DriveState {
  boredom: number;
  curiosity: number;
  social_energy: number;
  playfulness: number;
}

export interface AffectState {
  pad: PadState;
  drives: DriveState;
}

export type MindIntent = 'stay_silent' | 'speak' | 'use_tool' | 'reflect';

export interface MindToolRequest {
  tool: string;
  arguments: Record<string, unknown> | unknown;
}

export interface MindThoughtOutput {
  inner_thought: string;
  pad_delta: PadState;
  intent: MindIntent;
  spoken_text: string | null;
  tool_request: MindToolRequest | null;
}

export type TickOutcome =
  | {
      status: 'killed';
      reason: string;
    }
  | {
      status: 'tier0_skipped';
      reason: string;
    }
  | {
      status: 'thought_applied';
      thought: MindThoughtOutput;
      effective_intent: MindIntent;
      spoken_text: string | null;
      approved_tool: MindToolRequest | null;
      suppression_reason: string | null;
      mood: string;
    };

export interface InnerMindEvent {
  tick_index: number;
  now_ms: number;
  outcome: TickOutcome;
  affect: AffectState;
  mood: string;
  autonomy_level: AutonomyLevel;
}

export interface StoreAvailability {
  core_blocks: boolean;
  graph: boolean;
  diary: boolean;
}

export interface MindSnapshotPayload {
  autonomy_level: AutonomyLevel;
  kill_switch: KillSignal;
  affect: AffectState;
  mood: string;
  tick_count: number;
  pending_impulses: number;
  in_focus_mode: boolean;
  in_voice_call: boolean;
  last_event: InnerMindEvent | null;
  stores: StoreAvailability;
}

export interface MindTickRequest {
  impulse_summary?: string;
  impulse_priority?: ImpulsePriority;
  impulse_kind?: string;
  screen_delta?: number;
  audio_activity?: number;
  active_goal?: string;
  recent_context_note?: string;
  in_focus_mode?: boolean;
  in_voice_call?: boolean;
}

export interface MindTickResponse {
  outcome: TickOutcome;
  state: MindSnapshotPayload;
}

export interface AutonomyLevelResponse {
  autonomy_level: AutonomyLevel;
  label: string;
}

export interface KillSwitchResponse {
  kill_switch: KillSignal;
}

export interface CoreBlock {
  label: string;
  description: string;
  content: string;
  char_limit: number;
  char_count: number;
  updated_at: string;
}

export interface CoreBlocksResponse {
  enabled: boolean;
  blocks: CoreBlock[];
}

export interface CoreBlockUpdateRequest {
  content?: string;
  append?: string;
  old_text?: string;
  new_text?: string;
  description?: string;
  char_limit?: number;
}

export interface SubgraphTriple {
  id: number;
  source: string;
  relation: string;
  target: string;
  confidence: number;
  valid_from: string | null;
  valid_to: string | null;
  invalidated_at: string | null;
  supersedes_id: number | null;
  evidence_episode_id: number | null;
}

export interface TemporalRelation {
  id: number;
  source_id: number;
  source_name: string;
  relation: string;
  target_id: number;
  target_name: string;
  confidence: number;
  source: string;
  created_at: string;
  valid_from: string | null;
  valid_to: string | null;
  invalidated_at: string | null;
  supersedes_id: number | null;
  evidence_episode_id: number | null;
}

export interface TemporalGraphResponse {
  enabled: boolean;
  mode?: string;
  triples?: SubgraphTriple[];
  history?: TemporalRelation[];
}

export interface DiaryEntry {
  id: number;
  entry_date: string;
  mood: string;
  title: string;
  reflection: string;
  highlights: string[];
  friction: string;
  tags: string[];
  source: string;
  created_at: string;
}

export interface DailyDigest {
  digest_date: string;
  summary: string;
  entry_count: number;
  dominant_mood: string;
  source_entry_ids: number[];
  fingerprint: string;
  created_at: string;
  updated_at: string;
}

export type GoalSeedStatus = 'Pending' | 'Adopted' | 'Dismissed' | 'pending' | 'adopted' | 'dismissed';

export interface GoalSeed {
  seed_id: string;
  diary_entry_id: number | null;
  digest_date: string | null;
  title: string;
  rationale: string;
  suggested_next_action: string;
  priority: number;
  status: GoalSeedStatus;
  adopted_goal_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface DiaryResponse {
  enabled: boolean;
  entries: DiaryEntry[];
  digests: DailyDigest[];
  pending_goal_seeds: GoalSeed[];
}

export type ForcePriority = 'low' | 'medium' | 'high' | 'critical';

export interface NeuroAction {
  name: string;
  description: string;
  schema?: Record<string, unknown>;
}

export interface ForcedActionSummary {
  state: string | null;
  query: string;
  ephemeral_context: boolean;
  action_names: string[];
  priority: ForcePriority;
}

export interface NeuroEventRecord {
  timestamp_ms: number;
  kind: string;
  detail: unknown;
}

export interface NeuroHubSnapshot {
  connected: boolean;
  game: string | null;
  session_state: 'awaiting_startup' | 'ready' | 'cancelled';
  registered_actions: NeuroAction[];
  pending_action_count: number;
  pending_force: ForcedActionSummary | null;
  recent_events: NeuroEventRecord[];
}

export interface NeuroDispatchResponse {
  dispatched: {
    command: 'action';
    data: {
      id: string;
      name: string;
      data?: string;
    };
  };
}

export interface ChatResponse {
  session_id: string;
  reply: string;
  message_id: string;
  request_id: string;
  conversation_id: string;
  status: string;
  provider_id: string;
  model_id: string;
  metadata: {
    provider: string;
    persona_version: string;
    elapsed_seconds: number;
  };
}

export interface HealthResponse {
  status: string;
  version: string;
  uptime_seconds: number;
  runtime: Record<string, string>;
}

export interface ReadyResponse {
  ready: boolean;
  llm_provider: string;
  problems: string[];
}

export interface RuntimeResponse {
  runtime: string;
  provider: {
    id: string;
    model: string;
    vision: boolean;
  };
  fallback: { id: string; model: string } | null;
  transcript_read: boolean;
  transcript_write: boolean;
  brain: {
    enabled: boolean;
    mood?: string;
    persona_enabled?: boolean;
    default_pronoun_style?: string | null;
    brainrot_ceiling?: number | null;
    humor_ceiling?: number | null;
    consistency_enabled?: boolean;
    style_enabled?: boolean;
    validate_replies?: boolean;
    time_enabled?: boolean;
    memory_recall_enabled?: boolean;
  };
  agent: {
    enabled: boolean;
    allowed_tools: string[];
  };
  ownership: {
    rust_native: string[];
    python_bridged_port: number | null;
  };
}

export interface AcpStatusResponse {
  enabled: boolean;
  connected: boolean;
  active_session_id: string | null;
  model_id: string;
  workspace_dir: string;
  turns_total: number;
  turns_failed: number;
  turns_cancelled: number;
  reconnects: number;
  permission_denials: number;
  input_tokens: number;
  output_tokens: number;
  cached_read_tokens: number;
  last_ttft_ms: number | null;
  last_turn_ms: number | null;
  last_error: string | null;
}

export interface LocalLlmStatusResponse {
  state: string;
  active_inferences: number;
  idle_timeout_secs: number;
  loaded_at_ms: number | null;
  last_used_at_ms: number | null;
  vram_released_verified: boolean | null;
  last_error: string | null;
  free_ram_mb: number | null;
  free_vram_mb: number | null;
}

export interface VoiceBargeInResponse {
  ok: boolean;
  cancelled_acp: boolean;
  voice_state: string;
  generation: number;
}

export interface StageAvatarProps {
  mood: string;
  pleasure: number;
  arousal: number;
  killActive: boolean;
  token: string;
  targetFps: number;
  cameraMode: 'portrait' | 'full';
}

export interface StageLaunchRequest {
  mode: '2d' | '3d';
  bg: 'transparent' | 'chroma-magenta' | 'chroma-green';
  camera: 'portrait' | 'full';
  fps: 30 | 60;
  width?: number;
  height?: number;
  always_on_top?: boolean;
}

export interface StageWindowStatus {
  running: boolean;
  backend: string;
  window_title: string;
  stage_url: string | null;
  mode: string;
  bg: string;
  camera: string;
  fps: number;
  width: number;
  height: number;
  always_on_top: boolean;
  pid: number | null;
}

export interface OsuWindowState {
  hwnd: number;
  pid: number;
  viewport: [number, number, number, number];
  focused: boolean;
  valid: boolean;
  minimized?: boolean;
}

export type OsuSkillTier = 'casual_5_star' | 'expert_7_to_8_star' | 'challenge_8_plus';
export type OsuPlayOutcomeKind = 'passed' | 'clutch_passed' | 'failed' | 'aborted';

export interface TikTokBridgeStatus {
  running: boolean;
  username: string | null;
  script_available: boolean;
}

export interface OsuSoftStopResponse {
  ok: boolean;
  soft_stopped: boolean;
  kill_switch_active: boolean;
  tts_and_agy_alive: boolean;
  outro_prompt: string;
  outro_spoken_vi: string;
}

export interface OsuBeatmapSummary {
  title: string;
  artist: string;
  creator: string;
  version: string;
  mode: number;
  total_objects: number;
  circles: number;
  sliders: number;
  spinners: number;
  duration_ms: number;
  cs: number;
  ar: number;
  od: number;
  hp: number;
  star_rating?: number;
}

export interface OsuSafetyAudit {
  disarmed_by_default: boolean;
  kill_switch_checked: boolean;
  window_focus_checked: boolean;
  viewport_bound_checked: boolean;
  cursor_within_viewport: boolean;
  keys_released_on_exit: boolean;
  zero_real_os_input: boolean;
}

export interface OsuSimulationReport {
  telemetry_source?: OsuTelemetrySource;
  beatmap: OsuBeatmapSummary;
  completed: boolean;
  aborted_reason: string | null;
  hits_300: number;
  hits_100: number;
  hits_50: number;
  misses: number;
  max_combo: number;
  final_combo: number;
  score: number;
  accuracy_pct: number;
  cursor_moves: number;
  key_presses: number;
  key_releases: number;
  simulated_duration_ms: number;
  safety_audit: OsuSafetyAudit;
  brain_prompts: string[];
  outcome?: OsuPlayOutcomeKind;
  min_hp_pct?: number;
  final_hp_pct?: number;
  star_rating?: number;
  skill_tier?: OsuSkillTier;
}

export type OsuPlayMode = 'headless' | 'live';
export type OsuCatalogSource = 'builtin_demo' | 'local_file' | 'online_mirror';
export type SongRequestStatus = 'queued' | 'pending_review' | 'active' | 'completed' | 'skipped';
export type SongFilterVerdict =
  | 'accepted'
  | 'accepted_after_consideration'
  | 'needs_review'
  | 'declined';

export interface SongFilterDecision {
  verdict: SongFilterVerdict;
  reason_code: string;
  explanation_vi: string;
  willingness_score: number;
  duration_secs: number;
  queue_pending: number;
  mood: string;
}

export interface SongFilterConfig {
  enabled: boolean;
  auto_accept_max_secs: number;
  hesitate_min_secs: number;
  hard_reject_max_secs: number;
  busy_queue_threshold: number;
}

export interface OsuCatalogEntry {
  id: string;
  title: string;
  artist: string;
  creator: string;
  version: string;
  source: OsuCatalogSource;
  path: string | null;
  beatmapset_id: number | null;
  download_url: string | null;
  cs: number;
  ar: number;
  od: number;
  hp: number;
  duration_ms: number;
  total_objects: number;
  circles: number;
  sliders: number;
  spinners: number;
  star_rating: number | null;
  tags: string[];
}

export interface OsuSongRequestItem {
  id: string;
  requester: string;
  raw_query: string;
  matched: OsuCatalogEntry | null;
  status: SongRequestStatus;
  requested_at_ms: number;
  filter_decision?: SongFilterDecision | null;
}

export interface OsuStatusResponse {
  armed: boolean;
  kill_switch: boolean;
  bound_window: {
    hwnd: number;
    pid: number;
    viewport: [number, number, number, number];
  } | null;
  live_window: OsuWindowState;
  mode: 'idle' | 'headless_ready' | 'armed_live' | 'stopped';
  play_mode: OsuPlayMode;
  game_mode_active: boolean;
  osu_install_detected: boolean;
  osu_install_path: string | null;
  guest_offline_confirmed: boolean;
  viewer_requests_enabled: boolean;
  auto_pick_enabled: boolean;
  auto_download_enabled: boolean;
  filter_config?: SongFilterConfig;
  downloaded_count: number;
  downloads_dir?: string;
  osu_lazer_import_ready?: boolean;
  library_count: number;
  scanned_dirs: string[];
  queue_pending: number;
  queue: OsuSongRequestItem[];
  loaded_source: string | null;
  loaded_beatmap: OsuBeatmapSummary | null;
  last_simulation: OsuSimulationReport | null;
  recent_brain_events: string[];
  skill_tier?: OsuSkillTier;
  humanize_enabled?: boolean;
  auto_play_enabled?: boolean;
  live_playing?: boolean;
  f9_soft_stopped?: boolean;
  last_outro_message?: string | null;
  last_error?: string | null;
  tiktok_bridge?: TikTokBridgeStatus;
}

export interface OsuActivateRequest {
  active: boolean;
  mode?: OsuPlayMode;
  guest_offline_confirmed?: boolean;
  viewer_requests_enabled?: boolean;
  auto_pick_enabled?: boolean;
  auto_download_enabled?: boolean;
  mood_filter_enabled?: boolean;
  auto_accept_max_secs?: number;
  hesitate_min_secs?: number;
  busy_queue_threshold?: number;
  skill_tier?: OsuSkillTier;
  humanize_enabled?: boolean;
  auto_play_enabled?: boolean;
}

export interface OsuInGameImportStatus {
  attempted: boolean;
  imported: boolean;
  status: string;
  osu_exe: string | null;
  osz_path: string | null;
  deep_link: string | null;
  command_preview: string | null;
}

export interface OsuDownloadRequest {
  beatmapset_id?: number;
  query?: string;
  request_id?: string;
  import_to_game?: boolean;
  in_game_overlay_only?: boolean;
}

export interface OsuDownloadResponse {
  ok: boolean;
  beatmapset_id: number;
  osz_path: string;
  extract_dir: string;
  extracted_maps: OsuCatalogEntry[];
  in_game_import: OsuInGameImportStatus;
}

export interface OsuOpenInGameRequest {
  beatmapset_id?: number;
  osz_path?: string;
  overlay?: boolean;
}

export interface OsuPlayRequest {
  song_id?: string;
  request_id?: string;
  next_in_queue?: boolean;
  mode?: OsuPlayMode;
  inject_fault?: 'none' | 'unfocus' | 'kill_switch' | 'stale_frame' | 'emergency_stop';
  fault_at_ms?: number;
  record_to_memory?: boolean;
  skill_tier?: OsuSkillTier;
  humanize?: boolean;
  auto_focus_window?: boolean;
  search_in_game?: boolean;
  start_delay_ms?: number;
  mood?: string;
  social_energy?: number;
  background?: boolean;
  allow_mid_song_join?: boolean;
}

export type OsuLiveGameplayMode = 'auto_dj_and_takeover' | 'takeover_only';
export type OsuTelemetrySource = 'none' | 'tosu_websocket' | 'visual_fallback';

export interface StreamProfile {
  tiktok_username: string;
  skill_tier: OsuSkillTier;
  humanize_enabled: boolean;
  gameplay_mode: OsuLiveGameplayMode;
  auto_launch_osu: boolean;
  auto_launch_stage: boolean;
  auto_start_tts: boolean;
  auto_connect_tiktok: boolean;
  viewer_requests_enabled: boolean;
  guest_offline_confirmed: boolean;
}

export interface GoLiveRequest {
  tiktok_username?: string;
  skill_tier?: OsuSkillTier;
  humanize_enabled?: boolean;
  gameplay_mode?: OsuLiveGameplayMode;
  auto_launch_osu?: boolean;
  auto_launch_stage?: boolean;
  stage?: StageLaunchRequest;
  auto_start_tts?: boolean;
  auto_connect_tiktok?: boolean;
  viewer_requests_enabled?: boolean;
  guest_offline_confirmed?: boolean;
}

export interface OsuCalibrationConfig {
  offset_x_px: number;
  offset_y_px: number;
  scale_mult: number;
  audio_offset_ms: number;
}

export interface OsuCalibrationProbePoint {
  label: string;
  target_x: number;
  target_y: number;
  observed_x: number | null;
  observed_y: number | null;
  error_px: number | null;
}

export interface OsuCalibrationProbeResult {
  ok: boolean;
  viewport: [number, number, number, number];
  max_error_px: number;
  points: OsuCalibrationProbePoint[];
  message_vi: string;
}

export interface PreflightIssue {
  code: string;
  severity: 'blocker' | 'warning' | string;
  message_vi: string;
  auto_fixable: boolean;
}

export interface OsuPreflightReport {
  dpi_aware: boolean;
  osu_installed: boolean;
  osu_exe_path: string | null;
  osu_appdata_dir: string | null;
  osu_running: boolean;
  osu_focused: boolean;
  osu_minimized: boolean;
  osu_viewport: [number, number, number, number] | null;
  elevation_mismatch: boolean;
  window_mode: string | null;
  raw_input_enabled: boolean | null;
  mouse_sensitivity: number | null;
  guest_offline_verified: boolean;
  tosu_connected: boolean;
  sync_mode: string;
  issues: PreflightIssue[];
  ready_for_live: boolean;
}

export interface OsuConfigFixReport {
  patched: boolean;
  backup_path: string | null;
  changes: string[];
  message_vi: string;
}

export interface OsuLiveTelemetrySnapshot {
  source: OsuTelemetrySource;
  connected: boolean;
  scene: 'menu' | 'song_select' | 'playing' | 'paused' | 'results' | 'fail' | 'unknown';
  paused: boolean;
  audio_time_ms: number;
  first_object_ms: number;
  full_duration_ms: number;
  updated_at_epoch_ms: number;
  mods_name: string;
  mods_bitmask: number;
  beatmap_md5: string;
  beatmap_id: number;
  beatmapset_id: number;
  beatmap_title: string;
  beatmap_artist: string;
  beatmap_version: string;
  combo: number;
  max_combo: number;
  hits_300: number;
  hits_100: number;
  hits_50: number;
  misses: number;
  score: number;
  accuracy_pct: number;
  hp_pct: number;
  bancho_logged_in: boolean;
  profile_name: string;
}

export interface StreamDirectorStatus {
  live_commentary_enabled: boolean;
  tts_url: string;
  tts_ready: boolean;
  tts_backend: string;
  tts_managed_pid: number | null;
  speaking: boolean;
  last_spoken_text: string | null;
  last_spoken_at_ms: number | null;
  events_handled: number;
  chat_replies_spoken: number;
  last_error: string | null;
}

export interface StreamLiveStatusResponse {
  is_live: boolean;
  gameplay_mode: OsuLiveGameplayMode;
  kill_switch_active: boolean;
  profile: StreamProfile;
  preflight: OsuPreflightReport;
  telemetry: OsuLiveTelemetrySnapshot;
  director: StreamDirectorStatus;
  stage: StageWindowStatus;
  tiktok: TikTokBridgeStatus;
  osu: {
    live_playing: boolean;
    auto_play_enabled: boolean;
    auto_takeover_enabled: boolean;
    f9_soft_stopped: boolean;
    queue_pending: number;
    library_local_count: number;
    current_song: OsuCatalogEntry | null;
    last_error: string | null;
    last_outro_message: string | null;
    calibration: OsuCalibrationConfig;
  };
}

export interface OsuLoadBeatmapRequest {
  source?: 'demo';
  content?: string;
  path?: string;
  label?: string;
}

export interface OsuSimulateRequest {
  aim_jitter_px?: number;
  timing_offset_ms?: number;
  inject_fault?: 'none' | 'unfocus' | 'kill_switch' | 'stale_frame' | 'emergency_stop';
  fault_at_ms?: number;
  use_demo_if_empty?: boolean;
  record_to_memory?: boolean;
}

export interface FaceTrackingHead {
  yaw: number;
  pitch: number;
  roll: number;
  x: number;
  y: number;
}

export interface FaceTrackingEyes {
  blinkLeft: number;
  blinkRight: number;
  gazeX: number;
  gazeY: number;
}

export interface FaceTrackingMouth {
  open: number;
  aa: number;
  ih: number;
  ou: number;
  ee: number;
  oh: number;
}

export interface FaceTrackingExpressions {
  smile: number;
  browUp: number;
  browDown: number;
  frown: number;
}

export interface FaceTrackingFrame {
  active: boolean;
  ts: number;
  source: string;
  head: FaceTrackingHead;
  eyes: FaceTrackingEyes;
  mouth: FaceTrackingMouth;
  expressions: FaceTrackingExpressions;
}

export interface TrackingStatusResponse {
  active: boolean;
  source: string;
  publisher_count: number;
  subscriber_count: number;
  last_frame_ms: number;
  last_frame: FaceTrackingFrame;
}

export interface TrackingSettings {
  mirror: boolean;
  headSensitivity: number;
  smoothing: number;
  micAssist: boolean;
  showMesh: boolean;
}

export interface TrackingCalibration {
  yaw: number;
  pitch: number;
  roll: number;
  x: number;
  y: number;
  blinkLeft?: number;
  blinkRight?: number;
  jawOpen?: number;
  smile?: number;
  gazeX?: number;
  gazeY?: number;
  earLeft?: number;
  earRight?: number;
}

export interface TrackingTelemetry {
  yawDeg: number;
  pitchDeg: number;
  rollDeg: number;
  calibrating: boolean;
}

