"""Fresh headless Chrome + fake console APIs; never launches the Aura daemon."""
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

from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parents[1]


class ChromeSession:
    def __init__(self, websocket):
        self.websocket = websocket
        self.sequence = 0

    def call(self, method, params=None):
        self.sequence += 1
        self.websocket.send(json.dumps({"id":self.sequence, "method":method, "params":params or {}}))
        while True:
            message = json.loads(self.websocket.recv(timeout=10))
            if message.get("id") == self.sequence:
                if "error" in message:
                    raise RuntimeError(message["error"])
                return message.get("result", {})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", choices=["results", "legacy", "edges", "refresh"], default="results")
    parser.add_argument("--width", type=int, default=1280)
    args = parser.parse_args()
    chrome = Path(os.environ.get("PROGRAMFILES", "C:/Program Files")) / "Google/Chrome/Application/chrome.exe"
    if not chrome.is_file():
        raise SystemExit("Set up Chrome before running this isolated browser checkpoint")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    profile = Path(tempfile.mkdtemp(prefix="aura-results-chrome-"))
    artifacts = ROOT / "artifacts"
    artifacts.mkdir(exist_ok=True)
    stem = "overnight_results_browser_" + args.scenario
    if args.width < 650:
        stem += "_mobile"
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    with (profile / "server.log").open("w", encoding="utf-8") as log:
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "tests.overnight_results_console_app:app",
                                   "--host", "127.0.0.1", "--port", str(port)],
                                  cwd=ROOT, stdout=log, stderr=log, **flags)
        try:
            url = f"http://127.0.0.1:{port}"
            for _ in range(100):
                try:
                    with urllib.request.urlopen(url + "/api/ready", timeout=.5) as response:
                        if json.load(response).get("test_console_only"):
                            break
                except OSError:
                    time.sleep(.1)
            else:
                raise RuntimeError("isolated console server did not start")
            process = subprocess.Popen([str(chrome), "--headless=new", "--disable-gpu", "--no-first-run",
                "--disable-background-networking", "--disable-default-apps", "--no-proxy-server",
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost",
                f"--user-data-dir={profile / 'browser'}", "--remote-debugging-port=0", "about:blank"],
                cwd=ROOT, stdout=log, stderr=log, **flags)
            try:
                port_file = profile / "browser" / "DevToolsActivePort"
                for _ in range(100):
                    if port_file.is_file():
                        break
                    time.sleep(.1)
                debug_port = int(port_file.read_text().splitlines()[0])
                with urllib.request.urlopen(f"http://127.0.0.1:{debug_port}/json/list", timeout=5) as response:
                    target = next(item for item in json.load(response) if item["type"] == "page")
                with connect(target["webSocketDebuggerUrl"], max_size=10_000_000) as websocket:
                    browser = ChromeSession(websocket)
                    browser.call("Emulation.setDeviceMetricsOverride", {"width":args.width,"height":1100,
                                 "deviceScaleFactor":1,"mobile":args.width < 650})
                    browser.call("Page.navigate", {"url":url + "/morning-review-check?scenario=" + args.scenario})
                    result = None
                    deadline = time.monotonic() + 30
                    while time.monotonic() < deadline:
                        observed = browser.call("Runtime.evaluate", {"expression":
                            "document.getElementById('morningCheckResults')?.textContent || ''"})
                        value = observed.get("result", {}).get("value")
                        if value:
                            result = json.loads(value)
                            break
                        time.sleep(.1)
                    if result is None:
                        result = {"ok":False,"error":"browser did not complete; inspect " + str(profile)}
                    screenshot = browser.call("Page.captureScreenshot", {"format":"png"})
                    (artifacts / (stem + ".png")).write_bytes(base64.b64decode(screenshot["data"]))
                    dom = browser.call("Runtime.evaluate", {"expression":"document.documentElement.outerHTML"})
                    (profile / "page.html").write_text(dom["result"]["value"], encoding="utf-8")
                    try:
                        browser.call("Browser.close")
                    except Exception:
                        pass
            finally:
                if process.poll() is None:
                    process.terminate()
                process.wait(timeout=10)
            result.update(scenario=args.scenario, test_console_only=True, production_runtime_started=False)
            (artifacts / (stem + ".json")).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
            print(json.dumps(result, ensure_ascii=True))
            return 0 if result.get("ok") else 1
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    raise SystemExit(main())
