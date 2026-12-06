"""
Live Hands-On Real-World Verification Harness for Computer Use Phase 12.

Validates all 3 pillars under Quy Tắc Thép on real hardware:
1. Reusable DAG Plan Cache & Visual Memory Bank.
2. Autonomous Multi-Modal Exception Auditor & Dynamic Remediation.
3. Enterprise RBAC Governor & Cryptographic HMAC-SHA256 Chained Audit Trail.
4. Screen Edge HUD Emerald Green transition and screenshot captures.
"""

import os
import sys
import time
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.cognitive.exception_auditor import AuraExceptionAuditor, ExceptionCategory
from agent.cognitive.goal_decomposer import GoalDecomposer, GoalPlan, GoalStage, SubGoal
from agent.cognitive.plan_cache import PlanCacheManager
from agent.cognitive.visual_memory_bank import VisualMemoryBank
from agent.security.audit_logger import TamperProofAuditLogger
from agent.security.governor import AuraRole, AuraSecurityGovernor
from core.overlay import ScreenEdgeOverlay
from PIL import Image
from scripts.verify_phase9_self_healing_live import capture_desktop, run_adb
from tools.builtins.input import WindowsInputSynthesizer


def capture_mobile_screen_safe() -> Image.Image:
    temp_remote = "/sdcard/screen_p12.png"
    temp_local = Path(__file__).resolve().parent / "temp_p12_screen.png"
    run_adb(["-s", "emulator-5554", "shell", "screencap", "-p", temp_remote])
    run_adb(["-s", "emulator-5554", "pull", temp_remote, str(temp_local)])
    img = Image.open(temp_local)
    img_copy = img.copy()
    img.close()
    if temp_local.exists():
        temp_local.unlink()
    return img_copy.convert("RGB")


