import {
  type ReactNode,
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from 'react';
import { buildTrackingWsUrl, yunaApi } from '../api/client';
import type {
  FaceTrackingFrame,
  TrackingCalibration,
  TrackingSettings,
  TrackingTelemetry,
} from '../types/yuna';
import {
  type CalibrationSample,
  DEFAULT_TRACKING_CALIBRATION,
  DEFAULT_TRACKING_SETTINGS,
  TrackingFilterBank,
  computeMedianCalibration,
  createInactiveTrackingFrame,
  isVirtualCameraLabel,
  mapBlendshapesToFrame,
  pickPreferredCamera,
  sanitizeTrackingFrame,
} from '../utils/faceTracking';

const TRACKING_CHANNEL_NAME = 'yuna_face_tracking';
const STALE_TIMEOUT_MS = 1500;
const SETTINGS_STORAGE_KEY = 'yuna.tracking.settings';

type FaceLandmarkerType = import('@mediapipe/tasks-vision').FaceLandmarker;
type FaceLandmarkerModule = typeof import('@mediapipe/tasks-vision');

function loadSavedSettings(): TrackingSettings {
  try {
    const raw = window.localStorage.getItem(SETTINGS_STORAGE_KEY);
    if (!raw) return DEFAULT_TRACKING_SETTINGS;
    const parsed = JSON.parse(raw) as Partial<TrackingSettings>;
    return {
      mirror: typeof parsed.mirror === 'boolean' ? parsed.mirror : DEFAULT_TRACKING_SETTINGS.mirror,
      headSensitivity:
        typeof parsed.headSensitivity === 'number' && Number.isFinite(parsed.headSensitivity)
          ? Math.max(0.5, Math.min(2.5, parsed.headSensitivity))
          : DEFAULT_TRACKING_SETTINGS.headSensitivity,
      smoothing:
        typeof parsed.smoothing === 'number' && Number.isFinite(parsed.smoothing)
          ? Math.max(0, Math.min(1, parsed.smoothing))
          : DEFAULT_TRACKING_SETTINGS.smoothing,
      micAssist:
        typeof parsed.micAssist === 'boolean'
          ? parsed.micAssist
          : DEFAULT_TRACKING_SETTINGS.micAssist,
      showMesh:
        typeof parsed.showMesh === 'boolean' ? parsed.showMesh : DEFAULT_TRACKING_SETTINGS.showMesh,
    };
  } catch {
    return DEFAULT_TRACKING_SETTINGS;
  }
}

export interface UseFaceTrackingReceiverResult {
  getActiveFrame: (nowMs?: number) => FaceTrackingFrame | null;
  trackingActive: boolean;
}

/**
 * High-frequency zero-rerender subscriber for webcam tracking frames over
 * WebSocket `/ws/tracking`, `BroadcastChannel`, and `window.postMessage`.
 */
export function useFaceTrackingReceiver(
  token: string,
  enabled = true,
): UseFaceTrackingReceiverResult {
  const frameRef = useRef<FaceTrackingFrame | null>(null);
  const receivedAtRef = useRef<number>(0);
  const [trackingActive, setTrackingActive] = useState(false);
  const activeStateRef = useRef(false);

  const acceptFrame = useCallback((raw: unknown) => {
    const frame = sanitizeTrackingFrame(raw);
    if (!frame) return;
    frameRef.current = frame;
    receivedAtRef.current = performance.now();
    if (frame.active !== activeStateRef.current) {
      activeStateRef.current = frame.active;
      setTrackingActive(frame.active);
    }
  }, []);

  useEffect(() => {
    if (!enabled) {
      frameRef.current = null;
      if (activeStateRef.current) {
        activeStateRef.current = false;
        setTrackingActive(false);
      }
      return;
    }

    let disposed = false;
    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;

    const connectWs = () => {
      if (disposed || typeof WebSocket === 'undefined') return;
      try {
        ws = new WebSocket(buildTrackingWsUrl(token, 'subscriber'));
      } catch {
        reconnectTimer = window.setTimeout(connectWs, 1500);
        return;
      }
      ws.onmessage = (ev) => {
        if (disposed || typeof ev.data !== 'string') return;
        try {
          acceptFrame(JSON.parse(ev.data));
        } catch {
          // Ignore malformed WS frame.
        }
      };
      ws.onclose = () => {
        if (disposed) return;
        ws = null;
        reconnectTimer = window.setTimeout(connectWs, 1500);
      };
      ws.onerror = () => {
        ws?.close();
      };
    };

    connectWs();

    let channel: BroadcastChannel | null = null;
    if (typeof BroadcastChannel !== 'undefined') {
      channel = new BroadcastChannel(TRACKING_CHANNEL_NAME);
      channel.onmessage = (ev) => {
        if (!disposed) {
          acceptFrame(ev.data);
        }
      };
    }

    const onWindowMessage = (ev: MessageEvent) => {
      if (disposed) return;
      const data = ev.data as { type?: unknown; frame?: unknown } | null;
      if (data && data.type === TRACKING_CHANNEL_NAME) {
        acceptFrame(data.frame);
      }
    };
    window.addEventListener('message', onWindowMessage);

    const staleTimer = window.setInterval(() => {
      if (
        activeStateRef.current &&
        performance.now() - receivedAtRef.current > STALE_TIMEOUT_MS
      ) {
        activeStateRef.current = false;
        setTrackingActive(false);
      }
    }, 600);

    return () => {
      disposed = true;
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
      }
      window.clearInterval(staleTimer);
      ws?.close();
      channel?.close();
      window.removeEventListener('message', onWindowMessage);
    };
  }, [acceptFrame, enabled, token]);

  const getActiveFrame = useCallback((nowMs = performance.now()): FaceTrackingFrame | null => {
    const frame = frameRef.current;
    if (!frame || !frame.active) return null;
    if (nowMs - receivedAtRef.current > STALE_TIMEOUT_MS) return null;
    return frame;
  }, []);

  return { getActiveFrame, trackingActive };
}

