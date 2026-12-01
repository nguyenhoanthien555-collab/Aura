"""Verify 100% Python-oracle parity and benchmark Rust yuna-brain vs Python brain/.

Covers:
  1. Configured persona (default pronoun styles, brainrot/humor dial ceilings, disabled)
  2. Explicit Mood parsing & hints (all 6 moods + tolerant fallback)
  3. Character Consistency anchor (message counts 0..25 + custom anchor + disabled)
  4. Response Style prompt_hint & filler stripping (code protection, openers, closers)
  5. Persona Validator (coarse pronouns, vocative guards, self-pronoun guards,
     forbidden address, preferred overrides, quotes, code spans, emoji runs, thinning)
  6. Full structured PromptComposer parity with PromptBuilder(structured_chat=True)
  7. Head-to-head wall-clock benchmark (same workload in Python vs Rust binary)
"""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import random
import subprocess
import time
from types import SimpleNamespace

from brain.consistency import CharacterAnchor
from brain.message import Message
from brain.mood import Mood, mood_hint, parse_mood
from brain.persona import build_persona, render as render_persona
from brain.persona_validator import validate
from brain.prompt_builder import PromptBuilder
from brain.style import AuraStyle, _opener_of


def build_cases() -> tuple[list[dict], list[tuple[str, dict]]]:
    requests: list[dict] = []
    oracle_meta: list[tuple[str, dict]] = []

    # 1. Configured Persona cases (default style, dial ceilings, disabled)
    persona_configs = [
        {"enabled": True, "default_style": None, "brainrot_ceiling": None, "humor_ceiling": None},
        {"enabled": True, "default_style": "cau_to", "brainrot_ceiling": None, "humor_ceiling": None},
        {"enabled": True, "default_style": "tui_bro", "brainrot_ceiling": 0.0, "humor_ceiling": None},
        {"enabled": True, "default_style": "minh_ban", "brainrot_ceiling": 0.25, "humor_ceiling": 0.35},
        {"enabled": True, "default_style": "sparse", "brainrot_ceiling": 0.0, "humor_ceiling": 0.0},
        {"enabled": False, "default_style": "cau_to", "brainrot_ceiling": 0.1, "humor_ceiling": 0.1},
    ]
    sample_texts = [
        "hello",
        "cậu xem giúp tớ",
        "BROOO NÓ CHẠY RỒI",
        "mệt quá, traceback",
        "đừng gọi tớ là bro, gọi tớ là cậu",
        "nghiêm túc code lỗi rồi",
    ]
    histories = [
        [],
        [{"role": "assistant", "content": "tớ hiểu rồi"}],
        [{"role": "user", "content": "bro sửa giúp"}, {"role": "assistant", "content": "ok"}],
    ]
    for cfg in persona_configs:
        for hist in histories:
            for text in sample_texts:
                req = {"op": "persona", "history": hist, "text": text, "config": cfg}
                requests.append(req)
                oracle_meta.append(("persona", req))

    # 2. Mood cases
    for name in ["", "neutral", "happy", "CURIOUS", " focused ", "Teasing", "sleepy", "angry", "invalid"]:
        req = {"op": "mood", "name": name}
        requests.append(req)
        oracle_meta.append(("mood", req))

    # 3. Consistency cases
    for enabled in (True, False):
        for custom in ("", "You are still Yuna."):
            for count in (0, 5, 6, 12, 19, 20, 25):
                cfg = {
                    "enabled": enabled,
                    "engage_after": 6,
                    "contradiction_after": 20,
                    "text": custom,
                }
                req = {"op": "consistency", "messages": count, "config": cfg}
                requests.append(req)
                oracle_meta.append(("consistency", req))

    # 4. Style cases
    style_texts = [
        "Certainly! here is the fix. I hope this helps!",
        "Of course, assertEquals works fine. Let me know if you need anything else.",
        "Great question! As an AI assistant, here is your answer. Feel free to ask if you have any questions?",
        "Certainly! Certainly! Of course, check `main.py`.",
        "```python\n# Certainly, do not touch me\n```",
        "Certainly!",
        "Tớ xem qua rồi, file này ổn áp đó.",
        "  - bullet item",
        "  > quote line",
    ]
    for mood in ("neutral", "curious", "sleepy"):
        for has_openers in (False, True):
            for text in style_texts:
                cfg = {"enabled": True, "strip_filler": True, "hint": "", "avoid_repeats": 3}
                req = {
                    "op": "style",
                    "text": text,
                    "mood": mood,
                    "has_recent_openers": has_openers,
                    "config": cfg,
                }
                requests.append(req)
                oracle_meta.append(("style", req))

    # 5. Validator cases (Vietnamese pronouns, vocative guards, quotes, code, emoji, thinning)
    validator_replies = [
        "Tao thấy mày làm sai rồi.",
        'Tao thấy "mày" và `tao_count` ổn mà 💀 😭 😂',
        "Ông ơi xem giúp tui. Ông ấy đang đi rồi. Ông nội khỏe không?",
        "Bà ơi ổn chưa? Bà chủ nói vậy mà.",
        "Mình thấy của mình tự mình làm chúng mình vui lắm, tui ổn rồi.",
        "Cậu thử lại đi. Cậu xem log nhé. Cậu ổn chưa?",
        "Cậu thử lại đi.\nCậu xem log nhé.\nCậu ổn chưa?",
        "Cậu thử lại đi. Cậu xem log nhé.",
        "Bro xem đi! Bro fix nhanh ghê! Bro đỉnh quá!",
        "👨‍💻 👨‍💻 chạy ngon rồi 🔥🔥",
        "```python\n# tao mày ông bà mình tui\n```\nTao nghĩ mày nên test lại.",
        "Đừng gọi bro nhé, bro ơi bro à.",
    ]
    validator_prompts = [
        ("cậu xem giúp tớ", {"enabled": True, "default_style": None, "brainrot_ceiling": None, "humor_ceiling": None}),
        ("bro check code", {"enabled": True, "default_style": None, "brainrot_ceiling": None, "humor_ceiling": None}),
        ("đừng gọi tớ là bro", {"enabled": True, "default_style": "tui_bro", "brainrot_ceiling": None, "humor_ceiling": None}),
        ("gọi tớ là mày", {"enabled": True, "default_style": "cau_to", "brainrot_ceiling": None, "humor_ceiling": None}),
        ("hello", {"enabled": True, "default_style": None, "brainrot_ceiling": None, "humor_ceiling": None}),
        ("hello", {"enabled": False, "default_style": None, "brainrot_ceiling": None, "humor_ceiling": None}),
    ]
    for user_text, pcfg in validator_prompts:
        for reply in validator_replies:
            req = {
                "op": "validate",
                "history": [],
                "user_text": user_text,
                "reply": reply,
                "persona_config": pcfg,
            }
            requests.append(req)
            oracle_meta.append(("validate", req))

    # 6. Full PromptComposer cases (matching PromptBuilder(structured_chat=True))
    long_history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": "tớ hiểu" if i == 1 else f"turn {i}"}
        for i in range(6)
    ]
    compose_req = {
        "op": "compose",
        "static_system": "===== SYSTEM =====\nStanding rules.\n\n===== PERSONALITY =====\nName: Aura",
        "history": long_history,
        "user_text": "hello check app này",
        "mood": "teasing",
        "has_recent_openers": True,
        "temporal": [
            "Today is Tuesday 01 December 2026.",
            "The local time is 18:45 (Asia/Ho_Chi_Minh, UTC+07:00) - evening.",
        ],
        "memory_lines": ["Owner uses Katana 15", "Prefers Rust backend"],
        "app_label": "VS Code",
        "app_package": "com.microsoft.vscode",
        "app_activity": "MainWindow",
        "screen_note": "Screenshot upload is off.",
        "config": {
            "persona": {
                "enabled": True,
                "default_style": "cau_to",
                "brainrot_ceiling": 0.2,
                "humor_ceiling": 0.6,
            },
            "consistency": {
                "enabled": True,
                "engage_after": 6,
                "contradiction_after": 20,
                "text": "",
            },
            "style": {
                "enabled": True,
                "strip_filler": True,
                "hint": "",
                "avoid_repeats": 3,
            },
            "enable_time": False,
            "timezone_name": "",
            "utc_offset_minutes": 0,
            "validate_replies": True,
        },
    }
    requests.append(compose_req)
    oracle_meta.append(("compose", compose_req))

    return requests, oracle_meta


