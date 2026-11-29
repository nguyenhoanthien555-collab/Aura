"""Small real visual progress must not be confused with an unchanged desktop."""
from PIL import Image, ImageDraw, ImageFont

from agent.recovery_reflex import VisualStagnationDetector


def test_text_entry_progress_survives_global_thumbnail_compaction():
    old=VisualStagnationDetector()
    detailed=VisualStagnationDetector(detail_sensitive=True)
    blank=Image.new('RGB',(1920,1080),'white')
    old.record_frame(blank);detailed.record_frame(blank)
    edited=blank.copy()
    ImageDraw.Draw(edited).text((120,180),'AURA18-unique-scratch-marker',font=ImageFont.load_default(size=24),fill='black')
    assert old.record_frame(edited)<old.delta_threshold
    assert detailed.record_frame(edited)>=detailed.delta_threshold
    assert detailed.stagnant_count==0
    for _ in range(3):
        detailed.record_frame(edited)
    assert detailed.is_stagnant


def test_caret_blink_does_not_keep_an_unchanged_desktop_alive():
    detector=VisualStagnationDetector(detail_sensitive=True)
    blank=Image.new('RGB',(1920,1080),'white')
    detector.record_frame(blank)
    for blink in range(3):
        frame=blank.copy()
        if blink%2==0:
            ImageDraw.Draw(frame).rectangle((120,180,121,200),fill='black')
        detector.record_frame(frame)
    assert detector.is_stagnant


def test_small_compression_noise_does_not_reset_stagnation():
    detector=VisualStagnationDetector(detail_sensitive=True)
    for gray in (128,129,128,129):
        detector.record_frame(Image.new('RGB',(1920,1080),(gray,gray,gray)))
    assert detector.is_stagnant
