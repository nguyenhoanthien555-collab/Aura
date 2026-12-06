/**
 * YUNA 3D Desktop AI Companion (Three.js WebGL Engine).
 * Inspired by Capri & Kyndred.
 * 
 * Features:
 * - Transparent WebGL canvas (alpha: true).
 * - Stylized 3D Chibi Mascot with procedural joints (head, torso, limbs).
 * - Procedural animation states:
 *   - idle_breathe: gentle sinusoidal chest/head scaling and natural blinking.
 *   - walk_cycle: alternate leg swing, arm counter-swing, and rhythmic bounce.
 *   - sit_dangle: seated posture with legs swinging over title bar edge.
 *   - poked_squish: elastic spring squash & stretch deform with bounce recovery.
 *   - sleep_nod: head drooping, slow deep breathing.
 *   - dance_bob: rhythmic head-bobbing and arm sway.
 * - Interactive mouse raycasting (click to poke, drag to rotate 360 degrees).
 * - Manga speech bubble integration with true-friend banter.
 */

(function () {
  let scene, camera, renderer, controls;
  let characterGroup, headGroup, bodyGroup;
  let leftArm, rightArm, leftLeg, rightLeg;
  let leftEye, rightEye, mouth;
  let clock;

  // Animation & Physics State
  let currentState = 'idle'; // idle, walk, sit, poked, sleep, dance
  let stateTime = 0.0;
  let squishFactor = 1.0;
  let squishVelocity = 0.0;
  let blinkTimer = 3.0;
  let isBlinking = false;
  let speechTimeout = null;

  const BANTER_LINES = {
    poke: [
      "Ủa gì dợ? Đang ngồi yên mà chọc tớ hoài!",
      "Nhột nha bro! Tính chọc cho tớ giật mình hả?",
      "Squishhh! Nắn nót tớ thế không sợ tớ cắn cho à haha.",
      "Cậu rảnh quá ha, không lo làm việc đi mà ngồi chọc tớ!"
    ],
    vscode: [
      "Lại bắt đầu cày cuốc à bro? Đang làm tính năng gì đấy?",
      "Mở VS Code lên rồi à? Để tớ ngồi đây canh bug cho cậu nhé!"
    ],
    dance: [
      "Nhạc gì mà cuốn thế! Nhún nhảy cùng tớ nào ~",
      "Vừa nghe nhạc vừa gõ phím phiêu thế bro!"
    ]
  };

  function init() {
    const container = document.getElementById('canvas-container');
    const width = container.clientWidth || window.innerWidth;
    const height = container.clientHeight || window.innerHeight;

    // Scene
    scene = new THREE.Scene();

    // Camera (Orthographic or Perspective for cute isometric chibi feel)
    camera = new THREE.PerspectiveCamera(40, width / height, 0.1, 100);
    camera.position.set(0, 0.4, 4.0);

    // Renderer with transparent background
    renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true });
    renderer.setSize(width, height);
    renderer.setPixelRatio(window.devicePixelRatio || 1);
    renderer.shadowMap.enabled = true;
    container.appendChild(renderer.domElement);

    // OrbitControls for 360-degree inspection
    if (typeof THREE.OrbitControls !== 'undefined') {
      controls = new THREE.OrbitControls(camera, renderer.domElement);
      controls.enableDamping = true;
      controls.dampingFactor = 0.05;
      controls.enableZoom = true;
      controls.minDistance = 2.0;
      controls.maxDistance = 6.0;
      controls.target.set(0, 0.1, 0);
    }

    // Lighting (Warm studio lighting)
    const ambientLight = new THREE.AmbientLight(0xfff7ed, 1.2);
    scene.add(ambientLight);

    const dirLight = new THREE.DirectionalLight(0xffedd5, 1.4);
    dirLight.position.set(3, 5, 4);
    dirLight.castShadow = true;
    scene.add(dirLight);

    const fillLight = new THREE.DirectionalLight(0xdbeafe, 0.6);
    fillLight.position.set(-3, 2, -3);
    scene.add(fillLight);

    // Build Mascot
    buildMascot();

    clock = new THREE.Clock();

    // Event Listeners
    window.addEventListener('resize', onWindowResize);
    renderer.domElement.addEventListener('pointerdown', onPointerDown);
    renderer.domElement.addEventListener('pointerup', onPointerUp);

    // Setup initial greeting
    showSpeechBubble("Chào bro! Tớ là Yuna đây ~");

    animate();
  }

  function buildMascot() {
    characterGroup = new THREE.Group();
    scene.add(characterGroup);

    // Materials (Anthropic Warm Obsidian & Terracotta Clay Theme)
    const skinMat = new THREE.MeshStandardMaterial({
      color: 0xffdfd3,
      roughness: 0.6,
      metalness: 0.05
    });
    const hairMat = new THREE.MeshStandardMaterial({
      color: 0x2b2523,
      roughness: 0.7,
      metalness: 0.1
    });
    const outfitMat = new THREE.MeshStandardMaterial({
      color: 0xd97757, // Terracotta #D97757
      roughness: 0.5,
      metalness: 0.15
    });
    const darkAccentMat = new THREE.MeshStandardMaterial({
      color: 0x1e1d1b,
      roughness: 0.8
    });
    const eyeMat = new THREE.MeshBasicMaterial({ color: 0x1f2937 });
    const blushMat = new THREE.MeshBasicMaterial({ color: 0xf472b6, transparent: true, opacity: 0.55 });
    const mouthMat = new THREE.MeshBasicMaterial({ color: 0xbe185d });

    // 1. Torso & Hoodie
    bodyGroup = new THREE.Group();
    const torsoGeo = new THREE.CylinderGeometry(0.24, 0.32, 0.55, 16);
    const torsoMesh = new THREE.Mesh(torsoGeo, outfitMat);
    torsoMesh.position.y = 0;
    bodyGroup.add(torsoMesh);

    // Scarf / collar
    const collarGeo = new THREE.TorusGeometry(0.25, 0.06, 12, 24);
    const collarMesh = new THREE.Mesh(collarGeo, darkAccentMat);
    collarMesh.rotation.x = Math.PI / 2;
    collarMesh.position.y = 0.28;
    bodyGroup.add(collarMesh);

    // Neck (Seamlessly connects head to torso collar)
    const neckGeo = new THREE.CylinderGeometry(0.12, 0.14, 0.18, 16);
    const neckMesh = new THREE.Mesh(neckGeo, skinMat);
    neckMesh.position.y = 0.32;
    bodyGroup.add(neckMesh);

    characterGroup.add(bodyGroup);

    // 2. Head Group (Positioned seamlessly above neck)
    headGroup = new THREE.Group();
    headGroup.position.y = 0.54;

    // Head sphere (Cute chibi proportions)
    const headGeo = new THREE.SphereGeometry(0.42, 24, 24);
    const headMesh = new THREE.Mesh(headGeo, skinMat);
    headGroup.add(headMesh);

    // Hair cap
    const hairGeo = new THREE.SphereGeometry(0.44, 24, 24, 0, Math.PI * 2, 0, Math.PI * 0.6);
    const hairMesh = new THREE.Mesh(hairGeo, hairMat);
    hairMesh.rotation.x = -0.1;
    headGroup.add(hairMesh);

    // Cat ears / hair buns
    const earGeo = new THREE.ConeGeometry(0.12, 0.25, 8);
    const leftEar = new THREE.Mesh(earGeo, hairMat);
    leftEar.position.set(-0.28, 0.45, -0.05);
    leftEar.rotation.z = 0.35;
    headGroup.add(leftEar);

    const rightEar = new THREE.Mesh(earGeo, hairMat);
    rightEar.position.set(0.28, 0.45, -0.05);
    rightEar.rotation.z = -0.35;
    headGroup.add(rightEar);

    // Eyes (Safe fallback across Three.js versions)
    const eyeGeo = (typeof THREE.CapsuleGeometry !== 'undefined') ? new THREE.CapsuleGeometry(0.04, 0.06, 8, 8) : new THREE.CylinderGeometry(0.04, 0.04, 0.08, 12);
    leftEye = new THREE.Mesh(eyeGeo, eyeMat);
    leftEye.position.set(-0.15, 0.02, 0.38);
    headGroup.add(leftEye);

    rightEye = new THREE.Mesh(eyeGeo, eyeMat);
    rightEye.position.set(0.15, 0.02, 0.38);
    headGroup.add(rightEye);

    // Blush
    const blushGeo = new THREE.CircleGeometry(0.06, 12);
    const leftBlush = new THREE.Mesh(blushGeo, blushMat);
    leftBlush.position.set(-0.23, -0.07, 0.37);
    leftBlush.rotation.y = -0.25;
    headGroup.add(leftBlush);

    const rightBlush = new THREE.Mesh(blushGeo, blushMat);
    rightBlush.position.set(0.23, -0.07, 0.37);
    rightBlush.rotation.y = 0.25;
    headGroup.add(rightBlush);

    // Mouth
    const mouthGeo = new THREE.TorusGeometry(0.04, 0.015, 8, 12, Math.PI);
    mouth = new THREE.Mesh(mouthGeo, mouthMat);
    mouth.position.set(0, -0.12, 0.40);
    mouth.rotation.x = Math.PI;
    headGroup.add(mouth);

    characterGroup.add(headGroup);

    // 3. Arms
    const limbMat = skinMat;
    const sleeveMat = outfitMat;

    // Left Arm
    leftArm = new THREE.Group();
    leftArm.position.set(-0.32, 0.22, 0);
    const leftSleeve = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.07, 0.2, 12), sleeveMat);
    leftSleeve.position.y = -0.1;
    leftArm.add(leftSleeve);
    const leftHand = new THREE.Mesh(new THREE.SphereGeometry(0.07, 12, 12), limbMat);
    leftHand.position.y = -0.24;
    leftArm.add(leftHand);
    characterGroup.add(leftArm);

    // Right Arm
    rightArm = new THREE.Group();
    rightArm.position.set(0.32, 0.22, 0);
    const rightSleeve = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.07, 0.2, 12), sleeveMat);
    rightSleeve.position.y = -0.1;
    rightArm.add(rightSleeve);
    const rightHand = new THREE.Mesh(new THREE.SphereGeometry(0.07, 12, 12), limbMat);
    rightHand.position.y = -0.24;
    rightArm.add(rightHand);
    characterGroup.add(rightArm);

    // 4. Legs
    const legGeo = new THREE.CylinderGeometry(0.07, 0.06, 0.35, 12);
    const bootGeo = new THREE.SphereGeometry(0.09, 12, 12);

    // Left Leg
    leftLeg = new THREE.Group();
    leftLeg.position.set(-0.14, -0.28, 0);
    const leftLegMesh = new THREE.Mesh(legGeo, darkAccentMat);
    leftLegMesh.position.y = -0.17;
    leftLeg.add(leftLegMesh);
    const leftBoot = new THREE.Mesh(bootGeo, outfitMat);
    leftBoot.position.set(0, -0.34, 0.04);
    leftLeg.add(leftBoot);
    characterGroup.add(leftLeg);

    // Right Leg
    rightLeg = new THREE.Group();
    rightLeg.position.set(0.14, -0.28, 0);
    const rightLegMesh = new THREE.Mesh(legGeo, darkAccentMat);
    rightLegMesh.position.y = -0.17;
    rightLeg.add(rightLegMesh);
    const rightBoot = new THREE.Mesh(bootGeo, outfitMat);
    rightBoot.position.set(0, -0.34, 0.04);
    rightLeg.add(rightBoot);
    characterGroup.add(rightLeg);
  }

  function showSpeechBubble(text) {
    const bubble = document.getElementById('speech-bubble');
    if (!bubble) return;
    bubble.innerText = text;
    bubble.classList.add('visible');

    if (speechTimeout) clearTimeout(speechTimeout);
    speechTimeout = setTimeout(() => {
      bubble.classList.remove('visible');
    }, 4500);
  }

  function setMascotState(state) {
    currentState = state;
    stateTime = 0.0;
    const label = document.getElementById('state-label');
    if (label) {
      label.innerText = state.toUpperCase();
    }
  }

  let pointerDownPos = null;

  function onPointerDown(event) {
    if (event) {
      pointerDownPos = { x: event.clientX, y: event.clientY };
    }
  }

  function onPointerUp(event) {
    if (!pointerDownPos || !event) {
      triggerPoke();
      return;
    }
    const dist = Math.hypot(event.clientX - pointerDownPos.x, event.clientY - pointerDownPos.y);
    pointerDownPos = null;
    // Only poke if not rotating camera
    if (dist < 6) {
      triggerPoke();
    }
  }

  function triggerPoke() {
    // Squish spring trigger (Poke reaction)
    squishFactor = 0.72; // Squash down
    squishVelocity = 0.0;
    setMascotState('poked');

    // Pick random banter
    const lines = BANTER_LINES.poke;
    const banter = lines[Math.floor(Math.random() * lines.length)];
    showSpeechBubble(banter);
  }

  function onWindowResize() {
    const container = document.getElementById('canvas-container');
    const width = container.clientWidth || window.innerWidth;
    const height = container.clientHeight || window.innerHeight;
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height);
  }

  function animate() {
    requestAnimationFrame(animate);

    const delta = Math.min(0.1, clock.getDelta());
    stateTime += delta;

    if (controls) controls.update();

    // ---------------------------------------------------------------
    // 1. Squish Spring Physics
    // ---------------------------------------------------------------
    const springK = 180.0;
    const damping = 12.0;
    const displacement = squishFactor - 1.0;
    const springForce = -springK * displacement - damping * squishVelocity;
    squishVelocity += springForce * delta;
    squishFactor += squishVelocity * delta;

    // Apply squish factor to character group (squash & stretch volume conservation)
    const stretchFactor = 1.0 / Math.sqrt(Math.max(0.2, squishFactor));
    characterGroup.scale.set(stretchFactor, squishFactor, stretchFactor);

    // ---------------------------------------------------------------
    // 2. Eye Blinking
    // ---------------------------------------------------------------
    blinkTimer -= delta;
    if (blinkTimer <= 0) {
      isBlinking = true;
      if (blinkTimer < -0.15) {
        isBlinking = false;
        blinkTimer = 2.5 + Math.random() * 3.5;
      }
    }
    const eyeScaleY = isBlinking || currentState === 'sleep' ? 0.1 : 1.0;
    if (leftEye && rightEye) {
      leftEye.scale.y = eyeScaleY;
      rightEye.scale.y = eyeScaleY;
    }

    // ---------------------------------------------------------------
    // 3. State-Specific Skeletal/Procedural Animation Loops
    // ---------------------------------------------------------------
    const t = stateTime;

    if (currentState === 'idle') {
      // Gentle breathing
      headGroup.position.y = 0.62 + Math.sin(t * 2.5) * 0.015;
      headGroup.rotation.y = Math.sin(t * 0.8) * 0.08;
      headGroup.rotation.z = Math.sin(t * 1.2) * 0.03;
      bodyGroup.position.y = Math.sin(t * 2.5) * 0.008;

      leftArm.rotation.z = -0.15 + Math.sin(t * 2.5) * 0.05;
      rightArm.rotation.z = 0.15 - Math.sin(t * 2.5) * 0.05;
      leftArm.rotation.x = 0;
      rightArm.rotation.x = 0;

      leftLeg.rotation.x = 0;
      rightLeg.rotation.x = 0;
      characterGroup.position.y = 0;
    } else if (currentState === 'walk') {
      // Walk cycle: alternate legs and arms swinging with vertical bob
      const walkFreq = 7.0;
      const legSwing = Math.sin(t * walkFreq) * 0.55;
      leftLeg.rotation.x = legSwing;
      rightLeg.rotation.x = -legSwing;

      leftArm.rotation.x = -legSwing * 0.6;
      rightArm.rotation.x = legSwing * 0.6;

      headGroup.rotation.y = Math.sin(t * walkFreq * 0.5) * 0.1;
      characterGroup.position.y = Math.abs(Math.sin(t * walkFreq)) * 0.06;
    } else if (currentState === 'sit') {
      // Sit on title bar with dangling legs swinging gently
      characterGroup.position.y = -0.18;
      leftLeg.rotation.x = Math.PI / 2 + Math.sin(t * 2.2) * 0.18;
      rightLeg.rotation.x = Math.PI / 2 + Math.cos(t * 2.2) * 0.18;

      leftArm.rotation.x = 0.25;
      rightArm.rotation.x = 0.25;
      leftArm.rotation.z = -0.2;
      rightArm.rotation.z = 0.2;

      headGroup.position.y = 0.60 + Math.sin(t * 2.0) * 0.01;
      headGroup.rotation.x = 0.1;
    } else if (currentState === 'sleep') {
      // Sleep nod: head drooping forward, gentle slow breathing
      headGroup.rotation.x = 0.25 + Math.sin(t * 1.2) * 0.04;
      headGroup.position.y = 0.58 + Math.sin(t * 1.2) * 0.01;
      leftArm.rotation.z = -0.05;
      rightArm.rotation.z = 0.05;
      leftLeg.rotation.x = Math.PI / 2;
      rightLeg.rotation.x = Math.PI / 2;
    } else if (currentState === 'dance') {
      // Dance bob: energetic head bobbing and arm sway
      const danceFreq = 6.0;
      characterGroup.position.y = Math.abs(Math.sin(t * danceFreq)) * 0.12;
      headGroup.rotation.z = Math.sin(t * danceFreq * 0.5) * 0.25;
      headGroup.rotation.y = Math.cos(t * danceFreq * 0.5) * 0.15;
      leftArm.rotation.z = -0.5 + Math.sin(t * danceFreq) * 0.4;
      rightArm.rotation.z = 0.5 - Math.sin(t * danceFreq) * 0.4;
      leftLeg.rotation.x = Math.sin(t * danceFreq) * 0.2;
      rightLeg.rotation.x = -Math.sin(t * danceFreq) * 0.2;
    } else if (currentState === 'poked') {
      // Return to idle once squish recovers
      if (Math.abs(squishFactor - 1.0) < 0.02 && Math.abs(squishVelocity) < 0.1) {
        setMascotState('idle');
      }
    }

    renderer.render(scene, camera);
  }

  // Expose global controller
  window.YunaMascot = {
    setState: setMascotState,
    say: showSpeechBubble,
    poke: () => triggerPoke()
  };

  window.addEventListener('DOMContentLoaded', init);
})();
