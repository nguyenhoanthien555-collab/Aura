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
const BODY_PIVOT_X = 382;
const BODY_PIVOT_Y = 860;

const EYE_L = { x: 290, y: 366, w: 68, h: 56 };
const EYE_R = { x: 405, y: 366, w: 69, h: 56 };
const BLINK_BOX = { x: 272, y: 348 };
const MOUTH_BOX = { x: 348, y: 452 };
const HEAD_RECT = { x: 155, y: 155, w: 458, h: 430 };

interface RigAssets {
  hairBack: HTMLImageElement;
  bodyNeck: HTMLImageElement;
  headClean: HTMLImageElement;
  irisLeft: HTMLImageElement;
  irisRight: HTMLImageElement;
  eyeMaskLeft: HTMLImageElement;
  eyeMaskRight: HTMLImageElement;
  blinkOverlay: HTMLImageElement;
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

/**
 * Converts a grayscale (L-mode) PNG mask whose alpha channel is 255 everywhere into
 * an RGBA alpha-mask canvas where grayscale luminance drives opacity cleanly for `destination-in`.
 */
function createAlphaMaskCanvas(maskImg: HTMLImageElement, w: number, h: number): HTMLCanvasElement {
  const c = document.createElement('canvas');
  c.width = w;
  c.height = h;
  const mCtx = c.getContext('2d');
  if (!mCtx) return c;
  mCtx.drawImage(maskImg, 0, 0, w, h);
  const imgData = mCtx.getImageData(0, 0, w, h);
  const d = imgData.data;
  for (let i = 0; i < d.length; i += 4) {
    const lum = Math.round((d[i] + d[i + 1] + d[i + 2]) / 3);
    d[i] = 255;
    d[i + 1] = 255;
    d[i + 2] = 255;
    d[i + 3] = Math.round((lum * d[i + 3]) / 255);
  }
  mCtx.putImageData(imgData, 0, 0);
  return c;
}

/**
 * Renders a continuous C0-smooth Live2D anime Bezier mouth onto the mouthless head canvas
 * spanning open [0..1], smile [0..1], widthFactor [0.72..1.18], and vowel roundness [0..1].
 */
function drawAnimeMouth(
  mCtx: CanvasRenderingContext2D,
  cx: number,
  cy: number,
  open: number,
  smile: number,
  widthFactor: number,
  roundness: number,
): void {
  const safeOpen = clamp(open, 0, 1);
  const safeSmile = clamp(smile, 0, 1);
  const safeRound = clamp(roundness, 0, 1);
  const safeW = clamp(widthFactor, 0.72, 1.18);

  const halfW = 19.5 * safeW * (1 - safeRound * 0.34) * (1 - safeOpen * 0.08);
  const cornerLift = 1.6 + safeSmile * 3.2 - safeRound * 1.4;
  const lx = cx - halfW;
  const rx = cx + halfW;
  const cornerY = cy - cornerLift;

  if (safeOpen < 0.035) {
    // Soft peach lower-lip blush + gloss highlight + delicate hand-drawn anime closed smile
    mCtx.save();
    mCtx.fillStyle = 'rgba(242, 186, 174, 0.42)';
    mCtx.beginPath();
    mCtx.ellipse(cx, cy + 2.6, Math.max(8, halfW * 0.56), 2.8, 0, 0, Math.PI * 2);
    mCtx.fill();

    mCtx.fillStyle = 'rgba(255, 251, 249, 0.78)';
    mCtx.beginPath();
    mCtx.ellipse(cx - 1.2, cy + 2.2, 2.2, 1.0, 0, 0, Math.PI * 2);
    mCtx.fill();

    const closedMidY = cy + 1.2;
    mCtx.strokeStyle = '#6b4641';
    mCtx.lineWidth = 1.55;
    mCtx.lineCap = 'round';
    mCtx.beginPath();
    mCtx.moveTo(lx, cornerY);
    mCtx.quadraticCurveTo(cx, closedMidY, rx, cornerY);
    mCtx.stroke();

    // Crisp outer-corner taper accents matching Yuna's resting smile linework
    mCtx.lineWidth = 2.05;
    mCtx.beginPath();
    mCtx.moveTo(lx, cornerY);
    mCtx.quadraticCurveTo(lx + halfW * 0.16, cornerY + 0.55, lx + halfW * 0.26, cornerY + 0.85);
    mCtx.moveTo(rx, cornerY);
    mCtx.quadraticCurveTo(rx - halfW * 0.16, cornerY + 0.55, rx - halfW * 0.26, cornerY + 0.85);
    mCtx.stroke();
    mCtx.restore();
    return;
  }

  // Smooth C0-continuous upper-lip lift from the closed center point (1.2 -> negative arch)
  const partBlend = clamp((safeOpen - 0.035) / 0.14, 0, 1);
  const closedMidOffset = 1.2;
  const openUpperOffset = -0.6 - safeOpen * 2.2 - safeSmile * 0.6 - safeRound * 2.0;
  const upperMidY = cy + closedMidOffset * (1 - partBlend) + openUpperOffset * partBlend;
  const lowerMidY = cy + 1.4 + safeOpen * 15.6;

  mCtx.save();

  // Subtle lower-lip soft shadow below the parted mouth
  mCtx.fillStyle = 'rgba(242, 186, 174, 0.32)';
  mCtx.beginPath();
  mCtx.ellipse(cx, lowerMidY + 2.2, Math.max(7, halfW * 0.48), 2.4, 0, 0, Math.PI * 2);
  mCtx.fill();

  // Define closed mouth interior cavity path (gently arched top lip + soft rounded U bottom lip)
  const traceCavity = () => {
    mCtx.beginPath();
    mCtx.moveTo(lx, cornerY);
    mCtx.quadraticCurveTo(cx, upperMidY, rx, cornerY);
    mCtx.bezierCurveTo(
      rx - halfW * 0.08,
      cy + (lowerMidY - cy) * 0.72,
      cx + halfW * 0.48,
      lowerMidY,
      cx,
      lowerMidY,
    );
    mCtx.bezierCurveTo(
      cx - halfW * 0.48,
      lowerMidY,
      lx + halfW * 0.08,
      cy + (lowerMidY - cy) * 0.72,
      lx,
      cornerY,
    );
    mCtx.closePath();
  };

  // Fill cavity with warm shadowed anime gradient, coral tongue dome & optional clean upper teeth
  mCtx.save();
  traceCavity();
  mCtx.clip();

  const cavTop = Math.min(cornerY, upperMidY) - 1;
  const cavBot = lowerMidY + 1;
  const cavGrad = mCtx.createLinearGradient(cx, cavTop, cx, cavBot);
  cavGrad.addColorStop(0, '#8e4443');
  cavGrad.addColorStop(0.45, '#cf675e');
  cavGrad.addColorStop(1, '#ea877c');
  mCtx.fillStyle = cavGrad;
  mCtx.fillRect(lx - 4, cavTop, halfW * 2 + 8, cavBot - cavTop + 2);

  // Soft coral tongue dome inside lower half of cavity
  const cavH = Math.max(1.5, cavBot - cavTop);
  const tongueY = cavBot - cavH * 0.14;
  const tongueGrad = mCtx.createRadialGradient(cx, tongueY, 1, cx, tongueY, halfW * 0.74);
  tongueGrad.addColorStop(0, '#fca996');
  tongueGrad.addColorStop(1, 'rgba(240, 128, 116, 0)');
  mCtx.fillStyle = tongueGrad;
  mCtx.beginPath();
  mCtx.ellipse(cx, tongueY, halfW * 0.72, Math.max(2, cavH * 0.44), 0, 0, Math.PI * 2);
  mCtx.fill();

  // Clean upper teeth crescent appearing naturally when mouth opens
  if (safeOpen > 0.18) {
    const teethFrac = clamp((safeOpen - 0.18) / 0.82, 0, 1);
    const teethH = 2.0 + teethFrac * 1.9;
    mCtx.fillStyle = 'rgba(255, 252, 250, 0.94)';
    mCtx.beginPath();
    mCtx.moveTo(lx - 2, cornerY - 2);
    mCtx.lineTo(rx + 2, cornerY - 2);
    mCtx.lineTo(rx - 1, upperMidY + teethH);
    mCtx.quadraticCurveTo(cx, upperMidY + teethH + 1.2, lx + 1, upperMidY + teethH);
    mCtx.closePath();
    mCtx.fill();
  }
  mCtx.restore();

  // Crisp upper lip stroke + delicate lower lip contour
  mCtx.strokeStyle = '#68433e';
  mCtx.lineWidth = 1.65;
  mCtx.lineCap = 'round';
  mCtx.beginPath();
  mCtx.moveTo(lx, cornerY);
  mCtx.quadraticCurveTo(cx, upperMidY, rx, cornerY);
  mCtx.stroke();

  mCtx.strokeStyle = 'rgba(116, 74, 68, 0.70)';
  mCtx.lineWidth = 1.05;
  mCtx.beginPath();
  mCtx.moveTo(rx, cornerY);
  mCtx.bezierCurveTo(
    rx - halfW * 0.08,
    cy + (lowerMidY - cy) * 0.72,
    cx + halfW * 0.48,
    lowerMidY,
    cx,
    lowerMidY,
  );
  mCtx.bezierCurveTo(
    cx - halfW * 0.48,
    lowerMidY,
    lx + halfW * 0.08,
    cy + (lowerMidY - cy) * 0.72,
    lx,
    cornerY,
  );
  mCtx.stroke();

  mCtx.restore();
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

  // Preload ultra-lightweight 2.5D rig layers (~1.5 MB total, 0 WebGL VRAM)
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
    let smoothMouthOpen = 0;
    let smoothMouthWidth = 1.0;
    let smoothSmile = 0.25;
    let smoothRound = 0;
    let smoothBlink = 0;
    let prevTrackingActive = false;
    document.documentElement.dataset.trackingActive = 'false';
    let currentSprite: SpriteKey = 'idle';
    let maskLeftCanvas: HTMLCanvasElement | null = null;
    let maskRightCanvas: HTMLCanvasElement | null = null;

    const drawClippedIris = (
      iris: HTMLImageElement,
      mask: CanvasImageSource,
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
      const effectiveFps = trackingNow
        ? Math.max(targetFps, 60)
        : isActive || blinkRemaining > 0
          ? targetFps
          : Math.min(targetFps, 24);
      if (effectiveFps < 60) {
        const minFrameMs = 1000 / effectiveFps;
        if (now - lastRendered < minFrameMs - 0.5) return;
        lastRendered = now - ((now - lastRendered) % minFrameMs);
      } else {
        lastRendered = now;
      }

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

      // Continuous 60 FPS mouth opening, width (smile/vowel), and eye-squish envelopes
      const mouthTarget = cur.killActive
        ? 0
        : typeof ov?.mouthRms === 'number'
          ? clamp(ov.mouthRms, 0, 1)
          : tracked
            ? clamp(Math.max(activeRms, tracked.mouth.open), 0, 1)
            : clamp(effectiveRms * 1.45, 0, 1);
      if (cur.killActive) {
        smoothMouthOpen += (0 - smoothMouthOpen) * (1 - Math.exp(-dt / 0.045));
      } else if (typeof ov?.mouthRms === 'number') {
        smoothMouthOpen = mouthTarget;
      } else {
        const mouthTau = mouthTarget > smoothMouthOpen ? 0.022 : 0.045;
        smoothMouthOpen += (mouthTarget - smoothMouthOpen) * (1 - Math.exp(-dt / mouthTau));
      }

      const mouthWidthTarget = tracked
        ? clamp(
            1.0 +
              tracked.expressions.smile * 0.14 +
              (tracked.mouth.ee + tracked.mouth.ih) * 0.10 -
              (tracked.mouth.ou * 0.24 + tracked.mouth.oh * 0.14),
            0.72,
            1.18,
          )
        : 1.0;
      smoothMouthWidth += (mouthWidthTarget - smoothMouthWidth) * (1 - Math.exp(-dt / 0.05));

      const smileTarget = tracked
        ? clamp(tracked.expressions.smile, 0, 1)
        : clamp(0.25 + cur.pleasure * 0.45, 0, 1);
      smoothSmile += (smileTarget - smoothSmile) * (1 - Math.exp(-dt / 0.05));

      const roundTarget = tracked
        ? clamp(tracked.mouth.ou * 0.8 + tracked.mouth.oh * 0.5, 0, 1)
        : 0;
      smoothRound += (roundTarget - smoothRound) * (1 - Math.exp(-dt / 0.045));

      const blinkTarget =
        typeof ov?.blink === 'boolean'
          ? ov.blink
            ? 1
            : 0
          : tracked
            ? clamp((tracked.eyes.blinkLeft + tracked.eyes.blinkRight) * 0.5, 0, 1)
            : blinking
              ? 1
              : 0;
      if (typeof ov?.blink === 'boolean') {
        smoothBlink = blinkTarget;
      } else {
        smoothBlink += (blinkTarget - smoothBlink) * (1 - Math.exp(-dt / 0.022));
      }

      const isClosedBlink =
        typeof ov?.blink === 'boolean'
          ? ov.blink
          : tracked
            ? smoothBlink >= 0.45
            : blinking;
      const reportedMouthLevel = cur.killActive
        ? 0
        : tracked
          ? smoothMouthOpen >= 0.45
            ? 2
            : smoothMouthOpen >= 0.08
              ? 1
              : 0
          : mouthLevel;
      const nextSprite = selectSpriteFromMouthLevel(
        reportedMouthLevel,
        isClosedBlink,
        cur.killActive,
      );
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
        bodyLeanY: tracked?.head.y,
        smileBoost: tracked?.expressions.smile,
        override: ov ?? trackedOverride,
      });

