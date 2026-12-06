import "./styles.css";
import { StageBridge, createBaselineMindState, isTauriRuntime } from "./bridge";
import { installLive2DHook } from "./live2dHook";
import type { AutonomyLevel, StageMindState } from "./types";
import { YunaStageRenderer } from "./vrmStage";

function formatSigned(value: number): string {
  const safe = Number.isFinite(value) ? value : 0;
  const sign = safe >= 0 ? "+" : "";
  return `${sign}${safe.toFixed(2)}`;
}

function bipolarPercent(value: number): number {
  const clamped = Math.max(-1, Math.min(1, Number.isFinite(value) ? value : 0));
  return Math.round(((clamped + 1) / 2) * 100);
}

function bootstrap() {
  if (!isTauriRuntime()) {
    document.body.classList.add("browser-preview");
  }

  const canvas = document.getElementById("stage-canvas") as HTMLCanvasElement;
  const runtimeBadge = document.getElementById("runtime-badge")!;
  const btnClickThrough = document.getElementById("btn-click-through")!;
  const clickThroughLabel = document.getElementById("click-through-label")!;
  const btnMindTick = document.getElementById("btn-mind-tick")!;
  const thoughtText = document.getElementById("thought-text")!;
  const moodDot = document.getElementById("mood-dot")!;
  const moodLabel = document.getElementById("mood-label")!;
  const padPFill = document.getElementById("pad-p-fill") as HTMLElement;
  const padAFill = document.getElementById("pad-a-fill") as HTMLElement;
  const padDFill = document.getElementById("pad-d-fill") as HTMLElement;
  const padPVal = document.getElementById("pad-p-val")!;
  const padAVal = document.getElementById("pad-a-val")!;
  const padDVal = document.getElementById("pad-d-val")!;
  const btnKillSwitch = document.getElementById("btn-kill-switch")!;
  const killLabel = document.getElementById("kill-label")!;
  const vrmInput = document.getElementById("vrm-file-input") as HTMLInputElement;
  const avatarSourceLabel = document.getElementById("avatar-source-label")!;
  const dropOverlay = document.getElementById("drop-overlay")!;
  const dialButtons = Array.from(document.querySelectorAll<HTMLButtonElement>(".dial-btn"));

  const params = new URLSearchParams(window.location.search);
  const bridge = new StageBridge(
    params.get("backend") ?? undefined,
    params.get("token") ?? null
  );
  const live2dHook = installLive2DHook();

  let currentState: StageMindState = createBaselineMindState();
  let clickThroughEnabled = false;
  let lastSpokenRef: string | null = null;
  let speechBurstEndAt = 0;

  const renderer = new YunaStageRenderer({
    canvas,
    live2dHook,
    onPoke: () => {
      speechBurstEndAt = performance.now() + 900;
      void bridge.stepMindTick("User poked Yuna on desktop stage").then((next) => {
        applyMindState(next);
      });
    },
    onAvatarSourceChanged: (label) => {
      avatarSourceLabel.textContent = label;
    },
  });

  function renderClickThrough(enabled: boolean) {
    clickThroughEnabled = enabled;
    btnClickThrough.classList.toggle("is-locked", enabled);
    btnClickThrough.setAttribute("aria-pressed", String(enabled));
    clickThroughLabel.textContent = enabled ? "Locked" : "Interactive";
  }

  function applyMindState(state: StageMindState, backendOnline?: boolean) {
    currentState = state;
    const moodSlug = (state.mood || "neutral").toLowerCase();
    moodLabel.textContent = moodSlug;
    moodDot.className = `mood-dot mood-${moodSlug}`;

    const { pleasure, arousal, dominance } = state.affect.pad;
    padPFill.style.width = `${bipolarPercent(pleasure)}%`;
    padAFill.style.width = `${bipolarPercent(arousal)}%`;
    padDFill.style.width = `${bipolarPercent(dominance)}%`;
    padPVal.textContent = formatSigned(pleasure);
    padAVal.textContent = formatSigned(arousal);
    padDVal.textContent = formatSigned(dominance);

    if (state.inner_thought) {
      thoughtText.textContent = state.inner_thought;
    }

    if (state.spoken_text && state.spoken_text !== lastSpokenRef) {
      lastSpokenRef = state.spoken_text;
      speechBurstEndAt = performance.now() + Math.min(3400, 900 + state.spoken_text.length * 35);
    }

    for (const btn of dialButtons) {
      btn.classList.toggle("is-active", btn.dataset.level === state.autonomy_level);
    }

    const ksActive = state.kill_switch.active;
    btnKillSwitch.classList.toggle("is-triggered", ksActive);
    btnKillSwitch.setAttribute("aria-pressed", String(ksActive));
    killLabel.textContent = ksActive ? "KILLED" : "SAFE";

    if (backendOnline !== undefined) {
      runtimeBadge.textContent = bridge.tauriActive
        ? backendOnline
          ? "TAURI · LIVE"
          : "TAURI · STAGE"
        : backendOnline
          ? "WEB · LIVE"
          : "STAGE PREVIEW";
      runtimeBadge.classList.toggle("is-live", backendOnline);
    }

    renderer.setAffectState(state.expression_weights, moodSlug, ksActive);
  }

  // Smooth RMS lip-sync envelope loop during active spoken bursts
  window.setInterval(() => {
    const now = performance.now();
    if (now < speechBurstEndAt && !currentState.kill_switch.active) {
      const syllabic =
        0.38 + 0.34 * Math.abs(Math.sin(now * 0.017)) + 0.18 * Math.sin(now * 0.043);
      renderer.setLipSyncRms(syllabic);
    }
  }, 60);

  btnClickThrough.addEventListener("click", async () => {
    const next = await bridge.setClickThrough(!clickThroughEnabled);
    renderClickThrough(next);
  });

  btnMindTick.addEventListener("click", async () => {
    speechBurstEndAt = performance.now() + 1400;
    const next = await bridge.stepMindTick("Manual stage pulse");
    applyMindState(next);
  });

  for (const btn of dialButtons) {
    btn.addEventListener("click", async () => {
      const level = (btn.dataset.level as AutonomyLevel | undefined) ?? "L1";
      const updated = await bridge.setAutonomyLevel(level);
      currentState = { ...currentState, autonomy_level: updated };
      applyMindState(currentState);
    });
  }

  async function toggleKillSwitch(reason = "desktop_stage_panic_kill") {
    const ks = currentState.kill_switch.active
      ? await bridge.resetKillSwitch()
      : await bridge.triggerKillSwitch(reason);
    currentState = {
      ...currentState,
      kill_switch: ks,
      inner_thought: ks.active
        ? "Kill-switch engaged — autonomous speech and tools are paused."
        : "Kill-switch cleared — resuming calm companion presence.",
    };
    applyMindState(currentState);
  }

  btnKillSwitch.addEventListener("click", () => {
    void toggleKillSwitch("hud_panic_button");
  });

  window.addEventListener("keydown", (ev) => {
    if (ev.ctrlKey && ev.shiftKey && ev.key.toLowerCase() === "y") {
      ev.preventDefault();
      void toggleKillSwitch("hotkey_ctrl_shift_y");
    }
  });

  // File picker + Drag-and-Drop .vrm loading
  async function handleVrmFile(file: File | undefined | null) {
    if (!file) return;
    try {
      await renderer.loadVrmFile(file);
    } catch (err) {
      thoughtText.textContent =
        err instanceof Error ? `Could not load VRM: ${err.message}` : "Could not load VRM file.";
    }
  }

  async function autoLoadCanonicalVrm() {
    const explicitVrm = params.get("vrm");
    if (explicitVrm) {
      try {
        await renderer.loadVrmUrl(explicitVrm, "YUNA VRoid");
        return;
      } catch {
        // Fall through to Tauri/backend discovery.
      }
    }

    const tauriBytes = await bridge.loadDefaultVrmBytes();
    if (tauriBytes) {
      try {
        const copy = new Uint8Array(tauriBytes.byteLength);
        copy.set(tauriBytes);
        await renderer.loadVrmFromArrayBuffer(copy.buffer, "YUNA VRoid");
        return;
      } catch {
        // Fall through to HTTP URLs.
      }
    }

    const urls = [bridge.getBackendVrmUrl(), "/yuna.vrm"];
    for (const url of urls) {
      try {
        await renderer.loadVrmUrl(url, "YUNA VRoid");
        return;
      } catch {
        // Try next candidate.
      }
    }

    avatarSourceLabel.textContent = "Drop yuna.vrm";
  }

  void autoLoadCanonicalVrm();

  vrmInput.addEventListener("change", () => {
    const file = vrmInput.files?.[0];
    void handleVrmFile(file);
  });

  window.addEventListener("dragover", (ev) => {
    ev.preventDefault();
    dropOverlay.hidden = false;
  });
  window.addEventListener("dragleave", (ev) => {
    if (ev.relatedTarget === null) {
      dropOverlay.hidden = true;
    }
  });
  window.addEventListener("drop", (ev) => {
    ev.preventDefault();
    dropOverlay.hidden = true;
    const file = ev.dataTransfer?.files?.[0];
    void handleVrmFile(file);
  });

  // Initial sync & periodic backend refresh
  applyMindState(currentState, false);
  void bridge.getConfig().then((cfg) => {
    renderClickThrough(cfg.click_through);
  });
  void bridge.fetchMindState().then(({ state, connected }) => {
    applyMindState(state, connected);
  });
  void bridge.subscribeTauriEvents({
    onClickThrough: renderClickThrough,
    onAutonomyLevel: (level) => {
      currentState = { ...currentState, autonomy_level: level };
      applyMindState(currentState);
    },
    onKillSwitch: (ks) => {
      currentState = { ...currentState, kill_switch: ks };
      applyMindState(currentState);
    },
  });

  window.setInterval(() => {
    void bridge.fetchMindState().then(({ state, connected }) => {
      applyMindState(state, connected);
    });
  }, 5000);
}

bootstrap();
