"""Isolated headless Chrome checks for Desktop; never starts the Aura runtime."""
import argparse
import base64
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.verify_overnight_results_browser import ChromeSession
from websockets.sync.client import connect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scenario', choices=['legacy', 'stages'], default='stages')
    parser.add_argument('--width', type=int, default=1280)
    args = parser.parse_args()
    chrome = Path(os.environ.get('PROGRAMFILES', 'C:/Program Files')) / 'Google/Chrome/Application/chrome.exe'
    if not chrome.is_file():
        raise SystemExit('Chrome is required')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    directory = Path(tempfile.mkdtemp(prefix='aura-phase18-browser-'))
    flags = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
    server = process = None
    stem = f'phase18_performance_browser_{args.scenario}_{args.width}'
    with (directory / 'server.log').open('w', encoding='utf-8') as log:
        try:
            server = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'tests.phase18_console_app:app',
                '--host', '127.0.0.1', '--port', str(port)], cwd=ROOT, stdout=log, stderr=log, **flags)
            base = f'http://127.0.0.1:{port}'
            for _ in range(100):
                try:
                    with urllib.request.urlopen(base + '/api/ready', timeout=.5) as response:
                        if json.load(response).get('test_console_only'):
                            break
                except OSError:
                    time.sleep(.1)
            else:
                raise RuntimeError('Console-only server did not start')
            process = subprocess.Popen([str(chrome), '--headless=new', '--disable-gpu', '--no-first-run',
                '--disable-background-networking', '--disable-default-apps', '--no-proxy-server',
                '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost',
                f'--user-data-dir={directory / "profile"}', '--remote-debugging-port=0', 'about:blank'],
                cwd=ROOT, stdout=log, stderr=log, **flags)
            port_file = directory / 'profile/DevToolsActivePort'
            for _ in range(100):
                if port_file.is_file():
                    break
                time.sleep(.1)
            debug_port = int(port_file.read_text().splitlines()[0])
            with urllib.request.urlopen(f'http://127.0.0.1:{debug_port}/json/list', timeout=5) as response:
                target = next(item for item in json.load(response) if item['type'] == 'page')
            with connect(target['webSocketDebuggerUrl'], max_size=10_000_000) as websocket:
                browser = ChromeSession(websocket)
                browser.call('Emulation.setDeviceMetricsOverride', {'width':args.width, 'height':1100,
                    'deviceScaleFactor':1, 'mobile':args.width < 650})
                browser.call('Page.navigate', {'url':base + '/desktop-check?scenario=' + args.scenario})
                result = None
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    observed = browser.call('Runtime.evaluate', {'expression':
                        "document.getElementById('desktopCheckResults')?.textContent || ''"})
                    value = observed.get('result', {}).get('value')
                    if value:
                        result = json.loads(value)
                        break
                    time.sleep(.1)
                result = result or {'ok':False, 'error':'Browser checks did not finish'}
                screenshot = browser.call('Page.captureScreenshot', {'format':'png'})
                (ROOT / 'artifacts' / (stem + '.png')).write_bytes(base64.b64decode(screenshot['data']))
                try:
                    browser.call('Browser.close')
                except Exception:
                    pass
            result.update(test_console_only=True, production_runtime_started=False, width=args.width)
            (ROOT / 'artifacts' / (stem + '.json')).write_text(json.dumps(result, indent=2), encoding='utf-8')
            print(json.dumps(result))
            return 0 if result['ok'] else 1
        finally:
            for helper in (process, server):
                if helper is not None:
                    if helper.poll() is None:
                        helper.terminate()
                    helper.wait(timeout=10)


if __name__ == '__main__':
    raise SystemExit(main())