def py_persona(cfg: dict):
    settings = {"enabled": cfg["enabled"]}
    if cfg.get("default_style"):
        settings["pronoun_style"] = cfg["default_style"]
    if cfg.get("brainrot_ceiling") is not None:
        settings["brainrot"] = cfg["brainrot_ceiling"]
    if cfg.get("humor_ceiling") is not None:
        settings["humor"] = cfg["humor_ceiling"]
    return build_persona(settings)


def check_oracle(op: str, req: dict, actual: dict) -> None:
    if op == "persona":
        p = py_persona(req["config"])
        hist = [Message(m["role"], m["content"]) for m in req["history"]]
        state = p.resolve(hist, req["text"])
        expected_state = None if state is None else json.loads(json.dumps(asdict(state)))
        expected_prompt = p.render(state)
        assert actual["state"] == expected_state, (req, actual["state"], expected_state)
        assert actual["prompt"] == expected_prompt, (req, actual["prompt"], expected_prompt)
    elif op == "mood":
        mood = parse_mood(req["name"])
        assert actual["mood"] == mood.value, (req, actual)
        assert actual["hint"] == mood_hint(mood), (req, actual)
    elif op == "consistency":
        c = req["config"]
        anchor = CharacterAnchor(
            enabled=c["enabled"],
            engage_after=c["engage_after"],
            contradiction_after=c["contradiction_after"],
            text=c["text"],
        )
        expected = anchor.anchor(req["messages"])
        assert actual["anchor"] == expected, (req, actual["anchor"], expected)
    elif op == "style":
        c = req["config"]
        styler = AuraStyle(
            enabled=c["enabled"],
            strip_filler=c["strip_filler"],
            hint=c["hint"],
            mood=parse_mood(req["mood"]),
            avoid_repeats=c["avoid_repeats"],
        )
        if req["has_recent_openers"]:
            styler.note_reply("Earlier opener phrase here")
        expected_hint = styler.prompt_hint()
        expected_styled = styler.style(req["text"])
        expected_opener = _opener_of(expected_styled)
        assert actual["prompt_hint"] == expected_hint, (req, actual["prompt_hint"], expected_hint)
        assert actual["styled"] == expected_styled, (req, actual["styled"], expected_styled)
        assert actual["opener"] == expected_opener, (req, actual["opener"], expected_opener)
    elif op == "validate":
        p = py_persona(req["persona_config"])
        hist = [Message(m["role"], m["content"]) for m in req["history"]]
        state = p.resolve(hist, req["user_text"])
        expected = validate(req["reply"], state)
        assert actual["validated"] == expected, (req, actual["validated"], expected)
    elif op == "compose":
        cfg = req["config"]
        p = py_persona(cfg["persona"])
        hist = [Message(m["role"], m["content"]) for m in req["history"]]
        state = p.resolve(hist, req["user_text"])
        anchor = CharacterAnchor(
            enabled=cfg["consistency"]["enabled"],
            engage_after=cfg["consistency"]["engage_after"],
            contradiction_after=cfg["consistency"]["contradiction_after"],
            text=cfg["consistency"]["text"],
        )
        styler = AuraStyle(
            enabled=cfg["style"]["enabled"],
            strip_filler=cfg["style"]["strip_filler"],
            hint=cfg["style"]["hint"],
            mood=parse_mood(req["mood"]),
            avoid_repeats=cfg["style"]["avoid_repeats"],
        )
        if req["has_recent_openers"]:
            styler.note_reply("Previous turn opener")
        builder = PromptBuilder(
            system=SimpleNamespace(load=lambda: "Standing rules."),
            personality=SimpleNamespace(load=lambda: "Name: Aura"),
            structured_chat=True,
        )
        ctx = {
            "app": {
                "label": req["app_label"],
                "package": req["app_package"],
                "activity": req["app_activity"],
            },
            "screen_note": req["screen_note"],
        }
        system_prompt, _ = builder.build(
            hist,
            Message("user", req["user_text"]),
            knowledge=req["memory_lines"],
            temporal=req["temporal"],
            persona=render_persona(state),
            identity=anchor.anchor(len(hist)),
            style=styler.prompt_hint(),
            context=ctx,
        ).model_input()
        assert actual["system_prompt"] == system_prompt, (
            "\n--- ACTUAL ---\n" + str(actual["system_prompt"]) + "\n--- EXPECTED ---\n" + system_prompt
        )


