import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import type {
  AutonomyLevel,
  ExpressionWeights,
  KillSwitchState,
  PadCoordinates,
  StageConfigSnapshot,
  StageMindState,
} from "./types";

export const DEFAULT_BACKEND_URL = "http://127.0.0.1:8012";

export function isTauriRuntime(): boolean {
  return typeof window !== "undefined" && Boolean(window.__TAURI_INTERNALS__);
}

export function padToExpressionsLocal(pad: PadCoordinates): ExpressionWeights {
  const clampBi = (n: number) => (Number.isFinite(n) ? Math.max(-1, Math.min(1, n)) : 0);
  const clampUnit = (n: number) => (Number.isFinite(n) ? Math.max(0, Math.min(1, n)) : 0);

  const p = clampBi(pad.pleasure);
  const a = clampBi(pad.arousal);
  const d = clampBi(pad.dominance);

  const baseCalm = Math.max(0, -a) * 0.65 + (1 - Math.abs(a)) * 0.25 + Math.max(0, p) * 0.15;
  return {
    happy: clampUnit(Math.max(0, p) * 0.85),
    relaxed: clampUnit(baseCalm * (1 - Math.max(0, -p) * 0.7)),
    surprised: clampUnit(Math.max(0, a) * 0.7),
    angry: clampUnit(Math.max(0, -p) * 0.65 * (Math.max(0, a) * 0.5 + Math.max(0, d) * 0.5)),
    sad: clampUnit(Math.max(0, -p) * 0.75 * (1 - Math.max(0, d) * 0.5)),
    blink_interval_sec: Math.max(2.2, Math.min(6.2, 4.2 - a * 1.4)),
    aura_hue: (((262 + p * 38 + d * 12) % 360) + 360) % 360,
    aura_intensity: clampUnit(0.35 + Math.abs(a) * 0.35 + Math.abs(p) * 0.25),
  };
}

export function createBaselineMindState(): StageMindState {
  const pad: PadCoordinates = { pleasure: 0.28, arousal: 0.14, dominance: 0.08 };
  return {
    autonomy_level: "L1",
    kill_switch: { active: false, reason: "", generation: 0 },
    affect: {
      pad,
      drives: {
        boredom: 0.12,
        curiosity: 0.44,
        social_energy: 0.78,
        playfulness: 0.36,
      },
    },
    mood: "happy",
    tick_count: 1,
    pending_impulses: 0,
    inner_thought: "Soft starlight desk check-in — ready whenever you need me.",
    spoken_text: null,
    expression_weights: padToExpressionsLocal(pad),
  };
}

function normalizeUrl(raw: string): string {
  const trimmed = raw.trim().replace(/\/+$/, "");
  return trimmed || DEFAULT_BACKEND_URL;
}

function buildHeaders(token?: string | null): HeadersInit {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  if (token && token.trim()) {
    headers.Authorization = `Bearer ${token.trim()}`;
  }
  return headers;
}

function mapBackendJson(raw: Record<string, unknown>): StageMindState {
  const affect = (raw.affect as Record<string, unknown> | undefined) ?? {};
  const padRaw = (affect.pad as Partial<PadCoordinates> | undefined) ?? {};
  const drivesRaw = (affect.drives as Record<string, number> | undefined) ?? {};
  const pad: PadCoordinates = {
    pleasure: Number(padRaw.pleasure ?? 0),
    arousal: Number(padRaw.arousal ?? 0),
    dominance: Number(padRaw.dominance ?? 0),
  };
  const lastEvent = raw.last_event as Record<string, unknown> | undefined;
  const outcome = (lastEvent?.outcome as Record<string, unknown> | undefined) ?? lastEvent;

  return {
    autonomy_level: (raw.autonomy_level as AutonomyLevel | undefined) ?? "L1",
    kill_switch: (raw.kill_switch as KillSwitchState | undefined) ?? {
      active: false,
      reason: "",
      generation: 0,
    },
    affect: {
      pad,
      drives: {
        boredom: Number(drivesRaw.boredom ?? 0.1),
        curiosity: Number(drivesRaw.curiosity ?? 0.35),
        social_energy: Number(drivesRaw.social_energy ?? 0.75),
        playfulness: Number(drivesRaw.playfulness ?? 0.3),
      },
    },
    mood: String(raw.mood ?? "neutral"),
    tick_count: Number(raw.tick_count ?? 0),
    pending_impulses: Number(raw.pending_impulses ?? 0),
    inner_thought:
      typeof outcome?.inner_thought === "string"
        ? outcome.inner_thought
        : typeof outcome?.thought === "string"
          ? outcome.thought
          : null,
    spoken_text: typeof outcome?.spoken_text === "string" ? outcome.spoken_text : null,
    expression_weights: padToExpressionsLocal(pad),
  };
}

