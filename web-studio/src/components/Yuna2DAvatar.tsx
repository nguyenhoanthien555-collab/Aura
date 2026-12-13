import { useEffect, useRef, useState } from 'react';
import { useFaceTrackingReceiver } from '../hooks/useFaceTracking';
import {
  type SpriteKey,
  buildSpeechCadenceFrames,
  createInitialMouthSmootherState,
  sanitizeLipSyncEnvelope,
  selectSpriteFromMouthLevel,
  stepMouthSmoother,
} from '../utils/lipSync';
import {
  type Rig25DTargets,
  clamp,
  createInitialRig25DState,
  stepRig25D,
} from '../utils/rig25d';

export interface Yuna2DAvatarProps {
  mood: string;
  pleasure: number;
  arousal: number;
  killActive: boolean;
  token?: string;
  latestSpoken?: string | null;
  targetFps?: number;
  cameraMode?: 'portrait' | 'full';
  compact?: boolean;
}

const RIG_BASE = '/studio/avatar-2d/rig';
const CANVAS_W = 768;
const CANVAS_H = 1152;
const NECK_PIVOT_X = 382;
const NECK_PIVOT_Y = 512;
const HAIR_BACK_PIVOT_X = 382;
const HAIR_BACK_PIVOT_Y = 440;
const BODY_PIVOT_X = 382;
const BODY_PIVOT_Y = 860;

const EYE_L = { x: 290, y: 366, w: 68, h: 56 };
const EYE_R = { x: 405, y: 366, w: 69, h: 56 };
const BLINK_BOX = { x: 272, y: 348 };
const MOUTH_BOX = { x: 348, y: 452 };

interface RigAssets {
  hairBack: HTMLImageElement;
  bodyNeck: HTMLImageElement;
  headClean: HTMLImageElement;
  irisLeft: HTMLImageElement;
  irisRight: HTMLImageElement;
  eyeMaskLeft: HTMLImageElement;
  eyeMaskRight: HTMLImageElement;
  blinkOverlay: HTMLImageElement;
  mouthMid: HTMLImageElement;
  mouthOpen: HTMLImageElement;
}

interface PoseOverride extends Partial<Rig25DTargets> {
  mouthRms?: number;
  blink?: boolean;
}

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.decoding = 'async';
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`Failed to load ${src}`));
    img.src = src;
  });
}

