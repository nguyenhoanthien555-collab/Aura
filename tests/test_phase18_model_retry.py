"""Inference retries never replay an OS action or reuse the failed request's frame."""
import base64
import io
import json
import threading
from urllib.error import HTTPError

from PIL import Image

from tests.test_desktop_session import setup, start, click_turn
from vision.capture import Frame


def unavailable():
    return HTTPError('https://private.invalid?key=secret',503,'secret',{},None)


def test_retry_observes_new_pixels_before_one_dispatch(setup):
    calls=[]
    def model(_system,messages,_tools):
        calls.append(messages)
        if len(calls)==1:
            setup.capture.capture.return_value=Frame(100,60,b'\xff'*18000,'rgb')
            raise unavailable()
        images=[p['image_url']['url'] for m in messages if isinstance(m.get('content'),list)
                for p in m['content'] if p.get('type')=='image_url']
        assert len(images)==1
        assert Image.open(io.BytesIO(base64.b64decode(images[0].split(',')[1]))).getpixel((50,30))==(255,255,255)
        return click_turn()
    setup.model.generate_with_tools.side_effect=model
    view=setup.service.advance(start(setup))['run']
    assert view['status']=='running' and setup.click.calls==[(50,30)]
    assert view['model_retries']==1 and view['model_error'] is None
    assert len(view['model_failures'])==1 and 'secret' not in json.dumps(view['model_failures'])
    assert view['performance']['stages']['model']['count']==2
    assert view['performance']['stages']['capture']['count']==4


def test_retry_budget_is_global_and_does_not_repeat_a_completed_action(setup):
    run_id=start(setup)
    setup.service.advance(run_id)
    setup.model.generate_with_tools.side_effect=unavailable()
    view=setup.service.advance(run_id)['run']
    assert view['status']=='failed' and view['model_retries']==2
    assert len(view['model_failures'])==3 and setup.click.calls==[(50,30)]
    assert setup.model.generate_with_tools.call_count==4


def test_authentication_failure_is_never_retried(setup):
    setup.model.generate_with_tools.side_effect=HTTPError('private',401,'secret',{},None)
    view=setup.service.advance(start(setup))['run']
    assert view['status']=='failed' and view['model_retries']==0
    assert setup.model.generate_with_tools.call_count==1 and not setup.click.calls


def test_cancel_wakes_model_backoff_and_prevents_next_request(setup):
    entered=threading.Event()
    original=setup.service._factory
    def factory(n):
        runtime=original(n)
        runtime.model_retry_backoff=30
        return runtime
    setup.service._factory=factory
    def fail(*_):
        entered.set()
        raise unavailable()
    setup.model.generate_with_tools.side_effect=fail
    run_id=setup.service.start('Scratch task',auto_run=True)['run_id']
    assert entered.wait(3)
    setup.service.cancel(run_id)
    setup.service._worker.join(1)
    assert not setup.service._worker.is_alive()
    assert setup.model.generate_with_tools.call_count==1 and not setup.click.calls


def test_retry_permission_is_rechecked_before_another_image_request(setup):
    def fail(*_):
        setup.server.config['vision']['send_screen_to_cloud']=False
        raise unavailable()
    setup.model.generate_with_tools.side_effect=fail
    view=setup.service.advance(start(setup))['run']
    assert view['status']=='failed' and setup.model.generate_with_tools.call_count==1
    assert not setup.click.calls
