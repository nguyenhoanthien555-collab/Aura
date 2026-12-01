"""Phase 17 reproducible logic checks; hardware acceptance is reported separately.

Synthetic PCM timing measures the in-memory control path, not acoustic latency.
Optional --serial reads Android identity only. This harness never clicks a device.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.safety_gate import ActionSafetyGate, SafetyVerdict
from voice.duplex.audio_stream import FullDuplexAudioPipe, MockAudioStream
from voice.duplex.live_orchestrator import LiveDialogueState, TurnlessLiveOrchestrator


def run_phase17_verification(output_path=None, serial=None):
    output_path = Path(output_path or "artifacts/phase17_validation.json")
    pipe = FullDuplexAudioPipe()
    orchestrator = TurnlessLiveOrchestrator(audio_pipe=pipe)
    tone = MockAudioStream.generate_sine_tone_pcm(freq_hz=300, amplitude=0.85)
    pipe.start()
    pipe.speaker.enqueue_chunk(tone)
    orchestrator.speak_response("Synthetic interruption control check")
    started = time.perf_counter()
    frames = 0
    try:
        for frames in range(1, 51):
            orchestrator.handle_incoming_audio_frame(tone)
            if orchestrator.barge_in.interruptions_history:
                break
            time.sleep(0.020)
        elapsed_ms = (time.perf_counter() - started) * 1000
        events = orchestrator.barge_in.interruptions_history
        if not events or pipe.speaker.is_playing or orchestrator.state != LiveDialogueState.USER_SPEAKING:
            raise RuntimeError("Synthetic interruption did not clear playback and transfer the floor")
        gate = ActionSafetyGate()
        blocked = gate.evaluate_android_snapshot({}, "android.tap", {"label": "show seed phrase"})
        paused = gate.evaluate_android_snapshot({}, "android.tap", {"label": "turn off wifi"})
        if blocked.verdict != SafetyVerdict.BLOCK or paused.verdict != SafetyVerdict.REQUIRE_CONFIRMATION:
            raise RuntimeError("Pre-dispatch hazard gate did not enforce expected decisions")
        report = {
            "phase": 17, "timestamp": time.time(),
            "logic_validation": {
                "status": "PASS", "audio_source": "SYNTHETIC_PCM",
                "frames_processed": frames,
                "control_path_elapsed_ms": round(elapsed_ms, 3),
                "audio_cut_callback_ms": events[-1].cut_latency_ms,
                "speaker_queue_cleared": True,
                "credential_action": blocked.verdict.value,
                "network_action": paused.verdict.value,
            },
            "hardware_acceptance": {
                "status": "NOT_VERIFIED",
                "reason": "No physical microphone/speaker loopback, acoustic timing, or physical-device action verification performed",
            },
        }
        if serial:
            def prop(name):
                return subprocess.run(
                    ["adb", "-s", serial, "shell", "getprop", name],
                    capture_output=True, text=True, check=True, timeout=10,
                ).stdout.strip()
            report["android_identity"] = {
                "serial": serial, "android_release": prop("ro.build.version.release"),
                "is_emulator": prop("ro.kernel.qemu") == "1",
                "evidence_scope": "DEVICE_IDENTITY_ONLY",
            }
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report
    finally:
        pipe.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="artifacts/phase17_validation.json")
    parser.add_argument("--serial", help="Optional Android serial for read-only identity verification")
    args = parser.parse_args()
    print(json.dumps(run_phase17_verification(args.output, args.serial), ensure_ascii=False, indent=2))
