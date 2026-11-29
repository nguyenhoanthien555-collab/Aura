"""Read-only technology snapshots with durable, source-linked results."""
import asyncio
import json
from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree
import httpx
from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column
from memory.models import Base
from memory.sqlite import db_lock


class SentinelSnapshot(Base):
    __tablename__ = "sentinel_snapshots"
    captured_at: Mapped[str] = mapped_column(String(40), primary_key=True)
    payload: Mapped[str] = mapped_column(Text)


class TechSentinel:
    def __init__(self, session, daily, *, transport=None, clock=None):
        self.session, self.daily = session, daily
        self.transport = transport
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._lock = asyncio.Lock()
        with db_lock:
            SentinelSnapshot.__table__.create(session.get_bind(), checkfirst=True)

    async def collect(self):
        async with self._lock:
            async with httpx.AsyncClient(timeout=5, transport=self.transport, follow_redirects=False) as client:
                sources = await asyncio.gather(
                    self.daily._section(self.daily._news(client), "Hacker News"),
                    self.daily._section(self._github(client), "GitHub recent AI repositories"),
                    self.daily._section(self._arxiv(client), "arXiv cs.AI"),
                    self.daily._section(self._x(client), "X recent AI posts"),
                )
            captured = self.clock().isoformat()
            result = {"captured_at": captured, "sources": sources}
            await asyncio.to_thread(self._save, captured, result)
            return result

    def _save(self, captured, result):
        with db_lock:
            record = self.session.get(SentinelSnapshot, captured) or SentinelSnapshot(captured_at=captured)
            record.payload = json.dumps(result, ensure_ascii=False)
            self.session.add(record)
            self.session.commit()

    def latest(self):
        with db_lock:
            row = self.session.query(SentinelSnapshot).order_by(SentinelSnapshot.captured_at.desc()).first()
            return json.loads(row.payload) if row else {"status": "not_collected", "sources": []}

    async def _github(self, client):
        since = (self.clock() - timedelta(days=7)).date().isoformat()
        data = await self.daily._json(client, "https://api.github.com/search/repositories",
            params={"q": f"topic:artificial-intelligence created:>{since}", "sort": "stars", "order": "desc", "per_page": 5},
            headers={"Accept": "application/vnd.github+json", "User-Agent": "Aura-Tech-Sentinel"})
        items = [{"title": str(x["full_name"])[:250], "url": "https://github.com/" + str(x["full_name"]),
            "description": str(x.get("description") or "")[:400], "stars": int(x.get("stargazers_count", 0))}
            for x in data.get("items", []) if isinstance(x.get("full_name"), str)]
        return {"status": "available", "source": "GitHub recent AI repositories", "items": items}

    async def _x(self,client):
        settings=self.daily.settings
        secret=getattr(settings,'sentinel_x_bearer',None)
        bearer=secret.get_secret_value() if hasattr(secret,'get_secret_value') else ''
        if not getattr(settings,'sentinel_x_enabled',False) or not bearer:
            return {'status':'not_configured','source':'X recent AI posts','items':[]}
        query=str(getattr(settings,'sentinel_x_query','AI -is:retweet')).strip()
        if not 1<=len(query)<=512:raise ValueError('X query exceeds limit')
        data=await self.daily._json(client,'https://api.x.com/2/tweets/search/recent',
            params={'query':query,'max_results':10,'tweet.fields':'created_at'},headers={'Authorization':'Bearer '+bearer})
        items=[]
        for row in data.get('data',[])[:10]:
            identifier=str(row.get('id',''))
            if not identifier.isascii() or not identifier.isdigit() or not 1<=len(identifier)<=20:continue
            items.append({'title':str(row.get('text',''))[:250],'url':'https://x.com/i/web/status/'+identifier,
                'published_at':str(row.get('created_at',''))[:80]})
        return {'status':'available' if not data.get('errors') else 'partial','source':'X recent AI posts','items':items[:5]}

    async def _arxiv(self, client):
        async with client.stream("GET", "https://export.arxiv.org/api/query", params={
            "search_query": "cat:cs.AI", "sortBy": "submittedDate", "sortOrder": "descending", "max_results": 5}) as response:
            response.raise_for_status()
            payload = bytearray()
            async for chunk in response.aiter_bytes():
                payload.extend(chunk)
                if len(payload) > 1024 * 1024:
                    raise ValueError("Feed too large")
        if b"<!DOCTYPE" in payload.upper() or b"<!ENTITY" in payload.upper():
            raise ValueError("Feed declarations are not supported")
        root = ElementTree.fromstring(payload)
        ns = {"a": "http://www.w3.org/2005/Atom"}
        items = []
        for entry in root.findall("a:entry", ns)[:5]:
            identifier = entry.findtext("a:id", "", ns)
            if not identifier.startswith(("http://arxiv.org/abs/", "https://arxiv.org/abs/")):
                continue
            items.append({"title": " ".join(entry.findtext("a:title", "", ns).split())[:250],
                "url": identifier.replace("http://", "https://", 1),
                "published_at": entry.findtext("a:published", "", ns)})
        return {"status": "available", "source": "arXiv cs.AI", "items": items}