export interface FaceTrackingControllerValue {
  running: boolean;
  loadingModel: boolean;
  calibrating: boolean;
  faceDetected: boolean;
  fps: number;
  error: string | null;
  blackFrameWarning: string | null;
  activeCameraLabel: string;
  activeResolution: string;
  devices: MediaDeviceInfo[];
  selectedDeviceId: string;
  setSelectedDeviceId: (id: string) => void;
  switchCamera: (deviceId: string) => Promise<void>;
  refreshDevices: () => Promise<MediaDeviceInfo[]>;
  settings: TrackingSettings;
  updateSettings: (patch: Partial<TrackingSettings>) => void;
  livePose: FaceTrackingFrame | null;
  liveTelemetry: TrackingTelemetry | null;
  start: (overrideDeviceId?: string) => Promise<void>;
  stop: () => void;
  recenter: () => void;
  attachPreviewElements: (
    video: HTMLVideoElement | null,
    overlayCanvas: HTMLCanvasElement | null,
  ) => void;
}

const FaceTrackingContext = createContext<FaceTrackingControllerValue | null>(null);

function drawConnections(
  ctx: CanvasRenderingContext2D,
  landmarks: Array<{ x: number; y: number }>,
  connections: Array<{ start: number; end: number }>,
  width: number,
  height: number,
  strokeStyle: string,
  lineWidth: number,
) {
  ctx.strokeStyle = strokeStyle;
  ctx.lineWidth = lineWidth;
  ctx.beginPath();
  for (const conn of connections) {
    const a = landmarks[conn.start];
    const b = landmarks[conn.end];
    if (!a || !b) continue;
    ctx.moveTo(a.x * width, a.y * height);
    ctx.lineTo(b.x * width, b.y * height);
  }
  ctx.stroke();
}

