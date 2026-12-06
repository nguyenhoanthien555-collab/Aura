import * as THREE from "three";
import type { ExpressionWeights } from "./types";

function createToonGradientTexture(): THREE.DataTexture {
  const data = new Uint8Array([
    152, 148, 164, 255,
    198, 194, 212, 255,
    236, 233, 244, 255,
    255, 255, 255, 255,
  ]);
  const tex = new THREE.DataTexture(data, 4, 1, THREE.RGBAFormat);
  tex.minFilter = THREE.LinearFilter;
  tex.magFilter = THREE.LinearFilter;
  tex.needsUpdate = true;
  return tex;
}

function createAnimeEyeTexture(isRightEye: boolean): THREE.CanvasTexture {
  const size = 256;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d")!;

  ctx.clearRect(0, 0, size, size);

  // Sclera rounded almond base
  ctx.save();
  ctx.beginPath();
  ctx.ellipse(128, 136, 86, 72, 0, 0, Math.PI * 2);
  ctx.clip();

  const scleraGrad = ctx.createLinearGradient(0, 64, 0, 208);
  scleraGrad.addColorStop(0, "#DDD4ED");
  scleraGrad.addColorStop(0.28, "#FCF9FF");
  scleraGrad.addColorStop(1, "#F6F1FD");
  ctx.fillStyle = scleraGrad;
  ctx.fillRect(0, 0, size, size);

  const irisX = isRightEye ? 124 : 132;
  const irisY = 138;
  const irisRx = 48;
  const irisRy = 56;

  const irisGrad = ctx.createLinearGradient(0, irisY - irisRy, 0, irisY + irisRy);
  irisGrad.addColorStop(0, "#24194A");
  irisGrad.addColorStop(0.42, "#6E52B8");
  irisGrad.addColorStop(0.76, "#B79EEB");
  irisGrad.addColorStop(1, "#8AB3DA");

  ctx.beginPath();
  ctx.ellipse(irisX, irisY, irisRx, irisRy, 0, 0, Math.PI * 2);
  ctx.fillStyle = irisGrad;
  ctx.fill();

  // Luminous sky-lavender lower crescent
  ctx.beginPath();
  ctx.ellipse(irisX, irisY + 22, 33, 22, 0, 0, Math.PI * 2);
  ctx.fillStyle = "rgba(182, 216, 250, 0.58)";
  ctx.fill();

  // Pupil
  ctx.beginPath();
  ctx.ellipse(irisX, irisY - 2, 17, 21, 0, 0, Math.PI * 2);
  ctx.fillStyle = "#191134";
  ctx.fill();

  // Soft upper iris shadow
  ctx.beginPath();
  ctx.ellipse(irisX, irisY - 28, 45, 22, 0, 0, Math.PI * 2);
  ctx.fillStyle = "rgba(28, 18, 58, 0.40)";
  ctx.fill();

  // Crisp anime specular catchlights
  ctx.fillStyle = "#FFFFFF";
  ctx.beginPath();
  ctx.ellipse(irisX - 18, irisY - 22, 13, 10, -0.25, 0, Math.PI * 2);
  ctx.fill();

  ctx.beginPath();
  ctx.arc(irisX + 18, irisY + 18, 5.5, 0, Math.PI * 2);
  ctx.fillStyle = "rgba(255, 255, 255, 0.94)";
  ctx.fill();

  ctx.restore();

  // Graceful tapered upper eyelash arch
  ctx.strokeStyle = "#2A1F42";
  ctx.lineCap = "round";
  ctx.lineWidth = 12;
  ctx.beginPath();
  ctx.moveTo(42, 118);
  ctx.bezierCurveTo(78, 66, 178, 66, 214, 116);
  ctx.stroke();

  // Subtle lower lash hint
  ctx.strokeStyle = "rgba(58, 44, 86, 0.42)";
  ctx.lineWidth = 4;
  ctx.beginPath();
  ctx.moveTo(76, 198);
  ctx.quadraticCurveTo(128, 208, 180, 198);
  ctx.stroke();

  // Outer wing
  ctx.strokeStyle = "#2A1F42";
  ctx.lineWidth = 6.5;
  ctx.beginPath();
  if (isRightEye) {
    ctx.moveTo(44, 114);
    ctx.quadraticCurveTo(30, 106, 24, 96);
  } else {
    ctx.moveTo(212, 114);
    ctx.quadraticCurveTo(226, 106, 232, 96);
  }
  ctx.stroke();

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  return tex;
}

