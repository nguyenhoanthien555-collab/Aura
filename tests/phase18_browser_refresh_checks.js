/* Navigate to /console after phase18_browser_checks.js, then run this file. */
(async () => {
  const calls = [];
  window.apiReq = async (path, method = 'GET') => {
    calls.push({path, method});
    if (method !== 'GET') throw new Error('Unexpected mutation after refresh');
    if (path === '/api/providers') return {ok: true, data: {primary: 'chatgpt_web', providers: [
      {name: 'gemini', label: 'Fake', configured: true, tools: true, model: 'fake-vision', model_setting: 'llm.gemini_model'}]}};
    if (path === '/api/settings') return {ok: true, data: {effective: {
      llm: {task_models: {vision: 'gemini'}}, vision: {capture_screen: true, send_screen_to_cloud: true}}}};
    if (path.endsWith('/readiness')) return {ok: true, data: {ready: true, blocked: [], provider: 'fake', model: 'fake-vision'}};
    if (path.includes('/sessions/software-browser-session')) return {ok: true, data: {
      run_id: 'software-browser-session', goal: 'Restored software task', status: 'cancelled',
      driver_busy: false, rounds: 1, outcome: 'unknown', provider: 'fake', model: 'fake-vision'}};
    throw new Error(path);
  };
  if (document.getElementById('authToken').value !== '') throw new Error('Token persisted across refresh');
  document.getElementById('authToken').value = 'public-browser-test-token';
  await AuraDesktop.connect();
  const ok = sessionStorage.getItem('aura.desktop.run') === 'software-browser-session'
    && document.getElementById('desktopProgress').textContent.includes('Restored software task')
    && calls.every(call => call.method === 'GET');
  if (!ok) throw new Error('Refresh contract failed');
  return {passed: 3, cases: ['real page refresh restored the prior run',
    'refresh issued no start mutation', 'Bearer token was not persisted'],
    synthetic_api: true, physical_acceptance: false};
})()
