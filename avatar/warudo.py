"""Desktop bridge from the active expression director to Warudo VMC."""

from threading import Event, Thread, current_thread
from time import monotonic
from typing import Callable

from core.logger import logger
from events.types import AuraState, Expression


class WarudoVmcRenderer:
    """Publish the latest expression on a fixed clock using the Rust sender."""

    def __init__(self, output):
        self._output = output
        self._frame_source: Callable[[], Expression] | None = None
        self._worker: Thread | None = None
        self._stopping = Event()
        self._revision = 0

    def bind_expression_source(self, director) -> None:
        def frame() -> Expression:
            director.tick(monotonic())
            return director.expression

        self._frame_source = frame

    def set_state(self, _state: AuraState) -> None:
        pass

    def show(self) -> None:
        source = self._frame_source
        if source is None or self._worker is not None:
            return
        self._stopping.clear()
        self._worker = Thread(target=self._run, args=(source,), name="yuna-warudo-vmc", daemon=True)
        self._worker.start()

    def _run(self, source: Callable[[], Expression]) -> None:
        failed = False
        try:
            while not self._stopping.is_set():
                self._revision += 1
                try:
                    self._output.frame(self._revision, source().value)
                    failed = False
                except RuntimeError:
                    if not failed:
                        logger.warning("Local Warudo expression output is unavailable")
                        failed = True
                self._stopping.wait(0.025)
        finally:
            try:
                self._output.clear()
            except RuntimeError:
                logger.debug("Local Warudo expression reset could not be sent")

    def hide(self) -> None:
        self._stopping.set()
        worker = self._worker
        if worker is not None and worker is not current_thread():
            worker.join(1.0)
            if not worker.is_alive():
                self._worker = None

    def close(self) -> None:
        self.hide()
        self._frame_source = None
