/* Desktop mode uses the existing API. No OS action is executed in the browser. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const root = '/api/agent/computer';
  let providers = [], runId = sessionStorage.getItem('aura.desktop.run'), lastRun = null;
  let timer = null, polling = false, sending = false;
  let pending = null;
  try { pending = JSON.parse(sessionStorage.getItem('aura.desktop.pending') || 'null'); } catch (_) {}
  const text = (id, value) => { $(id).textContent = value; };
  const errorText = result => typeof result.data?.detail === 'string' ? result.data.detail :
    (result.data?.detail?.message || `HTTP ${result.status}`);
  async function request(path, method = 'GET', body = null) {
    const result = await apiReq(path, method, body);
    if (!result.ok) throw new Error(errorText(result));
    return result.data;
  }
  function rememberPending(value) {
    pending = value;
    if (value) sessionStorage.setItem('aura.desktop.pending', JSON.stringify(value));
    else sessionStorage.removeItem('aura.desktop.pending');
    $('desktopRetryStart').hidden = !value;
  }
  function rememberRun(run) {
    runId = run.run_id;
    sessionStorage.setItem('aura.desktop.run', runId);
    render(run);
  }
  function render(run) {
    lastRun = run;
    let label = {
      running: 'Đang chạy', paused_confirmation: 'Đang chờ kiểm tra / xác nhận',
      completed: run.goal_verified ? 'Hoàn tất — đã xác minh' : 'Model báo hoàn tất — chưa đủ bằng chứng',
      cancelled: run.driver_busy ? 'Đang dừng — đang chờ bước hiện tại kết thúc' : 'Đã dừng điều khiển; xem lại kết quả thao tác đã phát',
      interrupted_unknown: 'Phiên bị gián đoạn — kết quả chưa rõ', failed: 'Đã dừng vì lỗi — kiểm tra kết quả',
    }[run.status] || run.status;
    const phases = {capture: 'Đang quan sát màn hình', context: 'Đang chuẩn bị ngữ cảnh',
      model: 'Đang chờ model', model_retry_wait: 'Đang chờ dịch vụ model', confirmation_wait: 'Đang chờ xác nhận',
      admission: 'Đang kiểm tra quyền thao tác', execution: 'Đang thao tác',
      verification: 'Đang kiểm tra kết quả', settle: 'Đang chờ ứng dụng cập nhật'};
    const phase = run.performance?.phase;
    const stageNames = {capture: 'Chụp màn hình', context: 'Chuẩn bị ngữ cảnh', model: 'Gọi model', model_retry_wait: 'Chờ thử lại model',
      confirmation_wait: 'Chờ xác nhận', admission: 'Kiểm tra quyền', execution: 'Thực thi',
      verification: 'Kiểm tra kết quả', settle: 'Chờ ứng dụng'};
    if (run.status === 'running' && phases[phase]) label = phases[phase];
    text('desktopSessionState', label);
    const actionNames = {click_mouse: 'Nhấp chuột', move_mouse: 'Di chuyển chuột',
      drag_mouse: 'Kéo thả', scroll_mouse: 'Cuộn', hover_mouse: 'Trỏ chuột',
      type_text: 'Nhập văn bản', press_keys: 'Nhấn phím', focus_window: 'Chuyển cửa sổ',
      list_windows: 'Quan sát cửa sổ', open_application: 'Mở ứng dụng', open_url: 'Mở trang web'};
    const outcome = run.goal_verified ? 'Đã xác minh' :
      (run.outcome === 'model_reported' ? 'Model báo hoàn tất, chưa đủ bằng chứng' : 'Chưa xác định');
    text('desktopProgress', [
      `Mục tiêu: ${run.goal || ''}`, `Model: ${run.provider || 'chưa xác định'} / ${run.model || 'chưa xác định'}`,
      `Số bước: ${run.rounds || 0}`, `Thao tác gần nhất: ${actionNames[run.last_action?.tool] || run.last_action?.tool || 'chưa có'}`,
      (['running', 'paused_confirmation'].includes(run.status) || run.driver_busy) ? phases[phase] || '' : '',
      ...Object.entries(run.performance?.stages || {}).filter(([name, metric]) => stageNames[name] && (metric.count || metric.active_ms)).map(([name, metric]) =>
        `${stageNames[name]}: ${((Number(metric.total_ms || 0) + Number(metric.active_ms || 0)) / 1000).toFixed(2)} s (${metric.count || 0})`),
      `Kết quả: ${outcome}`, run.dispatch_inflight ? 'Thao tác cuối có thể đã được phát; cần kiểm tra kết quả.' : '',
      run.stop_detail || run.stop_reason || '',
    ].filter(Boolean).join('\n'));
    const confirmation = run.status === 'paused_confirmation' && run.confirmation;
    $('desktopConfirmation').hidden = !confirmation;
    if (confirmation) text('desktopConfirmationText', JSON.stringify(confirmation, null, 2));
    $('desktopReconcile').hidden = run.driver_busy || ['running', 'paused_confirmation'].includes(run.status);
    if (['running', 'paused_confirmation'].includes(run.status) || run.driver_busy) schedule();
    else if (timer) { clearTimeout(timer); timer = null; }
  }
  function schedule() {
    if (!timer) timer = setTimeout(() => { timer = null; poll(); }, 1000);
  }
  async function poll() {
    if (polling || !runId) return;
    polling = true;
    try { rememberRun(await request(`${root}/sessions/${encodeURIComponent(runId)}`)); }
    catch (_) { text('desktopSessionState', 'Mất kết nối hoặc không tìm thấy phiên — chưa biết kết quả; không tự chạy lại.'); schedule(); }
    finally { polling = false; }
  }
  async function readiness() {
    const data = await request(`${root}/readiness`);
    const labels = {authentication: 'Bearer token', interactive_windows: 'Windows tương tác',
      primary_monitor: 'màn hình chính', capture_enabled: 'quyền chụp màn hình',
      cloud_enabled: 'quyền gửi ảnh cloud', desktop_tools: 'công cụ Desktop',
      api_provider: 'provider thị giác API', credential: 'API key', probe_verified: 'probe model',
      journal_error: 'journal cần kiểm tra', service_closed: 'server cần khởi động lại'};
    text('desktopReadiness', data.ready ? `Sẵn sàng: ${data.provider} / ${data.model}` :
      'Chưa sẵn sàng: ' + data.blocked.map(x => labels[x] || x).join(', '));
    return data;
  }
  async function connect() {
    if (!getToken()) { text('desktopReadiness', 'Nhập Bearer token của server trước.'); return; }
    try {
      const inventory = await request('/api/providers');
      const settings = await request('/api/settings');
      const config = settings.effective || {};
      providers = inventory.providers.filter(p => p.tools && !p.keyless && p.name !== 'chatgpt_web');
      const selected = config.llm?.task_models?.vision || providers.find(p => p.configured)?.name;
      $('desktopProvider').replaceChildren();
      for (const provider of providers) {
        const option = document.createElement('option'); option.value = provider.name;
        option.textContent = `${provider.label} (${provider.configured ? 'có key' : 'chưa có key'})`;
        option.selected = provider.name === selected; $('desktopProvider').appendChild(option);
      }
      updateModel();
      $('desktopCapture').checked = config.vision?.capture_screen === true;
      $('desktopCloud').checked = config.vision?.send_screen_to_cloud === true;
      text('runtimeLabel', 'Chat provider: ' + (inventory.primary || 'chưa xác định'));
      await readiness();
      if (runId) await poll();
      else {
        const current = await request(`${root}/sessions/current`);
        if (current.run) rememberRun(current.run);
      }
    } catch (error) { text('desktopReadiness', `Không kết nối được: ${error.message}`); }
  }
  function updateModel() {
    const provider = providers.find(p => p.name === $('desktopProvider').value);
    $('desktopModel').value = provider?.model || '';
  }
  async function save() {
    try {
      const provider = providers.find(p => p.name === $('desktopProvider').value);
      if (!provider) throw new Error('Chọn provider từ danh mục server.');
      const key = $('desktopApiKey').value.trim();
      if (key) { await request(`/api/providers/${encodeURIComponent(provider.name)}/key`, 'PUT', {key}); $('desktopApiKey').value = ''; }
      const changes = {'llm.task_models.vision': provider.name,
        'vision.enabled': true, 'vision.capture_screen': $('desktopCapture').checked,
        'vision.send_screen_to_cloud': $('desktopCloud').checked};
      if ($('desktopModel').value.trim() && provider.model_setting) changes[provider.model_setting] = $('desktopModel').value.trim();
      const result = await request('/api/settings', 'PATCH', {settings: changes});
      text('desktopReadiness', 'Đã lưu. Đang có hiệu lực: ' + (result.applied || []).join(', ') +
        '; cần restart: ' + ((result.restart_required || []).join(', ') || 'không') + '. Kiểm tra model trước khi giao việc.');
    } catch (error) { text('desktopReadiness', `Không lưu được: ${error.message}`); }
  }
  async function probe() {
    $('desktopProbe').disabled = true;
    text('desktopReadiness', 'Đang kiểm tra ảnh thử và native tool calling — không gửi ảnh màn hình cá nhân.');
    try {
      const result = await request(`${root}/probe`, 'POST');
      if (!result.ok) throw new Error(result.error);
      await readiness();
    } catch (error) { text('desktopReadiness', `Probe chưa đạt: ${error.message}`); }
    finally { $('desktopProbe').disabled = false; }
  }
  async function submit(body) {
    try {
      const run = await request(`${root}/sessions`, 'POST', body);
      rememberPending(null); rememberRun(run);
    } catch (error) {
      text('desktopSessionState', 'Yêu cầu chưa được xác định: ' + error.message + '. Kiểm tra lại cùng mã yêu cầu; không gửi thành tác vụ mới.');
      $('desktopRetryStart').hidden = false;
    }
  }
  async function send() {
    if (sending) return;
    if (pending) { text('desktopSessionState', 'Cần kiểm tra yêu cầu chưa rõ trước khi giao mục tiêu mới.'); return; }
    if (hasSession()) { text('desktopSessionState', 'Một phiên đang hoạt động; dừng hoặc đợi phiên này kết thúc.'); return; }
    const goal = $('chatInput').value.trim(); if (!goal) return;
    sending = true;
    try {
      if (!(await readiness()).ready) return;
      const body = {goal, max_steps: Number($('desktopMaxSteps').value), auto_run: true,
        client_request_id: crypto.randomUUID()};
      rememberPending(body); $('chatInput').value = '';
      await submit(body);
    } catch (error) { text('desktopSessionState', 'Chưa gửi mục tiêu: ' + error.message); }
    finally { sending = false; }
  }
  function hasSession() { return !!lastRun && (['running', 'paused_confirmation'].includes(lastRun.status) || lastRun.driver_busy); }
  async function stop() {
    if (!runId) return;
    text('desktopSessionState', 'Đang gửi yêu cầu dừng…');
    try { rememberRun(await request(`${root}/sessions/${encodeURIComponent(runId)}/cancel`, 'POST')); }
    catch (_) { text('desktopSessionState', 'Chưa xác nhận server nhận lệnh dừng; trạng thái chưa rõ.'); schedule(); }
  }
  async function confirm(approved) {
    $('desktopApprove').disabled = $('desktopReject').disabled = true;
    try { const result = await request(`${root}/sessions/${encodeURIComponent(runId)}/confirm`, 'POST', {approved}); rememberRun(result.run); }
    catch (error) { text('desktopSessionState', 'Chưa xác nhận được kết quả: ' + error.message); schedule(); }
    finally { $('desktopApprove').disabled = $('desktopReject').disabled = false; }
  }
  async function reconcile() {
    try {
      const result = await request(`${root}/sessions/${encodeURIComponent(runId)}/reconcile`, 'POST');
      rememberRun(result.run);
      text('desktopProgress', JSON.stringify(result.reconciliation, null, 2));
      text('desktopSessionState', result.reconciliation.goal_verified ? 'Hậu điều kiện đã được xác minh.' : 'Đã quan sát lại; chưa đủ bằng chứng kết luận mục tiêu hoàn tất. Không phát lại thao tác.');
    } catch (error) { text('desktopSessionState', 'Chưa đối soát được: ' + error.message); }
  }
  $('baseUrl').value = location.origin; $('baseUrl').readOnly = true;
  $('serverPreset').disabled = true; $('serverPreset').title = 'Console sử dụng cùng máy chủ API';
  $('desktopConnect').addEventListener('click', connect);
  $('desktopProvider').addEventListener('change', updateModel);
  $('desktopSave').addEventListener('click', save);
  $('desktopProbe').addEventListener('click', probe);
  $('desktopApprove').addEventListener('click', () => confirm(true));
  $('desktopReject').addEventListener('click', () => confirm(false));
  $('desktopReconcile').addEventListener('click', reconcile);
  $('desktopRetryStart').addEventListener('click', async () => {
    if (sending || !pending) return; sending = true;
    try { await submit(pending); } finally { sending = false; }
  });
  const recipes=document.createElement('details'),recipeTitle=document.createElement('summary');
  recipeTitle.textContent='Mẫu công việc desktop';recipes.append(recipeTitle);$('desktopConnect').parentElement.after(recipes);
  recipes.addEventListener('toggle',async()=>{
    if(!recipes.open || recipes.querySelector('button'))return;
    try {
      const data=await request(`${root}/recipes`);
      for(const recipe of data.recipes) {
        const button=document.createElement('button');button.className='btn btn-secondary';button.textContent=recipe.title;
        button.addEventListener('click',()=>{
          $('chatInput').value=recipe.goal+'\n\nMục tiêu / thư mục / trang web cụ thể: ';
          $('chatInput').focus();text('desktopSessionState','Đã điền mẫu. Bổ sung mục tiêu cụ thể rồi gửi khi sẵn sàng.');
        });recipes.append(button);
      }
    } catch(error) {const message=document.createElement('p');message.textContent='Chưa tải được mẫu: '+error.message;recipes.append(message);}
  });
  rememberPending(pending);
  window.AuraDesktop = {mode: () => $('interactionMode').value, send, stop, hasSession, connect};
})();
