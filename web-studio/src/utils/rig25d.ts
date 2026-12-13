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
  bodyOffsetX: number;
  bodyOffsetY: number;
  breathY: number;
  headBreathY: number;
  breathScaleX: number;
  breathScaleY: number;
  blushAlpha: number;
}

export interface Rig25DState {
  elapsed: number;
  breathPhase: number;
  speechPresence: number;
  smoothedRms: number;
  yaw: SpringAxis;
  pitch: SpringAxis;
  roll: SpringAxis;
  bodyRoll: SpringAxis;
  bodyX: SpringAxis;
  bodyY: SpringAxis;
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
  trackingMode?: boolean;
  bodyLeanX?: number;
  bodyLeanY?: number;
  smileBoost?: number;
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

function smoothApproach(current: number, target: number, tau: number, dt: number): number {
  const safeTau = Math.max(0.001, tau);
  const alpha = 1 - Math.exp(-dt / safeTau);
  return current + (target - current) * alpha;
}

/**
 * Evaluates the asymmetric resting human breathing curve at normalized phase [0..1):
 * ~40% smooth inhale -> gentle crest -> ~60% longer relaxed exhale.
 */
export function humanBreathCurvePhase(phase01: number): number {
  const phase = ((phase01 % 1) + 1) % 1;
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

/**
 * Asymmetric resting human breathing curve in [-1..+1]:
 * ~40% smooth inhale -> gentle crest -> ~60% longer relaxed exhale (4.0s cycle = 15 BPM).
 */
export function humanBreathCurve(seconds: number, cycleSec = 4.0): number {
  return humanBreathCurvePhase(seconds / Math.max(0.1, cycleSec));
}

export function createInitialRig25DState(): Rig25DState {
  return {
    elapsed: 0,
    breathPhase: 0,
    speechPresence: 0,
    smoothedRms: 0,
    yaw: { value: 0, velocity: 0 },
    pitch: { value: 0, velocity: 0 },
    roll: { value: 0, velocity: 0 },
    bodyRoll: { value: 0, velocity: 0 },
    bodyX: { value: 0, velocity: 0 },
    bodyY: { value: 0, velocity: 0 },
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

  // Smooth speech envelope so syllable gaps & pauses never snap breathing or torso motion
  const speechTarget = isSpeaking ? 1 : 0;
  const presenceTau = input.killActive ? 0.12 : speechTarget > state.speechPresence ? 0.14 : 0.55;
  state.speechPresence = clamp(smoothApproach(state.speechPresence, speechTarget, presenceTau, dt), 0, 1);

  const rmsTarget = input.killActive ? 0 : rms;
  const rmsTau = rmsTarget > state.smoothedRms ? 0.12 : 0.28;
  state.smoothedRms = clamp(smoothApproach(state.smoothedRms, rmsTarget, rmsTau, dt), 0, 1);

  // Periodic natural head pose & eye saccade shifts when not overridden
  if (!input.killActive && !input.override) {
    state.nextIdleShiftIn -= dt;
    if (state.nextIdleShiftIn <= 0) {
      const energy = 0.65 + Math.max(0, arousal) * 0.45 + state.speechPresence * 0.18;
      state.idleTarget.yaw = clamp((rng() * 2 - 1) * 0.72 * energy, -0.88, 0.88);
      state.idleTarget.pitch = clamp((rng() * 2 - 1) * 0.38 - pleasure * 0.14, -0.6, 0.55);
      state.idleTarget.roll = clamp((rng() * 2 - 1) * 0.78 * energy, -0.92, 0.92);
      state.nextIdleShiftIn = 2.4 + rng() * 2.8 - state.speechPresence * 0.45;
    }

    state.nextGazeShiftIn -= dt;
    if (state.nextGazeShiftIn <= 0) {
      // While speaking, bias gaze more toward the viewer/camera; while idle, glance around naturally
      const spread = 0.88 - state.speechPresence * 0.40;
      state.idleTarget.gazeX = clamp(
        state.idleTarget.yaw * 0.45 + (rng() * 2 - 1) * spread,
        -1,
        1,
      );
      state.idleTarget.gazeY = clamp((rng() * 2 - 1) * 0.45 - pleasure * 0.1, -0.8, 0.7);
      state.nextGazeShiftIn = 1.2 + rng() * 2.4;
    }
  }

  // Gentle conversational head emphasis driven smoothly by speechPresence & smoothedRms
  if (!input.killActive && state.speechPresence > 0.001) {
    state.speechNodPhase += dt * (3.2 + state.smoothedRms * 1.6) * state.speechPresence;
  }
  const speechNod = Math.sin(state.speechNodPhase) * state.speechPresence * (0.06 + state.smoothedRms * 0.14);
  const speechRoll = Math.cos(state.speechNodPhase * 0.52) * state.speechPresence * (0.05 + state.smoothedRms * 0.10);

  // Resolve target pose (Override > KillSwitch > Pointer Tracking > Organic Idle)
  let targetYaw = state.idleTarget.yaw;
  let targetPitch = state.idleTarget.pitch + speechNod;
  let targetRoll = state.idleTarget.roll + speechRoll;
  let targetGazeX = state.idleTarget.gazeX;
  let targetGazeY = state.idleTarget.gazeY;
  let bodyRollTarget = state.idleTarget.roll * 0.55;

  if (input.killActive) {
    targetYaw = 0;
    targetPitch = 0.28;
    targetRoll = -0.15;
    targetGazeX = 0;
    targetGazeY = 0.2;
    bodyRollTarget = -0.08;
  } else if (input.override) {
    targetYaw = clamp(input.override.yaw ?? 0, -1, 1);
    targetPitch = clamp(input.override.pitch ?? 0, -1, 1);
    targetRoll = clamp(input.override.roll ?? 0, -1, 1);
    targetGazeX = clamp(input.override.gazeX ?? targetYaw * 0.85, -1, 1);
    targetGazeY = clamp(input.override.gazeY ?? targetPitch * 0.65, -1, 1);
    bodyRollTarget = targetRoll * 0.55;
  } else if (input.pointer) {
    const px = clamp(input.pointer.x, -1, 1);
    const py = clamp(input.pointer.y, -1, 1);
    targetYaw = px * 0.82;
    targetPitch = py * 0.55 + speechNod * 0.6;
    targetRoll = px * 0.48 + speechRoll * 0.5;
    targetGazeX = clamp(px * 1.15, -1, 1);
    targetGazeY = clamp(py * 0.95, -1, 1);
    bodyRollTarget = px * 0.35;
  }

  // Integrate springs (faster eye saccades, weighty organic head, grounded torso, trailing hair physics)
  const trackingActive = Boolean(input.trackingMode) && !input.killActive;
  const headStiff = trackingActive ? 175 : input.override ? 160 : 22;
  const headDamp = trackingActive ? 23 : input.override ? 22 : 6.2;
  const effectiveBodyRollTarget = trackingActive
    ? clamp(targetRoll * 0.65 + targetYaw * 0.25, -1, 1)
    : bodyRollTarget;
  state.yaw = stepSpring(state.yaw, targetYaw, headStiff, headDamp, dt);
  state.pitch = stepSpring(state.pitch, targetPitch, headStiff + 6, headDamp + 0.5, dt);
  state.roll = stepSpring(state.roll, targetRoll, headStiff - 3, headDamp - 0.4, dt);
  state.bodyRoll = stepSpring(
    state.bodyRoll,
    effectiveBodyRollTarget,
    trackingActive ? 38 : 6.5,
    trackingActive ? 10.5 : 4.8,
    dt,
  );

  const eyeStiff = trackingActive ? 220 : input.override ? 220 : 95;
  const eyeDamp = trackingActive ? 26 : input.override ? 26 : 13.5;
  state.gazeX = stepSpring(state.gazeX, targetGazeX, eyeStiff, eyeDamp, dt);
  state.gazeY = stepSpring(state.gazeY, targetGazeY, eyeStiff, eyeDamp, dt);

  // Hair lags slightly behind head yaw + roll with under-damped bounce
  const hairTarget = trackingActive
    ? state.yaw.value * 0.8 + state.roll.value * 0.65
    : state.yaw.value * 0.65 + state.roll.value * 0.55;
  state.hairLag = stepSpring(
    state.hairLag,
    hairTarget,
    trackingActive ? 24 : 15,
    trackingActive ? 4.6 : 3.8,
    dt,
  );

  const bodyXTarget = trackingActive
    ? clamp((input.bodyLeanX ?? 0) * 0.85 + state.yaw.value * 0.35, -1.1, 1.1)
    : 0;
  const bodyYTarget = trackingActive
    ? clamp((input.bodyLeanY ?? 0) * 0.75 + state.pitch.value * 0.25, -1.1, 1.1)
    : 0;
  state.bodyX = stepSpring(state.bodyX, bodyXTarget, trackingActive ? 75 : 20, trackingActive ? 15 : 8, dt);
  state.bodyY = stepSpring(state.bodyY, bodyYTarget, trackingActive ? 75 : 20, trackingActive ? 15 : 8, dt);

  // Continuous phase-accumulated human breathing (~15 BPM) so cycle transitions never jump
  const t = input.killActive ? 0 : state.elapsed;
  const breathCycle = 4.1 - Math.max(0, arousal) * 0.45 - state.speechPresence * 0.45;
  if (!input.killActive) {
    state.breathPhase = (state.breathPhase + dt / breathCycle) % 1;
  }
  const chestBreath = input.killActive ? 0 : humanBreathCurvePhase(state.breathPhase);
  const headBreath = input.killActive
    ? 0
    : humanBreathCurvePhase(state.breathPhase - 0.28 / breathCycle);
  const energyScale = 1 + Math.max(0, arousal) * 0.25 + state.speechPresence * 0.10;

  // Subtle multi-harmonic organic drift so idle feels calm & alive, never frozen or twitchy
  const driftScale = trackingActive ? 0.25 : 1.0;
  const microRoll = input.killActive
    ? 0
    : (Math.sin(t * 0.52) * 0.85 + Math.sin(t * 0.23) * 0.45) * driftScale;
  const microPitch = input.killActive ? 0 : -headBreath * 0.055 * driftScale;

  const breathY = -chestBreath * 3.8 * energyScale;
  const headBreathY = -headBreath * 4.4 * energyScale;
  const breathScaleX = 1 + chestBreath * 0.0042 * energyScale;
  const breathScaleY = 1 + chestBreath * 0.0085 * energyScale;
  const bodyOffsetX = input.killActive
    ? 0
    : trackingActive
      ? clamp(state.bodyX.value * 38, -44, 44)
      : 0;
  const bodyOffsetY = input.killActive
    ? 0
    : trackingActive
      ? clamp(state.bodyY.value * 24, -26, 26)
      : 0;

  const smileBonus = trackingActive ? clamp(input.smileBoost ?? 0, 0, 1) * 0.24 : 0;
  const blushAlpha = input.killActive
    ? 0
    : clamp((pleasure - 0.15) * 0.55 + state.speechPresence * 0.08 + smileBonus, 0, 0.45);

  const rollDeg = trackingActive
    ? clamp(state.roll.value * 14.5 + state.yaw.value * 2.0 + microRoll, -16.0, 16.0)
    : clamp(state.roll.value * 6.8 + microRoll, -9.5, 9.5);
  const hairLagX = trackingActive
    ? clamp(-state.hairLag.value * 9.5, -11, 11)
    : clamp(-state.hairLag.value * 7.5, -10, 10);
  const hairLagDeg = trackingActive
    ? clamp(state.hairLag.value * 5.8 + microRoll * 0.4, -7.2, 7.2)
    : clamp(state.hairLag.value * 4.5 + microRoll * 0.4, -6.5, 6.5);
  const bodyRollDeg = trackingActive
    ? clamp(state.bodyRoll.value * 4.8 + Math.sin(t * 0.48) * 0.55 * driftScale, -6.8, 6.8)
    : clamp(state.bodyRoll.value * 1.35 + Math.sin(t * 0.48) * 0.55 * driftScale, -3.2, 3.2);

  return {
    yaw: clamp(state.yaw.value, -1.1, 1.1),
    pitch: clamp(state.pitch.value + microPitch, -1.1, 1.1),
    rollDeg,
    gazeX: clamp(state.gazeX.value, -1.1, 1.1),
    gazeY: clamp(state.gazeY.value, -1.1, 1.1),
    hairLagX,
    hairLagDeg,
    bodyRollDeg,
    bodyOffsetX,
    bodyOffsetY,
    breathY,
    headBreathY,
    breathScaleX,
    breathScaleY,
    blushAlpha,
  };
}
