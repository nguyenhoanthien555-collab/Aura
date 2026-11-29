"""Bounded, source-labelled daily context. No model-generated facts or credentials."""
from __future__ import annotations

import asyncio
import copy
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx


class DailyBriefing:
    def __init__(self, settings, *, transport=None, clock=None, priorities=None):
        self.settings = settings
        self.transport = transport
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.priorities = priorities or (lambda: [])
        self._cached = None
        self._lock = asyncio.Lock()
        self._calendar_authorization = None

    async def get(self):
        async with self._lock:
            now = self.clock().astimezone(ZoneInfo(self.settings.briefing_timezone))
            if self._cached:
                previous = datetime.fromisoformat(self._cached["generated_at"])
                if previous.date() == now.date() and timedelta(0) <= now - previous < timedelta(minutes=15):
                    return copy.deepcopy(self._cached)
            async with httpx.AsyncClient(timeout=5, transport=self.transport, follow_redirects=False) as client:
                weather, calendar, news = await asyncio.gather(
                    self._section(self._weather(client), "wttr.in / Open-Meteo"),
                    self._section(self._calendar(client, now), self.settings.calendar_provider),
                    self._section(self._news(client), "Hacker News"),
                )
            try:
                priorities = await asyncio.to_thread(self.priorities)
                priorities = [str(x)[:300] for x in priorities if str(x).strip()][:3]
            except Exception:
                priorities = []
            result = dict(generated_at=now.isoformat(), date=now.date().isoformat(),
                timezone=self.settings.briefing_timezone, weather=weather,
                calendar=calendar, news=news, priorities=priorities)
            result["text"] = render_briefing(result)
            self._cached = result
            return copy.deepcopy(result)

    async def _section(self, operation, source):
        try:
            # Include the whole operation, not just each individual HTTP call.
            async with asyncio.timeout(8):
                return await operation
        except asyncio.CancelledError:
            raise
        except httpx.HTTPStatusError as exc:
            state = "authorization_required" if exc.response.status_code in (401, 403) else "unavailable"
            return {"status": state, "source": source}
        except PermissionError:
            return {"status":"authorization_required","source":source}
        except Exception:
            return {"status": "unavailable", "source": source}

    async def _json(self, client, url, **kwargs):
        async with client.stream("GET", url, **kwargs) as response:
            response.raise_for_status()
            payload = bytearray()
            async for chunk in response.aiter_bytes():
                payload.extend(chunk)
                if len(payload) > 1024 * 1024:
                    raise ValueError("Daily context response too large")
            import json
            return json.loads(payload)

    async def _weather(self, client):
        if not self.settings.briefing_city.strip():
            return {"status": "not_configured", "source": "wttr.in"}
        try:
            async with asyncio.timeout(2):
                return await self._weather_wttr(client)
        except asyncio.CancelledError:
            raise
        except Exception:
            return await self._weather_open_meteo(client)

    async def _weather_wttr(self, client):
        city = self.settings.briefing_city.strip()
        if not city:
            return {"status": "not_configured", "source": "wttr.in"}
        data = await self._json(client, f"https://wttr.in/{quote(city, safe='')}?format=j1")
        current = data["current_condition"][0]
        rain = max((int(x.get("chanceofrain", 0)) for x in data["weather"][0]["hourly"]), default=0)
        temperature = float(current["temp_C"])
        if not -100 <= temperature <= 70 or not 0 <= rain <= 100:
            raise ValueError("Invalid weather data")
        return dict(status="available", source="wttr.in", city=city,
            temperature_c=temperature, rain_probability_pct=rain,
            observed_at=str(current.get("localObsDateTime", ""))[:80])

    async def _weather_open_meteo(self, client):
        city = self.settings.briefing_city.strip()
        places = await self._json(client, "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": city, "count": 1, "language": "en", "format": "json"})
        place = places["results"][0]
        latitude, longitude = float(place["latitude"]), float(place["longitude"])
        if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
            raise ValueError("Invalid weather coordinates")
        coordinates = {"latitude": latitude, "longitude": longitude, "timezone": self.settings.briefing_timezone}
        forecast, air = await asyncio.gather(
            self._json(client, "https://api.open-meteo.com/v1/forecast", params={**coordinates,
                "current": "temperature_2m", "daily": "precipitation_probability_max", "forecast_days": 1}),
            self._section(self._json(client, "https://air-quality-api.open-meteo.com/v1/air-quality",
                params={**coordinates, "current": "us_aqi"}), "Open-Meteo air quality"),
        )
        temperature = float(forecast["current"]["temperature_2m"])
        rain = float(forecast["daily"]["precipitation_probability_max"][0])
        if not -100 <= temperature <= 70 or not 0 <= rain <= 100:
            raise ValueError("Invalid forecast")
        result = dict(status="available", source="Open-Meteo", source_url="https://open-meteo.com/",
            city=city, resolved_city=str(place.get("name", city))[:128], temperature_c=temperature,
            rain_probability_pct=rain, observed_at=str(forecast["current"]["time"]), modeled=True)
        aqi = air.get("current", {}).get("us_aqi")
        if isinstance(aqi, (int, float)) and 0 <= aqi <= 1000:
            result["us_aqi"] = aqi
        return result

    async def _calendar(self, client, now):
        provider = self.settings.calendar_provider
        if provider == "none":
            return {"status": "not_configured", "source": provider, "events": []}
        if self._calendar_authorization is None:
            from companion.calendar_oauth import CalendarAuthorization
            self._calendar_authorization=CalendarAuthorization(self.settings,transport=self.transport)
        secret=await self._calendar_authorization.access_token()
        if not secret:return {"status":"not_configured","source":provider,"events":[]}
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=1)
        headers = {"Authorization": f"Bearer {secret}"}
        if provider == "google":
            calendar_id = quote(self.settings.calendar_id, safe="")
            data = await self._calendar_json(client, f"https://www.googleapis.com/calendar/v3/calendars/{calendar_id}/events",
                headers=headers, params={"timeMin": start.isoformat(), "timeMax": end.isoformat(),
                    "singleEvents": "true", "orderBy": "startTime", "maxResults": 100})
            events = [dict(title=str(x.get("summary", "Cuộc hẹn"))[:200],
                start=x.get("start", {}).get("dateTime", x.get("start", {}).get("date", "")))
                for x in data.get("items", []) if x.get("status") != "cancelled"]
            truncated = bool(data.get("nextPageToken"))
        else:
            headers["Prefer"] = 'outlook.timezone="UTC"'
            data = await self._calendar_json(client, "https://graph.microsoft.com/v1.0/me/calendarView",
                headers=headers, params={"startDateTime": start.isoformat(), "endDateTime": end.isoformat(),
                    "$orderby": "start/dateTime", "$top": 100,
                    "$select": "subject,start,isCancelled"})
            events = [dict(title=str(x.get("subject", "Cuộc hẹn"))[:200],
                start=str(x.get("start", {}).get("dateTime", "")) + "Z")
                for x in data.get("value", []) if not x.get("isCancelled")]
            truncated = bool(data.get("@odata.nextLink"))
        for event in events:
            value = event["start"]
            if "T" in value:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                event["start"] = parsed.astimezone(now.tzinfo).isoformat()
        return dict(status="available", source=provider, events=events[:20], truncated=truncated or len(events) > 20)

    async def _calendar_json(self,client,url,*,headers,params):
        try:return await self._json(client,url,headers=headers,params=params)
        except httpx.HTTPStatusError as error:
            if error.response.status_code!=401:raise
            refreshed=await self._calendar_authorization.access_token(force_refresh=True)
            if not refreshed:raise
            return await self._json(client,url,headers={**headers,"Authorization":"Bearer "+refreshed},params=params)

    async def _news(self, client):
        if not self.settings.briefing_news_enabled:
            return {"status": "disabled", "source": "Hacker News", "items": []}
        ids = await self._json(client, "https://hacker-news.firebaseio.com/v0/topstories.json")
        ids = [x for x in ids[:10] if isinstance(x, int) and x > 0][:5]
        stories = await asyncio.gather(*(self._json(client,
            f"https://hacker-news.firebaseio.com/v0/item/{i}.json") for i in ids), return_exceptions=True)
        items = []
        for story in stories:
            if not isinstance(story, dict) or story.get("deleted") or story.get("dead"):
                continue
            if story.get("type") != "story" or not story.get("title"):
                continue
            items.append(dict(title=str(story["title"])[:250],
                url=f"https://news.ycombinator.com/item?id={int(story['id'])}",
                published_at=int(story.get("time", 0))))
        return dict(status="available" if items else "unavailable", source="Hacker News", items=items)