function createBlushTexture(): THREE.CanvasTexture {
  const canvas = document.createElement("canvas");
  canvas.width = 128;
  canvas.height = 128;
  const ctx = canvas.getContext("2d")!;
  const grad = ctx.createRadialGradient(64, 64, 6, 64, 64, 58);
  grad.addColorStop(0, "rgba(244, 152, 184, 0.65)");
  grad.addColorStop(0.55, "rgba(244, 152, 184, 0.24)");
  grad.addColorStop(1, "rgba(244, 152, 184, 0)");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 128, 128);
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function createAuraParticleTexture(): THREE.CanvasTexture {
  const canvas = document.createElement("canvas");
  canvas.width = 64;
  canvas.height = 64;
  const ctx = canvas.getContext("2d")!;
  const grad = ctx.createRadialGradient(32, 32, 2, 32, 32, 30);
  grad.addColorStop(0, "rgba(255, 255, 255, 1)");
  grad.addColorStop(0.35, "rgba(218, 200, 255, 0.72)");
  grad.addColorStop(1, "rgba(183, 158, 235, 0)");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 64, 64);
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function sculptAnimeHeadGeometry(): THREE.BufferGeometry {
  const geo = new THREE.SphereGeometry(0.21, 48, 36);
  const pos = geo.attributes.position;
  for (let i = 0; i < pos.count; i++) {
    let x = pos.getX(i);
    let y = pos.getY(i);
    let z = pos.getZ(i);

    y *= 1.07;
    if (y < 0) {
      const t = Math.min(1, -y / 0.225);
      const jawTaper = 1.0 - t * 0.36;
      x *= jawTaper;
      z *= 1.0 - t * 0.24;
      if (z > 0) {
        z += t * 0.012;
      }
    } else {
      x *= 0.96;
    }
    // Gently flatten face plane around eye level (front Z caps near ~0.188)
    if (z > 0.13) {
      z = 0.13 + (z - 0.13) * 0.72;
    }
    pos.setXYZ(i, x, y, z);
  }
  geo.computeVertexNormals();
  return geo;
}

function buildHairLock(
  points: [number, number, number][],
  radiusBase: number,
  material: THREE.Material
): THREE.Mesh {
  const curve = new THREE.CatmullRomCurve3(points.map((p) => new THREE.Vector3(...p)));
  const geo = new THREE.TubeGeometry(curve, 18, radiusBase, 10, false);
  const pos = geo.attributes.position;
  const center = new THREE.Vector3();
  for (let i = 0; i < pos.count; i++) {
    const ringIdx = Math.floor(i / 11);
    const t = Math.min(1, ringIdx / 18);
    curve.getPointAt(t, center);
    const taper =
      t < 0.16 ? 0.62 + (t / 0.16) * 0.38 : 1.0 - Math.pow((t - 0.16) / 0.84, 1.3) * 0.9;
    const vx = center.x + (pos.getX(i) - center.x) * taper;
    const vy = center.y + (pos.getY(i) - center.y) * taper;
    const vz = center.z + (pos.getZ(i) - center.z) * (taper * 0.65);
    pos.setXYZ(i, vx, vy, vz);
  }
  geo.computeVertexNormals();
  return new THREE.Mesh(geo, material);
}

export interface ProceduralAvatarController {
  root: THREE.Group;
  update(params: {
    dt: number;
    elapsed: number;
    gazeX: number;
    gazeY: number;
    blinkWeight: number;
    lipSyncRms: number;
    expressions: ExpressionWeights;
    pokeBounce: number;
    killSwitchActive: boolean;
  }): void;
  dispose(): void;
}

