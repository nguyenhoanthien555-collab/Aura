import { describe, expect, it } from 'vitest';
import {
  DEMO_LIP_SYNC_TEXT,
  buildSpeechCadenceFrames,
  sanitizeLipSyncEnvelope,
  selectAvatarSprite,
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

  it('builds deterministic vowel/punctuation speech cadence frames', () => {
    const frames = buildSpeechCadenceFrames(DEMO_LIP_SYNC_TEXT, 20);
    expect(frames.length).toBeGreaterThan(20);
    expect(frames.length).toBeLessThanOrEqual(300);
    // Contains open-vowel peaks, mid frames, and zero pauses
    expect(frames.some((v) => v >= 0.24)).toBe(true);
    expect(frames.some((v) => v >= 0.08 && v < 0.24)).toBe(true);
    expect(frames.some((v) => v === 0)).toBe(true);
    expect(frames[frames.length - 1]).toBe(0);
    expect(buildSpeechCadenceFrames('   ')).toEqual([]);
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
