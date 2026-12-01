/* Explicit fake APIs for Chrome UI tests, never physical/device acceptance. */
(async () => {
  const results=[], calls=[], $=id=>document.getElementById(id), pause=ms=>new Promise(r=>setTimeout(r,ms));
  const assert=(name,condition)=>{if(!condition)throw new Error(name);results.push(name);};
  let batch=null,lost=true,gets=0,maxGets=0,stopRequested=false;
  const jobs=[{task_id:'prepared-one',goal:'<img src=x onerror="window.__nightXss=true">',steps:1},
              {task_id:'prepared-two',goal:'Second independent job',steps:1}];
  const clone=value=>JSON.parse(JSON.stringify(value));
  window.apiReq=async(path,method='GET',body)=>{
    calls.push({path,method,body:body?clone(body):null});
    const ok=data=>({ok:true,status:200,data:clone(data)});
    if(path==='/api/agent/overnight/readiness')return ok({ready:true});
    if(path==='/api/agent/overnight/prepared')return ok({tasks:batch?[]:jobs});
    if(path==='/api/agent/tasks'&&method==='POST')return ok({task_id:'prepared-extra',status:'PAUSED'});
    if(path==='/api/agent/overnight/batches'&&method==='GET')return ok({batches:batch?[batch]:[]});
    if(path==='/api/agent/overnight/batches'&&method==='POST'){
      if(!batch) batch={...body,batch_id:'browser-night-batch',status:'RUNNING',reason:'',worker_active:true,effect_uncertain:false,
        stopped:false,tasks:jobs.map((job,i)=>({...job,position:i,status:'PAUSED',outcome:'PAUSED',completed_steps:0,total_steps:1,attempts:0}))};
      if(lost){lost=false;throw new Error('Simulated lost start response');}
      return ok(batch);
    }
    if(path.endsWith('/pause')){stopRequested=true;batch.status='PAUSING';return ok(batch);}
    if(path.endsWith('/resume')){batch.status='RUNNING';batch.worker_active=true;return ok(batch);}
    if(path.endsWith('/cancel')){batch.status='CANCELLED';batch.worker_active=false;batch.stopped=true;return ok(batch);}
    if(path.endsWith('/confirmations'))return ok([{confirmation_id:'confirm-one',status:'PENDING',tool:'fake.confirm',
      description:'<svg onload="window.__nightXss=true">',redacted_arguments:{target:'scratch'}}]);
    if(path.endsWith('/confirm')){batch.tasks[0].status='READY';batch.tasks[0].outcome='READY';return ok({confirmed:true,status:'AWAITING_BATCH_RESUME'});}
    if(path==='/api/agent/overnight/batches/browser-night-batch'){
      gets++;maxGets=Math.max(maxGets,gets);await pause(1200);gets--;
      if(stopRequested){batch.status='PAUSED';batch.worker_active=false;batch.stopped=true;stopRequested=false;}
      return ok(batch);
    }
    throw new Error('unexpected fake API '+path);
  };
  assert('default conversation mode stays unchanged',$('interactionMode').value==='chat');
  assert('console ships no token',$('authToken').value==='');
  $('authToken').value='public-overnight-browser-test-token';$('overnightPanel').open=true;
  await AuraOvernight.connect();
  assert('prepared model text is inert',!window.__nightXss&&!$('nightPrepared').querySelector('img'));
  assert('prepared model text remains visible',$('nightPrepared').textContent.includes('<img src=x'));
  $('nightGoal').value='Prepare only';$('nightSteps').value='[{"tool":"fake.read","arguments":{}}]';
  $('nightPrepare').click();await pause(80);
  const prepared=calls.find(c=>c.path==='/api/agent/tasks'&&c.method==='POST');
  assert('task preparation explicitly defers execution',prepared?.body.defer_execution===true);
  assert('preparation does not create or run a batch',!calls.some(c=>c.path.endsWith('/batches')&&c.method==='POST'));
  for(const check of $('nightPrepared').querySelectorAll('input'))check.checked=true;
  $('nightCreate').click();await pause(80);
  const pending=JSON.parse(sessionStorage.getItem('aura.night.pending'));
  assert('lost response preserves an idempotent pending request',!!pending?.client_request_id);
  assert('lost response blocks new submissions',$('nightCreate').disabled&&!$('nightRetry').hidden);
  $('nightRetry').click();await pause(80);
  const starts=calls.filter(c=>c.path==='/api/agent/overnight/batches'&&c.method==='POST');
  assert('retry reuses identical payload and request ID',starts.length===2&&JSON.stringify(starts[0].body)===JSON.stringify(starts[1].body));
  assert('batch ID persists for refresh',sessionStorage.getItem('aura.night.batch')==='browser-night-batch');
  assert('pending clears only after response',!sessionStorage.getItem('aura.night.pending'));
  $('nightPause').click();await pause(80);
  assert('pause acknowledgement does not claim worker stopped',$('nightState').textContent.includes('Đang chờ worker dừng'));
  await pause(2500);
  assert('stopped state comes from server observation',$('nightState').textContent.includes('Đã tạm dừng'));
  assert('only one status poll is in flight',maxGets===1);
  const count=calls.length;await pause(1200);
  assert('polling stops at stable pause',calls.length===count);
  batch.status='NEEDS_ATTENTION';batch.tasks[0].status='WAITING';batch.tasks[0].outcome='BLOCKED';
  batch.tasks[0].recovery_state='WAITING_FOR_CONFIRMATION';
  await AuraOvernight.connect();
  $('nightConfirmations').querySelector('button').click();await pause(80);
  assert('confirmation content renders as text',!$('nightConfirmations').querySelector('svg')&&!window.__nightXss);
  [...$('nightConfirmations').querySelectorAll('button')].find(b=>b.textContent==='Chấp thuận thao tác').click();
  await pause(1400);
  assert('decision binds to exact confirmation ID',calls.some(c=>c.path.endsWith('/confirm')&&c.body.confirmation_id==='confirm-one'));
  assert('approval does not silently resume batch',!calls.some(c=>c.path.endsWith('/resume')));
  $('nightCancel').click();await pause(80);
  assert('cancelled batch stays tracked',$('nightState').textContent.includes('Đã hủy lịch chạy'));
  return {passed:results.length,cases:results,synthetic_api:true,physical_acceptance:false};
})()
