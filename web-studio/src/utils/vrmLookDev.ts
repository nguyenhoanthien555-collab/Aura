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
