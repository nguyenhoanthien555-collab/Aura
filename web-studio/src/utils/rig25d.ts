export interface SpringAxis {
  value: number;
  velocity: number;
}

export interface Rig25DTargets {
  yaw: number;    // -1 (look left) .. +1 (look right)
  pitch: number;  // -1 (look up)   .. +1 (look down / nod)
  roll: number;   // -1 (tilt left) .. +1 (tilt right)
  gazeX: number;  // -1 .. +1
  gazeY: number;  // -1 .. +1
}

export interface Rig25DPose {
  yaw: number;
  pitch: number;
  rollDeg: number;
  gazeX: number;
  gazeY: number;
  hairLagX: number;
  hairLagDeg: number;
  bodyRollDeg: number;
  breathY: number;
  headBreathY: number;
  breathScaleX: number;
  breathScaleY: number;
  blushAlpha: number;
}

export interface Rig25DState {
  elapsed: number;
  yaw: SpringAxis;
  pitch: SpringAxis;
  roll: SpringAxis;
  gazeX: SpringAxis;
  gazeY: SpringAxis;
  hairLag: SpringAxis;
  idleTarget: Rig25DTargets;
  nextIdleShiftIn: number;
  nextGazeShiftIn: number;
  speechNodPhase: number;
}

export interface Rig25DInput {
  dt: number;
  pleasure: number;
  arousal: number;
  rms: number;
  killActive: boolean;
  pointer?: { x: number; y: number } | null;
  override?: Partial<Rig25DTargets> | null;
}

export function clamp(v: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, v));
}

/**
 * 2nd-order critically/under-damped spring integrator for natural Live2D-like inertia.
 */
export function stepSpring(
  axis: SpringAxis,
  target: number,
  stiffness: number,
  damping: number,
  dt: number,
): SpringAxis {
  const safeDt = clamp(dt, 0.001, 0.05);
  const force = (target - axis.value) * stiffness;
  const nextVel = (axis.velocity + force * safeDt) * Math.exp(-damping * safeDt);
  const nextVal = axis.value + nextVel * safeDt;
  return {
    value: Number.isFinite(nextVal) ? nextVal : target,
    velocity: Number.isFinite(nextVel) ? nextVel : 0,
  };
}

/**
 * Asymmetric resting human breathing curve in [-1..+1]:
 * ~40% smooth inhale -> gentle crest -> ~60% longer relaxed exhale (4.0s cycle = 15 BPM).
 */
export function humanBreathCurve(seconds: number, cycleSec = 4.0): number {
  const phase = ((seconds % cycleSec) + cycleSec) % cycleSec / cycleSec;
  if (phase < 0.40) {
    // Smooth cubic ease-in-out inhale (-1 -> +1)
    const u = phase / 0.40;
    const eased = u * u * (3 - 2 * u);
    return -1 + 2 * eased;
  }
  // Longer relaxed exhale (+1 -> -1) with gentle tail settle
  const u = (phase - 0.40) / 0.60;
  const eased = 1 - Math.pow(1 - u, 2.2);
  return 1 - 2 * eased;
}

export function createInitialRig25DState(): Rig25DState {
  return {
    elapsed: 0,
    yaw: { value: 0, velocity: 0 },
    pitch: { value: 0, velocity: 0 },
    roll: { value: 0, velocity: 0 },
    gazeX: { value: 0, velocity: 0 },
    gazeY: { value: 0, velocity: 0 },
    hairLag: { value: 0, velocity: 0 },
    idleTarget: { yaw: 0.12, pitch: -0.04, roll: 0.18, gazeX: 0.08, gazeY: -0.02 },
    nextIdleShiftIn: 2.6,
    nextGazeShiftIn: 1.8,
    speechNodPhase: 0,
  };
}

/**
 * Advances the 2.5D Live2D-style rig simulation by `dt` seconds and returns
 * the resolved multi-layer transform parameters for the current frame.
 */
