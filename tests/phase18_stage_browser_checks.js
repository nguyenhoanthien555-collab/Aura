/* Fake status only. No model requests or OS input. */
(async () => {
  const cases = [], $ = id => document.getElementById(id);
  const assert = (name, condition) => { if (!condition) throw new Error(name); cases.push(name); };
  let phase = 'capture', status = 'running', busy = true;
  window.apiReq = async path => {
    if (path === '/api/providers') return {ok:true, data:{providers:[], primary:'fake'}};
    if (path === '/api/settings') return {ok:true, data:{effective:{}}};
    if (path.endsWith('/readiness')) return {ok:true, data:{ready:false,blocked:['probe_verified']}};
    if (path.includes('/sessions')) return {ok:true, data:{run_id:'stage-test',status,driver_busy:busy,
      performance:{phase,stages:{model:{count:2,total_ms:1250,active_ms:250}}}}};
    throw new Error(path);
  };
  $('authToken').value = 'public-test-token';
  sessionStorage.setItem('aura.desktop.run', 'stage-test');
  // Reloading isn't needed: the current endpoint returns a run when no ID is cached.
  const original = window.apiReq;
  window.apiReq = async path => path.endsWith('/sessions/current')
    ? {ok:true,data:{run:(await original(path)).data}} : original(path);
  for (const [value, label] of Object.entries({capture:'Đang quan sát màn hình',
    context:'Đang chuẩn bị ngữ cảnh', model:'Đang chờ model', model_retry_wait:'Đang chờ dịch vụ model',
    admission:'Đang kiểm tra quyền thao tác', execution:'Đang thao tác',
    verification:'Đang kiểm tra kết quả', settle:'Đang chờ ứng dụng cập nhật'})) {
    phase = value;
    await AuraDesktop.connect();
    assert('phase visible: ' + value, $('desktopSessionState').textContent === label);
  }
  assert('numeric timings combine completed and active time', $('desktopProgress').textContent.includes('1.50 s (2)'));
  phase = 'confirmation_wait'; status = 'paused_confirmation'; busy = false;
  await AuraDesktop.connect();
  assert('waiting remains visible without claiming completion', $('desktopProgress').textContent.includes('Đang chờ xác nhận'));
  status = 'cancelled'; busy = true; phase = 'model';
  await AuraDesktop.connect();
  assert('model phase never overrides cancelling driver', $('desktopSessionState').textContent.includes('Đang dừng'));
  busy = false;
  await AuraDesktop.connect();
  assert('stopped driver ends polling', $('desktopSessionState').textContent.includes('Đã dừng điều khiển'));
  return {passed:cases.length,cases,synthetic_api:true,physical_acceptance:false};
})()
