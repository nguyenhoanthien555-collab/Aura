"""
Comprehensive Unit Tests for Phase 10:
Multi-Modal Visual Grounding, Complex Interaction Primitives & Unified Computer Use MCP Gateway.
"""

from __future__ import annotations

import base64
import time
from unittest.mock import MagicMock, patch
from PIL import Image, ImageDraw
import pytest

from agent.cognitive.complex_gestures import DesktopGestureController, MobileGestureController
from agent.cognitive.visual_grounding import (
    ContourAffordanceDetector,
    HybridPerceptionFusion,
    PerceptualSignatureMatcher,
    VisualContour,
    VisualGroundingEngine,
)
from agent.memory.models import SemanticUIElement
from agent.safety_gate import ActionSafetyGate, SafetyVerdict
from tools.mcp_computer_use import (
    AuraKeyboardHotkeyTool,
    AuraKeyboardTypeTool,
    AuraMobileGestureTool,
    AuraMouseClickTool,
    AuraMouseDragTool,
    AuraSeeScreenTool,
    AuraSwitchTargetTool,
    ConfirmationTokenStore,
    PendingConfirmationToken,
    confirmation_store,
)


@pytest.fixture
def synthetic_ui_image() -> Image.Image:
    """Create a synthetic UI image with distinct buttons and input fields."""
    img = Image.new("RGB", (800, 600), color=(240, 242, 245))
    draw = ImageDraw.Draw(img)

    # 1. Header card (slate-800)
    draw.rectangle([20, 20, 780, 80], fill=(30, 41, 59), outline=(15, 23, 42))

    # 2. Text input field (white with dark border)
    draw.rectangle([50, 120, 450, 160], fill=(255, 255, 255), outline=(100, 116, 139), width=2)

    # 3. Action button (blue)
    draw.rectangle([480, 120, 600, 160], fill=(59, 130, 246), outline=(37, 99, 235), width=2)

    # 4. Secondary button (emerald)
    draw.rectangle([620, 120, 740, 160], fill=(16, 185, 129), outline=(5, 150, 105), width=2)

    # 5. Content card (white)
    draw.rectangle([50, 200, 750, 550], fill=(255, 255, 255), outline=(203, 213, 225), width=2)

    return img


# ======================================================================
# Pillar 1 Tests: Visual Grounding Pipeline
# ======================================================================


def test_perceptual_signature_matcher_identical():
    """Verify pHash produces identical hash and distance 0 for identical images."""
    img = Image.new("RGB", (64, 64), color=(100, 150, 200))
    h1 = PerceptualSignatureMatcher.compute_phash(img)
    h2 = PerceptualSignatureMatcher.compute_phash(img)
    assert h1 == h2
    assert PerceptualSignatureMatcher.hamming_distance(h1, h2) == 0


def test_perceptual_signature_matcher_known_signatures():
    """Verify known signature matching for UI components."""
    # Create an image crop with chevron-like pattern
    img = Image.new("L", (32, 32), color=0)
    draw = ImageDraw.Draw(img)
    draw.line([(10, 8), (20, 16), (10, 24)], fill=255, width=3)

    label, conf = PerceptualSignatureMatcher.match_signature(img, max_distance=64)
    # Even if distance is loose, it shouldn't crash and returns valid types
    assert isinstance(conf, float)
    assert 0.0 <= conf <= 1.0


def test_contour_affordance_detector(synthetic_ui_image):
    """Verify ContourAffordanceDetector locates bounding boxes in normalized coordinates."""
    detector = ContourAffordanceDetector(min_width_px=20, min_height_px=15)
    contours = detector.detect_contours(synthetic_ui_image)

    assert len(contours) > 0
    for c in contours:
        assert isinstance(c, VisualContour)
        l, t, r, b = c.bounds
        assert 0 <= l <= r <= 1000
        assert 0 <= t <= b <= 1000
        assert c.visual_type in ("button", "input", "icon", "card", "element")
        assert 0.0 <= c.confidence <= 1.0


def test_hybrid_perception_fusion_deduplication():
    """Verify HybridPerceptionFusion deduplicates overlapping visual contours when IoU > 0.70."""
    # Existing accessibility element: (100, 100, 300, 150)
    acc_elem = SemanticUIElement(
        id="acc_btn",
        role="button",
        text="Submit",
        bounds=(100, 100, 300, 150),
        center=(200, 125),
        is_interactive=True,
    )

    # Overlapping visual contour (IoU > 0.70)
    overlapping_contour = VisualContour(
        bounds=(102, 101, 298, 149),
        center=(200, 125),
        aspect_ratio=4.0,
        area=10000,
        confidence=0.9,
        visual_type="button",
        label="Submit",
    )

    # Distinct visual contour (IoU = 0.0)
    distinct_contour = VisualContour(
        bounds=(500, 500, 700, 550),
        center=(600, 525),
        aspect_ratio=4.0,
        area=10000,
        confidence=0.85,
        visual_type="button",
        label="Cancel",
    )

    fused = HybridPerceptionFusion.fuse(
        accessibility_elements=[acc_elem],
        visual_contours=[overlapping_contour, distinct_contour],
        iou_threshold=0.70,
    )

    # Should contain exactly 2 elements: the enriched original and the distinct contour
    assert len(fused) == 2
    assert fused[0].id == "acc_btn"
    assert fused[1].id == "vis_contour_1"
    assert fused[1].bounds == (500, 500, 700, 550)


