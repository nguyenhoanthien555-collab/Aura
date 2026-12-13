import { Suspense, lazy, useEffect, useMemo } from 'react';
import { getStoredToken } from '../api/client';
import { Yuna2DAvatar } from '../components/Yuna2DAvatar';
import { useMindStream } from '../hooks/useMindStream';

const TransparentStage3DView = lazy(() =>
  import('./TransparentStage3DView').then((m) => ({ default: m.TransparentStageView }))
);

type OutputBgMode = 'transparent' | 'chroma-green' | 'chroma-magenta';
type CameraMode = 'portrait' | 'full';

function clamp(v: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, v));
}

export function TransparentStageView() {
  const params = useMemo(() => new URLSearchParams(window.location.search), []);
  const mode = params.get('mode') === '3d' ? '3d' : '2d';
  const rawOutput = params.get('output') || 'transparent';
  const bgMode: OutputBgMode =
    rawOutput === 'chroma-green' || rawOutput === 'chroma-magenta' ? rawOutput : 'transparent';
  const cameraMode: CameraMode = params.get('camera') === 'full' ? 'full' : 'portrait';
  const targetFps = clamp(Number(params.get('fps') || '60') || 60, 15, 60);
  const token = params.get('token') ?? getStoredToken();

  const { snapshot, events } = useMindStream(mode === '2d' ? token : '');

  useEffect(() => {
    const prevTitle = document.title;
    document.title = 'YUNA Live Stage';
    return () => {
      document.title = prevTitle;
    };
  }, []);

  useEffect(() => {
    if (mode === '3d') return;
    const html = document.documentElement;
    const body = document.body;
    const prevHtmlBg = html.style.backgroundColor;
    const prevBodyBg = body.style.backgroundColor;
    const prevHtmlBgImg = html.style.backgroundImage;
    const prevBodyBgImg = body.style.backgroundImage;
    const prevOverflow = body.style.overflow;

    const bgColor =
      bgMode === 'chroma-green'
        ? '#00ff00'
        : bgMode === 'chroma-magenta'
          ? '#ff00ff'
          : 'transparent';

    html.style.setProperty('background-color', bgColor, 'important');
    body.style.setProperty('background-color', bgColor, 'important');
    html.style.setProperty('background-image', 'none', 'important');
    body.style.setProperty('background-image', 'none', 'important');
    body.style.overflow = 'hidden';

    return () => {
      html.style.backgroundColor = prevHtmlBg;
      body.style.backgroundColor = prevBodyBg;
      html.style.backgroundImage = prevHtmlBgImg;
      body.style.backgroundImage = prevBodyBgImg;
      body.style.overflow = prevOverflow;
    };
  }, [bgMode, mode]);

  if (mode === '3d') {
    return (
      <Suspense fallback={null}>
        <TransparentStage3DView />
      </Suspense>
    );
  }

  const latestEvent = events[0];
  const latestOutcome = latestEvent?.outcome;
  const latestSpoken =
    latestOutcome && latestOutcome.status === 'thought_applied' ? latestOutcome.spoken_text : null;

  return (
    <main
      className="transparent-stage-root"
      data-tauri-drag-region=""
      aria-label="YUNA 2D Anime Transparent Output Stage"
    >
      <Yuna2DAvatar
        mood={snapshot?.mood ?? 'neutral'}
        pleasure={snapshot?.affect.pad.pleasure ?? 0.22}
        arousal={snapshot?.affect.pad.arousal ?? 0.12}
        killActive={snapshot?.kill_switch.active ?? false}
        token={token}
        latestSpoken={latestSpoken}
        targetFps={targetFps}
        cameraMode={cameraMode}
      />
    </main>
  );
}
