export type SpriteKey = 'idle' | 'blink' | 'talk_mid' | 'talk_open' | 'blink_talk';
export type MouthLevel = 0 | 1 | 2;

export interface MouthSmootherState {
  smoothedRms: number;
  level: MouthLevel;
  holdElapsed: number;
}

const MIN_MOUTH_HOLD_SEC = 0.085;

export interface LipSyncEnvelope {
  frames: number[];
  frameMs: number;
  source?: string;
}

const OPEN_VOWELS = new Set([
  'a', 'à', 'á', 'ả', 'ã', 'ạ',
  'ă', 'ằ', 'ắ', 'ẳ', 'ẵ', 'ặ',
  'â', 'ầ', 'ấ', 'ẩ', 'ẫ', 'ậ',
  'e', 'è', 'é', 'ẻ', 'ẽ', 'ẹ',
  'ê', 'ề', 'ế', 'ể', 'ễ', 'ệ',
  'o', 'ò', 'ó', 'ỏ', 'õ', 'ọ',
  'ô', 'ồ', 'ố', 'ổ', 'ỗ', 'ộ',
  'ơ', 'ờ', 'ớ', 'ở', 'ỡ', 'ợ',
]);

const CLOSE_VOWELS = new Set([
  'i', 'ì', 'í', 'ỉ', 'ĩ', 'ị',
  'u', 'ù', 'ú', 'ủ', 'ũ', 'ụ',
  'ư', 'ừ', 'ứ', 'ử', 'ữ', 'ự',
  'y', 'ỳ', 'ý', 'ỷ', 'ỹ', 'ỵ',
]);

export const DEMO_LIP_SYNC_TEXT =
  'Chào mọi người nha! Yuna lên sóng rồi nè, cùng chơi với mình nhé!';

export function createInitialMouthSmootherState(): MouthSmootherState {
  return {
    smoothedRms: 0,
    level: 0,
    holdElapsed: MIN_MOUTH_HOLD_SEC,
  };
}

export function selectSpriteFromMouthLevel(
  mouthLevel: MouthLevel,
  blinking: boolean,
  killActive: boolean,
): SpriteKey {
  if (killActive) {
    return 'blink';
  }
  if (blinking) {
    return mouthLevel > 0 ? 'blink_talk' : 'blink';
  }
  if (mouthLevel === 2) return 'talk_open';
  if (mouthLevel === 1) return 'talk_mid';
  return 'idle';
}

/**
 * Smooths raw 20ms RMS audio envelopes with asymmetric attack/release,
 * hysteresis thresholds, and an 85ms minimum shape-hold window so anime mouth
 * movements stay natural (~8-11 shapes/s) instead of chattering every frame.
 */
export function stepMouthSmoother(
  state: MouthSmootherState,
  rawRms: number,
  dt: number,
  killActive: boolean,
  immediate = false,
): MouthLevel {
  const safeRms = Number.isFinite(rawRms) ? Math.max(0, Math.min(1, rawRms)) : 0;
  const safeDt = Number.isFinite(dt) ? Math.max(0.001, Math.min(0.1, dt)) : 1 / 30;

  if (killActive) {
    state.smoothedRms = 0;
    state.level = 0;
    state.holdElapsed = 0;
    return 0;
  }

  if (immediate) {
    state.smoothedRms = safeRms;
    state.level = safeRms >= 0.24 ? 2 : safeRms >= 0.08 ? 1 : 0;
    state.holdElapsed = MIN_MOUTH_HOLD_SEC;
    return state.level;
  }

  const tau = safeRms > state.smoothedRms ? 0.045 : 0.095;
  const alpha = 1 - Math.exp(-safeDt / tau);
  state.smoothedRms = state.smoothedRms + (safeRms - state.smoothedRms) * alpha;
  state.holdElapsed += safeDt;

  let desired: MouthLevel = state.level;
  if (state.level === 2) {
    if (state.smoothedRms < 0.05) {
      desired = 0;
    } else if (state.smoothedRms < 0.17) {
      desired = 1;
    }
  } else if (state.level === 1) {
    if (state.smoothedRms >= 0.24) {
      desired = 2;
    } else if (state.smoothedRms < 0.05) {
      desired = 0;
    }
  } else if (state.smoothedRms >= 0.24) {
    desired = 2;
  } else if (state.smoothedRms >= 0.085) {
    desired = 1;
  }

  if (desired !== state.level && state.holdElapsed >= MIN_MOUTH_HOLD_SEC) {
    state.level = desired;
    state.holdElapsed = 0;
  }
  return state.level;
}

/**
 * Maps a normalized audio RMS amplitude [0..1] + blink + killSwitch state to the
 * exact 2D sprite frame. Keeps mouth closed whenever killActive is true.
 */
