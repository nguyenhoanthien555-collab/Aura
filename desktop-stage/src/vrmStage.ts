import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { VRM, VRMLoaderPlugin, VRMUtils } from "@pixiv/three-vrm";
import { createProceduralYunaAvatar, type ProceduralAvatarController } from "./proceduralAvatar";
import type { ExpressionWeights, Live2DHostBridge } from "./types";

export interface StageRendererOptions {
  canvas: HTMLCanvasElement;
  live2dHook: Live2DHostBridge;
  onPoke?: () => void;
  onAvatarSourceChanged?: (label: string) => void;
}

export class YunaStageRenderer {
  private readonly renderer: THREE.WebGLRenderer;
  private readonly scene: THREE.Scene;
  private readonly camera: THREE.PerspectiveCamera;
  private readonly procedural: ProceduralAvatarController;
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
  private lipSyncRms = 0;
  private lipSyncTarget = 0;
  private pokeBounce = 0;

  private mood = "neutral";
  private killSwitchActive = false;
  private expressions: ExpressionWeights = {
    happy: 0.24,
    relaxed: 0.28,
    surprised: 0.1,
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
    this.renderer.setClearColor(0x000000, 0);

    this.scene = new THREE.Scene();

    this.camera = new THREE.PerspectiveCamera(32, 1, 0.1, 25);
    // Frame Yuna cleanly between top strip and bottom PRISMA HUD dock.
    this.camera.position.set(0, 0.12, 1.88);
    this.camera.lookAt(0, 0.08, 0);

    // PRISMA soft studio lighting rig
    const hemi = new THREE.HemisphereLight(0xf2eef9, 0x2e2646, 1.15);
    this.scene.add(hemi);

    const keyLight = new THREE.DirectionalLight(0xfff7f2, 1.35);
    keyLight.position.set(1.2, 1.8, 2.2);
    this.scene.add(keyLight);

    const skyFill = new THREE.DirectionalLight(0x8ab3da, 0.65);
    skyFill.position.set(-1.6, 0.8, 1.2);
    this.scene.add(skyFill);

    const lavenderRim = new THREE.DirectionalLight(0xb79eeb, 0.85);
    lavenderRim.position.set(-0.6, 1.3, -1.6);
    this.scene.add(lavenderRim);

    this.procedural = createProceduralYunaAvatar();
    this.scene.add(this.procedural.root);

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
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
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

  async loadVrmFile(file: File): Promise<void> {
    const objectUrl = URL.createObjectURL(file);
    try {
      const loader = new GLTFLoader();
      loader.register((parser) => new VRMLoaderPlugin(parser));
      const gltf = await loader.loadAsync(objectUrl);
      const vrm = gltf.userData.vrm as VRM | undefined;
      if (!vrm) {
        throw new Error("Selected file does not contain valid VRM metadata");
      }

      VRMUtils.removeUnnecessaryVertices(gltf.scene);
      VRMUtils.combineSkeletons(gltf.scene);
      VRMUtils.rotateVRM0(vrm);

      if (this.activeVrm) {
        this.scene.remove(this.activeVrm.scene);
        VRMUtils.deepDispose(this.activeVrm.scene);
      }

      this.activeVrm = vrm;
      this.procedural.root.visible = false;
      this.scene.add(vrm.scene);

      // Auto-frame VRM bust at camera eye level
      const box = new THREE.Box3().setFromObject(vrm.scene);
      const size = box.getSize(new THREE.Vector3());
      const center = box.getCenter(new THREE.Vector3());
      const headHeight = box.min.y + size.y * 0.78;
      vrm.scene.position.set(-center.x, -headHeight + 0.16, -center.z);

      this.onAvatarSourceChanged?.(file.name.replace(/\.vrm$/i, ""));
    } finally {
      URL.revokeObjectURL(objectUrl);
    }
  }

  restoreProceduralAvatar() {
    if (this.activeVrm) {
      this.scene.remove(this.activeVrm.scene);
      VRMUtils.deepDispose(this.activeVrm.scene);
      this.activeVrm = null;
    }
    this.procedural.root.visible = true;
    this.onAvatarSourceChanged?.("Load VRM");
  }

  private computeBlink(dt: number): number {
    this.blinkTimer += dt;
    const interval = Math.max(1.8, this.expressions.blink_interval_sec || 4.0);
    if (this.blinkDuration > 0) {
      this.blinkDuration -= dt;
      const progress = 1 - Math.max(0, this.blinkDuration) / 0.16;
      return Math.sin(progress * Math.PI);
    }
    if (this.blinkTimer >= interval) {
      this.blinkTimer = 0;
      this.blinkDuration = 0.16;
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
        em.setValue("happy", this.expressions.happy);
        em.setValue("relaxed", this.expressions.relaxed);
        em.setValue("surprised", this.expressions.surprised);
        em.setValue("angry", this.expressions.angry);
        em.setValue("sad", this.expressions.sad);
        em.setValue("blink", blinkWeight);
        em.setValue("aa", Math.min(1, this.lipSyncRms * 0.9));
        em.setValue("ih", Math.min(1, this.lipSyncRms * 0.35));
      }
      const head = this.activeVrm.humanoid?.getNormalizedBoneNode("head");
      if (head) {
        head.rotation.y = this.smoothGazeX * 0.22;
        head.rotation.x = -this.smoothGazeY * 0.14;
      }
      const chest = this.activeVrm.humanoid?.getNormalizedBoneNode("chest");
      if (chest) {
        chest.rotation.x = Math.sin(this.elapsed * 1.8) * 0.015;
      }
      this.activeVrm.update(dt);
    } else {
      this.procedural.update({
        dt,
        elapsed: this.elapsed,
        gazeX: this.smoothGazeX,
        gazeY: this.smoothGazeY,
        blinkWeight,
        lipSyncRms: this.lipSyncRms,
        expressions: this.expressions,
        pokeBounce: this.pokeBounce,
        killSwitchActive: this.killSwitchActive,
      });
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
    this.procedural.dispose();
    if (this.activeVrm) {
      VRMUtils.deepDispose(this.activeVrm.scene);
    }
    this.renderer.dispose();
  }
}
