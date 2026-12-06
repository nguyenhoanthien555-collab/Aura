import type { Live2DFrameState, Live2DHostBridge, YunaLive2DAdapter } from "./types";

/**
 * Installs `window.__YUNA_LIVE2D__` so an optional Live2D Cubism 5 runtime
 * can attach cleanly and receive PAD expression weights, RMS lip-sync, and gaze.
 */
export function installLive2DHook(): Live2DHostBridge {
  if (window.__YUNA_LIVE2D__) {
    return window.__YUNA_LIVE2D__;
  }

  let currentAdapter: YunaLive2DAdapter | null = null;

  const bridge: Live2DHostBridge = {
    version: "1.0.0",
    get adapter() {
      return currentAdapter;
    },
    registerAdapter(adapter: YunaLive2DAdapter) {
      if (currentAdapter && currentAdapter !== adapter) {
        currentAdapter.dispose?.();
      }
      currentAdapter = adapter;
      window.dispatchEvent(
        new CustomEvent("yuna:live2d-adapter-changed", {
          detail: { active: true, name: adapter.name },
        })
      );
    },
    unregisterAdapter() {
      if (currentAdapter) {
        currentAdapter.dispose?.();
        currentAdapter = null;
        window.dispatchEvent(
          new CustomEvent("yuna:live2d-adapter-changed", {
            detail: { active: false, name: null },
          })
        );
      }
    },
    getAdapter() {
      return currentAdapter;
    },
    async loadModel(sourceUrl: string) {
      if (!currentAdapter) {
        return false;
      }
      await currentAdapter.loadModel(sourceUrl);
      return true;
    },
    syncFrame(frame: Live2DFrameState) {
      if (!currentAdapter) {
        return;
      }
      currentAdapter.setExpressions(frame.expressions, frame.mood);
      currentAdapter.setLipSync(frame.lipSyncRms);
      currentAdapter.setGaze(frame.gazeX, frame.gazeY);
      currentAdapter.update(frame);
    },
  };

  window.__YUNA_LIVE2D__ = bridge;
  return bridge;
}
