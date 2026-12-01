"""Console-only app with fake APIs for Desktop browser checks; no Aura daemon."""
from pathlib import Path
from fastapi.responses import HTMLResponse
from tests.overnight_console_app import app
from server.routes.console import HEADERS, ROOT


@app.get('/desktop-check', response_class=HTMLResponse)
def desktop_check(scenario: str = 'legacy'):
    source = (Path(__file__).parent / ('phase18_stage_browser_checks.js' if scenario == 'stages'
                                      else 'phase18_browser_checks.js')).read_text(encoding='utf-8').strip().rstrip(';')
    harness = """<pre id="desktopCheckResults" hidden></pre><script>
    Promise.resolve(TEST_SOURCE).then(result => {
      document.getElementById('desktopCheckResults').textContent = JSON.stringify({ok:true,...result});
    }).catch(error => {
      document.getElementById('desktopCheckResults').textContent = JSON.stringify({ok:false,error:String(error.stack || error)});
    });</script>""".replace('TEST_SOURCE', source)
    html = (ROOT / 'aura_web_ui.html').read_text(encoding='utf-8')
    return HTMLResponse(html.replace('</body>', harness + '</body>'), headers=HEADERS)
