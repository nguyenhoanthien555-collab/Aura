import { buildSpeechCadence, type LipSyncEnvelope, type Viseme } from './lipSync';

export const CUES = {
  smile: { label: 'Cười', key: '1', ms: 2100 },
  wink: { label: 'Nháy mắt', key: '2', ms: 920 },
  surprise: { label: 'Bất ngờ', key: '3', ms: 1350 },
  nod: { label: 'Gật đầu', key: '4', ms: 1100 },
  shy: { label: 'Ngại', key: '5', ms: 2300 },
  reset: { label: 'Đặt lại', key: '0', ms: 0 },
} as const;

export type AvatarCue = keyof typeof CUES;
export const CUE_EVENT = 'yuna_avatar_cue';

export function isAvatarCue(value: unknown): value is AvatarCue {
  return typeof value === 'string' && Object.hasOwn(CUES, value);
}

const neutral = {
  smile: 0, wink: 0, surprise: 0, blush: 0, pitch: 0, roll: 0, gazeY: 0,
};

function ease(t: number) {
  const x = Math.max(0, Math.min(1, t));
  return x * x * (3 - 2 * x);
}

export function sampleCue(cue: AvatarCue, elapsedMs: number) {
  const duration = CUES[cue].ms;
  if (elapsedMs < 0 || elapsedMs >= duration) return neutral;
  const phase = elapsedMs / duration;
  const weight = ease(phase / 0.2) * ease((1 - phase) / 0.35);
  switch (cue) {
    case 'smile':
      return { ...neutral, smile: weight, blush: 0.26 * weight, roll: -0.18 * weight };
    case 'wink':
      return { ...neutral, smile: weight, roll: 0.48 * weight,
        wink: ease((phase - 0.08) / 0.13) * ease((0.65 - phase) / 0.16) };
    case 'surprise':
      return { ...neutral, surprise: weight, pitch: -0.32 * weight };
    case 'nod':
      return { ...neutral, pitch: weight * (0.22 - 0.42 * Math.cos(phase * Math.PI * 4)) };
    case 'shy':
      return { ...neutral, smile: 0.65 * weight, blush: 0.44 * weight,
        roll: -0.55 * weight, pitch: 0.37 * weight, gazeY: 0.62 * weight };
    default:
      return neutral;
  }
}

export function eyeClosed(value: number, wasClosed: boolean) {
  return wasClosed ? value > 0.34 : value >= 0.50;
}

// Keep a steady budget even when requestAnimationFrame runs at 120/144 Hz.
export function renderDeadline(last: number, now: number, fps: number) {
  const interval = 1000 / fps;
  const delta = now - last;
  if (last && delta < interval - 0.8) return null;
  return !last || delta >= interval * 2 ? now : last + interval;
}

export type PerformanceFrame = { motion: typeof neutral; rms: number; viseme: Viseme; active: boolean };

export class AvatarPerformance {
  private cue: AvatarCue = 'reset';
  private cueStart = 0;
  private automatic = false;
  private nextReaction = 0;
  private audio: (LipSyncEnvelope & { start: number; visemes?: Viseme[] }) | null = null;

  trigger(cue: AvatarCue, now: number) {
    this.cue = cue;
    this.cueStart = now;
    this.automatic = false;
    this.nextReaction = now + 6000;
  }

  play(env: LipSyncEnvelope, now: number) {
    this.audio = { ...env, start: now };
  }

  speak(text: string, now: number, mood?: string) {
    if (now >= this.nextReaction) {
      const reaction = mood === 'teasing' ? 'wink' : mood === 'happy' ? 'smile' :
        mood === 'curious' ? 'nod' : null;
      if (reaction) {
        this.trigger(reaction, now);
        this.automatic = true;
      }
    }
    const a = this.audio;
    if (a && !a.visemes && now < a.start + a.frames.length * a.frameMs) return;
    this.audio = { ...buildSpeechCadence(text), frameMs: 20, start: now };
  }

  stopSpeech() {
    this.audio = null;
    if (this.automatic) this.cue = 'reset';
  }

  stop() {
    this.cue = 'reset';
    this.stopSpeech();
  }

  sample(now: number, tracking = false): PerformanceFrame {
    if (tracking && this.automatic) this.cue = 'reset';
    const a = this.audio;
    let rms = 0;
    let viseme: Viseme = 'aa';
    if (a) {
      const pos = Math.max(0, now - a.start) / a.frameMs;
      const i = Math.floor(pos);
      if (i >= a.frames.length) {
        this.audio = null;
      } else {
        viseme = a.visemes?.[i] ?? 'aa';
        rms = a.frames[i] + ((a.frames[i + 1] ?? 0) - a.frames[i]) * (pos - i);
      }
    }
    const motion = sampleCue(this.cue, now - this.cueStart);
    return { motion, rms, viseme, active: motion !== neutral || this.audio !== null };
  }
}
