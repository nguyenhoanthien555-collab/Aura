(async()=>{
  const calls=[],results=[],assert=(name,value)=>{if(!value)throw new Error(name);results.push(name);};
  window.apiReq=async(path,method='GET')=>{
    calls.push({path,method});
    const batch={batch_id:'browser-night-batch',title:'Restored batch',status:'CANCELLED',worker_active:false,
      effect_uncertain:false,not_before:1,ends_at:2,tasks:[]};
    const data=path.endsWith('/readiness')?{ready:true}:path.endsWith('/prepared')?{tasks:[]}:
      path.endsWith('/batches')?{batches:[batch]}:batch;
    return {ok:true,status:200,data};
  };
  assert('refresh retains batch identity',sessionStorage.getItem('aura.night.batch')==='browser-night-batch');
  document.getElementById('authToken').value='public-overnight-browser-test-token';
  await AuraOvernight.connect();
  assert('refresh fetches saved batch status',calls.some(c=>c.path.endsWith('/batches/browser-night-batch')));
  assert('refresh never resubmits goal or batch',calls.every(c=>c.method==='GET'));
  assert('restored status is shown',document.getElementById('nightState').textContent.includes('Đã hủy lịch chạy'));
  return {passed:results.length,cases:results,synthetic_api:true,physical_acceptance:false};
})()
