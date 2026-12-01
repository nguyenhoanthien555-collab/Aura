/* A real page navigation restores the pending review; the APIs remain explicit fakes. */
(async()=>{
  const $=id=>document.getElementById(id),wait=ms=>new Promise(r=>setTimeout(r,ms)),cases=[],calls=[];
  const assert=(name,condition)=>{if(!condition)throw new Error(name);cases.push(name);};
  const restored=new URLSearchParams(location.search).get('phase')==='restored';
  const stored=JSON.parse(sessionStorage.getItem('fixture.review.saved')||'null');
  const task={task_id:'refresh-task',goal:'Refresh review fixture',status:'COMPLETED',outcome:'EXECUTION_COMPLETED_UNVERIFIED',
    worker_active:false,total_steps:1,completed_steps:1,attempts:1,goal_verification:{status:'NOT_CONFIGURED',criteria:[]},
    operator_review:stored?{...stored,review_id:'stored-review',created_at:'2026-10-29',actor:'authenticated_operator'}:null};
  const batch={batch_id:'refresh-batch',title:'Refresh fixture',status:'COMPLETED',not_before:1,ends_at:2,
    worker_active:false,effect_uncertain:false,tasks:[task],review_summary:{total:1,criteria_met:0,criteria_not_met:0,needs_review:stored?0:1,unresolved:0,blocked:0}};
  window.apiReq=async(path,method='GET',body)=>{
    calls.push({path,method,body});
    const ok=data=>({ok:true,status:200,data});
    if(path.endsWith('/readiness'))return ok({ready:false,reason:'DAEMON_DISABLED'});
    if(path.endsWith('/prepared'))return ok({tasks:[]});
    if(path.endsWith('/batches'))return ok({batches:[batch]});
    if(path.endsWith('/refresh-batch'))return ok(batch);
    if(path.endsWith('/review')){
      if(!restored){sessionStorage.setItem('fixture.review.saved',JSON.stringify(body));throw new Error('Lost acknowledgement');}
      assert('refresh retry uses the original saved decision',JSON.stringify(body)===JSON.stringify(stored));
      return ok(task.operator_review);
    }
    throw new Error('Unexpected refresh fake '+path);
  };
  $('authToken').value='public-refresh-test-token';$('overnightPanel').open=true;
  if(!restored){
    await AuraOvernight.connect();
    [...$('nightResults').querySelectorAll('button')].find(b=>b.textContent==='Chấp nhận kết quả').click();
    await wait(30);
    if(!sessionStorage.getItem('aura.night.review.pending'))throw new Error('No pending review to restore');
    location.assign(location.pathname+'?scenario=refresh&phase=restored');
    await new Promise(()=>{});
  }
  assert('actual navigation retained the pending review',!!sessionStorage.getItem('aura.night.review.pending'));
  assert('refresh exposes explicit retry',!$('nightReviewRetry').hidden);
  await AuraOvernight.connect();
  assert('refresh restores the saved batch',sessionStorage.getItem('aura.night.batch')==='refresh-batch');
  assert('refresh only inspects state before explicit retry',calls.every(c=>c.method==='GET'));
  $('nightReviewRetry').click();await wait(40);
  assert('acknowledgement clears the original pending request',!sessionStorage.getItem('aura.night.review.pending'));
  assert('review remains available with a stopped daemon',$('nightResults').textContent.includes('Đã chấp nhận'));
  assert('review refresh never schedules or resumes work',!calls.some(c=>c.method==='POST'&&!c.path.endsWith('/review')));
  $('nightReviewHeading').scrollIntoView();
  return {passed:cases.length,cases,actual_page_navigation:true,synthetic_api:true,physical_acceptance:false};
})()