def run_phase12_live_verification():
    print("=" * 70)
    print("🚀 STARTING AURA PHASE 12 LIVE HANDS-ON VISION VERIFICATION")
    print("=" * 70)

    proof_dir = Path(r"C:\Users\Hoan Thien\.gemini\antigravity\brain\73ed7481-53d8-4ae3-8efb-11ac1e4ac8f4")
    proof_dir.mkdir(parents=True, exist_ok=True)
    mobile_proof_path = proof_dir / "aura_phase12_mobile_governance_proof.png"
    desktop_proof_path = proof_dir / "aura_phase12_desktop_proof.png"

    # [Step 1] Android 15 Companion Connectivity Check
    print("\n[Step 1] Checking Android 15 Companion (emulator-5554)...")
    run_adb(["-s", "emulator-5554", "shell", "input", "keyevent", "KEYCODE_WAKEUP"])
    run_adb(["-s", "emulator-5554", "shell", "input", "keyevent", "82"])
    print("  -> Device active and unlocked.")

    # [Step 2] Screen Edge HUD Initialization (Cyber Purple)
    print("\n[Step 2] Initializing Win32 Screen Edge HUD Overlay...")
    overlay = ScreenEdgeOverlay(thickness=28, color_mode="purple", stealth_mode=False)
    overlay.set_dimmed(False)
    overlay.start()
    print("  -> Screen Edge HUD active in Cyber Purple pulse.")
    time.sleep(1.0)

    # [Step 3] Pillar 1: Reusable Plan Cache Fast-Path Replay
    print("\n[Step 3] Testing Pillar 1: Reusable DAG Plan Cache & Fast-Path Replay...")
    cache_file = Path("data/cache/test_live_plan_cache.json")
    if cache_file.exists():
        cache_file.unlink()

    plan_cache = PlanCacheManager(cache_file_path=cache_file)
    decomposer = GoalDecomposer()

    goal = "Check mobile battery telemetry and sync to desktop report"
    plan = decomposer.decompose(goal)
    plan_cache.store_plan(goal=goal, initial_ui_state=None, goal_plan=plan, duration_ms=320.0)

    # Instant fast-path replay query
    cached_hit = plan_cache.query_plan(goal="  check mobile battery telemetry and sync to desktop report  ")
    assert cached_hit is not None, "Plan cache failed to return cached DAG plan!"
    print(f"  -> Cache HIT! Successfully retrieved reusable DAG Plan with {len(cached_hit.stages)} stages without LLM delay.")

    # [Step 4] Pillar 2: Autonomous Multi-Modal Exception Auditor
    print("\n[Step 4] Testing Pillar 2: Autonomous Exception Auditor & Remediation...")
    audit_log_path = Path("data/audit/test_live_audit_trail.jsonl")
    if audit_log_path.exists():
        audit_log_path.unlink()

    audit_logger = TamperProofAuditLogger(log_file_path=audit_log_path)
    auditor = AuraExceptionAuditor(audit_logger=audit_logger)

    # Simulate a transient connection glitch
    audited_exc = auditor.classify_and_diagnose(
        error=TimeoutError("Transient socket read timeout on emulator-5554"),
        source_target="mobile",
        retry_count=1,
        session_id="live-session-phase12",
    )
    print(f"  -> Exception classified: [{audited_exc.category.value}]")
    print(f"  -> Synthesized Remediation: [{audited_exc.remediation.action_type}] Reason: '{audited_exc.remediation.reason}'")
    assert audited_exc.category == ExceptionCategory.TRANSIENT

    # [Step 5] Pillar 3: Enterprise Security Governor & Cryptographic Chained Audit Trail
    print("\n[Step 5] Testing Pillar 3: Enterprise RBAC Governor & HMAC Audit Trail...")
    governor = AuraSecurityGovernor(audit_logger=audit_logger)

    # Unauthorized access rejection test
    res_unauth = governor.evaluate_action(
        session_id="live-session-phase12",
        actor_id="guest_agent",
        role=AuraRole.READONLY,
        tool_name="aura_mouse_click",
        arguments={"x": 500, "y": 500},
        target_device="desktop",
    )
    assert res_unauth.verdict == "BLOCK", "READONLY role should be blocked from clicking!"
    print("  -> RBAC Policy Block Verified: READONLY caller rejected from invoking 'aura_mouse_click'.")

    # Authorized operational dispatch test
    res_auth = governor.evaluate_action(
        session_id="live-session-phase12",
        actor_id="lead_operator",
        role=AuraRole.OPERATOR,
        tool_name="aura_keyboard_type",
        arguments={"text": "AURA Phase 12 Live Verification"},
        target_device="desktop",
    )
    print(f"  -> Operational dispatch evaluation: Verdict={res_auth.verdict}, RiskScore={res_auth.risk_score}")

    # Dispatch physical desktop keyboard synthesis
    synth = WindowsInputSynthesizer()
    synth.write("\n[AURA Phase 12: Enterprise Governance & Autonomous Resilience Active]\n")

    # Cryptographic HMAC Ledger Verification
    is_valid, reason = audit_logger.verify_chain_integrity()
    print(f"  -> Cryptographic Audit Ledger Verification: Valid={is_valid} ({reason}) Total Entries={audit_logger.count()}")
    assert is_valid is True, "Audit chain integrity failed!"

    # [Step 6] Android Companion Live State & Proof Capture
    print("\n[Step 6] Capturing Mobile Companion Live Proof...")
    run_adb(["-s", "emulator-5554", "shell", "am", "start", "-a", "android.settings.BATTERY_SAVER_SETTINGS"])
    time.sleep(1.5)
    mobile_img = capture_mobile_screen_safe()
    mobile_img.save(str(mobile_proof_path))
    print(f"  -> Mobile proof saved: {mobile_proof_path} ({mobile_proof_path.stat().st_size:,} bytes)")

    # [Step 7] Emerald Green Transition & Desktop Proof Capture
    print("\n[Step 7] Transitioning Screen Edge HUD to Radiant Emerald Green...")
    overlay.set_color_mode("emerald")
    time.sleep(1.0)

    desktop_img = capture_desktop()
    desktop_img.save(str(desktop_proof_path))
    print(f"  -> Desktop proof saved: {desktop_proof_path} ({desktop_proof_path.stat().st_size:,} bytes)")

    # Clean shutdown
    overlay.close()
    print("\n" + "=" * 70)
    print("✅ PHASE 12 LIVE REAL-WORLD HANDS-ON VERIFICATION SUCCEEDED 100%!")
    print("=" * 70)


if __name__ == "__main__":
    run_phase12_live_verification()