      // ---- 1. Compose Head Assembly on Offscreen Canvas (tight HEAD_RECT for 4.5x faster blit) ----
      headCtx.clearRect(HEAD_RECT.x, HEAD_RECT.y, HEAD_RECT.w, HEAD_RECT.h);
      headCtx.drawImage(
        assets.headClean,
        HEAD_RECT.x,
        HEAD_RECT.y,
        HEAD_RECT.w,
        HEAD_RECT.h,
        HEAD_RECT.x,
        HEAD_RECT.y,
        HEAD_RECT.w,
        HEAD_RECT.h,
      );

      if (pose.blushAlpha > 0.01) {
        const blushDx = pose.yaw * (trackingNow ? 4.0 : 1.2);
        const blushDy = pose.pitch * (trackingNow ? 2.5 : 0.8);
        drawCheekBlush(312 + blushDx, 434 + blushDy, pose.blushAlpha);
        drawCheekBlush(452 + blushDx, 434 + blushDy, pose.blushAlpha);
      }

      if (isClosedBlink) {
        headCtx.drawImage(
          assets.blinkOverlay,
          BLINK_BOX.x + pose.yaw * (trackingNow ? 3.8 : 1.4),
          BLINK_BOX.y + pose.pitch * (trackingNow ? 2.6 : 1.1),
        );
      } else {
        const irisDx = clamp(
          pose.gazeX * 6.5 + pose.yaw * (trackingNow ? 4.2 : 2.1),
          -9,
          9,
        );
        const irisDy = clamp(
          pose.gazeY * 3.8 + pose.pitch * (trackingNow ? 2.8 : 1.5),
          -6,
          6,
        );
        maskLeftCanvas ??= createAlphaMaskCanvas(assets.eyeMaskLeft, EYE_L.w, EYE_L.h);
        maskRightCanvas ??= createAlphaMaskCanvas(assets.eyeMaskRight, EYE_R.w, EYE_R.h);
        drawClippedIris(assets.irisLeft, maskLeftCanvas, EYE_L, irisDx, irisDy);
        drawClippedIris(assets.irisRight, maskRightCanvas, EYE_R, irisDx, irisDy);
      }

