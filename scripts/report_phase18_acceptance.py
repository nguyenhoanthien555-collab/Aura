"""Read-only Phase 18 evidence aggregation. Missing or stale evidence fails closed."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
POSITIVE = ('application_focus', 'scratch_file', 'web_form')
FAULTS = ('cancel_during_model', 'screen_drift', 'server_crash')
CORE = ('agent/computer_use_runtime.py', 'agent/desktop_session.py', 'agent/recovery_reflex.py',
        'agent/safety_gate.py', 'brain/native_fc.py', 'brain/providers/gemini.py',
        'scripts/phase18_desktop_fixture.py')


def read_regression_log(path):
    data=path.read_bytes()
    return data.decode('utf-16' if data.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig')


def positive_ready(report):
    cases = report.get('cases', [])
    return (report.get('status') == 'POSITIVE_CASES_PASSED'
        and report.get('interactive_windows') is True and report.get('live_model', {}).get('ok') is True
        and report.get('live_model', {}).get('synthetic_image') is True
        and len(cases) == 9
        and Counter((c.get('case'), c.get('trial')) for c in cases) == Counter((name, n) for name in POSITIVE for n in (1,2,3))
        and len({c.get('run_id') for c in cases}) == 9
        and len({c.get('client_request_id') for c in cases}) == 9
        and all(isinstance(c.get('run_id'),str) and bool(c['run_id'])
            and isinstance(c.get('client_request_id'),str) and bool(c['client_request_id'])
            and c.get('success') is True and c.get('independent_postcondition') is True
            and c.get('manual_corrections') == 0 and c.get('run', {}).get('goal_verified') is True
            and c.get('run', {}).get('status') == 'completed' for c in cases))


def current_sources(report):
    hashes = report.get('runtime_source_sha256', {})
    return all((ROOT/name).is_file() and hashes.get(name) == hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in CORE)


def metrics(cases):
    def stage(c, name, field):
        return (c.get('run', {}).get('performance') or {}).get('stages', {}).get(name, {}).get(field, 0)
    return {'attempts':len(cases), 'successes':sum(c.get('success') is True for c in cases),
        'completion_rate':sum(c.get('success') is True for c in cases)/len(cases) if cases else None,
        'elapsed_seconds':round(sum(c['elapsed_seconds'] for c in cases),3),
        'median_elapsed_seconds':round(median(c['elapsed_seconds'] for c in cases),3) if cases else None,
        'actions':sum(c.get('run', {}).get('actions_count',0) for c in cases),
        'model_calls':sum(stage(c,'model','count') for c in cases),
        'model_seconds':round(sum(stage(c,'model','total_ms') for c in cases)/1000,3),
        'approval_requests':sum(len(c.get('approvals',[])) for c in cases),
        'confirmation_seconds':round(sum(stage(c,'confirmation_wait','total_ms') for c in cases)/1000,3),
        'manual_corrections':sum(c.get('manual_corrections',0) for c in cases)}


def comparison(before, after):
    conditions = after.get('conditions')
    identical = bool(before) and bool(conditions) and all(
        b.get('provider') == after.get('provider') and b.get('model') == after.get('model')
        and b.get('conditions') == conditions and b.get('completion_policy') == 'model'
        and b.get('acceptance_data_directory') == after.get('acceptance_data_directory')
        and b.get('preparation',{}).get('existing_tool_consents') == after.get('preparation',{}).get('existing_tool_consents')
        and all(bool(b.get('runtime_source_sha256',{}).get(n))
            and b['runtime_source_sha256'][n] == after.get('runtime_source_sha256',{}).get(n) for n in CORE)
        for b in before)
    before_cases = [c for b in before for c in b.get('cases',[])]
    coverage = set(c.get('case') for c in before_cases) == set(POSITIVE)
    ready = identical and coverage and after.get('completion_policy') == 'postcondition'
    return {'status':'MEASURED' if ready else 'BLOCKED', 'same_conditions':identical,
        'scope':'Host postcondition completion versus waiting for model completion; common final provider, prompt and safety envelope.',
        'before':metrics(before_cases), 'after':metrics(after.get('cases',[])),
        'by_case':{name:{'before':metrics([c for c in before_cases if c['case']==name]),
                         'after':metrics([c for c in after.get('cases',[]) if c['case']==name])} for name in POSITIVE},
        'limitations':['Small sequential sample; network/model latency and differing model choices remain variable.',
                      'No Sol parity or general speedup is established; all baseline failures remain counted.']}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--positive', type=Path, required=True)
    p.add_argument('--faults', type=Path, required=True)
    p.add_argument('--before', type=Path, nargs='+', required=True)
    p.add_argument('--regression-log', type=Path, required=True)
    p.add_argument('--output', type=Path, default=ROOT/'artifacts/phase18_windows_acceptance.json')
    args=p.parse_args()
    read=lambda path:json.loads(path.read_text(encoding='utf-8-sig'))
    positive, faults=read(args.positive),read(args.faults)
    paired=comparison([read(path) for path in args.before],positive)
    fault_cases=faults.get('cases',[])
    faults_ok=(faults.get('status')=='FAULT_CASES_PASSED' and faults.get('probe',{}).get('ok') is True
        and Counter(c.get('case') for c in fault_cases)==Counter(FAULTS)
        and all(c.get('success') is True for c in fault_cases))
    log=read_regression_log(args.regression_log)
    regression=re.search(r'(\d+) passed in ([\d.]+)s',log)
    regression_ok=bool(regression) and not re.search(r'\d+ (failed|error|skipped|xfailed)',log)
    browsers=[]
    for stem in ('legacy_1280','stages_1280','stages_390'):
        path=ROOT/'artifacts'/('phase18_performance_browser_'+stem+'.json')
        item=read(path)
        browsers.append({'path':str(path),'ok':item.get('ok') is True,'passed':item.get('passed')})
    gates={'positive_9':positive_ready(positive),'faults_3':faults_ok,
        'fault_identity':faults.get('provider')==positive.get('provider') and faults.get('model')==positive.get('model'),
        'positive_current_sources':current_sources(positive),'fault_current_sources':current_sources(faults),
        'paired_measurement':paired['status']=='MEASURED','regression':regression_ok,
        'browser':all(item['ok'] for item in browsers)}
    complete=all(gates.values())
    report={'status':'PHASE18_PASSED' if complete else 'BLOCKED','phase_complete':complete,
        'physical_acceptance':all(gates[k] for k in ('positive_9','faults_3','fault_identity','positive_current_sources','fault_current_sources')),
        'recorded_at':datetime.now(timezone.utc).isoformat(),'gates':gates,
        'provider':positive.get('provider'),'model':positive.get('model'),'conditions':positive.get('conditions'),
        'positive_evidence':str(args.positive.resolve()),'fault_evidence':str(args.faults.resolve()),
        'before_evidence':[str(path.resolve()) for path in args.before],'positive_measurement':metrics(positive.get('cases',[])),
        'comparison':paired,'regression':{'path':str(args.regression_log.resolve()),
            'passed':int(regression[1]) if regression else None,'seconds':float(regression[2]) if regression else None},
        'browsers':browsers,'runtime_source_sha256':positive.get('runtime_source_sha256'),
        'scope':'One interactive Windows session, primary monitor, scratch apps/data; no overnight integration or production configuration changes.'}
    args.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'status':report['status'],'gates':gates,'output':str(args.output)}))
    return 0 if complete else 1


if __name__=='__main__':
    raise SystemExit(main())
