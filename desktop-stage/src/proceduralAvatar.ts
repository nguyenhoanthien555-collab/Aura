import * as THREE from "three";
import type { ExpressionWeights } from "./types";

function createToonGradientTexture(): THREE.DataTexture {
  // Soft warm 4-band anime cel ramp (no harsh contrast or plastic glare).
  const data = new Uint8Array([
    182, 174, 192, 255,
    214, 208, 224, 255,
    240, 236, 246, 255,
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

  // Soft almond sclera
  ctx.save();
  ctx.beginPath();
  ctx.ellipse(128, 138, 86, 70, 0, 0, Math.PI * 2);
  ctx.clip();

  const scleraGrad = ctx.createLinearGradient(0, 68, 0, 208);
  scleraGrad.addColorStop(0, "#E3DAF0");
  scleraGrad.addColorStop(0.28, "#FCF9FF");
  scleraGrad.addColorStop(1, "#F7F2FD");
  ctx.fillStyle = scleraGrad;
  ctx.fillRect(0, 0, size, size);

  const irisX = isRightEye ? 124 : 132;
  const irisY = 140;
  const irisRx = 49;
  const irisRy = 55;

  const irisGrad = ctx.createLinearGradient(0, irisY - irisRy, 0, irisY + irisRy);
  irisGrad.addColorStop(0, "#2C1F58");
  irisGrad.addColorStop(0.42, "#7458BF");
  irisGrad.addColorStop(0.76, "#B79EEB");
  irisGrad.addColorStop(1, "#90BCE4");

  ctx.beginPath();
  ctx.ellipse(irisX, irisY, irisRx, irisRy, 0, 0, Math.PI * 2);
  ctx.fillStyle = irisGrad;
  ctx.fill();

  // Luminous lower crescent
  ctx.beginPath();
  ctx.ellipse(irisX, irisY + 22, 34, 21, 0, 0, Math.PI * 2);
  ctx.fillStyle = "rgba(188, 220, 252, 0.62)";
  ctx.fill();

  // Soft deep pupil
  ctx.beginPath();
  ctx.ellipse(irisX, irisY - 2, 17, 20, 0, 0, Math.PI * 2);
  ctx.fillStyle = "#1E153D";
  ctx.fill();

  // Gentle upper iris shadow
  ctx.beginPath();
  ctx.ellipse(irisX, irisY - 27, 45, 20, 0, 0, Math.PI * 2);
  ctx.fillStyle = "rgba(30, 20, 62, 0.36)";
  ctx.fill();

  // Crisp anime catchlights
  ctx.fillStyle = "#FFFFFF";
  ctx.beginPath();
  ctx.ellipse(irisX - 18, irisY - 21, 13, 10, -0.25, 0, Math.PI * 2);
  ctx.fill();

  ctx.beginPath();
  ctx.arc(irisX + 18, irisY + 17, 5.5, 0, Math.PI * 2);
  ctx.fillStyle = "rgba(255, 255, 255, 0.94)";
  ctx.fill();

  ctx.restore();

  // Soft curved upper eyelash arch
  ctx.strokeStyle = "#31244B";
  ctx.lineCap = "round";
  ctx.lineWidth = 11.5;
  ctx.beginPath();
  ctx.moveTo(42, 120);
  ctx.bezierCurveTo(78, 68, 178, 68, 214, 118);
  ctx.stroke();

  // Subtle lower lash hint
  ctx.strokeStyle = "rgba(68, 52, 98, 0.36)";
  ctx.lineWidth = 3.5;
  ctx.beginPath();
  ctx.moveTo(78, 198);
  ctx.quadraticCurveTo(128, 207, 178, 198);
  ctx.stroke();

  // Delicate outer lash wing
  ctx.strokeStyle = "#31244B";
  ctx.lineWidth = 6;
  ctx.beginPath();
  if (isRightEye) {
    ctx.moveTo(44, 116);
    ctx.quadraticCurveTo(30, 108, 25, 99);
  } else {
    ctx.moveTo(212, 116);
    ctx.quadraticCurveTo(226, 108, 231, 99);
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
  grad.addColorStop(0, "rgba(246, 158, 186, 0.62)");
  grad.addColorStop(0.55, "rgba(246, 158, 186, 0.22)");
  grad.addColorStop(1, "rgba(246, 158, 186, 0)");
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
  // Youthful, slightly rounder anime head with soft cheeks and gentle rounded chin.
  const geo = new THREE.SphereGeometry(0.205, 48, 36);
  const pos = geo.attributes.position;
  for (let i = 0; i < pos.count; i++) {
    let x = pos.getX(i);
    let y = pos.getY(i);
    let z = pos.getZ(i);

    // Compact vertical ratio (avoids elongated mask look)
    y *= 0.93;
    if (y < 0) {
      const t = Math.min(1, -y / 0.195);
      // Fuller youthful cheeks tapering smoothly into a gentle chin
      const cheekRound = Math.sin(t * Math.PI) * 0.04;
      const jawTaper = 1.0 + cheekRound - Math.pow(t, 1.45) * 0.30;
      x *= jawTaper;
      z *= 1.0 - t * 0.20;
      if (z > 0) {
        z += t * 0.008;
      }
    } else {
      x *= 1.01;
    }

    // Smooth front facial plane
    if (z > 0.12) {
      z = 0.12 + (z - 0.12) * 0.72;
    }
    pos.setXYZ(i, x, y, z);
  }
  geo.computeVertexNormals();
  return geo;
}

function buildHairRibbon(
  points: [number, number, number][],
  widthBase: number,
  flatDepthRatio: number,
  material: THREE.Material
): THREE.Mesh {
  const curve = new THREE.CatmullRomCurve3(points.map((p) => new THREE.Vector3(...p)));
  const geo = new THREE.TubeGeometry(curve, 18, widthBase, 12, false);
  const pos = geo.attributes.position;
  const center = new THREE.Vector3();
  for (let i = 0; i < pos.count; i++) {
    const ringIdx = Math.floor(i / 13);
    const t = Math.min(1, ringIdx / 18);
    curve.getPointAt(t, center);
    const taper =
      t < 0.14 ? 0.75 + (t / 0.14) * 0.25 : 1.0 - Math.pow((t - 0.14) / 0.86, 1.35) * 0.88;
    const vx = center.x + (pos.getX(i) - center.x) * taper;
    const vy = center.y + (pos.getY(i) - center.y) * taper;
    const vz = center.z + (pos.getZ(i) - center.z) * (taper * flatDepthRatio);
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
    color: 0xffefe9,
    gradientMap,
  });
  const skinShadowMat = new THREE.MeshToonMaterial({
    color: 0xf6d8d0,
    gradientMap,
  });
  const hairMat = new THREE.MeshToonMaterial({
    color: 0xd6cbf7,
    gradientMap,
  });
  const hairInnerMat = new THREE.MeshToonMaterial({
    color: 0xb9a6eb,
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
    roughness: 0.22,
    metalness: 0.3,
  });

  const bodyGroup = new THREE.Group();
  root.add(bodyGroup);

  // Cozy PRISMA turtleneck torso
  const torsoGeo = new THREE.CylinderGeometry(0.148, 0.23, 0.39, 32);
  torsoGeo.scale(1.18, 1.0, 0.64);
  const torso = new THREE.Mesh(torsoGeo, outfitMat);
  torso.position.set(0, -0.25, -0.01);
  bodyGroup.add(torso);

  // Graceful shoulders
  for (const side of [-1, 1]) {
    const shoulder = new THREE.Mesh(new THREE.SphereGeometry(0.072, 20, 16), outfitMat);
    shoulder.scale.set(1.1, 0.76, 0.72);
    shoulder.position.set(side * 0.168, -0.132, -0.01);
    bodyGroup.add(shoulder);
  }

  // Sweater collar + lavender rim
  const collar = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.095, 0.085, 28), outfitMat);
  collar.position.set(0, -0.048, 0.004);
  bodyGroup.add(collar);

  const collarTrim = new THREE.Mesh(new THREE.TorusGeometry(0.08, 0.007, 12, 32), trimMat);
  collarTrim.rotation.x = Math.PI / 2;
  collarTrim.position.set(0, -0.007, 0.004);
  bodyGroup.add(collarTrim);

  // Glowing 4-point PRISMA crystal pendant
  const pendant = new THREE.Mesh(new THREE.OctahedronGeometry(0.022, 0), crystalMat);
  pendant.scale.set(0.75, 1.25, 0.45);
  pendant.position.set(0, -0.09, 0.104);
  bodyGroup.add(pendant);

  // Slender neck
  const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.049, 0.06, 0.12, 24), skinShadowMat);
  neck.position.set(0, 0.046, 0.004);
  bodyGroup.add(neck);

  // Head group
  const headGroup = new THREE.Group();
  headGroup.position.set(0, 0.242, 0.01);
  bodyGroup.add(headGroup);

  const headMesh = new THREE.Mesh(sculptAnimeHeadGeometry(), skinMat);
  headGroup.add(headMesh);

  // Ultra-delicate anime nose hint
  const nose = new THREE.Mesh(new THREE.SphereGeometry(0.0038, 10, 10), skinShadowMat);
  nose.scale.set(0.7, 1.35, 0.55);
  nose.position.set(0, -0.052, 0.179);
  headGroup.add(nose);

  // Soft warm cheek blush decals
  const blushTex = createBlushTexture();
  const blushMat = new THREE.MeshBasicMaterial({
    map: blushTex,
    transparent: true,
    opacity: 0.6,
    depthWrite: false,
  });
  for (const side of [-1, 1]) {
    const blush = new THREE.Mesh(new THREE.PlaneGeometry(0.07, 0.042), blushMat);
    blush.position.set(side * 0.082, -0.064, 0.167);
    blush.rotation.y = side * 0.42;
    headGroup.add(blush);
  }

  // Expressive anime eyes seated near facial midline (youthful ratio)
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
    eyeSocket.position.set(side * 0.065, -0.022, 0.178);
    eyeSocket.rotation.y = side * 0.28;
    headGroup.add(eyeSocket);

    const eyePlane = new THREE.Mesh(
      new THREE.PlaneGeometry(0.094, 0.092),
      idx === 0 ? eyeRightMat : eyeLeftMat
    );
    eyeSocket.add(eyePlane);
    eyeGroups.push(eyeSocket);

    // Skin-toned eyelid shutter (hidden when open)
    const lidMat = new THREE.MeshToonMaterial({ color: 0xffefe9, gradientMap });
    const lid = new THREE.Mesh(new THREE.PlaneGeometry(0.096, 0.088), lidMat);
    lid.position.set(0, 0.044, 0.003);
    lid.scale.y = 0.01;
    lid.visible = false;
    eyeSocket.add(lid);
    eyelids.push(lid);

    // Gentle, soft anime eyebrow arch
    const browCurve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(-0.025, 0.046, 0.004),
      new THREE.Vector3(0, 0.051, 0.005),
      new THREE.Vector3(0.025, 0.045, 0.004),
    ]);
    const brow = new THREE.Mesh(
      new THREE.TubeGeometry(browCurve, 12, 0.0021, 6, false),
      new THREE.MeshBasicMaterial({ color: 0x675294 })
    );
    eyeSocket.add(brow);
    eyebrows.push(brow);
  }

  // Soft coral-pink anime mouth (#E58FA5) with gentle smile line + RMS inner mouth
  const mouthGroup = new THREE.Group();
  mouthGroup.position.set(0, -0.104, 0.168);
  headGroup.add(mouthGroup);

  const mouthInterior = new THREE.Mesh(
    new THREE.CircleGeometry(0.011, 20),
    new THREE.MeshBasicMaterial({ color: 0xd97d96 })
  );
  mouthInterior.scale.set(1.05, 0.08, 1);
  mouthGroup.add(mouthInterior);

  const mouthLipCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(-0.017, 0.0035, 0.002),
    new THREE.Vector3(0, -0.002, 0.003),
    new THREE.Vector3(0.017, 0.0035, 0.002),
  ]);
  const mouthLipLine = new THREE.Mesh(
    new THREE.TubeGeometry(mouthLipCurve, 14, 0.002, 6, false),
    new THREE.MeshBasicMaterial({ color: 0xe58fa5 })
  );
  mouthGroup.add(mouthLipLine);

  // Plush layered anime hair (smooth dome + overlapping wide fringe + full side locks)
  const hairGroup = new THREE.Group();
  headGroup.add(hairGroup);

  const crown = new THREE.Mesh(
    new THREE.SphereGeometry(0.222, 40, 28, 0, Math.PI * 2, 0, Math.PI * 0.47),
    hairMat
  );
  crown.scale.set(1.03, 0.96, 1.02);
  crown.position.set(0, 0.018, -0.022);
  // Subtle backward tilt keeps crown framing upper hairline seamlessly while exposing eyes.
  crown.rotation.x = -0.22;
  hairGroup.add(crown);

  // Full layered back hair drape
  const backHair = new THREE.Mesh(new THREE.SphereGeometry(0.242, 32, 24), hairInnerMat);
  backHair.scale.set(1.05, 1.32, 0.75);
  backHair.position.set(0, -0.068, -0.122);
  hairGroup.add(backHair);

  // Overlapping wide-ribbon front bangs covering entire forehead & temple hairline smoothly
  const bangSpecs: { pts: [number, number, number][]; w: number }[] = [
    // Far-left temple curtain
    {
      pts: [
        [-0.08, 0.19, 0.04],
        [-0.145, 0.12, 0.125],
        [-0.175, 0.02, 0.148],
      ],
      w: 0.044,
    },
    // Left inner-temple fringe
    {
      pts: [
        [-0.03, 0.202, 0.075],
        [-0.095, 0.135, 0.155],
        [-0.132, 0.038, 0.172],
      ],
      w: 0.042,
    },
    // Left center bang
    {
      pts: [
        [0.008, 0.208, 0.082],
        [-0.042, 0.142, 0.172],
        [-0.074, 0.052, 0.188],
      ],
      w: 0.040,
    },
    // Center-left soft lock
    {
      pts: [
        [0.016, 0.21, 0.086],
        [-0.008, 0.148, 0.18],
        [-0.024, 0.062, 0.194],
      ],
      w: 0.036,
    },
    // Center-right parted bang
    {
      pts: [
        [0.024, 0.21, 0.086],
        [0.036, 0.148, 0.18],
        [0.052, 0.058, 0.194],
      ],
      w: 0.038,
    },
    // Right inner bang
    {
      pts: [
        [0.042, 0.206, 0.08],
        [0.086, 0.14, 0.168],
        [0.112, 0.048, 0.184],
      ],
      w: 0.040,
    },
    // Right temple fringe
    {
      pts: [
        [0.075, 0.196, 0.065],
        [0.132, 0.128, 0.144],
        [0.158, 0.03, 0.164],
      ],
      w: 0.043,
    },
    // Far-right temple curtain
    {
      pts: [
        [0.10, 0.185, 0.035],
        [0.162, 0.115, 0.118],
        [0.184, 0.015, 0.142],
      ],
      w: 0.044,
    },
  ];
  for (const spec of bangSpecs) {
    hairGroup.add(buildHairRibbon(spec.pts, spec.w, 0.36, hairMat));
  }

  // Twin cheek-framing side locks (sway softly)
  const sideLockLeft = buildHairRibbon(
    [
      [-0.174, 0.12, 0.02],
      [-0.196, -0.025, 0.084],
      [-0.178, -0.185, 0.092],
      [-0.152, -0.295, 0.078],
    ],
    0.042,
    0.55,
    hairMat
  );
  const sideLockRight = buildHairRibbon(
    [
      [0.174, 0.12, 0.02],
      [0.196, -0.025, 0.084],
      [0.178, -0.185, 0.092],
      [0.152, -0.295, 0.078],
    ],
    0.042,
    0.55,
    hairMat
  );
  hairGroup.add(sideLockLeft, sideLockRight);

  // Flowing back locks
  for (const side of [-1, 1]) {
    hairGroup.add(
      buildHairRibbon(
        [
          [side * 0.135, 0.10, -0.14],
          [side * 0.192, -0.09, -0.162],
          [side * 0.202, -0.30, -0.115],
        ],
        0.056,
        0.6,
        hairInnerMat
      )
    );
  }

  // PRISMA Starlight Hairpin on left temple
  const pinGroup = new THREE.Group();
  pinGroup.position.set(-0.128, 0.108, 0.156);
  pinGroup.rotation.set(0.1, -0.42, 0.26);
  const pinStar = new THREE.Mesh(
    new THREE.OctahedronGeometry(0.02, 0),
    new THREE.MeshStandardMaterial({
      color: 0x8ab3da,
      emissive: 0xb79eeb,
      emissiveIntensity: 0.85,
      roughness: 0.18,
      metalness: 0.35,
    })
  );
  pinStar.scale.set(1.15, 1.15, 0.35);
  pinGroup.add(pinStar);
  hairGroup.add(pinGroup);

  // PAD Emotional Aura Particles (strictly behind avatar so none cross over chin/face)
  const particleCount = 30;
  const particlePositions = new Float32Array(particleCount * 3);
  const particleSeeds = Array.from({ length: particleCount }, (_, i) => ({
    angle: (i / particleCount) * Math.PI * 2,
    radius: 0.50 + (i % 5) * 0.06,
    height: -0.24 + ((i * 0.18) % 0.78),
    speed: 0.22 + (i % 4) * 0.09,
    phase: i * 0.73,
  }));
  const particleGeo = new THREE.BufferGeometry();
  particleGeo.setAttribute("position", new THREE.BufferAttribute(particlePositions, 3));
  const particleTex = createAuraParticleTexture();
  const particleMat = new THREE.PointsMaterial({
    size: 0.052,
    map: particleTex,
    color: 0xb79eeb,
    transparent: true,
    opacity: 0.65,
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
      const breath = Math.sin(elapsed * 1.85) * 0.007;
      bodyGroup.position.y = breath - pokeBounce * 0.03;
      const squashY = 1.0 - pokeBounce * 0.055;
      const squashXZ = 1.0 + pokeBounce * 0.035;
      bodyGroup.scale.set(squashXZ, squashY, squashXZ);

      const clampedX = Math.max(-1, Math.min(1, gazeX));
      const clampedY = Math.max(-1, Math.min(1, gazeY));
      headGroup.rotation.y += (clampedX * 0.22 - headGroup.rotation.y) * 0.1;
      headGroup.rotation.x += (-clampedY * 0.14 - headGroup.rotation.x) * 0.1;
      headGroup.rotation.z =
        Math.sin(elapsed * 0.9) * 0.025 + expressions.happy * 0.035 - expressions.sad * 0.045;

      sideLockLeft.rotation.z = Math.sin(elapsed * 1.6) * 0.03 + headGroup.rotation.z * 0.4;
      sideLockRight.rotation.z = -Math.sin(elapsed * 1.6 + 0.6) * 0.03 + headGroup.rotation.z * 0.4;

      const lidClose = Math.min(
        1,
        Math.max(blinkWeight, expressions.relaxed * 0.2 + expressions.sad * 0.15)
      );
      for (let i = 0; i < 2; i++) {
        const lid = eyelids[i];
        lid.visible = lidClose > 0.02;
        lid.scale.y = 0.02 + lidClose * 0.98;
        lid.position.y = 0.044 - lidClose * 0.043;

        const brow = eyebrows[i];
        const side = i === 0 ? -1 : 1;
        brow.position.y =
          expressions.surprised * 0.009 + expressions.happy * 0.004 - expressions.angry * 0.007;
        brow.rotation.z =
          side * (expressions.sad * 0.14 - expressions.angry * 0.15 + expressions.happy * 0.05);

        eyeGroups[i].position.x = side * 0.065 + clampedX * 0.003;
        eyeGroups[i].position.y = -0.022 + clampedY * 0.0025;
      }

      blushMat.opacity = 0.46 + expressions.happy * 0.32;

      const openAmt = Math.max(0.05, Math.min(1.0, lipSyncRms * 1.05));
      mouthInterior.scale.set(1.0 + expressions.happy * 0.2, openAmt * 1.0, 1);
      mouthInterior.visible = lipSyncRms > 0.04;
      mouthLipLine.scale.y = 1.0 + expressions.happy * 0.55 - expressions.sad * 0.6;

      if (killSwitchActive) {
        auraColor.setHex(0xd99bbe);
        particleMat.opacity = 0.28;
      } else {
        auraColor.setHSL(expressions.aura_hue / 360, 0.72, 0.74);
        particleMat.opacity = 0.42 + expressions.aura_intensity * 0.38;
      }
      particleMat.color.copy(auraColor);
      crystalMat.emissive.copy(auraColor);

      const posAttr = particleGeo.getAttribute("position") as THREE.BufferAttribute;
      const speedMul = killSwitchActive ? 0.2 : 0.7 + expressions.aura_intensity * 0.85;
      for (let i = 0; i < particleCount; i++) {
        const s = particleSeeds[i];
        const a = s.angle + elapsed * s.speed * speedMul;
        const px = Math.cos(a) * s.radius;
        const pz = -0.26 - Math.abs(Math.sin(a)) * 0.22;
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
