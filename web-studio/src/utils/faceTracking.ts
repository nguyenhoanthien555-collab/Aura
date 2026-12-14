import type {
  FaceTrackingFrame,
  TrackingCalibration,
  TrackingSettings,
  TrackingTelemetry,
} from '../types/yuna';

export interface BlendshapeCategory {
  categoryName: string;
  score: number;
}

export interface FaceLandmarkPoint {
  x: number;
  y: number;
  z?: number;
}

export interface RawTrackingInput {
  categories: BlendshapeCategory[];
  matrixData?: ArrayLike<number> | null;
  landmarks?: FaceLandmarkPoint[] | null;
}

export interface RawHeadPose {
  yaw: number;
  pitch: number;
  roll: number;
  x: number;
  y: number;
}

export interface CalibrationSample extends RawHeadPose {
  blinkLeft: number;
  blinkRight: number;
  jawOpen: number;
  smile: number;
  gazeX: number;
  gazeY: number;
  earLeft: number;
  earRight: number;
}

const RAD_TO_DEG = 180 / Math.PI;
const DEFAULT_NEUTRAL_EAR = 0.26;

export const DEFAULT_TRACKING_SETTINGS: TrackingSettings = {
  mirror: true,
  headSensitivity: 1.25,
  smoothing: 0.40,
  micAssist: false,
  showMesh: true,
};

export const DEFAULT_TRACKING_CALIBRATION: TrackingCalibration = {
  yaw: 0,
  pitch: 0,
  roll: 0,
  x: 0,
  y: 0,
  blinkLeft: 0,
  blinkRight: 0,
  jawOpen: 0,
  smile: 0,
  gazeX: 0,
  gazeY: 0,
  earLeft: DEFAULT_NEUTRAL_EAR,
  earRight: DEFAULT_NEUTRAL_EAR,
};

export function clamp(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.max(min, Math.min(max, value));
}

function finiteOr(value: unknown, fallback = 0): number {
  const num = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(num) ? num : fallback;
}

function trimmedMedian(values: number[], fallback = 0): number {
  const clean = values.filter((v) => Number.isFinite(v)).sort((a, b) => a - b);
  if (clean.length === 0) return fallback;
  const trim = clean.length >= 5 ? Math.max(1, Math.floor(clean.length * 0.1)) : 0;
  const sliced = clean.slice(trim, clean.length - trim);
  const arr = sliced.length > 0 ? sliced : clean;
  const mid = Math.floor(arr.length / 2);
  return arr.length % 2 === 1 ? arr[mid] : (arr[mid - 1] + arr[mid]) * 0.5;
}

/**
 * Computes an outlier-resistant trimmed median calibration across multiple calm frames
 * for both head pose and resting neutral expression/geometry baselines.
 */
export function computeMedianCalibration(samples: CalibrationSample[]): TrackingCalibration {
  if (samples.length === 0) {
    return { ...DEFAULT_TRACKING_CALIBRATION };
  }
  return {
    yaw: trimmedMedian(samples.map((s) => s.yaw)),
    pitch: trimmedMedian(samples.map((s) => s.pitch)),
    roll: trimmedMedian(samples.map((s) => s.roll)),
    x: trimmedMedian(samples.map((s) => s.x)),
    y: trimmedMedian(samples.map((s) => s.y)),
    blinkLeft: clamp(trimmedMedian(samples.map((s) => s.blinkLeft)), 0, 0.32),
    blinkRight: clamp(trimmedMedian(samples.map((s) => s.blinkRight)), 0, 0.32),
    jawOpen: clamp(trimmedMedian(samples.map((s) => s.jawOpen)), 0, 0.22),
    smile: clamp(trimmedMedian(samples.map((s) => s.smile)), 0, 0.28),
    gazeX: clamp(trimmedMedian(samples.map((s) => s.gazeX)), -0.35, 0.35),
    gazeY: clamp(trimmedMedian(samples.map((s) => s.gazeY)), -0.35, 0.35),
    earLeft: clamp(trimmedMedian(samples.map((s) => s.earLeft), DEFAULT_NEUTRAL_EAR), 0.16, 0.42),
    earRight: clamp(trimmedMedian(samples.map((s) => s.earRight), DEFAULT_NEUTRAL_EAR), 0.16, 0.42),
  };
}

