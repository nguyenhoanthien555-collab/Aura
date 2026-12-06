import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { VRM, VRMLoaderPlugin, VRMUtils } from "@pixiv/three-vrm";
import type { ExpressionWeights, Live2DHostBridge } from "./types";

export interface StageRendererOptions {
  canvas: HTMLCanvasElement;
  live2dHook: Live2DHostBridge;
  onPoke?: () => void;
  onAvatarSourceChanged?: (label: string) => void;
}

const approach = (current: number, target: number, speed: number, dt: number): number =>
  Math.abs(current - target) < 0.0001
    ? target
    : target + (current - target) * Math.exp(-speed * dt);

export class YunaStageRenderer {
  private readonly renderer: THREE.WebGLRenderer;
  private readonly scene: THREE.Scene;
  private readonly camera: THREE.PerspectiveCamera;
  private readonly live2dHook: Live2DHostBridge;
  private readonly onAvatarSourceChanged?: (label: string) => void;

  private activeVrm: VRM | null = null;
  private rafId = 0;
  private lastTime = performance.now();
  private elapsed = 0;

  private targetGazeX = 0;
  private targetGazeY = 0;
  private smoothGazeX = 0;
  private smoothGazeY = 0;

  private blinkTimer = 0;
  private blinkDuration = 0;
  private doubleBlinkQueued = false;
  private lipSyncRms = 0;
  private lipSyncTarget = 0;
  private pokeBounce = 0;

  private mood = "neutral";
  private killSwitchActive = false;
  private expressions: ExpressionWeights = {
    happy: 0.2,
    relaxed: 0.22,
    surprised: 0.05,
    angry: 0,
    sad: 0,
    blink_interval_sec: 4.0,
    aura_hue: 268,
    aura_intensity: 0.52,
  };

  constructor(options: StageRendererOptions) {
    this.live2dHook = options.live2dHook;
    this.onAvatarSourceChanged = options.onAvatarSourceChanged;

    this.renderer = new THREE.WebGLRenderer({
      canvas: options.canvas,
      alpha: true,
      antialias: true,
      powerPreference: "high-performance",
      preserveDrawingBuffer: true,
    });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.NoToneMapping;
    this.renderer.toneMappingExposure = 1;
    this.renderer.setClearColor(0x000000, 0);

    this.scene = new THREE.Scene();

    this.camera = new THREE.PerspectiveCamera(28, 1, 0.01, 100);
    // Calibrated lighting rig from YUNA-VTuber studio viewer for VRoid MToon materials.
    const hemi = new THREE.HemisphereLight(0xfff6ff, 0x8b91ad, 0.88);
    this.scene.add(hemi);

    const key = new THREE.DirectionalLight(0xfff6ed, 0.92);
    key.position.set(-2, 3, 4);
    this.scene.add(key);

    const rim = new THREE.DirectionalLight(0xd3c1ff, 0.45);
    rim.position.set(2, 2, -2);
    this.scene.add(rim);

    const fill = new THREE.DirectionalLight(0xd3fff6, 0.25);
    fill.position.set(2, 1, 3);
    this.scene.add(fill);

    this.resize();
    window.addEventListener("resize", this.handleResize);
    window.addEventListener("pointermove", this.handlePointerMove);
    options.canvas.addEventListener("click", () => {
      this.pokeBounce = 1.0;
      options.onPoke?.();
    });

    this.rafId = requestAnimationFrame(this.loop);
  }

  private handleResize = () => {
    this.resize();
  };

  private handlePointerMove = (ev: PointerEvent) => {
    const w = window.innerWidth || 1;
    const h = window.innerHeight || 1;
    this.targetGazeX = ((ev.clientX / w) * 2 - 1) * 0.9;
    this.targetGazeY = (-(ev.clientY / h) * 2 + 1) * 0.7;
  };

  resize() {
    const parent = this.renderer.domElement.parentElement;
    const width = Math.max(1, parent?.clientWidth ?? window.innerWidth);
    const height = Math.max(1, parent?.clientHeight ?? window.innerHeight);
    const aspect = width / height;
    this.renderer.setSize(width, height, false);
    this.camera.aspect = aspect;
    // Place Yuna's portrait bust clearly between top strip and bottom PRISMA dock.
    this.camera.position.set(0.02, 1.32, Math.max(1.45, 1.12 / Math.max(0.45, aspect)));
    this.camera.lookAt(0, 1.24, 0);
    this.camera.updateProjectionMatrix();
  }

  setAffectState(weights: ExpressionWeights, mood: string, killSwitchActive: boolean) {
    this.expressions = weights;
    this.mood = mood;
    this.killSwitchActive = killSwitchActive;
  }

  setLipSyncRms(rms: number) {
    this.lipSyncTarget = Math.max(0, Math.min(1, rms));
  }

