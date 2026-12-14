import * as THREE from 'three';
import { VRM } from '@pixiv/three-vrm';
import type { PerformanceFrame } from './avatarPerformance';
import type { FaceTrackingFrame } from '../types/yuna';

interface MToonLikeMaterial extends THREE.Material {
  color?: THREE.Color;
  emissive?: THREE.Color;
  emissiveIntensity?: number;
  shadeColorFactor?: THREE.Color;
  shadingShiftFactor?: number;
  shadingToonyFactor?: number;
  giEqualizationFactor?: number;
  matcapFactor?: THREE.Color;
  parametricRimColorFactor?: THREE.Color;
  rimLightingMixFactor?: number;
  parametricRimFresnelPowerFactor?: number;
  parametricRimLiftFactor?: number;
  outlineColorFactor?: THREE.Color;
}

function isMToonLike(mat: THREE.Material): mat is MToonLikeMaterial {
  const m = mat as MToonLikeMaterial;
  return Boolean(m.shadeColorFactor && m.parametricRimColorFactor);
}

/**
 * Calibrated anime-studio 4-point lighting rig replacing flat grey bounce with
 * warm porcelain-peach fill, directional key light, and soft violet rim separation.
 */
export function setupAnimeVrmLighting(scene: THREE.Scene): void {
  const hemi = new THREE.HemisphereLight(0xfffcf8, 0xf2e6de, 0.92);
  scene.add(hemi);

  const key = new THREE.DirectionalLight(0xfffaf2, 0.9);
  key.position.set(-1.4, 2.4, 3.6);
  scene.add(key);

  const rim = new THREE.DirectionalLight(0xfff6ee, 0.25);
  rim.position.set(2.0, 2.0, -2.2);
  scene.add(rim);

  const eyeFill = new THREE.DirectionalLight(0xffffff, 0.22);
  eyeFill.position.set(1.4, 1.4, 3.0);
  scene.add(eyeFill);
}

/**
 * Tune VRM MToon materials at load time (zero extra textures or VRAM) for clean,
 * natural warm skin, rich hair depth without plastic rim glow, and balanced studio tones.
 */
export function enhanceVrmLookDev(vrm: VRM): void {
  vrm.scene.traverse((obj) => {
    const mesh = obj as THREE.Mesh;
    if (!mesh.isMesh || !mesh.material) return;
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];

    for (const rawMat of mats) {
      if (!isMToonLike(rawMat)) continue;
      const name = rawMat.name.toLowerCase();

      if (name.includes('eyeiris')) {
        rawMat.color?.setRGB(1.04, 1.08, 1.08);
        rawMat.emissive?.setRGB(0.02, 0.06, 0.07);
        if (typeof rawMat.emissiveIntensity === 'number') {
          rawMat.emissiveIntensity = 0.5;
        }
      } else if (name.includes('eyehighlight')) {
        rawMat.color?.setRGB(1.12, 1.12, 1.12);
        rawMat.emissive?.setRGB(0.18, 0.2, 0.22);
        if (typeof rawMat.emissiveIntensity === 'number') {
          rawMat.emissiveIntensity = 0.7;
        }
      } else if (name.includes('eyewhite')) {
        rawMat.color?.setRGB(1.0, 1.0, 1.0);
        rawMat.shadeColorFactor?.setRGB(0.92, 0.91, 0.94);
      } else if (name.includes('_skin') || name.includes('face_') || name.includes('body_')) {
        rawMat.color?.setRGB(1.01, 0.98, 0.96);
        rawMat.shadeColorFactor?.setRGB(0.92, 0.76, 0.74);
        rawMat.parametricRimColorFactor?.setRGB(0.06, 0.05, 0.05);
        rawMat.parametricRimFresnelPowerFactor = 12.0;
        rawMat.parametricRimLiftFactor = 0.0;
        rawMat.rimLightingMixFactor = 0.5;
        rawMat.shadingToonyFactor = 0.8;
        if (name.includes('face')) {
          rawMat.shadingShiftFactor = 0.45;
        }
        rawMat.giEqualizationFactor = 0.82;
        rawMat.outlineColorFactor?.setRGB(0.26, 0.19, 0.19);
      } else if (name.includes('hair')) {
        rawMat.color?.setRGB(1.0, 0.98, 1.02);
        if (name.includes('hairback')) {
          rawMat.shadeColorFactor?.setRGB(0.62, 0.56, 0.74);
        } else {
          rawMat.shadeColorFactor?.setRGB(0.78, 0.74, 0.88);
        }
        rawMat.parametricRimColorFactor?.setRGB(0.14, 0.12, 0.2);
        rawMat.parametricRimFresnelPowerFactor = 7.5;
        rawMat.parametricRimLiftFactor = 0.02;
        rawMat.rimLightingMixFactor = 0.6;
        rawMat.matcapFactor?.setRGB(0.95, 0.93, 0.98);
      } else if (
        name.includes('onepiece') ||
        name.includes('tops') ||
        name.includes('cloth') ||
        name.includes('shoes')
      ) {
        rawMat.color?.setRGB(1.0, 1.0, 1.02);
        rawMat.shadeColorFactor?.setRGB(0.84, 0.84, 0.9);
        rawMat.parametricRimColorFactor?.setRGB(0.08, 0.08, 0.12);
        rawMat.parametricRimFresnelPowerFactor = 8.0;
        rawMat.parametricRimLiftFactor = 0.02;
        rawMat.rimLightingMixFactor = 0.5;
      }

      rawMat.needsUpdate = true;
    }
  });
}