function landmarkDist(a: FaceLandmarkPoint, b: FaceLandmarkPoint): number {
  return Math.hypot(a.x - b.x, a.y - b.y);
}

interface LandmarkFeatures {
  iod: number;
  lipGap: number;
  earLeft: number;
  earRight: number;
  irisGazeX: number | null;
  irisGazeY: number | null;
}

function computeEyeAspectRatio(
  lm: FaceLandmarkPoint[],
  outerIdx: number,
  innerIdx: number,
  top1Idx: number,
  bot1Idx: number,
  top2Idx: number,
  bot2Idx: number,
): number {
  const horiz = landmarkDist(lm[outerIdx], lm[innerIdx]);
  if (horiz < 1e-4) return DEFAULT_NEUTRAL_EAR;
  const v1 = landmarkDist(lm[top1Idx], lm[bot1Idx]);
  const v2 = landmarkDist(lm[top2Idx], lm[bot2Idx]);
  return (v1 + v2) / (2 * horiz);
}

function extractLandmarkFeatures(
  lm: FaceLandmarkPoint[] | null | undefined,
  bsBlinkL: number,
  bsBlinkR: number,
): LandmarkFeatures | null {
  if (!lm || lm.length < 468) return null;
  const iod = Math.max(0.05, landmarkDist(lm[263], lm[33]));
  const lipGap = Math.max(0, lm[14].y - lm[13].y) / iod;

  // Subject's right eye (#33-#133) corresponds to eyeBlinkRight; left eye (#362-#263) to eyeBlinkLeft.
  const earRight = computeEyeAspectRatio(lm, 33, 133, 159, 145, 158, 153);
  const earLeft = computeEyeAspectRatio(lm, 362, 263, 386, 374, 385, 380);

  let irisGazeX: number | null = null;
  let irisGazeY: number | null = null;
  if (lm.length >= 478) {
    const rightEyeMidX = (lm[33].x + lm[133].x) * 0.5;
    const rightEyeMidY = (lm[159].y + lm[145].y) * 0.5;
    const rightEyeW = Math.max(0.01, landmarkDist(lm[33], lm[133]));

    const leftEyeMidX = (lm[362].x + lm[263].x) * 0.5;
    const leftEyeMidY = (lm[386].y + lm[374].y) * 0.5;
    const leftEyeW = Math.max(0.01, landmarkDist(lm[362], lm[263]));

    const irises = [lm[468], lm[473]];
    const d468Right = Math.hypot(lm[468].x - rightEyeMidX, lm[468].y - rightEyeMidY);
    const d468Left = Math.hypot(lm[468].x - leftEyeMidX, lm[468].y - leftEyeMidY);
    const rightIris = d468Right <= d468Left ? irises[0] : irises[1];
    const leftIris = d468Right <= d468Left ? irises[1] : irises[0];

    let sumX = 0;
    let sumY = 0;
    let count = 0;
    if (bsBlinkR < 0.45) {
      sumX += clamp((rightIris.x - rightEyeMidX) / (rightEyeW * 0.24), -1, 1);
      sumY += clamp((rightIris.y - rightEyeMidY) / (rightEyeW * 0.16), -1, 1);
      count += 1;
    }
    if (bsBlinkL < 0.45) {
      sumX += clamp((leftIris.x - leftEyeMidX) / (leftEyeW * 0.24), -1, 1);
      sumY += clamp((leftIris.y - leftEyeMidY) / (leftEyeW * 0.16), -1, 1);
      count += 1;
    }
    if (count > 0) {
      irisGazeX = sumX / count;
      irisGazeY = sumY / count;
    }
  }

  return { iod, lipGap, earLeft, earRight, irisGazeX, irisGazeY };
}

