"""A durable fictional routine driven by the server's configured clock."""

from datetime import date
from pathlib import Path
from time import monotonic

from core.logger import logger
from core.paths import DATA_DIR
from core.temporal import TemporalClock


PHASES = (
    ("quiet hours", 20, 65, "quiet"),
    ("fictional writing practice", 80, 15, "focused"),
    ("simulated journal", 50, 35, "reflective"),
    ("quiet hours", 20, 65, "quiet"),
)


class SimulatedRoutine:
    def __init__(self, store, clock):
        self.store = store
        self.clock = clock
        self._last = None
        self._retry_after = 0.0

    def tick(self) -> None:
        now = self.clock.now()
        phase = sum(now.hour >= start for start in (8, 18, 22))
        window = (now.date().toordinal(), phase)
        if window == self._last or monotonic() < self._retry_after:
            return
        try:
            self.store.advance(*window)
        except (RuntimeError, ValueError):
            self._retry_after = monotonic() + 30.0
            raise
        self._last = window

    def snapshot(self) -> dict:
        steps, total, days = self.store.snapshot()
        day, phase, _ = days[0] if days else (None, 0, 0)
        activity, energy, fatigue, mood = PHASES[phase]
        goal_status = "completed" if steps == total else "in_progress" if phase == 1 else "paused"
        return {
            "enabled": True,
            "simulated": True,
            "date": date.fromordinal(day).isoformat() if day else None,
            "activity": activity if day else None,
            "energy": energy if day else None,
            "fatigue": fatigue if day else None,
            "mood": mood if day else None,
            "goal": {
                "name": "Fictional writing practice",
                "steps": steps,
                "total_steps": total,
                "status": goal_status,
            },
            "journal": [
                {
                    "date": date.fromordinal(ordinal).isoformat(),
                    "last_activity": PHASES[stage][0],
                    "completed_step": step or None,
                }
                for ordinal, stage, step in days
            ],
            "next_day_plan": "Continue fictional writing practice" if steps < total else "Keep the simulated journal",
        }


def build_simulated_routine(path, config):
    if path:
        try:
            from yuna_autonomy_rs import SimulatedPersonalState

            database = DATA_DIR / Path(path).expanduser()
            return SimulatedRoutine(SimulatedPersonalState(database), TemporalClock.from_config(config))
        except (ImportError, OSError, TypeError, ValueError, RuntimeError) as error:
            logger.warning("Simulated routine unavailable (%s)", type(error).__name__)
    return None