export function stepRig25D(
  state: Rig25DState,
  input: Rig25DInput,
  rng: () => number = Math.random,
): Rig25DPose {
  const dt = clamp(input.dt, 0.001, 0.05);
  state.elapsed += dt;

  const pleasure = clamp(input.pleasure, -1, 1);
  const arousal = clamp(input.arousal, -1, 1);
  const rms = clamp(input.rms, 0, 1);
  const isSpeaking = !input.killActive && rms >= 0.08;

  // Periodic natural head pose & eye saccade shifts when not overridden
  if (!input.killActive && !input.override) {
    state.nextIdleShiftIn -= dt;
    if (state.nextIdleShiftIn <= 0) {
      const energy = 0.65 + Math.max(0, arousal) * 0.45 + (isSpeaking ? 0.25 : 0);
      state.idleTarget.yaw = clamp((rng() * 2 - 1) * 0.72 * energy, -0.88, 0.88);
      state.idleTarget.pitch = clamp((rng() * 2 - 1) * 0.38 - pleasure * 0.14, -0.6, 0.55);
      state.idleTarget.roll = clamp((rng() * 2 - 1) * 0.78 * energy, -0.92, 0.92);
      state.nextIdleShiftIn = 2.4 + rng() * 2.8 - (isSpeaking ? 0.6 : 0);
    }

    state.nextGazeShiftIn -= dt;
    if (state.nextGazeShiftIn <= 0) {
      // While speaking, bias gaze more toward the viewer/camera; while idle, glance around naturally
      const spread = isSpeaking ? 0.48 : 0.88;
      state.idleTarget.gazeX = clamp(
        state.idleTarget.yaw * 0.45 + (rng() * 2 - 1) * spread,
        -1,
        1,
      );
      state.idleTarget.gazeY = clamp((rng() * 2 - 1) * 0.45 - pleasure * 0.1, -0.8, 0.7);
      state.nextGazeShiftIn = 1.2 + rng() * 2.4;
    }
  }

  // Speech-driven lively nod & head emphasis
  if (isSpeaking) {
    state.speechNodPhase += dt * (7.5 + rms * 5.0);
  }
  const speechNod = isSpeaking ? Math.sin(state.speechNodPhase) * (0.14 + rms * 0.36) : 0;
  const speechRoll = isSpeaking ? Math.cos(state.speechNodPhase * 0.55) * (0.12 + rms * 0.22) : 0;

  // Resolve target pose (Override > KillSwitch > Pointer Tracking > Organic Idle)
  let targetYaw = state.idleTarget.yaw;
  let targetPitch = state.idleTarget.pitch + speechNod;
  let targetRoll = state.idleTarget.roll + speechRoll;
  let targetGazeX = state.idleTarget.gazeX;
  let targetGazeY = state.idleTarget.gazeY;

  if (input.killActive) {
    targetYaw = 0;
    targetPitch = 0.28;
    targetRoll = -0.15;
    targetGazeX = 0;
    targetGazeY = 0.2;
  } else if (input.override) {
    targetYaw = clamp(input.override.yaw ?? 0, -1, 1);
    targetPitch = clamp(input.override.pitch ?? 0, -1, 1);
    targetRoll = clamp(input.override.roll ?? 0, -1, 1);
    targetGazeX = clamp(input.override.gazeX ?? targetYaw * 0.85, -1, 1);
    targetGazeY = clamp(input.override.gazeY ?? targetPitch * 0.65, -1, 1);
  } else if (input.pointer) {
    const px = clamp(input.pointer.x, -1, 1);
    const py = clamp(input.pointer.y, -1, 1);
    targetYaw = px * 0.82;
    targetPitch = py * 0.55 + speechNod * 0.6;
    targetRoll = px * 0.48 + speechRoll * 0.5;
    targetGazeX = clamp(px * 1.15, -1, 1);
    targetGazeY = clamp(py * 0.95, -1, 1);
  }

  // Integrate springs (faster eye saccades, weighty organic head, trailing hair physics)
  const headStiff = input.override ? 160 : 22;
  const headDamp = input.override ? 22 : 6.2;
  state.yaw = stepSpring(state.yaw, targetYaw, headStiff, headDamp, dt);
  state.pitch = stepSpring(state.pitch, targetPitch, headStiff + 6, headDamp + 0.5, dt);
  state.roll = stepSpring(state.roll, targetRoll, headStiff - 3, headDamp - 0.4, dt);

  const eyeStiff = input.override ? 220 : 95;
  const eyeDamp = input.override ? 26 : 13.5;
  state.gazeX = stepSpring(state.gazeX, targetGazeX, eyeStiff, eyeDamp, dt);
  state.gazeY = stepSpring(state.gazeY, targetGazeY, eyeStiff, eyeDamp, dt);

  // Hair lags slightly behind head yaw + roll with under-damped bounce
  const hairTarget = state.yaw.value * 0.65 + state.roll.value * 0.55;
  state.hairLag = stepSpring(state.hairLag, hairTarget, 15, 3.8, dt);

  // Asymmetric human breathing (~15 BPM) with phase-lagged head float & subtle chest expansion
  const t = input.killActive ? 0 : state.elapsed;
  const breathCycle = isSpeaking ? 3.2 : 4.1 - Math.max(0, arousal) * 0.55;
  const chestBreath = input.killActive ? 0 : humanBreathCurve(t, breathCycle);
  const headBreath = input.killActive ? 0 : humanBreathCurve(t - 0.28, breathCycle);
  const energyScale = 1 + Math.max(0, arousal) * 0.3 + (isSpeaking ? 0.18 : 0);

  // Subtle multi-harmonic organic drift so idle feels calm & alive, never frozen or twitchy
  const microRoll = input.killActive ? 0 : Math.sin(t * 0.52) * 0.85 + Math.sin(t * 0.23) * 0.45;
  const microPitch = input.killActive ? 0 : -headBreath * 0.055;

  const breathY = -chestBreath * 3.8 * energyScale;
  const headBreathY = -headBreath * 4.4 * energyScale;
  const breathScaleX = 1 + chestBreath * 0.0042 * energyScale;
  const breathScaleY = 1 + chestBreath * 0.0085 * energyScale;

  const blushAlpha = input.killActive
    ? 0
    : clamp((pleasure - 0.15) * 0.55 + (isSpeaking ? 0.08 : 0), 0, 0.38);

  return {
    yaw: clamp(state.yaw.value, -1.1, 1.1),
    pitch: clamp(state.pitch.value + microPitch, -1.1, 1.1),
    rollDeg: clamp(state.roll.value * 6.8 + microRoll, -9.5, 9.5),
    gazeX: clamp(state.gazeX.value, -1.1, 1.1),
    gazeY: clamp(state.gazeY.value, -1.1, 1.1),
    hairLagX: clamp(-state.hairLag.value * 7.5, -10, 10),
    hairLagDeg: clamp(state.hairLag.value * 4.5 + microRoll * 0.4, -6.5, 6.5),
    bodyRollDeg: clamp(state.roll.value * 1.55 + Math.sin(t * 0.58) * 0.65, -3.2, 3.2),
    breathY,
    headBreathY,
    breathScaleX,
    breathScaleY,
    blushAlpha,
  };
}