function smoothingAlpha(cutoffHz: number, dtSec: number): number {
  const tau = 1.0 / (2.0 * Math.PI * Math.max(1e-4, cutoffHz));
  return 1.0 / (1.0 + tau / Math.max(1e-4, dtSec));
}

/**
 * Adaptive One-Euro low-pass filter: damps high-frequency webcam jitter at rest
 * while preserving snappy response during rapid head/expression movement.
 */
export class OneEuroFilter {
  private minCutoff: number;
  private beta: number;
  private readonly dCutoff: number;
  private xPrev: number | null = null;
  private dxPrev = 0;
  private tPrev: number | null = null;

  constructor(minCutoff = 1.4, beta = 0.08, dCutoff = 1.0) {
    this.minCutoff = minCutoff;
    this.beta = beta;
    this.dCutoff = dCutoff;
  }

  setParams(minCutoff: number, beta: number): void {
    this.minCutoff = Math.max(0.1, minCutoff);
    this.beta = Math.max(0.0, beta);
  }

  reset(): void {
    this.xPrev = null;
    this.dxPrev = 0;
    this.tPrev = null;
  }

  filter(rawValue: number, tSec: number): number {
    const x = Number.isFinite(rawValue) ? rawValue : (this.xPrev ?? 0);
    if (this.xPrev === null || this.tPrev === null || !Number.isFinite(tSec)) {
      this.xPrev = x;
      this.dxPrev = 0;
      this.tPrev = Number.isFinite(tSec) ? tSec : 0;
      return x;
    }
    const dt = clamp(tSec - this.tPrev, 1 / 240, 0.25);
    const dx = (x - this.xPrev) / dt;
    const alphaD = smoothingAlpha(this.dCutoff, dt);
    const dxHat = alphaD * dx + (1 - alphaD) * this.dxPrev;
    const cutoff = this.minCutoff + this.beta * Math.abs(dxHat);
    const alpha = smoothingAlpha(cutoff, dt);
    const xHat = alpha * x + (1 - alpha) * this.xPrev;
    this.xPrev = xHat;
    this.dxPrev = dxHat;
    this.tPrev = tSec;
    return xHat;
  }
}

export class TrackingFilterBank {
  private readonly headFilters: Record<'yaw' | 'pitch' | 'roll' | 'x' | 'y', OneEuroFilter>;
  private readonly fastFilters: Record<
    | 'blinkLeft'
    | 'blinkRight'
    | 'gazeX'
    | 'gazeY'
    | 'open'
    | 'aa'
    | 'ih'
    | 'ou'
    | 'ee'
    | 'oh'
    | 'smile'
    | 'browUp'
    | 'browDown'
    | 'frown',
    OneEuroFilter
  >;

  constructor(smoothing = DEFAULT_TRACKING_SETTINGS.smoothing) {
    this.headFilters = {
      yaw: new OneEuroFilter(),
      pitch: new OneEuroFilter(),
      roll: new OneEuroFilter(),
      x: new OneEuroFilter(),
      y: new OneEuroFilter(),
    };
    this.fastFilters = {
      blinkLeft: new OneEuroFilter(),
      blinkRight: new OneEuroFilter(),
      gazeX: new OneEuroFilter(),
      gazeY: new OneEuroFilter(),
      open: new OneEuroFilter(),
      aa: new OneEuroFilter(),
      ih: new OneEuroFilter(),
      ou: new OneEuroFilter(),
      ee: new OneEuroFilter(),
      oh: new OneEuroFilter(),
      smile: new OneEuroFilter(),
      browUp: new OneEuroFilter(),
      browDown: new OneEuroFilter(),
      frown: new OneEuroFilter(),
    };
    this.updateSmoothing(smoothing);
  }

  updateSmoothing(smoothing: number): void {
    const s = clamp(smoothing, 0, 1);
    const minCutoff = 3.2 - s * 2.2;
    const beta = 0.08 + (1 - s) * 0.22;
    for (const f of Object.values(this.headFilters)) {
      f.setParams(minCutoff, beta);
    }
    for (const f of Object.values(this.fastFilters)) {
      f.setParams(minCutoff * 1.8, beta * 1.8);
    }
  }