export function Yuna2DAvatar({
  mood,
  pleasure,
  arousal,
  killActive,
  token = '',
  latestSpoken,
  targetFps = 30,
  cameraMode = 'portrait',
  compact = false,
}: Yuna2DAvatarProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const assetsRef = useRef<RigAssets | null>(null);
  const [loaded, setLoaded] = useState(false);

  const { getActiveFrame } = useFaceTrackingReceiver(token);
  const getTrackedFrameRef = useRef(getActiveFrame);
  getTrackedFrameRef.current = getActiveFrame;

  const lipSyncRef = useRef<{ frames: number[]; frameMs: number; startedAt: number } | null>(null);
  const lastSpokenRef = useRef<string | null>(null);
  const pointerRef = useRef<{ x: number; y: number } | null>(null);
  const overrideRef = useRef<PoseOverride | null>(null);
  const stateRef = useRef({ mood, pleasure, arousal, killActive });
  stateRef.current = { mood, pleasure, arousal, killActive };

  // Preload all 10 ultra-lightweight 2.5D rig layers (~1.6 MB total, 0 WebGL VRAM)
  useEffect(() => {
    let cancelled = false;
    Promise.all([
      loadImage(`${RIG_BASE}/hair_back.png`),
      loadImage(`${RIG_BASE}/body_neck.png`),
      loadImage(`${RIG_BASE}/head_clean.png`),
      loadImage(`${RIG_BASE}/iris_left.png`),
      loadImage(`${RIG_BASE}/iris_right.png`),
      loadImage(`${RIG_BASE}/eye_mask_left.png`),
      loadImage(`${RIG_BASE}/eye_mask_right.png`),
      loadImage(`${RIG_BASE}/blink_overlay.png`),
      loadImage(`${RIG_BASE}/mouth_mid.png`),
      loadImage(`${RIG_BASE}/mouth_open.png`),
    ])
      .then(
        ([
          hairBack,
          bodyNeck,
          headClean,
          irisLeft,
          irisRight,
          eyeMaskLeft,
          eyeMaskRight,
          blinkOverlay,
          mouthMid,
          mouthOpen,
        ]) => {
          if (cancelled) return;
          assetsRef.current = {
            hairBack,
            bodyNeck,
            headClean,
            irisLeft,
            irisRight,
            eyeMaskLeft,
            eyeMaskRight,
            blinkOverlay,
            mouthMid,
            mouthOpen,
          };
          setLoaded(true);
          document.documentElement.dataset.vrmLoaded = 'true';
          document.documentElement.dataset.rigMode = '2.5d';
          document.documentElement.dataset.avatarSprite = 'idle';
        },
      )
      .catch(() => {
        // Ignore transient unload errors.
      });

    return () => {
      cancelled = true;
    };
  }, []);

  // Deterministic syllable-weighted speech cadence when only spoken text arrives
  useEffect(() => {
    if (latestSpoken && latestSpoken !== lastSpokenRef.current) {
      lastSpokenRef.current = latestSpoken;
      if (!lipSyncRef.current) {
        const frames = buildSpeechCadenceFrames(latestSpoken, 20);
        if (frames.length > 0) {
          lipSyncRef.current = {
            frames,
            frameMs: 20,
            startedAt: performance.now(),
          };
        }
      }
    }
  }, [latestSpoken]);

  // Listen for real-time RMS lip-sync (from SSE) and optional 2.5D pose control
  useEffect(() => {
    const onMessage = (ev: MessageEvent) => {
      const data = ev.data as Record<string, unknown> | null;
      if (!data || typeof data.type !== 'string') return;
      if (data.type === 'yuna_lip_sync') {
        const env = sanitizeLipSyncEnvelope(
          data.frames,
          data.frameMs,
          typeof data.source === 'string' ? data.source : undefined,
        );
        if (!env) return;
        lipSyncRef.current = {
          frames: env.frames,
          frameMs: env.frameMs,
          startedAt: performance.now(),
        };
      } else if (data.type === 'yuna_25d_pose') {
        if (data.reset) {
          overrideRef.current = null;
          return;
        }
        overrideRef.current = {
          yaw: typeof data.yaw === 'number' ? data.yaw : 0,
          pitch: typeof data.pitch === 'number' ? data.pitch : 0,
          roll: typeof data.roll === 'number' ? data.roll : 0,
          gazeX: typeof data.gazeX === 'number' ? data.gazeX : undefined,
          gazeY: typeof data.gazeY === 'number' ? data.gazeY : undefined,
          mouthRms: typeof data.mouthRms === 'number' ? data.mouthRms : undefined,
          blink: typeof data.blink === 'boolean' ? data.blink : undefined,
        };
      }
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, []);

  // 2.5D Multi-Layer Spring Physics & Canvas Render Loop
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d', { alpha: true });
    if (!ctx) return;

    // Offscreen compositing buffers (allocated once, zero GC churn)
    const headCanvas = document.createElement('canvas');
    headCanvas.width = CANVAS_W;
    headCanvas.height = CANVAS_H;
    const headCtx = headCanvas.getContext('2d', { alpha: true });

    const eyeCanvas = document.createElement('canvas');
    eyeCanvas.width = 72;
    eyeCanvas.height = 60;
    const eyeCtx = eyeCanvas.getContext('2d', { alpha: true });

    if (!headCtx || !eyeCtx) return;

    const rigState = createInitialRig25DState();
    const mouthState = createInitialMouthSmootherState();
    let rafId = 0;
    let lastTime = performance.now();
    let lastRendered = 0;
    let blinkTimer = 0;
    let nextBlinkIn = 3.2;
    let blinkRemaining = 0;
    let trackedBlink = false;
    let prevTrackingActive = false;
    document.documentElement.dataset.trackingActive = 'false';
    let currentSprite: SpriteKey = 'idle';

    const drawClippedIris = (
      iris: HTMLImageElement,
      mask: HTMLImageElement,
      box: { x: number; y: number; w: number; h: number },
      dx: number,
      dy: number,
    ) => {
      eyeCtx.clearRect(0, 0, eyeCanvas.width, eyeCanvas.height);
      eyeCtx.globalCompositeOperation = 'source-over';
      eyeCtx.drawImage(iris, dx, dy);
      eyeCtx.globalCompositeOperation = 'destination-in';
      eyeCtx.drawImage(mask, 0, 0);
      eyeCtx.globalCompositeOperation = 'source-over';
      headCtx.drawImage(eyeCanvas, 0, 0, box.w, box.h, box.x, box.y, box.w, box.h);
    };

    const drawCheekBlush = (cx: number, cy: number, alpha: number) => {
      const grad = headCtx.createRadialGradient(cx, cy, 2, cx, cy, 28);
      grad.addColorStop(0, `rgba(255, 138, 162, ${alpha.toFixed(3)})`);
      grad.addColorStop(1, 'rgba(255, 138, 162, 0)');
      headCtx.fillStyle = grad;
      headCtx.beginPath();
      headCtx.ellipse(cx, cy, 28, 15, 0, 0, Math.PI * 2);
      headCtx.fill();
    };

    const loop = (now: number) => {
      rafId = requestAnimationFrame(loop);
      if (document.hidden) {
        lastTime = now;
        return;
      }

      const assets = assetsRef.current;
      if (!assets) return;

      const cur = stateRef.current;
      const ov = overrideRef.current;
      const tracked = !cur.killActive ? getTrackedFrameRef.current(now) : null;
      const trackingNow = tracked !== null;
      if (trackingNow !== prevTrackingActive) {
        prevTrackingActive = trackingNow;
        document.documentElement.dataset.trackingActive = trackingNow ? 'true' : 'false';
      }

      const isActive =
        !cur.killActive &&
        (trackingNow ||
          lipSyncRef.current !== null ||
          pointerRef.current !== null ||
          ov !== null);
      const effectiveFps = isActive || blinkRemaining > 0 ? targetFps : Math.min(targetFps, 24);
      const minFrameMs = 1000 / effectiveFps;
      if (now - lastRendered < minFrameMs - 0.5) return;
      lastRendered = now - ((now - lastRendered) % minFrameMs);

      const dt = clamp((now - lastTime) / 1000, 0.001, 0.05);
      lastTime = now;

      // Natural randomized blinking (or tracked webcam blink with hysteresis / override)
      let blinking = cur.killActive;
      if (typeof ov?.blink === 'boolean') {
        blinking = ov.blink;
      } else if (tracked) {
        const avgBlink = (tracked.eyes.blinkLeft + tracked.eyes.blinkRight) * 0.5;
        trackedBlink = trackedBlink ? avgBlink > 0.34 : avgBlink >= 0.50;
        blinking = trackedBlink;
      } else if (!cur.killActive) {
        trackedBlink = false;
        blinkTimer += dt;
        if (blinkRemaining > 0) {
          blinkRemaining -= dt;
          blinking = true;
        } else if (blinkTimer >= nextBlinkIn) {
          blinkTimer = 0;
          blinkRemaining = 0.135;
          const doubleBlink = Math.random() < 0.16;
          nextBlinkIn = doubleBlink
            ? 0.22
            : 2.8 + Math.random() * 2.6 - clamp(cur.arousal, 0, 1) * 0.5;
          blinking = true;
        }
      }

      // Real RMS lip-sync level (TTS SSE OR webcam/mic mouth tracking)
      let activeRms = 0;
      if (typeof ov?.mouthRms === 'number') {
        activeRms = clamp(ov.mouthRms, 0, 1);
      } else if (!cur.killActive && lipSyncRef.current) {
        const activeLip = lipSyncRef.current;
        const idx = Math.floor((now - activeLip.startedAt) / activeLip.frameMs);
        if (idx >= 0 && idx < activeLip.frames.length) {
          activeRms = activeLip.frames[idx];
        } else {
          lipSyncRef.current = null;
        }
      }
      const effectiveRms = tracked ? Math.max(activeRms, clamp(tracked.mouth.open, 0, 1)) : activeRms;

      const mouthLevel = stepMouthSmoother(
        mouthState,
        effectiveRms,
        dt,
        cur.killActive,
        typeof ov?.mouthRms === 'number',
      );
      const nextSprite = selectSpriteFromMouthLevel(mouthLevel, blinking, cur.killActive);
      if (nextSprite !== currentSprite) {
        currentSprite = nextSprite;
        document.documentElement.dataset.avatarSprite = nextSprite;
      }

      // Step 2.5D Spring Physics
      const trackedOverride: Partial<Rig25DTargets> | null = tracked
        ? {
            yaw: tracked.head.yaw,
            pitch: tracked.head.pitch,
            roll: tracked.head.roll,
            gazeX: tracked.eyes.gazeX,
            gazeY: tracked.eyes.gazeY,
          }
        : null;
      const pose = stepRig25D(rigState, {
        dt,
        pleasure: cur.pleasure,
        arousal: cur.arousal,
        rms: effectiveRms,
        killActive: cur.killActive,
        pointer: pointerRef.current,
        trackingMode: trackingNow && ov === null,
        bodyLeanX: tracked?.head.x,
        smileBoost: tracked?.expressions.smile,
        override: ov ?? trackedOverride,
      });

      // ---- 1. Compose Head Assembly on Offscreen Canvas ----
      headCtx.clearRect(0, 0, CANVAS_W, CANVAS_H);
      headCtx.drawImage(assets.headClean, 0, 0);

      if (pose.blushAlpha > 0.01) {
        drawCheekBlush(312, 434, pose.blushAlpha);
        drawCheekBlush(452, 434, pose.blushAlpha);
      }

      if (blinking) {
        headCtx.drawImage(
          assets.blinkOverlay,
          BLINK_BOX.x + pose.yaw * 1.4,
          BLINK_BOX.y + pose.pitch * 1.1,
        );
      } else {
        const irisDx = pose.gazeX * 5.2 + pose.yaw * 2.1;
        const irisDy = pose.gazeY * 3.0 + pose.pitch * 1.5;
        drawClippedIris(assets.irisLeft, assets.eyeMaskLeft, EYE_L, irisDx, irisDy);
        drawClippedIris(assets.irisRight, assets.eyeMaskRight, EYE_R, irisDx, irisDy);
      }

      if (!cur.killActive && mouthLevel > 0) {
        const mouthImg = mouthLevel === 2 ? assets.mouthOpen : assets.mouthMid;
        const mx = MOUTH_BOX.x + pose.yaw * 2.2;
        const my = MOUTH_BOX.y + pose.pitch * 1.5;
        headCtx.drawImage(mouthImg, mx, my);
      }

      // ---- 2. Render Multi-Plane 2.5D Stack onto Main Transparent Canvas ----
      ctx.clearRect(0, 0, CANVAS_W, CANVAS_H);
      ctx.save();

      // Portrait vs Full framing around bottom-center pivot
      const baseScale = cameraMode === 'portrait' && !compact ? 1.14 : 1.0;
      const baseOffsetY = cameraMode === 'portrait' && !compact ? 38 : 0;
      ctx.translate(CANVAS_W * 0.5, CANVAS_H);
      ctx.scale(baseScale, baseScale);
      ctx.translate(-CANVAS_W * 0.5, -CANVAS_H + baseOffsetY);

      // Layer 0: Hair Back (counter-parallax + spring lag behind neck/headphones)
      ctx.save();
      ctx.translate(
        HAIR_BACK_PIVOT_X + pose.hairLagX + pose.bodyOffsetX * 0.9,
        HAIR_BACK_PIVOT_Y + pose.headBreathY * 0.72,
      );
      ctx.rotate((pose.hairLagDeg * Math.PI) / 180);
      ctx.drawImage(assets.hairBack, -HAIR_BACK_PIVOT_X, -HAIR_BACK_PIVOT_Y);
      ctx.restore();

      // Layer 1: Body + Headphones + Extended Neck (asymmetric human breathing + gentle shoulder sway)
      ctx.save();
      ctx.translate(BODY_PIVOT_X + pose.yaw * 2.0 + pose.bodyOffsetX, BODY_PIVOT_Y + pose.breathY);
      ctx.rotate((pose.bodyRollDeg * Math.PI) / 180);
      ctx.scale(pose.breathScaleX, pose.breathScaleY);
      ctx.drawImage(assets.bodyNeck, -BODY_PIVOT_X, -BODY_PIVOT_Y);
      ctx.restore();

      // Layer 2: Head Assembly pivoting cleanly on Neck Joint with phase-lagged breath float & 2.5D foreshortening
      ctx.save();
      ctx.translate(
        NECK_PIVOT_X + pose.yaw * 6.2 + pose.bodyOffsetX,
        NECK_PIVOT_Y + pose.pitch * 5.0 + pose.headBreathY,
      );
      ctx.rotate((pose.rollDeg * Math.PI) / 180);
      const scaleX25d = 1 - Math.abs(pose.yaw) * 0.026;
      const scaleY25d = 1 - Math.max(0, pose.pitch) * 0.016;
      ctx.scale(scaleX25d, scaleY25d);
      ctx.drawImage(headCanvas, -NECK_PIVOT_X, -NECK_PIVOT_Y);
      ctx.restore();

      ctx.restore();
    };

    rafId = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(rafId);
  }, [cameraMode, compact, targetFps]);

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const nx = ((e.clientX - rect.left) / rect.width) * 2 - 1;
    const ny = ((e.clientY - rect.top) / rect.height) * 2 - 1;
    pointerRef.current = { x: clamp(nx, -1, 1), y: clamp(ny, -1, 1) };
  };

  const handlePointerLeave = () => {
    pointerRef.current = null;
  };

  return (
    <div
      onPointerMove={handlePointerMove}
      onPointerLeave={handlePointerLeave}
      style={{
        width: '100%',
        height: '100%',
        display: 'flex',
        alignItems: 'flex-end',
        justifyContent: 'center',
        overflow: 'hidden',
        background: 'transparent',
        position: 'relative',
      }}
      aria-label={`Yuna 2.5D Anime avatar in ${mood} mood`}
    >
      <canvas
        ref={canvasRef}
        width={CANVAS_W}
        height={CANVAS_H}
        style={{
          maxWidth: '100%',
          maxHeight: '100%',
          width: 'auto',
          height: '100%',
          objectFit: 'contain',
          userSelect: 'none',
          pointerEvents: 'none',
          display: 'block',
          opacity: loaded ? 1 : 0,
          transition: 'opacity 180ms ease-out',
        }}
      />
    </div>
  );
}
