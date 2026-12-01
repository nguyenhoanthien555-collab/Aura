"""Connect an owner-provided desktop OAuth client using the normal browser.

Run with AURA_SERVER_CALENDAR_PROVIDER=google|outlook and CALENDAR_CLIENT_ID
configured. Does not print authorization codes, access tokens or refresh tokens.
"""
import asyncio
from http.server import BaseHTTPRequestHandler,HTTPServer
from pathlib import Path
import sys
import time
from urllib.parse import parse_qs,urlsplit
import webbrowser

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def main():
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env',override=False)
    from server.config import ServerSettings
    from companion.calendar_oauth import CalendarAuthorization
    auth=CalendarAuthorization(ServerSettings())
    result={}
    class Callback(BaseHTTPRequestHandler):
        def log_message(self,*_args):pass
        def do_GET(self):
            parsed=urlsplit(self.path);params=parse_qs(parsed.query)
            if parsed.path!='/callback' or params.get('state')!=[pending['state']]:
                self.send_response(400);self.end_headers();self.wfile.write(b'Invalid authorization state.');return
            result.update(code=params.get('code',[''])[0],state=params['state'][0])
            self.send_response(200);self.send_header('Content-Type','text/plain; charset=utf-8')
            self.send_header('Cache-Control','no-store');self.send_header('Referrer-Policy','no-referrer');self.end_headers()
            self.wfile.write(b'Authorization response received. Return to the Aura terminal to check the result.')
    with HTTPServer(('127.0.0.1',0),Callback) as server:
        server.timeout=1
        redirect=f'http://127.0.0.1:{server.server_port}/callback'
        pending=auth.begin(redirect)
        print('Opening calendar authorization in your browser. This request expires in 10 minutes.')
        if not webbrowser.open(pending['authorization_url']):raise RuntimeError('The system browser could not be opened')
        deadline=time.monotonic()+600
        while not result and time.monotonic()<deadline:server.handle_request()
    if not result.get('code'):raise RuntimeError('Calendar authorization cancelled or expired')
    asyncio.run(auth.finish(result['code'],result['state'],redirect))
    print('Calendar connected. Refresh credentials are stored encrypted; restart the running Aura server to load them.')


if __name__=='__main__':
    try:main()
    except Exception as error:
        print('Calendar connection failed: '+type(error).__name__+'. Check client registration, consent and encryption configuration.')
        raise SystemExit(1)