  reset(): void {
    for (const f of Object.values(this.headFilters)) {
      f.reset();
    }
    for (const f of Object.values(this.fastFilters)) {
      f.reset();
    }
  }

  filterHead(key: keyof TrackingFilterBank['headFilters'], v: number, tSec: number): number {
    return this.headFilters[key].filter(v, tSec);
  }

  filterFast(key: keyof TrackingFilterBank['fastFilters'], v: number, tSec: number): number {
    return this.fastFilters[key].filter(v, tSec);
  }
}

/**
 * Extract orthonormalized yaw/pitch/roll (radians) and depth-invariant normalized x/y head
 * translation from a 4x4 MediaPipe facial transformation matrix (and optional 468+ landmarks).
 */
export function extractHeadPoseFromMatrix(
  data?: ArrayLike<number> | null,
  landmarks?: FaceLandmarkPoint[] | null,
): RawHeadPose {
  if (!data || data.length < 16) {
    let x = 0;
    let y = 0;
    if (landmarks && landmarks.length >= 468) {
      const cx = (landmarks[168].x + landmarks[1].x + landmarks[33].x + landmarks[263].x) * 0.25;
      const cy = (landmarks[168].y + landmarks[1].y + landmarks[33].y + landmarks[263].y) * 0.25;
      x = clamp((cx - 0.5) * 2, -1, 1);
      y = clamp((cy - 0.5) * 2, -1, 1);
    }
    return { yaw: 0, pitch: 0, roll: 0, x, y };
  }

  const txRow = Math.abs(data[3] ?? 0) + Math.abs(data[7] ?? 0) + Math.abs(data[11] ?? 0);
  const txCol = Math.abs(data[12] ?? 0) + Math.abs(data[13] ?? 0) + Math.abs(data[14] ?? 0);
  const isRowMajor =
    Math.abs(data[11] ?? 0) > Math.abs(data[14] ?? 0) + 1e-3 || txRow >= txCol - 1e-3;

  const r00 = finiteOr(data[0]);
  const r01 = finiteOr(isRowMajor ? data[1] : data[4]);
  const r02 = finiteOr(isRowMajor ? data[2] : data[8]);
  const tx = finiteOr(isRowMajor ? data[3] : data[12]);

  const r10 = finiteOr(isRowMajor ? data[4] : data[1]);
  const r11 = finiteOr(data[5]);
  const r12 = finiteOr(isRowMajor ? data[6] : data[9]);
  const ty = finiteOr(isRowMajor ? data[7] : data[13]);

  const r20 = finiteOr(isRowMajor ? data[8] : data[2]);
  const r21 = finiteOr(isRowMajor ? data[9] : data[6]);
  const r22 = finiteOr(data[10]);
  const tz = finiteOr(isRowMajor ? data[11] : data[14], -50);

  // Normalize the 3 rotation columns to strip any MediaPipe matrix scale factor.
  const n0 = Math.hypot(r00, r10, r20) || 1;
  const n1 = Math.hypot(r01, r11, r21) || 1;
  const n2 = Math.hypot(r02, r12, r22) || 1;
  const nr00 = r00 / n0;
  const nr10 = r10 / n0;
  const nr20 = r20 / n0;
  const nr11 = r11 / n1;
  const nr02 = r02 / n2;
  const nr12 = r12 / n2;
  const nr22 = r22 / n2;

  const sy = clamp(-nr12, -1, 1);
  const pitch = Math.asin(sy);
  let yaw = 0;
  let roll = 0;
  if (Math.abs(sy) < 0.999) {
    yaw = Math.atan2(nr02, nr22);
    roll = Math.atan2(nr10, nr11);
  } else {
    yaw = Math.atan2(-nr20, nr00);
    roll = 0;
  }

  let x: number;
  let y: number;
  if (landmarks && landmarks.length >= 468) {
    const cx = (landmarks[168].x + landmarks[1].x + landmarks[33].x + landmarks[263].x) * 0.25;
    const cy = (landmarks[168].y + landmarks[1].y + landmarks[33].y + landmarks[263].y) * 0.25;
    x = clamp((cx - 0.5) * 2, -1, 1);
    y = clamp((cy - 0.5) * 2, -1, 1);
  } else {
    const absZ = Math.abs(tz);
    x = clamp(tx / Math.max(12, absZ * 0.36), -1, 1);
    y = clamp(-ty / Math.max(10, absZ * 0.28), -1, 1);
  }

  return {
    yaw: finiteOr(yaw),
    pitch: finiteOr(pitch),
    roll: finiteOr(roll),
    x,
    y,
  };
}