      // Always render Live2D continuous Bezier anime mouth onto mouthless head_clean.png (0.00 -> 1.00 seamless)
      const mouthCx = MOUTH_BOX.x + 34 + pose.yaw * (trackingNow ? 5.6 : 2.2);
      const mouthCy = MOUTH_BOX.y + 23 + pose.pitch * (trackingNow ? 3.8 : 1.5);
      drawAnimeMouth(
        headCtx,
        mouthCx,
        mouthCy,
        cur.killActive ? 0 : smoothMouthOpen,
        cur.killActive ? 0 : smoothSmile,
        smoothMouthWidth,
        cur.killActive ? 0 : smoothRound,
      );

      // ---- 2. Render Multi-Plane 2.5D Stack onto Main Transparent Canvas ----
      ctx.clearRect(0, 0, CANVAS_W, CANVAS_H);
      ctx.save();

      // Portrait vs Full framing around bottom-center pivot
      const baseScale = cameraMode === 'portrait' && !compact ? 1.14 : 1.0;
      const baseOffsetY = cameraMode === 'portrait' && !compact ? 38 : 0;
      ctx.translate(CANVAS_W * 0.5, CANVAS_H);
      ctx.scale(baseScale, baseScale);
      ctx.translate(-CANVAS_W * 0.5, -CANVAS_H + baseOffsetY);

