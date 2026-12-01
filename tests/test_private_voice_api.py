import sys
from types import SimpleNamespace
from fastapi import FastAPI
from fastapi.testclient import TestClient
from server.routes.voice import router
from server import auth

def test_native_post_keeps_text_out_of_urls_and_audio_out_of_public_caches(monkeypatch):
    captured=[]
    class Speech:
        def __init__(self,**kwargs): captured.append(kwargs)
        async def stream(self): yield {"type":"audio","data":b"synthetic-test-audio"}
    monkeypatch.setitem(sys.modules,"edge_tts",SimpleNamespace(Communicate=Speech))
    monkeypatch.setattr(auth.settings,"auth_token","voice-test-token")
    app=FastAPI();app.include_router(router)
    with TestClient(app) as client:
        assert client.post("/api/voice/tts",json={"text":"private calendar text"}).status_code==401
        response=client.post("/api/voice/tts",json={"text":"private calendar text"},
            headers={"Authorization":"Bearer voice-test-token"})
        assert response.status_code==200
        assert response.headers["Cache-Control"]=="no-store"
        assert response.request.url.query==b""
        assert captured[0]==dict(text="private calendar text",voice="vi-VN-HoaiMyNeural",rate="+5%",pitch="+8Hz")

def test_post_rejects_unbounded_text_before_contacting_speech_provider(monkeypatch):
    monkeypatch.setattr(auth.settings,"auth_token","voice-test-token")
    app=FastAPI();app.include_router(router)
    with TestClient(app) as client:
        response=client.post("/api/voice/tts",json={"text":"x"*4001},headers={"Authorization":"Bearer voice-test-token"})
        assert response.status_code==422
