import { useEffect, useState } from 'react';
import { buildMindStreamUrl, yunaApi } from '../api/client';
import type { InnerMindEvent, KillSignal, MindSnapshotPayload } from '../types/yuna';
import { CUE_EVENT, isAvatarCue } from '../utils/avatarPerformance';

export type StreamConnectionStatus = 'connecting' | 'live' | 'reconnecting' | 'auth_required';

interface UseMindStreamResult {
  snapshot: MindSnapshotPayload | null;
  status: StreamConnectionStatus;
  errorMessage: string | null;
  applySnapshot: React.Dispatch<React.SetStateAction<MindSnapshotPayload | null>>;
  refreshSnapshot: () => Promise<void>;
}

export function useMindStream(token: string): UseMindStreamResult {
  const [snapshot, setSnapshot] = useState<MindSnapshotPayload | null>(null);
  const [status, setStatus] = useState<StreamConnectionStatus>('connecting');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const applySnapshot = setSnapshot;

  const refreshSnapshot = async () => {
    try {
      const fresh = await yunaApi.getMindState(token);
      applySnapshot(fresh);
      setErrorMessage(null);
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to fetch mind state';
      setErrorMessage(msg);
      if (msg.toLowerCase().includes('token') || msg.toLowerCase().includes('authorization')) {
        setStatus('auth_required');
      }
    }
  };

  useEffect(() => {
    let active = true;
    let source: EventSource | null = null;
    let reconnectTimer: number | null = null;
    let lastSpeech = '';

    const connect = () => {
      if (!active) return;
      setStatus((prev) => (prev === 'live' ? 'reconnecting' : 'connecting'));

      const url = buildMindStreamUrl(token);
      source = new EventSource(url);

      source.addEventListener('snapshot', (rawEvent) => {
        if (!active) return;
        try {
          const data = JSON.parse((rawEvent as MessageEvent<string>).data) as MindSnapshotPayload;
          applySnapshot(data);
          setStatus('live');
          setErrorMessage(null);
        } catch {
          // Ignore malformed frame.
        }
      });

      source.addEventListener('mind_event', (rawEvent) => {
        if (!active) return;
        try {
          const ev = JSON.parse((rawEvent as MessageEvent<string>).data) as InnerMindEvent;
          // Only live turns should animate speech. Snapshots include historical dialogue.
          const key = ev.tick_index + '/' + ev.now_ms;
          if (key !== lastSpeech && ev.outcome.status === 'thought_applied' && ev.outcome.spoken_text) {
            lastSpeech = key;
            window.dispatchEvent(new CustomEvent('yuna_speech', {
              detail: { text: ev.outcome.spoken_text, mood: ev.mood },
            }));
          }
          setSnapshot((prev) =>
            prev
              ? {
                  ...prev,
                  affect: ev.affect,
                  mood: ev.mood,
                  autonomy_level: ev.autonomy_level,
                  tick_count: Math.max(prev.tick_count, ev.tick_index),
                  last_event: ev,
                }
              : prev,
          );
          setStatus('live');
        } catch {
          // Ignore malformed frame.
        }
      });

      source.addEventListener('avatar_cue', (rawEvent) => {
        if (!active) return;
        try {
          const cue: unknown = JSON.parse(rawEvent.data);
          if (isAvatarCue(cue)) window.dispatchEvent(new CustomEvent(CUE_EVENT, { detail: cue }));
        } catch {
          // Ignore malformed cues.
        }
      });

      source.addEventListener('kill_switch', (rawEvent) => {
        if (!active) return;
        try {
          const signal = JSON.parse(rawEvent.data) as KillSignal;
          if (typeof signal.active !== 'boolean' || !Number.isSafeInteger(signal.generation)) return;
          setSnapshot((prev) => prev && signal.generation >= prev.kill_switch.generation
            ? { ...prev, kill_switch: signal }
            : prev);
        } catch {
          // Ignore malformed signals.
        }
      });

      source.addEventListener('stop_speech', () => {
        if (active) window.dispatchEvent(new Event('yuna_stop_speech'));
      });

      source.addEventListener('lip_sync', (rawEvent) => {
        if (!active) return;
        try {
          const payload = JSON.parse((rawEvent as MessageEvent<string>).data) as {
            frames?: unknown;
            frame_ms?: unknown;
            frameMs?: unknown;
            source?: string;
          };
          if (Array.isArray(payload.frames) && payload.frames.length > 0) {
            window.postMessage(
              {
                type: 'yuna_lip_sync',
                frames: payload.frames,
                frameMs: payload.frame_ms ?? payload.frameMs ?? 20,
                source: payload.source ?? 'sse',
              },
              '*',
            );
          }
        } catch {
          // Ignore malformed lip_sync frame.
        }
      });

      source.onopen = () => {
        if (!active) return;
        setStatus('live');
        setErrorMessage(null);
      };

      source.onerror = () => {
        if (!active) return;
        source?.close();
        source = null;
        void refreshSnapshot();
        setStatus('reconnecting');
        reconnectTimer = window.setTimeout(connect, 2500);
      };
    };

    // The server always sends a snapshot first. Avoid racing it with an older REST response.
    connect();

    return () => {
      active = false;
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
      }
      source?.close();
    };
  }, [token]);

  return {
    snapshot,
    status,
    errorMessage,
    applySnapshot,
    refreshSnapshot,
  };
}
