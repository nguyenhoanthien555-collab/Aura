import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.request
from websockets.sync.client import connect

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

AUTH_TOKEN = "E1bioPvZYk3mxPteWYbynCqhmAp9o1glbUapTQ7djkHJ54CJnyeFZO_Sxgw5yZos"
TARGET_URL = f"http://127.0.0.1:8000/console?token={AUTH_TOKEN}"
OUT_PATH = Path(r"C:\Users\Hoan Thien\.gemini\antigravity\brain\73ed7481-53d8-4ae3-8efb-11ac1e4ac8f4\aura_web_console_verified.png")

class ChromeSession:
    def __init__(self, websocket):
        self.websocket = websocket
        self.sequence = 0

    def call(self, method, params=None, timeout=20):
        self.sequence += 1
        self.websocket.send(json.dumps({"id": self.sequence, "method": method, "params": params or {}}))
        t_start = time.time()
        while time.time() - t_start < timeout:
            msg_raw = self.websocket.recv(timeout=timeout)
            message = json.loads(msg_raw)
            if message.get("id") == self.sequence:
                if "error" in message:
                    raise RuntimeError(message["error"])
                return message.get("result", {})
        raise TimeoutError(f"Method {method} timed out after {timeout}s")

    def eval(self, expr, timeout=20):
        res = self.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True}, timeout=timeout)
        return res.get("result", {}).get("value")

def main():
    chrome = Path("C:/Program Files/Google/Chrome/Application/chrome.exe")
    if not chrome.is_file():
        print(f"Error: Chrome binary not found at {chrome}")
        sys.exit(1)

    profile = Path(tempfile.mkdtemp(prefix="aura-chrome-verify-"))
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}

    cmd = [
        str(chrome),
        "--headless=new",
        "--disable-gpu",
        "--no-first-run",
        "--disable-background-networking",
        "--disable-default-apps",
        "--no-proxy-server",
        f"--window-size=1440,900",
        f"--user-data-dir={profile}",
        "--remote-debugging-port=0",
        "about:blank"
    ]

    print("Launching headless Chrome...")
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **flags)

    try:
        port_file = profile / "DevToolsActivePort"
        for _ in range(100):
            if port_file.is_file():
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("DevToolsActivePort not created")

        port = int(port_file.read_text().splitlines()[0])
        print(f"Chrome remote debugging on port {port}")

        # List targets
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as resp:
            targets = json.load(resp)
        page_target = next(t for t in targets if t.get("type") == "page")
        ws_url = page_target["webSocketDebuggerUrl"]

        with connect(ws_url) as ws:
            session = ChromeSession(ws)
            session.call("Page.enable")
            session.call("Runtime.enable")
            session.call("Emulation.setDeviceMetricsOverride", {
                "width": 1440,
                "height": 900,
                "deviceScaleFactor": 1,
                "mobile": False
            })

            print(f"Navigating to {TARGET_URL}...")
            session.call("Page.navigate", {"url": TARGET_URL})
            time.sleep(2)

            # Check status
            title = session.eval("document.title")
            print(f"Page Title: {title}")

            # Wait for health check
            session.eval("checkHealth()")
            time.sleep(1)

            # Trigger a live chat message
            print("Injecting chat message: 'Aura ơi, cậu đang hoạt động tốt không?'...")
            session.eval("""
                (function() {
                    const input = document.getElementById('chatInput');
                    input.value = 'Aura ơi, cậu đang hoạt động tốt không?';
                    sendChat();
                })()
            """)

            # Poll for reply
            print("Waiting for Aura Antigravity response...")
            for i in range(45):
                time.sleep(1)
                reply_count = session.eval("document.querySelectorAll('.msg-bubble.msg-aura').length")
                is_thinking = session.eval("document.querySelector('.thinking-bubble') !== null")
                print(f"Check {i+1}s: {reply_count} Aura bubbles present (thinking: {is_thinking})")
                if reply_count and reply_count >= 2 and not is_thinking:
                    last_text = session.eval("document.querySelectorAll('.msg-bubble.msg-aura')[document.querySelectorAll('.msg-bubble.msg-aura').length - 1].innerText")
                    print(f"Final response received: {last_text[:120]}...")
                    break
            time.sleep(1)

            # Capture screenshot
            print("Capturing screenshot...")
            shot = session.call("Page.captureScreenshot", {"format": "png"})
            img_data = base64.b64decode(shot["data"])
            OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
            OUT_PATH.write_bytes(img_data)
            print(f"Screenshot successfully saved to: {OUT_PATH} ({len(img_data):,} bytes)")

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()

if __name__ == "__main__":
    main()