function rotateVrmBone(
  vrm: VRM,
  name: Parameters<NonNullable<VRM['humanoid']>['getNormalizedBoneNode']>[0],
  x: number,
  y: number,
  z: number
) {
  const bone = vrm.humanoid?.getNormalizedBoneNode(name);
  if (bone) {
    bone.rotation.set(x, y, z);
  }
}

function lerpVrmBone(
  vrm: VRM,
  name: Parameters<NonNullable<VRM['humanoid']>['getNormalizedBoneNode']>[0],
  tx: number,
  ty: number,
  tz: number,
  alpha: number
) {
  const bone = vrm.humanoid?.getNormalizedBoneNode(name);
  if (bone) {
    bone.rotation.x += (tx - bone.rotation.x) * alpha;
    bone.rotation.y += (ty - bone.rotation.y) * alpha;
    bone.rotation.z += (tz - bone.rotation.z) * alpha;
  }
}

function clampUnit(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.max(min, Math.min(max, value));
}

function lerpVrmExpr(
  em: NonNullable<VRM['expressionManager']>,
  name: string,
  target: number,
  alpha: number
) {
  const cur = em.getValue(name) ?? 0;
  em.setValue(name, cur + (target - cur) * alpha);
}

/**
 * Natural relaxed 3/4VTuber stance with soft breathing sway and expressive head tilt
 * replacing stiff passport-style alignment.
 */
export function applyNaturalIdlePose(vrm: VRM, t: number): void {
  vrm.scene.position.x += (0 - vrm.scene.position.x) * 0.08;
  vrm.scene.position.y += (0 - vrm.scene.position.y) * 0.08;
  rotateVrmBone(vrm, 'spine', Math.sin(t * 1.45) * 0.008, 0.04, Math.sin(t * 0.5) * 0.012);
  rotateVrmBone(
    vrm,
    'chest',
    Math.sin(t * 1.45) * 0.011,
    Math.sin(t * 0.35) * 0.015 + 0.025,
    -Math.sin(t * 0.5) * 0.006
  );
  rotateVrmBone(vrm, 'neck', 0, 0, 0);
  rotateVrmBone(
    vrm,
    'head',
    0.025 + Math.sin(t * 0.66) * 0.02,
    -0.065 + Math.sin(t * 0.36) * 0.034,
    0.038 + Math.sin(t * 0.52) * 0.022
  );
  rotateVrmBone(vrm, 'leftEye', 0, 0, 0);
  rotateVrmBone(vrm, 'rightEye', 0, 0, 0);
  rotateVrmBone(vrm, 'leftUpperArm', -0.06, 0.04, -1.39 + Math.sin(t * 0.76) * 0.013);
  rotateVrmBone(vrm, 'rightUpperArm', -0.08, -0.04, 1.41 + Math.sin(t * 0.76 + 1) * 0.013);
  rotateVrmBone(vrm, 'leftLowerArm', -0.22, -0.1, -0.08);
  rotateVrmBone(vrm, 'rightLowerArm', -0.22, 0.1, 0.08);
}

/**
 * Drive Yuna's 3D VRM skeleton (neck/head/chest/spine + eye bones) and VRM 1.0
 * expressions (independent blinkLeft/blinkRight, 5 vowels, smile/brow/frown) from webcam tracking.
 */
