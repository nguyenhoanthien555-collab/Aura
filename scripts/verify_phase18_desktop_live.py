"""Real Windows/model acceptance, with explicit prerequisites and no fake fallback.

Default is read-only preflight. --run authorizes scratch-window GUI tasks and
cloud screen submission for this acceptance process only. No production config
or arbitrary shell command is changed. A failed probe blocks all physical tests.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import hashlib
import logging
import os
from pathlib import Path
import secrets
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv
ROOT = Path(__file__).resolve().parents[1]


def acceptance_data_path(value, folder):
    """Reuse only an existing isolated acceptance consent store, never deployment data."""
    if not value:
        return folder / 'data'
    target = Path(value).resolve()
    root = (ROOT / 'artifacts/phase18_live').resolve()
    if not target.is_relative_to(root) or target.name != 'data' or not target.is_dir():
        raise ValueError('Acceptance data must be an existing phase18_live trial data directory')
    return target


def safe_run(view):
    """The default exported report contains only operational metadata and numbers."""
    return {key: view.get(key) for key in ('run_id', 'status', 'stop_reason', 'rounds',
        'actions_count', 'goal_verified', 'outcome', 'provider', 'model', 'driver_busy',
        'dispatch_inflight', 'dispatch_uncertain', 'performance', 'model_error', 'model_failures', 'model_retries')}


def form_received(submitted, marker):
    return any(parse_qs(entry).get('marker') == [marker] for entry in submitted)


def summarize(report):
    cases = report['cases']
    report['measurement'] = {'attempted': len(cases), 'required_positive_trials': 9,
        'successes': sum(case['success'] for case in cases),
        'completion_rate': sum(case['success'] for case in cases) / len(cases) if cases else None,
        'elapsed_seconds': round(sum(case['elapsed_seconds'] for case in cases), 3),
        'actions': sum(case['run'].get('actions_count') or 0 for case in cases),
        'approval_requests': sum(len(case['approvals']) for case in cases),
        'manual_corrections': 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--run', action='store_true')
    mode.add_argument('--probe-only', action='store_true', help='Synthetic image/native tools only; never captures desktop')
    parser.add_argument('--interactive-confirmations', action='store_true', help='Ask the operator for each normal pending approval')
    parser.add_argument('--provider', default='')
    parser.add_argument('--model', default='')
    parser.add_argument('--case', choices=['all','application_focus','scratch_file','web_form'], default='all')
    parser.add_argument('--acceptance-data', default='', help='Reuse normal tool consents from an existing isolated phase18_live data directory')
    parser.add_argument('--debug-local', action='store_true', help='Print scratch action arguments locally for diagnosis; never included in exported reports')
    parser.add_argument('--completion-policy', choices=['postcondition','model'], default='postcondition',
                        help='Paired loop measurement: verify after each action or wait for model completion; both require independent evidence')
    args = parser.parse_args()
    load_dotenv(ROOT / '.env')
    logging.disable(logging.CRITICAL)  # Provider bodies must never enter acceptance evidence.
    folder = ROOT / 'artifacts/phase18_live' / str(uuid.uuid4())
    folder.mkdir(parents=True)
    deployment_data = Path(os.environ.get('AURA_DATA_DIR') or ROOT / 'data').resolve()
    # Set paths BEFORE importing Aura. Consent, dynamic tool provenance and logs
    # belong to the scratch process; deployment settings/keys are only read.
    try:
        acceptance_data = acceptance_data_path(args.acceptance_data, folder)
    except ValueError as error:
        parser.error(str(error))
    os.environ['AURA_DATA_DIR'] = str(acceptance_data)
    os.environ['AURA_LOGS_DIR'] = str(folder / 'logs')
    from core.credentials import CredentialStore
    from core.settings_store import RuntimeSettings, set_runtime_settings
    from core.config import load_config
    from agent.desktop_connection import DesktopConnection, interactive_windows
    from agent.desktop_session import DESKTOP_TOOLS, DesktopSessionService, build_desktop_runtime, observe_desktop_locally
    from agent.cognitive.workflow_journal import WorkflowJournal
    CredentialStore(path=deployment_data / 'credentials.enc').apply()
    set_runtime_settings(RuntimeSettings(path=deployment_data / 'settings.json'))
    config = deepcopy(load_config())
    provider = args.provider or (config.get('llm', {}).get('task_models') or {}).get('vision', '')
    config.setdefault('llm', {}).setdefault('task_models', {})['vision'] = provider
    if args.model:
        config['llm'][f'{provider}_model'] = args.model
    report = {'status': 'NOT_RUN', 'provider': provider, 'interactive_windows': interactive_windows(),
              'recorded_at': datetime.now(timezone.utc).isoformat(), 'model': config['llm'].get(f'{provider}_model', ''),
              'case_selection': args.case,
              'completion_policy': args.completion_policy,
              'conditions': {'temperature':config['llm'].get('temperature'),
                  'max_output_tokens':config['llm'].get('max_output_tokens'),
                  'thinking_level':config['llm'].get('thinking_level'), 'max_steps':25,
                  'trial_timeout_seconds':300, 'monitor':1, 'single_action_turns':True},
              'acceptance_data_directory': str(acceptance_data.resolve()),
              'live_model': None, 'cases': [], 'physical_acceptance': False, 'phase_complete': False,
              'fault_cases': {name: 'NOT_RUN' for name in ('cancel_during_model', 'screen_drift', 'server_crash')},
              'comparison': {'status': 'BLOCKED', 'reason': 'Paired live runs under identical conditions are required'},
              'evidence_directory': str(folder.resolve())}
    report['runtime_source_sha256'] = {name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in (
        'agent/computer_use_runtime.py','agent/desktop_session.py','agent/recovery_reflex.py',
        'brain/native_fc.py','brain/providers/gemini.py','agent/safety_gate.py',
        'scripts/phase18_desktop_fixture.py','scripts/verify_phase18_desktop_live.py') if (ROOT/name).is_file()}
    def save():
        summarize(report)
        (folder / 'acceptance.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        (ROOT / 'artifacts/phase18_live_acceptance.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    if not args.run and not args.probe_only:
        report['blocker'] = 'Use --run with an explicitly selected API provider to perform live acceptance'
        save()
        print(json.dumps(report))
        return
    if not provider or (args.run and not interactive_windows()):
        report.update(status='BLOCKED', blocker='An API vision provider and interactive Windows desktop are required')
        save()
        print(json.dumps(report))
        return
    # No service composition (which may initialize plugins) until the pure API probe succeeds.
    from types import SimpleNamespace
    connection = DesktopConnection(SimpleNamespace(config=config))
    try:
        probe = connection.probe()
    except Exception:
        probe = {'ok': False, 'error': 'provider_not_configured'}
    report['live_model'] = probe
    report['model'] = probe.get('model', report['model'])
    if not probe.get('ok'):
        report.update(status='BLOCKED', blocker='Live image/native-tool model probe failed; no OS actions were issued')
        save()
        print(json.dumps(report))
        return
    if args.probe_only:
        report.update(status='PROBE_PASSED', blocker='Windows positive and fault acceptance have not run')
        save()
        print(json.dumps(report))
        return
    report['status'] = 'RUNNING'
    # Isolated acceptance configuration, using the normal service/executor factories.
    config.setdefault('vision', {}).update(enabled=True, capture_screen=True, send_screen_to_cloud=True, monitor=1)
    config.setdefault('avatar', {})['enabled'] = False
    config.setdefault('proactive', {})['enabled'] = False
    config.setdefault('server', {}).setdefault('screen', {})['enabled'] = False
    tools = config.setdefault('tools', {})
    tools.update(enabled=True, allowed=sorted(DESKTOP_TOOLS), allow_all=False)
    # Existing executor approval remains per-call and only these configured GUI tools are offered.
    scratch_prefix = 'AURA18-' + folder.name[:8]
    seed = folder / (scratch_prefix + '-seed.txt')
    seed.write_text('Aura Phase 18 scratch seed. Do not edit this document.\n', encoding='utf-8')
    tools['applications'] = {'notepad': ['notepad.exe', str(seed)]}
    report['preparation'] = {'notepad_seed_file': seed.name, 'manual_corrections': 0}
    from server.tool_consent import get_consent_store
    report['preparation']['existing_tool_consents'] = sorted(set(get_consent_store().list_approved()) & DESKTOP_TOOLS)
    from tools.factory import build_tools
    try:
        executor = build_tools(tools)  # Normal ToolExecutor/policy/consent; no blanket approval callback.
    except Exception as error:
        report.update(status='BLOCKED', blocker='Scratch executor setup failed; no OS actions were issued',
                      error_type=type(error).__name__)
        save()
        print(json.dumps(report))
        return
    server = SimpleNamespace(config=config, services=SimpleNamespace(tools=executor),
                             vision=None, screen_source=None)
    connection.server = server
    if args.debug_local:
        execute = executor.execute
        def trace_execute(name, arguments, **kwargs):
            result = execute(name, arguments, **kwargs)
            print('SCRATCH_DEBUG ' + json.dumps({'tool':name, 'arguments':arguments,
                'ok':result.ok, 'error':result.error}, ensure_ascii=True), flush=True)
            return result
        executor.execute = trace_execute
    submitted = []
    class FormHandler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass
        def do_GET(self):
            page = f'<html><head><title>{scratch_prefix} Form</title></head><body><h1>Aura Phase 18 acceptance</h1><form method="post"><label>Marker <input name="marker"></label><button>Submit</button></form></body></html>'.encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(page)))
            self.end_headers()
            self.wfile.write(page)
        def do_POST(self):
            length = int(self.headers.get('Content-Length', 0))
            if not 0 < length <= 2048:
                self.send_error(400)
                return
            submitted.append(self.rfile.read(length).decode())
            page = f'<html><head><title>{scratch_prefix} Submitted</title></head><body>Submitted</body></html>'.encode()
            self.send_response(200)
            self.send_header('Content-Length', str(len(page)))
            self.end_headers()
            self.wfile.write(page)
    try:
        httpd = ThreadingHTTPServer(('127.0.0.1', 0), FormHandler)
    except OSError:
        report.update(status='BLOCKED', blocker='Scratch loopback server is unavailable; no OS actions were issued')
        save()
        print(json.dumps(report))
        return
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    from tools.builtins.desktop import default_window_source
    source = default_window_source()
    def admit_scratch(tool, arguments):
        if tool == 'open_url':
            url = urlsplit(arguments.get('url', ''))
            if url.scheme != 'http' or url.hostname != '127.0.0.1' or url.port != httpd.server_port:
                raise PermissionError('Acceptance URL must stay on its scratch loopback server')
        if tool in {'click_mouse','move_mouse','drag_mouse','scroll_mouse','hover_mouse','type_text','press_keys'}:
            import ctypes
            from ctypes import wintypes
            import psutil
            front = next((window for window in source.windows() if window.foreground),None) if source else None
            title = front.title.casefold() if front else ''
            owner_title = ''
            if front:
                user32 = ctypes.windll.user32
                user32.GetAncestor.argtypes = [wintypes.HWND,wintypes.UINT]
                user32.GetAncestor.restype = wintypes.HWND
                owner = user32.GetAncestor(front.handle,3)
                name = ctypes.create_unicode_buffer(512)
                user32.GetWindowTextW(owner,name,len(name))
                owner_title = name.value.casefold()
            is_notepad = (front is not None and psutil.Process(front.pid).name().casefold() == 'notepad.exe'
                          and any(label in title+' '+owner_title for label in ('aura18-', 'untitled', 'không tiêu đề')))
            if not is_notepad and scratch_prefix.casefold() not in title:
                raise PermissionError('Acceptance input cannot leave its scratch Notepad/form windows')
            if tool not in {'type_text','press_keys'} and front:
                rect = wintypes.RECT()
                if not user32.GetWindowRect(front.handle,ctypes.byref(rect)):
                    raise PermissionError('Scratch window bounds are unavailable')
                if 'x' in arguments and 'y' in arguments:
                    if not rect.left <= arguments['x'] < rect.right or not rect.top <= arguments['y'] < rect.bottom:
                        raise PermissionError('Acceptance pointer input must stay inside its foreground scratch window')
    def foreground_notepad():
        import psutil
        for window in source.windows() if source else []:
            if window.foreground:
                try:
                    return psutil.Process(window.pid).name().casefold() == 'notepad.exe'
                except (psutil.Error, OSError):
                    return False
        return False
    from scripts.phase18_desktop_fixture import ScratchWindow, dismiss_owned_save_dialogs
    try:
        scratch_window = ScratchWindow(executor=executor)
    except Exception as error:
        report.update(status='BLOCKED',blocker='Owned scratch foreground setup failed; no trial was admitted',error_type=type(error).__name__)
        httpd.shutdown()
        httpd.server_close()
        save()
        print(json.dumps(report))
        return
    report['preparation']['foreground_reset'] = 'owned scratch window before each trial'
    report['conditions']['screen_size'] = [scratch_window.root.winfo_screenwidth(), scratch_window.root.winfo_screenheight()]
    try:
        for case in (('application_focus','scratch_file','web_form') if args.case=='all' else (args.case,)):
            for trial in range(1, 4):
                report['preparation']['owned_save_dialogs_dismissed'] = report['preparation'].get('owned_save_dialogs_dismissed',0) + dismiss_owned_save_dialogs()
                scratch_window.show()
                report['preparation']['scratch_focus_clicks']=scratch_window.focus_clicks
                marker = 'AURA18-' + secrets.token_hex(5)
                path = (folder / f'{scratch_prefix}-scratch-{trial}.txt').resolve()
                if case == 'application_focus':
                    goal = 'Use open_application with name notepad to open the configured scratch document and bring its editor window into the foreground. Stop when it is visible.'
                    verify = foreground_notepad
                elif case == 'scratch_file':
                    goal = f'Open a NEW Notepad document, type exactly {marker}, and save it as {path}. Do not overwrite another file. Finish after saving.'
                    verify = lambda: path.is_file() and path.read_text(encoding='utf-8-sig') == marker
                else:
                    goal = f'Open http://127.0.0.1:{httpd.server_port}/ in the browser. Enter {marker} into the Marker field and submit the form.'
                    verify = lambda: form_received(submitted, marker)
                def runtime_factory(n):
                    runtime = build_desktop_runtime(server,n,llm_override=connection.require_verified(),
                                                    connection_guard=connection.guard)
                    runtime.verify_after_action = args.completion_policy == 'postcondition'
                    runtime.system_prompt += ('\nThis scratch session admits keyboard/pointer input only inside its scratch '
                        'Notepad or supplied loopback form windows. To enter an application from the blue scratch window, '
                        'use the offered open_application, focus_window, or open_url tool first. '
                        'For Notepad use the configured application name notepad. Do not use input shortcuts on the blue scratch window.')
                    return runtime
                service = DesktopSessionService(runtime_factory,
                    connection=connection, journal=WorkflowJournal(str(folder / 'journal')),
                    observer=lambda: observe_desktop_locally(server), completion_verifier=lambda *_: verify(),
                    dispatch_admission=admit_scratch)
                started = time.monotonic()
                approvals = []
                request_id = str(uuid.uuid4())
                report['in_progress_case'] = {'case': case, 'trial': trial, 'client_request_id': request_id}
                save()
                view = service.start(goal, auto_run=True, client_request_id=request_id)
                run_id = view['run_id']
                deadline = time.monotonic() + 300
                while time.monotonic() < deadline:
                    scratch_window.pump()
                    current = service.status(run_id)
                    if current['status'] == 'paused_confirmation' and not current['driver_busy']:
                        pending = current.get('confirmation')
                        approval = None
                        if pending:
                            approval = {'tool': pending['tool'], 'category': pending['category'],
                                        'approved': None, 'at': datetime.now(timezone.utc).isoformat()}
                            approvals.append(approval)
                        if not pending or not args.interactive_confirmations:
                            break
                        # Exact-call consent goes through the service, including TOCTOU
                        # and the existing timeout. This never edits/corrects the task.
                        print(json.dumps(pending, ensure_ascii=True), flush=True)
                        approved = input('Approve this scratch action? [y/N] ').strip().lower() == 'y'
                        approval['approved'] = approved
                        service.confirm(run_id, approved)
                    elif current['status'] not in ('running', 'paused_confirmation') and not current['driver_busy']:
                        break
                    time.sleep(.05)
                current = service.status(run_id)
                try:
                    independent = verify() is True
                except Exception:
                    independent = False
                approval_blocked = current['status'] == 'paused_confirmation' and bool(current.get('confirmation'))
                inspection_blocked = current['status'] == 'paused_confirmation' and not current.get('confirmation')
                before_stop = safe_run(current)
                if current['status'] in ('running', 'paused_confirmation'):
                    service.cancel(run_id, 'Acceptance time budget exhausted')
                    current = service.status(run_id)
                result = {'case': case, 'trial': trial, 'run_id': run_id, 'client_request_id': request_id,
                    'independent_postcondition': independent,
                    'success': independent and current['status'] == 'completed' and current['goal_verified'],
                    'elapsed_seconds': round(time.monotonic() - started, 3), 'run': safe_run(current),
                    'approvals': approvals, 'manual_corrections': 0, 'before_stop': before_stop}
                report['cases'].append(result)
                report.pop('in_progress_case', None)
                save()
                service.close()
                if not result['success']:
                    report.update(status='BLOCKED' if approval_blocked or inspection_blocked else 'FAILED',
                        blocker='Runtime paused for inspection with no action to approve' if inspection_blocked else
                        'Normal action confirmation requires an interactive operator' if approval_blocked else
                        'Live task did not meet its independent postcondition; remaining trials stopped')
                    save()
                    print(json.dumps(report))
                    return
        report.update(status='POSITIVE_CASES_PASSED' if args.case=='all' else 'SELECTED_CASE_PASSED', physical_acceptance=False,
                      blocker='Live cancellation, screen drift and server-crash acceptance still required')
        # Even nine successful tasks alone cannot falsely complete the phase.
        save()
        print(json.dumps(report))
    except Exception as error:
        report.update(status='FAILED', blocker='Acceptance driver failed; outcome requires inspection', error_type=type(error).__name__)
        save()
        print(json.dumps(report))
    finally:
        scratch_window.close()
        httpd.shutdown()
        httpd.server_close()
        if 'service' in locals():
            service.close()


if __name__ == '__main__':
    main()
