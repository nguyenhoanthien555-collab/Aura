"""Tests for stream buffering and the no-model-tool-execution boundary."""

import json
from typing import Iterator

from brain.conversation import ConversationManager, _is_tool_request_prefix
from brain.prompt_builder import PromptBuilder
from brain.prompt_sections import TOOLS
from tools.base import Tool, ToolResult, ToolRisk, ok, Parameter
from tools.executor import ToolExecutor, ToolPolicy
from tools.registry import ToolRegistry


class DummyStore:
    def __init__(self):
        self.turns = []

    def get_recent(self, limit=20, session_id="default"):
        return self.turns

    def save(self, user_msg, aura_msg, session_id="default"):
        self.turns.append((user_msg, aura_msg))


class ScriptedStreamLLM:
    """Mock LLM supporting both streaming and multi-round generate."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.prompts = []

    def stream(self, prompt: str) -> Iterator[str]:
        self.prompts.append(prompt)
        if not self.responses:
            raise AssertionError("No more responses scripted")
        resp = self.responses.pop(0)
        # Yield in small chunk fragments
        chunk_size = 4
        for i in range(0, len(resp), chunk_size):
            yield resp[i : i + chunk_size]

    def generate(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if not self.responses:
            raise AssertionError("No more responses scripted")
        return self.responses.pop(0)


class EchoMathTool(Tool):
    name = "mock_calc"
    description = "Mock calculator tool"
    risk = ToolRisk.SAFE
    capability = "sandbox.execute"
    parameters = (
        Parameter(name="expr", description="expression to evaluate", required=True),
    )

    def execute(self, expr: str = "", **kwargs) -> ToolResult:
        return ok(f"evaluated:{expr}", tool=self.name)


def test_is_tool_request_prefix_detection():
    # Regular conversational prefixes
    assert _is_tool_request_prefix("Chào anh, hôm nay thế nào?")[0] is False
    assert _is_tool_request_prefix("Hello Aura")[0] is False
    assert _is_tool_request_prefix("Tớ là Aura")[0] is False

    # Tool call prefixes
    assert _is_tool_request_prefix('{"tool": "python_sandbox"')[0] is True
    assert _is_tool_request_prefix('```json\n{"tool": "create_custom_tool"')[0] is True
    assert _is_tool_request_prefix('{"tool":')[0] is True

    # Ambiguous short prefix waiting for more characters
    is_tool, is_decided = _is_tool_request_prefix('{"some_key":')
    assert is_tool is False
    assert is_decided is False  # Length < 40, needs more chars to know if "tool" appears


def test_prompt_builder_contains_tool_awareness():
    from brain.message import Message

    builder = PromptBuilder()
    prompt = builder.build(
        history=[],
        user_message=Message(role="user", content="Cần tính toán"),
        tools="mock_calc: calculate numbers",
    )
    assert TOOLS in prompt
    assert "TOOL AWARENESS & CAPABILITIES" in prompt
    assert "python_sandbox" in prompt
    assert "create_custom_tool" in prompt


def test_chat_stream_normal_text_yields_immediately():
    llm = ScriptedStreamLLM("Chào anh, hôm nay anh có khoẻ không?")
    mem = DummyStore()
    conv = ConversationManager(memory=mem, builder=PromptBuilder(), llm=llm)

    chunks = list(conv.chat_stream("Xin chào"))
    full_text = "".join(chunks)
    assert "Chào anh" in full_text
    # Should have streamed multiple small fragments without swallowing
    assert len(chunks) > 1


def test_chat_stream_uses_typed_action_result_before_narration():
    llm = ScriptedStreamLLM("The typed action completed.")
    registry = ToolRegistry()
    registry.register(EchoMathTool())
    executor = ToolExecutor(
        registry=registry,
        policy=ToolPolicy(enabled=True, allowed=frozenset({"mock_calc"})),
    )
    conv = ConversationManager(
        memory=DummyStore(),
        builder=PromptBuilder(),
        llm=llm,
        tools=executor,
    )
    seen = []

    def typed_action_result(request_text, turn):
        seen.append(request_text)
        return "typed-result-for-stream"

    conv._typed_action_result = typed_action_result

    list(conv.chat_stream("Calculate 2+2", offer_tools=True))

    assert seen == ["Calculate 2+2"]
    assert "typed-result-for-stream" in llm.prompts[0]
    assert TOOLS not in llm.prompts[0]


def test_chat_stream_rejects_raw_tool_json_without_executing_or_leaking_it():
    tool_call_json = '{"tool": "mock_calc", "arguments": {"expr": "2+2"}}'
    llm = ScriptedStreamLLM(tool_call_json)
    mem = DummyStore()

    registry = ToolRegistry()
    registry.register(EchoMathTool())
    policy = ToolPolicy(enabled=True, allowed=frozenset({"mock_calc"}))
    executor = ToolExecutor(registry=registry, policy=policy)

    conv = ConversationManager(
        memory=mem,
        builder=PromptBuilder(),
        llm=llm,
        tools=executor,
    )
    conv.action_decision = None

    chunks = list(conv.chat_stream("Tính 2+2 giúp anh", offer_tools=True))
    output = "".join(chunks)

    # Raw streaming output is never an execution path. Without the typed
    # boundary, malformed or legacy tool JSON must be withheld.
    assert '{"tool":' not in output
    assert '"arguments":' not in output
    assert output == "No action ran. Tool requests must use Aura's typed capability resolver."
    assert len(llm.prompts) == 1


def test_chat_stream_never_executes_sandbox_tool_json():
    from tools.builtins.sandbox import ExecuteSandboxPythonTool

    tool_call_json = '{"tool": "python_sandbox", "arguments": {"code": "print(2**10)"}}'
    llm = ScriptedStreamLLM(tool_call_json)
    mem = DummyStore()

    registry = ToolRegistry()
    sandbox_tool = ExecuteSandboxPythonTool()
    registry.register(sandbox_tool)

    policy = ToolPolicy(enabled=True, allowed=frozenset({"python_sandbox"}))
    executor = ToolExecutor(registry=registry, policy=policy)

    conv = ConversationManager(
        memory=mem,
        builder=PromptBuilder(),
        llm=llm,
        tools=executor,
    )
    conv.action_decision = None
    tool_calls = []
    conv._run_tool = lambda *args, **kwargs: tool_calls.append(args) or "unexpected execution"

    chunks = list(conv.chat_stream("Tính 2^10 trong sandbox", offer_tools=True))
    output = "".join(chunks)

    assert '{"tool":' not in output
    assert '"arguments":' not in output
    assert output == "No action ran. Tool requests must use Aura's typed capability resolver."
    assert tool_calls == []
    assert len(llm.prompts) == 1