export class StageBridge {
  readonly tauriActive: boolean;
  backendUrl: string;
  token: string | null;
  private localFallbackState: StageMindState = createBaselineMindState();

  constructor(backendUrl = DEFAULT_BACKEND_URL, token: string | null = null) {
    this.tauriActive = isTauriRuntime();
    this.backendUrl = normalizeUrl(backendUrl);
    this.token = token;
  }

  get backendUrlValue(): string {
    return this.backendUrl;
  }

  getBackendVrmUrl(): string {
    return `${this.backendUrl}/api/avatar/yuna.vrm`;
  }

  async loadDefaultVrmBytes(): Promise<Uint8Array | null> {
    if (!this.tauriActive) {
      return null;
    }
    try {
      const bytes = await invoke<number[] | null>("load_default_vrm");
      if (!bytes || bytes.length === 0) {
        return null;
      }
      return new Uint8Array(bytes);
    } catch {
      return null;
    }
  }

  async getConfig(): Promise<StageConfigSnapshot> {
    if (this.tauriActive) {
      return invoke<StageConfigSnapshot>("get_stage_config");
    }
    return {
      backend_url: this.backendUrl,
      click_through: false,
      always_on_top: true,
      autonomy_level: this.localFallbackState.autonomy_level,
      kill_switch_active: this.localFallbackState.kill_switch.active,
      kill_switch_reason: this.localFallbackState.kill_switch.reason,
      hotkey_label: "Ctrl+Shift+Y",
      expression_weights: this.localFallbackState.expression_weights,
    };
  }

  async setClickThrough(enabled: boolean): Promise<boolean> {
    if (this.tauriActive) {
      return invoke<boolean>("set_click_through", { enabled });
    }
    return enabled;
  }

  async fetchMindState(): Promise<{ state: StageMindState; connected: boolean }> {
    if (this.tauriActive) {
      try {
        const state = await invoke<StageMindState>("fetch_mind_state", {
          baseUrl: this.backendUrl,
          token: this.token,
        });
        this.localFallbackState = state;
        return { state, connected: true };
      } catch {
        return { state: this.localFallbackState, connected: false };
      }
    }

    try {
      const controller = new AbortController();
      const timer = window.setTimeout(() => controller.abort(), 1400);
      const res = await fetch(`${this.backendUrl}/api/brain/mind-state`, {
        headers: buildHeaders(this.token),
        signal: controller.signal,
      });
      window.clearTimeout(timer);
      if (!res.ok) {
        return { state: this.localFallbackState, connected: false };
      }
      const data = (await res.json()) as Record<string, unknown>;
      const mapped = mapBackendJson(data);
      this.localFallbackState = mapped;
      return { state: mapped, connected: true };
    } catch {
      return { state: this.localFallbackState, connected: false };
    }
  }

  async setAutonomyLevel(level: AutonomyLevel): Promise<AutonomyLevel> {
    this.localFallbackState.autonomy_level = level;
    if (this.tauriActive) {
      try {
        await invoke("set_autonomy_level", {
          baseUrl: this.backendUrl,
          token: this.token,
          level,
        });
      } catch {
        // Keep responsive local HUD state if backend is offline.
      }
      return level;
    }

    try {
      await fetch(`${this.backendUrl}/api/autonomy/level`, {
        method: "POST",
        headers: buildHeaders(this.token),
        body: JSON.stringify({ level }),
      });
    } catch {
      // Browser standalone fallback.
    }
    return level;
  }

  async triggerKillSwitch(reason = "desktop_stage_panic_kill"): Promise<KillSwitchState> {
    const next: KillSwitchState = {
      active: true,
      reason,
      generation: this.localFallbackState.kill_switch.generation + 1,
    };
    this.localFallbackState.kill_switch = next;
    this.localFallbackState.inner_thought =
      "Kill-switch engaged — autonomous speech and tools are paused.";

    if (this.tauriActive) {
      try {
        const res = await invoke<KillSwitchState>("trigger_kill_switch", {
          baseUrl: this.backendUrl,
          token: this.token,
          reason,
        });
        this.localFallbackState.kill_switch = res;
        return res;
      } catch {
        return next;
      }
    }

    try {
      const res = await fetch(`${this.backendUrl}/api/autonomy/kill`, {
        method: "POST",
        headers: buildHeaders(this.token),
        body: JSON.stringify({ active: true, action: "trigger", reason }),
      });
      if (res.ok) {
        const json = (await res.json()) as { kill_switch?: KillSwitchState };
        if (json.kill_switch) {
          this.localFallbackState.kill_switch = json.kill_switch;
          return json.kill_switch;
        }
      }
    } catch {
      // Browser standalone fallback.
    }
    return next;
  }

