export type AutonomyLevel = "L0" | "L1" | "L2" | "L3" | "L4";

export interface PadCoordinates {
  pleasure: number;
  arousal: number;
  dominance: number;
}

export interface DriveCoordinates {
  boredom: number;
  curiosity: number;
  social_energy: number;
  playfulness: number;
}

export interface ExpressionWeights {
  happy: number;
  relaxed: number;
  surprised: number;
  angry: number;
  sad: number;
  blink_interval_sec: number;
  aura_hue: number;
  aura_intensity: number;
}

export interface KillSwitchState {
  active: boolean;
  reason: string;
  generation: number;
}

export interface StageMindState {
  autonomy_level: AutonomyLevel;
  kill_switch: KillSwitchState;
  affect: {
    pad: PadCoordinates;
    drives: DriveCoordinates;
  };
  mood: string;
  tick_count: number;
  pending_impulses: number;
  inner_thought: string | null;
  spoken_text: string | null;
  expression_weights: ExpressionWeights;
}

export interface StageConfigSnapshot {
  backend_url: string;
  click_through: boolean;
  always_on_top: boolean;
  autonomy_level: AutonomyLevel;
  kill_switch_active: boolean;
  kill_switch_reason: string;
  hotkey_label: string;
  expression_weights: ExpressionWeights;
}

export interface Live2DFrameState {
  dt: number;
  elapsed: number;
  gazeX: number;
  gazeY: number;
  lipSyncRms: number;
  blinkWeight: number;
  expressions: ExpressionWeights;
  mood: string;
}

export interface YunaLive2DAdapter {
  name: string;
  loadModel(sourceUrl: string): Promise<void>;
  setExpressions(weights: ExpressionWeights, mood: string): void;
  setLipSync(rms: number): void;
  setGaze(x: number, y: number): void;
  update(frame: Live2DFrameState): void;
  dispose?(): void;
}

export interface Live2DHostBridge {
  version: string;
  adapter: YunaLive2DAdapter | null;
  registerAdapter(adapter: YunaLive2DAdapter): void;
  unregisterAdapter(): void;
  getAdapter(): YunaLive2DAdapter | null;
  loadModel(sourceUrl: string): Promise<boolean>;
  syncFrame(frame: Live2DFrameState): void;
}

declare global {
  interface Window {
    __YUNA_LIVE2D__?: Live2DHostBridge;
    __TAURI_INTERNALS__?: unknown;
  }
}
