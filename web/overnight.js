/* Batch scheduling only. All execution and HITL remain in the server runtime. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id), root = '/api/agent/overnight';
  let batchId = sessionStorage.getItem('aura.night.batch'), timer = null;
  let polling = false, writing = false, last = null, pending = null;
  let pendingReview = null;
  const reviewDrafts = new Map();
  try { pending = JSON.parse(sessionStorage.getItem('aura.night.pending') || 'null'); } catch (_) {}
  try { pendingReview = JSON.parse(sessionStorage.getItem('aura.night.review.pending') || 'null'); } catch (_) {}
  const text = (id, value) => { $(id).textContent = value; };
  const active = b => ['SCHEDULED', 'RUNNING', 'PAUSING', 'CANCELLING'].includes(b.status) || b.worker_active;
  const labels = {SCHEDULED:'Đã xếp lịch', RUNNING:'Đang chạy', PAUSING:'Đang chờ worker dừng',
    PAUSED:'Đã tạm dừng', PAUSED_RESTART:'Server đã khởi động lại — cần kiểm tra',
    NEEDS_ATTENTION:'Cần xử lý / đối soát', CANCELLING:'Đang hủy — chờ worker kết thúc',
    CANCELLED:'Đã hủy lịch chạy', EXPIRED:'Đã hết khung giờ', COMPLETED:'Đã thực thi xong hàng đợi',
    FINISHED_WITH_ISSUES:'Hàng đợi kết thúc, có việc chưa thành công'};
  const outcomes = {VERIFIED:'Đã xác minh hậu điều kiện', EXECUTION_COMPLETED_UNVERIFIED:'Đã chạy xong — chưa xác minh mục tiêu',
    UNKNOWN:'Kết quả chưa rõ', BLOCKED:'Đang chờ xác nhận / thao tác người dùng', PAUSED:'Chưa chạy / tạm dừng',
    FAILED:'Thất bại', CANCELLED:'Đã hủy', READY:'Sẵn sàng', PENDING:'Đang chờ', RUNNING:'Đang chạy'};
  const criterionLabels = {file_exists:'File tồn tại',json_fields:'JSON có các trường bắt buộc',text_sections:'Văn bản có các tiêu đề Markdown'};
  const goalLabels = {MET:'Đạt tiêu chí đã duyệt',NOT_MET:'Chưa đạt tiêu chí',INCONCLUSIVE:'Chưa thể kết luận',
    NOT_CONFIGURED:'Chưa có tiêu chí xác minh mục tiêu',PENDING:'Chưa kiểm tra xong',UNKNOWN:'Kết quả chưa rõ — cần đối soát'};
  const reviewLabels = {ACCEPTED:'Đã chấp nhận',NEEDS_CHANGES:'Cần chỉnh sửa'};
  const reasonLabels = {FILE_OBSERVED:'Đã đọc file',FILE_NOT_FOUND_OR_NOT_REGULAR:'Không tìm thấy file thông thường',
    ARTIFACT_TOO_LARGE:'File vượt giới hạn kiểm tra 100 KB',ARTIFACT_CHANGED_DURING_READ:'File thay đổi trong lúc kiểm tra',
    READ_UNAVAILABLE:'Chưa đọc được đầu ra',READ_NOT_PERMITTED:'Chưa có quyền đọc đầu ra',EXPECTED_UTF8_TEXT:'Nội dung không phải văn bản UTF-8',
    INVALID_JSON:'JSON không hợp lệ',JSON_FIELDS_PRESENT:'Đủ các trường yêu cầu',JSON_FIELDS_MISSING:'Thiếu trường yêu cầu hoặc không phải JSON object',
    TEXT_SECTIONS_PRESENT:'Đủ các tiêu đề yêu cầu',TEXT_SECTIONS_MISSING:'Thiếu tiêu đề yêu cầu',VERIFICATION_NOT_COMPLETED:'Chưa có bằng chứng kiểm tra hợp lệ'};
  const element = (tag, value) => { const node=document.createElement(tag); if (value !== undefined) node.textContent=value; return node; };
  function button(label, action, disabled=false) {
    const node=element('button',label);node.type='button';node.className='btn btn-secondary';node.disabled=disabled;
    node.addEventListener('click',action);return node;
  }
  async function request(path, method='GET', body=null) {
    const controller = new AbortController();
    const deadline = setTimeout(() => controller.abort(), method === 'GET' ? 10000 : 90000);
    try {
      const result = await apiReq(path, method, body, controller.signal);
      if (!result.ok) {
        const detail = result.data?.detail;
        throw Object.assign(new Error(typeof detail === 'string' ? detail : detail?.message || `HTTP ${result.status}`), {status:result.status});
      }
      return result.data;
    } finally { clearTimeout(deadline); }
  }
  function savePending(value) {
    pending = value;
    if (value) sessionStorage.setItem('aura.night.pending', JSON.stringify(value));
    else sessionStorage.removeItem('aura.night.pending');
    $('nightRetry').hidden = !value;
    $('nightCreate').disabled = !!value;
  }
  function render(batch) {
    last = batch; batchId = batch.batch_id;
    sessionStorage.setItem('aura.night.batch', batchId);
    text('nightState', (labels[batch.status] || batch.status) +
      (batch.worker_active ? ' · Worker vẫn đang hoạt động.' : '') +
      (batch.effect_uncertain ? ' · Tác động chưa rõ; cần đối soát trước khi kết luận đã dừng.' : ''));
    text('nightProgress', [batch.title, `ID: ${batchId}`,
      `${new Date(batch.not_before*1000).toLocaleString()} → ${new Date(batch.ends_at*1000).toLocaleString()}`,
      batch.reason || '', ...batch.tasks.map((task, i) =>
        `${i+1}. ${task.goal}\n   ${outcomes[task.outcome] || task.outcome} · ${task.completed_steps}/${task.total_steps} bước · ${task.attempts} lần thử\n   ${task.task_id}${task.recovery_state ? ' · '+task.recovery_state : ''}`)
    ].filter(Boolean).join('\n'));
    $('nightPause').disabled = !['RUNNING','SCHEDULED'].includes(batch.status);
    $('nightCancel').disabled = !['RUNNING','SCHEDULED','PAUSING','PAUSED','PAUSED_RESTART','NEEDS_ATTENTION'].includes(batch.status);
    $('nightResume').disabled = !['PAUSED','PAUSED_RESTART','NEEDS_ATTENTION'].includes(batch.status) || batch.worker_active || batch.effect_uncertain;
    $('nightReport').disabled = false;
    renderResults(batch);
    $('nightConfirmations').replaceChildren();
    for (const task of batch.tasks.filter(t=>t.status==='WAITING' && t.recovery_state==='WAITING_FOR_CONFIRMATION')) {
      const button=document.createElement('button'); button.type='button'; button.className='btn btn-secondary';
      button.textContent='Kiểm tra xác nhận: '+task.goal;
      button.addEventListener('click',()=>inspectConfirmation(task.task_id));
      $('nightConfirmations').append(button);
    }
    if (active(batch)) schedule();
    else if (timer) { clearTimeout(timer); timer = null; }
  }
  function schedule() {
    if (!timer) timer = setTimeout(() => { timer = null; poll(); }, 1000);
  }
  async function poll() {
    if (polling || !batchId) return;
    polling = true;
    const selected = batchId;
    try {
      const state = await request(`${root}/batches/${encodeURIComponent(selected)}`);
      if (batchId === selected) render(state);
    } catch (_) {
      text('nightState','Mất kết nối — chưa biết trạng thái server. Không tự tạo hoặc chạy lại batch.');
      schedule();
    } finally {
      polling = false;
      if (batchId !== selected) poll();
    }
  }
  async function prepared() {
    const data = await request(`${root}/prepared`);
    const selected = new Set([...$('nightPrepared').querySelectorAll('input:checked')].map(x => x.value));
    $('nightPrepared').replaceChildren();
    for (const task of data.tasks) {
      const row = document.createElement('label'); row.style.display = 'block';
      const check = document.createElement('input'); check.type = 'checkbox'; check.value = task.task_id;
      check.checked = selected.has(task.task_id);
      row.append(check, document.createTextNode(` ${task.goal} (${task.steps} bước) · ${task.task_id}`));
      $('nightPrepared').append(row);
      if (task.acceptance_criteria?.length) {
        const details=element('details');details.append(element('summary','Tiêu chí đã chuẩn bị'));
        for (const criterion of task.acceptance_criteria) details.append(element('p',
          `${criterion.label} · ${criterionLabels[criterion.kind] || criterion.kind}\n${criterion.path}`+
          (criterion.required.length ? '\nYêu cầu: '+criterion.required.join(', ') : '')));
        $('nightPrepared').append(details);
      }
    }
    if (!data.tasks.length) text('nightPrepared','Chưa có task đã chuẩn bị ngoài batch.');
  }
  async function connect() {
    if (!getToken()) { text('nightReadiness','Nhập Bearer token của server trước.'); return; }
    try {
      const readiness = await request(`${root}/readiness`);
      text('nightReadiness', readiness.ready ? 'Scheduler đang chạy · tối đa 50 task, 12 giờ.' :
        'Scheduler chưa sẵn sàng: '+readiness.reason+'. Xem runbook để bật daemon rồi restart.');
      text('nightAcceptanceState',readiness.acceptance_available ? 'Có thể kiểm tra đầu ra trong thư mục được cấp quyền đọc.' :
        'Kiểm tra đầu ra chưa sẵn sàng. Xem runbook để cấp quyền đọc và bật verifier trước khi thêm tiêu chí.');
      await prepared();
      const data = await request(`${root}/batches`);
      $('nightHistory').replaceChildren();
      const empty = document.createElement('option'); empty.value=''; empty.textContent='Chọn batch'; $('nightHistory').append(empty);
      for (const batch of data.batches) {
        const option = document.createElement('option'); option.value=batch.batch_id;
        option.textContent=`${batch.title} · ${labels[batch.status] || batch.status} · ${batch.batch_id}`;
        $('nightHistory').append(option);
      }
      if (!batchId && data.batches.length) batchId=data.batches[0].batch_id;
      if (batchId) { $('nightHistory').value=batchId; await poll(); }
    } catch (error) { text('nightReadiness','Không kết nối được: '+error.message); }
  }
  async function prepare() {
    if (writing) return;
    const goal = $('nightGoal').value.trim(); if (!goal) { text('nightPrepareState','Nhập mục tiêu cụ thể.'); return; }
    writing=true; $('nightPrepare').disabled=true;
    text('nightPrepareState','Đang chuẩn bị — chưa thực thi.');
    try {
      const body={goal, defer_execution:true};
      const criteria=readCriteria();
      if (criteria.length) body.acceptance_criteria=criteria;
      if ($('nightSteps').value.trim()) {
        body.steps=JSON.parse($('nightSteps').value);
        if (!Array.isArray(body.steps)) throw new Error('Các bước phải là một mảng JSON.');
      }
      const task=await request('/api/agent/tasks','POST',body);
      text('nightPrepareState',task.status === 'PAUSED' ? `Đã chuẩn bị ${task.task_id}; chưa chạy.` :
        `Task ${task.task_id}: ${task.status}. Cần xử lý qua API task trước khi xếp lịch.`);
      await prepared();
    } catch (error) {
      text('nightPrepareState','Chưa xác nhận được việc chuẩn bị: '+error.message+'. Tải lại danh sách trước khi gửi thêm.');
    } finally { writing=false; $('nightPrepare').disabled=false; }
  }
  async function submit(body) {
    try {
      const state=await request(`${root}/batches`,'POST',body);
      savePending(null); render(state); await prepared();
    } catch (error) {
      if ([409,422].includes(error.status)) {
        savePending(null);
        text('nightState','Server từ chối xếp lịch: '+error.message+'. Tải lại hàng đợi và sửa lựa chọn.');
        return;
      }
      // A lost response is not permission to submit a different request.
      text('nightState','Chưa xác nhận được yêu cầu: '+error.message+'. Kiểm tra lại cùng mã yêu cầu.');
    }
  }
  async function create() {
    if (writing || pending) return;
    const task_ids=[...$('nightPrepared').querySelectorAll('input:checked')].map(x=>x.value);
    const start=$('nightStart').value ? new Date($('nightStart').value).getTime()/1000 : Date.now()/1000;
    const hours=Number($('nightHours').value), title=$('nightTitle').value.trim();
    if (!task_ids.length || !title || !Number.isFinite(start) || !Number.isFinite(hours) || hours<=0 || hours>12) {
      text('nightState','Chọn task, tên batch và thời lượng lớn hơn 0 đến 12 giờ.'); return;
    }
    writing=true;
    const body={task_ids,title,not_before:start,ends_at:start+hours*3600,client_request_id:crypto.randomUUID()};
    savePending(body);
    try { await submit(body); } finally { writing=false; }
  }
  async function command(action) {
    if (writing || !batchId) return;
    writing=true;
    text('nightState',action==='resume' ? 'Đang gửi yêu cầu tiếp tục…' : 'Đang gửi yêu cầu dừng…');
    try { render(await request(`${root}/batches/${encodeURIComponent(batchId)}/${action}`,'POST')); }
    catch (error) { text('nightState','Chưa xác nhận server xử lý lệnh: '+error.message+'. Trạng thái chưa rõ.'); schedule(); }
    finally { writing=false; }
  }
  async function download() {
    if (!batchId) return;
    try {
      const report=await request(`${root}/batches/${encodeURIComponent(batchId)}/report`);
      const url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));
      const link=document.createElement('a'); link.href=url; link.download=`${batchId}-report.json`; link.click();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
    } catch (error) { text('nightState','Không tải được báo cáo: '+error.message); }
  }
  async function inspectConfirmation(taskId) {
    try {
      const confirmations=await request(`/api/agent/tasks/${encodeURIComponent(taskId)}/confirmations`);
      $('nightConfirmations').replaceChildren();
      for (const confirmation of confirmations.filter(c=>c.status==='PENDING')) {
        const detail=document.createElement('pre'); detail.style.whiteSpace='pre-wrap';
        detail.textContent=JSON.stringify(confirmation,null,2); $('nightConfirmations').append(detail);
        if (confirmation.tool==='engineering.apply_patch') {
          try {
            const patch=JSON.parse(confirmation.arguments.patch_json);
            for (const file of patch.files) {
              const section=element('details');section.open=true;
              section.append(element('summary',file.path+' · SHA-256 '+file.new_sha256));
              const source=element('pre',file.content);source.style.whiteSpace='pre-wrap';source.style.overflowWrap='anywhere';
              section.append(source);$('nightConfirmations').append(section);
            }
          } catch (_) { $('nightConfirmations').append(element('p','Không đọc được bản vá. Hãy từ chối và chuẩn bị lại.'));continue; }
        }
        for (const [decision,label] of [['APPROVED','Chấp thuận thao tác'],['REJECTED','Từ chối']]) {
          const button=document.createElement('button'); button.className='btn btn-secondary'; button.textContent=label;
          button.addEventListener('click',async()=>{
            if (writing) return; writing=true; button.disabled=true;
            try {
              await request(`/api/agent/tasks/${encodeURIComponent(taskId)}/confirm`,'POST',{
                confirmation_id:confirmation.confirmation_id,decision,decision_by:'console_operator'});
              await poll();
              text('nightState','Đã ghi quyết định. Chọn tiếp tục batch khi cậu sẵn sàng.');
            } catch (error) { text('nightState','Chưa ghi được quyết định: '+error.message); }
            finally { writing=false; button.disabled=false; }
          });
          $('nightConfirmations').append(button);
        }
      }
    } catch (error) { text('nightState','Chưa đọc được xác nhận: '+error.message); }
  }
  function addCriterion() {
    if ($('nightCriteria').children.length>=5) return;
    const row=element('fieldset');row.dataset.criterionId='output_'+crypto.randomUUID().slice(0,8);
    row.append(element('legend','Điều kiện đầu ra'));
    const label=element('input');label.maxLength=160;label.required=true;
    const kind=element('select');
    for (const [value,name] of Object.entries(criterionLabels)) {
      const option=element('option',name);option.value=value;kind.append(option);
    }
    const path=element('input');path.maxLength=2000;path.required=true;path.placeholder='Đường dẫn file cụ thể';
    const required=element('textarea');required.rows=3;required.maxLength=4020;required.disabled=true;
    required.placeholder='Mỗi trường JSON hoặc tiêu đề trên một dòng';
    for (const [name,input] of [['Tên tiêu chí',label],['Cách kiểm tra',kind],['File đầu ra',path],['Các mục bắt buộc',required]]) {
      const field=element('label',name+' ');field.className='night-criterion-field';field.append(input);row.append(field);
    }
    kind.addEventListener('change',()=>{required.disabled=kind.value==='file_exists';});
    row.append(button('Bỏ tiêu chí',()=>{row.remove();$('nightAddCriterion').disabled=false;}));
    $('nightCriteria').append(row);$('nightAddCriterion').disabled=$('nightCriteria').children.length>=5;
    $('nightAcceptance').open=true;label.focus();
  }
  function readCriteria() {
    return [...$('nightCriteria').children].map(row=>{
      const [label,kind,path,required]=row.querySelectorAll('input,select,textarea');
      if (!label.value.trim() || !path.value.trim()) throw new Error('Điền tên tiêu chí và đường dẫn đầu ra.');
      const values=kind.value==='file_exists' ? [] : required.value.split(/\r?\n/).map(v=>v.trim()).filter(Boolean);
      if (kind.value!=='file_exists' && !values.length) throw new Error('Điền các mục cần kiểm tra, mỗi mục một dòng.');
      return {id:row.dataset.criterionId,label:label.value.trim(),kind:kind.value,path:path.value.trim(),required:values};
    });
  }
  function renderResults(batch) {
    const summary=batch.review_summary;
    text('nightReviewSummary',summary ? `${summary.total} công việc · ${summary.criteria_met} đạt tiêu chí · ${summary.criteria_not_met} chưa đạt · ${summary.needs_review} cần duyệt · ${summary.unresolved} kết quả chưa rõ · ${summary.blocked} đang chờ` : 'Đang tải kết quả.');
    $('nightReviewRetry').hidden=!pendingReview;
    $('nightResults').replaceChildren();
    for (const task of batch.tasks) {
      const card=element('article');card.className='night-result';
      card.append(element('h4',task.goal),element('p','Thực thi: '+(outcomes[task.outcome] || task.outcome)));
      const verification=task.goal_verification || {status:'NOT_CONFIGURED',criteria:[]};
      card.append(element('p',goalLabels[verification.status] || verification.status));
      if (verification.criteria.length) card.append(element('p','Kết luận chỉ áp dụng cho các tiêu chí đã duyệt.'));
      for (const criterion of verification.criteria) {
        const detail=element('p',`${criterion.label}: ${goalLabels[criterion.status] || criterion.status} · ${reasonLabels[criterion.reason] || criterion.reason}`);
        if (criterion.observed_at) detail.append(document.createTextNode(' · '+criterion.observed_at));
        if (criterion.artifact) detail.append(element('small',`\n${criterion.artifact.name} · ${criterion.artifact.bytes} bytes · SHA-256 ${criterion.artifact.sha256}`));
        if (criterion.snapshot_available) detail.append(button('Tải bản đã kiểm tra',()=>downloadArtifact(batch.batch_id,task.task_id,criterion.id)));
        card.append(detail);
      }
      if (task.operator_review) card.append(element('p',
        `Quyết định: ${reviewLabels[task.operator_review.decision] || task.operator_review.decision} · ${task.operator_review.created_at} · ${task.operator_review.note || ''}`));
      const key=batch.batch_id+':'+task.task_id;
      const note=element('textarea');note.rows=2;note.maxLength=1000;note.placeholder='Ghi chú duyệt (tùy chọn)';
      note.value=reviewDrafts.get(key)||'';note.setAttribute('aria-label','Ghi chú duyệt: '+task.goal);
      note.addEventListener('input',()=>reviewDrafts.set(key,note.value));card.append(note);
      const settled=!task.worker_active && task.outcome!=='UNKNOWN' && ['COMPLETED','FAILED','CANCELLED'].includes(task.status);
      card.append(button('Chấp nhận kết quả',()=>review(batch.batch_id,task.task_id,'ACCEPTED',note.value),writing || !!pendingReview || !settled || task.status!=='COMPLETED'),
        button('Yêu cầu chỉnh sửa',()=>review(batch.batch_id,task.task_id,'NEEDS_CHANGES',note.value),writing || !!pendingReview || !settled));
      const history=element('pre');history.style.whiteSpace='pre-wrap';
      card.append(button('Lịch sử duyệt',async()=>{
        try { const data=await request(`${root}/batches/${encodeURIComponent(batch.batch_id)}/tasks/${encodeURIComponent(task.task_id)}/reviews`);
          history.textContent=data.reviews.length ? data.reviews.map(r=>`${r.created_at} · ${r.actor} · ${reviewLabels[r.decision] || r.decision}\n${r.note || ''}`).join('\n\n') : 'Chưa có quyết định.';
        } catch(error) { history.textContent='Chưa tải được lịch sử: '+error.message; }
      }),history);
      if (task.outcome==='UNKNOWN') {
        const recovery=element('div');
        card.append(button('Kiểm tra đối soát',()=>inspectRecovery(task,recovery)),recovery);
      }
      $('nightResults').append(card);
    }
  }
  function saveReview(value) {
    pendingReview=value;
    if (value) sessionStorage.setItem('aura.night.review.pending',JSON.stringify(value));
    else sessionStorage.removeItem('aura.night.review.pending');
    $('nightReviewRetry').hidden=!value;
  }
  async function review(selected,taskId,decision,note) {
    if (writing || pendingReview) return;
    saveReview({batch_id:selected,task_id:taskId,body:{client_request_id:crypto.randomUUID(),decision,note}});
    await submitReview();
  }
  async function submitReview() {
    if (writing || !pendingReview) return;
    const saved=pendingReview;writing=true;if(last)renderResults(last);
    try {
      await request(`${root}/batches/${encodeURIComponent(saved.batch_id)}/tasks/${encodeURIComponent(saved.task_id)}/review`,'POST',saved.body);
      saveReview(null);text('nightReviewMessage','Đã lưu quyết định. Kết quả xác minh và lịch chạy được giữ nguyên.');
      await poll();
    } catch(error) {
      if ([404,409,422].includes(error.status)) { saveReview(null);text('nightReviewMessage','Chưa lưu quyết định: '+error.message); }
      else text('nightReviewMessage','Chưa rõ quyết định đã được lưu. Kiểm tra lại cùng mã yêu cầu.');
    } finally { writing=false;if(last)renderResults(last); }
  }
  async function downloadArtifact(selected,taskId,criterionId) {
    try {
      const snapshot=await request(`${root}/batches/${encodeURIComponent(selected)}/tasks/${encodeURIComponent(taskId)}/artifacts/${encodeURIComponent(criterionId)}`);
      const bytes=Uint8Array.from(atob(snapshot.content_base64),c=>c.charCodeAt(0));
      const url=URL.createObjectURL(new Blob([bytes],{type:'application/octet-stream'}));
      const link=element('a');link.href=url;link.download=snapshot.name.replace(/[\\/\x00-\x1f]/g,'_');link.click();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
    } catch(error) { text('nightReviewMessage','Chưa tải được bản đầu ra: '+error.message); }
  }
  async function inspectRecovery(task,container) {
    container.replaceChildren();
    try {
      const state=await request(`/api/agent/tasks/${encodeURIComponent(task.task_id)}/recovery`);
      container.append(element('p',task.worker_active || state.worker_active ?
        'Executor vẫn đang hoạt động. Chờ thao tác kết thúc trước khi ghi nhận đối soát.' :
        'Kiểm tra từng bước chưa rõ bằng bằng chứng độc lập trước khi kết luận.'));
      for (const item of state.steps.filter(s=>s.status==='UNKNOWN')) {
        container.append(element('p',`Bước ${item.step_id} · kết quả chưa rõ`));
      }
      const reference=element('input');reference.maxLength=500;reference.placeholder='Nguồn bằng chứng độc lập / mã tham chiếu';
      reference.setAttribute('aria-label','Tham chiếu bằng chứng đối soát');
      const verdict=element('select');verdict.setAttribute('aria-label','Kết luận đối soát');
      for(const [value,label] of [['','Chọn kết luận từ bằng chứng'],['true','Đã xác minh tác động thành công'],['false','Đã xác minh tác động thất bại']]) {
        const option=element('option',label);option.value=value;verdict.append(option);
      }
      const step=element('select');step.setAttribute('aria-label','Bước chưa rõ cần đối soát');
      for(const item of state.steps.filter(s=>s.status==='UNKNOWN')) { const option=element('option',item.step_id);option.value=item.step_id;step.append(option); }
      container.append(element('p','Chỉ ghi kết luận sau khi đã quan sát độc lập. Không chạy lại thao tác để kiểm tra. Đối soát không tự tiếp tục batch.'),reference,verdict,step,
        button('Ghi nhận bằng chứng đối soát',async()=>{
          if(writing || !reference.value.trim() || !verdict.value || !step.value) { text('nightReviewMessage','Chọn bước, kết luận và nguồn bằng chứng trước.');return; }
          writing=true;
          try {
            const ok=verdict.value==='true';
            await request(`/api/agent/tasks/${encodeURIComponent(task.task_id)}/settle`,'POST',{
              step_id:step.value,ok,evidence:[{kind:'OBSERVATION',source:'console_operator',reference:reference.value.trim(),verified:ok}]});
            text('nightReviewMessage','Đã đối soát bằng chứng. Quyết định tiếp tục batch là thao tác riêng.');await poll();
          } catch(error) { text('nightReviewMessage','Chưa xác nhận được đối soát: '+error.message+'. Tải lại trạng thái trước khi thao tác tiếp.'); }
          finally {writing=false;}
        },task.worker_active || state.worker_active || !step.options.length));
    } catch(error) { container.append(element('p','Chưa tải được trạng thái đối soát: '+error.message)); }
  }
  $('nightAddCriterion').addEventListener('click',addCriterion);
  $('nightReviewRetry').addEventListener('click',submitReview);
  $('nightConnect').addEventListener('click',connect);
  $('nightPrepare').addEventListener('click',prepare);
  $('nightCreate').addEventListener('click',create);
  $('nightPause').addEventListener('click',()=>command('pause'));
  $('nightResume').addEventListener('click',()=>command('resume'));
  $('nightCancel').addEventListener('click',()=>command('cancel'));
  $('nightReport').addEventListener('click',download);
  $('nightHistory').addEventListener('change',()=>{ if ($('nightHistory').value) { batchId=$('nightHistory').value; poll(); } });
  $('nightRetry').addEventListener('click',async()=>{
    if (writing || !pending) return; writing=true;
    try { await submit(pending); } finally { writing=false; }
  });
  const templates=element('details'); templates.id='nightTemplates'; templates.append(element('summary','Mẫu công việc dự án'));
  const templateState=element('p','Chuẩn bị công việc đang tạm dừng, sau đó chọn vào lịch chạy.');
  const choices=element('div'); templates.append(templateState,choices);
  $('nightPrepared').parentElement.before(templates);
  templates.addEventListener('toggle',async()=>{
    if(!templates.open || choices.childElementCount) return;
    try {
      const data=await request(`${root}/templates`);
      for(const item of data.templates) choices.append(button(item.title,async()=>{
        if(writing)return; writing=true;
        try {
          const result=await request(`${root}/templates/prepare`,'POST',{template_id:item.id,budget_seconds:1800});
          templateState.textContent=`Đã chuẩn bị ${result.task_id}. Chọn công việc bên dưới để xếp lịch.`;
          await prepared();
        } catch(error) { templateState.textContent='Chưa chuẩn bị được: '+error.message; }
        finally { writing=false; }
      }));
    } catch(error) { templateState.textContent='Chưa tải được mẫu: '+error.message; }
  });
  const engineering=element('details');engineering.id='nightEngineering';
  engineering.append(element('summary','Viết test, sửa mã hoặc tối ưu dự án'));
  engineering.append(element('p','Chọn tối đa 8 tệp nguồn và 8 tệp đích trong thư mục đã cấp quyền. Aura tạo đề xuất trước; bản vá và lệnh kiểm tra cần duyệt riêng. Tệp gốc được sao lưu trước khi ghi.'));
  const engineeringFields=[['nightProjectRoot','Thư mục dự án (đường dẫn tuyệt đối)','input'],
    ['nightSources','Tệp nguồn (mỗi dòng một đường dẫn tương đối)','textarea'],
    ['nightDestinations','Tệp được phép sửa hoặc tạo (mỗi dòng một đường dẫn tương đối)','textarea'],
    ['nightObjective','Mục tiêu và tiêu chí kiểm tra','textarea']];
  for(const [id,title,tag] of engineeringFields) {
    const label=element('label',title),input=element(tag);input.id=id;label.htmlFor=id;
    if(tag==='textarea')input.rows=3;
    input.style.width='100%';input.style.boxSizing='border-box';input.maxLength=id==='nightObjective'?2000:4000;
    engineering.append(label,input);
  }
  const modeLabel=element('label','Loại công việc'),mode=element('select');mode.id='nightEngineeringMode';modeLabel.htmlFor=mode.id;
  for(const [value,label] of [['tests','Viết test'],['refactor','Cải tiến mã'],['optimize','Tối ưu (cần lệnh benchmark)']]) {
    const option=element('option',label);option.value=value;mode.append(option);
  }
  const engineeringState=element('p','Chưa chuẩn bị.');engineeringState.setAttribute('role','status');
  const engineeringPrepare=button('Chuẩn bị đề xuất',async()=>{
    if(writing)return;
    const lines=id=>$(id).value.split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
    const body={project_root:$('nightProjectRoot').value.trim(),sources:lines('nightSources'),destinations:lines('nightDestinations'),objective:$('nightObjective').value.trim(),mode:mode.value,budget_seconds:1800};
    if(!body.project_root || !body.objective || !body.sources.length || body.sources.length>8 || !body.destinations.length || body.destinations.length>8) {
      engineeringState.textContent='Nhập thư mục, mục tiêu và từ 1 đến 8 tệp cho mỗi danh sách.';return;
    }
    writing=true;engineeringPrepare.disabled=true;
    try {
      const result=await request(`${root}/engineering/prepare`,'POST',body);
      engineeringState.textContent=`Đã chuẩn bị ${result.task_id}; chưa chạy. Chọn công việc bên dưới để xếp lịch.`;
      await prepared();
    } catch(error) { engineeringState.textContent='Chưa xác nhận được việc chuẩn bị: '+error.message+'. Tải lại danh sách trước khi gửi thêm.'; }
    finally { writing=false;engineeringPrepare.disabled=false; }
  });engineeringPrepare.id='nightEngineeringPrepare';
  engineering.append(modeLabel,mode,engineeringPrepare,engineeringState);templates.after(engineering);
  const hygiene=element('details');hygiene.id='nightFileHygiene';hygiene.append(element('summary','Lên lịch sắp xếp tệp'));
  const hygieneLabel=element('label','Thư mục cần sắp xếp (đã cấp quyền đọc và ghi)'),hygieneDirectory=element('input');
  hygieneDirectory.id='nightHygieneDirectory';hygieneDirectory.maxLength=500;hygieneLabel.htmlFor=hygieneDirectory.id;
  hygieneDirectory.style.width='100%';hygieneDirectory.style.boxSizing='border-box';
  const hygieneState=element('p','Aura tạo danh sách di chuyển trước, chờ duyệt từng kế hoạch. Không ghi đè hoặc xóa tệp. Manifest khôi phục được lưu trong thư mục đã chọn.');
  hygieneState.setAttribute('role','status');
  const hygienePrepare=button('Chuẩn bị sắp xếp',async()=>{
    if(writing || !hygieneDirectory.value.trim())return;
    writing=true;hygienePrepare.disabled=true;
    try {
      const result=await request(`${root}/file-hygiene/prepare`,'POST',{directory:hygieneDirectory.value.trim(),budget_seconds:600});
      hygieneState.textContent=`Đã chuẩn bị ${result.task_id}; chưa chạy. Chọn công việc bên dưới để xếp lịch.`;await prepared();
    } catch(error) { hygieneState.textContent='Chưa xác nhận được: '+error.message+'. Tải lại danh sách trước khi gửi thêm.'; }
    finally {writing=false;hygienePrepare.disabled=false;}
  });hygienePrepare.id='nightHygienePrepare';hygiene.append(hygieneLabel,hygieneDirectory,hygienePrepare,hygieneState);engineering.after(hygiene);
  savePending(pending);
  $('nightReviewRetry').hidden=!pendingReview;
  if (batchId && getToken()) poll();
  window.AuraOvernight={connect, hasSession:()=>!!last && active(last), stop:()=>command('pause')};
})();
