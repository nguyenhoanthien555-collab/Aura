import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { VRM, VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';
import { useAvatarPerformance } from '../hooks/useAvatarPerformance';
import { renderDeadline } from '../utils/avatarPerformance';
import { useFaceTrackingReceiver } from '../hooks/useFaceTracking';
import type { AffectState } from '../types/yuna';
import {
  applyNaturalIdlePose,
  VrmPerformance,
  frameVrmCamera,
  attachYunaAccessories,
  enhanceVrmLookDev,
  setupAnimeVrmLighting,
} from '../utils/vrmLookDev';
import { YunaCrystalCrest } from './YunaCrystalCrest';

interface YunaCompanionAuraProps {
  affect: AffectState;
  mood: string;
  killActive: boolean;
  inFocusMode: boolean;
  inVoiceCall: boolean;
  previewPaused?: boolean;
  cameraMode?: 'portrait' | 'full';
  targetFps?: number;
  token?: string;
}

function clamp(v: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, v));
}

export function YunaCompanionAura({
  affect,
  mood,
  killActive,
  inFocusMode,
  inVoiceCall,
  previewPaused = false,
  cameraMode = 'portrait',
  targetFps = 60,
  token = '',
}: YunaCompanionAuraProps) {
  const player = useAvatarPerformance(killActive || previewPaused);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [status, setStatus] = useState<'loading' | 'ready' | 'fallback' | 'paused'>(
    previewPaused ? 'paused' : 'loading'
  );

  const { getActiveFrame } = useFaceTrackingReceiver(token, !previewPaused);
  const getTrackedFrameRef = useRef(getActiveFrame);
  getTrackedFrameRef.current = getActiveFrame;

  const affectRef = useRef({ affect, mood, killActive, cameraMode, targetFps });
  affectRef.current = { affect, mood, killActive, cameraMode, targetFps };

  const pleasure = clamp(affect.pad.pleasure, -1, 1);
  const arousal = clamp(affect.pad.arousal, -1, 1);

  const primaryAura = killActive
    ? '#EC6F88'
    : mood === 'curious'
      ? '#8AB3DA'
      : mood === 'teasing' || mood === 'happy'
        ? '#D99BBE'
        : '#B79EEB';

  useEffect(() => {
    if (previewPaused) {
      setStatus('paused');
      return;
    }
    setStatus('loading');
    const canvas = canvasRef.current;
    const container = containerRef.current;
    if (!canvas || !container) return;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({
        canvas,
        alpha: true,
        antialias: true,
        powerPreference: 'low-power',
        preserveDrawingBuffer: false,
      });
    } catch {
      setStatus('fallback');
      return;
    }

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.NoToneMapping;
    renderer.toneMappingExposure = 1;
    renderer.setClearColor(0x000000, 0);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(28, 1, 0.01, 100);

    setupAnimeVrmLighting(scene);

    let framing = affectRef.current.cameraMode;
    const syncSize = () => {
      const rect = container.getBoundingClientRect();
      const w = Math.max(220, Math.round(rect.width || 300));
      const h = Math.max(200, Math.round(rect.height || 236));
      frameVrmCamera(camera, framing, w / h);
      renderer.setSize(w, h, false);
    };
    syncSize();
    const observer = new ResizeObserver(syncSize);
    observer.observe(container);

    let disposed = false;
    let activeVrm: VRM | null = null;
    let rafId = 0;
    let elapsed = 0;
    let lastTime = performance.now();
    let lastRendered = 0;
    const controller = new VrmPerformance();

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
          setStatus('fallback');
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
        attachYunaAccessories(vrm);
        vrm.scene.rotation.y += 0.075;
        scene.add(vrm.scene);
        applyNaturalIdlePose(vrm, 0);
        vrm.update(0.016);
        renderer.render(scene, camera);
        document.documentElement.dataset.vrmLoaded = 'true';
        setStatus('ready');
      },
      undefined,
      () => {
        if (!disposed) {
          setStatus('fallback');
        }
      }
    );

    const animate = (now: number) => {
      if (document.hidden) {
        lastTime = now;
        rafId = requestAnimationFrame(animate);
        return;
      }
      const cur = affectRef.current;
      const deadline = renderDeadline(lastRendered, now, cur.targetFps);
      if (deadline === null) {
        rafId = requestAnimationFrame(animate);
        return;
      }
      lastRendered = deadline;
      const dt = Math.min(0.08, Math.max(0.001, (now - lastTime) / 1000));
      lastTime = now;
      elapsed += dt;

      if (activeVrm) {
        if (framing !== cur.cameraMode) {
          framing = cur.cameraMode;
          frameVrmCamera(camera, framing, camera.aspect);
        }
        const tracked = !cur.killActive ? getTrackedFrameRef.current(now) : null;
        controller.update(activeVrm, { ...cur.affect.pad, mood: cur.mood, killActive: cur.killActive },
          tracked, player.sample(now, !!tracked), elapsed, dt);
        activeVrm.update(dt);
        renderer.render(scene, camera);
      }

      rafId = requestAnimationFrame(animate);
    };

    rafId = requestAnimationFrame(animate);

    return () => {
      disposed = true;
      cancelAnimationFrame(rafId);
      observer.disconnect();
      if (activeVrm) {
        VRMUtils.deepDispose(activeVrm.scene);
      }
      renderer.dispose();
    };
  }, [previewPaused, player]);

  return (
    <div
      ref={containerRef}
      style={{
        position: 'relative',
        width: '100%',
        maxWidth: 340,
        height: 242,
        margin: '0 auto',
        borderRadius: 12,
        overflow: 'hidden',
        background: `radial-gradient(circle at 50% 42%, ${primaryAura}28 0%, rgba(30,27,41,0.08) 64%, transparent 100%)`,
      }}
      aria-label={`Yuna VRoid stage in ${mood} mood`}
    >
      <canvas
        ref={canvasRef}
        style={{
          width: '100%',
          height: '100%',
          display: status === 'fallback' || status === 'paused' ? 'none' : 'block',
        }}
      />

      {status === 'loading' && (
        <div
          style={{
            position: 'absolute',
            inset: 0,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            gap: 8,
            color: 'var(--text-dim)',
            fontSize: 12,
          }}
        >
          <YunaCrystalCrest size={22} paused={killActive} />
          <span>Loading yuna.vrm...</span>
        </div>
      )}

      {status === 'paused' && (
        <div
          style={{
            position: 'absolute',
            inset: 0,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            gap: 8,
            color: 'var(--text-dim)',
            fontSize: 12,
            textAlign: 'center',
            padding: 16,
          }}
        >
          <YunaCrystalCrest size={48} paused={killActive} />
          <span>3D Preview Paused · VRAM Saved (~250 MiB)</span>
        </div>
      )}

      {status === 'fallback' && (
        <div
          style={{
            position: 'absolute',
            inset: 0,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            gap: 10,
            color: 'var(--text-dim)',
            fontSize: 12,
            textAlign: 'center',
            padding: 16,
          }}
        >
          <YunaCrystalCrest size={54} paused={killActive} />
          <span>
            VRoid model offline ({mood}, P {pleasure.toFixed(2)}, A {arousal.toFixed(2)})
          </span>
        </div>
      )}

      <div
        style={{
          position: 'absolute',
          left: 10,
          right: 10,
          bottom: 8,
          display: 'flex',
          justifyContent: 'space-between',
          pointerEvents: 'none',
          fontSize: 10,
          letterSpacing: '0.06em',
          color: 'var(--text-muted)',
        }}
      >
        <span>{status === 'ready' ? 'YUNA.VRM · 3D' : 'PRESENCE'}</span>
        <span>{killActive ? 'HALTED' : inVoiceCall ? 'VOICE' : inFocusMode ? 'QUIET' : 'LIVE'}</span>
      </div>
    </div>
  );
}
