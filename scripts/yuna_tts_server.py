"""Lightweight local Vietnamese TTS HTTP worker for Yuna Studio (port 8089).

Implements the OpenAI / VieNeu-compatible `/v1/audio/speech` contract returning
24 kHz mono PCM16 WAV audio so `yuna-transport`'s `StreamDirector` can compute
real 50 Hz RMS lip-sync envelopes and play crisp voice via Windows WASAPI.

Primary backend: Microsoft Edge Neural Vietnamese (`vi-VN-HoaiMyNeural`) + `ffmpeg` decode.
Offline fallback: Windows `System.Speech` SAPI5 WAV output (works with zero internet).
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

app = FastAPI(title="Yuna Local TTS Worker", version="1.0.0")

DEFAULT_VOICE = os.environ.get("YUNA_TTS_VOICE", "vi-VN-HoaiMyNeural").strip() or "vi-VN-HoaiMyNeural"
FFMPEG_BIN = shutil.which("ffmpeg")


class SpeechRequest(BaseModel):
    model: str = "vieneu-tts"
    input: Optional[str] = None
    text: Optional[str] = None
    voice: Optional[str] = None
    response_format: str = "wav"
    speed: float = 1.0
    pitch: Optional[str] = None


def _speed_to_edge_rate(speed: float) -> str:
    clamped = max(0.75, min(1.35, float(speed)))
    pct = int(round((clamped - 1.0) * 100.0))
    return f"+{pct}%" if pct >= 0 else f"{pct}%"


def _pitch_to_edge_hz(pitch: Optional[str]) -> str:
    if not pitch:
        return "+2Hz"
    p = pitch.strip()
    if p.endswith("Hz"):
        return p
    if p.endswith("%"):
        try:
            pct = float(p[:-1])
            hz = int(round(max(-15.0, min(15.0, pct)) * 0.8))
            return f"+{hz}Hz" if hz >= 0 else f"{hz}Hz"
        except ValueError:
            return "+2Hz"
    return "+2Hz"


async def _synthesize_edge_wav(text: str, voice: str, speed: float, pitch: Optional[str]) -> bytes:
    import edge_tts

    if not FFMPEG_BIN:
        raise RuntimeError("ffmpeg not found on PATH for edge-tts MP3->WAV conversion")

    rate = _speed_to_edge_rate(speed)
    pitch_hz = _pitch_to_edge_hz(pitch)
    comm = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch_hz)

    mp3_chunks: list[bytes] = []
    async for chunk in comm.stream():
        if chunk.get("type") == "audio":
            data = chunk.get("data")
            if isinstance(data, (bytes, bytearray)):
                mp3_chunks.append(bytes(data))
    mp3_bytes = b"".join(mp3_chunks)
    if not mp3_bytes:
        raise RuntimeError("edge-tts returned empty audio stream")

    proc = await asyncio.create_subprocess_exec(
        FFMPEG_BIN,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "mp3",
        "-i",
        "pipe:0",
        "-ac",
        "1",
        "-ar",
        "24000",
        "-sample_fmt",
        "s16",
        "-f",
        "wav",
        "pipe:1",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    wav_bytes, stderr_bytes = await asyncio.wait_for(proc.communicate(mp3_bytes), timeout=15.0)
    if proc.returncode != 0 or len(wav_bytes) < 44:
        err = stderr_bytes.decode("utf-8", errors="ignore").strip()
        raise RuntimeError(f"ffmpeg decode failed ({proc.returncode}): {err}")
    return wav_bytes


def _synthesize_sapi_wav_sync(text: str, speed: float) -> bytes:
    if os.name != "nt":
        raise RuntimeError("Windows SAPI fallback is only available on Windows")
    shell = shutil.which("powershell") or shutil.which("pwsh")
    if not shell:
        raise RuntimeError("PowerShell not available for SAPI fallback")

    sapi_rate = max(-4, min(6, int(round((float(speed) - 1.0) * 8.0))))
    with tempfile.TemporaryDirectory(prefix="yuna_sapi_") as tmpdir:
        out_path = Path(tmpdir) / "speech.wav"
        env = os.environ.copy()
        env["YUNA_SAPI_TEXT"] = text
        env["YUNA_SAPI_OUT"] = str(out_path)
        script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.Rate = {sapi_rate}; "
            "$s.Volume = 100; "
            "$s.SetOutputToWaveFile($env:YUNA_SAPI_OUT); "
            "$s.Speak($env:YUNA_SAPI_TEXT); "
            "$s.Dispose();"
        )
        subprocess.run(
            [shell, "-NoProfile", "-NonInteractive", "-Command", script],
            env=env,
            check=True,
            timeout=20.0,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        data = out_path.read_bytes()
        if len(data) < 44:
            raise RuntimeError("SAPI produced empty WAV file")
        return data


@app.get("/health")
async def health() -> JSONResponse:
    edge_available = False
    try:
        import importlib.util

        edge_available = importlib.util.find_spec("edge_tts") is not None and FFMPEG_BIN is not None
    except Exception:
        edge_available = False
    return JSONResponse(
        {
            "ok": True,
            "backend": "edge-tts+ffmpeg" if edge_available else "windows-sapi",
            "voice": DEFAULT_VOICE,
            "ffmpeg": bool(FFMPEG_BIN),
        }
    )


@app.post("/v1/audio/speech")
async def audio_speech(req: SpeechRequest) -> Response:
    text = (req.input or req.text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="empty text")
    if len(text) > 1000:
        text = text[:1000]

    voice = (req.voice or "").strip()
    if not voice or voice == "yuna_vi":
        voice = DEFAULT_VOICE

    try:
        wav_bytes = await asyncio.wait_for(
            _synthesize_edge_wav(text, voice, req.speed, req.pitch),
            timeout=14.0,
        )
        return Response(content=wav_bytes, media_type="audio/wav", headers={"X-Yuna-TTS": "edge-tts"})
    except Exception as edge_err:
        try:
            wav_bytes = await asyncio.to_thread(_synthesize_sapi_wav_sync, text, req.speed)
            return Response(
                content=wav_bytes,
                media_type="audio/wav",
                headers={"X-Yuna-TTS": "windows-sapi", "X-Yuna-TTS-Fallback": str(edge_err)[:120]},
            )
        except Exception as sapi_err:
            raise HTTPException(
                status_code=503,
                detail=f"edge-tts failed ({edge_err}); sapi fallback failed ({sapi_err})",
            ) from sapi_err


def main() -> None:
    import uvicorn

    host = os.environ.get("YUNA_TTS_HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = int(os.environ.get("YUNA_TTS_PORT", "8089"))
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
