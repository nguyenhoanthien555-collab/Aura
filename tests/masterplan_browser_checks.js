(async () => {
  const passed=[];
  const assert=(name,condition)=>{if(!condition)throw new Error(name);passed.push(name);};
  const pause=()=>new Promise(resolve=>setTimeout(resolve,30));
  const token=document.getElementById('authToken'); token.value='software-only-token';
  let preparedTemplate=false, preparedEngineering=false, preparedHygiene=false, unexpectedExecution=false;
  document.getElementById('baseUrl').value=location.origin;
  window.apiReq=async(path,method,body)=> {
    if(path==='/api/agent/overnight/templates') return {ok:true,data:{templates:[{id:'lint_and_test',title:'Lint and test the project'}]}};
    if(path==='/api/agent/overnight/templates/prepare') {preparedTemplate=body.template_id==='lint_and_test';return {ok:true,data:{task_id:'paused-template',status:'PAUSED',prepared:true}};}
    if(path==='/api/agent/overnight/engineering/prepare') {
      preparedEngineering=body.project_root==='D:/scratch' && body.sources.join(',')==='maths.py' && body.destinations.join(',')==='tests/test_add.py' && body.mode==='tests' && body.objective==='Write boundary tests';
      return {ok:true,data:{task_id:'paused-engineering',status:'PAUSED',prepared:true}};
    }
    if(path==='/api/agent/overnight/file-hygiene/prepare') {preparedHygiene=body.directory==='D:/scratch/Downloads';return {ok:true,data:{task_id:'paused-hygiene',status:'PAUSED',prepared:true}};}
    if(path==='/api/agent/computer/recipes') return {ok:true,data:{recipes:[{id:'browser_research',title:'Research',goal:'Inspect a public page and cite evidence.'}]}};
    if(path==='/api/agent/overnight/prepared') return {ok:true,data:{tasks:preparedTemplate ? [{task_id:'paused-template',goal:'Lint and test',steps:2}]:[]}};
    if(path.includes('/batches') && method==='POST') unexpectedExecution=true;
    if(path==='/api/briefing/morning') return {ok:true,data:{text:'<img src=x onerror="window.injected=true">',generated_at:'2026-11-02T08:00:00+07:00',timezone:'Asia/Ho_Chi_Minh'}};
    if(path==='/api/chat') return {ok:true,data:{reply:'A software test response'}};
    if(path==='/api/ambient/pomodoro') return {ok:true,data:{pomodoro_remaining_seconds:1500}};
    if(path==='/api/sentinel/latest') return {ok:true,data:{captured_at:'2026-11-03T07:00:00Z',sources:[
      {source:'Hacker News',status:'available',items:[{title:'\u003cscript>not code\u003c/script>',url:'https://news.ycombinator.com/item?id=1'},{title:'Unsafe URL',url:'javascript:alert(1)'}]},
      {source:'arXiv',status:'unavailable',items:[]}]}};
    throw new Error('Unexpected software API: '+path);
  };
  await window.AuraCompanion.briefing();
  const dialog=document.getElementById('companionDialog');
  assert('briefing opens a native modal',dialog.open);
  assert('source text stays inert',dialog.textContent.includes('<img') && !dialog.querySelector('img') && !window.injected);
  assert('source timestamp is visible',dialog.textContent.includes('2026-11-02'));
  dialog.close();await pause();
  await window.AuraCompanion.sentinel();
  assert('sentinel shows actual source timestamp and outage',dialog.textContent.includes('2026-11-03') && dialog.textContent.includes('gián đoạn'));
  assert('source titles and URLs are inert',dialog.textContent.includes('\u003cscript>not code\u003c/script>') && !dialog.querySelector('script') && dialog.querySelectorAll('a').length===1);
  assert('source links have opener isolation',dialog.querySelector('a').rel==='noopener noreferrer');
  dialog.close();await pause();
  let lastRecognition=null;
  window.SpeechRecognition=class {
    constructor(){lastRecognition=this;this.aborted=false;}
    start(){this.started=true;}
    abort(){this.aborted=true;}
  };
  window.AuraCompanion.startCall();
  assert('foreground call starts recognition after action',lastRecognition?.started && dialog.open);
  lastRecognition.onspeechstart();
  assert('interruption changes status immediately',dialog.textContent.includes('Đang nghe cậu'));
  dialog.close();await pause();
  assert('closing call aborts microphone',lastRecognition.aborted);
  const dock=document.querySelector('[aria-label="Aura đồng hành"]');
  [...dock.querySelectorAll('button')].find(x=>x.textContent==='25 phút').click();await pause();
  assert('Pomodoro starts a real countdown',dock.querySelector('[role="timer"]').textContent.startsWith('25:'));
  assert('dock actions remain inside mobile viewport',dock.getBoundingClientRect().left>=0 && dock.getBoundingClientRect().right<=innerWidth);
  assert('toolbar does not cover chat composer',dock.getBoundingClientRect().bottom<=document.getElementById('chatInput').getBoundingClientRect().top);
  const template=document.getElementById('nightTemplates'); template.open=true; await pause();
  template.querySelector('button').click(); await pause();
  assert('template prepares a job without starting a batch',preparedTemplate && !unexpectedExecution && document.getElementById('nightPrepared').textContent.includes('paused-template'));
  const engineering=document.getElementById('nightEngineering');
  assert('engineering has a bounded project form',!!engineering);
  engineering.open=true;
  document.getElementById('nightProjectRoot').value='D:/scratch';
  document.getElementById('nightSources').value='maths.py';
  document.getElementById('nightDestinations').value='tests/test_add.py';
  document.getElementById('nightObjective').value='Write boundary tests';
  document.getElementById('nightEngineeringPrepare').click();await pause();
  assert('engineering prepares exact scope without scheduling',preparedEngineering && !unexpectedExecution && engineering.textContent.includes('paused-engineering'));
  document.getElementById('nightHygieneDirectory').value='D:/scratch/Downloads';
  document.getElementById('nightHygienePrepare').click();await pause();
  assert('file hygiene prepares without moving or scheduling',preparedHygiene && !unexpectedExecution && document.getElementById('nightFileHygiene').textContent.includes('paused-hygiene'));
  assert('avatar exposes measured audio features',typeof window.AuraCompanion.audioFeatures==='function');
  const sine=hz=>Float32Array.from({length:2048},(_,i)=>.5*Math.sin(2*Math.PI*hz*i/48000));
  const features=window.AuraCompanion.audioFeatures(sine(220),48000);
  assert('audio feature estimator measures pitch and amplitude',Math.abs(features.pitchHz-220)<7 && Math.abs(features.rms-.3535)<.02);
  assert('silence has no invented pitch',window.AuraCompanion.audioFeatures(new Float32Array(2048),48000).pitchHz===0);
  assert('pitch tracks a changed fundamental',Math.abs(window.AuraCompanion.audioFeatures(sine(440),48000).pitchHz-440)<13);
  const avatarErrors=[];const observeError=event=>avatarErrors.push(event.message);window.addEventListener('error',observeError);
  showTab('avatar');window.AuraAvatar.onAudioFeatures(features);window.AuraAvatar.setState('speaking');
  await new Promise(resolve=>setTimeout(resolve,150));
  const canvas=document.querySelector('#avatarStage canvas');
  assert('3D avatar renders measured pitch without runtime errors',!!canvas && canvas.width>0 && avatarErrors.length===0);
  window.AuraAvatar.onAudioFeatures({rms:0,pitchHz:0});window.AuraAvatar.setState('idle');showTab('chat');
  window.removeEventListener('error',observeError);
  return {passed,software_only:true,physical_audio_or_microphone:false};
})()