export function applyTrackedVrmPose(
  vrm: VRM,
  frame: FaceTrackingFrame,
  t: number,
  dt: number
): void {
  const safeDt = clampUnit(dt, 0.001, 0.08);
  const boneAlpha = 1 - Math.exp(-safeDt * 24);
  const exprAlpha = 1 - Math.exp(-safeDt * 28);
  const yaw = clampUnit(frame.head.yaw, -1, 1);
  const pitch = clampUnit(frame.head.pitch, -1, 1);
  const roll = clampUnit(frame.head.roll, -1, 1);
  const leanX = clampUnit(frame.head.x, -1, 1);
  const leanY = clampUnit(frame.head.y, -1, 1);
  const gazeX = clampUnit(frame.eyes.gazeX, -1, 1);
  const gazeY = clampUnit(frame.eyes.gazeY, -1, 1);

  vrm.scene.position.x += (leanX * 0.042 - vrm.scene.position.x) * boneAlpha;
  vrm.scene.position.y += (-leanY * 0.025 - vrm.scene.position.y) * boneAlpha;

  lerpVrmBone(
    vrm,
    'spine',
    Math.sin(t * 1.45) * 0.005 + pitch * 0.04,
    yaw * 0.06,
    -roll * 0.05 + Math.sin(t * 0.5) * 0.004,
    boneAlpha
  );
  lerpVrmBone(
    vrm,
    'chest',
    Math.sin(t * 1.45) * 0.008 + pitch * 0.07,
    yaw * 0.10,
    -roll * 0.09,
    boneAlpha
  );
  lerpVrmBone(vrm, 'neck', pitch * 0.16, yaw * 0.18, -roll * 0.16, boneAlpha);
  lerpVrmBone(vrm, 'head', pitch * 0.34, yaw * 0.38, -roll * 0.32, boneAlpha);

  lerpVrmBone(vrm, 'leftEye', gazeY * 0.22, gazeX * 0.28, 0, boneAlpha);
  lerpVrmBone(vrm, 'rightEye', gazeY * 0.22, gazeX * 0.28, 0, boneAlpha);

  rotateVrmBone(vrm, 'leftUpperArm', -0.06, 0.04, -1.39 + Math.sin(t * 0.76) * 0.01);
  rotateVrmBone(vrm, 'rightUpperArm', -0.08, -0.04, 1.41 + Math.sin(t * 0.76 + 1) * 0.01);
  rotateVrmBone(vrm, 'leftLowerArm', -0.22, -0.1, -0.08);
  rotateVrmBone(vrm, 'rightLowerArm', -0.22, 0.1, 0.08);

  const em = vrm.expressionManager;
  if (em) {
    const aaVal = clampUnit(frame.mouth.aa * 0.62, 0, 0.62);
    const happyScale = 1 - aaVal * 0.4;
    em.setValue('blink', 0);
    lerpVrmExpr(em, 'blinkLeft', clampUnit(frame.eyes.blinkLeft, 0, 1), exprAlpha);
    lerpVrmExpr(em, 'blinkRight', clampUnit(frame.eyes.blinkRight, 0, 1), exprAlpha);
    lerpVrmExpr(em, 'aa', aaVal, exprAlpha);
    lerpVrmExpr(em, 'ih', clampUnit(frame.mouth.ih * 0.48, 0, 0.48), exprAlpha);
    lerpVrmExpr(em, 'ou', clampUnit(frame.mouth.ou * 0.48, 0, 0.48), exprAlpha);
    lerpVrmExpr(em, 'ee', clampUnit(frame.mouth.ee * 0.42, 0, 0.42), exprAlpha);
    lerpVrmExpr(em, 'oh', clampUnit(frame.mouth.oh * 0.48, 0, 0.48), exprAlpha);
    lerpVrmExpr(em, 'happy', clampUnit(frame.expressions.smile * 0.55 * happyScale, 0, 0.55), exprAlpha);
    lerpVrmExpr(em, 'surprised', clampUnit(frame.expressions.browUp * 0.6, 0, 0.6), exprAlpha);
    lerpVrmExpr(em, 'angry', clampUnit(frame.expressions.browDown * 0.6, 0, 0.6), exprAlpha);
    lerpVrmExpr(em, 'sad', clampUnit(frame.expressions.frown * 0.55, 0, 0.55), exprAlpha);
    em.setValue('relaxed', 0.04);
  }
}