      const scaleX25d = 1 - Math.abs(pose.yaw) * (trackingNow ? 0.045 : 0.022);
      const scaleY25d = 1 - Math.max(0, pose.pitch) * (trackingNow ? 0.030 : 0.015);
      const headTx = NECK_PIVOT_X + pose.yaw * (trackingNow ? 4.8 : 3.5) + pose.bodyOffsetX;
      const headTy =
        NECK_PIVOT_Y +
        pose.pitch * (trackingNow ? 6.5 : 4.0) +
        pose.bodyOffsetY +
        pose.headBreathY;

      // Layer 0: Unbroken Lower Bob & Behind-Neck Hair synced cleanly behind torso & head
      ctx.save();
      ctx.translate(
        NECK_PIVOT_X + pose.yaw * (trackingNow ? 4.2 : 2.5) + pose.bodyOffsetX + pose.hairLagX * 0.5,
        NECK_PIVOT_Y +
          pose.pitch * (trackingNow ? 5.5 : 3.0) +
          pose.bodyOffsetY +
          pose.headBreathY,
      );
      ctx.rotate(((pose.rollDeg + pose.hairLagDeg * 0.45) * Math.PI) / 180);
      ctx.scale(scaleX25d, scaleY25d);
      ctx.drawImage(assets.hairBack, -NECK_PIVOT_X, -NECK_PIVOT_Y);
      ctx.restore();

