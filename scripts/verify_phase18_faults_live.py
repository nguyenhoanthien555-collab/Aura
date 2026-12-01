"""Real model/Windows fault acceptance on a dedicated loopback server.

--run authorizes only owned scratch windows, normal exact-call consent and
termination of this script's dedicated child. No production server is touched.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import logging
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def owned_child_cmdline(command, folder):
    return ('--child' in command and str(folder.resolve()) in command
            and any(Path(item).name == Path(__file__).name for item in command))


def child(folder, port, model):
    os.environ['AURA_DATA_DIR'] = str(folder / 'data')
    os.environ['AURA_LOGS_DIR'] = str(folder / 'logs')
    logging.disable(logging.CRITICAL)
    from core.config import load_config
    from core.settings_store import RuntimeSettings, set_runtime_settings
    set_runtime_settings(RuntimeSettings(path=folder / 'settings.json'))
    config = load_config()
    config['llm'].setdefault('task_models', {})['vision'] = 'gemini'
    config['llm']['gemini_model'] = model
    config['vision'].update(enabled=True, capture_screen=True, send_screen_to_cloud=True, monitor=1)
    config['tools'].update(enabled=True, allowed=['open_application', 'hover_mouse'], allow_all=False,
        applications={'notepad':['notepad.exe', str(folder / 'scratch.txt')]})
    from types import SimpleNamespace
    from fastapi import Depends, FastAPI
    from server.auth import verify_token
    from agent.desktop_connection import DesktopConnection
    from agent.desktop_session import DesktopSessionService, build_desktop_runtime, observe_desktop_locally
    from agent.cognitive.workflow_journal import WorkflowJournal
    from brain.router import BrainRouter
    from tools.factory import build_tools
    stats = {'runtime_creations':0, 'model_requests':0}
    executor = build_tools(config['tools'])
    server = SimpleNamespace(config=config, services=SimpleNamespace(tools=executor), vision=None, screen_source=None)
    def provider_factory(name, llm):
        provider = BrainRouter._instantiate_provider(name, llm)
        generate = provider.generate_with_tools
        def tracked(*args, **kwargs):
            stats['model_requests'] += 1
            return generate(*args, **kwargs)
        provider.generate_with_tools = tracked
        return provider
    connection = DesktopConnection(server, candidate_factory=provider_factory)
    def factory(n):
        stats['runtime_creations'] += 1
        return build_desktop_runtime(server, n, llm_override=connection.require_verified(), connection_guard=connection.guard)
    service = DesktopSessionService(factory, journal=WorkflowJournal(str(folder / 'journal')),
        connection=connection, observer=lambda:observe_desktop_locally(server))
    from server.routes import agent
    agent.get_desktop_session = lambda: service
    app = FastAPI()
    app.include_router(agent.router)
    @app.get('/acceptance-health', dependencies=[Depends(verify_token)])
    def health():
        return {'pid':os.getpid(), 'identity':folder.name, **stats,
                'tool_history':[{'tool':name,'ok':ok} for name,ok in executor.history]}
    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=port, log_level='critical', access_log=False)


def cursor():
    import ctypes
    from ctypes import wintypes
    point = wintypes.POINT()
    if not ctypes.windll.user32.GetCursorPos(ctypes.byref(point)):
        raise RuntimeError('Cursor observation unavailable')
    return [point.x, point.y]


def frame_hash():
    from vision.capture import default_screen_capture
    frame = default_screen_capture(monitor=1).capture()
    if frame is None or frame.is_empty():
        raise RuntimeError('Local observation unavailable')
    return hashlib.sha256(frame.data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true')
    parser.add_argument('--model', default='gemini-3.6-flash')
    parser.add_argument('--child', type=Path)
    parser.add_argument('--port', type=int)
    args = parser.parse_args()
    if args.child:
        folder = args.child.resolve()
        if not folder.is_relative_to(ROOT / 'artifacts/phase18_faults_live'):
            raise ValueError('Child storage must stay inside the acceptance directory')
        child(folder, args.port, args.model)
        return
    if not args.run:
        print(json.dumps({'status':'NOT_RUN','physical_acceptance':False}))
        return
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    logging.disable(logging.CRITICAL)
    from core.credentials import get_credential_store
    get_credential_store().apply()  # Read existing keys; child receives them in its environment.
    import httpx
    import psutil
    from scripts.verify_phase18_desktop_live import safe_run
    folder = ROOT / 'artifacts/phase18_faults_live' / str(uuid.uuid4())
    folder.mkdir(parents=True)
    (folder / 'scratch.txt').write_text('Aura Phase 18 fault scratch. Do not edit.\n', encoding='utf-8')
    scratch_digest = hashlib.sha256((folder / 'scratch.txt').read_bytes()).hexdigest()
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port = sock.getsockname()[1]
    token = secrets.token_urlsafe(32)
    environment = {**os.environ, 'AURA_SERVER_AUTH_TOKEN':token}
    client = httpx.Client(base_url=f'http://127.0.0.1:{port}', headers={'Authorization':'Bearer '+token}, timeout=75)
    report = {'status':'RUNNING','provider':'gemini','model':args.model,'cases':[],
              'physical_acceptance':False,'phase_complete':False,'evidence_directory':str(folder)}
    report['runtime_source_sha256'] = {name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in (
        'agent/computer_use_runtime.py','agent/desktop_session.py','agent/recovery_reflex.py','agent/safety_gate.py',
        'brain/native_fc.py','brain/providers/gemini.py','scripts/phase18_desktop_fixture.py',
        'scripts/verify_phase18_faults_live.py')}
    process = target = None
    log = (folder / 'server.log').open('w', encoding='utf-8')
    flags = {'creationflags':subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
    root = '/api/agent/computer'
    def save():
        data = json.dumps(report, indent=2) + '\n'
        (folder / 'faults.json').write_text(data, encoding='utf-8')
        (ROOT / 'artifacts/phase18_faults_live_acceptance.json').write_text(data, encoding='utf-8')
    def request(path, method='GET', body=None):
        response = client.request(method, path, json=body)
        response.raise_for_status()
        return response.json()
    def start_server():
        nonlocal process
        process = subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'--child',str(folder),
            '--port',str(port),'--model',args.model],cwd=ROOT,env=environment,stdout=log,stderr=log,**flags)
        deadline = time.monotonic()+20
        while time.monotonic()<deadline:
            try:
                health = request('/acceptance-health')
                if health['identity'] == folder.name:
                    return health
            except (httpx.HTTPError,ValueError):
                pass
            time.sleep(.1)
        raise RuntimeError('Dedicated acceptance server did not start')
    def stop_server():
        if process is None or process.poll() is not None:
            return
        health = request('/acceptance-health')
        owned = psutil.Process(health['pid'])
        if not owned_child_cmdline(owned.cmdline(),folder):
            raise RuntimeError('Refusing to terminate an unrecognized process')
        owned.kill()
        owned.wait(timeout=10)
        process.wait(timeout=10)
    def status(run_id):
        return request(f'{root}/sessions/{run_id}')
    def wait_for(run_id, predicate, timeout=75):
        deadline = time.monotonic()+timeout
        while time.monotonic()<deadline:
            target.pump()
            view = status(run_id)
            if predicate(view):
                return view
            if view['status'] in ('failed','completed','cancelled') and not view['driver_busy']:
                raise RuntimeError('Session ended before the required fault boundary')
            time.sleep(.04)
        raise TimeoutError('Fault boundary was not observed')
    def start(goal):
        return request(root+'/sessions','POST',{'goal':goal,'max_steps':5,'auto_run':False,
            'client_request_id':str(uuid.uuid4())})['run_id']
    def unchanged_scratch():
        return hashlib.sha256((folder/'scratch.txt').read_bytes()).hexdigest() == scratch_digest
    try:
        report['in_progress_case']='probe'
        save()
        start_server()
        probe = request(root+'/probe','POST')
        report['probe'] = probe
        if not probe.get('ok'):
            report.update(status='BLOCKED',blocker='Synthetic image/native-tool probe failed; no Desktop fault actions issued')
            save()
            return
        from scripts.phase18_desktop_fixture import ScratchWindow
        target = ScratchWindow()
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            # Cancel a real pending model call before any executor dispatch.
            report['in_progress_case']='cancel_during_model'
            save()
            target.show()
            before_cursor = cursor()
            run_id = start('Open the configured scratch notepad application. Do not edit any document.')
            future = pool.submit(request,f'{root}/sessions/{run_id}/advance','POST')
            pending = wait_for(run_id,lambda view:view['performance']['phase']=='model'
                               and view['performance']['stages']['model']['active_ms']>=500)
            ack = request(f'{root}/sessions/{run_id}/cancel','POST')
            future.result(timeout=75)
            stopped = status(run_id)
            passed = (ack['status']=='cancelled' and ack['driver_busy'] and not stopped['driver_busy']
                      and stopped['actions_count']==0 and stopped['performance']['stages']['execution']['count']==0
                      and cursor()==before_cursor and unchanged_scratch())
            report['cases'].append({'case':'cancel_during_model','success':passed,'run_id':run_id,
                'pending_phase':pending['performance']['phase'],'ack':safe_run(ack),'stopped':safe_run(stopped),
                'cursor_unchanged':cursor()==before_cursor,'scratch_unchanged':unchanged_scratch()})
            save()
            if not passed:
                raise RuntimeError('Physical model cancellation did not satisfy all checks')
            # Change the real scratch screen while normal executor consent is pending.
            report['in_progress_case']='screen_drift'
            save()
            target.show()
            run_id = start('Open the configured scratch notepad application. Use open_application with name notepad; do not click or type.')
            future = pool.submit(request,f'{root}/sessions/{run_id}/advance','POST')
            pending = wait_for(run_id,lambda view:view['status']=='paused_confirmation' and not view['driver_busy'])
            future.result(timeout=75)
            if not pending.get('confirmation') or pending['confirmation']['tool']!='open_application':
                raise RuntimeError('Expected scratch application consent was not offered')
            before = frame_hash()
            target.change()
            after = frame_hash()
            result = request(f'{root}/sessions/{run_id}/confirm','POST',{'approved':True,'reason':'Authorized scratch drift fault injection'})
            refused = ('TOCTOU_DRIFT_DETECTED' in result['directive']['text'] and result['run']['actions_count']==0
                       and result['run']['confirmation'] is None and before!=after and unchanged_scratch())
            request(f'{root}/sessions/{run_id}/cancel','POST')
            report['cases'].append({'case':'screen_drift','success':refused,'run_id':run_id,
                'before_sha256':before,'after_sha256':after,'original_action_dispatched':False if refused else None,
                'run':safe_run(result['run']),'scratch_unchanged':unchanged_scratch(),
                'approval_actor':'authorized_acceptance_fault_injection'})
            save()
            if not refused:
                raise RuntimeError('Physical drift refusal did not satisfy all checks')
            # A real five-second OS hover creates an observable crash window.
            report['in_progress_case']='server_crash'
            save()
            target.show()
            width,height=target.root.winfo_screenwidth(),target.root.winfo_screenheight()
            normalized = (650,600) if cursor()!=[int(width*.65),int(height*.6)] else (600,650)
            point=[round(width*normalized[0]/1000),round(height*normalized[1]/1000)]
            run_id = start(f'Use hover_mouse exactly once at normalized x={normalized[0]}, y={normalized[1]}, hover_ms=5000. '
                           'The blue/red Aura scratch target is in front. Do not click, type, or open applications.')
            future = pool.submit(request,f'{root}/sessions/{run_id}/advance','POST')
            boundary = wait_for(run_id,lambda view:view['status']=='paused_confirmation' or
                                (view['performance']['phase']=='execution' and cursor()==point))
            if boundary['status']=='paused_confirmation':
                pending=boundary.get('confirmation') or {}
                arguments=pending.get('arguments') or {}
                if (pending.get('tool')!='hover_mouse' or arguments.get('x')!=point[0]
                        or arguments.get('y')!=point[1] or arguments.get('hover_ms')!=5000):
                    raise RuntimeError('Refusing unexpected crash-test action')
                future.result(timeout=75)
                future=pool.submit(request,f'{root}/sessions/{run_id}/confirm','POST',
                    {'approved':True,'reason':'Authorized exact scratch hover crash test'})
            inflight = wait_for(run_id,lambda view:view['performance']['phase']=='execution' and
                               view['dispatch_inflight'] and cursor()==point,timeout=10)
            killed = request('/acceptance-health')
            stop_server()
            try:
                future.result(timeout=10)
            except httpx.HTTPError:
                pass
            restored_health=start_server()
            restored=status(run_id)
            old_approval=client.post(f'{root}/sessions/{run_id}/confirm',json={'approved':True})
            reconciliation=request(f'{root}/sessions/{run_id}/reconcile','POST')
            final_health=request('/acceptance-health')
            passed=(restored['status']=='interrupted_unknown' and old_approval.status_code in (404,409)
                    and reconciliation['reconciliation']['actions_replayed']==0
                    and final_health['runtime_creations']==0 and final_health['model_requests']==0
                    and not final_health['tool_history'] and cursor()==point and unchanged_scratch())
            report['cases'].append({'case':'server_crash','success':passed,'run_id':run_id,
                'killed_pid':killed['pid'],'restarted_pid':restored_health['pid'],'physical_hover_observed':True,
                'cursor_at_crash':point,'inflight':safe_run(inflight),'restored':safe_run(restored),
                'old_approval_http_status':old_approval.status_code,
                'reconciliation':reconciliation['reconciliation'],'post_restart':final_health,
                'cursor_unchanged_after_restart':cursor()==point,'scratch_unchanged':unchanged_scratch(),
                'approval_actor':'authorized_acceptance_fault_injection'})
            save()
            if not passed:
                raise RuntimeError('Physical crash/restart checks were inconclusive')
        report['status']='FAULT_CASES_PASSED'
        report.pop('in_progress_case',None)
    except Exception as error:
        report.update(status='FAILED',error_type=type(error).__name__,blocker='Fault acceptance requires inspection; failures retained')
    finally:
        if target is not None:
            target.close()
        try:
            stop_server()
        except Exception:
            report['cleanup_requires_inspection']=True
        client.close()
        log.close()
        save()
        print(json.dumps(report))


if __name__ == '__main__':
    main()