export function frameVrmCamera(camera: THREE.PerspectiveCamera, mode: 'portrait' | 'full', aspect: number) {
  camera.aspect = aspect;
  if (mode === 'full') {
    camera.position.set(0.04, 0.9, Math.max(3.6, 2.3 / Math.max(0.45, aspect)));
    camera.lookAt(0, 0.86, 0);
  } else {
    camera.position.set(0.01, 1.38, Math.max(1.27, 0.92 / Math.max(0.45, aspect)));
    camera.lookAt(0, 1.33, 0);
  }
  camera.updateProjectionMatrix();
}

interface AvatarState {
  killActive: boolean;
  pleasure: number;
  arousal: number;
  mood: string;
}

// One controller per mounted VRM. Stage and Studio mix the same live input and idle animation.
export class VrmPerformance {
  private blinkTimer = 0;
  private blinkRemaining = 0;

  get blinking() {
    return this.blinkRemaining > 0;
  }

  update(vrm: VRM, state: AvatarState, tracked: FaceTrackingFrame | null,
    frame: PerformanceFrame, elapsed: number, dt: number) {
    const { killActive, pleasure, arousal, mood } = state;
    const { motion, rms, viseme } = frame;
    const t = killActive ? 0 : elapsed;
    const mouth = Math.min(1, Math.max(rms * 1.45, motion.surprise * 0.46));
    if (tracked && !killActive) {
      this.blinkRemaining = 0;
      applyTrackedVrmPose(vrm, frame.active ? {
        ...tracked,
        head: { ...tracked.head, pitch: tracked.head.pitch + motion.pitch, roll: tracked.head.roll + motion.roll },
        eyes: { ...tracked.eyes, blinkLeft: Math.max(tracked.eyes.blinkLeft, motion.wink), gazeY: tracked.eyes.gazeY + motion.gazeY },
        mouth: { ...tracked.mouth, [viseme]: Math.max(tracked.mouth[viseme], mouth) },
        expressions: { ...tracked.expressions, smile: Math.max(tracked.expressions.smile, motion.smile),
          browUp: Math.max(tracked.expressions.browUp, motion.surprise) },
      } : tracked, t, dt);
      return;
    }

    let blink = 0;
    if (killActive) {
      this.blinkRemaining = this.blinkTimer = 0;
    } else {
      this.blinkTimer += dt;
      if (this.blinkRemaining > 0) {
        this.blinkRemaining = Math.max(0, this.blinkRemaining - dt);
        blink = Math.sin((1 - this.blinkRemaining / 0.14) * Math.PI);
      } else if (this.blinkTimer >= 4 - arousal * 1.1) {
        this.blinkTimer = 0;
        this.blinkRemaining = 0.14;
      }
    }

    applyNaturalIdlePose(vrm, t);
    const em = vrm.expressionManager;
    if (killActive) {
      em?.resetValues();
      em?.setValue('blink', 1);
      return;
    }
    const head = vrm.humanoid.getNormalizedBoneNode('head');
    if (head) {
      head.rotation.x += motion.pitch * 0.48 + Math.sin(t * 7) * rms * 0.08;
      head.rotation.z -= motion.roll * 0.35;
    }
    for (const eye of ['leftEye', 'rightEye'] as const) {
      rotateVrmBone(vrm, eye, motion.gazeY * 0.22, 0, 0);
    }
    if (!em) return;
    const alpha = 1 - Math.exp(-dt * 28);
    const happy = Math.max(motion.smile * 0.55, 0.04 + Math.max(0, pleasure - 0.15) * 0.42);
    lerpVrmExpr(em, 'happy', happy * (1 - mouth * 0.35), alpha);
    em.setValue('relaxed', 0.08);
    em.setValue('surprised', Math.max(motion.surprise * 0.65, mood === 'curious' ? Math.max(0, arousal) * 0.32 : 0));
    em.setValue('sad', Math.max(0, -pleasure) * 0.3);
    em.setValue('blinkLeft', motion.wink * (1 - blink));
    em.setValue('blinkRight', 0);
    em.setValue('blink', blink);
    for (const shape of ['aa', 'ih', 'ou', 'ee', 'oh'] as const) {
      const weight = shape === viseme ? mouth * 0.62 : 0;
      lerpVrmExpr(em, shape, Math.max(weight, shape === 'oh' ? motion.surprise * 0.22 : 0), alpha);
    }
    em.setValue('angry', 0);
  }
}

/**
 * Attach lightweight procedural 3D streamer accessories directly to Yuna's VRM bones
 * (0 extra textures/VRAM): a slim velvet choker with a PRISMA star crystal pendant on the neck,
 * and sleek obsidian-lavender osu! gaming headphones arching cleanly over the head.
 */
