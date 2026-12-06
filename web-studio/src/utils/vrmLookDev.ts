import * as THREE from 'three';
import { VRM } from '@pixiv/three-vrm';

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
  const hemi = new THREE.HemisphereLight(0xfff6fa, 0xe4c2d6, 0.96);
  scene.add(hemi);

  const key = new THREE.DirectionalLight(0xfff3ea, 0.96);
  key.position.set(-1.6, 2.5, 3.8);
  scene.add(key);

  const rim = new THREE.DirectionalLight(0xd4bcff, 0.72);
  rim.position.set(2.4, 2.2, -2.5);
  scene.add(rim);

  const eyeFill = new THREE.DirectionalLight(0xf0f7ff, 0.28);
  eyeFill.position.set(1.5, 1.3, 3.2);
  scene.add(eyeFill);
}

/**
 * Tune VRM MToon materials at load time (zero extra textures or VRAM) for balanced
 * porcelain-peach skin (preserving nose/blush detail), glossy amethyst hair, jewel eyes, and sleek indigo fabric.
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
        rawMat.color?.setRGB(1.08, 1.15, 1.15);
        rawMat.emissive?.setRGB(0.05, 0.16, 0.18);
        if (typeof rawMat.emissiveIntensity === 'number') {
          rawMat.emissiveIntensity = 0.75;
        }
      } else if (name.includes('eyehighlight')) {
        rawMat.color?.setRGB(1.22, 1.22, 1.22);
        rawMat.emissive?.setRGB(0.35, 0.42, 0.48);
        if (typeof rawMat.emissiveIntensity === 'number') {
          rawMat.emissiveIntensity = 1.0;
        }
      } else if (name.includes('eyewhite')) {
        rawMat.color?.setRGB(1.01, 1.0, 1.02);
        rawMat.shadeColorFactor?.setRGB(0.90, 0.88, 0.95);
      } else if (name.includes('_skin') || name.includes('face_') || name.includes('body_')) {
        rawMat.color?.setRGB(0.99, 0.93, 0.92);
        rawMat.shadeColorFactor?.setRGB(0.94, 0.69, 0.75);
        rawMat.parametricRimColorFactor?.setRGB(0.32, 0.24, 0.42);
        rawMat.parametricRimFresnelPowerFactor = 6.0;
        rawMat.parametricRimLiftFactor = 0.05;
        rawMat.rimLightingMixFactor = 0.75;
        rawMat.shadingToonyFactor = 0.75;
        if (name.includes('face')) {
          rawMat.shadingShiftFactor = 0.38;
        }
        rawMat.giEqualizationFactor = 0.78;
        rawMat.outlineColorFactor?.setRGB(0.28, 0.16, 0.21);
      } else if (name.includes('hair')) {
        rawMat.color?.setRGB(1.08, 1.01, 1.15);
        rawMat.shadeColorFactor?.setRGB(0.74, 0.64, 0.90);
        rawMat.parametricRimColorFactor?.setRGB(0.58, 0.48, 0.88);
        rawMat.parametricRimFresnelPowerFactor = 3.8;
        rawMat.parametricRimLiftFactor = 0.09;
        rawMat.rimLightingMixFactor = 0.85;
        rawMat.matcapFactor?.setRGB(1.12, 1.05, 1.18);
      } else if (
        name.includes('onepiece') ||
        name.includes('tops') ||
        name.includes('cloth') ||
        name.includes('shoes')
      ) {
        rawMat.color?.setRGB(1.06, 1.04, 1.14);
        rawMat.shadeColorFactor?.setRGB(0.76, 0.74, 0.86);
        rawMat.parametricRimColorFactor?.setRGB(0.40, 0.34, 0.65);
        rawMat.parametricRimFresnelPowerFactor = 4.5;
        rawMat.parametricRimLiftFactor = 0.07;
        rawMat.rimLightingMixFactor = 0.85;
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

/**
 * Natural relaxed 3/4VTuber stance with soft breathing sway and expressive head tilt
 * replacing stiff passport-style alignment.
 */
export function applyNaturalIdlePose(vrm: VRM, t: number): void {
  rotateVrmBone(vrm, 'spine', Math.sin(t * 1.45) * 0.008, 0.04, Math.sin(t * 0.5) * 0.012);
  rotateVrmBone(
    vrm,
    'chest',
    Math.sin(t * 1.45) * 0.011,
    Math.sin(t * 0.35) * 0.015 + 0.025,
    -Math.sin(t * 0.5) * 0.006
  );
  rotateVrmBone(
    vrm,
    'head',
    0.025 + Math.sin(t * 0.66) * 0.02,
    -0.065 + Math.sin(t * 0.36) * 0.034,
    0.038 + Math.sin(t * 0.52) * 0.022
  );
  rotateVrmBone(vrm, 'leftUpperArm', -0.06, 0.04, -1.39 + Math.sin(t * 0.76) * 0.013);
  rotateVrmBone(vrm, 'rightUpperArm', -0.08, -0.04, 1.41 + Math.sin(t * 0.76 + 1) * 0.013);
  rotateVrmBone(vrm, 'leftLowerArm', -0.22, -0.1, -0.08);
  rotateVrmBone(vrm, 'rightLowerArm', -0.22, 0.1, 0.08);
}
