import { describe, expect, it } from 'vitest';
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
});