  async resetKillSwitch(): Promise<KillSwitchState> {
    const next: KillSwitchState = {
      active: false,
      reason: "",
      generation: this.localFallbackState.kill_switch.generation + 1,
    };
    this.localFallbackState.kill_switch = next;
    this.localFallbackState.inner_thought =
      "Kill-switch cleared — resuming gentle companion presence.";

    if (this.tauriActive) {
      try {
        const res = await invoke<KillSwitchState>("reset_kill_switch", {
          baseUrl: this.backendUrl,
          token: this.token,
        });
        this.localFallbackState.kill_switch = res;
        return res;
      } catch {
        return next;
      }
    }

    try {
      const res = await fetch(`${this.backendUrl}/api/autonomy/kill`, {
        method: "POST",
        headers: buildHeaders(this.token),
        body: JSON.stringify({ active: false, action: "reset" }),
      });
      if (res.ok) {
        const json = (await res.json()) as { kill_switch?: KillSwitchState };
        if (json.kill_switch) {
          this.localFallbackState.kill_switch = json.kill_switch;
          return json.kill_switch;
        }
      }
    } catch {
      // Browser standalone fallback.
    }
    return next;
  }

  async stepMindTick(summary: string): Promise<StageMindState> {
    if (this.tauriActive) {
      try {
        const state = await invoke<StageMindState>("step_mind_tick", {
          baseUrl: this.backendUrl,
          token: this.token,
          summary,
        });
        this.localFallbackState = state;
        return state;
      } catch {
        // Fall through to deterministic local pulse.
      }
    } else {
      try {
        const res = await fetch(`${this.backendUrl}/api/brain/mind-tick`, {
          method: "POST",
          headers: buildHeaders(this.token),
          body: JSON.stringify({
            impulse_summary: summary,
            impulse_kind: "desktop_stage",
            impulse_priority: "Normal",
          }),
        });
        if (res.ok) {
          const json = (await res.json()) as { state?: Record<string, unknown> };
          if (json.state) {
            const mapped = mapBackendJson(json.state);
            this.localFallbackState = mapped;
            return mapped;
          }
        }
      } catch {
        // Offline demo pulse fallback.
      }
    }

    this.localFallbackState.tick_count += 1;
    const moods = [
      {
        mood: "curious",
        pad: { pleasure: 0.24, arousal: 0.42, dominance: 0.12 },
        thought: "Noticed a quiet spark on screen — wondering what we are building next.",
      },
      {
        mood: "teasing",
        pad: { pleasure: 0.48, arousal: 0.36, dominance: 0.34 },
        thought: "Still focused? Remember to blink and stretch for a second, okay?",
      },
      {
        mood: "happy",
        pad: { pleasure: 0.56, arousal: 0.22, dominance: 0.18 },
        thought: "Everything feels crisp and smooth right now — nice momentum!",
      },
      {
        mood: "focused",
        pad: { pleasure: 0.18, arousal: 0.12, dominance: 0.45 },
        thought: "Keeping the noise down so you can stay in flow.",
      },
    ];
    const pick = moods[this.localFallbackState.tick_count % moods.length];
    this.localFallbackState.mood = pick.mood;
    this.localFallbackState.affect.pad = pick.pad;
    this.localFallbackState.inner_thought = pick.thought;
    this.localFallbackState.spoken_text = pick.thought;
    this.localFallbackState.expression_weights = padToExpressionsLocal(pick.pad);
    return { ...this.localFallbackState };
  }

  async subscribeTauriEvents(handlers: {
    onClickThrough: (enabled: boolean) => void;
    onAutonomyLevel: (level: AutonomyLevel) => void;
    onKillSwitch: (state: KillSwitchState) => void;
  }): Promise<() => void> {
    if (!this.tauriActive) {
      return () => {};
    }
    const unlisteners: UnlistenFn[] = [];
    unlisteners.push(
      await listen<boolean>("yuna://click-through", (ev) => handlers.onClickThrough(ev.payload))
    );
    unlisteners.push(
      await listen<AutonomyLevel>("yuna://autonomy-level", (ev) =>
        handlers.onAutonomyLevel(ev.payload)
      )
    );
    unlisteners.push(
      await listen<KillSwitchState>("yuna://kill-switch", (ev) =>
        handlers.onKillSwitch(ev.payload)
      )
    );
    return () => {
      for (const unlisten of unlisteners) {
        unlisten();
      }
    };
  }
}
