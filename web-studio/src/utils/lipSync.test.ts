import { describe, expect, it } from 'vitest';
import {
  DEMO_LIP_SYNC_TEXT,
  buildSpeechCadenceFrames,
  createInitialMouthSmootherState,
  sanitizeLipSyncEnvelope,
  selectAvatarSprite,
  stepMouthSmoother,
} from './lipSync';

describe('lipSync utilities', () => {
  it('maps RMS levels and blinking to the 5 avatar sprites', () => {
    expect(selectAvatarSprite(0.0, false, false)).toBe('idle');
    expect(selectAvatarSprite(0.07, false, false)).toBe('idle');
    expect(selectAvatarSprite(0.12, false, false)).toBe('talk_mid');
    expect(selectAvatarSprite(0.28, false, false)).toBe('talk_open');
    expect(selectAvatarSprite(0.02, true, false)).toBe('blink');
    expect(selectAvatarSprite(0.18, true, false)).toBe('blink_talk');
    expect(selectAvatarSprite(0.35, true, false)).toBe('blink_talk');
  });

  it('forces peaceful closed-eyes blink sprite when kill switch is active', () => {
    expect(selectAvatarSprite(0.45, false, true)).toBe('blink');
    expect(selectAvatarSprite(0.2, true, true)).toBe('blink');
  });

  it('builds deterministic syllable-paced speech cadence frames (~3.5-5.5s)', () => {
    const frames = buildSpeechCadenceFrames(DEMO_LIP_SYNC_TEXT, 20);
    expect(frames.length).toBeGreaterThanOrEqual(170);
    expect(frames.length).toBeLessThanOrEqual(300);
    // Contains open-vowel peaks, mid frames, and zero pauses
    expect(frames.some((v) => v >= 0.24)).toBe(true);
    expect(frames.some((v) => v >= 0.08 && v < 0.24)).toBe(true);
    expect(frames.some((v) => v === 0)).toBe(true);
    expect(frames[frames.length - 1]).toBe(0);
    expect(buildSpeechCadenceFrames('   ')).toEqual([]);
  });

  it('prevents rapid mouth chattering under noisy 20ms RMS while closing cleanly on silence or kill', () => {
    const state = createInitialMouthSmootherState();
    let transitions = 0;
    let prev = stepMouthSmoother(state, 0, 1 / 50, false);

    // 1 second of noisy alternating 20ms RMS spikes (50 frames)
    for (let i = 0; i < 50; i += 1) {
      const rawRms = i % 2 === 0 ? 0.35 : 0.02;
      const next = stepMouthSmoother(state, rawRms, 1 / 50, false);
      if (next !== prev) transitions += 1;
      prev = next;
    }

    expect(transitions).toBeLessThanOrEqual(12);
    expect(prev).toBeGreaterThan(0);

    // Silence settles smoothly back to closed mouth
    for (let i = 0; i < 20; i += 1) {
      prev = stepMouthSmoother(state, 0, 1 / 30, false);
    }
    expect(prev).toBe(0);

    // Kill switch immediately closes mouth
    stepMouthSmoother(state, 0.36, 1 / 30, false, true);
    expect(stepMouthSmoother(state, 0.36, 1 / 30, true)).toBe(0);
  });

  it('sanitizes incoming lip-sync envelopes and clamps frameMs', () => {
    const env = sanitizeLipSyncEnvelope([0.1, 1.8, -0.5, 'bad', 0.25], 2, 'sse');
    expect(env).toEqual({
      frames: [0.1, 1, 0.25],
      frameMs: 5,
      source: 'sse',
    });
    expect(sanitizeLipSyncEnvelope([], 20)).toBeNull();
    expect(sanitizeLipSyncEnvelope(null, 20)).toBeNull();
  });
});