export function createInactiveTrackingFrame(source = 'webcam_mediapipe'): FaceTrackingFrame {
  return {
    active: false,
    ts: Date.now(),
    source,
    head: { yaw: 0, pitch: 0, roll: 0, x: 0, y: 0 },
    eyes: { blinkLeft: 0, blinkRight: 0, gazeX: 0, gazeY: 0 },
    mouth: { open: 0, aa: 0, ih: 0, ou: 0, ee: 0, oh: 0 },
    expressions: { smile: 0, browUp: 0, browDown: 0, frown: 0 },
  };
}

export function sanitizeTrackingFrame(raw: unknown): FaceTrackingFrame | null {
  if (!raw || typeof raw !== 'object') return null;
  const obj = raw as Record<string, unknown>;
  if (typeof obj.active !== 'boolean') return null;
  const head = (obj.head ?? {}) as Record<string, unknown>;
  const eyes = (obj.eyes ?? {}) as Record<string, unknown>;
  const mouth = (obj.mouth ?? {}) as Record<string, unknown>;
  const expr = (obj.expressions ?? {}) as Record<string, unknown>;

  return {
    active: obj.active,
    ts: Math.round(finiteOr(obj.ts, Date.now())),
    source: typeof obj.source === 'string' && obj.source.trim() ? obj.source.trim().slice(0, 48) : 'unknown',
    head: {
      yaw: clamp(finiteOr(head.yaw), -1, 1),
      pitch: clamp(finiteOr(head.pitch), -1, 1),
      roll: clamp(finiteOr(head.roll), -1, 1),
      x: clamp(finiteOr(head.x), -1, 1),
      y: clamp(finiteOr(head.y), -1, 1),
    },
    eyes: {
      blinkLeft: clamp(finiteOr(eyes.blinkLeft), 0, 1),
      blinkRight: clamp(finiteOr(eyes.blinkRight), 0, 1),
      gazeX: clamp(finiteOr(eyes.gazeX), -1, 1),
      gazeY: clamp(finiteOr(eyes.gazeY), -1, 1),
    },
    mouth: {
      open: clamp(finiteOr(mouth.open), 0, 1),
      aa: clamp(finiteOr(mouth.aa), 0, 1),
      ih: clamp(finiteOr(mouth.ih), 0, 1),
      ou: clamp(finiteOr(mouth.ou), 0, 1),
      ee: clamp(finiteOr(mouth.ee), 0, 1),
      oh: clamp(finiteOr(mouth.oh), 0, 1),
    },
    expressions: {
      smile: clamp(finiteOr(expr.smile), 0, 1),
      browUp: clamp(finiteOr(expr.browUp), 0, 1),
      browDown: clamp(finiteOr(expr.browDown), 0, 1),
      frown: clamp(finiteOr(expr.frown), 0, 1),
    },
  };
}

function buildBlendshapeLookup(categories: BlendshapeCategory[]): Map<string, number> {
  const map = new Map<string, number>();
  for (const c of categories) {
    if (c && typeof c.categoryName === 'string' && Number.isFinite(c.score)) {
      map.set(c.categoryName, clamp(c.score, 0, 1));
    }
  }
  return map;
}

