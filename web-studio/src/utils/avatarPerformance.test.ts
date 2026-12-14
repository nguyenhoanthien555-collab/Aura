import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import type { VRM } from '@pixiv/three-vrm';
import { AvatarPerformance, CUES, eyeClosed, isAvatarCue, renderDeadline, sampleCue, type AvatarCue } from './avatarPerformance';
import { frameVrmCamera, VrmPerformance } from './vrmLookDev';
import { createInactiveTrackingFrame } from './faceTracking';

describe('VTuber performance', () => {
  it('accepts only named cues and returns to neutral after each animation', () => {
    expect(isAvatarCue('__proto__')).toBe(false);
    expect(isAvatarCue(null)).toBe(false);
    const rest = sampleCue('reset', 0);
    for (const cue of Object.keys(CUES) as AvatarCue[]) {
      expect(isAvatarCue(cue)).toBe(true);
      expect(sampleCue(cue, -1)).toEqual(rest);
      expect(sampleCue(cue, CUES[cue].ms)).toEqual(rest);
      if (cue !== 'reset') expect(sampleCue(cue, CUES[cue].ms * 0.35)).not.toEqual(rest);
    }
  });

  it('keeps one eye open during a wink and uses separate hysteresis', () => {
    const { wink } = sampleCue('wink', 350);
    expect(eyeClosed(wink, false)).toBe(true);
    expect(eyeClosed(0.42, false)).toBe(false);
    expect(eyeClosed(0.42, true)).toBe(true);
    expect(eyeClosed(0.31, true)).toBe(false);
  });

  it('maps accented and decomposed Vietnamese vowels and interrupts only speech', () => {
    const player = new AvatarPerformance();
    for (const [word, shape] of [['á', 'aa'], ['để', 'ee'], ['đi', 'ih'], ['ồ', 'oh'], ['ngủ', 'ou']]) {
      player.speak(word.normalize('NFD'), 0);
      expect(player.sample(60).viseme).toBe(shape);
    }
    player.trigger('smile', 0);
    player.stopSpeech();
    expect(player.sample(500).rms).toBe(0);
    expect(player.sample(500).motion.smile).toBeGreaterThan(0);
  });

  it('reacts to mood sparingly and gives the webcam and manual cues priority', () => {
    const player = new AvatarPerformance();
    player.speak('Chào', 0, 'teasing');
    expect(player.sample(300).motion.wink).toBe(1);
    expect(player.sample(310, true).motion.wink).toBe(0);
    player.speak('Anh ơi', 500, 'happy');
    expect(player.sample(950).motion.smile).toBe(0);
    player.speak('Sao vậy', 7000, 'curious');
    expect(player.sample(7250).motion.pitch).toBeGreaterThan(0);
    player.trigger('shy', 7300);
    player.speak('Ừ', 7400, 'teasing');
    expect(player.sample(7800, true).motion.blush).toBeGreaterThan(0.4);
  });

  it('interpolates real audio over text, resets motion alone, and clears both on stop', () => {
    const player = new AvatarPerformance();
    player.speak('Chào anh', 0);
    player.play({ frames: [0.1, 0.9, 0.2], frameMs: 20 }, 100);
    player.speak('Yuna', 103);
    player.trigger('wink', 104);
    expect(player.sample(110).rms).toBeCloseTo(0.5);
    player.trigger('reset', 120);
    expect(player.sample(120).rms).toBeCloseTo(0.9);
    expect(player.sample(160).active).toBe(false);
    player.speak('Yuna', 161);
    expect(player.sample(190).rms).toBeGreaterThan(0);
    player.stop();
    expect(player.sample(200)).toMatchObject({ rms: 0, active: false });
  });

  it.each([60, 90, 120, 144])('respects 30 and 60 fps on %i Hz screens', (hz) => {
    for (const fps of [30, 60]) {
      let count = 0;
      let last = 0;
      for (let i = 1; i <= hz * 5; i++) {
        const deadline = renderDeadline(last, (i * 1000) / hz, fps);
        if (deadline !== null) {
          last = deadline;
          count++;
        }
      }
      expect(count).toBe(fps * 5);
    }
  });

  it('reframes full body and portrait in the same projection', () => {
    const camera = new THREE.PerspectiveCamera(28);
    frameVrmCamera(camera, 'portrait', 1);
    const near = camera.position.z;
    frameVrmCamera(camera, 'full', 0.6);
    expect(camera.position.z).toBeGreaterThan(near);
    expect(camera.aspect).toBe(0.6);
  });

  it('mixes tracking, audio and a wink without mutating tracking and silences VRM on stop', () => {
    const values = new Map<string, number>();
    const vrm = {
      scene: new THREE.Group(),
      humanoid: { getNormalizedBoneNode: () => null },
      expressionManager: {
        setValue: (key: string, value: number) => values.set(key, value),
        getValue: (key: string) => values.get(key),
        resetValues: () => values.clear(),
      },
    } as unknown as VRM;
    const state = { pleasure: 0, arousal: 0, mood: 'neutral', killActive: false };
    const player = new AvatarPerformance();
    player.trigger('wink', 0);
    player.play({ frames: [0.45], frameMs: 20 }, 300);
    const controller = new VrmPerformance();
    const input = createInactiveTrackingFrame('webcam_mediapipe');
    input.active = true;
    for (const tracked of [null, input]) {
      controller.update(vrm, state, tracked, player.sample(300), 1, 0.04);
      expect(values.get('aa')).toBeGreaterThan(0);
      expect(values.get('blinkLeft')).toBeGreaterThan(0.5);
      expect(values.get('blinkRight')).toBe(0);
    }
    expect(input.eyes.blinkLeft).toBe(0);
    controller.update(vrm, { ...state, killActive: true }, input, player.sample(305), 1, 0.04);
    expect(values.get('aa') ?? 0).toBe(0);
    expect(values.get('blink')).toBe(1);
  });
});
