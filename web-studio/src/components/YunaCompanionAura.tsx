import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { VRM, VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';
import type { AffectState } from '../types/yuna';
import { YunaCrystalCrest } from './YunaCrystalCrest';

interface YunaCompanionAuraProps {
  affect: AffectState;
  mood: string;
  killActive: boolean;
  inFocusMode: boolean;
  inVoiceCall: boolean;
  previewPaused?: boolean;
}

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

export function YunaCompanionAura({
  affect,
  mood,
  killActive,
  inFocusMode,
  inVoiceCall,
  previewPaused = false,
}: YunaCompanionAuraProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [status, setStatus] = useState<'loading' | 'ready' | 'fallback' | 'paused'>(
    previewPaused ? 'paused' : 'loading'
  );

  const affectRef = useRef({ affect, mood, killActive });
  affectRef.current = { affect, mood, killActive };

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
    const camera = new THREE.PerspectiveCamera(26, 300 / 236, 0.01, 100);
    camera.position.set(0.02, 1.37, 1.18);
    camera.lookAt(0, 1.32, 0);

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

    const syncSize = () => {
      const rect = container.getBoundingClientRect();
      const w = Math.max(220, Math.round(rect.width || 300));
      const h = Math.max(200, Math.round(rect.height || 236));
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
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
    let blinkTimer = 0;
    let blinkDuration = 0;

    const loader = new GLTFLoader();
    loader.register((parser) => new VRMLoaderPlugin(parser));

    loader.load(
      '/api/avatar/yuna.vrm',
      (gltf) => {
        if (disposed) {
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
        scene.add(vrm.scene);
        rotateVrmBone(vrm, 'leftUpperArm', -0.075, 0, -1.41);
        rotateVrmBone(vrm, 'rightUpperArm', -0.075, 0, 1.41);
        rotateVrmBone(vrm, 'leftLowerArm', -0.18, -0.08, -0.06);
        rotateVrmBone(vrm, 'rightLowerArm', -0.18, 0.08, 0.06);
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
      const dt = Math.min(0.05, Math.max(0.001, (now - lastTime) / 1000));
      lastTime = now;
      elapsed += dt;

      if (activeVrm) {
        const cur = affectRef.current;
        const p = clamp(cur.affect.pad.pleasure, -1, 1);
        const a = clamp(cur.affect.pad.arousal, -1, 1);
        const t = cur.killActive ? 0 : elapsed;

        blinkTimer += dt;
        let blink = cur.killActive ? 0.4 : 0;
        if (!cur.killActive) {
          if (blinkDuration > 0) {
            blinkDuration -= dt;
            blink = Math.sin((1 - Math.max(0, blinkDuration) / 0.14) * Math.PI);
          } else if (blinkTimer >= 4.0 - a * 1.1) {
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
          Math.sin(t * 0.69) * 0.02,
          Math.sin(t * 0.37) * 0.032,
          Math.sin(t * 0.53) * 0.022
        );
        rotateVrmBone(activeVrm, 'leftUpperArm', -0.075, 0, -1.41 + Math.sin(t * 0.78) * 0.012);
        rotateVrmBone(activeVrm, 'rightUpperArm', -0.075, 0, 1.41 + Math.sin(t * 0.78 + 1) * 0.012);
        rotateVrmBone(activeVrm, 'leftLowerArm', -0.18, -0.08, -0.06);
        rotateVrmBone(activeVrm, 'rightLowerArm', -0.18, 0.08, 0.06);

        const em = activeVrm.expressionManager;
        if (em) {
          em.setValue('happy', cur.killActive ? 0 : clamp(Math.max(0, p) * 0.42, 0, 0.42));
          em.setValue('relaxed', cur.killActive ? 0 : 0.14);
          em.setValue('surprised', cur.mood === 'curious' ? clamp(Math.max(0, a) * 0.32, 0, 0.35) : 0);
          em.setValue('sad', cur.killActive ? 0.25 : clamp(Math.max(0, -p) * 0.3, 0, 0.32));
          em.setValue('blink', blink);
        }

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
  }, [previewPaused]);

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
