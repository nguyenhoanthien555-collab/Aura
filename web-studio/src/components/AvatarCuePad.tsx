import { useCallback, useEffect, useState } from 'react';
import { Heart, Smile, EyeClosed, CircleHelp, ArrowDownUp, RotateCcw } from 'lucide-react';
import { yunaApi } from '../api/client';
import { CUES, CUE_EVENT, isAvatarCue, type AvatarCue } from '../utils/avatarPerformance';

const icons = { smile: Smile, wink: EyeClosed, surprise: CircleHelp, nod: ArrowDownUp, shy: Heart, reset: RotateCcw };
const choices = Object.keys(CUES) as AvatarCue[];

export function AvatarCuePad({ token, stopped }: { token: string; stopped: boolean }) {
  const [active, setActive] = useState<AvatarCue>('reset');
  const [error, setError] = useState(false);

  const send = useCallback(async (cue: AvatarCue) => {
    if (stopped) return;
    try {
      const result = await yunaApi.pushAvatarCue(cue, token);
      setError(!result.receivers);
    } catch {
      setError(true);
    }
  }, [stopped, token]);

  useEffect(() => {
    setActive('reset');
    if (stopped) return;
    let timeout: number | undefined;
    function onCue(event: Event) {
      const cue = (event as CustomEvent).detail;
      if (!isAvatarCue(cue)) return;
      window.clearTimeout(timeout);
      setActive(cue);
      timeout = window.setTimeout(() => setActive('reset'), CUES[cue].ms);
    }
    function onKey(event: KeyboardEvent) {
      if (!event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || event.repeat || event.defaultPrevented) return;
      if (event.target instanceof HTMLElement && (event.target.isContentEditable ||
          event.target.closest('input, textarea, select, [role="textbox"]'))) return;
      const cue = choices.find((id) => event.code === 'Digit' + CUES[id].key);
      if (cue) {
        event.preventDefault();
        void send(cue);
      }
    }
    window.addEventListener(CUE_EVENT, onCue);
    window.addEventListener('keydown', onKey);
    return () => {
      window.clearTimeout(timeout);
      window.removeEventListener(CUE_EVENT, onCue);
      window.removeEventListener('keydown', onKey);
    };
  }, [send, stopped]);

  return (
    <div className="cue-pad" role="group" aria-label="Biểu cảm VTuber">
      <div className="cue-header">
        <strong>Biểu cảm</strong>
        <span role="status">{stopped ? 'Đã dừng' : error ? 'Kiểm tra kết nối Studio' :
          active === 'reset' ? 'Alt + phím số' : CUES[active].label}</span>
      </div>
      <div className="cue-buttons">
        {choices.map((id) => {
          const { label, key } = CUES[id];
          const Icon = icons[id];
          return (
            <button type="button" key={id} disabled={stopped} onClick={() => void send(id)}
              className={active === id && id !== 'reset' ? 'playing' : ''}
              title={label + ' · Alt+' + key} aria-keyshortcuts={'Alt+' + key}>
              <Icon size={22} aria-hidden="true" />
              {label}
              <kbd aria-hidden="true">{key}</kbd>
            </button>
          );
        })}
      </div>
    </div>
  );
}
