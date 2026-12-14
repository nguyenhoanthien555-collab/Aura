import { Suspense, lazy, useCallback, useEffect, useMemo, useState } from 'react';
import { getStoredToken } from '../api/client';
import { Yuna2DAvatar } from '../components/Yuna2DAvatar';
import { useMindStream } from '../hooks/useMindStream';
import type { StageAvatarProps } from '../types/yuna';

const TransparentStage3DView = lazy(() =>
  import('./TransparentStage3DView').then((m) => ({ default: m.TransparentStage3DView }))
);

type OutputBgMode = 'transparent' | 'chroma-green' | 'chroma-magenta';

function clamp(v: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, v));
}

export function TransparentStageView() {
  const params = useMemo(() => new URLSearchParams(window.location.search), []);
  const mode = params.get('mode') === '3d' ? '3d' : '2d';
  const rawOutput = params.get('output') || 'transparent';
  const bgMode: OutputBgMode =
    rawOutput === 'chroma-green' || rawOutput === 'chroma-magenta' ? rawOutput : 'transparent';
  const targetFps = clamp(Number(params.get('fps') || '60') || 60, 15, 60);
  const token = params.get('token') ?? getStoredToken();

  const { snapshot } = useMindStream(token);
  const [fallback, setFallback] = useState(false);
  const onUnavailable = useCallback(() => setFallback(true), []);
  const avatar: StageAvatarProps = {
    mood: snapshot?.mood ?? 'neutral',
    pleasure: snapshot?.affect.pad.pleasure ?? 0.22,
    arousal: snapshot?.affect.pad.arousal ?? 0.12,
    killActive: snapshot?.kill_switch.active ?? false,
    token,
    targetFps,
    cameraMode: params.get('camera') === 'full' ? 'full' : 'portrait',
  };

  useEffect(() => {
    const prevTitle = document.title;
    document.title = 'YUNA Live Stage';
    return () => {
      document.title = prevTitle;
    };
  }, []);

  useEffect(() => {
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
  }, [bgMode]);

  if (mode === '3d' && !fallback) {
    return (
      <Suspense fallback={null}>
        <TransparentStage3DView
          {...avatar}
          antialias={params.get('aa') !== '0'}
          accessories={params.get('acc') !== '0'}
          onUnavailable={onUnavailable}
        />
      </Suspense>
    );
  }

  return (
    <main
      className="transparent-stage-root"
      data-tauri-drag-region=""
      data-vrm-fallback={fallback || undefined}
      aria-label="YUNA 2D Anime Transparent Output Stage"
    >
      <Yuna2DAvatar {...avatar} />
    </main>
  );
}
