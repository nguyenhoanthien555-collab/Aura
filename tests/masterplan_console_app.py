"""Explicit software-only Console harness, with no model or real user runtime."""
from pathlib import Path
from fastapi.responses import HTMLResponse
from tests.overnight_console_app import app
from server.routes.console import ROOT, HEADERS

@app.get("/masterplan-check", response_class=HTMLResponse)
def masterplan_check():
    source=Path(__file__).with_name("masterplan_browser_checks.js").read_text(encoding="utf-8").strip().rstrip(";")
    harness='''<pre id="masterplanResult" hidden></pre><script>
      Promise.resolve(TEST_SOURCE).then(result=>document.getElementById('masterplanResult').textContent=JSON.stringify({ok:true,...result}))
      .catch(error=>document.getElementById('masterplanResult').textContent=JSON.stringify({ok:false,error:String(error.stack||error)}));
    </script>'''.replace("TEST_SOURCE",source)
    return HTMLResponse((ROOT/"aura_web_ui.html").read_text(encoding="utf-8").replace("</body>",harness+"</body>"),headers=HEADERS)
