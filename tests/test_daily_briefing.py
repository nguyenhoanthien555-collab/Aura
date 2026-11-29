from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import httpx
import pytest
from pydantic import SecretStr
from companion.daily import DailyBriefing

def config(**values):
    return SimpleNamespace(**(dict(briefing_city="Saigon", briefing_timezone="Asia/Ho_Chi_Minh",
        briefing_news_enabled=True, calendar_provider="none", calendar_id="primary",
        calendar_access_token=SecretStr("")) | values))

def handler(request):
    if request.url.host == "wttr.in":
        assert "authorization" not in request.headers
        return httpx.Response(200, json={"current_condition": [{"temp_C": "29"}],
            "weather": [{"hourly": [{"chanceofrain": "80"}]}]})
    if request.url.path.endswith("topstories.json"):
        return httpx.Response(200, json=[10])
    return httpx.Response(200, json={"id": 10, "type": "story", "title": "A real source title", "time": 1})

@pytest.mark.asyncio
async def test_weather_news_and_priorities_are_source_backed():
    result = await DailyBriefing(config(), transport=httpx.MockTransport(handler), priorities=lambda: ["Finish Aura"]).get()
    assert result["weather"]["temperature_c"] == 29
    assert result["calendar"]["status"] == "not_configured"
    assert result["news"]["items"][0]["url"] == "https://news.ycombinator.com/item?id=10"
    assert result["priorities"] == ["Finish Aura"]
    assert "áo mưa" in result["text"]

@pytest.mark.asyncio
async def test_offline_sources_never_fabricate_weather_or_free_calendar():
    def offline(request):
        raise httpx.ConnectError("private-host-and-token", request=request)
    result = await DailyBriefing(config(), transport=httpx.MockTransport(offline)).get()
    assert result["weather"]["status"] == "unavailable"
    assert "temperature_c" not in result["weather"]
    assert "private-host-and-token" not in str(result)
    assert "không có cuộc hẹn" not in result["text"]

@pytest.mark.asyncio
async def test_google_token_only_goes_to_google_and_times_are_local():
    def respond(request):
        if request.url.host != "www.googleapis.com": return handler(request)
        assert request.headers["Authorization"] == "Bearer calendar-only-secret"
        assert request.url.params["singleEvents"] == "true"
        return httpx.Response(200, json={"items": [
            {"summary": "Standup", "start": {"dateTime": "2026-11-02T02:00:00Z"}},
            {"summary": "Cancelled", "status": "cancelled", "start": {}}]})
    result = await DailyBriefing(config(calendar_provider="google", calendar_access_token=SecretStr("calendar-only-secret")),
        transport=httpx.MockTransport(respond)).get()
    assert result["calendar"]["events"][0]["start"].endswith("09:00:00+07:00")
    assert "09:00 Standup" in result["text"]
    assert "calendar-only-secret" not in str(result)
    assert len(result["calendar"]["events"]) == 1

@pytest.mark.asyncio
async def test_expired_outlook_authorization_is_explicit_without_secret_echo():
    def respond(request):
        if request.url.host == "graph.microsoft.com": return httpx.Response(401, json={"error": "private-info"})
        return handler(request)
    result = await DailyBriefing(config(calendar_provider="outlook", calendar_access_token=SecretStr("calendar-secret")),
        transport=httpx.MockTransport(respond)).get()
    assert result["calendar"]["status"] == "authorization_required"
    assert "calendar-secret" not in str(result)
    assert "private-info" not in str(result)

@pytest.mark.asyncio
async def test_cache_is_defensive_and_expires_at_local_midnight():
    current = [datetime(2026, 11, 2, 16, 59, tzinfo=timezone.utc)]
    calls = []
    def respond(request):
        calls.append(request.url); return handler(request)
    service = DailyBriefing(config(), transport=httpx.MockTransport(respond), clock=lambda: current[0])
    result = await service.get(); count = len(calls)
    result["weather"]["temperature_c"] = -99
    assert (await service.get())["weather"]["temperature_c"] == 29
    assert len(calls) == count
    current[0] += timedelta(minutes=2)
    assert (await service.get())["date"] == "2026-11-03"
    assert len(calls) > count

@pytest.mark.asyncio
async def test_disabled_sources_make_no_network_requests():
    def forbidden(request): pytest.fail("Disabled source contacted network")
    result = await DailyBriefing(config(briefing_city="", briefing_news_enabled=False), transport=httpx.MockTransport(forbidden)).get()
    assert result["weather"]["status"] == "not_configured"
    assert result["news"]["status"] == "disabled"

@pytest.mark.asyncio
async def test_real_weather_provider_fallback_uses_geocoded_forecast_and_labels_aqi():
    def respond(request):
        host=request.url.host
        if host=="wttr.in":raise httpx.ConnectError("unreachable",request=request)
        if host=="geocoding-api.open-meteo.com":return httpx.Response(200,json={"results":[{"latitude":10.8,"longitude":106.7,"name":"Saigon"}]})
        if host=="api.open-meteo.com":return httpx.Response(200,json={"current":{"temperature_2m":31,"time":"2026-11-02T08:00"},"daily":{"precipitation_probability_max":[75]}})
        if host=="air-quality-api.open-meteo.com":return httpx.Response(200,json={"current":{"us_aqi":42}})
        return handler(request)
    result=await DailyBriefing(config(),transport=httpx.MockTransport(respond)).get()
    assert result["weather"]["source"]=="Open-Meteo"
    assert result["weather"]["temperature_c"]==31
    assert result["weather"]["modeled"]
    assert "AQI ước tính" in result["text"]

@pytest.mark.asyncio
async def test_endpoint_authentication_and_no_public_cache(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from server import auth
    from server.routes import briefing
    monkeypatch.setattr(auth.settings, "auth_token", "test-only-token")
    monkeypatch.setattr(briefing, "_service", DailyBriefing(config(), transport=httpx.MockTransport(handler)))
    app = FastAPI(); app.include_router(briefing.router)
    with TestClient(app) as client:
        assert client.get("/api/briefing/morning").status_code == 401
        response = client.get("/api/briefing/morning", headers={"Authorization": "Bearer test-only-token"})
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
