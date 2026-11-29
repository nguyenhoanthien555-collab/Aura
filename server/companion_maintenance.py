"""One cancellable scheduler for read-only news and nightly memory consolidation."""
import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from core.logger import logger


class CompanionMaintenance:
    def __init__(self, settings, runtime, *, clock=None, interval=60, power_connected=None):
        self.settings, self.runtime = settings, runtime
        self.clock = clock or (lambda: datetime.now(ZoneInfo(settings.briefing_timezone)))
        self.interval = interval
        self._task = None
        self._last_dream = None
        self._last_news = None
        self.power_connected=power_connected or external_power_connected

    def start(self):
        if self._task is None and (self.settings.dream_enabled or getattr(self.settings, "sentinel_enabled", False)):
            self._task = asyncio.create_task(self._run(), name="aura-companion-maintenance")

    async def _run(self):
        while True:
            await asyncio.sleep(self.interval)
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("Nightly consolidation unavailable; retrying next interval")

    async def tick(self):
        now = self.clock()
        if getattr(self.settings, "sentinel_enabled", False) and (
            self._last_news is None or now - self._last_news >= timedelta(hours=6)):
            from server.routes.sentinel import get_sentinel
            service = await asyncio.to_thread(get_sentinel)
            await service.collect()
            self._last_news = now
        if not self.settings.dream_enabled:
            return
        if not 2 <= now.hour < 4:
            return
        day = (now - timedelta(days=1)).date()
        if day == self._last_dream:
            return
        if getattr(self.settings,"dream_require_ac",True) and await asyncio.to_thread(self.power_connected) is not True:
            return
        last_user = await asyncio.to_thread(self.runtime.memory.last_said_at)
        if last_user is not None:
            # Existing memory timestamps are local naive datetimes by contract.
            local_now = now.replace(tzinfo=None)
            if local_now - last_user.replace(tzinfo=None) < timedelta(minutes=15):
                return
        from server.routes.dream import get_dream_service
        service = await asyncio.to_thread(get_dream_service)
        await asyncio.to_thread(service.consolidate, day)
        if getattr(self.settings,"dream_semantic_enabled",False):
            from server.routes.dream import get_semantic_dream_service
            learner=await asyncio.to_thread(get_semantic_dream_service)
            await asyncio.to_thread(learner.consolidate,day)
        self._last_dream = day

    async def close(self):
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None


def external_power_connected():
    """A desktop with no battery is on mains; unreadable power state defers work."""
    try:
        import psutil
        battery=psutil.sensors_battery()
        return True if battery is None else bool(battery.power_plugged)
    except Exception:return None
