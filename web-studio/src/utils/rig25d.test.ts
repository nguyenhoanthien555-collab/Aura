import { describe, expect, it } from 'vitest';
import { DEMO_LIP_SYNC_TEXT, buildSpeechCadenceFrames } from './lipSync';
import { createInitialRig25DState, humanBreathCurve, stepRig25D, stepSpring } from './rig25d';

describe('rig25d Live2D-style physics engine', () => {
  it('generates asymmetric human breathing curve (shorter inhale, longer exhale)', () => {
    const start = humanBreathCurve(0.0, 4.0);
    const peak = humanBreathCurve(1.6, 4.0);
    const midExhale = humanBreathCurve(2.8, 4.0);
    expect(start).toBeCloseTo(-1, 3);
    expect(peak).toBeCloseTo(1, 3);
    expect(midExhale).toBeLessThan(0.1);
    expect(midExhale).toBeGreaterThan(-0.9);
  });

  it('converges 2nd-order spring smoothly toward target without NaN', () => {
    let axis = { value: 0, velocity: 0 };
    for (let i = 0; i < 60; i += 1) {
      axis = stepSpring(axis, 1.0, 45, 9, 1 / 30);
    }
    expect(axis.value).toBeGreaterThan(0.95);
    expect(axis.value).toBeLessThan(1.05);
    expect(Number.isFinite(axis.velocity)).toBe(true);
  });

  it('tracks pointer gaze and head yaw smoothly', () => {
    const state = createInitialRig25DState();
    let pose = stepRig25D(state, {
      dt: 1 / 30,
      pleasure: 0.4,
      arousal: 0.2,
      rms: 0,
      killActive: false,
      pointer: { x: 0.9, y: -0.4 },
    });
    for (let i = 0; i < 45; i += 1) {
      pose = stepRig25D(state, {
        dt: 1 / 30,
        pleasure: 0.4,
        arousal: 0.2,
        rms: 0,
        killActive: false,
        pointer: { x: 0.9, y: -0.4 },
      });
    }
    expect(pose.yaw).toBeGreaterThan(0.5);
    expect(pose.gazeX).toBeGreaterThan(0.75);
    expect(pose.pitch).toBeLessThan(-0.1);
    expect(pose.rollDeg).toBeGreaterThan(2.0);
    expect(pose.blushAlpha).toBeGreaterThan(0.05);
  });

  it('responds to override poses and stays within safe anti-neck-break bounds', () => {
    const state = createInitialRig25DState();
    let pose = stepRig25D(state, {
      dt: 1 / 30,
      pleasure: 0.2,
      arousal: 0.1,
      rms: 0.35,
      killActive: false,
      override: { yaw: -1, pitch: 0.5, roll: -1, gazeX: -1, gazeY: 0.5 },
    });
    for (let i = 0; i < 30; i += 1) {
      pose = stepRig25D(state, {
        dt: 1 / 30,
        pleasure: 0.2,
        arousal: 0.1,
        rms: 0.35,
        killActive: false,
        override: { yaw: -1, pitch: 0.5, roll: -1, gazeX: -1, gazeY: 0.5 },
      });
    }
    expect(pose.yaw).toBeLessThan(-0.85);
    expect(pose.gazeX).toBeLessThan(-0.85);
    expect(Math.abs(pose.rollDeg)).toBeLessThanOrEqual(9.5);
    expect(Math.abs(pose.bodyRollDeg)).toBeLessThanOrEqual(3.2);
  });

  it('rests head gently and zeroes blush when kill switch is active', () => {
    const state = createInitialRig25DState();
    let pose = stepRig25D(state, {
      dt: 1 / 30,
      pleasure: 0.8,
      arousal: 0.8,
      rms: 0.4,
      killActive: true,
    });
    for (let i = 0; i < 45; i += 1) {
      pose = stepRig25D(state, {
        dt: 1 / 30,
        pleasure: 0.8,
        arousal: 0.8,
        rms: 0.4,
        killActive: true,
      });
    }
    expect(pose.blushAlpha).toBe(0);
    expect(pose.pitch).toBeGreaterThan(0.15);
    expect(Math.abs(pose.yaw)).toBeLessThan(0.15);
  });

  it('maintains smooth frame-to-frame motion without jitter across speech transitions', () => {
    const state = createInitialRig25DState();
    const deterministicRng = () => 0.5;
    // Warm up past t = 45s so any modulus-wrap artifacts would be exposed.
    let prev = stepRig25D(
      state,
      { dt: 1 / 30, pleasure: 0.3, arousal: 0.15, rms: 0, killActive: false },
      deterministicRng,
    );
    for (let i = 0; i < 45 * 30; i += 1) {
      prev = stepRig25D(
        state,
        { dt: 1 / 30, pleasure: 0.3, arousal: 0.15, rms: 0, killActive: false },
        deterministicRng,
      );
    }

    const speechFrames = buildSpeechCadenceFrames(DEMO_LIP_SYNC_TEXT, 20);
    const rmsSeries = [...speechFrames, ...Array(30).fill(0)];
    let maxBreathDelta = 0;
    let maxHeadBreathDelta = 0;
    let maxBodyRollDelta = 0;
    let maxScaleYDelta = 0;
    let maxRollDelta = 0;

    for (const rms of rmsSeries) {
      const next = stepRig25D(
        state,
        { dt: 1 / 50, pleasure: 0.3, arousal: 0.15, rms, killActive: false },
        deterministicRng,
      );
      maxBreathDelta = Math.max(maxBreathDelta, Math.abs(next.breathY - prev.breathY));
      maxHeadBreathDelta = Math.max(
        maxHeadBreathDelta,
        Math.abs(next.headBreathY - prev.headBreathY),
      );
      maxBodyRollDelta = Math.max(maxBodyRollDelta, Math.abs(next.bodyRollDeg - prev.bodyRollDeg));
      maxScaleYDelta = Math.max(maxScaleYDelta, Math.abs(next.breathScaleY - prev.breathScaleY));
      maxRollDelta = Math.max(maxRollDelta, Math.abs(next.rollDeg - prev.rollDeg));
      prev = next;
    }

    expect(maxBreathDelta).toBeLessThan(0.45);
    expect(maxHeadBreathDelta).toBeLessThan(0.55);
    expect(maxBodyRollDelta).toBeLessThan(0.20);
    expect(maxScaleYDelta).toBeLessThan(0.0015);
    expect(maxRollDelta).toBeLessThan(0.70);
  });

  it('tracks live camera mode responsively with bounded bodyOffsetX/Y, expanded tilt, and smooth 60 FPS deltas', () => {
    const state = createInitialRig25DState();
    let pose = stepRig25D(state, {
      dt: 1 / 60,
      pleasure: 0,
      arousal: 0,
      rms: 0.25,
      killActive: false,
      trackingMode: true,
      bodyLeanX: 2.0,
      bodyLeanY: -1.5,
      smileBoost: 0.9,
      override: { yaw: 0.9, pitch: -0.5, roll: 0.85, gazeX: 0.6, gazeY: -0.2 },
    });
    let maxRollStep = 0;
    for (let i = 0; i < 45; i += 1) {
      const next = stepRig25D(state, {
        dt: 1 / 60,
        pleasure: 0,
        arousal: 0,
        rms: 0.25,
        killActive: false,
        trackingMode: true,
        bodyLeanX: 2.0,
        bodyLeanY: -1.5,
        smileBoost: 0.9,
        override: { yaw: 0.9, pitch: -0.5, roll: 0.85, gazeX: 0.6, gazeY: -0.2 },
      });
      maxRollStep = Math.max(maxRollStep, Math.abs(next.rollDeg - pose.rollDeg));
      pose = next;
    }
    expect(pose.yaw).toBeGreaterThan(0.8);
    expect(pose.pitch).toBeLessThan(-0.4);
    expect(pose.gazeX).toBeGreaterThan(0.55);
    expect(pose.rollDeg).toBeGreaterThan(8.5);
    expect(pose.rollDeg).toBeLessThanOrEqual(12.5);
    expect(pose.bodyRollDeg).toBeGreaterThan(1.8);
    expect(pose.bodyRollDeg).toBeLessThanOrEqual(5.2);
    expect(Math.abs(pose.hairLagX)).toBeGreaterThan(2.0);
    expect(Math.abs(pose.hairLagX)).toBeLessThanOrEqual(4.5);
    expect(pose.bodyOffsetX).toBeGreaterThan(24);
    expect(pose.bodyOffsetX).toBeLessThanOrEqual(36);
    expect(pose.bodyOffsetY).toBeLessThan(-8);
    expect(pose.bodyOffsetY).toBeGreaterThanOrEqual(-18);
    expect(pose.blushAlpha).toBeGreaterThan(0.18);
    expect(maxRollStep).toBeLessThan(1.5);
    expect(Number.isFinite(pose.rollDeg)).toBe(true);
    expect(Number.isFinite(pose.bodyOffsetY)).toBe(true);
  });
});