export function attachYunaAccessories(vrm: VRM): void {
  const neckBone = vrm.humanoid?.getNormalizedBoneNode('neck');
  const headBone = vrm.humanoid?.getNormalizedBoneNode('head');

  const darkMetal = new THREE.MeshStandardMaterial({
    color: 0x242133,
    roughness: 0.42,
    metalness: 0.35,
  });
  const silverAccent = new THREE.MeshStandardMaterial({
    color: 0xd9d4eb,
    roughness: 0.25,
    metalness: 0.72,
  });
  const cushionMat = new THREE.MeshStandardMaterial({
    color: 0x1b1826,
    roughness: 0.78,
    metalness: 0.08,
  });
  const ledLavender = new THREE.MeshBasicMaterial({
    color: 0xb79eeb,
  });
  const crystalAqua = new THREE.MeshStandardMaterial({
    color: 0x8be9de,
    emissive: 0x3ba89e,
    emissiveIntensity: 0.55,
    roughness: 0.18,
    metalness: 0.2,
  });

  if (neckBone && !neckBone.getObjectByName('yuna_choker_group')) {
    const chokerGroup = new THREE.Group();
    chokerGroup.name = 'yuna_choker_group';
    // Sit neatly around mid-lower neck without clipping skin
    chokerGroup.position.set(0, 0.018, 0.004);

    const band = new THREE.Mesh(new THREE.TorusGeometry(0.046, 0.0055, 10, 32), darkMetal);
    band.rotation.x = Math.PI / 2;
    chokerGroup.add(band);

    const clasp = new THREE.Mesh(new THREE.TorusGeometry(0.006, 0.0016, 8, 16), silverAccent);
    clasp.position.set(0, -0.006, 0.047);
    chokerGroup.add(clasp);

    const crystal = new THREE.Mesh(new THREE.OctahedronGeometry(0.0095, 0), crystalAqua);
    crystal.scale.set(0.85, 1.25, 0.5);
    crystal.position.set(0, -0.018, 0.049);
    chokerGroup.add(crystal);

    neckBone.add(chokerGroup);
  }

  if (headBone && !headBone.getObjectByName('yuna_headphones_group')) {
    const hpGroup = new THREE.Group();
    hpGroup.name = 'yuna_headphones_group';
    // Centered relative to VRM head bone; arched cleanly outside Yuna's violet bob silhouette
    hpGroup.position.set(0, 0.095, -0.006);

    // Slim ergonomic headband arch (top half torus)
    const arch = new THREE.Mesh(
      new THREE.TorusGeometry(0.118, 0.009, 12, 36, Math.PI * 0.94),
      darkMetal
    );
    arch.rotation.z = Math.PI * 0.03;
    arch.position.set(0, 0.016, 0);
    hpGroup.add(arch);

    // Subtle silver inner headband highlight
    const innerArch = new THREE.Mesh(
      new THREE.TorusGeometry(0.112, 0.0032, 8, 32, Math.PI * 0.86),
      silverAccent
    );
    innerArch.rotation.z = Math.PI * 0.07;
    innerArch.position.set(0, 0.016, 0);
    hpGroup.add(innerArch);

    // Left & right earcups positioned cleanly outside hair/ears
    for (const side of [-1, 1] as const) {
      const cupGroup = new THREE.Group();
      cupGroup.position.set(side * 0.116, -0.004, 0.002);
      cupGroup.rotation.z = side * 0.08;

      const slider = new THREE.Mesh(new THREE.CylinderGeometry(0.0045, 0.0045, 0.028, 10), silverAccent);
      slider.position.set(0, 0.024, 0);
      cupGroup.add(slider);

      const cushion = new THREE.Mesh(new THREE.CylinderGeometry(0.034, 0.034, 0.016, 24), cushionMat);
      cushion.rotation.z = Math.PI / 2;
      cushion.position.set(-side * 0.006, 0, 0);
      cupGroup.add(cushion);

      const shell = new THREE.Mesh(new THREE.CylinderGeometry(0.030, 0.034, 0.018, 24), darkMetal);
      shell.rotation.z = Math.PI / 2;
      shell.position.set(side * 0.007, 0, 0);
      cupGroup.add(shell);

      const ledRing = new THREE.Mesh(new THREE.TorusGeometry(0.021, 0.0026, 8, 28), ledLavender);
      ledRing.rotation.y = Math.PI / 2;
      ledRing.position.set(side * 0.0165, 0, 0);
      cupGroup.add(ledRing);

      hpGroup.add(cupGroup);
    }

    headBone.add(hpGroup);
  }
}