export function selectAvatarSprite(
  rms: number,
  blinking: boolean,
  killActive: boolean,
): SpriteKey {
  const safeRms = Number.isFinite(rms) && rms > 0 ? rms : 0;
  const mouthLevel: MouthLevel = safeRms >= 0.24 ? 2 : safeRms >= 0.08 ? 1 : 0;
  return selectSpriteFromMouthLevel(mouthLevel, blinking, killActive);
}

/**
 * Sanitizes incoming RMS lip-sync frames from SSE or postMessage.
 */
export function sanitizeLipSyncEnvelope(
  rawFrames: unknown,
  rawFrameMs: unknown,
  source?: string,
): LipSyncEnvelope | null {
  if (!Array.isArray(rawFrames)) return null;
  const frames: number[] = [];
  const limit = Math.min(rawFrames.length, 3000);
  for (let i = 0; i < limit; i += 1) {
    const n = Number(rawFrames[i]);
    if (Number.isFinite(n) && n >= 0) {
      frames.push(Math.min(1, n));
    }
  }
  if (frames.length === 0) return null;
  const parsedMs = Number(rawFrameMs);
  const frameMs = Number.isFinite(parsedMs) ? Math.max(5, Math.min(100, parsedMs)) : 20;
  return { frames, frameMs, source };
}

/**
 * Generates a deterministic Vietnamese syllable-paced RMS envelope from spoken text
 * when real audio PCM RMS frames are not attached (e.g. text-only mind ticks).
 * Never uses synthetic Math.sin waves; produces ~180-240ms syllable envelopes & punctuation pauses.
 */
export function buildSpeechCadenceFrames(text: string, frameMs = 20): number[] {
  return buildSpeechCadence(text, frameMs).frames;
}

export type Viseme = 'aa' | 'ee' | 'ih' | 'oh' | 'ou';

/** Approximate the main vowel of each syllable, keeping shape and energy on the same clock. */
export function buildSpeechCadence(text: string, frameMs = 20) {
  const cleaned = text.trim().toLowerCase().normalize('NFC');
  const frames: number[] = [];
  const visemes: Viseme[] = [];
  if (!cleaned) return { frames, visemes };
  let vowel: Viseme = 'aa';

  const clampedMs = Math.max(10, Math.min(50, frameMs));
  const scale = 20 / clampedMs;
  const pushCount = (out: number[], val: number, baseFrames: number) => {
    const count = Math.max(1, Math.round(baseFrames * scale));
    for (let i = 0; i < count; i += 1) {
      if (out.length >= 298) break;
      out.push(val);
      visemes.push(vowel);
    }
  };

  const tokens = cleaned.match(/[a-zđà-ỹ0-9]+|[.!?…,;:—-]+/g) ?? [];

  for (const token of tokens) {
    if (frames.length >= 298) break;
    if (/^[.!?…]+$/.test(token)) {
      pushCount(frames, 0.0, 9);
      continue;
    }
    if (/^[,;:—-]+$/.test(token)) {
      pushCount(frames, 0.0, 5);
      continue;
    }

    let hasOpenVowel = false;
    let hasCloseVowel = false;
    for (const ch of token) {
      if (OPEN_VOWELS.has(ch)) {
        hasOpenVowel = true;
        break;
      }
      if (CLOSE_VOWELS.has(ch)) {
        hasCloseVowel = true;
      }
    }

    const base = token.normalize('NFD').replace(/\p{M}/gu, '');
    const nucleus = base.match(/[aeo]/)?.[0] ?? base.match(/[iuy]/)?.[0];
    vowel = nucleus === 'o' ? 'oh' : nucleus === 'u' ? 'ou' :
      nucleus === 'e' ? 'ee' : nucleus === 'i' || nucleus === 'y' ? 'ih' : 'aa';

    // Smooth syllable-level curve (~200-240ms): mid onset -> vowel sustain -> mid release -> brief dip
    if (hasOpenVowel) {
      pushCount(frames, 0.14, 2);
      pushCount(frames, 0.31, 5);
      pushCount(frames, 0.15, 2);
    } else if (hasCloseVowel) {
      pushCount(frames, 0.13, 2);
      pushCount(frames, 0.20, 4);
      pushCount(frames, 0.12, 2);
    } else {
      pushCount(frames, 0.12, 2);
      pushCount(frames, 0.16, 3);
      pushCount(frames, 0.10, 2);
    }
    pushCount(frames, 0.03, 2);
  }

  // Smooth release tail back to closed mouth
  frames.push(0.05, 0.0);
  visemes.push(vowel, vowel);
  return { frames, visemes };
}