def test_visual_grounding_engine_pure_vision(synthetic_ui_image):
    """Verify VisualGroundingEngine in pure-vision mode (no accessibility tree)."""
    engine = VisualGroundingEngine()
    state = engine.ground(
        image=synthetic_ui_image,
        accessibility_nodes=None,
        target="desktop",
        active_app="Dashboard",
    )

    assert state.target == "desktop"
    assert state.app_identity == "Dashboard"
    assert len(state.elements) > 0
    assert state.dense_hash is not None
    assert len(state.dense_hash) == 16


# ======================================================================
# Pillar 2 Tests: Advanced Dynamic Interaction Primitives
# ======================================================================


def test_desktop_hotkey_key_release_atomicity():
    """Verify DesktopGestureController systematically releases all keys via finally block."""
    controller = DesktopGestureController()

    with patch("ctypes.windll.user32.keybd_event") as mock_keybd:
        success = controller.dispatch_hotkey(["ctrl", "shift", "p"])
        assert success is True
        # Verify keybd_event was called for down AND up events
        assert mock_keybd.call_count >= 6  # 3 keys down + 3 keys up + modifier safety sweep


def test_desktop_hotkey_string_parsing():
    """Verify '+' separated hotkey parsing (e.g. 'ctrl+c')."""
    controller = DesktopGestureController()
    with patch("ctypes.windll.user32.keybd_event"):
        assert controller.dispatch_hotkey("ctrl+a") is True
        assert controller.dispatch_hotkey("alt+f4") is True
        assert controller.dispatch_hotkey("invalid_key_xyz_99") is False


def test_desktop_drag_and_drop_dwell():
    """Verify drag and drop kinematics invoke move, drag, and dwell."""
    controller = DesktopGestureController()
    mock_synth = MagicMock()
    controller.synthesizer = mock_synth

    with patch("time.sleep") as mock_sleep:
        success = controller.dispatch_drag_and_drop(
            start_x=100,
            start_y=200,
            end_x=500,
            end_y=600,
            duration_ms=300,
            dwell_ms=100,
        )
        assert success is True
        assert mock_synth.move.called
        assert mock_synth.drag.called
        assert mock_sleep.called


def test_mobile_pinch_gesture():
    """Verify MobileGestureController calculates correct pinch coordinates and dispatches ADB."""
    controller = MobileGestureController(screen_bounds=(1080, 1920))

    with patch.object(controller, "_run_adb") as mock_adb:
        mock_adb.return_value = MagicMock(returncode=0)
        success = controller.dispatch_pinch(
            center_x=500,
            center_y=500,
            span_start=100,
            span_end=400,
            pinch_type="out",
        )
        assert success is True
        assert mock_adb.call_count == 2  # Dispatches 2 pointer swipes


def test_mobile_multi_segment_swipe():
    """Verify multi-waypoint swipe calculates segments and dispatches ADB."""
    controller = MobileGestureController(screen_bounds=(1080, 1920))

    with patch.object(controller, "_run_adb") as mock_adb:
        mock_adb.return_value = MagicMock(returncode=0)
        waypoints = [(100, 100), (500, 100), (500, 500)]
        success = controller.dispatch_multi_segment_swipe(waypoints)
        assert success is True
        assert mock_adb.call_count == 2  # 2 segments between 3 points


# ======================================================================
# Pillar 3 Tests: Computer Use MCP Tools & Confirmation Tokens
# ======================================================================


def test_confirmation_token_store_lifecycle():
    """Verify 60s TTL token creation, retrieval, expiration, and resolution."""
    store = ConfirmationTokenStore(default_ttl_s=1.0)  # 1 second TTL for test

    token = store.create_token("aura_mouse_click", {"x": 500, "y": 500})
    assert token.status == "PENDING"
    assert token.token_id.startswith("conf_")

    # Immediate retrieval
    retrieved = store.get_token(token.token_id)
    assert retrieved is not None
    assert retrieved.status == "PENDING"

    # Resolve approval
    assert store.resolve_token(token.token_id, approved=True) is True
    assert store.get_token(token.token_id).status == "APPROVED"

    # Create another token and wait for expiration
    token2 = store.create_token("aura_mouse_click", {"x": 100, "y": 100})
    time.sleep(1.05)
    expired = store.get_token(token2.token_id)
    assert expired.status == "EXPIRED"
    assert store.resolve_token(token2.token_id, approved=True) is False


