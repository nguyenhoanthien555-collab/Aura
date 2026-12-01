"""Confirmation must bind RGB/local UI state and the actual foreground window."""
from PIL import Image, ImageDraw

from agent.safety_gate import ActionSafetyGate
from tests.test_desktop_session import setup, pause


def test_actual_scratch_palette_change_is_not_accepted_as_stable():
    before=Image.new('RGB',(1280,720),'#17365d')
    after=Image.new('RGB',(1280,720),'#b3212d')
    stable,score=ActionSafetyGate.verify_target_stability(before,after,(0,0,1280,720))
    assert not stable and score>.18


def test_equal_luminance_colors_cannot_hide_screen_drift():
    before=Image.new('RGB',(640,360),(255,0,0))
    after=Image.new('RGB',(640,360),(76,76,76))
    assert before.convert('L').getpixel((0,0))==after.convert('L').getpixel((0,0))
    assert not ActionSafetyGate.verify_target_stability(before,after,(0,0,640,360))[0]


def test_local_button_change_is_detected_in_a_large_viewport():
    before=Image.new('RGB',(1280,720),'white')
    after=before.copy()
    ImageDraw.Draw(after).rectangle((100,100,180,135),fill='black')
    assert not ActionSafetyGate.verify_target_stability(before,after,(0,0,1280,720))[0]


def test_tiny_caret_change_remains_stable():
    before=Image.new('RGB',(1280,720),'white')
    after=before.copy()
    ImageDraw.Draw(after).rectangle((100,100,101,120),fill='black')
    assert ActionSafetyGate.verify_target_stability(before,after,(0,0,1280,720))[0]


def test_invalid_target_is_fail_closed():
    image=Image.new('RGB',(100,60),'white')
    assert not ActionSafetyGate.verify_target_stability(image,image,(5,5,5,6))[0]
    assert not ActionSafetyGate.verify_target_stability(image,image,(-5,0,100,60))[0]


def test_identical_pixels_do_not_authorize_a_different_foreground_window(setup,monkeypatch):
    run_id=pause(setup)
    monkeypatch.setattr('agent.computer_use_runtime.ForegroundAssertion.get_current_foreground_id',lambda *_:'different')
    result=setup.service.confirm(run_id,True)
    assert result['run']['status']=='running'
    assert 'FOCUS_STOLEN' in result['directive']['text']
    assert not setup.click.calls
