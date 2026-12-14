import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Camera,
  CameraOff,
  Crosshair,
  Eye,
  Mic,
  RefreshCw,
  Video,
} from 'lucide-react';
import { yunaApi } from '../api/client';
import { useFaceTrackingController } from '../hooks/useFaceTracking';
import type { TrackingStatusResponse } from '../types/yuna';
import { isVirtualCameraLabel } from '../utils/faceTracking';

interface CameraTrackerPanelProps {
  token: string;
}

export function CameraTrackerPanel({ token }: CameraTrackerPanelProps) {
  const {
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
  } = useFaceTrackingController();

  const [serverStatus, setServerStatus] = useState<TrackingStatusResponse | null>(null);
  const [recenteredFlash, setRecenteredFlash] = useState(false);
  const recenterTimerRef = useRef<number | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    return () => {
      if (recenterTimerRef.current !== null) {
        window.clearTimeout(recenterTimerRef.current);
      }
    };
  }, []);

  const handleRecenter = () => {
    recenter();
    setRecenteredFlash(true);
    if (recenterTimerRef.current !== null) {
      window.clearTimeout(recenterTimerRef.current);
    }
    recenterTimerRef.current = window.setTimeout(() => {
      setRecenteredFlash(false);
      recenterTimerRef.current = null;
    }, 2000);
  };

  useEffect(() => {
    attachPreviewElements(videoRef.current, canvasRef.current);
    return () => {
      attachPreviewElements(null, null);
    };
  }, [attachPreviewElements, loadingModel, running]);

  useEffect(() => {
    let active = true;
    const poll = async () => {
      try {
        const next = await yunaApi.getTrackingStatus(token);
        if (active) {
          setServerStatus(next);
        }
      } catch {
        // Ignore transient status fetch failure when unauthenticated.
      }
    };
    void poll();
    const intervalMs = running ? 2500 : 7500;
    const timer = window.setInterval(() => {
      void poll();
    }, intervalMs);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [running, token]);

  const stageSyncCount = serverStatus?.subscriber_count ?? 0;
  const externalActive = Boolean(serverStatus?.active && !running);

  return (
    <section className="panel" aria-label="Webcam Face Tracking cho Avatar Yuna">
      <div className="panel-header">
        <div className="panel-title-group">
          <span className="kicker">WEBCAM FACE TRACKING · AVATAR STREAM</span>
          <h2 className="panel-title">Theo Dõi Camera (Stream Avatar Yuna)</h2>
        </div>
        <div className="camera-tracker-badges">
          <span className={`tag ${running ? 'mint' : externalActive ? 'sky' : ''}`}>
            <span className={`stream-dot ${running || externalActive ? 'live' : ''}`} />
            {loadingModel
              ? 'LOADING MODEL'
              : running
                ? `TRACKING · ${fps} FPS`
                : externalActive
                  ? 'EXTERNAL TRACK'
                  : 'STANDBY'}
          </span>
          {running && (
            <span className={`tag ${calibrating ? 'sky' : faceDetected ? 'violet' : 'amber'}`}>
              {calibrating
                ? 'ĐANG CĂN CHUẨN...'
                : faceDetected
                  ? 'FACE LOCKED'
                  : 'TÌM KHUÔN MẶT'}
            </span>
          )}
          <span
            className={`tag ${stageSyncCount > 0 ? 'mint' : ''}`}
            title="Số cửa sổ YUNA Live Stage / OBS đang nhận dữ liệu tracking qua WebSocket"
          >
            Stage Sync: {stageSyncCount}
          </span>
        </div>
      </div>

      <div className="panel-body camera-tracker-body">
        <div className="camera-tracker-controls">
          <div className="camera-tracker-primary-row">
            {!running ? (
              <button
                type="button"
                className="btn-primary stage-launch-btn"
                onClick={() => void start()}
                disabled={loadingModel}
              >
                <Camera size={14} />
                {loadingModel ? 'Đang nạp MediaPipe...' : 'Bật Camera Tracking'}
              </button>
            ) : (
              <button
                type="button"
                className="icon-btn barge-in-btn"
                onClick={stop}
              >
                <CameraOff size={14} />
                Tắt Camera
              </button>
            )}

            <button
              type="button"
              className="icon-btn"
              onClick={handleRecenter}
              disabled={!running}
              title="Đặt tư thế đầu và biểu cảm nghỉ hiện tại làm vị trí chuẩn (Recenter)"
            >
              <Crosshair size={13} />
              {recenteredFlash ? 'Đã căn giữa' : 'Căn Giữa'}
            </button>

            <div className="camera-device-select-wrap">
              <select
                className="field-select"
                value={selectedDeviceId}
                onChange={(e) => void switchCamera(e.target.value)}
                disabled={loadingModel}
                aria-label="Chọn thiết bị camera"
                title={activeCameraLabel || 'Chọn thiết bị camera'}
              >
                {devices.length === 0 ? (
                  <option value="">Camera mặc định</option>
                ) : (
                  devices.map((cam, idx) => (
                    <option key={cam.deviceId || `cam-${idx}`} value={cam.deviceId}>
                      {cam.label || `Camera ${idx + 1}`}
                    </option>
                  ))
                )}
              </select>
              <button
                type="button"
                className="icon-btn"
                onClick={() => void refreshDevices()}
                disabled={loadingModel}
                title="Làm mới danh sách camera"
                aria-label="Làm mới danh sách camera"
              >
                <RefreshCw size={13} />
              </button>
            </div>
          </div>

          <div className="camera-tracker-toggles-row">
            <label className="stage-checkbox-pill" title="Lật gương chuyển động đầu & mắt như soi gương">
              <input
                type="checkbox"
                checked={settings.mirror}
                onChange={(e) => updateSettings({ mirror: e.target.checked })}
              />
              <span>Gương (Mirror)</span>
            </label>

            <label
              className="stage-checkbox-pill"
              title="Kết hợp âm lượng micro để miệng Yuna mở đều khi nói"
            >
              <input
                type="checkbox"
                checked={settings.micAssist}
                onChange={(e) => updateSettings({ micAssist: e.target.checked })}
              />
              <Mic size={12} />
              <span>Mic Lip-Sync</span>
            </label>

            <label className="stage-checkbox-pill" title="Hiện lưới khuôn mặt trên khung xem trước">
              <input
                type="checkbox"
                checked={settings.showMesh}
                onChange={(e) => updateSettings({ showMesh: e.target.checked })}
              />
              <Eye size={12} />
              <span>Lưới mặt</span>
            </label>
          </div>

          <div className="camera-tracker-sliders">
            <label className="camera-slider-field">
              <div className="camera-slider-head">
                <span>Độ nhạy đầu</span>
                <span className="mono">{settings.headSensitivity.toFixed(2)}x</span>
              </div>
              <input
                type="range"
                min="0.6"
                max="2.4"
                step="0.05"
                value={settings.headSensitivity}
                onChange={(e) => updateSettings({ headSensitivity: Number(e.target.value) })}
                aria-label="Độ nhạy chuyển động đầu"
              />
            </label>

            <label className="camera-slider-field">
              <div className="camera-slider-head">
                <span>Độ mượt (One-Euro)</span>
                <span className="mono">{Math.round(settings.smoothing * 100)}%</span>
              </div>
              <input
                type="range"
                min="0"
                max="1"
                step="0.05"
                value={settings.smoothing}
                onChange={(e) => updateSettings({ smoothing: Number(e.target.value) })}
                aria-label="Độ mượt lọc rung"
              />
            </label>
          </div>
        </div>

        {(running || loadingModel) && (
          <div className="camera-preview-row">
            <div className="camera-preview-box">
              <video
                ref={videoRef}
                playsInline
                muted
                autoPlay
                className="camera-preview-video"
                style={{ transform: settings.mirror ? 'scaleX(-1)' : 'none' }}
              />
              <canvas
                ref={canvasRef}
                width={320}
                height={180}
                className="camera-preview-overlay"
              />
              <span className="camera-preview-pill" title={activeCameraLabel || undefined}>
                <Video size={11} />
                {settings.mirror ? 'MIRROR' : 'DIRECT'}
                {activeResolution ? ` · ${activeResolution}` : ''}
              </span>
            </div>

            <div className="camera-telemetry-grid" aria-label="Thông số tracking trực tiếp">
              <div className="camera-telemetry-cell">
                <span className="flag-label">Yaw</span>
                <span className="mono">{Math.round(liveTelemetry?.yawDeg ?? 0)}°</span>
              </div>
              <div className="camera-telemetry-cell">
                <span className="flag-label">Pitch</span>
                <span className="mono">{Math.round(liveTelemetry?.pitchDeg ?? 0)}°</span>
              </div>
              <div className="camera-telemetry-cell">
                <span className="flag-label">Roll</span>
                <span className="mono">{Math.round(liveTelemetry?.rollDeg ?? 0)}°</span>
              </div>
              <div className="camera-telemetry-cell">
                <span className="flag-label">Blink L/R</span>
                <span className="mono">
                  {Math.round((livePose?.eyes.blinkLeft ?? 0) * 100)}/
                  {Math.round((livePose?.eyes.blinkRight ?? 0) * 100)}
                </span>
              </div>
              <div className="camera-telemetry-cell">
                <span className="flag-label">Mouth</span>
                <span className="mono">{Math.round((livePose?.mouth.open ?? 0) * 100)}%</span>
              </div>
              <div className="camera-telemetry-cell">
                <span className="flag-label">Smile</span>
                <span className="mono">{Math.round((livePose?.expressions.smile ?? 0) * 100)}%</span>
              </div>
            </div>
          </div>
        )}

        {blackFrameWarning && (
          <div className="preflight-banner warning" role="status">
            <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8, flex: 1 }}>
              <AlertTriangle size={15} style={{ flexShrink: 0, marginTop: 2 }} />
              <span>{blackFrameWarning}</span>
            </div>
            {(() => {
              const physicalAlt = devices.find(
                (d) =>
                  d.deviceId !== '' &&
                  d.deviceId !== selectedDeviceId &&
                  !isVirtualCameraLabel(d.label),
              );
              if (!physicalAlt) return null;
              return (
                <button
                  type="button"
                  className="btn-secondary"
                  style={{ padding: '6px 11px', fontSize: 12, whiteSpace: 'nowrap' }}
                  onClick={() => void switchCamera(physicalAlt.deviceId)}
                >
                  Chuyển sang Camera thật
                </button>
              );
            })()}
          </div>
        )}

        {error && <div className="alert-inline">{error}</div>}

        <div className="stage-guide-note">
          Stream nhanh bằng Avatar Yuna: <strong>1.</strong> Chọn <strong>2.5D Anime</strong> hoặc{' '}
          <strong>3D VRM</strong> ở bảng bên dưới · <strong>2.</strong> Bấm{' '}
          <strong>Bật Camera Tracking</strong> (chạy liên tục kể cả khi thu nhỏ/đổi tab) ·{' '}
          <strong>3.</strong> Bấm <strong>Mở Cửa Sổ Yuna</strong> rồi add Window Capture{' '}
          <em>&quot;YUNA Live Stage&quot;</em> vào OBS / TikTok Live Studio.
        </div>
      </div>
    </section>
  );
}
