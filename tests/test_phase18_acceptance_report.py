from copy import deepcopy

import pytest

from scripts.report_phase18_acceptance import CORE, POSITIVE, comparison, positive_ready, read_regression_log


def successful_matrix():
    return {'status':'POSITIVE_CASES_PASSED','interactive_windows':True,
        'live_model':{'ok':True,'synthetic_image':True}, 'runtime_source_sha256':{name:'test-hash' for name in CORE},
        'cases':[{'case':name,'trial':trial,'run_id':name+str(trial),
            'client_request_id':'request-'+name+str(trial),'success':True,
            'independent_postcondition':True,'manual_corrections':0,
            'elapsed_seconds':1,'run':{'goal_verified':True,'status':'completed'}}
            for name in POSITIVE for trial in (1,2,3)]}


def test_report_requires_nine_distinct_independently_verified_trials():
    report=successful_matrix()
    assert positive_ready(report)
    for field,value in [('independent_postcondition',False),('manual_corrections',1),('success',False),('run_id',None)]:
        changed=deepcopy(report)
        changed['cases'][0][field]=value
        assert not positive_ready(changed)
    report['cases'][-1]=deepcopy(report['cases'][0])
    assert not positive_ready(report)


@pytest.mark.parametrize('change', ['model','conditions','consent','coverage'])
def test_comparison_rejects_mismatched_model_environment_consent_or_missing_task(change):
    after=successful_matrix()
    after.update(provider='gemini',model='one',conditions={'screen':[1920,1080]},
                 completion_policy='postcondition',acceptance_data_directory='scratch',
                 preparation={'existing_tool_consents':['type_text']})
    before=deepcopy(after)
    before['completion_policy']='model'
    assert comparison([before],after)['status']=='MEASURED'
    if change=='model': before['model']='other'
    elif change=='conditions': before['conditions']={'screen':[800,600]}
    elif change=='consent': before['preparation']['existing_tool_consents']=[]
    else: before['cases']=[c for c in before['cases'] if c['case']!='web_form']
    assert comparison([before],after)['status']=='BLOCKED'


def test_failed_baseline_is_counted_instead_of_filtered_from_measurement():
    after=successful_matrix()
    after.update(provider='gemini',model='one',conditions={'screen':[1920,1080]},completion_policy='postcondition')
    before=deepcopy(after)
    before['completion_policy']='model'
    before['status']='FAILED'
    before['cases'][0]['success']=False
    result=comparison([before],after)
    assert result['status']=='MEASURED'
    assert result['before']['attempts']==9 and result['before']['successes']==8


@pytest.mark.parametrize('encoding', ['utf-8-sig','utf-16'])
def test_regression_log_accepts_python_utf8_and_windows_powershell_bom(tmp_path, encoding):
    path=tmp_path/'pytest.log'
    path.write_bytes('601 passed in 150.00s\n'.encode(encoding))
    assert read_regression_log(path)=='601 passed in 150.00s\n'
