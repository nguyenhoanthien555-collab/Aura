"""
High-fidelity Microsoft Edge neural text-to-speech endpoint.
Provides cloud speech synthesis with Vietnamese as the default Edge voice.
"""

from __future__ import annotations

import io
import asyncio
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from server.auth import verify_token
from pydantic import BaseModel, Field
from core.logger import logger

router = APIRouter(prefix="/api/voice", tags=["voice"], dependencies=[Depends(verify_token)])


class SpeechRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    voice: str = Field(default="vi-VN-HoaiMyNeural", max_length=80)
    rate: str = Field(default="+5%", pattern=r"^[+-]\d{1,3}%$")
    pitch: str = Field(default="+8Hz", pattern=r"^[+-]\d{1,3}Hz$")


@router.post("/tts")
async def synthesize_private_speech(request: SpeechRequest):
    """POST keeps personal briefing/chat text out of access-log URLs."""
    return await synthesize_speech(request.text, request.voice, request.rate, request.pitch)


@router.get("/tts")
async def synthesize_speech(
    text: str = Query(..., description="Text to synthesize into neural audio"),
    voice: str = Query("vi-VN-HoaiMyNeural", description="Microsoft Edge neural voice"),
    rate: str = Query("+0%", description="Speech rate adjustment (e.g. +0%, +10%, -5%)"),
    pitch: str = Query("+0Hz", description="Speech pitch adjustment (e.g. +0Hz, +2Hz)"),
):
    """
    Synthesize high-fidelity neural speech audio using Microsoft Edge TTS.
    Returns audio/mpeg stream.
    """
    cleaned_text = text.strip()
    if not cleaned_text:
        raise HTTPException(status_code=400, detail="Text cannot be empty")

    if len(cleaned_text) > 4000:
        raise HTTPException(status_code=400, detail="Text too long (max 4000 characters)")

    try:
        import edge_tts
    except ImportError as err:
        logger.warning("edge-tts library is not installed: %s", err)
        raise HTTPException(status_code=503, detail="edge-tts is not installed on the server")

    max_retries = 2
    for attempt in range(max_retries):
        try:
            communicate = edge_tts.Communicate(
                text=cleaned_text,
                voice=voice,
                rate=rate,
                pitch=pitch,
            )
            audio_stream = io.BytesIO()
            async with asyncio.timeout(25):
                async for chunk in communicate.stream():
                    if chunk.get("type") == "audio":
                        audio_stream.write(chunk.get("data", b""))
                        if audio_stream.tell() > 2 * 1024 * 1024:
                            raise ValueError("Speech audio budget exceeded")

            audio_bytes = audio_stream.getvalue()
            if not audio_bytes:
                raise HTTPException(status_code=500, detail="Edge TTS generated empty audio payload")
            break
        except Exception as exc:
            if attempt < max_retries - 1:
                await asyncio.sleep(0.5)
                continue
            logger.warning("Edge TTS synthesis failed (%s)", type(exc).__name__)
            raise HTTPException(status_code=500, detail="TTS synthesis error: speech is temporarily unavailable") from None

    return Response(
        content=audio_bytes,
        media_type="audio/mpeg",
        headers={
            "Content-Disposition": 'inline; filename="speech.mp3"',
            "Content-Type": "audio/mpeg",
            "Cache-Control": "no-store",
        },
    )