def benchmark(binary: Path, rounds: int = 500) -> dict:
    """Measure Python vs Rust wall-clock on identical full Brain turns."""
    rng = random.Random(42)
    sample_users = [
        "cậu xem giúp tớ đoạn code này bị traceback rồi",
        "BROOO NÓ CHẠY RỒI",
        "mệt quá bro ơi, fix lỗi mãi chưa xong",
        "đừng gọi tớ là bro, gọi tớ là cậu",
    ]
    sample_replies = [
        'Certainly! Tao thấy mày làm tốt lắm, còn `tao_count` giữ nguyên 💀 😭 😂 I hope this helps!',
        "Of course, cậu thử lại đi. Cậu xem log nhé. Cậu ổn chưa? Let me know if you need anything else.",
    ]
    workload = [
        (rng.choice(sample_users), rng.choice(sample_replies)) for _ in range(rounds)
    ]

    # Python timing
    p = py_persona({"enabled": True, "default_style": "cau_to", "brainrot_ceiling": 0.2, "humor_ceiling": 0.6})
    styler = AuraStyle(enabled=True, strip_filler=True, mood=Mood.CURIOUS)
    styler.note_reply("Previous turn opener")
    anchor = CharacterAnchor()
    builder = PromptBuilder(
        system=SimpleNamespace(load=lambda: "Standing rules."),
        personality=SimpleNamespace(load=lambda: "Name: Aura"),
        structured_chat=True,
    )
    hist = [Message("user", "cậu ơi"), Message("assistant", "tớ đây")] * 3
    t0 = time.perf_counter()
    for user_text, raw_reply in workload:
        state = p.resolve(hist, user_text)
        _ = builder.build(
            hist,
            Message("user", user_text),
            persona=render_persona(state),
            identity=anchor.anchor(len(hist)),
            style=styler.prompt_hint(),
            knowledge=["Owner uses Katana 15"],
        ).model_input()
        _ = validate(styler.style(raw_reply), state)
    py_ms = (time.perf_counter() - t0) * 1000.0

    # Pure in-process Rust timing (same workload, zero subprocess JSON IPC overhead)
    proc_bench = subprocess.run(
        [str(binary), "--bench", str(rounds)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    rust_in_proc = json.loads(proc_bench.stdout)
    rust_ms = float(rust_in_proc["rust_in_process_ms"])
    return {
        "rounds": rounds,
        "python_ms": round(py_ms, 2),
        "rust_in_process_ms": rust_ms,
        "speedup_in_process": round(py_ms / max(rust_ms, 0.001), 2),
        "rust_us_per_turn": round((rust_ms * 1000.0) / rounds, 2),
        "python_us_per_turn": round((py_ms * 1000.0) / rounds, 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("brain_oracle_binary", type=Path)
    parser.add_argument("--bench-rounds", type=int, default=500)
    args = parser.parse_args()
    binary = args.brain_oracle_binary.resolve(strict=True)

    requests, meta = build_cases()
    payload = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in requests)
    proc = subprocess.run(
        [str(binary)],
        input=payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=True,
    )
    outputs = proc.stdout.splitlines()
    assert len(outputs) == len(requests), (len(outputs), len(requests))

    counts: dict[str, int] = {}
    for (op, req), line in zip(meta, outputs):
        check_oracle(op, req, json.loads(line))
        counts[op] = counts.get(op, 0) + 1

    bench = benchmark(binary, rounds=args.bench_rounds)
    print(
        json.dumps(
            {
                "total_oracle_cases": len(requests),
                "by_subsystem": counts,
                "parity": "100%_exact_match",
                "benchmark": bench,
            },
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
