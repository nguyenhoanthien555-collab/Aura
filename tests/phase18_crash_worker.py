"""Child-process fault worker. Input is fake; a temp file models an external effect."""
import base64
import io
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image
from agent.computer_use_runtime import ComputerUseRuntime
from agent.desktop_session import DesktopSessionService, DESKTOP_TOOLS
from agent.cognitive.workflow_journal import WorkflowJournal
from agent.safety_gate import SafetyVerdict
from brain.native_fc import ModelTurn, ToolCallRequest
from tools.registry import ToolRegistry
from tests.test_desktop_session import RecordingClick

folder, mode, request_id = Path(sys.argv[1]), sys.argv[2], sys.argv[3]


class CrashJournal(WorkflowJournal):
    def save_snapshot(self, snapshot):
        result = super().save_snapshot(snapshot)
        if mode == 'before' and snapshot.metadata['desktop_session']['view'].get('dispatch_inflight'):
            os._exit(72)
        return result


def fake_execute(*_):
    (folder / 'effect.txt').write_text('exactly one fake external effect', encoding='utf-8')
    os._exit(73)


def factory(max_steps):
    image = Image.new('RGB', (100, 60), 'white')
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    encoded = base64.b64encode(buffer.getvalue()).decode()
    registry = ToolRegistry([RecordingClick()])
    executor = SimpleNamespace(registry=registry, is_allowed=lambda _: True, execute=fake_execute)
    model = lambda *_: ModelTurn(tool_calls=(ToolCallRequest('fake', 'click_mouse', {'x': 500, 'y': 500}),))
    runtime = ComputerUseRuntime(model, registry=registry, executor=executor,
        capture_func=lambda: (encoded, 'image/png', 100, 60), enable_hud=False,
        failsafe=False, settle_time=0, single_action_turns=True, allowed_tool_names=DESKTOP_TOOLS)
    from agent.computer_use_runtime import ForegroundAssertion
    ForegroundAssertion.get_current_foreground_id = staticmethod(lambda *_: 'fake-foreground')
    runtime.reflex_engine = None
    runtime.safety_gate = SimpleNamespace(evaluate_desktop_action=lambda **_: SimpleNamespace(verdict=SafetyVerdict.ALLOW))
    return runtime


service = DesktopSessionService(factory, journal=CrashJournal(str(folder / 'journal')))
run = service.start('Fake click crash acceptance', auto_run=False, client_request_id=request_id)
print(json.dumps({'run_id': run['run_id']}), flush=True)
service.advance(run['run_id'])
raise AssertionError('The injected crash did not occur')
