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
} from '../types/yuna';
import {
  DEFAULT_TRACKING_CALIBRATION,
  DEFAULT_TRACKING_SETTINGS,
  type RawHeadPose,
  TrackingFilterBank,
  createInactiveTrackingFrame,
  mapBlendshapesToFrame,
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
          ? Math.max(0.5, Math.min(2.0, parsed.headSensitivity))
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
  faceDetected: boolean;
  fps: number;
  error: string | null;
  devices: MediaDeviceInfo[];
  selectedDeviceId: string;
  setSelectedDeviceId: (id: string) => void;
  refreshDevices: () => Promise<void>;
  settings: TrackingSettings;
  updateSettings: (patch: Partial<TrackingSettings>) => void;
  livePose: FaceTrackingFrame | null;
  start: () => Promise<void>;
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
  const [faceDetected, setFaceDetected] = useState(false);
  const [fps, setFps] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [selectedDeviceId, setSelectedDeviceId] = useState<string>('');
  const [settings, setSettings] = useState<TrackingSettings>(() => loadSavedSettings());
  const [livePose, setLivePose] = useState<FaceTrackingFrame | null>(null);

  const captureVideoRef = useRef<HTMLVideoElement | null>(null);
  const previewVideoRef = useRef<HTMLVideoElement | null>(null);
  const overlayCanvasRef = useRef<HTMLCanvasElement | null>(null);

  const runningRef = useRef(false);
  const tokenRef = useRef(token);
  tokenRef.current = token;
  const settingsRef = useRef(settings);
  settingsRef.current = settings;
  const calibrationRef = useRef<TrackingCalibration>({ ...DEFAULT_TRACKING_CALIBRATION });
  const lastRawPoseRef = useRef<RawHeadPose | null>(null);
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
  const lastVideoTimeRef = useRef<number>(-1);
  const fpsSamplesRef = useRef<number[]>([]);
  const lastUiSyncRef = useRef<number>(0);

  const refreshDevices = useCallback(async () => {
    if (!navigator.mediaDevices?.enumerateDevices) return;
    try {
      const list = await navigator.mediaDevices.enumerateDevices();
      const cams = list.filter((d) => d.kind === 'videoinput');
      setDevices(cams);
      if (!selectedDeviceId && cams.length > 0 && cams[0].deviceId) {
        setSelectedDeviceId(cams[0].deviceId);
      }
    } catch {
      // Ignore enumerate failure when permissions are pending.
    }
  }, [selectedDeviceId]);

  useEffect(() => {
    void refreshDevices();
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
    setLoadingModel(true);
    try {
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
    } finally {
      setLoadingModel(false);
    }
  }, []);

  const stop = useCallback(() => {
    const wasRunning = runningRef.current;
    runningRef.current = false;
    setRunning(false);
    setFaceDetected(false);
    setFps(0);
    setLivePose(null);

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
    lastRawPoseRef.current = null;
  }, [broadcastFrame, stopMicAssist]);

  const processFrame = useCallback(() => {
    if (!runningRef.current) return;
    const video = captureVideoRef.current;
    const landmarker = landmarkerRef.current;
    if (!video || !landmarker || video.readyState < 2 || video.videoWidth <= 0) {
      return;
    }

    const now = performance.now();
    if (now - lastProcessedWallRef.current < 26) {
      return;
    }
    if (video.currentTime === lastVideoTimeRef.current && now - lastProcessedWallRef.current < 42) {
      return;
    }
    lastVideoTimeRef.current = video.currentTime;
    lastProcessedWallRef.current = now;

    // MediaPipe requires strictly increasing integer/ms timestamps across detectForVideo calls.
    const detectTs = Math.max(lastDetectTsRef.current + 1, Math.round(now));
    lastDetectTsRef.current = detectTs;

    let result: import('@mediapipe/tasks-vision').FaceLandmarkerResult;
    try {
      result = landmarker.detectForVideo(video, detectTs);
    } catch {
      return;
    }

    const samples = fpsSamplesRef.current;
    samples.push(now);
    while (samples.length > 0 && now - samples[0] > 1000) {
      samples.shift();
    }

    const landmarks = result.faceLandmarks?.[0];
    const blendshapes = result.faceBlendshapes?.[0]?.categories;
    const matrix = result.facialTransformationMatrixes?.[0]?.data;

    // Draw optional lavender landmark overlay on Studio preview canvas.
    const overlay = overlayCanvasRef.current;
    const mp = mpModuleRef.current;
    if (overlay) {
      const ctx = overlay.getContext('2d');
      if (ctx) {
        const w = overlay.width;
        const h = overlay.height;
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
            1.4,
          );
          drawConnections(
            ctx,
            landmarks,
            mp.FaceLandmarker.FACE_LANDMARKS_LEFT_EYE,
            w,
            h,
            'rgba(122, 208, 167, 0.85)',
            1.5,
          );
          drawConnections(
            ctx,
            landmarks,
            mp.FaceLandmarker.FACE_LANDMARKS_RIGHT_EYE,
            w,
            h,
            'rgba(122, 208, 167, 0.85)',
            1.5,
          );
          drawConnections(
            ctx,
            landmarks,
            mp.FaceLandmarker.FACE_LANDMARKS_LIPS,
            w,
            h,
            'rgba(217, 155, 190, 0.88)',
            1.6,
          );
          ctx.restore();
        }
      }
    }

    if (!landmarks || !blendshapes) {
      if (now - lastUiSyncRef.current >= 120) {
        lastUiSyncRef.current = now;
        setFaceDetected(false);
        setFps(samples.length);
      }
      return;
    }

    const micRms = readMicRms();
    const { frame, rawPose } = mapBlendshapesToFrame(
      { categories: blendshapes, matrixData: matrix },
      calibrationRef.current,
      settingsRef.current,
      filterBankRef.current,
      Date.now(),
      micRms,
    );
    lastRawPoseRef.current = rawPose;
    broadcastFrame(frame);

    if (now - lastUiSyncRef.current >= 100) {
      lastUiSyncRef.current = now;
      setFaceDetected(true);
      setFps(samples.length);
      setLivePose(frame);
    }
  }, [broadcastFrame, readMicRms]);

  const start = useCallback(async () => {
    if (runningRef.current) return;
    setError(null);

    if (!navigator.mediaDevices?.getUserMedia) {
      setError('Trình duyệt không hỗ trợ truy cập Camera (navigator.mediaDevices.getUserMedia).');
      return;
    }

    try {
      const constraints: MediaStreamConstraints = {
        video: {
          ...(selectedDeviceId ? { deviceId: { ideal: selectedDeviceId } } : {}),
          width: { ideal: 640 },
          height: { ideal: 480 },
          frameRate: { ideal: 30 },
        },
        audio: false,
      };
      const stream = await navigator.mediaDevices.getUserMedia(constraints);
      mediaStreamRef.current = stream;

      const captureVideo = captureVideoRef.current;
      if (!captureVideo) {
        for (const t of stream.getTracks()) t.stop();
        setError('Capture video element unavailable.');
        return;
      }
      captureVideo.srcObject = stream;
      await captureVideo.play();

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
      setRunning(true);
      openPubWs();

      // Background-tab resilient 30 Hz Web Worker ticker + requestVideoFrameCallback
      const workerCode = 'const id = setInterval(() => postMessage(0), 33); onclose = () => clearInterval(id);';
      const workerUrl = URL.createObjectURL(new Blob([workerCode], { type: 'application/javascript' }));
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
  }, [ensureLandmarker, processFrame, refreshDevices, selectedDeviceId, startMicAssist, stop]);

  const recenter = useCallback(() => {
    if (lastRawPoseRef.current) {
      calibrationRef.current = { ...lastRawPoseRef.current };
      filterBankRef.current.reset();
    }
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
        faceDetected,
        fps,
        error,
        devices,
        selectedDeviceId,
        setSelectedDeviceId,
        refreshDevices,
        settings,
        updateSettings,
        livePose,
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
          left: -9999,
          top: -9999,
          width: 2,
          height: 2,
          opacity: 0,
          pointerEvents: 'none',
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
