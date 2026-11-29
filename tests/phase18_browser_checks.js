/* Run against /console using the browser harness. All APIs below are explicit fakes. */
(async () => {
  const results = [], calls = [];
  const assert = (name, condition) => {
    if (!condition) throw new Error(name);
    results.push(name);
  };
  const element = id => document.getElementById(id);
  let run = null, lostStart = true, gets = 0, maxGets = 0;
  const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
  window.apiReq = async (path, method = 'GET', body) => {
    calls.push({path, method, body});
    if (path === '/api/providers') return {ok: true, data: {primary: 'chatgpt_web', providers: [
      {name: 'gemini', label: 'Fake API for UI test', configured: true, tools: true, model: 'fake-vision', model_setting: 'llm.gemini_model'}]}};
    if (path === '/api/settings') return {ok: true, data: {effective: {
      llm: {task_models: {vision: 'gemini'}}, vision: {capture_screen: true, send_screen_to_cloud: true}}}};
    if (path.endsWith('/readiness')) return {ok: true, data: {ready: true, blocked: [], provider: 'gemini', model: 'fake-vision'}};
    if (path === '/api/chat') return {ok: true, data: {reply: '<img src=x onerror="window.__phase18Xss=true">', metadata: {provider: 'fake'}}};
    if (path.endsWith('/sessions/current')) return {ok: true, data: {run}};
    if (path.endsWith('/sessions') && method === 'POST') {
      if (!run) run = {run_id: 'software-browser-session', goal: body.goal, status: 'running',
        provider: 'fake', model: 'fake-vision', rounds: 0, outcome: 'unknown', driver_busy: true, confirmation: null};
      if (lostStart) { lostStart = false; throw new Error('Simulated lost response after server admission'); }
      return {ok: true, data: {...run}};
    }
    if (path.endsWith('/cancel')) { run.status = 'cancelled'; run.driver_busy = true; return {ok: true, data: {...run}}; }
    if (path.includes('/sessions/software-browser-session')) {
      gets++; maxGets = Math.max(maxGets, gets);
      await pause(1200);
      gets--; run.driver_busy = false;
      return {ok: true, data: {...run}};
    }
    throw new Error('Unexpected fake API: ' + path);
  };
  assert('default mode is conversation', element('interactionMode').value === 'chat');
  assert('console starts without a token', element('authToken').value === '');
  element('authToken').value = 'public-browser-test-token';
  await AuraDesktop.connect();
  element('chatInput').value = 'Chat test';
  await sendChat();
  assert('conversation never starts a desktop session', !calls.some(call => call.path.endsWith('/sessions') && call.method === 'POST'));
  assert('model HTML remains inert text', !window.__phase18Xss && !element('chatMsgs').querySelector('img'));
  assert('model HTML is visible as text', element('chatMsgs').textContent.includes('<img src=x'));
  element('interactionMode').value = 'desktop';
  element('chatInput').value = 'Software fake task';
  await sendChat();
  assert('lost start response remains unresolved', element('desktopSessionState').textContent.includes('chưa được xác định'));
  const pending = JSON.parse(sessionStorage.getItem('aura.desktop.pending'));
  assert('pending request has an idempotency ID', !!pending.client_request_id);
  element('desktopRetryStart').click();
  await pause(50);
  const starts = calls.filter(call => call.path.endsWith('/sessions') && call.method === 'POST');
  assert('retry reuses exact request ID', starts.length === 2 && starts[0].body.client_request_id === starts[1].body.client_request_id);
  assert('session identity survives refresh via storage', sessionStorage.getItem('aura.desktop.run') === run.run_id);
  assert('pending request clears after recovery', !sessionStorage.getItem('aura.desktop.pending'));
  assert('resolved retry control is visually hidden', getComputedStyle(element('desktopRetryStart')).display === 'none');
  await AuraDesktop.stop();
  assert('cancel acknowledgement is not driver completion', element('desktopSessionState').textContent.includes('Đang dừng'));
  await pause(2600);
  assert('driver completion appears after status observation', element('desktopSessionState').textContent.includes('Đã dừng điều khiển'));
  assert('polling never overlaps', maxGets === 1);
  const count = calls.length;
  await pause(1200);
  assert('polling stops after terminal state', calls.length === count);
  return {passed: results.length, cases: results, synthetic_api: true, physical_acceptance: false};
})()