export function FaceTrackingProvider({
  token,
  children,
}: {
  token: string;
  children: ReactNode;
}) {
  const [running, setRunning] = useState(false);
  const [loadingModel, setLoadingModel] = useState(false);
  const [calibrating, setCalibrating] = useState(false);
  const [faceDetected, setFaceDetected] = useState(false);
  const [fps, setFps] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [blackFrameWarning, setBlackFrameWarning] = useState<string | null>(null);
  const [activeCameraLabel, setActiveCameraLabel] = useState<string>('');
  const [activeResolution, setActiveResolution] = useState<string>('');
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [selectedDeviceId, setSelectedDeviceId] = useState<string>('');
  const [settings, setSettings] = useState<TrackingSettings>(() => loadSavedSettings());
  const [livePose, setLivePose] = useState<FaceTrackingFrame | null>(null);
  const [liveTelemetry, setLiveTelemetry] = useState<TrackingTelemetry | null>(null);

  const captureVideoRef = useRef<HTMLVideoElement | null>(null);
  const previewVideoRef = useRef<HTMLVideoElement | null>(null);
  const overlayCanvasRef = useRef<HTMLCanvasElement | null>(null);

  const runningRef = useRef(false);
  const tokenRef = useRef(token);
  tokenRef.current = token;
  const selectedDeviceIdRef = useRef(selectedDeviceId);
  selectedDeviceIdRef.current = selectedDeviceId;
  const activeCameraLabelRef = useRef(activeCameraLabel);
  activeCameraLabelRef.current = activeCameraLabel;
  const settingsRef = useRef(settings);
  settingsRef.current = settings;
  const calibrationRef = useRef<TrackingCalibration>({ ...DEFAULT_TRACKING_CALIBRATION });
  const calibSamplesRef = useRef<CalibrationSample[]>([]);
  const calibTargetRef = useRef<number>(10);
  const calibActiveRef = useRef<boolean>(false);
  const calibReadyAtRef = useRef<number>(0);
  const lastSampleRef = useRef<CalibrationSample | null>(null);
  const lastValidFrameRef = useRef<FaceTrackingFrame | null>(null);
  const lastValidTelemetryRef = useRef<TrackingTelemetry | null>(null);
  const lastFaceSeenMsRef = useRef<number>(0);
  const decayDoneRef = useRef<boolean>(true);
  const filterBankRef = useRef(new TrackingFilterBank(settings.smoothing));

  const mediaStreamRef = useRef<MediaStream | null>(null);
  const micStreamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const audioBufRef = useRef<Float32Array<ArrayBuffer> | null>(null);

  const landmarkerRef = useRef<FaceLandmarkerType | null>(null);
  const mpModuleRef = useRef<FaceLandmarkerModule | null>(null);
  const pubWsRef = useRef<WebSocket | null>(null);
  const wsReconnectRef = useRef<number | null>(null);
  const broadcastRef = useRef<BroadcastChannel | null>(null);
  const workerRef = useRef<Worker | null>(null);
  const workerUrlRef = useRef<string | null>(null);
  const vfcIdRef = useRef<number | null>(null);
  const lastDetectTsRef = useRef<number>(0);
  const lastProcessedWallRef = useRef<number>(0);
  const lastFrameEndWallRef = useRef<number>(0);
  const nextCooldownMsRef = useRef<number>(4);
  const isProcessingRef = useRef(false);
  const lastVideoTimeRef = useRef<number>(-1);
  const fpsSamplesRef = useRef<number[]>([]);
  const lastUiSyncRef = useRef<number>(0);
  const probeCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const lastProbeMsRef = useRef<number>(0);
  const darkSinceMsRef = useRef<number | null>(null);
  const activeResolutionRef = useRef<string>('');
  activeResolutionRef.current = activeResolution;

  const refreshDevices = useCallback(async (): Promise<MediaDeviceInfo[]> => {
    if (!navigator.mediaDevices?.enumerateDevices) return [];
    try {
      const list = await navigator.mediaDevices.enumerateDevices();
      const cams = list.filter((d) => d.kind === 'videoinput');
      setDevices(cams);
      const preferred = pickPreferredCamera(cams, selectedDeviceIdRef.current);
      if (preferred && preferred !== selectedDeviceIdRef.current) {
        setSelectedDeviceId(preferred);
      }
      return cams;
    } catch {
      return [];
    }
  }, []);

  useEffect(() => {
    void refreshDevices();
    const md = navigator.mediaDevices;
    if (!md?.addEventListener) return;
    const onChange = () => {
      void refreshDevices();
    };
    md.addEventListener('devicechange', onChange);
    return () => md.removeEventListener('devicechange', onChange);
  }, [refreshDevices]);

  const stopMicAssist = useCallback(() => {
    if (micStreamRef.current) {
      for (const track of micStreamRef.current.getTracks()) {
        track.stop();
      }
      micStreamRef.current = null;
    }
    if (audioCtxRef.current) {
      void audioCtxRef.current.close().catch(() => {});
      audioCtxRef.current = null;
    }
    analyserRef.current = null;
    audioBufRef.current = null;
  }, []);

  const startMicAssist = useCallback(async () => {
    if (!navigator.mediaDevices?.getUserMedia || micStreamRef.current) return;
    try {
      const micStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
        video: false,
      });
      const AudioCtor = window.AudioContext;
      if (!AudioCtor) {
        for (const t of micStream.getTracks()) t.stop();
        return;
      }
      const audioCtx = new AudioCtor();
      const source = audioCtx.createMediaStreamSource(micStream);
      const analyser = audioCtx.createAnalyser();
      analyser.fftSize = 512;
      analyser.smoothingTimeConstant = 0.45;
      source.connect(analyser);
      micStreamRef.current = micStream;
      audioCtxRef.current = audioCtx;
      analyserRef.current = analyser;
      audioBufRef.current = new Float32Array(new ArrayBuffer(analyser.fftSize * 4));
    } catch {
      // Mic permission declined or unavailable; keep visual-only lip-sync.
    }
  }, []);

  const readMicRms = useCallback((): number => {
    const analyser = analyserRef.current;
    const buf = audioBufRef.current;
    if (!analyser || !buf || !settingsRef.current.micAssist) return 0;
    analyser.getFloatTimeDomainData(buf);
    let sumSq = 0;
    for (let i = 0; i < buf.length; i += 1) {
      const s = buf[i];
      sumSq += s * s;
    }
    const rms = Math.sqrt(sumSq / buf.length);
    return Math.max(0, Math.min(1, (rms - 0.015) * 4.2));
  }, []);

  const updateSettings = useCallback(
    (patch: Partial<TrackingSettings>) => {
      setSettings((prev) => {
        const next: TrackingSettings = { ...prev, ...patch };
        try {
          window.localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(next));
        } catch {
          // Ignore storage restrictions.
        }
        filterBankRef.current.updateSmoothing(next.smoothing);
        if (runningRef.current) {
          if (next.micAssist && !prev.micAssist) {
            void startMicAssist();
          } else if (!next.micAssist && prev.micAssist) {
            stopMicAssist();
          }
        }
        return next;
      });
    },
    [startMicAssist, stopMicAssist],
  );

  const broadcastFrame = useCallback((frame: FaceTrackingFrame) => {
    const ws = pubWsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      try {
        ws.send(JSON.stringify(frame));
      } catch {
        // Ignore transient send error.
      }
    }
    try {
      broadcastRef.current?.postMessage(frame);
    } catch {
      // Ignore closed channel.
    }
    window.postMessage({ type: TRACKING_CHANNEL_NAME, frame }, '*');
  }, []);

  const ensureLandmarker = useCallback(async (): Promise<FaceLandmarkerType> => {
    if (landmarkerRef.current) {
      return landmarkerRef.current;
    }
    const mp = mpModuleRef.current ?? (await import('@mediapipe/tasks-vision'));
    mpModuleRef.current = mp;
    const vision = await mp.FilesetResolver.forVisionTasks('/studio/mediapipe/wasm');
    const createWithDelegate = async (delegate: 'GPU' | 'CPU') =>
      mp.FaceLandmarker.createFromOptions(vision, {
        baseOptions: {
          modelAssetPath: '/studio/mediapipe/face_landmarker.task',
          delegate,
        },
        runningMode: 'VIDEO',
        numFaces: 1,
        minFaceDetectionConfidence: 0.45,
        minFacePresenceConfidence: 0.45,
        minTrackingConfidence: 0.45,
        outputFaceBlendshapes: true,
        outputFacialTransformationMatrixes: true,
      });

    let instance: FaceLandmarkerType;
    try {
      instance = await createWithDelegate('GPU');
    } catch {
      instance = await createWithDelegate('CPU');
    }
    landmarkerRef.current = instance;
    return instance;
  }, []);

  const stop = useCallback(() => {
    const wasRunning = runningRef.current;
    runningRef.current = false;
    setRunning(false);
    setLoadingModel(false);
    setCalibrating(false);
    setFaceDetected(false);
    setFps(0);
    setLivePose(null);
    setLiveTelemetry(null);
    setActiveCameraLabel('');
    setActiveResolution('');
    setBlackFrameWarning(null);
    darkSinceMsRef.current = null;
    lastProbeMsRef.current = 0;

    if (vfcIdRef.current !== null && captureVideoRef.current && 'cancelVideoFrameCallback' in captureVideoRef.current) {
      const vid = captureVideoRef.current as HTMLVideoElement & {
        cancelVideoFrameCallback?: (id: number) => void;
      };
      vid.cancelVideoFrameCallback?.(vfcIdRef.current);
      vfcIdRef.current = null;
    }

    if (workerRef.current) {
      workerRef.current.terminate();
      workerRef.current = null;
    }
    if (workerUrlRef.current) {
      URL.revokeObjectURL(workerUrlRef.current);
      workerUrlRef.current = null;
    }

    if (wsReconnectRef.current !== null) {
      window.clearTimeout(wsReconnectRef.current);
      wsReconnectRef.current = null;
    }

    if (wasRunning) {
      const inactive = createInactiveTrackingFrame('webcam_mediapipe');
      broadcastFrame(inactive);
      void yunaApi.pushTrackingFrame(inactive, tokenRef.current).catch(() => {});
    }

    if (pubWsRef.current) {
      pubWsRef.current.onclose = null;
      pubWsRef.current.close();
      pubWsRef.current = null;
    }
    if (broadcastRef.current) {
      broadcastRef.current.close();
      broadcastRef.current = null;
    }

    if (mediaStreamRef.current) {
      for (const track of mediaStreamRef.current.getTracks()) {
        track.stop();
      }
      mediaStreamRef.current = null;
    }
    if (captureVideoRef.current) {
      captureVideoRef.current.srcObject = null;
    }
    if (previewVideoRef.current) {
      previewVideoRef.current.srcObject = null;
    }
    if (overlayCanvasRef.current) {
      const ctx = overlayCanvasRef.current.getContext('2d');
      ctx?.clearRect(0, 0, overlayCanvasRef.current.width, overlayCanvasRef.current.height);
    }
    stopMicAssist();
    filterBankRef.current.reset();
    lastSampleRef.current = null;
    lastValidFrameRef.current = null;
    lastValidTelemetryRef.current = null;
    lastFaceSeenMsRef.current = 0;
    decayDoneRef.current = true;
    calibSamplesRef.current = [];
    calibActiveRef.current = false;
    calibReadyAtRef.current = 0;
    calibrationRef.current = { ...DEFAULT_TRACKING_CALIBRATION };
  }, [broadcastFrame, stopMicAssist]);

  const processFrame = useCallback(() => {
    if (!runningRef.current || isProcessingRef.current) return;
    const previewVid = previewVideoRef.current;
    const captureVid = captureVideoRef.current;
    const video =
      previewVid && previewVid.readyState >= 2 && previewVid.videoWidth > 0
        ? previewVid
        : captureVid;
    const landmarker = landmarkerRef.current;
    if (!video || !landmarker || video.readyState < 2 || video.videoWidth <= 0) {
      return;
    }

    const now = performance.now();
    if (now - lastProcessedWallRef.current < 14 || now - lastFrameEndWallRef.current < nextCooldownMsRef.current) {
      return;
    }
    if (video.currentTime === lastVideoTimeRef.current && now - lastProcessedWallRef.current < 34) {
      return;
    }
    isProcessingRef.current = true;
    lastVideoTimeRef.current = video.currentTime;
    lastProcessedWallRef.current = now;

    if (!activeResolutionRef.current && video.videoWidth > 0 && video.videoHeight > 0) {
      setActiveResolution(`${video.videoWidth}×${video.videoHeight}`);
    }

    if (now - lastProbeMsRef.current >= 800) {
      lastProbeMsRef.current = now;
      let probe = probeCanvasRef.current;
      if (!probe) {
        probe = document.createElement('canvas');
        probe.width = 16;
        probe.height = 12;
        probeCanvasRef.current = probe;
      }
      const pCtx = probe.getContext('2d', { willReadFrequently: true });
      if (pCtx) {
        pCtx.drawImage(video, 0, 0, 16, 12);
        const pixels = pCtx.getImageData(0, 0, 16, 12).data;
        let maxLuma = 0;
        for (let i = 0; i < pixels.length; i += 4) {
          const lum = (pixels[i] + pixels[i + 1] + pixels[i + 2]) / 3;
          if (lum > maxLuma) maxLuma = lum;
        }
        if (maxLuma < 8) {
          if (darkSinceMsRef.current === null) {
            darkSinceMsRef.current = now;
          } else if (now - darkSinceMsRef.current >= 2500) {
            const camName = activeCameraLabelRef.current || 'Camera hiện tại';
            setBlackFrameWarning(
              `${camName} đang trả về khung hình đen. Hãy chọn đúng camera thật (Integrated Camera) hoặc kiểm tra màn che / phần mềm camera khác.`,
            );
          }
        } else {
          darkSinceMsRef.current = null;
          setBlackFrameWarning(null);
        }
      }
    }

    // MediaPipe requires strictly increasing integer/ms timestamps across detectForVideo calls.
    const detectTs = Math.max(lastDetectTsRef.current + 1, Math.round(now));
    lastDetectTsRef.current = detectTs;

    let result: import('@mediapipe/tasks-vision').FaceLandmarkerResult;
    try {
      result = landmarker.detectForVideo(video, detectTs);
    } catch {
      const endNow = performance.now();
      isProcessingRef.current = false;
      lastFrameEndWallRef.current = endNow;
      nextCooldownMsRef.current = endNow - now > 18 ? 10 : 2;
      return;
    }
    const endNow = performance.now();
    lastFrameEndWallRef.current = endNow;
    nextCooldownMsRef.current = endNow - now > 18 ? 10 : 2;
    isProcessingRef.current = false;

    const samples = fpsSamplesRef.current;
    samples.push(now);
    while (samples.length > 0 && now - samples[0] > 1000) {
      samples.shift();
    }

    const landmarks = result.faceLandmarks?.[0];
    const blendshapes = result.faceBlendshapes?.[0]?.categories;
    const matrix = result.facialTransformationMatrixes?.[0]?.data;

    // Draw pixel-exact lavender landmark overlay + aqua iris dots on Studio preview canvas.
    const overlay = overlayCanvasRef.current;
    const mp = mpModuleRef.current;
    if (overlay) {
      if (overlay.width !== video.videoWidth || overlay.height !== video.videoHeight) {
        overlay.width = video.videoWidth;
        overlay.height = video.videoHeight;
      }
      const ctx = overlay.getContext('2d');
      if (ctx) {
        const w = overlay.width;
        const h = overlay.height;
        const lwScale = Math.max(1, w / 320);
        ctx.clearRect(0, 0, w, h);
        if (settingsRef.current.showMesh && landmarks && mp) {
          ctx.save();
          if (settingsRef.current.mirror) {
            ctx.translate(w, 0);
            ctx.scale(-1, 1);
          }
          drawConnections(
            ctx,
            landmarks,
            mp.FaceLandmarker.FACE_LANDMARKS_FACE_OVAL,
            w,
            h,
            'rgba(183, 158, 235, 0.55)',
            1.4 * lwScale,
          );
          drawConnections(
            ctx,
            landmarks,
            mp.FaceLandmarker.FACE_LANDMARKS_LEFT_EYE,
            w,
            h,
            'rgba(122, 208, 167, 0.85)',
            1.5 * lwScale,
          );
          drawConnections(
            ctx,
            landmarks,
            mp.FaceLandmarker.FACE_LANDMARKS_RIGHT_EYE,
            w,
            h,
            'rgba(122, 208, 167, 0.85)',
            1.5 * lwScale,
          );
          drawConnections(
            ctx,
            landmarks,
            mp.FaceLandmarker.FACE_LANDMARKS_LIPS,
            w,
            h,
            'rgba(217, 155, 190, 0.88)',
            1.6 * lwScale,
          );
          if (landmarks.length >= 478) {
            ctx.fillStyle = 'rgba(139, 233, 222, 0.95)';
            const rDot = 2.4 * lwScale;
            for (const idx of [468, 473]) {
              const p = landmarks[idx];
              if (!p) continue;
              ctx.beginPath();
              ctx.arc(p.x * w, p.y * h, rDot, 0, Math.PI * 2);
              ctx.fill();
            }
          }
          ctx.restore();
        }
      }
    }

    if (!landmarks || !blendshapes) {
      const lastValid = lastValidFrameRef.current;
      const lastTel = lastValidTelemetryRef.current;
      if (lastValid && !decayDoneRef.current) {
        const absentMs = now - lastFaceSeenMsRef.current;
        if (absentMs <= 180) {
          broadcastFrame({ ...lastValid, ts: Date.now() });
        } else if (absentMs <= 580) {
          const k = Math.max(0, Math.min(1, 1 - (absentMs - 180) / 400));
          const decayed: FaceTrackingFrame = {
            active: true,
            ts: Date.now(),
            source: lastValid.source,
            head: {
              yaw: lastValid.head.yaw * k,
              pitch: lastValid.head.pitch * k,
              roll: lastValid.head.roll * k,
              x: lastValid.head.x * k,
              y: lastValid.head.y * k,
            },
            eyes: {
              blinkLeft: lastValid.eyes.blinkLeft * k,
              blinkRight: lastValid.eyes.blinkRight * k,
              gazeX: lastValid.eyes.gazeX * k,
              gazeY: lastValid.eyes.gazeY * k,
            },
            mouth: {
              open: lastValid.mouth.open * k,
              aa: lastValid.mouth.aa * k,
              ih: lastValid.mouth.ih * k,
              ou: lastValid.mouth.ou * k,
              ee: lastValid.mouth.ee * k,
              oh: lastValid.mouth.oh * k,
            },
            expressions: {
              smile: lastValid.expressions.smile * k,
              browUp: lastValid.expressions.browUp * k,
              browDown: lastValid.expressions.browDown * k,
              frown: lastValid.expressions.frown * k,
            },
          };
          broadcastFrame(decayed);
          if (now - lastUiSyncRef.current >= 100) {
            lastUiSyncRef.current = now;
            setFaceDetected(false);
            setFps(samples.length);
            setLivePose(decayed);
            if (lastTel) {
              setLiveTelemetry({
                yawDeg: lastTel.yawDeg * k,
                pitchDeg: lastTel.pitchDeg * k,
                rollDeg: lastTel.rollDeg * k,
                calibrating: calibActiveRef.current,
              });
            }
          }
        } else {
          decayDoneRef.current = true;
          const inactive = createInactiveTrackingFrame('webcam_mediapipe');
          broadcastFrame(inactive);
          filterBankRef.current.reset();
          if (now - lastUiSyncRef.current >= 100) {
            lastUiSyncRef.current = now;
            setFaceDetected(false);
            setFps(samples.length);
            setLivePose(inactive);
            setLiveTelemetry({ yawDeg: 0, pitchDeg: 0, rollDeg: 0, calibrating: calibActiveRef.current });
          }
        }
        return;
      }

      if (now - lastUiSyncRef.current >= 120) {
        lastUiSyncRef.current = now;
        setFaceDetected(false);
        setFps(samples.length);
      }
      return;
    }

    lastFaceSeenMsRef.current = now;
    decayDoneRef.current = false;

    const micRms = readMicRms();
    const { frame, sample, telemetry } = mapBlendshapesToFrame(
      { categories: blendshapes, matrixData: matrix, landmarks },
      calibrationRef.current,
      settingsRef.current,
      filterBankRef.current,
      now,
      micRms,
      Date.now(),
    );
    lastSampleRef.current = sample;

    if (calibActiveRef.current && now >= calibReadyAtRef.current) {
      calibSamplesRef.current.push(sample);
      if (calibSamplesRef.current.length >= calibTargetRef.current) {
        calibrationRef.current = computeMedianCalibration(calibSamplesRef.current);
        calibSamplesRef.current = [];
        calibActiveRef.current = false;
        filterBankRef.current.reset();
        setCalibrating(false);
      }
    }

    const nextTelemetry: TrackingTelemetry = {
      ...telemetry,
      calibrating: calibActiveRef.current,
    };
    lastValidFrameRef.current = frame;
    lastValidTelemetryRef.current = nextTelemetry;
    broadcastFrame(frame);

    if (now - lastUiSyncRef.current >= 100) {
      lastUiSyncRef.current = now;
      setFaceDetected(true);
      setFps(samples.length);
      setLivePose(frame);
      setLiveTelemetry(nextTelemetry);
    }
  }, [broadcastFrame, readMicRms]);

  const requestStreamForDevice = useCallback(async (deviceId?: string): Promise<MediaStream> => {
    if (deviceId) {
      try {
        return await navigator.mediaDevices.getUserMedia({
          video: {
            deviceId: { exact: deviceId },
            width: { ideal: 640 },
            height: { ideal: 480 },
            frameRate: { ideal: 30 },
          },
          audio: false,
        });
      } catch (err) {
        if (err instanceof DOMException && err.name === 'OverconstrainedError') {
          return navigator.mediaDevices.getUserMedia({
            video: { deviceId: { exact: deviceId } },
            audio: false,
          });
        }
        throw err;
      }
    }
    return navigator.mediaDevices.getUserMedia({
      video: { width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 30 } },
      audio: false,
    });
  }, []);

  const openBestCameraStream = useCallback(
    async (explicitId?: string): Promise<MediaStream> => {
      const initialCams = await refreshDevices();
      const targetId =
        explicitId !== undefined
          ? explicitId
          : pickPreferredCamera(initialCams, selectedDeviceIdRef.current);

      let stream: MediaStream;
      try {
        stream = await requestStreamForDevice(targetId || undefined);
      } catch (firstErr) {
        const isDeviceBusy =
          firstErr instanceof DOMException &&
          (firstErr.name === 'NotReadableError' || firstErr.name === 'AbortError');
        if (explicitId !== undefined || !isDeviceBusy) {
          throw firstErr;
        }
        // Try unlocking device labels via quick audio probe if labels/IDs were masked before permission
        try {
          const audioUnlock = await navigator.mediaDevices.getUserMedia({
            audio: true,
            video: false,
          });
          for (const t of audioUnlock.getTracks()) t.stop();
        } catch {
          // Ignore if mic unavailable or denied.
        }
        const unlocked = await navigator.mediaDevices.enumerateDevices();
        const candidates = unlocked
          .filter((d) => d.kind === 'videoinput' && d.deviceId !== '')
          .sort((a, b) => {
            const av = isVirtualCameraLabel(a.label) ? 1 : 0;
            const bv = isVirtualCameraLabel(b.label) ? 1 : 0;
            return av - bv;
          });
        let recovered: MediaStream | null = null;
        for (const cam of candidates) {
          try {
            recovered = await requestStreamForDevice(cam.deviceId);
            break;
          } catch {
            // Try next candidate.
          }
        }
        if (!recovered) {
          throw firstErr;
        }
        stream = recovered;
      }

      // Auto-upgrade away from virtual cameras when the user did not explicitly request one.
      if (explicitId === undefined) {
        const track = stream.getVideoTracks()[0];
        if (track && isVirtualCameraLabel(track.label)) {
          const allCams = (await navigator.mediaDevices.enumerateDevices()).filter(
            (d) => d.kind === 'videoinput',
          );
          const currentId = track.getSettings().deviceId;
          const physical = allCams.find(
            (d) => d.deviceId !== '' && d.deviceId !== currentId && !isVirtualCameraLabel(d.label),
          );
          if (physical) {
            try {
              const physicalStream = await requestStreamForDevice(physical.deviceId);
              for (const t of stream.getTracks()) t.stop();
              stream = physicalStream;
            } catch {
              // Keep existing stream if physical camera cannot be opened.
            }
          }
        }
      }

      return stream;
    },
    [refreshDevices, requestStreamForDevice],
  );

  const start = useCallback(
    async (overrideDeviceId?: string) => {
      if (runningRef.current) return;
      setError(null);
      setBlackFrameWarning(null);
      darkSinceMsRef.current = null;
      lastProbeMsRef.current = 0;
      calibSamplesRef.current = [];
      calibTargetRef.current = 10;
      calibActiveRef.current = true;
      calibReadyAtRef.current = 0;
      lastValidFrameRef.current = null;
      lastValidTelemetryRef.current = null;
      lastFaceSeenMsRef.current = 0;
      decayDoneRef.current = true;
      calibrationRef.current = { ...DEFAULT_TRACKING_CALIBRATION };

      if (!navigator.mediaDevices?.getUserMedia) {
        setError('Trình duyệt không hỗ trợ truy cập Camera (navigator.mediaDevices.getUserMedia).');
        return;
      }

      setLoadingModel(true);
      try {
        const stream = await openBestCameraStream(overrideDeviceId);
        mediaStreamRef.current = stream;

        const activeTrack = stream.getVideoTracks()[0];
        const actualLabel = activeTrack?.label || 'Camera';
        const actualId = activeTrack?.getSettings().deviceId;
        setActiveCameraLabel(actualLabel);
        if (actualId) {
          setSelectedDeviceId(actualId);
        }

        const captureVideo = captureVideoRef.current;
        if (!captureVideo) {
          for (const t of stream.getTracks()) t.stop();
          setError('Capture video element unavailable.');
          setLoadingModel(false);
          return;
        }
        captureVideo.srcObject = stream;
        await captureVideo.play();

        if (captureVideo.videoWidth > 0 && captureVideo.videoHeight > 0) {
          setActiveResolution(`${captureVideo.videoWidth}×${captureVideo.videoHeight}`);
        } else {
          setActiveResolution('');
        }

        if (previewVideoRef.current) {
          previewVideoRef.current.srcObject = stream;
          void previewVideoRef.current.play().catch(() => {});
        }

        await ensureLandmarker();
        await refreshDevices();

        if (settingsRef.current.micAssist) {
          await startMicAssist();
        }

        if (typeof BroadcastChannel !== 'undefined') {
          broadcastRef.current = new BroadcastChannel(TRACKING_CHANNEL_NAME);
        }

        const openPubWs = () => {
          if (!runningRef.current || typeof WebSocket === 'undefined') return;
          if (pubWsRef.current) {
            pubWsRef.current.onclose = null;
            pubWsRef.current.close();
            pubWsRef.current = null;
          }
          try {
            const ws = new WebSocket(buildTrackingWsUrl(tokenRef.current, 'publisher'));
            ws.onclose = () => {
              if (!runningRef.current) return;
              pubWsRef.current = null;
              wsReconnectRef.current = window.setTimeout(openPubWs, 1500);
            };
            ws.onerror = () => {
              ws.close();
            };
            pubWsRef.current = ws;
          } catch {
            wsReconnectRef.current = window.setTimeout(openPubWs, 1500);
          }
        };

        runningRef.current = true;
        calibReadyAtRef.current = performance.now() + 500;
        calibActiveRef.current = true;
        setCalibrating(true);
        setRunning(true);
        setLoadingModel(false);
        openPubWs();

        // Background-tab resilient 60 Hz Web Worker ticker + requestVideoFrameCallback
        const workerCode =
          'const id = setInterval(() => postMessage(0), 16); onclose = () => clearInterval(id);';
        const workerUrl = URL.createObjectURL(
          new Blob([workerCode], { type: 'application/javascript' }),
        );
        workerUrlRef.current = workerUrl;
        const worker = new Worker(workerUrl);
        worker.onmessage = () => processFrame();
        workerRef.current = worker;

        const vidWithVfc = captureVideo as HTMLVideoElement & {
          requestVideoFrameCallback?: (cb: () => void) => number;
        };
        if (typeof vidWithVfc.requestVideoFrameCallback === 'function') {
          const onVideoFrame = () => {
            if (!runningRef.current) return;
            processFrame();
            vfcIdRef.current = vidWithVfc.requestVideoFrameCallback!(onVideoFrame);
          };
          vfcIdRef.current = vidWithVfc.requestVideoFrameCallback(onVideoFrame);
        }
      } catch (err) {
        stop();
        setError(
          err instanceof Error
            ? err.message
            : 'Không thể bật camera tracking. Hãy kiểm tra quyền Camera trên Windows/trình duyệt.',
        );
      }
    },
    [
      ensureLandmarker,
      openBestCameraStream,
      processFrame,
      refreshDevices,
      startMicAssist,
      stop,
    ],
  );

  const switchCamera = useCallback(
    async (deviceId: string) => {
      setSelectedDeviceId(deviceId);
      if (runningRef.current) {
        stop();
        await start(deviceId);
      }
    },
    [start, stop],
  );

  const recenter = useCallback(() => {
    if (lastSampleRef.current) {
      calibrationRef.current = computeMedianCalibration([lastSampleRef.current]);
      filterBankRef.current.reset();
    }
    calibSamplesRef.current = [];
    calibTargetRef.current = 6;
    calibReadyAtRef.current = performance.now();
    calibActiveRef.current = true;
    setCalibrating(true);
  }, []);

  const attachPreviewElements = useCallback(
    (video: HTMLVideoElement | null, overlayCanvas: HTMLCanvasElement | null) => {
      previewVideoRef.current = video;
      overlayCanvasRef.current = overlayCanvas;
      if (video && mediaStreamRef.current) {
        if (video.srcObject !== mediaStreamRef.current) {
          video.srcObject = mediaStreamRef.current;
        }
        void video.play().catch(() => {});
      }
    },
    [],
  );

  useEffect(() => {
    return () => {
      stop();
      landmarkerRef.current?.close();
      landmarkerRef.current = null;
    };
  }, [stop]);

  return (
    <FaceTrackingContext.Provider
      value={{
        running,
        loadingModel,
        calibrating,
        faceDetected,
        fps,
        error,
        blackFrameWarning,
        activeCameraLabel,
        activeResolution,
        devices,
        selectedDeviceId,
        setSelectedDeviceId,
        switchCamera,
        refreshDevices,
        settings,
        updateSettings,
        livePose,
        liveTelemetry,
        start,
        stop,
        recenter,
        attachPreviewElements,
      }}
    >
      <video
        ref={captureVideoRef}
        playsInline
        muted
        autoPlay
        aria-hidden="true"
        style={{
          position: 'fixed',
          right: 0,
          bottom: 0,
          width: 16,
          height: 12,
          opacity: 0.001,
          pointerEvents: 'none',
          zIndex: -1,
        }}
      />
      {children}
    </FaceTrackingContext.Provider>
  );
}

export function useFaceTrackingController(): FaceTrackingControllerValue {
  const ctx = useContext(FaceTrackingContext);
  if (!ctx) {
    throw new Error('useFaceTrackingController must be used inside <FaceTrackingProvider>.');
  }
  return ctx;
}
