"""Open the optional SQLx reader for the active episodic SQLite store."""

from pathlib import Path

from core.logger import logger


def open_reader(session, scope: int):
    try:
        from yuna_memory_rs import HybridReader

        url = session.get_bind().engine.url
        if (
            url.get_backend_name() != "sqlite"
            or not url.database
            or url.database == ":memory:"
            or "uri" in url.query
        ):
            return None
        return HybridReader(Path(url.database), max(1, scope))
    except (ImportError, OSError, RuntimeError, TypeError, ValueError, OverflowError) as error:
        logger.warning("Native episodic reader unavailable (%s)", type(error).__name__)
        return None
