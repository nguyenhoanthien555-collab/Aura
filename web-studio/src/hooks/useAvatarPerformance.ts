import { useEffect, useState } from 'react';
import { AvatarPerformance, CUE_EVENT, isAvatarCue } from '../utils/avatarPerformance';
import { sanitizeLipSyncEnvelope } from '../utils/lipSync';

export function useAvatarPerformance(stopped: boolean, latestSpoken?: string | null) {
  const [player] = useState(() => new AvatarPerformance());

  useEffect(() => {
    if (stopped) {
      player.stop();
      return;
    }
    const onCue = (event: Event) => {
      const cue = (event as CustomEvent).detail;
      if (isAvatarCue(cue)) player.trigger(cue, performance.now());
    };
    const onSpeech = (event: Event) => {
      const speech = (event as CustomEvent).detail;
      if (typeof speech?.text === 'string' && speech.text) {
        player.speak(speech.text, performance.now(), speech.mood);
      }
    };
    const onAudio = (event: MessageEvent) => {
      const data = event.data;
      if (data?.type !== 'yuna_lip_sync') return;
      const env = sanitizeLipSyncEnvelope(data.frames, data.frameMs ?? data.frame_ms, data.source);
      if (env) player.play(env, performance.now());
    };
    const interrupt = () => player.stopSpeech();
    window.addEventListener('yuna_stop_speech', interrupt);
    window.addEventListener(CUE_EVENT, onCue);
    window.addEventListener('yuna_speech', onSpeech);
    window.addEventListener('message', onAudio);
    return () => {
      window.removeEventListener('yuna_stop_speech', interrupt);
      window.removeEventListener(CUE_EVENT, onCue);
      window.removeEventListener('yuna_speech', onSpeech);
      window.removeEventListener('message', onAudio);
    };
  }, [player, stopped]);

  useEffect(() => {
    if (latestSpoken && !stopped) player.speak(latestSpoken, performance.now());
  }, [player, latestSpoken, stopped]);

  return player;
}
