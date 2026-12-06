import { useEffect, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { VRM, VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';
import { getStoredToken } from '../api/client';
import { useMindStream } from '../hooks/useMindStream';

type OutputBgMode = 'transparent' | 'chroma-green' | 'chroma-magenta';
type CameraMode = 'portrait' | 'full';

function clamp(v: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, v));
}

function rotateVrmBone(
  vrm: VRM,
  name: Parameters<NonNullable<VRM['humanoid']>['getNormalizedBoneNode']>[0],
  x: number,
  y: number,
  z: number
) {
  const bone = vrm.humanoid?.getNormalizedBoneNode(name);
  if (bone) {
    bone.rotation.set(x, y, z);
  }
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
        camera.position.set(0.02, 1.35, Math.max(1.38, 1.15 / Math.max(0.45, aspect)));
        camera.lookAt(0, 1.3, 0);
      }
      camera.updateProjectionMatrix();
    };
    applyCamera();
    window.addEventListener('resize', applyCamera);

    // Calibrated YUNA-VTuber MToon lighting rig
    const hemi = new THREE.HemisphereLight(0xfff6ff, 0x8b91ad, 0.88);
    scene.add(hemi);
    const key = new THREE.DirectionalLight(0xfff6ed, 0.92);
    key.position.set(-2, 3, 4);
    scene.add(key);
    const rim = new THREE.DirectionalLight(0xd3c1ff, 0.45);
    rim.position.set(2, 2, -2);
    scene.add(rim);
    const fill = new THREE.DirectionalLight(0xd3fff6, 0.25);
    fill.position.set(2, 1, 3);
    scene.add(fill);

    let disposed = false;
    let activeVrm: VRM | null = null;
    let rafId = 0;
    let elapsed = 0;
    let lastTime = performance.now();
    let lastRendered = 0;
    let blinkTimer = 0;
    let blinkDuration = 0;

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
        scene.add(vrm.scene);
        rotateVrmBone(vrm, 'leftUpperArm', -0.075, 0, -1.41);
        rotateVrmBone(vrm, 'rightUpperArm', -0.075, 0, 1.41);
        rotateVrmBone(vrm, 'leftLowerArm', -0.18, -0.08, -0.06);
        rotateVrmBone(vrm, 'rightLowerArm', -0.18, 0.08, 0.06);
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
      const isAnimatingSpeech =
        !stateRef.current.killActive &&
        (lipSyncRef.current !== null || now < speechBurstUntilRef.current || blinkDuration > 0);
      const effectiveFps = isAnimatingSpeech ? targetFps : Math.min(targetFps, 18);
      const effectiveMinFrameMs = 1000 / effectiveFps;
      if (now - lastRendered < effectiveMinFrameMs - 0.5) {
        return;
      }
      lastRendered = now - ((now - lastRendered) % effectiveMinFrameMs);
      const dt = Math.min(0.08, Math.max(0.001, (now - lastTime) / 1000));
      lastTime = now;
      elapsed += dt;

      if (!activeVrm) return;
      const cur = stateRef.current;
      const t = cur.killActive ? 0 : elapsed;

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

      rotateVrmBone(activeVrm, 'spine', Math.sin(t * 1.55) * 0.008, 0, Math.sin(t * 0.51) * 0.014);
      rotateVrmBone(
        activeVrm,
        'chest',
        Math.sin(t * 1.55) * 0.012,
        Math.sin(t * 0.37) * 0.016,
        -Math.sin(t * 0.51) * 0.006
      );
      rotateVrmBone(
        activeVrm,
        'head',
        Math.sin(t * 0.69) * 0.022,
        Math.sin(t * 0.37) * 0.036,
        Math.sin(t * 0.53) * 0.024
      );
      rotateVrmBone(activeVrm, 'leftUpperArm', -0.075, 0, -1.41 + Math.sin(t * 0.78) * 0.013);
      rotateVrmBone(activeVrm, 'rightUpperArm', -0.075, 0, 1.41 + Math.sin(t * 0.78 + 1) * 0.013);
      rotateVrmBone(activeVrm, 'leftLowerArm', -0.18, -0.08, -0.06);
      rotateVrmBone(activeVrm, 'rightLowerArm', -0.18, 0.08, 0.06);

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

      const em = activeVrm.expressionManager;
      if (em) {
        em.setValue('happy', cur.killActive ? 0 : clamp(Math.max(0, cur.pleasure) * 0.42, 0, 0.42));
        em.setValue('relaxed', cur.killActive ? 0 : 0.14);
        em.setValue(
          'surprised',
          cur.mood === 'curious' ? clamp(Math.max(0, cur.arousal) * 0.32, 0, 0.35) : 0
        );
        em.setValue('sad', cur.killActive ? 0.25 : clamp(Math.max(0, -cur.pleasure) * 0.3, 0, 0.32));
        em.setValue('blink', blink);
        em.setValue('aa', Math.min(0.32, mouthOpen));
        em.setValue('ih', Math.min(0.14, mouthOpen * 0.4));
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
