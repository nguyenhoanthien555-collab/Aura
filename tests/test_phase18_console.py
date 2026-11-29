import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from dotenv import dotenv_values

from server.routes.console import router as console_router
from scripts.rotate_aura_console_token import rotate, _cipher


def test_console_is_public_shell_without_embedded_secrets():
    app = FastAPI()
    app.include_router(console_router)
    with TestClient(app) as client:
        response = client.get('/console')
        assert response.status_code == 200
        html = response.text
        assert re.search(r'id="authToken"\s+value=""', html)
        assert 'innerHTML' not in html
        assert '100 tokens/sec' not in html and 'Qwen2.5-3B-Instruct' not in html
        assert 'id="interactionMode"' in html
        assert "frame-ancestors 'none'" in response.headers['content-security-policy']
        assert response.headers['cache-control'] == 'no-store'
        assert client.get('/console/assets/desktop.js').status_code == 200
        assert client.get('/console/assets/three.min.js').status_code == 200


@pytest.mark.parametrize('path', ['/.env', '/agent/desktop_session.py', '/aura_web_ui_console_backup.html',
                                  '/console/assets/.env', '/console/assets/%2e%2e%2f.env',
                                  '/web/vendor/../../.env', '/console/assets/unknown.js'])
def test_console_never_serves_repository_files(path):
    app = FastAPI()
    app.include_router(console_router)
    with TestClient(app) as client:
        assert client.get(path).status_code == 404


def test_launcher_does_not_start_repository_http_server():
    from run_web_ui import console_url
    assert console_url().endswith('/console')
    source = Path('run_web_ui.py').read_text(encoding='utf-8')
    assert 'SimpleHTTPRequestHandler' not in source and 'socketserver' not in source


def test_rotation_preserves_other_config_and_keeps_private_backup(tmp_path):
    root = tmp_path / 'project'
    root.mkdir()
    (root / '.env').write_text('AURA_SERVER_AUTH_TOKEN=old-private-token\nGEMINI_API_KEY=keep-private-key\n', encoding='utf-8')
    report = rotate(root, tmp_path / 'private-backups')
    values = dotenv_values(root / '.env')
    assert values['AURA_SERVER_AUTH_TOKEN'] != 'old-private-token'
    assert len(values['AURA_SECRET_KEY']) >= 48
    assert values['GEMINI_API_KEY'] == 'keep-private-key'
    assert (Path(report['backup_directory']) / 'env.backup').is_file()
    assert values['AURA_SERVER_AUTH_TOKEN'] not in json.dumps(report)
    assert values['AURA_SECRET_KEY'] not in json.dumps(report)


def test_rotation_reencrypts_existing_key_store_without_losing_keys(tmp_path):
    import base64
    from core.credentials import CredentialStore
    root = tmp_path / 'project'
    (root / 'data').mkdir(parents=True)
    old = 'old-token-as-store-secret'
    (root / '.env').write_text('AURA_SERVER_AUTH_TOKEN=' + old + '\n', encoding='utf-8')
    salt = b'1234567890123456'
    payload = json.dumps({'gemini': 'stored-private-api-key'}).encode()
    (root / 'data' / 'credentials.enc').write_text(json.dumps({
        'version': 1, 'salt': base64.b64encode(salt).decode(),
        'keys': _cipher(old, salt).encrypt(payload).decode()}), encoding='utf-8')
    report = rotate(root, tmp_path / 'backups')
    new_secret = dotenv_values(root / '.env')['AURA_SECRET_KEY']
    store = CredentialStore(path=root / 'data' / 'credentials.enc', secret=new_secret)
    assert report['encrypted_keys_preserved'] is True
    assert store.secret_for('gemini') == 'stored-private-api-key'


def test_rotation_refuses_undecryptable_store_before_config_mutation(tmp_path):
    root = tmp_path / 'project'
    (root / 'data').mkdir(parents=True)
    env = root / '.env'
    env.write_text('AURA_SERVER_AUTH_TOKEN=original\n', encoding='utf-8')
    (root / 'data' / 'credentials.enc').write_text('{broken', encoding='utf-8')
    original = env.read_bytes()
    with pytest.raises(Exception):
        rotate(root, tmp_path / 'backups')
    assert env.read_bytes() == original