export function createProceduralYunaAvatar(): ProceduralAvatarController {
  const gradientMap = createToonGradientTexture();
  const root = new THREE.Group();

  const skinMat = new THREE.MeshToonMaterial({
    color: 0xfdece6,
    gradientMap,
  });
  const skinShadowMat = new THREE.MeshToonMaterial({
    color: 0xf4d5cd,
    gradientMap,
  });
  const hairMat = new THREE.MeshToonMaterial({
    color: 0xd5c9f7,
    gradientMap,
  });
  const hairInnerMat = new THREE.MeshToonMaterial({
    color: 0xb7a4ea,
    gradientMap,
  });
  const outfitMat = new THREE.MeshToonMaterial({
    color: 0x2b2440,
    gradientMap,
  });
  const trimMat = new THREE.MeshToonMaterial({
    color: 0xa68ee6,
    gradientMap,
  });
  const crystalMat = new THREE.MeshStandardMaterial({
    color: 0xb79eeb,
    emissive: 0x7b5ec9,
    emissiveIntensity: 0.72,
    roughness: 0.18,
    metalness: 0.35,
  });

  const bodyGroup = new THREE.Group();
  root.add(bodyGroup);

  // Cozy PRISMA turtleneck torso
  const torsoGeo = new THREE.CylinderGeometry(0.155, 0.24, 0.4, 32);
  torsoGeo.scale(1.22, 1.0, 0.66);
  const torso = new THREE.Mesh(torsoGeo, outfitMat);
  torso.position.set(0, -0.26, -0.01);
  bodyGroup.add(torso);

  // Shoulders (graceful slender proportions)
  for (const side of [-1, 1]) {
    const shoulder = new THREE.Mesh(new THREE.SphereGeometry(0.076, 20, 16), outfitMat);
    shoulder.scale.set(1.12, 0.78, 0.74);
    shoulder.position.set(side * 0.175, -0.135, -0.01);
    bodyGroup.add(shoulder);
  }

  // Sweater collar + lavender rim
  const collar = new THREE.Mesh(new THREE.CylinderGeometry(0.084, 0.1, 0.09, 28), outfitMat);
  collar.position.set(0, -0.045, 0.004);
  bodyGroup.add(collar);

  const collarTrim = new THREE.Mesh(new THREE.TorusGeometry(0.084, 0.0075, 12, 32), trimMat);
  collarTrim.rotation.x = Math.PI / 2;
  collarTrim.position.set(0, -0.002, 0.004);
  bodyGroup.add(collarTrim);

  // Glowing 4-point PRISMA crystal pendant
  const pendant = new THREE.Mesh(new THREE.OctahedronGeometry(0.024, 0), crystalMat);
  pendant.scale.set(0.75, 1.25, 0.45);
  pendant.position.set(0, -0.088, 0.108);
  bodyGroup.add(pendant);

  // Slender neck
  const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.052, 0.064, 0.135, 24), skinShadowMat);
  neck.position.set(0, 0.055, 0.004);
  bodyGroup.add(neck);

  // Head group
  const headGroup = new THREE.Group();
  headGroup.position.set(0, 0.265, 0.01);
  bodyGroup.add(headGroup);

  const headMesh = new THREE.Mesh(sculptAnimeHeadGeometry(), skinMat);
  headGroup.add(headMesh);

  // Subtle delicate anime nose hint
  const nose = new THREE.Mesh(
    new THREE.SphereGeometry(0.0045, 10, 10),
    skinShadowMat
  );
  nose.scale.set(0.7, 1.35, 0.6);
  nose.position.set(0, -0.045, 0.182);
  headGroup.add(nose);

  // Soft cheek blush decals seated cleanly outside face surface
  const blushTex = createBlushTexture();
  const blushMat = new THREE.MeshBasicMaterial({
    map: blushTex,
    transparent: true,
    opacity: 0.56,
    depthWrite: false,
  });
  for (const side of [-1, 1]) {
    const blush = new THREE.Mesh(new THREE.PlaneGeometry(0.068, 0.042), blushMat);
    blush.position.set(side * 0.082, -0.056, 0.17);
    blush.rotation.y = side * 0.42;
    headGroup.add(blush);
  }

  // Expressive anime eyes (youthful anime placement & larger scale)
  const leftEyeTex = createAnimeEyeTexture(false);
  const rightEyeTex = createAnimeEyeTexture(true);
  const eyeLeftMat = new THREE.MeshBasicMaterial({ map: leftEyeTex, transparent: true });
  const eyeRightMat = new THREE.MeshBasicMaterial({ map: rightEyeTex, transparent: true });

  const eyeGroups: THREE.Group[] = [];
  const eyelids: THREE.Mesh[] = [];
  const eyebrows: THREE.Mesh[] = [];

  for (let idx = 0; idx < 2; idx++) {
    const side = idx === 0 ? -1 : 1;
    const eyeSocket = new THREE.Group();
    eyeSocket.position.set(side * 0.067, -0.012, 0.181);
    eyeSocket.rotation.y = side * 0.28;
    headGroup.add(eyeSocket);

    const eyePlane = new THREE.Mesh(
      new THREE.PlaneGeometry(0.09, 0.088),
      idx === 0 ? eyeRightMat : eyeLeftMat
    );
    eyeSocket.add(eyePlane);
    eyeGroups.push(eyeSocket);

    // Skin-toned eyelid shutter (hidden when fully open so zero seam shows)
    const lidMat = new THREE.MeshToonMaterial({ color: 0xfdece6, gradientMap });
    const lid = new THREE.Mesh(new THREE.PlaneGeometry(0.092, 0.086), lidMat);
    lid.position.set(0, 0.042, 0.003);
    lid.scale.y = 0.01;
    lid.visible = false;
    eyeSocket.add(lid);
    eyelids.push(lid);

    // Delicate eyebrow arch
    const browCurve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(-0.026, 0.046, 0.004),
      new THREE.Vector3(0, 0.053, 0.005),
      new THREE.Vector3(0.026, 0.045, 0.004),
    ]);
    const brow = new THREE.Mesh(
      new THREE.TubeGeometry(browCurve, 10, 0.0023, 6, false),
      new THREE.MeshBasicMaterial({ color: 0x52407a })
    );
    eyeSocket.add(brow);
    eyebrows.push(brow);
  }

  // Delicate anime mouth seated cleanly on lower face
  const mouthGroup = new THREE.Group();
  mouthGroup.position.set(0, -0.104, 0.17);
  headGroup.add(mouthGroup);

  const mouthInterior = new THREE.Mesh(
    new THREE.CircleGeometry(0.013, 20),
    new THREE.MeshBasicMaterial({ color: 0x9b3c5d })
  );
  mouthInterior.scale.set(1.05, 0.08, 1);
  mouthGroup.add(mouthInterior);

  const mouthLipCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(-0.016, 0.003, 0.002),
    new THREE.Vector3(0, -0.0015, 0.003),
    new THREE.Vector3(0.016, 0.003, 0.002),
  ]);
  const mouthLipLine = new THREE.Mesh(
    new THREE.TubeGeometry(mouthLipCurve, 12, 0.0019, 6, false),
    new THREE.MeshBasicMaterial({ color: 0x6b354d })
  );
  mouthGroup.add(mouthLipLine);

  // Flowing anime hair — rotated BACKWARD (-X) so forehead, eyebrows & eyes stay 100% open!
  const hairGroup = new THREE.Group();
  headGroup.add(hairGroup);

  const crown = new THREE.Mesh(
    new THREE.SphereGeometry(0.22, 36, 28, 0, Math.PI * 2, 0, Math.PI * 0.44),
    hairMat
  );
  crown.position.set(0, 0.024, -0.025);
  // Negative X rotation tilts +Y pole toward -Z (back of head), keeping the forehead clear.
  crown.rotation.x = -0.42;
  hairGroup.add(crown);

  // Back hair drape behind ears & shoulders
  const backHair = new THREE.Mesh(new THREE.SphereGeometry(0.242, 32, 24), hairInnerMat);
  backHair.scale.set(1.02, 1.38, 0.72);
  backHair.position.set(0, -0.07, -0.125);
  hairGroup.add(backHair);

  // Parted wispy front bangs framing forehead down to just above the brows
  const bangConfigs: [number, number, number][][] = [
    [
      [0.01, 0.215, 0.07],
      [-0.048, 0.155, 0.165],
      [-0.092, 0.062, 0.188],
    ],
    [
      [0.018, 0.22, 0.075],
      [-0.008, 0.16, 0.178],
      [-0.028, 0.075, 0.194],
    ],
    [
      [0.028, 0.22, 0.075],
      [0.056, 0.162, 0.174],
      [0.086, 0.068, 0.188],
    ],
    [
      [0.052, 0.21, 0.068],
      [0.115, 0.145, 0.148],
      [0.148, 0.045, 0.162],
    ],
    [
      [-0.055, 0.205, 0.065],
      [-0.125, 0.14, 0.138],
      [-0.156, 0.042, 0.155],
    ],
  ];
  for (const pts of bangConfigs) {
    hairGroup.add(buildHairLock(pts, 0.026, hairMat));
  }

  // Twin cheek-framing side locks (sway softly)
  const sideLockLeft = buildHairLock(
    [
      [-0.17, 0.13, 0.02],
      [-0.198, -0.02, 0.085],
      [-0.182, -0.2, 0.095],
      [-0.158, -0.32, 0.08],
    ],
    0.036,
    hairMat
  );
  const sideLockRight = buildHairLock(
    [
      [0.17, 0.13, 0.02],
      [0.198, -0.02, 0.085],
      [0.182, -0.2, 0.095],
      [0.158, -0.32, 0.08],
    ],
    0.036,
    hairMat
  );
  hairGroup.add(sideLockLeft, sideLockRight);

  // Flowing back locks
  for (const side of [-1, 1]) {
    hairGroup.add(
      buildHairLock(
        [
          [side * 0.13, 0.11, -0.14],
          [side * 0.19, -0.09, -0.165],
          [side * 0.205, -0.32, -0.12],
        ],
        0.052,
        hairInnerMat
      )
    );
  }

  // PRISMA Starlight Hairpin on left temple (clearly perched outside bangs)
  const pinGroup = new THREE.Group();
  pinGroup.position.set(-0.122, 0.12, 0.156);
  pinGroup.rotation.set(0.1, -0.45, 0.28);
  const pinStar = new THREE.Mesh(
    new THREE.OctahedronGeometry(0.021, 0),
    new THREE.MeshStandardMaterial({
      color: 0x8ab3da,
      emissive: 0xb79eeb,
      emissiveIntensity: 0.85,
      roughness: 0.15,
      metalness: 0.4,
    })
  );
  pinStar.scale.set(1.15, 1.15, 0.35);
  pinGroup.add(pinStar);
  hairGroup.add(pinGroup);

  // PAD Emotional Aura Particles (keep outside face center so sparkles don't sit on nose)
  const particleCount = 30;
  const particlePositions = new Float32Array(particleCount * 3);
  const particleSeeds = Array.from({ length: particleCount }, (_, i) => ({
    angle: (i / particleCount) * Math.PI * 2,
    radius: 0.48 + (i % 5) * 0.06,
    height: -0.26 + ((i * 0.19) % 0.82),
    speed: 0.22 + (i % 4) * 0.09,
    phase: i * 0.73,
  }));
  const particleGeo = new THREE.BufferGeometry();
  particleGeo.setAttribute("position", new THREE.BufferAttribute(particlePositions, 3));
  const particleTex = createAuraParticleTexture();
  const particleMat = new THREE.PointsMaterial({
    size: 0.055,
    map: particleTex,
    color: 0xb79eeb,
    transparent: true,
    opacity: 0.68,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  });
  const auraPoints = new THREE.Points(particleGeo, particleMat);
  root.add(auraPoints);

  const auraColor = new THREE.Color();

  return {
    root,
    update({
      elapsed,
      gazeX,
      gazeY,
      blinkWeight,
      lipSyncRms,
      expressions,
      pokeBounce,
      killSwitchActive,
    }) {
      const breath = Math.sin(elapsed * 1.85) * 0.008;
      bodyGroup.position.y = breath - pokeBounce * 0.032;
      const squashY = 1.0 - pokeBounce * 0.06;
      const squashXZ = 1.0 + pokeBounce * 0.038;
      bodyGroup.scale.set(squashXZ, squashY, squashXZ);

      const clampedX = Math.max(-1, Math.min(1, gazeX));
      const clampedY = Math.max(-1, Math.min(1, gazeY));
      headGroup.rotation.y += (clampedX * 0.22 - headGroup.rotation.y) * 0.1;
      headGroup.rotation.x += (-clampedY * 0.14 - headGroup.rotation.x) * 0.1;
      headGroup.rotation.z =
        Math.sin(elapsed * 0.9) * 0.025 + expressions.happy * 0.035 - expressions.sad * 0.045;

      sideLockLeft.rotation.z = Math.sin(elapsed * 1.6) * 0.032 + headGroup.rotation.z * 0.4;
      sideLockRight.rotation.z = -Math.sin(elapsed * 1.6 + 0.6) * 0.032 + headGroup.rotation.z * 0.4;

      const lidClose = Math.min(
        1,
        Math.max(blinkWeight, expressions.relaxed * 0.22 + expressions.sad * 0.16)
      );
      for (let i = 0; i < 2; i++) {
        const lid = eyelids[i];
        lid.visible = lidClose > 0.02;
        lid.scale.y = 0.02 + lidClose * 0.98;
        lid.position.y = 0.042 - lidClose * 0.041;

        const brow = eyebrows[i];
        const side = i === 0 ? -1 : 1;
        brow.position.y =
          expressions.surprised * 0.011 + expressions.happy * 0.005 - expressions.angry * 0.008;
        brow.rotation.z =
          side * (expressions.sad * 0.15 - expressions.angry * 0.16 + expressions.happy * 0.05);

        eyeGroups[i].position.x = side * 0.067 + clampedX * 0.003;
        eyeGroups[i].position.y = -0.012 + clampedY * 0.0025;
      }

      blushMat.opacity = 0.42 + expressions.happy * 0.34;

      const openAmt = Math.max(0.06, Math.min(1.0, lipSyncRms * 1.1));
      mouthInterior.scale.set(1.0 + expressions.happy * 0.2, openAmt * 1.05, 1);
      mouthInterior.visible = lipSyncRms > 0.04;
      mouthLipLine.scale.y = 1.0 + expressions.happy * 0.55 - expressions.sad * 0.65;

      if (killSwitchActive) {
        auraColor.setHex(0xd99bbe);
        particleMat.opacity = 0.28;
      } else {
        auraColor.setHSL(expressions.aura_hue / 360, 0.72, 0.74);
        particleMat.opacity = 0.42 + expressions.aura_intensity * 0.4;
      }
      particleMat.color.copy(auraColor);
      crystalMat.emissive.copy(auraColor);

      const posAttr = particleGeo.getAttribute("position") as THREE.BufferAttribute;
      const speedMul = killSwitchActive ? 0.2 : 0.7 + expressions.aura_intensity * 0.85;
      for (let i = 0; i < particleCount; i++) {
        const s = particleSeeds[i];
        const a = s.angle + elapsed * s.speed * speedMul;
        const px = Math.cos(a) * s.radius;
        // Keep aura particles orbiting beside/behind her so none cross directly over her face.
        const pz = Math.sin(a) * (s.radius * 0.45) - 0.18;
        const py = s.height + Math.sin(elapsed * 1.3 + s.phase) * 0.06;
        posAttr.setXYZ(i, px, py, pz);
      }
      posAttr.needsUpdate = true;
    },
    dispose() {
      gradientMap.dispose();
      leftEyeTex.dispose();
      rightEyeTex.dispose();
      blushTex.dispose();
      particleTex.dispose();
    },
  };
}
