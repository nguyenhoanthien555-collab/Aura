"""Isolated browser harness. Imports the public console shell, never Aura runtime."""
from pathlib import Path

from fastapi.responses import HTMLResponse

from tests.overnight_console_app import app
from server.routes.console import HEADERS, ROOT

SCENARIOS = {
    "results": "overnight_results_browser_checks.js",
    "legacy": "overnight_browser_checks.js",
    "edges": "overnight_browser_edge_checks.js",
    "refresh": "overnight_results_refresh_checks.js",
}


@app.get("/morning-review-check", response_class=HTMLResponse)
def browser_check(scenario: str = "results"):
    name = SCENARIOS.get(scenario, SCENARIOS["results"])
    source = (Path(__file__).parent / name).read_text(encoding="utf-8").strip().rstrip(";")
    harness = """<pre id="morningCheckResults" hidden></pre><script>
    Promise.resolve(TEST_SOURCE).then(result=>{
      document.getElementById('morningCheckResults').textContent=JSON.stringify({ok:true,...result});
    }).catch(error=>{
      document.getElementById('morningCheckResults').textContent=JSON.stringify({ok:false,error:String(error.stack||error)});
    });</script>""".replace("TEST_SOURCE", source)
    html = (ROOT / "aura_web_ui.html").read_text(encoding="utf-8")
    return HTMLResponse(html.replace("</body>", harness + "</body>"), headers=HEADERS)