  private mountVrm(vrm: VRM, sceneRoot: THREE.Object3D, label: string) {
    const metaVersion = (vrm.meta as { metaVersion?: string } | undefined)?.metaVersion;
    if (metaVersion === "0") {
      VRMUtils.rotateVRM0(vrm);
    }

    sceneRoot.traverse((obj) => {
      if ((obj as THREE.Mesh).isMesh) {
        obj.frustumCulled = false;
      }
    });

    if (this.activeVrm) {
      this.scene.remove(this.activeVrm.scene);
      VRMUtils.deepDispose(this.activeVrm.scene);
    }

    this.activeVrm = vrm;
    this.scene.add(vrm.scene);
    this.applyVrmRestAndIdlePose(vrm, 1.0);
    vrm.update(0.016);
    this.renderer.render(this.scene, this.camera);

    document.documentElement.dataset.vrmLoaded = "true";
    this.onAvatarSourceChanged?.(label);
  }

  async loadVrmFromArrayBuffer(buffer: ArrayBuffer, label = "YUNA VRoid"): Promise<void> {
    const loader = new GLTFLoader();
    loader.register((parser) => new VRMLoaderPlugin(parser));
    const gltf = await loader.parseAsync(buffer, "");
    const vrm = gltf.userData.vrm as VRM | undefined;
    if (!vrm) {
      throw new Error("Loaded GLB does not contain valid VRM metadata");
    }
    this.mountVrm(vrm, gltf.scene, label);
  }

  async loadVrmUrl(url: string, label = "YUNA VRoid"): Promise<void> {
    const loader = new GLTFLoader();
    loader.register((parser) => new VRMLoaderPlugin(parser));
    const gltf = await loader.loadAsync(url);
    const vrm = gltf.userData.vrm as VRM | undefined;
    if (!vrm) {
      throw new Error(`Resource at ${url} does not contain valid VRM metadata`);
    }
    this.mountVrm(vrm, gltf.scene, label);
  }

  async loadVrmFile(file: File): Promise<void> {
    const buffer = await file.arrayBuffer();
    await this.loadVrmFromArrayBuffer(buffer, file.name.replace(/\.(vrm|glb)$/i, ""));
  }

  private rotateBone(
    vrm: VRM,
    name: Parameters<NonNullable<VRM["humanoid"]>["getNormalizedBoneNode"]>[0],
    x: number,
    y: number,
    z: number,
    dt: number,
    immediate = false
  ) {
    const bone = vrm.humanoid?.getNormalizedBoneNode(name);
    if (!bone) return;
    if (immediate) {
      bone.rotation.set(x, y, z);
    } else {
      bone.rotation.set(
        approach(bone.rotation.x, x, 11, dt),
        approach(bone.rotation.y, y, 11, dt),
        approach(bone.rotation.z, z, 11, dt)
      );
    }
  }

  private applyVrmRestAndIdlePose(vrm: VRM, dt: number, immediate = false) {
    const freeze = this.killSwitchActive;
    const t = freeze ? 0 : this.elapsed;
    const breath = freeze ? 0 : Math.sin(t * 1.55) * 0.014;
    const sway = freeze ? 0 : Math.sin(t * 0.51) * 0.016 + Math.sin(t * 0.23 + 0.7) * 0.008;

    this.rotateBone(vrm, "hips", 0, Math.sin(t * 0.39) * 0.008, 0, dt, immediate);
    this.rotateBone(vrm, "spine", breath * 0.4, Math.sin(t * 0.33) * 0.01, sway, dt, immediate);
    this.rotateBone(vrm, "chest", breath, Math.sin(t * 0.37) * 0.018, -sway * 0.35, dt, immediate);
    this.rotateBone(
      vrm,
      "neck",
      -this.smoothGazeY * 0.05,
      this.smoothGazeX * 0.08,
      0,
      dt,
      immediate
    );
    this.rotateBone(
      vrm,
      "head",
      Math.sin(t * 0.69) * 0.022 - this.smoothGazeY * 0.1 + this.pokeBounce * 0.06,
      Math.sin(t * 0.37) * 0.032 + this.smoothGazeX * 0.18,
      Math.sin(t * 0.53) * 0.025 + this.pokeBounce * 0.04,
      dt,
      immediate
    );

    // Relaxed A-pose arms & curled fingers matching YUNA-VTuber studio motion.js
    this.rotateBone(vrm, "leftUpperArm", -0.075, 0, -1.41 + Math.sin(t * 0.78) * 0.013, dt, immediate);
    this.rotateBone(vrm, "rightUpperArm", -0.075, 0, 1.41 + Math.sin(t * 0.78 + 1) * 0.013, dt, immediate);
    this.rotateBone(vrm, "leftLowerArm", -0.18, -0.08, -0.06, dt, immediate);
    this.rotateBone(vrm, "rightLowerArm", -0.18, 0.08, 0.06, dt, immediate);
    this.rotateBone(vrm, "leftHand", 0, 0, -0.045, dt, immediate);
    this.rotateBone(vrm, "rightHand", 0, 0, 0.045, dt, immediate);

    const sides = ["left", "right"] as const;
    const fingers = ["Index", "Middle", "Ring", "Little"] as const;
    for (const side of sides) {
      const sign = side === "left" ? -1 : 1;
      for (const finger of fingers) {
        const curl = 0.09 + (finger === "Little" ? 0.07 : 0);
        this.rotateBone(vrm, `${side}${finger}Proximal`, 0, 0, sign * curl, dt, immediate);
        this.rotateBone(vrm, `${side}${finger}Intermediate`, 0, 0, sign * curl * 0.7, dt, immediate);
        this.rotateBone(vrm, `${side}${finger}Distal`, 0, 0, sign * curl * 0.4, dt, immediate);
      }
    }

    const eyeYaw = Math.sin(t * 0.31) * 0.018 + this.smoothGazeX * 0.035;
    const eyePitch = Math.sin(t * 0.27) * 0.006 - this.smoothGazeY * 0.02;
    this.rotateBone(vrm, "leftEye", eyePitch, eyeYaw, 0, dt, immediate);
    this.rotateBone(vrm, "rightEye", eyePitch, eyeYaw, 0, dt, immediate);
  }

