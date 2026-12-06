"""Unified Rust-first launcher for Yuna.

Starts `yuna-transport.exe` in one of three explicit modes:
  - hybrid (recommended): Native Rust Brain + Memory + Chat + Health + Mood,
    combined with FastAPI loopback bridge for the remaining 34 Android/Agent routes.
  - native: Standalone Rust Brain + Memory + Chat (Local / Gemini / Groq).
  - bridge: Pure FastAPI compatibility relay (all 38 Android routes + chat).

Prints a live Rust-vs-Python ownership map at startup so operators always know
which paths execute natively in Rust and which still delegate to Python.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


REPO_ROOT = Path(__file__).resolve().parents[1]


def find_binary(explicit: Path | None) -> Path:
    if explicit is not None:
        return explicit.resolve(strict=True)
    candidates = [
        REPO_ROOT / "target" / "release" / "yuna-transport.exe",
        REPO_ROOT / "target" / "debug" / "yuna-transport.exe",
        Path("D:/YUNA/target/release/yuna-transport.exe"),
        Path("D:/YUNA/target/debug/yuna-transport.exe"),
    ]
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError(
        "yuna-transport.exe not found. Build with: "
        "cargo build --locked --release -p yuna-transport --features cloud-providers"
    )


def build_env(args: argparse.Namespace) -> dict[str, str]:
    env = os.environ.copy()
    env["YUNA_TRANSPORT_PORT"] = str(args.port)
    if args.token:
        env["YUNA_TRANSPORT_TOKEN"] = args.token

    # Clear conflicting mode vars before applying selected profile.
    for key in (
        "YUNA_TRANSPORT_UPSTREAM_PORT",
        "YUNA_TRANSPORT_HYBRID",
        "YUNA_LOCAL_PROVIDER_PORT",
        "YUNA_LOCAL_PROVIDER_MODEL",
        "YUNA_LOCAL_PROVIDER_FALLBACK_PORT",
        "YUNA_LOCAL_PROVIDER_FALLBACK_MODEL",
        "YUNA_LOCAL_PROVIDER_SYSTEM_PROMPT_FILE",
        "YUNA_LOCAL_PROVIDER_HISTORY",
        "YUNA_LOCAL_PROVIDER_CACHE_PROMPT",
        "YUNA_LOCAL_PROVIDER_WARM_PREFIX",
        "YUNA_LOCAL_PROVIDER_VISION",
        "YUNA_LOCAL_PROVIDER_LEGACY_MEMORY_DB",
        "YUNA_LOCAL_PROVIDER_WRITE_TRANSCRIPT",
        "YUNA_GEMINI_MODEL",
        "YUNA_GEMINI_SYSTEM_PROMPT_FILE",
        "YUNA_GEMINI_HISTORY",
        "YUNA_GEMINI_VISION",
        "YUNA_GEMINI_FALLBACK_LOCAL_PORT",
        "YUNA_GEMINI_FALLBACK_LOCAL_MODEL",
        "YUNA_GROQ_MODEL",
        "YUNA_GROQ_SYSTEM_PROMPT_FILE",
    ):
        env.pop(key, None)

    if args.mode in ("bridge", "hybrid"):
        if not args.upstream_port:
            raise ValueError(f"--upstream-port is required for mode={args.mode}")
        env["YUNA_TRANSPORT_UPSTREAM_PORT"] = str(args.upstream_port)
        for flag in (
            "YUNA_TRANSPORT_ANDROID_READS",
            "YUNA_TRANSPORT_ANDROID_NOTIFICATIONS",
            "YUNA_TRANSPORT_ANDROID_SYNC_WRITES",
            "YUNA_TRANSPORT_ANDROID_MEMORY_WRITES",
            "YUNA_TRANSPORT_ANDROID_SETTINGS_WRITES",
            "YUNA_TRANSPORT_ANDROID_SCREEN",
            "YUNA_TRANSPORT_ANDROID_DEVICE",
        ):
            env[flag] = "1"
        if args.mode == "hybrid":
            env["YUNA_TRANSPORT_HYBRID"] = "1"

    if args.mode in ("native", "hybrid"):
        prompts_dir = str((args.prompts_dir or (REPO_ROOT / "prompts")).resolve())
        env["YUNA_BRAIN_ENABLED"] = "1"
        env["YUNA_BRAIN_MOOD"] = args.mood
        env["YUNA_BRAIN_TIME"] = "1" if args.enable_time else "0"
        env["YUNA_BRAIN_TIMEZONE"] = args.timezone
        env["YUNA_BRAIN_UTC_OFFSET_MINUTES"] = str(args.utc_offset_minutes)
        env["YUNA_BRAIN_VALIDATE"] = "1" if args.validate_replies else "0"
        if args.pronoun_style:
            env["YUNA_BRAIN_PRONOUN_STYLE"] = args.pronoun_style
        if args.brainrot_max is not None:
            env["YUNA_BRAIN_BRAINROT_MAX"] = str(args.brainrot_max)
        if args.humor_max is not None:
            env["YUNA_BRAIN_HUMOR_MAX"] = str(args.humor_max)
        if args.identity:
            env["YUNA_BRAIN_IDENTITY"] = args.identity
        if args.enable_agent:
            env["YUNA_AGENT_ENABLED"] = "1"
            agent_db = args.agent_db or (REPO_ROOT / "data" / "yuna_agent.db")
            env["YUNA_AGENT_DB"] = str(agent_db.resolve())
            env["YUNA_AGENT_WORKSPACE"] = str((args.agent_workspace or REPO_ROOT).resolve())
            if args.agent_allowed_tools:
                env["YUNA_AGENT_ALLOWED_TOOLS"] = args.agent_allowed_tools

        if args.provider == "local":
            env["YUNA_LOCAL_PROVIDER_PORT"] = str(args.local_port)
            env["YUNA_LOCAL_PROVIDER_MODEL"] = args.local_model
            env["YUNA_LOCAL_PROVIDER_SYSTEM_PROMPT_FILE"] = prompts_dir
            env["YUNA_LOCAL_PROVIDER_CACHE_PROMPT"] = "1"
            if args.warm_prefix:
                env["YUNA_LOCAL_PROVIDER_WARM_PREFIX"] = "1"
            if args.vision:
                env["YUNA_LOCAL_PROVIDER_VISION"] = "1"
            if args.fallback_port and args.fallback_model:
                env["YUNA_LOCAL_PROVIDER_FALLBACK_PORT"] = str(args.fallback_port)
                env["YUNA_LOCAL_PROVIDER_FALLBACK_MODEL"] = args.fallback_model
            if args.memory_db:
                env["YUNA_LOCAL_PROVIDER_LEGACY_MEMORY_DB"] = str(args.memory_db.resolve())
                if args.write_transcript:
                    env["YUNA_LOCAL_PROVIDER_WRITE_TRANSCRIPT"] = "1"
                else:
                    env["YUNA_LOCAL_PROVIDER_HISTORY"] = "1"
            else:
                env["YUNA_LOCAL_PROVIDER_HISTORY"] = "1"
        elif args.provider == "gemini":
            env["YUNA_GEMINI_MODEL"] = args.gemini_model
            env["YUNA_GEMINI_SYSTEM_PROMPT_FILE"] = prompts_dir
            env["YUNA_GEMINI_HISTORY"] = "1"
            if args.vision:
                env["YUNA_GEMINI_VISION"] = "1"
            if args.fallback_port and args.fallback_model:
                env["YUNA_GEMINI_FALLBACK_LOCAL_PORT"] = str(args.fallback_port)
                env["YUNA_GEMINI_FALLBACK_LOCAL_MODEL"] = args.fallback_model
            if args.memory_db:
                env["YUNA_BRAIN_MEMORY_DB"] = str(args.memory_db.resolve())
        elif args.provider == "groq":
            env["YUNA_GROQ_MODEL"] = args.groq_model
            env["YUNA_GROQ_SYSTEM_PROMPT_FILE"] = prompts_dir
            if args.memory_db:
                env["YUNA_BRAIN_MEMORY_DB"] = str(args.memory_db.resolve())

    return env


def print_ownership_map(args: argparse.Namespace, binary: Path) -> None:
    summary = {
        "entry_point": str(binary),
        "listen": f"http://127.0.0.1:{args.port}",
        "mode": args.mode,
        "provider": args.provider if args.mode != "bridge" else "fastapi-upstream",
        "rust_native": (
            [
                "HTTP/WS transport & concurrency limits",
                "POST /api/chat & GET /api/chat/stream",
                "GET /api/health & GET /api/ready",
                "GET/POST /api/brain/mood & GET /api/brain/runtime",
                "yuna-brain: static assets, configured persona, mood, time, current_app, consistency anchor, style/filler filter, persona validator",
                "yuna-agent: 5-gate ToolPolicy, durable SQLite TaskRuntime, scoped one-use approvals, jailed builtins (/api/agent/tools*, /api/agent/tasks*)" if args.enable_agent else "yuna-agent disabled (pass --enable-agent to activate native Rust tools/tasks)",
                "yuna-memory: SQLx transcript & FTS5/hybrid episodic recall" if args.memory_db else "in-memory bounded session history & opener variety",
            ]
            if args.mode != "bridge"
            else ["HTTP/WS reverse proxy & admission control (38 Android routes)"]
        ),
        "python_fastapi": (
            [
                f"Upstream FastAPI at 127.0.0.1:{args.upstream_port}: settings, providers, sync, memory writes, notifications, screen, device/agent tools",
                "Autonomy daemon, STT/TTS engines, Warudo avatar orchestration",
            ]
            if args.mode in ("bridge", "hybrid")
            else ["Not attached in standalone native mode"]
        ),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False), flush=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=None)
    parser.add_argument("--mode", choices=("hybrid", "native", "bridge"), default="hybrid")
    parser.add_argument("--port", type=int, default=8012)
    parser.add_argument("--upstream-port", type=int, default=8000)
    parser.add_argument("--token", default=os.environ.get("YUNA_TRANSPORT_TOKEN", ""))
    parser.add_argument("--provider", choices=("local", "gemini", "groq"), default="local")
    parser.add_argument("--local-port", type=int, default=8088)
    parser.add_argument("--local-model", default="glm-4-9b-0414-abliterated")
    parser.add_argument("--gemini-model", default="gemini-2.5-flash")
    parser.add_argument("--groq-model", default="llama-3.3-70b-versatile")
    parser.add_argument("--fallback-port", type=int, default=None)
    parser.add_argument("--fallback-model", default=None)
    parser.add_argument("--prompts-dir", type=Path, default=None)
    parser.add_argument("--memory-db", type=Path, default=None)
    parser.add_argument("--write-transcript", action="store_true")
    parser.add_argument("--warm-prefix", action="store_true")
    parser.add_argument("--vision", action="store_true")
    parser.add_argument("--pronoun-style", default="")
    parser.add_argument("--brainrot-max", type=float, default=None)
    parser.add_argument("--humor-max", type=float, default=None)
    parser.add_argument("--mood", default="neutral")
    parser.add_argument("--timezone", default="Asia/Ho_Chi_Minh")
    parser.add_argument("--utc-offset-minutes", type=int, default=420)
    parser.add_argument("--no-time", dest="enable_time", action="store_false")
    parser.add_argument("--no-validate", dest="validate_replies", action="store_false")
    parser.add_argument("--identity", default="Yuna")
    parser.add_argument("--enable-agent", action="store_true")
    parser.add_argument("--agent-db", type=Path, default=None)
    parser.add_argument("--agent-workspace", type=Path, default=None)
    parser.add_argument("--agent-allowed-tools", default="")
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    binary = find_binary(args.binary)
    env = build_env(args)
    print_ownership_map(args, binary)
    if args.dry_run:
        return 0
    return subprocess.call([str(binary)], env=env)


if __name__ == "__main__":
    raise SystemExit(main())
