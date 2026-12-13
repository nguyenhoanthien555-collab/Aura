import { useEffect, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { VRM, VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';
import { getStoredToken } from '../api/client';
import { useFaceTrackingReceiver } from '../hooks/useFaceTracking';
import { useMindStream } from '../hooks/useMindStream';
import {
  applyNaturalIdlePose,
  applyTrackedVrmPose,
  attachYunaAccessories,
  enhanceVrmLookDev,
  setupAnimeVrmLighting,
} from '../utils/vrmLookDev';

type OutputBgMode = 'transparent' | 'chroma-green' | 'chroma-magenta';
type CameraMode = 'portrait' | 'full';

function clamp(v: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, v));
}

export function TransparentStageView() {
  const params = useMemo(() => new URLSearchParams(window.location.search), []);
  const rawOutput = params.get('output') || 'transparent';
  const bgMode: OutputBgMode =
    rawOutput === 'chroma-green' || rawOutput === 'chroma-magenta' ? rawOutput : 'transparent';
  const cameraMode: CameraMode = params.get('camera') === 'full' ? 'full' : 'portrait';
  const targetFps = clamp(Number(params.get('fps') || '30') || 30, 15, 60);
  const token = params.get('token') ?? getStoredToken();

  const { snapshot, events } = useMindStream(token);
  const { getActiveFrame } = useFaceTrackingReceiver(token);
  const getTrackedFrameRef = useRef(getActiveFrame);
  getTrackedFrameRef.current = getActiveFrame;

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const speechBurstUntilRef = useRef<number>(0);
  const lastSpokenRef = useRef<string | null>(null);
  const lipSyncRef = useRef<{ frames: number[]; frameMs: number; startedAt: number } | null>(null);
  const stateRef = useRef({
    pleasure: 0.25,
    arousal: 0.14,
    mood: 'neutral',
    killActive: false,
  });

  useEffect(() => {
    const onMessage = (ev: MessageEvent) => {
      const data = ev.data as { type?: string; frames?: unknown; frameMs?: unknown } | null;
      if (!data || data.type !== 'yuna_lip_sync' || !Array.isArray(data.frames)) {
        return;
      }
      const frames = data.frames
        .map((v) => Number(v))
        .filter((v) => Number.isFinite(v) && v >= 0);
      if (frames.length === 0) return;
      const frameMs = clamp(Number(data.frameMs) || 20, 5, 100);
      lipSyncRef.current = {
        frames,
        frameMs,
        startedAt: performance.now(),
      };
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, []);

  const latestEvent = events[0];
  const latestOutcome = latestEvent?.outcome;
  const latestSpoken =
    latestOutcome && latestOutcome.status === 'thought_applied' ? latestOutcome.spoken_text : null;

  useEffect(() => {
    if (latestSpoken && latestSpoken !== lastSpokenRef.current) {
      lastSpokenRef.current = latestSpoken;
      speechBurstUntilRef.current =
        performance.now() + Math.min(4200, 900 + latestSpoken.length * 42);
    }
  }, [latestSpoken]);

  stateRef.current = {
    pleasure: clamp(snapshot?.affect.pad.pleasure ?? 0.22, -1, 1),
    arousal: clamp(snapshot?.affect.pad.arousal ?? 0.12, -1, 1),
    mood: snapshot?.mood ?? 'neutral',
    killActive: snapshot?.kill_switch.active ?? false,
  };

  useEffect(() => {
    const html = document.documentElement;
    const body = document.body;
    const prevHtmlBg = html.style.backgroundColor;
    const prevBodyBg = body.style.backgroundColor;
    const prevHtmlBgImg = html.style.backgroundImage;
    const prevBodyBgImg = body.style.backgroundImage;
    const prevOverflow = body.style.overflow;

    const bgColor =
      bgMode === 'chroma-green'
        ? '#00ff00'
        : bgMode === 'chroma-magenta'
          ? '#ff00ff'
          : 'transparent';

    html.style.setProperty('background-color', bgColor, 'important');
    body.style.setProperty('background-color', bgColor, 'important');
    html.style.setProperty('background-image', 'none', 'important');
    body.style.setProperty('background-image', 'none', 'important');
    body.style.overflow = 'hidden';

    return () => {
      html.style.backgroundColor = prevHtmlBg;
      body.style.backgroundColor = prevBodyBg;
      html.style.backgroundImage = prevHtmlBgImg;
      body.style.backgroundImage = prevBodyBgImg;
      body.style.overflow = prevOverflow;
    };
  }, [bgMode]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({
        canvas,
        alpha: true,
        antialias: params.get('aa') !== '0',
        powerPreference: 'low-power',
        preserveDrawingBuffer: false,
      });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'WebGL unavailable');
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
      camera.aspect = aspect;
      if (cameraMode === 'full') {
        camera.position.set(0.04, 0.9, Math.max(3.6, 2.3 / Math.max(0.45, aspect)));
        camera.lookAt(0, 0.86, 0);
      } else {
        camera.position.set(0.01, 1.38, Math.max(1.06, 0.92 / Math.max(0.45, aspect)));
        camera.lookAt(0, 1.33, 0);
      }
      camera.updateProjectionMatrix();
    };
    applyCamera();
    window.addEventListener('resize', applyCamera);

    setupAnimeVrmLighting(scene);

    let disposed = false;
    let activeVrm: VRM | null = null;
    let rafId = 0;
    let elapsed = 0;
    let lastTime = performance.now();
    let lastRendered = 0;
    let blinkTimer = 0;
    let blinkDuration = 0;
    let prevTrackingActive = false;
    document.documentElement.dataset.trackingActive = 'false';

    const loader = new GLTFLoader();
    loader.register((parser) => new VRMLoaderPlugin(parser));

    loader.load(
      '/api/avatar/yuna.vrm',
      (gltf) => {
        if (disposed) return;
        const vrm = gltf.userData.vrm as VRM | undefined;
        if (!vrm) {
          setErrorMsg('Invalid VRM asset');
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
        if (params.get('acc') !== '0') {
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
          setErrorMsg('Cannot load /api/avatar/yuna.vrm');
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

      const isAnimatingSpeech =
        !cur.killActive &&
        (trackingNow ||
          lipSyncRef.current !== null ||
          now < speechBurstUntilRef.current ||
          blinkDuration > 0);
      const effectiveFps = trackingNow
        ? Math.max(targetFps, 60)
        : isAnimatingSpeech
          ? targetFps
          : Math.min(targetFps, 18);
      if (effectiveFps < 60) {
        const effectiveMinFrameMs = 1000 / effectiveFps;
        if (now - lastRendered < effectiveMinFrameMs - 0.5) {
          return;
        }
        lastRendered = now - ((now - lastRendered) % effectiveMinFrameMs);
      } else {
        lastRendered = now;
      }
      const dt = Math.min(0.08, Math.max(0.001, (now - lastTime) / 1000));
      lastTime = now;
      elapsed += dt;

      if (!activeVrm) return;
      const t = cur.killActive ? 0 : elapsed;

      let mouthOpen = 0;
      if (!cur.killActive) {
        const activeLip = lipSyncRef.current;
        if (activeLip) {
          const idx = Math.floor((now - activeLip.startedAt) / activeLip.frameMs);
          if (idx >= 0 && idx < activeLip.frames.length) {
            mouthOpen = clamp(activeLip.frames[idx] * 0.34, 0, 0.34);
          } else {
            lipSyncRef.current = null;
          }
        } else if (now < speechBurstUntilRef.current) {
          mouthOpen = 0.12 + 0.18 * Math.abs(Math.sin(now * 0.016));
        }
      }

      if (tracked && !cur.killActive) {
        const mergedFrame =
          mouthOpen > 0
            ? {
                ...tracked,
                mouth: {
                  ...tracked.mouth,
                  aa: Math.max(tracked.mouth.aa, mouthOpen * 2.2),
                },
              }
            : tracked;
        applyTrackedVrmPose(activeVrm, mergedFrame, t, dt);
      } else {
        blinkTimer += dt;
        let blink = cur.killActive ? 0.35 : 0;
        if (!cur.killActive) {
          if (blinkDuration > 0) {
            blinkDuration -= dt;
            blink = Math.sin((1 - Math.max(0, blinkDuration) / 0.14) * Math.PI);
          } else if (blinkTimer >= 4.0 - cur.arousal * 1.1) {
            blinkTimer = 0;
            blinkDuration = 0.14;
          }
        }

        applyNaturalIdlePose(activeVrm, t);

        const em = activeVrm.expressionManager;
        if (em) {
          em.setValue(
            'happy',
            cur.killActive ? 0 : clamp(0.04 + Math.max(0, cur.pleasure - 0.15) * 0.42, 0, 0.42)
          );
          em.setValue('relaxed', cur.killActive ? 0 : 0.08);
          em.setValue(
            'surprised',
            cur.mood === 'curious' ? clamp(Math.max(0, cur.arousal) * 0.32, 0, 0.35) : 0
          );
          em.setValue('sad', cur.killActive ? 0.25 : clamp(Math.max(0, -cur.pleasure) * 0.3, 0, 0.32));
          em.setValue('blinkLeft', 0);
          em.setValue('blinkRight', 0);
          em.setValue('blink', blink);
          em.setValue('aa', Math.min(0.32, mouthOpen));
          em.setValue('ih', Math.min(0.14, mouthOpen * 0.4));
          em.setValue('ou', 0);
          em.setValue('ee', 0);
          em.setValue('oh', 0);
          em.setValue('angry', 0);
        }
      }

      activeVrm.update(dt);
      renderer.render(scene, camera);
    };

    rafId = requestAnimationFrame(loop);

    return () => {
      disposed = true;
      cancelAnimationFrame(rafId);
      window.removeEventListener('resize', applyCamera);
      if (activeVrm) {
        VRMUtils.deepDispose(activeVrm.scene);
      }
      renderer.dispose();
    };
  }, [cameraMode, targetFps]);

  return (
    <main className="transparent-stage-root" aria-label="YUNA Transparent VRoid Output Stage">
      <canvas ref={canvasRef} className="transparent-stage-canvas" />
      {errorMsg && <div className="transparent-stage-error">{errorMsg}</div>}
    </main>
  );
}