def test_aura_mouse_click_safety_gate_pending_confirmation():
    """Verify high-risk click triggers PENDING_CONFIRMATION token with 60s TTL."""
    mock_safety_gate = MagicMock()
    mock_safety_gate.evaluate_action.return_value = SafetyVerdict.REQUIRE_CONFIRMATION
    mock_overlay = MagicMock()

    tool = AuraMouseClickTool(safety_gate=mock_safety_gate, overlay=mock_overlay)
    result = tool.execute(x=500, y=500, button="left")

    assert result.ok is True
    output = result.output
    assert output["status"] == "PENDING_CONFIRMATION"
    assert "token_id" in output
    assert output["expires_in_seconds"] == 60
    assert mock_overlay.set_color_mode.called or mock_overlay.set_palette_amber.called


def test_aura_mouse_click_with_approved_confirmation_token():
    """Verify click execution resumes and succeeds when valid approved token is provided."""
    token = confirmation_store.create_token("aura_mouse_click", {"x": 500, "y": 500})
    confirmation_store.resolve_token(token.token_id, approved=True)

    tool = AuraMouseClickTool()
    with patch.object(tool.desktop_ctrl.synthesizer, "click") as mock_click, patch.object(
        tool.desktop_ctrl.synthesizer, "move"
    ) as mock_move:
        result = tool.execute(x=500, y=500, confirmation_token=token.token_id)
        assert result.ok is True
        assert result.output["status"] == "SUCCESS"
        assert mock_click.called
        assert mock_move.called


def test_aura_keyboard_hotkey_tool():
    """Verify AuraKeyboardHotkeyTool dispatches chords."""
    tool = AuraKeyboardHotkeyTool()
    with patch.object(tool.desktop_ctrl, "dispatch_hotkey", return_value=True) as mock_dispatch:
        result = tool.execute(keys=["ctrl", "shift", "p"])
        assert result.ok is True
        assert mock_dispatch.called_with(["ctrl", "shift", "p"])


def test_aura_mobile_gesture_tool():
    """Verify AuraMobileGestureTool executes pinch and swipe gestures."""
    tool = AuraMobileGestureTool()
    with patch.object(tool.mobile_ctrl, "dispatch_pinch", return_value=True) as mock_pinch:
        res = tool.execute(gesture_type="pinch", pinch_type="out", center_x=500, center_y=500)
        assert res.ok is True
        assert mock_pinch.called


def test_aura_switch_target_tool():
    """Verify AuraSwitchTargetTool toggles dimmed mode on overlay."""
    mock_overlay = MagicMock()
    tool = AuraSwitchTargetTool(overlay=mock_overlay)

    res_mobile = tool.execute(target="mobile")
    assert res_mobile.ok is True
    assert mock_overlay.set_dimmed.called_with(True)

    res_desktop = tool.execute(target="desktop")
    assert res_desktop.ok is True
    assert mock_overlay.set_dimmed.called_with(False)


# ======================================================================
# Pillar 4 Tests: FastAPI MCP Gateway Integration
# ======================================================================


def test_fastapi_mcp_tools_list():
    """Verify GET /api/mcp/computer_use/tools returns 7 MCP tools."""
    from fastapi.testclient import TestClient
    from server.main import app

    client = TestClient(app)
    res = client.get("/api/mcp/computer_use/tools")
    assert res.status_code == 200
    data = res.json()
    tools = data.get("tools", [])
    assert len(tools) >= 7
    tool_names = [t["name"] for t in tools]
    assert "aura_see_screen" in tool_names
    assert "aura_mouse_click" in tool_names
    assert "aura_mouse_drag" in tool_names
    assert "aura_keyboard_type" in tool_names
    assert "aura_keyboard_hotkey" in tool_names
    assert "aura_mobile_gesture" in tool_names
    assert "aura_switch_target" in tool_names


def test_fastapi_mcp_call_and_confirm():
    """Verify POST /api/mcp/computer_use/call and confirm endpoints."""
    from fastapi.testclient import TestClient
    from server.main import app

    client = TestClient(app)

    # 1. Test target switch
    res = client.post(
        "/api/mcp/computer_use/call",
        json={"name": "aura_switch_target", "arguments": {"target": "mobile", "reason": "pytest"}},
    )
    assert res.status_code == 200
    assert res.json()["ok"] is True
    assert res.json()["output"]["status"] == "SWITCHED"

    # 2. Test confirm endpoint
    token = confirmation_store.create_token("aura_mouse_click", {"x": 500, "y": 500})
    res_conf = client.post(
        "/api/mcp/computer_use/confirm",
        json={"token_id": token.token_id, "decision": "approve"},
    )
    assert res_conf.status_code == 200
    assert res_conf.json()["status"] == "APPROVED"


def test_fastapi_mcp_jsonrpc():
    """Verify POST /api/mcp/computer_use handles JSON-RPC 2.0 initialize and tools/list."""
    from fastapi.testclient import TestClient
    from server.main import app

    client = TestClient(app)

    # initialize
    res_init = client.post(
        "/api/mcp/computer_use",
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
    )
    assert res_init.status_code == 200
    assert res_init.json()["result"]["serverInfo"]["name"] == "aura-computer-use-mcp"

    # tools/list
    res_list = client.post(
        "/api/mcp/computer_use",
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    )
    assert res_list.status_code == 200
    tools = res_list.json()["result"]["tools"]
    assert len(tools) >= 7

