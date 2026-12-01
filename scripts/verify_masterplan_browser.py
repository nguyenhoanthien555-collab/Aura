"""Isolated software browser acceptance at desktop and phone viewport sizes."""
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

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.verify_overnight_results_browser import ChromeSession
from websockets.sync.client import connect

def main():
    chrome=Path(os.environ.get("PROGRAMFILES","C:/Program Files"))/"Google/Chrome/Application/chrome.exe"
    if not chrome.is_file():
        chrome=Path(os.environ["LOCALAPPDATA"])/"Google/Chrome/Application/chrome.exe"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    directory=Path(tempfile.mkdtemp(prefix="aura-masterplan-browser-"))
    flags={"creationflags":subprocess.CREATE_NO_WINDOW} if os.name=="nt" else {}
    server=browser_process=None
    results=[]
    with (directory/"helpers.log").open("w",encoding="utf-8") as log:
        try:
            server=subprocess.Popen([sys.executable,"-m","uvicorn","tests.masterplan_console_app:app","--host","127.0.0.1","--port",str(port)],
                cwd=ROOT,stdout=log,stderr=log,**flags)
            for _ in range(100):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ready",timeout=.5) as r:
                        if json.load(r).get("test_console_only"):break
                except OSError:time.sleep(.1)
            else:raise RuntimeError("Software-only server did not start")
            browser_process=subprocess.Popen([str(chrome),"--headless=new","--disable-gpu","--no-first-run",
                "--disable-background-networking","--disable-default-apps","--no-proxy-server",
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost",
                f"--user-data-dir={directory/'profile'}","--remote-debugging-port=0","about:blank"],
                cwd=ROOT,stdout=log,stderr=log,**flags)
            port_file=directory/"profile/DevToolsActivePort"
            for _ in range(100):
                if port_file.is_file():break
                time.sleep(.1)
            debug_port=int(port_file.read_text().splitlines()[0])
            with urllib.request.urlopen(f"http://127.0.0.1:{debug_port}/json/list",timeout=5) as r:
                target=next(x for x in json.load(r) if x["type"]=="page")
            with connect(target["webSocketDebuggerUrl"],max_size=10_000_000) as socket_ws:
                browser=ChromeSession(socket_ws)
                for width in (1280,390):
                    browser.call("Emulation.setDeviceMetricsOverride",{"width":width,"height":1000,"deviceScaleFactor":1,"mobile":width<650})
                    browser.call("Page.navigate",{"url":f"http://127.0.0.1:{port}/masterplan-check"})
                    deadline=time.monotonic()+20
                    while time.monotonic()<deadline:
                        observed=browser.call("Runtime.evaluate",{"expression":"document.getElementById('masterplanResult')?.textContent || ''"})
                        value=observed.get("result",{}).get("value","")
                        if value:break
                        time.sleep(.1)
                    else:raise RuntimeError("Browser checks timed out")
                    result=json.loads(value);result["width"]=width;results.append(result)
                    screenshot=browser.call("Page.captureScreenshot",{"format":"png"})
                    (ROOT/"artifacts"/f"masterplan_browser_{width}.png").write_bytes(base64.b64decode(screenshot["data"]))
            (ROOT/"artifacts/masterplan_browser.json").write_text(json.dumps(results,indent=2,ensure_ascii=False),encoding="utf-8")
            print(json.dumps(results,ensure_ascii=False))
            return 0 if all(x["ok"] for x in results) else 1
        finally:
            for process in (browser_process,server):
                if process:
                    if process.poll() is None:process.terminate()
                    process.wait(timeout=10)

if __name__=="__main__":raise SystemExit(main())
