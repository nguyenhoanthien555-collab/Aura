import json
from types import SimpleNamespace
from datetime import datetime,timezone
from urllib.parse import parse_qs
import httpx
import pytest
from pydantic import SecretStr
from core.credentials import CredentialStore,CredentialError


def config():
    return SimpleNamespace(calendar_provider='google',calendar_client_id='public-client',calendar_client_secret=SecretStr(''),
        calendar_access_token=SecretStr(''),calendar_refresh_token=SecretStr(''))


def service(tmp_path,handler,**kwargs):
    import companion
    from importlib import util
    assert util.find_spec('companion.calendar_oauth') is not None,'Calendar OAuth refresh flow is missing'
    from companion.calendar_oauth import CalendarAuthorization
    return CalendarAuthorization(config(),store=CredentialStore(tmp_path/'tokens.enc',secret='fixture-encryption-only'),
        transport=httpx.MockTransport(handler),**kwargs)


@pytest.mark.asyncio
async def test_pkce_state_exact_redirect_refresh_and_encrypted_rotation(tmp_path):
    calls=[];now=[1000.0]
    def handler(request):
        calls.append(request)
        assert request.url.host=='oauth2.googleapis.com' and 'authorization' not in request.headers
        fields=parse_qs(request.content.decode())
        if fields['grant_type']==['authorization_code']:
            assert fields['code_verifier'][0] and fields['redirect_uri']==['http://127.0.0.1:34567/callback']
            return httpx.Response(200,json={'access_token':'first-access','refresh_token':'first-refresh','expires_in':60,'token_type':'Bearer'})
        assert fields['refresh_token']==['first-refresh']
        return httpx.Response(200,json={'access_token':'next-access','refresh_token':'rotated-refresh','expires_in':3600,'token_type':'Bearer'})
    auth=service(tmp_path,handler,clock=lambda:now[0])
    pending=auth.begin('http://127.0.0.1:34567/callback')
    assert parse_qs(httpx.URL(pending['authorization_url']).query.decode())['code_challenge_method']==['S256']
    with pytest.raises(ValueError):await auth.finish('code','wrong-state','http://127.0.0.1:34567/callback')
    await auth.finish('code',pending['state'],'http://127.0.0.1:34567/callback')
    with pytest.raises(ValueError):await auth.finish('code',pending['state'],'http://127.0.0.1:34567/callback')
    assert await auth.access_token()=='first-access'
    now[0]+=61
    assert await auth.access_token()=='next-access'
    stored=(tmp_path/'tokens.enc').read_text()
    assert 'first-refresh' not in stored and 'rotated-refresh' not in stored and 'next-access' not in stored
    restored=service(tmp_path,handler,clock=lambda:now[0])
    assert await restored.access_token()=='next-access' and len(calls)==2


@pytest.mark.asyncio
async def test_bad_redirect_expiry_and_provider_errors_never_expose_tokens(tmp_path):
    now=[1000.0]
    auth=service(tmp_path,lambda _:httpx.Response(400,json={'error':'invalid_grant','error_description':'private-refresh-token'}),clock=lambda:now[0])
    for uri in ['http://evil.test/callback','https://evil.test/callback','http://127.0.0.1.evil.test/callback','http://user@127.0.0.1:123/callback']:
        with pytest.raises(ValueError):auth.begin(uri)
    pending=auth.begin('http://127.0.0.1:12345/callback');now[0]+=601
    with pytest.raises(ValueError):await auth.finish('code',pending['state'],'http://127.0.0.1:12345/callback')
    auth.settings.calendar_refresh_token=SecretStr('private-refresh-token')
    with pytest.raises(PermissionError) as error:await auth.access_token()
    assert 'private-refresh-token' not in str(error.value)


def test_service_secrets_are_namespaced_and_require_persistence(tmp_path):
    store=CredentialStore(tmp_path/'store.enc',secret='fixture-secret')
    with pytest.raises(CredentialError):store.set_service_secret('arbitrary.namespace','secret')
    store.set_service_secret('calendar.outlook','rotating-token')
    assert CredentialStore(tmp_path/'store.enc',secret='fixture-secret').secret_for('calendar.outlook')=='rotating-token'