      // Layer 1: Body + Crisp Headphones + Smooth Extended Neck (shared bodyOffsetX/Y)
      ctx.save();
      ctx.translate(
        BODY_PIVOT_X + pose.yaw * (trackingNow ? 2.5 : 1.5) + pose.bodyOffsetX,
        BODY_PIVOT_Y + pose.bodyOffsetY + pose.breathY,
      );
      ctx.rotate((pose.bodyRollDeg * Math.PI) / 180);
      ctx.scale(pose.breathScaleX, pose.breathScaleY);
      ctx.drawImage(assets.bodyNeck, -BODY_PIVOT_X, -BODY_PIVOT_Y);
      ctx.restore();

      // Layer 2: Head Assembly pivoting cleanly on Neck Joint (zero asymmetric eye skew)
      ctx.save();
      ctx.translate(headTx, headTy);
      ctx.rotate((pose.rollDeg * Math.PI) / 180);
      ctx.scale(scaleX25d, scaleY25d);
      ctx.drawImage(
        headCanvas,
        HEAD_RECT.x,
        HEAD_RECT.y,
        HEAD_RECT.w,
        HEAD_RECT.h,
        HEAD_RECT.x - NECK_PIVOT_X,
        HEAD_RECT.y - NECK_PIVOT_Y,
        HEAD_RECT.w,
        HEAD_RECT.h,
      );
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
