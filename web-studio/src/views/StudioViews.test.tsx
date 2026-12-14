import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { FaceTrackingProvider } from '../hooks/useFaceTracking';
import { OsuGameDeckView } from './OsuGameDeckView';
import { StudioMindView } from './StudioMindView';

function renderStage(visible = true) {
  return renderToStaticMarkup(
    <FaceTrackingProvider token="">
      <StudioMindView visible={visible} token="" snapshot={null} onOpenOsuDeck={() => {}} />
    </FaceTrackingProvider>,
  );
}

describe('Studio operator controls', () => {
  it('keeps the avatar, six cues and camera available before the live status arrives', () => {
    const html = renderStage();
    expect(html).toContain('Mở cửa sổ Yuna');
    expect(html).toContain('Bật camera');
    expect(html.match(/aria-keyshortcuts="Alt\+[0-5]"/g)).toHaveLength(6);
    expect(html).toMatch(/class="start-session"[^>]*disabled/);
    expect(html).not.toContain('Inner Thought Stream');
  });

  it('does not mount a second preview or shortcut pad on the song tab', () => {
    const html = renderStage(false);
    // The provider keeps its tracking video alive when switching tabs.
    expect(html).toContain('<video');
    expect(html).not.toMatch(/<canvas|cue-pad|preview-scene/);
  });

  it('opens the song library in simulation and keeps fault injection out of the operator controls', () => {
    const html = renderToStaticMarkup(<OsuGameDeckView token="" />);
    expect(html).toMatch(/aria-pressed="true"[^>]*>Mô phỏng/);
    expect(html).toContain('Thư viện bài hát');
    expect(html).toContain('Hàng đợi');
    expect(html).toContain('Căn chuột và chỉnh nhịp');
    expect(html).not.toMatch(/Fault Test|Gửi Request|recent_brain_events/);
  });
});