export function mapBlendshapesToFrame(
  raw: RawTrackingInput,
  calibration: TrackingCalibration,
  settings: TrackingSettings,
  filterBank: TrackingFilterBank,
  nowMs: number,
  micRms = 0,
  frameTsMs?: number,
): {
  frame: FaceTrackingFrame;
  rawPose: RawHeadPose;
  sample: CalibrationSample;
  telemetry: TrackingTelemetry;
} {
  const bs = buildBlendshapeLookup(raw.categories);
  const get = (name: string): number => bs.get(name) ?? 0;

  const rawPose = extractHeadPoseFromMatrix(raw.matrixData, raw.landmarks);
  const tSec = finiteOr(nowMs, Date.now()) / 1000;
  const sens = clamp(finiteOr(settings.headSensitivity, 1.25), 0.4, 2.5);
  const mirrorSign = settings.mirror ? -1 : 1;
  // In mirror mode, tilting toward the user's right shoulder tilts the avatar clockwise (+roll).
  const rollSign = settings.mirror ? 1 : -1;

  // Compensate blendshapes for cross-talk before building neutral sample or filtering.
  const bsBlinkL = clamp(get('eyeBlinkLeft') - get('eyeLookDownLeft') * 0.28, 0, 1);
  const bsBlinkR = clamp(get('eyeBlinkRight') - get('eyeLookDownRight') * 0.28, 0, 1);
  const lmFeat = extractLandmarkFeatures(raw.landmarks, bsBlinkL, bsBlinkR);

  const lookRight = (get('eyeLookOutLeft') + get('eyeLookInRight')) * 0.5;
  const lookLeft = (get('eyeLookInLeft') + get('eyeLookOutRight')) * 0.5;
  const lookDown = (get('eyeLookDownLeft') + get('eyeLookDownRight')) * 0.5;
  const lookUp = (get('eyeLookUpLeft') + get('eyeLookUpRight')) * 0.5;
  const bsGazeRawX = clamp((lookRight - lookLeft) * 1.4, -1, 1);
  const bsGazeRawY = clamp((lookDown - lookUp) * 1.4, -1, 1);
  const fusedGazeRawX =
    lmFeat?.irisGazeX !== null && lmFeat?.irisGazeX !== undefined
      ? clamp(0.55 * lmFeat.irisGazeX + 0.45 * bsGazeRawX, -1, 1)
      : bsGazeRawX;
  const fusedGazeRawY =
    lmFeat?.irisGazeY !== null && lmFeat?.irisGazeY !== undefined
      ? clamp(0.55 * lmFeat.irisGazeY + 0.45 * bsGazeRawY, -1, 1)
      : bsGazeRawY;

  const jawNet = clamp(get('jawOpen') - get('mouthClose') * 0.85, 0, 1);
  const smileAvg = (get('mouthSmileLeft') + get('mouthSmileRight')) * 0.5;

  const sample: CalibrationSample = {
    yaw: rawPose.yaw,
    pitch: rawPose.pitch,
    roll: rawPose.roll,
    x: rawPose.x,
    y: rawPose.y,
    blinkLeft: bsBlinkL,
    blinkRight: bsBlinkR,
    jawOpen: jawNet,
    smile: smileAvg,
    gazeX: fusedGazeRawX,
    gazeY: fusedGazeRawY,
    earLeft: lmFeat?.earLeft ?? DEFAULT_NEUTRAL_EAR,
    earRight: lmFeat?.earRight ?? DEFAULT_NEUTRAL_EAR,
  };

  // Filter calibrated head pose in raw physical radians/screen coords first so HUD degrees
  // reflect true angles independent of headSensitivity clipping.
  const relYaw = rawPose.yaw - finiteOr(calibration.yaw);
  const relPitch = rawPose.pitch - finiteOr(calibration.pitch);
  const relRoll = rawPose.roll - finiteOr(calibration.roll);
  const relX = rawPose.x - finiteOr(calibration.x);
  const relY = rawPose.y - finiteOr(calibration.y);

  filterBank.updateSmoothing(settings.smoothing);

  const fYaw = filterBank.filterHead('yaw', relYaw, tSec);
  const fPitch = filterBank.filterHead('pitch', relPitch, tSec);
  const fRoll = filterBank.filterHead('roll', relRoll, tSec);
  const fX = filterBank.filterHead('x', relX, tSec);
  const fY = filterBank.filterHead('y', relY, tSec);

  const yawNorm = clamp((fYaw * mirrorSign * sens) / 0.40, -1, 1);
  const pitchNorm = clamp((fPitch * sens) / 0.30, -1, 1);
  const rollNorm = clamp((fRoll * rollSign * sens) / 0.32, -1, 1);
  const xNorm = clamp(fX * 1.6 * mirrorSign * sens, -1, 1);
  const yNorm = clamp(fY * 1.6 * sens, -1, 1);

  const telemetry: TrackingTelemetry = {
    yawDeg: clamp(fYaw * mirrorSign * RAD_TO_DEG, -65, 65),
    pitchDeg: clamp(fPitch * RAD_TO_DEG, -55, 55),
    rollDeg: clamp(fRoll * rollSign * RAD_TO_DEG, -55, 55),
    calibrating: false,
  };

  // Eye blink: downward-gaze compensated blendshape + calibrated baseline + geometric EAR fusion.
  const bsNormBlinkL = clamp((bsBlinkL - finiteOr(calibration.blinkLeft) - 0.06) / 0.62, 0, 1);
  const bsNormBlinkR = clamp((bsBlinkR - finiteOr(calibration.blinkRight) - 0.06) / 0.62, 0, 1);
  let rawBlinkL = bsNormBlinkL;
  let rawBlinkR = bsNormBlinkR;
  if (lmFeat) {
    const baseEarL = clamp(finiteOr(calibration.earLeft, DEFAULT_NEUTRAL_EAR), 0.16, 0.42);
    const baseEarR = clamp(finiteOr(calibration.earRight, DEFAULT_NEUTRAL_EAR), 0.16, 0.42);
    const earClosedL = clamp((baseEarL - lmFeat.earLeft) / Math.max(0.08, baseEarL * 0.62), 0, 1);
    const earClosedR = clamp((baseEarR - lmFeat.earRight) / Math.max(0.08, baseEarR * 0.62), 0, 1);
    rawBlinkL = clamp(0.72 * bsNormBlinkL + 0.28 * earClosedL, 0, 1);
    rawBlinkR = clamp(0.72 * bsNormBlinkR + 0.28 * earClosedR, 0, 1);
  }
  if (rawBlinkL < 0.08) rawBlinkL = 0;
  if (rawBlinkR < 0.08) rawBlinkR = 0;
  const blinkLeft = settings.mirror ? rawBlinkR : rawBlinkL;
  const blinkRight = settings.mirror ? rawBlinkL : rawBlinkR;

  const gazeX = clamp((fusedGazeRawX - finiteOr(calibration.gazeX)) * mirrorSign, -1, 1);
  const gazeY = clamp(fusedGazeRawY - finiteOr(calibration.gazeY), -1, 1);

  // Mouth open: jawOpen minus mouthClose fused with inner-lip geometric gap (#13-#14).
  const jawNorm = clamp((jawNet - finiteOr(calibration.jawOpen) - 0.025) / 0.50, 0, 1);
  let visualJaw = jawNorm;
  if (lmFeat) {
    if (lmFeat.lipGap < 0.018) {
      visualJaw = 0;
    } else {
      const geoOpen = clamp((lmFeat.lipGap - 0.022) / 0.26, 0, 1);
      visualJaw = clamp(0.55 * jawNorm + 0.45 * geoOpen, 0, 1);
    }
  }
  const micAssistRms = settings.micAssist ? clamp(finiteOr(micRms) * 1.15, 0, 1) : 0;
  const open = clamp(Math.max(visualJaw, micAssistRms), 0, 1);

  const pucker = get('mouthPucker');
  const funnel = get('mouthFunnel');
  const stretchAvg = (get('mouthStretchLeft') + get('mouthStretchRight')) * 0.5;
  const frownAvg = (get('mouthFrownLeft') + get('mouthFrownRight')) * 0.5;

  const ou = clamp((pucker * 0.9 + funnel * 0.6) * clamp(0.35 + open, 0, 1), 0, 1);
  const oh = clamp(funnel * 0.85 * open, 0, 1);
  const ih = clamp((stretchAvg * 0.8 + smileAvg * 0.5) * open, 0, 1);
  const ee = clamp(smileAvg * 0.7 * (0.25 + open * 0.75), 0, 1);
  const aa = clamp(open * (1 - ou * 0.55 - ih * 0.35), 0, 1);

  const smileNet = Math.max(0, smileAvg - finiteOr(calibration.smile));
  const smileRaw = clamp((smileNet - 0.06) / 0.72, 0, 1);
  const smile = smileRaw < 0.06 ? 0 : smileRaw;
  const browUp = clamp(
    Math.max(get('browInnerUp'), (get('browOuterUpLeft') + get('browOuterUpRight')) * 0.5) * 1.15,
    0,
    1,
  );
  const browDown = clamp((get('browDownLeft') + get('browDownRight')) * 0.6, 0, 1);
  const frown = clamp(frownAvg * 1.15, 0, 1);

  const frame: FaceTrackingFrame = {
    active: true,
    ts: Math.round(finiteOr(frameTsMs, finiteOr(nowMs, Date.now()))),
    source: 'webcam_mediapipe',
    head: {
      yaw: yawNorm,
      pitch: pitchNorm,
      roll: rollNorm,
      x: xNorm,
      y: yNorm,
    },
    eyes: {
      blinkLeft: clamp(filterBank.filterFast('blinkLeft', blinkLeft, tSec), 0, 1),
      blinkRight: clamp(filterBank.filterFast('blinkRight', blinkRight, tSec), 0, 1),
      gazeX: clamp(filterBank.filterFast('gazeX', gazeX, tSec), -1, 1),
      gazeY: clamp(filterBank.filterFast('gazeY', gazeY, tSec), -1, 1),
    },
    mouth: {
      open: clamp(filterBank.filterFast('open', open, tSec), 0, 1),
      aa: clamp(filterBank.filterFast('aa', aa, tSec), 0, 1),
      ih: clamp(filterBank.filterFast('ih', ih, tSec), 0, 1),
      ou: clamp(filterBank.filterFast('ou', ou, tSec), 0, 1),
      ee: clamp(filterBank.filterFast('ee', ee, tSec), 0, 1),
      oh: clamp(filterBank.filterFast('oh', oh, tSec), 0, 1),
    },
    expressions: {
      smile: clamp(filterBank.filterFast('smile', smile, tSec), 0, 1),
      browUp: clamp(filterBank.filterFast('browUp', browUp, tSec), 0, 1),
      browDown: clamp(filterBank.filterFast('browDown', browDown, tSec), 0, 1),
      frown: clamp(filterBank.filterFast('frown', frown, tSec), 0, 1),
    },
  };

  return { frame, rawPose, sample, telemetry };
}

const VIRTUAL_CAMERA_RE =
  /virtual|obs\b|warudo|vcam|snap\s*camera|manycam|xsplit|nvidia\s*broadcast|youcam|droidcam|iriun|camo/i;

export function isVirtualCameraLabel(label: string): boolean {
  return VIRTUAL_CAMERA_RE.test(label);
}

export function pickPreferredCamera(
  devices: ReadonlyArray<{ deviceId: string; label: string }>,
  currentId?: string,
): string {
  if (currentId && devices.some((d) => d.deviceId === currentId && d.deviceId !== '')) {
    return currentId;
  }
  const physical = devices.find((d) => d.deviceId !== '' && !isVirtualCameraLabel(d.label));
  if (physical) return physical.deviceId;
  const fallback = devices.find((d) => d.deviceId !== '');
  return fallback?.deviceId ?? '';
}
