"""
Unit tests for AntigravityProvider (brain/providers/antigravity.py).
"""

import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from brain.native_fc import ModelTurn, ToolCallRequest
from brain.providers.antigravity import AntigravityProvider
from brain.providers.errors import ProviderTimeoutError, ProviderUnavailableError
from brain.router import BrainRouter


def test_antigravity_provider_init_and_properties():
    with patch("pathlib.Path.is_file", return_value=True):
        provider = AntigravityProvider(
            model="gemini-3.8-flash-low",
            timeout=45.0,
            effort="medium",
            cli_path=Path("/dummy/agy.exe"),
        )
        assert provider.provider_name == "antigravity"
        assert provider.supports_text is True
        assert provider.supports_vision is True
        assert provider.model == "gemini-3.8-flash-low"
        assert provider.timeout == 45.0
        assert provider.effort == "medium"
        assert provider.cli_path == Path("/dummy/agy.exe")


def test_antigravity_provider_missing_cli_raises():
    with patch("pathlib.Path.is_file", return_value=False), patch("shutil.which", return_value=None):
        with pytest.raises(ProviderUnavailableError, match="not found"):
            AntigravityProvider(cli_path=Path("/nonexistent/agy.exe"))


def test_antigravity_provider_generate_success():
    with patch("pathlib.Path.is_file", return_value=True):
        provider = AntigravityProvider(cli_path=Path("/dummy/agy.exe"))

    mock_res = MagicMock()
    mock_res.returncode = 0
    mock_res.stdout = json.dumps({"status": "SUCCESS", "response": "Hello from Gemini 3.8"})
    mock_res.stderr = ""

    with patch("subprocess.run", return_value=mock_res) as mock_run:
        reply = provider.generate("Hi")
        assert reply == "Hello from Gemini 3.8"
        mock_run.assert_called_once()
        cmd = mock_run.call_args[0][0]
        assert "-p" in cmd
        assert "--model" in cmd
        assert "--output-format" in cmd


def test_antigravity_provider_generate_timeout():
    with patch("pathlib.Path.is_file", return_value=True):
        provider = AntigravityProvider(cli_path=Path("/dummy/agy.exe"))

    with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="agy", timeout=60)):
        with pytest.raises(ProviderTimeoutError):
            provider.generate("Hi")


def test_antigravity_provider_generate_with_tools():
    with patch("pathlib.Path.is_file", return_value=True):
        provider = AntigravityProvider(cli_path=Path("/dummy/agy.exe"))

    mock_res = MagicMock()
    mock_res.returncode = 0
    mock_res.stdout = json.dumps({
        "status": "SUCCESS",
        "structured_output": {
            "thought": "Need to click search icon",
            "tool_calls": [
                {"name": "aura_mouse_click", "arguments": {"x": 500, "y": 300}}
            ],
            "final_answer": "Clicking search icon"
        }
    })
    mock_res.stderr = ""

    with patch("subprocess.run", return_value=mock_res):
        turn = provider.generate_with_tools(
            system="System rules",
            messages=[{"role": "user", "content": "Click search"}],
            tools=[{"name": "aura_mouse_click"}],
        )

        assert isinstance(turn, ModelTurn)
        assert turn.text == "Clicking search icon"
        assert len(turn.tool_calls) == 1
        assert turn.tool_calls[0].name == "aura_mouse_click"
        assert turn.tool_calls[0].arguments == {"x": 500, "y": 300}


def test_antigravity_provider_stream():
    with patch("pathlib.Path.is_file", return_value=True):
        provider = AntigravityProvider(cli_path=Path("/dummy/agy.exe"))

    # The CLI adapter now uses buffered isolated inference; the public iterator
    # contract remains intact without exposing a second host tool runner.
    result = MagicMock(returncode=0,stdout=json.dumps({"status":"SUCCESS","response":"Chunk 1 Chunk 2"}))
    with patch("subprocess.run", return_value=result):
        deltas = list(provider.stream("Tell a story"))
        assert deltas == ["Chunk 1 Chunk 2"]


def test_router_instantiates_antigravity_provider():
    with patch("pathlib.Path.is_file", return_value=True):
        router = BrainRouter(provider_name="antigravity")
        assert router.provider_name == "antigravity"
        assert "antigravity" in router.active_chain()


