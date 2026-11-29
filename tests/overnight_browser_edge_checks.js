/* Start in a fresh console tab identity. Explicit fake API only. */
(async()=>{
  const $=id=>document.getElementById(id), pause=ms=>new Promise(r=>setTimeout(r,ms));
  const results=[], assert=(name,value)=>{if(!value)throw new Error(name);results.push(name);};
  let releaseFirst=null,gets=0,maxGets=0;
  const a={batch_id:'edge-a',title:'A',status:'PAUSED',worker_active:false,effect_uncertain:false,not_before:1,ends_at:2,tasks:[]};
  const b={...a,batch_id:'edge-b',title:'B',status:'RUNNING',worker_active:true};
  const clone=x=>JSON.parse(JSON.stringify(x));
  window.apiReq=async(path,method='GET')=>{
    if(path.endsWith('/pause'))throw new Error('<img src=x onerror="window.__nightEdgeXss=true">');
    let data;
    if(path.endsWith('/readiness'))data={ready:true};
    else if(path.endsWith('/prepared'))data={tasks:[]};
    else if(path.endsWith('/batches'))data={batches:[a,b]};
    else if(path.endsWith('/edge-a')){
      gets++;maxGets=Math.max(maxGets,gets);
      await new Promise(resolve=>{releaseFirst=resolve;}); gets--;data=a;
    } else if(path.endsWith('/edge-b')){
      gets++;maxGets=Math.max(maxGets,gets);await pause(10);gets--;data=b;
    } else throw new Error('unexpected API '+path);
    return {ok:true,status:200,data:clone(data)};
  };
  $('authToken').value='public-overnight-browser-test-token';$('overnightPanel').open=true;
  const connecting=AuraOvernight.connect();await pause(50);
  assert('first history request is in flight',typeof releaseFirst==='function');
  $('nightHistory').value='edge-b';$('nightHistory').dispatchEvent(new Event('change'));
  releaseFirst();await connecting;await pause(50);
  assert('changing selection during a poll fetches the new batch',$('nightProgress').textContent.includes('ID: edge-b'));
  assert('old response cannot overwrite new batch',sessionStorage.getItem('aura.night.batch')==='edge-b');
  assert('selection changes preserve one in-flight poll',maxGets===1);
  $('nightPause').click();await pause(50);
  assert('lost pause response stays explicitly unknown',$('nightState').textContent.includes('Trạng thái chưa rõ'));
  assert('error HTML remains inert text',!window.__nightEdgeXss&&!$('nightState').querySelector('img'));
  b.status='NEEDS_ATTENTION';b.worker_active=false;b.effect_uncertain=true;
  await AuraOvernight.connect();
  assert('unknown effects disable resume',$('nightResume').disabled);
  assert('unknown effects are visible despite idle worker',$('nightState').textContent.includes('Tác động chưa rõ'));
  return {passed:results.length,cases:results,synthetic_api:true,physical_acceptance:false};
})()