def test_phase18_routes_are_authenticated_and_current_is_not_dynamic_id(monkeypatch):
    from server.routes import agent
    from server.config import settings
    monkeypatch.setattr(settings, 'auth_token', 'phase18-test-token')
    service = SimpleNamespace(readiness=Mock(return_value={'ready': False}),
        probe=Mock(return_value={'ok': True}), current=Mock(return_value={'run': None}),
        reconcile=Mock(return_value={'reconciliation': {'actions_replayed': 0}}))
    monkeypatch.setattr(agent, 'get_desktop_session', lambda: service)
    app = FastAPI()
    app.include_router(agent.router)
    paths = [('GET', '/api/agent/computer/readiness'), ('POST', '/api/agent/computer/probe'),
             ('GET', '/api/agent/computer/sessions/current'),
             ('POST', '/api/agent/computer/sessions/example/reconcile')]
    with TestClient(app) as client:
        for method, path in paths:
            assert client.request(method, path).status_code == 401
            assert client.request(method, path, headers={'Authorization': 'Bearer phase18-test-token'}).status_code == 200
    service.current.assert_called_once()
    service.reconcile.assert_called_once_with('example')


def test_vision_lane_settings_invalidate_only_vision_without_replacing_chat(tmp_path, monkeypatch):
    from brain.capabilities import TaskClass
    from brain.model_router import CapabilityRouter
    from core.settings_store import RuntimeSettings
    from server.settings_service import SettingsService
    chat, old_vision = Mock(), Mock()
    router = CapabilityRouter(chat=chat, lanes={'vision': old_vision})
    assert router._chat_lane() is chat and router._lane(TaskClass.VISION) is old_vision
    runtime = SimpleNamespace(config={'llm': {'task_models': {'vision': 'gemini'}}},
        engine=SimpleNamespace(conversation=SimpleNamespace(llm=router)),
        settings_store=RuntimeSettings(path=tmp_path / 'settings.json'))
    service = SettingsService(runtime)
    monkeypatch.setattr(service, 'refresh_config', lambda: None)
    monkeypatch.setattr(service, '_reapply_proactive', lambda _: None)
    result = service.apply({'llm.task_models.vision': 'gemini'})
    assert 'llm.task_models.vision' in result['applied']
    assert router._chat_lane() is chat
    assert TaskClass.VISION not in router._built
    assert router._lanes[TaskClass.VISION] == 'gemini'


@pytest.mark.parametrize('run_live', [False, True])
def test_live_harness_never_substitutes_fake_acceptance_for_failed_probe(tmp_path, monkeypatch, run_live):
    import logging
    import sys
    import scripts.verify_phase18_desktop_live as harness
    import tools.factory
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(harness, 'ROOT', tmp_path)
    monkeypatch.setenv('AURA_DATA_DIR', str(tmp_path / 'deployment'))
    monkeypatch.setenv('AURA_LOGS_DIR', str(tmp_path / 'deployment_logs'))
    monkeypatch.setattr(harness, 'load_dotenv', lambda *_: False)
    monkeypatch.setattr('core.config.load_config', lambda: {'llm': {}})
    monkeypatch.setattr('agent.desktop_connection.interactive_windows', lambda: True)
    monkeypatch.setattr(logging, 'disable', lambda *_: None)
    monkeypatch.setattr('agent.desktop_connection.DesktopConnection', lambda *_: SimpleNamespace(
        probe=lambda: {'ok': False, 'error': 'provider_unavailable', 'http_status': 503}))
    compose = Mock(side_effect=AssertionError('Failed probe must not compose an OS execution runtime'))
    monkeypatch.setattr(tools.factory, 'build_tools', compose)
    monkeypatch.setattr(sys, 'argv', ['verify_phase18_desktop_live.py'] + (['--run', '--provider', 'gemini'] if run_live else []))
    harness.main()
    report = json.loads((tmp_path / 'artifacts' / 'phase18_live_acceptance.json').read_text(encoding='utf-8'))
    assert report['status'] == ('BLOCKED' if run_live else 'NOT_RUN')
    assert report['physical_acceptance'] is False and report['cases'] == []
    compose.assert_not_called()
