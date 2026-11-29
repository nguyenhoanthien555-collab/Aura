"""Read-only calendar OAuth with PKCE, bounded state and encrypted refresh rotation."""
import asyncio
import base64
import hashlib
import json
import secrets
import threading
import time
from urllib.parse import urlencode,urlsplit
import httpx

ENDPOINTS={
    'google':('https://accounts.google.com/o/oauth2/v2/auth','https://oauth2.googleapis.com/token','https://www.googleapis.com/auth/calendar.readonly'),
    'outlook':('https://login.microsoftonline.com/common/oauth2/v2.0/authorize','https://login.microsoftonline.com/common/oauth2/v2.0/token','offline_access https://graph.microsoft.com/Calendars.Read'),
}


def _secret(settings,name):
    value=getattr(settings,name,'')
    return value.get_secret_value() if hasattr(value,'get_secret_value') else str(value or '')


class CalendarAuthorization:
    def __init__(self,settings,*,store=None,transport=None,clock=None):
        self.settings,self.store,self.transport=settings,store,transport
        self.clock=clock or time.time
        self._pending={};self._state_lock=threading.RLock();self._token_lock=asyncio.Lock()
        self._tokens={}

    def _provider(self):
        provider=self.settings.calendar_provider
        if provider not in ENDPOINTS:raise ValueError('Calendar provider is not configured')
        return provider

    def _store(self):
        if self.store is None:
            from core.credentials import get_credential_store
            self.store=get_credential_store()
        return self.store

    @staticmethod
    def _redirect(uri):
        parsed=urlsplit(uri)
        if (parsed.scheme!='http' or parsed.hostname!='127.0.0.1' or parsed.username or parsed.password or
            not parsed.port or parsed.query or parsed.fragment or parsed.path!='/callback'):
            raise ValueError('Calendar authorization requires its exact desktop loopback callback')
        return uri

    def begin(self,redirect_uri):
        provider=self._provider();self._redirect(redirect_uri)
        client_id=getattr(self.settings,'calendar_client_id','').strip()
        if not client_id:raise ValueError('Configure the calendar OAuth desktop client ID first')
        if not self._store().persistent:raise ValueError('Configure encrypted credential persistence before authorizing a calendar')
        state=secrets.token_urlsafe(32);verifier=secrets.token_urlsafe(64)
        challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        with self._state_lock:
            self._pending={key:value for key,value in self._pending.items() if value[0]>self.clock()}
            if len(self._pending)>=20:raise ValueError('Too many pending calendar authorizations')
            self._pending[state]=(self.clock()+600,provider,redirect_uri,verifier)
        params={'client_id':client_id,'redirect_uri':redirect_uri,'response_type':'code',
            'scope':ENDPOINTS[provider][2],'state':state,'code_challenge':challenge,'code_challenge_method':'S256'}
        if provider=='google':params.update(access_type='offline',prompt='consent')
        return {'state':state,'authorization_url':ENDPOINTS[provider][0]+'?'+urlencode(params)}

    async def finish(self,code,state,redirect_uri):
        self._redirect(redirect_uri)
        if not isinstance(code,str) or not 1<=len(code)<=8192:raise ValueError('Invalid authorization response')
        with self._state_lock:
            pending=self._pending.get(state)
            if not pending or pending[0]<=self.clock() or pending[1]!=self._provider() or pending[2]!=redirect_uri:
                raise ValueError('Calendar authorization state expired or does not match')
            del self._pending[state]  # Never replay a code after an uncertain token exchange.
        async with self._token_lock:
            payload=await self._exchange({'grant_type':'authorization_code','code':code,
                'redirect_uri':redirect_uri,'code_verifier':pending[3]})
            if not payload.get('refresh_token'):raise PermissionError('Calendar authorization did not grant offline access; reconnect the account')
            self._persist(payload)

    def _load(self):
        provider=self._provider()
        if provider not in self._tokens:
            raw=self._store().secret_for('calendar.'+provider)
            self._tokens[provider]=json.loads(raw) if raw else {}
        return self._tokens[provider]

    def _persist(self,payload,previous=None):
        previous=previous or {}
        access=payload.get('access_token');refresh=payload.get('refresh_token') or previous.get('refresh_token')
        expires=payload.get('expires_in')
        if (not isinstance(access,str) or not 1<=len(access)<=16384 or not isinstance(refresh,str) or not 1<=len(refresh)<=16384 or
            isinstance(expires,bool) or not isinstance(expires,(int,float)) or not 30<=expires<=86400 or
            str(payload.get('token_type','Bearer')).lower()!='bearer'):
            raise PermissionError('Calendar provider returned an invalid token response')
        tokens={'access_token':access,'refresh_token':refresh,'expires_at':self.clock()+expires-min(30,expires/2)}
        self._store().set_service_secret('calendar.'+self._provider(),json.dumps(tokens))
        self._tokens[self._provider()]=tokens

    async def _exchange(self,data):
        provider=self._provider()
        client_id=getattr(self.settings,'calendar_client_id','').strip()
        if not client_id:raise PermissionError('Calendar client ID is not configured')
        data={**data,'client_id':client_id}
        client_secret=_secret(self.settings,'calendar_client_secret')
        if client_secret:data['client_secret']=client_secret
        if provider=='outlook':data['scope']=ENDPOINTS[provider][2]
        async with httpx.AsyncClient(timeout=5,transport=self.transport,follow_redirects=False) as client:
            async with client.stream('POST',ENDPOINTS[provider][1],data=data) as response:
                if response.status_code!=200:raise PermissionError('Calendar authorization expired or was rejected; reconnect the account')
                raw=bytearray()
                async for chunk in response.aiter_bytes():
                    raw.extend(chunk)
                    if len(raw)>32768:raise PermissionError('Calendar token response exceeded its limit')
                payload=json.loads(raw)
                if not isinstance(payload,dict):raise PermissionError('Invalid calendar token response')
                return payload

    async def access_token(self,force_refresh=False):
        async with self._token_lock:
            tokens=self._load()
            if not force_refresh:
                if tokens.get('access_token') and tokens.get('expires_at',0)>self.clock():return tokens['access_token']
                static=_secret(self.settings,'calendar_access_token')
                if not tokens and static:return static
            refresh=tokens.get('refresh_token') or _secret(self.settings,'calendar_refresh_token')
            if not refresh:return ''
            payload=await self._exchange({'grant_type':'refresh_token','refresh_token':refresh})
            self._persist(payload,{'refresh_token':refresh})
            return self._tokens[self._provider()]['access_token']
