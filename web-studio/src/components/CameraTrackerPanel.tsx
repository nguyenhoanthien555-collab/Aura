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
  SlidersHorizontal,
} from 'lucide-react';
import { useFaceTrackingController } from '../hooks/useFaceTracking';
import { isVirtualCameraLabel } from '../utils/faceTracking';

export function CameraTrackerPanel() {
  const [expanded, setExpanded] = useState(false);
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
    start,
    stop,
    recenter,
    attachPreviewElements,
  } = useFaceTrackingController();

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

  return (
    <section className="camera-options" aria-label="Theo dõi khuôn mặt">
      <div className="control-line">
        <span><Camera size={17} />Camera</span>
        {running && <small className={faceDetected ? 'positive' : ''} role="status">
          {calibrating ? 'Đang căn…' : faceDetected ? `${fps} FPS` : 'Tìm khuôn mặt'}
        </small>}
        <button type="button" className="tool" aria-expanded={expanded}
          aria-label="Cài đặt camera" title="Cài đặt camera" onClick={() => setExpanded(!expanded)}>
          <SlidersHorizontal size={16} />
        </button>
        <button type="button" className="tool" onClick={() => running ? stop() : void start()} disabled={loadingModel}>
          {running && <CameraOff size={15} />}{loadingModel ? 'Đang bật…' : running ? 'Tắt camera' : 'Bật camera'}
        </button>
      </div>
      <div hidden={!expanded}>
        <div className="camera-tracker-controls">
          <div className="camera-tracker-primary-row">
            <button
              type="button"
              className="icon-btn"
              onClick={handleRecenter}
              disabled={!running}
              title="Đặt tư thế đầu và biểu cảm nghỉ hiện tại làm vị trí chuẩn (Recenter)"
            >
              <Crosshair size={13} />
              {recenteredFlash ? 'Đã căn giữa' : 'Căn giữa'}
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
              <span>Lật gương</span>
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
              <span>Khẩu hình theo mic</span>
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
                <span>Độ mượt</span>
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
          </div>
        )}
      </div>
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
    </section>
  );
}