  private computeBlink(dt: number): number {
    if (this.killSwitchActive) {
      return 0.35;
    }
    this.blinkTimer += dt;
    const interval = Math.max(2.2, this.expressions.blink_interval_sec || 4.0);
    if (this.blinkDuration > 0) {
      this.blinkDuration -= dt;
      const progress = 1 - Math.max(0, this.blinkDuration) / 0.14;
      return Math.sin(progress * Math.PI);
    }
    if (this.doubleBlinkQueued && this.blinkTimer >= 0.24) {
      this.doubleBlinkQueued = false;
      this.blinkTimer = 0;
      this.blinkDuration = 0.14;
      return 0;
    }
    if (this.blinkTimer >= interval) {
      this.blinkTimer = 0;
      this.blinkDuration = 0.14;
      this.doubleBlinkQueued = Math.random() < 0.22;
    }
    return 0;
  }

  private loop = (now: number) => {
    const dt = Math.min(0.05, Math.max(0.001, (now - this.lastTime) / 1000));
    this.lastTime = now;
    this.elapsed += dt;

    this.smoothGazeX += (this.targetGazeX - this.smoothGazeX) * 0.08;
    this.smoothGazeY += (this.targetGazeY - this.smoothGazeY) * 0.08;
    this.lipSyncRms += (this.lipSyncTarget - this.lipSyncRms) * 0.25;
    this.lipSyncTarget *= 0.92;
    this.pokeBounce *= Math.exp(-dt * 7.5);

    const blinkWeight = this.computeBlink(dt);

    if (this.activeVrm) {
      const em = this.activeVrm.expressionManager;
      if (em) {
        // Keep facial blendshapes subtle & authentic like YUNA-VTuber motion.js.
        em.setValue("happy", Math.min(0.42, this.expressions.happy * 0.65));
        em.setValue("relaxed", Math.min(0.24, Math.max(0.08, this.expressions.relaxed * 0.45)));
        em.setValue("surprised", Math.min(0.38, this.expressions.surprised * 0.55));
        em.setValue("angry", Math.min(0.32, this.expressions.angry * 0.5));
        em.setValue("sad", Math.min(0.32, this.expressions.sad * 0.5));
        em.setValue("blink", blinkWeight);
        em.setValue("aa", Math.min(0.32, this.lipSyncRms * 0.45));
        em.setValue("ih", Math.min(0.14, this.lipSyncRms * 0.2));
      }
      this.applyVrmRestAndIdlePose(this.activeVrm, dt, false);
      this.activeVrm.update(dt);
    }

    this.live2dHook.syncFrame({
      dt,
      elapsed: this.elapsed,
      gazeX: this.smoothGazeX,
      gazeY: this.smoothGazeY,
      lipSyncRms: this.lipSyncRms,
      blinkWeight,
      expressions: this.expressions,
      mood: this.mood,
    });

    this.renderer.render(this.scene, this.camera);
    this.rafId = requestAnimationFrame(this.loop);
  };

  dispose() {
    cancelAnimationFrame(this.rafId);
    window.removeEventListener("resize", this.handleResize);
    window.removeEventListener("pointermove", this.handlePointerMove);
    if (this.activeVrm) {
      VRMUtils.deepDispose(this.activeVrm.scene);
    }
    this.renderer.dispose();
  }
}