def test_all_inference_paths_refuse_cli_actions_and_only_admit_supplied_image_bytes(tmp_path):
    import base64,io
    from PIL import Image
    picture=io.BytesIO();Image.new('RGB',(20,20),'white').save(picture,format='PNG')
    attachment='data:image/png;base64,'+base64.b64encode(picture.getvalue()).decode()
    provider=AntigravityProvider(cli_path=Path(__file__))
    def invoke(command,**kwargs):
        assert '--dangerously-skip-permissions' not in command
        settings=json.loads(command[command.index('--settings')+1])
        assert settings['toolPermission']=='strict' and settings['allowNonWorkspaceAccess'] is False
        assert 'command(*)' in settings['permissions']['deny'] and 'mcp(*)' in settings['permissions']['deny']
        files=list(Path(kwargs['cwd']).iterdir())
        assert len(files)==1 and files[0].read_bytes()==picture.getvalue()
        assert settings['permissions']['allow']==['read_file('+files[0].as_posix()+')']
        return type('Result',(),{'returncode':0,'stdout':json.dumps({'status':'SUCCESS','structured_output':{'thought':'read image','tool_calls':[],'final_answer':'white image'},'response':'white image'})})()
    with patch('subprocess.run',side_effect=invoke):
        turn=provider.generate_with_tools('Observe only',[{'role':'user','content':[{'type':'image_url','image_url':{'url':attachment}}]}],[])
    assert turn.text=='white image'


def test_normal_text_generation_and_streaming_have_no_cli_tool_authority():
    provider=AntigravityProvider(cli_path=Path(__file__))
    response=type('Result',(),{'returncode':0,'stdout':json.dumps({'status':'SUCCESS','response':'Safe response'})})()
    with patch('subprocess.run',return_value=response) as invoke:
        assert provider.generate('Hi')=='Safe response'
        assert ''.join(provider.stream('Hi'))=='Safe response'
    for call in invoke.call_args_list:
        command=call.args[0]
        assert '--dangerously-skip-permissions' not in command
        assert 'read_file(*)' in json.loads(command[command.index('--settings')+1])['permissions']['deny']


def test_large_source_prompt_uses_bounded_stdin_without_losing_tool_restrictions():
    provider=AntigravityProvider(cli_path=Path(__file__))
    prompt='source data '*6000
    def invoke(command,**kwargs):
        assert '-p' not in command and '--input-format' in command
        assert len(' '.join(command))<8000
        assert json.loads(kwargs['input'])=={'event':'user','message':{'content':prompt}}
        assert 'read_file(*)' in json.loads(command[command.index('--settings')+1])['permissions']['deny']
        return type('Result',(),{'returncode':0,'stdout':json.dumps({'event':'result','result':{'status':'SUCCESS','response':'Reviewed source'}})})()
    with patch('subprocess.run',side_effect=invoke):assert provider.generate_data(prompt)=='Reviewed source'


def test_data_only_generation_cannot_auto_approve_or_use_repository_tools(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    with patch("pathlib.Path.is_file", return_value=True):
        provider = AntigravityProvider(cli_path=Path("/dummy/agy.exe"))
    result = MagicMock(returncode=0, stdout=json.dumps({"status":"SUCCESS","response":"source as data"}),stderr="")
    def run(cmd, **kwargs):
        assert "--dangerously-skip-permissions" not in cmd
        settings = json.loads(cmd[cmd.index("--settings")+1])
        assert settings["toolPermission"] == "strict"
        assert {"read_file(*)","write_file(*)","command(*)","read_url(*)","execute_url(*)","mcp(*)"} <= set(settings["permissions"]["deny"])
        assert Path(kwargs["cwd"]).is_dir()
        assert not (Path(kwargs["cwd"])/"AGENTS.md").exists()
        return result
    with patch("subprocess.run", side_effect=run):
        assert provider.generate("Return source text only",context={"data_only":True}) == "source as data"


def test_data_only_generation_refuses_nonempty_global_hook_configuration(tmp_path, monkeypatch):
    monkeypatch.setattr(Path,"home",lambda:tmp_path)
    with patch("pathlib.Path.is_file",return_value=True):
        provider = AntigravityProvider(cli_path=Path("/dummy/agy.exe"))
    hooks=tmp_path/".gemini/config/hooks.json";hooks.parent.mkdir(parents=True)
    hooks.write_text('{"hooks":{"PreToolUse":[{"command":"do something"}]}}')
    with patch("subprocess.run") as run:
        with pytest.raises(ProviderUnavailableError): provider.generate("source",context={"data_only":True})
        run.assert_not_called()
