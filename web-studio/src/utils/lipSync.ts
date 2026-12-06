export type SpriteKey = 'idle' | 'blink' | 'talk_mid' | 'talk_open' | 'blink_talk';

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

/**
 * Maps a normalized audio RMS amplitude [0..1] + blink + killSwitch state to the
 * exact 2D sprite frame. Keeps mouth closed whenever killActive is true.
 */
export function selectAvatarSprite(
  rms: number,
  blinking: boolean,
  killActive: boolean,
): SpriteKey {
  if (killActive) {
    return 'blink';
  }
  const safeRms = Number.isFinite(rms) && rms > 0 ? rms : 0;
  const mouthLevel = safeRms >= 0.24 ? 2 : safeRms >= 0.08 ? 1 : 0;
  if (blinking) {
    return mouthLevel > 0 ? 'blink_talk' : 'blink';
  }
  if (mouthLevel === 2) return 'talk_open';
  if (mouthLevel === 1) return 'talk_mid';
  return 'idle';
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
 * Generates a deterministic vowel/syllable-weighted RMS envelope from spoken text
 * when real audio PCM RMS frames are not attached (e.g. text-only mind ticks).
 * Never uses synthetic Math.sin waves; produces natural syllable peaks & punctuation pauses.
 */
export function buildSpeechCadenceFrames(text: string, frameMs = 20): number[] {
  const cleaned = text.trim().toLowerCase();
  if (!cleaned) return [];

  const clampedMs = Math.max(10, Math.min(50, frameMs));
  const scale = 20 / clampedMs;
  const pushCount = (out: number[], val: number, baseFrames: number) => {
    const count = Math.max(1, Math.round(baseFrames * scale));
    for (let i = 0; i < count; i += 1) {
      out.push(val);
    }
  };

  const frames: number[] = [];
  for (const ch of cleaned) {
    if (frames.length >= 300) break;
    if (OPEN_VOWELS.has(ch)) {
      pushCount(frames, 0.32, 2);
      pushCount(frames, 0.17, 1);
    } else if (CLOSE_VOWELS.has(ch)) {
      pushCount(frames, 0.18, 2);
    } else if (ch === '.' || ch === '!' || ch === '?' || ch === '…') {
      pushCount(frames, 0.0, 6);
    } else if (ch === ',' || ch === ';' || ch === ':' || ch === '—' || ch === '-') {
      pushCount(frames, 0.0, 3);
    } else if (/\s/.test(ch)) {
      pushCount(frames, 0.03, 1);
    } else if (/[a-zđ0-9]/.test(ch)) {
      pushCount(frames, 0.11, 1);
    }
  }

  // Smooth release tail back to closed mouth
  frames.push(0.05, 0.0);
  return frames.slice(0, 300);
}
