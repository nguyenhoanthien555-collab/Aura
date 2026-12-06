import { useEffect, useRef, useState } from 'react';

type SpriteKey = 'idle' | 'blink' | 'talk_mid' | 'talk_open' | 'blink_talk';

export interface Yuna2DAvatarProps {
  mood: string;
  pleasure: number;
  arousal: number;
  killActive: boolean;
  latestSpoken?: string | null;
  targetFps?: number;
  cameraMode?: 'portrait' | 'full';
  compact?: boolean;
}

const BASE = '/studio/avatar-2d';
const SPRITE_URLS: Record<SpriteKey, string> = {
  idle: `${BASE}/idle.png`,
  blink: `${BASE}/blink.png`,
  talk_mid: `${BASE}/talk_mid.png`,
  talk_open: `${BASE}/talk_open.png`,
  blink_talk: `${BASE}/blink_talk.png`,
};

function clamp(v: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, v));
}

export function Yuna2DAvatar({
  mood,
  pleasure,
  arousal,
  killActive,
  latestSpoken,
  targetFps = 30,
  cameraMode = 'portrait',
  compact = false,
}: Yuna2DAvatarProps) {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const [activeKey, setActiveKey] = useState<SpriteKey>('idle');
  const [loaded, setLoaded] = useState(false);

  const lipSyncRef = useRef<{ frames: number[]; frameMs: number; startedAt: number } | null>(null);
  const speechBurstUntilRef = useRef<number>(0);
  const lastSpokenRef = useRef<string | null>(null);
  const stateRef = useRef({ mood, pleasure, arousal, killActive });
  stateRef.current = { mood, pleasure, arousal, killActive };

  // Preload all 5 tiny PNG sprites into browser memory (~3 MB total, 0 WebGL VRAM)
  useEffect(() => {
    let cancelled = false;
    const imgs = Object.values(SPRITE_URLS).map((src) => {
      const img = new Image();
      img.decoding = 'async';
      img.src = src;
      return img;
    });
    const markReady = () => {
      if (cancelled) return;
      setLoaded(true);
      document.documentElement.dataset.vrmLoaded = 'true';
    };
    if (imgs[0].complete && imgs[0].naturalWidth > 0) {
      markReady();
    } else {
      imgs[0].onload = markReady;
    }
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (latestSpoken && latestSpoken !== lastSpokenRef.current) {
      lastSpokenRef.current = latestSpoken;
      speechBurstUntilRef.current =
        performance.now() + Math.min(4200, 900 + latestSpoken.length * 42);
    }
  }, [latestSpoken]);

  useEffect(() => {
    const onMessage = (ev: MessageEvent) => {
      const data = ev.data as { type?: string; frames?: unknown; frameMs?: unknown } | null;
      if (!data || data.type !== 'yuna_lip_sync' || !Array.isArray(data.frames)) return;
      const frames = data.frames.map((v) => Number(v)).filter((v) => Number.isFinite(v) && v >= 0);
      if (frames.length === 0) return;
      lipSyncRef.current = {
        frames,
        frameMs: clamp(Number(data.frameMs) || 20, 5, 100),
        startedAt: performance.now(),
      };
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, []);

  useEffect(() => {
    let rafId = 0;
    let lastTime = performance.now();
    let lastRendered = 0;
    let elapsed = 0;
    let blinkTimer = 0;
    let nextBlinkIn = 3.4;
    let blinkRemaining = 0;
    let currentSprite: SpriteKey = 'idle';

    const loop = (now: number) => {
      rafId = requestAnimationFrame(loop);
      if (document.hidden) {
        lastTime = now;
        return;
      }

      const cur = stateRef.current;
      const isSpeakingNow =
        !cur.killActive && (lipSyncRef.current !== null || now < speechBurstUntilRef.current);
      const effectiveFps = isSpeakingNow || blinkRemaining > 0 ? targetFps : Math.min(targetFps, 20);
      const minFrameMs = 1000 / effectiveFps;
      if (now - lastRendered < minFrameMs - 0.5) return;
      lastRendered = now - ((now - lastRendered) % minFrameMs);

      const dt = Math.min(0.08, Math.max(0.001, (now - lastTime) / 1000));
      lastTime = now;
      elapsed += dt;

      // Natural randomized blinking
      let blinking = cur.killActive;
      if (!cur.killActive) {
        blinkTimer += dt;
        if (blinkRemaining > 0) {
          blinkRemaining -= dt;
          blinking = true;
        } else if (blinkTimer >= nextBlinkIn) {
          blinkTimer = 0;
          blinkRemaining = 0.13;
          nextBlinkIn = 3.0 + Math.random() * 2.2 - clamp(cur.arousal, 0, 1) * 0.6;
          blinking = true;
        }
      }

      // Real RMS lip-sync level (0 = closed, 1 = mid, 2 = open)
      let mouthLevel = 0;
      if (!cur.killActive) {
        const activeLip = lipSyncRef.current;
        if (activeLip) {
          const idx = Math.floor((now - activeLip.startedAt) / activeLip.frameMs);
          if (idx >= 0 && idx < activeLip.frames.length) {
            const rms = activeLip.frames[idx];
            mouthLevel = rms >= 0.24 ? 2 : rms >= 0.08 ? 1 : 0;
          } else {
            lipSyncRef.current = null;
          }
        } else if (now < speechBurstUntilRef.current) {
          const wave = Math.abs(Math.sin(now * 0.015));
          mouthLevel = wave > 0.62 ? 2 : wave > 0.28 ? 1 : 0;
        }
      }

      const nextSprite: SpriteKey = blinking
        ? mouthLevel > 0
          ? 'blink_talk'
          : 'blink'
        : mouthLevel === 2
          ? 'talk_open'
          : mouthLevel === 1
            ? 'talk_mid'
            : 'idle';

      if (nextSprite !== currentSprite) {
        currentSprite = nextSprite;
        setActiveKey(nextSprite);
      }

      // Organic breathing & gentle sway (GPU transform, zero neck distortion)
      if (wrapRef.current) {
        const t = cur.killActive ? 0 : elapsed;
        const energy = 1 + clamp(Math.max(0, cur.arousal), 0, 1) * 0.35 + (mouthLevel > 0 ? 0.25 : 0);
        const breathY = Math.sin(t * 1.75) * (compact ? 2.0 : 3.2) * energy;
        const swayDeg = Math.sin(t * 0.72) * 0.95 + (mouthLevel > 0 ? Math.sin(t * 4.2) * 0.35 : 0);
        const scaleY = 1 + Math.sin(t * 1.75) * 0.0055;
        const baseScale = cameraMode === 'portrait' && !compact ? 1.16 : 1.0;
        const baseOffsetY = cameraMode === 'portrait' && !compact ? 42 : 0;
        wrapRef.current.style.transform = `translate3d(0, ${(baseOffsetY + breathY).toFixed(2)}px, 0) scale(${baseScale}, ${(baseScale * scaleY).toFixed(4)}) rotate(${swayDeg.toFixed(2)}deg)`;
      }
    };

    rafId = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(rafId);
  }, [cameraMode, compact, targetFps]);

  return (
    <div
      style={{
        width: '100%',
        height: '100%',
        display: 'flex',
        alignItems: 'flex-end',
        justifyContent: 'center',
        overflow: 'hidden',
        background: 'transparent',
        position: 'relative',
      }}
      aria-label={`Yuna 2D Anime avatar in ${mood} mood`}
    >
      <div
        ref={wrapRef}
        style={{
          width: '100%',
          height: '100%',
          display: 'flex',
          alignItems: 'flex-end',
          justifyContent: 'center',
          transformOrigin: '50% 92%',
          willChange: 'transform',
          opacity: loaded ? 1 : 0,
          transition: 'opacity 180ms ease-out',
        }}
      >
        <img
          src={SPRITE_URLS[activeKey]}
          alt="Yuna"
          draggable={false}
          style={{
            maxWidth: '100%',
            maxHeight: '100%',
            objectFit: 'contain',
            objectPosition: '50% 100%',
            userSelect: 'none',
            pointerEvents: 'none',
            display: 'block',
          }}
        />
      </div>
    </div>
  );
}