def render_briefing(data):
    parts = [f"Chào buổi sáng cậu! Hôm nay là ngày {data['date']}."]
    weather = data["weather"]
    if weather["status"] == "available":
        parts.append(f"Ở {weather['city']}, nhiệt độ hiện tại là {weather['temperature_c']:g} độ C.")
        if "us_aqi" in weather:
            parts.append(f"Chỉ số AQI ước tính từ Open-Meteo là {weather['us_aqi']:g}.")
        if weather["rain_probability_pct"] >= 50:
            parts.append("Hôm nay có khả năng mưa, cậu nhớ mang áo mưa hoặc ô nhé.")
    else:
        parts.append("Tớ chưa lấy được thời tiết hiện tại.")
    calendar = data["calendar"]
    if calendar["status"] == "available":
        events = calendar.get("events", [])
        if events:
            parts.append("Lịch hôm nay: " + "; ".join(
                f"{x['start'][11:16] if 'T' in x['start'] else 'cả ngày'} {x['title']}" for x in events[:3]) + ".")
        else:
            parts.append("Lịch đã kết nối không có cuộc hẹn hôm nay.")
    else:
        parts.append("Lịch cá nhân hiện chưa sẵn sàng.")
    if data["priorities"]:
        parts.append("Việc ưu tiên: " + "; ".join(data["priorities"]) + ".")
    if data["news"].get("items"):
        parts.append("Tin công nghệ trên Hacker News: " + data["news"]["items"][0]["title"] + ".")
    return " ".join(parts)[:3900]
