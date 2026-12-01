/* Fake APIs and scratch snapshots only. Executed in a fresh headless Chrome profile. */
(async () => {
  const cases=[], calls=[], $=id=>document.getElementById(id), wait=ms=>new Promise(r=>setTimeout(r,ms));
  const assert=(name,condition)=>{if(!condition)throw new Error(name);cases.push(name);};
  const clone=value=>JSON.parse(JSON.stringify(value));
  let lost=true, reviews=[], preparing=null;
  const verification={status:'NOT_MET',scope:'DECLARED_CRITERIA_ONLY',criteria:[{
    id:'artifact',label:'<svg onload="window.__reviewXss=true">',kind:'json_fields',status:'NOT_MET',
    reason:'JSON_FIELDS_MISSING',observed_at:'2026-10-29T09:00:00',snapshot_available:true,
    artifact:{name:'report.json',bytes:2,sha256:'fixture-digest'}}]};
  const task={task_id:'results-task',goal:'<img src=x onerror="window.__reviewXss=true">',status:'COMPLETED',
    outcome:'EXECUTION_COMPLETED_UNVERIFIED',worker_active:false,completed_steps:2,total_steps:2,attempts:2,
    goal_verification:verification,operator_review:null};
  const batch={batch_id:'results-batch',title:'Results',not_before:1,ends_at:2,status:'COMPLETED',
    worker_active:false,effect_uncertain:false,tasks:[task],review_summary:{total:1,criteria_met:0,criteria_not_met:1,needs_review:1,unresolved:0,blocked:0}};
  window.apiReq=async(path,method='GET',body)=>{
    calls.push({path,method,body:body?clone(body):null});
    const ok=data=>({ok:true,status:200,data:clone(data)});
    if(path.endsWith('/readiness'))return ok({ready:true,acceptance_available:true});
    if(path.endsWith('/prepared'))return ok({tasks:[]});
    if(path==='/api/agent/tasks'&&method==='POST'){preparing=clone(body);return ok({task_id:'new-task',status:'PAUSED'});}
    if(path.endsWith('/batches'))return ok({batches:[batch]});
    if(path.endsWith('/results-batch'))return ok(batch);
    if(path.endsWith('/review')){
      if(!reviews.length){task.operator_review={...body,review_id:'review-one',actor:'authenticated_operator',created_at:'2026-10-29T09:01:00'};reviews.push(task.operator_review);}
      if(lost){lost=false;throw new Error('Simulated lost review response');}
      return ok(task.operator_review);
    }
    if(path.endsWith('/reviews'))return ok({reviews});
    if(path.endsWith('/artifacts/artifact'))return ok({name:'report.json',content_base64:'e30=',sha256:'fixture-digest',bytes:2});
    if(path.endsWith('/recovery'))return ok({task_id:task.task_id,worker_active:task.worker_active,next_action:'RECONCILE_WITH_EVIDENCE',steps:[{step_id:'unknown-step',status:'UNKNOWN'}]});
    throw new Error('Unexpected fake API '+path);
  };
  $('authToken').value='public-morning-review-test-token';$('overnightPanel').open=true;
  await AuraOvernight.connect();
  assert('execution completion is separate from unmet criteria',$('nightResults').textContent.includes('Chưa đạt tiêu chí'));
  assert('criterion and goal text are inert',!window.__reviewXss&&!$('nightResults').querySelector('img,svg'));
  assert('morning summary shows outstanding review',$('nightReviewSummary').textContent.includes('1 cần duyệt'));
  $('nightAddCriterion').click();
  const fields=$('nightCriteria').querySelectorAll('input,select,textarea');
  fields[0].value='Output document';fields[1].value='json_fields';fields[1].dispatchEvent(new Event('change'));
  fields[2].value='C:/scratch/report.json';fields[3].value='summary\nsources';
  $('nightGoal').value='Prepare report';$('nightSteps').value='[{"tool":"fixture.write","arguments":{}}]';
  $('nightPrepare').click();await wait(40);
  assert('preparation submits explicit criteria without execution',preparing?.defer_execution===true&&preparing.acceptance_criteria[0].required.join(',')==='summary,sources');
  assert('preparation does not schedule a batch',!calls.some(c=>c.method==='POST'&&c.path.endsWith('/batches')));
  const reviewButton=[...$('nightResults').querySelectorAll('button')].find(b=>b.textContent==='Chấp nhận kết quả');
  reviewButton.click();await wait(40);
  const pending=JSON.parse(sessionStorage.getItem('aura.night.review.pending'));
  assert('lost review response retains exact request identity',pending?.body.client_request_id&& !$('nightReviewRetry').hidden);
  assert('pending review blocks changed decisions',[...$('nightResults').querySelectorAll('button')].filter(b=>['Chấp nhận kết quả','Yêu cầu chỉnh sửa'].includes(b.textContent)).every(b=>b.disabled));
  $('nightReviewRetry').click();await wait(60);
  const posts=calls.filter(c=>c.path.endsWith('/review'));
  assert('review retry reuses identical payload',posts.length===2&&JSON.stringify(posts[0])===JSON.stringify(posts[1]));
  assert('review clears pending after acknowledgement',!sessionStorage.getItem('aura.night.review.pending'));
  assert('manual acceptance does not rewrite criteria',$('nightResults').textContent.includes('Chưa đạt tiêu chí')&&$('nightResults').textContent.includes('Đã chấp nhận'));
  assert('review never resumes execution',!calls.some(c=>c.path.endsWith('/resume')||c.path.endsWith('/settle')));
  [...$('nightResults').querySelectorAll('button')].find(b=>b.textContent==='Lịch sử duyệt').click();await wait(30);
  assert('audit history identifies operator',$('nightResults').textContent.includes('authenticated_operator'));
  let downloaded=null;
  const original=HTMLAnchorElement.prototype.click;
  HTMLAnchorElement.prototype.click=function(){downloaded=this.download;};
  [...$('nightResults').querySelectorAll('button')].find(b=>b.textContent==='Tải bản đã kiểm tra').click();await wait(40);
  HTMLAnchorElement.prototype.click=original;
  assert('snapshot downloads through authenticated API',calls.some(c=>c.path.endsWith('/artifacts/artifact'))&&downloaded==='report.json');
  task.status='UNKNOWN';task.outcome='UNKNOWN';task.goal_verification.status='UNKNOWN';task.worker_active=true;batch.worker_active=true;batch.effect_uncertain=true;
  await AuraOvernight.connect();
  assert('unknown effect cannot be approved',[...$('nightResults').querySelectorAll('button')].filter(b=>['Chấp nhận kết quả','Yêu cầu chỉnh sửa'].includes(b.textContent)).every(b=>b.disabled));
  assert('reconciliation is available without claiming completion',$('nightResults').textContent.includes('Kiểm tra đối soát'));
  [...$('nightResults').querySelectorAll('button')].find(b=>b.textContent==='Kiểm tra đối soát').click();await wait(30);
  assert('active executor disables settlement',[...$('nightResults').querySelectorAll('button')].find(b=>b.textContent==='Ghi nhận bằng chứng đối soát')?.disabled===true);
  const right=$('overnightPanel').getBoundingClientRect().right;
  assert('review controls fit the panel',[...$('nightResults').querySelectorAll('button,textarea')].every(n=>n.getBoundingClientRect().right<=right));
  $('nightReviewHeading').scrollIntoView();
  return {passed:cases.length,cases,synthetic_api:true,physical_acceptance:false};
})()
