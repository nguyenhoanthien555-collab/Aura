"""QA cleanup must not follow a serial that has been reused by another AVD."""
import importlib.util
from pathlib import Path
from unittest.mock import Mock
import pytest


def helper(monkeypatch,tmp_path):
    monkeypatch.setenv('LOCALAPPDATA',str(tmp_path))
    path=Path(__file__).resolve().parents[1]/'scripts/verify_notification_remoteinput.py'
    spec=importlib.util.spec_from_file_location('notification_qa_ownership',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    guard=getattr(module,'require_owned_emulator',None)
    assert callable(guard),'QA mutations need a fresh AVD identity check, not a cached serial'
    return guard


def test_serial_reuse_refuses_cleanup_before_any_mutation(monkeypatch,tmp_path):
    guard=helper(monkeypatch,tmp_path);call=Mock(return_value='another-avd\nOK\n')
    with pytest.raises(RuntimeError,match='identity changed'):
        guard(call,'adb.exe','emulator-5580','aura-masterplan-smoke-20261102')
    assert call.call_args.args[0][-3:]==['emu','avd','name']
    assert len(call.call_args_list)==1


def test_same_owned_avd_allows_the_next_scoped_operation(monkeypatch,tmp_path):
    guard=helper(monkeypatch,tmp_path);call=Mock(return_value='aura-masterplan-smoke-20261102\nOK\n')
    guard(call,'adb.exe','emulator-5580','aura-masterplan-smoke-20261102')
