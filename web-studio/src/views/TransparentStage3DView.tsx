import { useEffect, useRef } from 'react';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { VRM, VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';
import { useAvatarPerformance } from '../hooks/useAvatarPerformance';
import { renderDeadline } from '../utils/avatarPerformance';
import { useFaceTrackingReceiver } from '../hooks/useFaceTracking';
import type { StageAvatarProps } from '../types/yuna';
import {
  applyNaturalIdlePose,
  VrmPerformance,
  frameVrmCamera,
  attachYunaAccessories,
  enhanceVrmLookDev,
  setupAnimeVrmLighting,
} from '../utils/vrmLookDev';

interface Stage3DProps extends StageAvatarProps {
  antialias: boolean;
  accessories: boolean;
  onUnavailable: () => void;
}

export function TransparentStage3DView({
  token, cameraMode, targetFps, antialias, accessories, onUnavailable,
  pleasure, arousal, mood, killActive,
}: Stage3DProps) {
  const { getActiveFrame } = useFaceTrackingReceiver(token);
  const getTrackedFrameRef = useRef(getActiveFrame);
  getTrackedFrameRef.current = getActiveFrame;

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const player = useAvatarPerformance(killActive);
  const stateRef = useRef({ pleasure, arousal, mood, killActive });
  stateRef.current = { pleasure, arousal, mood, killActive };

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({
        canvas,
        alpha: true,
        antialias,
        powerPreference: 'low-power',
        preserveDrawingBuffer: false,
      });
    } catch {
      onUnavailable();
      return;
    }

    // Keep pixelRatio = 1 to minimize GPU/VRAM load alongside osu! and TikTok Live Studio.
    renderer.setPixelRatio(1);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.NoToneMapping;
    renderer.toneMappingExposure = 1;
    renderer.setClearColor(0x000000, 0);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(
      28,
      Math.max(1, window.innerWidth) / Math.max(1, window.innerHeight),
      0.01,
      100
    );

    const applyCamera = () => {
      const w = Math.max(1, window.innerWidth);
      const h = Math.max(1, window.innerHeight);
      const aspect = w / h;
      renderer.setSize(w, h, false);
      frameVrmCamera(camera, cameraMode, aspect);
    };
    applyCamera();
    window.addEventListener('resize', applyCamera);
    canvas.addEventListener('webglcontextlost', onUnavailable);

    setupAnimeVrmLighting(scene);

    let disposed = false;
    let activeVrm: VRM | null = null;
    let rafId = 0;
    let elapsed = 0;
    let lastTime = performance.now();
    let lastRendered = 0;
    const controller = new VrmPerformance();
    let prevTrackingActive = false;
    document.documentElement.dataset.trackingActive = 'false';

    const loader = new GLTFLoader();
    loader.register((parser) => new VRMLoaderPlugin(parser));

    loader.load(
      '/api/avatar/yuna.vrm',
      (gltf) => {
        if (disposed) {
          VRMUtils.deepDispose(gltf.scene);
          return;
        }
        const vrm = gltf.userData.vrm as VRM | undefined;
        if (!vrm) {
          VRMUtils.deepDispose(gltf.scene);
          onUnavailable();
          return;
        }
        const metaVersion = (vrm.meta as { metaVersion?: string } | undefined)?.metaVersion;
        if (metaVersion === '0') {
          VRMUtils.rotateVRM0(vrm);
        }
        gltf.scene.traverse((obj) => {
          if ((obj as THREE.Mesh).isMesh) {
            obj.frustumCulled = false;
          }
        });
        activeVrm = vrm;
        enhanceVrmLookDev(vrm);
        if (accessories) {
          attachYunaAccessories(vrm);
        }
        vrm.scene.rotation.y += 0.075;
        scene.add(vrm.scene);
        applyNaturalIdlePose(vrm, 0);
        vrm.update(0.016);
        renderer.render(scene, camera);
        document.documentElement.dataset.vrmLoaded = 'true';
      },
      undefined,
      () => {
        if (!disposed) {
          onUnavailable();
        }
      }
    );

    const loop = (now: number) => {
      rafId = requestAnimationFrame(loop);
      if (document.hidden) {
        lastTime = now;
        return;
      }
      const cur = stateRef.current;
      const tracked = !cur.killActive ? getTrackedFrameRef.current(now) : null;
      const trackingNow = tracked !== null;
      if (trackingNow !== prevTrackingActive) {
        prevTrackingActive = trackingNow;
        document.documentElement.dataset.trackingActive = trackingNow ? 'true' : 'false';
      }

      const frame = player.sample(now, trackingNow);
      const active = !cur.killActive && (trackingNow || frame.active || controller.blinking);
      const deadline = renderDeadline(lastRendered, now, active ? targetFps : Math.min(targetFps, 18));
      if (deadline === null) return;
      lastRendered = deadline;
      const dt = Math.min(0.08, Math.max(0.001, (now - lastTime) / 1000));
      lastTime = now;
      elapsed += dt;

      if (!activeVrm) return;
      controller.update(activeVrm, cur, tracked, frame, elapsed, dt);
      activeVrm.update(dt);
      renderer.render(scene, camera);
    };

    rafId = requestAnimationFrame(loop);

    return () => {
      disposed = true;
      cancelAnimationFrame(rafId);
      window.removeEventListener('resize', applyCamera);
      canvas.removeEventListener('webglcontextlost', onUnavailable);
      if (activeVrm) {
        VRMUtils.deepDispose(activeVrm.scene);
      }
      renderer.dispose();
    };
  }, [cameraMode, targetFps, player, antialias, accessories, onUnavailable]);

  return (
    <main className="transparent-stage-root" data-tauri-drag-region="" aria-label="YUNA Transparent VRoid Output Stage">
      <canvas ref={canvasRef} className="transparent-stage-canvas" />
    </main>
  );
}
