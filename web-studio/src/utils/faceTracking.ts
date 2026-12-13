import type {
  FaceTrackingFrame,
  TrackingCalibration,
  TrackingSettings,
} from '../types/yuna';

export interface BlendshapeCategory {
  categoryName: string;
  score: number;
}

export interface RawTrackingInput {
  categories: BlendshapeCategory[];
  matrixData?: ArrayLike<number> | null;
}

export interface RawHeadPose {
  yaw: number;
  pitch: number;
  roll: number;
  x: number;
  y: number;
}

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
};

export function clamp(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.max(min, Math.min(max, value));
}

function finiteOr(value: unknown, fallback = 0): number {
  const num = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(num) ? num : fallback;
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
 * Extract yaw/pitch/roll (radians) and normalized x/y head translation from a 4x4
 * MediaPipe facial transformation matrix (handles both row-major and column-major layouts).
 */
export function extractHeadPoseFromMatrix(data?: ArrayLike<number> | null): RawHeadPose {
  if (!data || data.length < 16) {
    return { yaw: 0, pitch: 0, roll: 0, x: 0, y: 0 };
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
  const r22 = finiteOr(data[10]);

  const sy = clamp(-r12, -1, 1);
  const pitch = Math.asin(sy);
  let yaw = 0;
  let roll = 0;
  if (Math.abs(sy) < 0.999) {
    yaw = Math.atan2(r02, r22);
    roll = Math.atan2(r10, r11);
  } else {
    yaw = Math.atan2(-r20, r00);
    roll = 0;
  }

  // Silence unused-variable check in strict TS builds while keeping r01 readable
  void r01;

  return {
    yaw: finiteOr(yaw),
    pitch: finiteOr(pitch),
    roll: finiteOr(roll),
    x: clamp(tx / 18, -1, 1),
    y: clamp(-ty / 14, -1, 1),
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
): { frame: FaceTrackingFrame; rawPose: RawHeadPose } {
  const bs = buildBlendshapeLookup(raw.categories);
  const get = (name: string): number => bs.get(name) ?? 0;

  const rawPose = extractHeadPoseFromMatrix(raw.matrixData);
  const tSec = finiteOr(nowMs, Date.now()) / 1000;
  const sens = clamp(finiteOr(settings.headSensitivity, 1.25), 0.4, 2.5);
  const mirrorSign = settings.mirror ? -1 : 1;

  // Subtract calibration offset in raw space first so toggling mirror remains centered.
  const relYaw = rawPose.yaw - finiteOr(calibration.yaw);
  const relPitch = rawPose.pitch - finiteOr(calibration.pitch);
  const relRoll = rawPose.roll - finiteOr(calibration.roll);
  const relX = rawPose.x - finiteOr(calibration.x);
  const relY = rawPose.y - finiteOr(calibration.y);

  const yawNorm = clamp((relYaw * mirrorSign * sens) / 0.36, -1, 1);
  const pitchNorm = clamp((relPitch * sens) / 0.28, -1, 1);
  const rollNorm = clamp((relRoll * mirrorSign * sens) / 0.30, -1, 1);
  const xNorm = clamp(relX * 1.6 * mirrorSign * sens, -1, 1);
  const yNorm = clamp(relY * 1.6 * sens, -1, 1);

  const rawBlinkL = clamp((get('eyeBlinkLeft') - 0.08) / 0.62, 0, 1);
  const rawBlinkR = clamp((get('eyeBlinkRight') - 0.08) / 0.62, 0, 1);
  const blinkLeft = settings.mirror ? rawBlinkR : rawBlinkL;
  const blinkRight = settings.mirror ? rawBlinkL : rawBlinkR;

  const lookRight = (get('eyeLookOutLeft') + get('eyeLookInRight')) * 0.5;
  const lookLeft = (get('eyeLookInLeft') + get('eyeLookOutRight')) * 0.5;
  const lookDown = (get('eyeLookDownLeft') + get('eyeLookDownRight')) * 0.5;
  const lookUp = (get('eyeLookUpLeft') + get('eyeLookUpRight')) * 0.5;
  const gazeX = clamp((lookRight - lookLeft) * 1.4 * mirrorSign, -1, 1);
  const gazeY = clamp((lookDown - lookUp) * 1.4, -1, 1);

  const visualJaw = clamp((get('jawOpen') - 0.03) / 0.52, 0, 1);
  const micAssistRms = settings.micAssist ? clamp(finiteOr(micRms) * 1.15, 0, 1) : 0;
  const open = clamp(Math.max(visualJaw, micAssistRms), 0, 1);

  const pucker = get('mouthPucker');
  const funnel = get('mouthFunnel');
  const smileAvg = (get('mouthSmileLeft') + get('mouthSmileRight')) * 0.5;
  const stretchAvg = (get('mouthStretchLeft') + get('mouthStretchRight')) * 0.5;
  const frownAvg = (get('mouthFrownLeft') + get('mouthFrownRight')) * 0.5;

  const ou = clamp((pucker * 0.9 + funnel * 0.6) * clamp(0.35 + open, 0, 1), 0, 1);
  const oh = clamp(funnel * 0.85 * open, 0, 1);
  const ih = clamp((stretchAvg * 0.8 + smileAvg * 0.5) * open, 0, 1);
  const ee = clamp(smileAvg * 0.7 * (0.25 + open * 0.75), 0, 1);
  const aa = clamp(open * (1 - ou * 0.55 - ih * 0.35), 0, 1);

  const smile = clamp((smileAvg - 0.06) / 0.72, 0, 1);
  const browUp = clamp(
    Math.max(get('browInnerUp'), (get('browOuterUpLeft') + get('browOuterUpRight')) * 0.5) * 1.15,
    0,
    1,
  );
  const browDown = clamp((get('browDownLeft') + get('browDownRight')) * 0.6, 0, 1);
  const frown = clamp(frownAvg * 1.15, 0, 1);

  filterBank.updateSmoothing(settings.smoothing);

  const frame: FaceTrackingFrame = {
    active: true,
    ts: Math.round(finiteOr(nowMs, Date.now())),
    source: 'webcam_mediapipe',
    head: {
      yaw: clamp(filterBank.filterHead('yaw', yawNorm, tSec), -1, 1),
      pitch: clamp(filterBank.filterHead('pitch', pitchNorm, tSec), -1, 1),
      roll: clamp(filterBank.filterHead('roll', rollNorm, tSec), -1, 1),
      x: clamp(filterBank.filterHead('x', xNorm, tSec), -1, 1),
      y: clamp(filterBank.filterHead('y', yNorm, tSec), -1, 1),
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

  return { frame, rawPose };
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
