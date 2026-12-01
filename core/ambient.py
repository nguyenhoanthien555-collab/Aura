"""Optional read-only host metrics and a monotonic Pomodoro clock."""
import asyncio
import os
import shutil
import subprocess
import time
import threading


def collect_ambient_metrics():
    result = {"cpu_percent": None, "gpu_percent": None, "vram_used_mb": None, "vram_total_mb": None}
    try:
        import psutil
        result["cpu_percent"] = psutil.cpu_percent(interval=None)
    except (ImportError, OSError):
        pass
    executable = shutil.which("nvidia-smi")
    if executable:
        try:
            completed = subprocess.run([executable, "--query-gpu=utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=2,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0)
            if completed.returncode == 0:
                gpu, used, total = [float(x.strip()) for x in completed.stdout.splitlines()[0].split(",")]
                if 0 <= gpu <= 100 and 0 <= used <= total:
                    result.update(gpu_percent=gpu, vram_used_mb=used, vram_total_mb=total)
        except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
            pass
    return result


class AmbientController:
    def __init__(self, settings, *, monotonic=time.monotonic, metrics=collect_ambient_metrics):
        self.settings = settings
        self.clock, self.metrics = monotonic, metrics
        self._lock = threading.RLock()
        self._deadline = None
        self._overlay = None
        self._task = None
        self._metrics = {}

    def pomodoro(self, minutes):
        if not 0 <= minutes <= 180:
            raise ValueError("Pomodoro must be 0 to 180 minutes")
        with self._lock:
            self._deadline = self.clock() + minutes * 60 if minutes else None
        return self.status()

    def status(self):
        with self._lock:
            remaining = max(0, int(self._deadline - self.clock())) if self._deadline else 0
            return {"metrics": dict(self._metrics), "pomodoro_remaining_seconds": remaining,
                "overlay_enabled": self._overlay is not None}

    async def tick(self):
        metrics = await asyncio.to_thread(self.metrics)
        with self._lock:
            self._metrics = metrics
        if self._overlay:
            value = lambda key: "n/a" if metrics.get(key) is None else f"{metrics[key]:g}"
            remaining = self.status()["pomodoro_remaining_seconds"]
            self._overlay.set_widgets(f"CPU {value('cpu_percent')}% | GPU {value('gpu_percent')}% | "
                f"VRAM {value('vram_used_mb')}/{value('vram_total_mb')} MB | {remaining // 60:02d}:{remaining % 60:02d}")

    async def start(self):
        if not self.settings.ambient_enabled or self._task:
            return
        from core.overlay import ScreenEdgeOverlay, IS_WINDOWS
        if IS_WINDOWS:
            self._overlay = ScreenEdgeOverlay(pulse=False)
            await asyncio.to_thread(self._overlay.start)
            self._overlay.set_dimmed(True)
            self._overlay.show()
        self._task = asyncio.create_task(self._run(), name="aura-ambient")

    async def _run(self):
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                pass  # Optional telemetry must not interrupt the operator.
            await asyncio.sleep(5)

    async def close(self):
        if self._task:
            self._task.cancel()
            try: await self._task
            except asyncio.CancelledError: pass
            self._task = None
        if self._overlay:
            await asyncio.to_thread(self._overlay.close)
            self._overlay = None
