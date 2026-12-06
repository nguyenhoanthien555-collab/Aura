/* Daily context and foreground voice. No dynamic HTML; no credential persistence. */
(() => {
  'use strict';
  const make = (tag, text) => { const node = document.createElement(tag); if (text) node.textContent = text; return node; };
  const panel = make('dialog'); panel.id = 'companionDialog';
  panel.style.cssText = 'color:#F2EEF9;background:#282436;border:1px solid rgba(183,158,235,0.38);border-radius:14px;padding:24px;max-width:600px;width:85vw;max-height:85vh;overflow:auto';
  const title = make('h2', 'Yuna đồng hành');
  const orb = make('div'); orb.setAttribute('aria-hidden', 'true');
  orb.style.cssText = 'width:96px;height:96px;border-radius:50%;background:radial-gradient(circle,#8AB3DA,#B79EEB 62%,#D99BBE);margin:20px auto;transform:scale(1)';
  const status = make('p', 'Sẵn sàng'); status.setAttribute('role', 'status');
  const content = make('p'); content.style.whiteSpace = 'pre-wrap';
  const sources = make('div');
  const controls = make('div'); controls.style.cssText = 'display:flex;flex-wrap:wrap;gap:10px';
  const button = (label, action) => { const n = make('button', label); n.type='button'; n.className='btn btn-secondary'; n.addEventListener('click', action); return n; };
  let recognition = null, active = false, audio = null, audioContext = null, analyser = null, frame = 0, audioUrl = null;
  let requestController = null, sequence = 0, recognitionTimer = null;
  let waveform=null;
  function audioFeatures(samples,sampleRate) {
    let energy=0;
    if(!samples || samples.length<64 || samples.length>8192 || !Number.isFinite(sampleRate) || sampleRate<8000 || sampleRate>192000)return {rms:0,pitchHz:0};
    for(const sample of samples) {if(!Number.isFinite(sample))return {rms:0,pitchHz:0};energy+=sample*sample;}
    const rms=Math.sqrt(energy/samples.length);
    if(rms<.01)return {rms,pitchHz:0};
    const stride=4,rate=sampleRate/stride,length=Math.floor(samples.length/stride);
    const low=Math.max(2,Math.floor(rate/500)),high=Math.min(Math.floor(rate/70),Math.floor(length/2));
    const correlation=new Float32Array(high+2);
    for(let lag=low-1;lag<=high+1;lag++) {
      let xy=0,xx=0,yy=0;
      for(let i=0;i<length-lag;i++) {const a=samples[i*stride],b=samples[(i+lag)*stride];xy+=a*b;xx+=a*a;yy+=b*b;}
      correlation[lag]=xy/Math.max(1e-10,Math.sqrt(xx*yy));
    }
    for(let lag=low;lag<=high;lag++) {
      const a=correlation[lag-1],b=correlation[lag],c=correlation[lag+1];
      if(b>.75 && b>a && b>=c) {
        const denominator=2*(a-2*b+c),adjustment=denominator ? (a-c)/denominator : 0;
        return {rms,pitchHz:rate/(lag+Math.max(-.5,Math.min(.5,adjustment)))};
      }
    }
    return {rms,pitchHz:0};
  }
  const timers = new Set();
  const request = async (path, method='GET', body=null) => {
    if(new URL(getBaseUrl(),location.origin).origin!==location.origin) throw new Error('Mở Console từ Core đã cấu hình để dùng chức năng này.');
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 12000);
    timers.add(timeout);
    try {
      const response = await apiReq(path, method, body, controller.signal);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return response.data;
    } finally { clearTimeout(timeout); timers.delete(timeout); }
  };
  function stopAudio() {
    if (audio) { audio.pause(); audio.src=''; audio=null; }
    if (audioUrl) { URL.revokeObjectURL(audioUrl); audioUrl=null; }
    cancelAnimationFrame(frame); orb.style.transform='scale(1)';
    window.AuraAvatar?.onAudioAmplitude?.(0);
    window.AuraAvatar?.onAudioFeatures?.({rms:0,pitchHz:0});
    window.AuraAvatar?.setState?.('idle');
    if (audioContext) { audioContext.close().catch(()=>{}); audioContext=null; analyser=null; }
  }
  function stopTurn() { sequence++; requestController?.abort(); requestController=null; stopAudio(); }
  function animateAudio() {
    if (!analyser || document.hidden) return;
    if(!waveform || waveform.length!==analyser.fftSize)waveform=new Float32Array(analyser.fftSize);
    analyser.getFloatTimeDomainData(waveform);
    const features=audioFeatures(waveform,audioContext.sampleRate),rms=features.rms;
    window.AuraAvatar?.onAudioAmplitude?.(Math.min(1,rms*3));
    window.AuraAvatar?.onAudioFeatures?.(features);
    const hue=features.pitchHz ? Math.max(180,Math.min(300,180+60*Math.log2(features.pitchHz/100))) : 190;
    orb.style.background=`radial-gradient(circle,hsl(${hue} 80% 65%),#7c3aed)`;
    if (!matchMedia('(prefers-reduced-motion: reduce)').matches) orb.style.transform=`scale(${1+Math.min(.5,rms*3)})`;
    frame=requestAnimationFrame(animateAudio);
  }
  async function speak(text) {
    stopAudio();
    requestController = new AbortController();
    const generation = sequence;
    const target=new URL(getBaseUrl().replace(/\/$/,'')+'/api/voice/tts',location.origin);
    if(target.origin!==location.origin) throw new Error('Giọng đọc cần Console cùng máy chủ.');
    const token = document.getElementById('authToken')?.value.trim() || '';
    const response = await fetch(target, {method:'POST', redirect:'error', signal:requestController.signal,
      headers:{'Content-Type':'application/json', Authorization:`Bearer ${token}`}, body:JSON.stringify({text:text.slice(0,3900)})});
    if (!response.ok) throw new Error('Giọng đọc chưa sẵn sàng');
    const blob=await response.blob();
    if (generation !== sequence || !active) return;
    audioUrl=URL.createObjectURL(blob); audio=new Audio(audioUrl);
    const AudioContext=window.AudioContext || window.webkitAudioContext;
    if (AudioContext) {
      audioContext=new AudioContext(); analyser=audioContext.createAnalyser(); analyser.fftSize=2048;
      audioContext.createMediaElementSource(audio).connect(analyser); analyser.connect(audioContext.destination);
      await audioContext.resume(); animateAudio();
    }
    audio.onended=()=>{ stopAudio(); if (active) status.textContent='Đang nghe…'; };
    await audio.play(); window.AuraAvatar?.setState?.('speaking'); status.textContent='Aura đang nói — cậu có thể ngắt lời';
  }
  async function briefing() {
    sources.replaceChildren();
    panel.showModal(); title.textContent='Bản tin ban mai'; status.textContent='Đang lấy dữ liệu…';
    try {
      const data=await request('/api/briefing/morning'); content.textContent=data.text;
      status.textContent=`Cập nhật ${data.generated_at} · ${data.timezone}`;
    } catch (_) { status.textContent='Chưa lấy được bản tin. Kiểm tra kết nối và token.'; }
  }
  async function sentinel() {
    stopCall(); sources.replaceChildren(); content.textContent='';
    panel.showModal(); title.textContent='Tin công nghệ'; status.textContent='Đang tải bản tin đã lưu…';
    try {
      const snapshot=await request('/api/sentinel/latest');
      if(snapshot.status==='not_collected') { status.textContent='Chưa có bản tin. Aura sẽ thu thập khi tác vụ nền chạy.'; return; }
      status.textContent=`Thu thập ${snapshot.captured_at}`;
      for(const source of snapshot.sources || []) {
        sources.append(make('h3',source.source || 'Nguồn tin'));
        if(!['available','partial'].includes(source.status)) {
          sources.append(make('p',({not_configured:'Nguồn này chưa được cấu hình.',authorization_required:'Cần cấp lại quyền truy cập nguồn.',disabled:'Nguồn này đang tắt.'})[source.status] || 'Nguồn này đang gián đoạn.'));continue;
        }
        if(source.status==='partial')sources.append(make('p','Chỉ lấy được một phần dữ liệu từ nguồn.'));
        const list=make('ul');
        for(const item of source.items || []) {
          const row=make('li');
          try {
            const url=new URL(item.url);
            if(url.protocol!=='https:' || url.username || url.password) throw new Error('Unsupported link');
            const link=make('a',item.title); link.href=url.href; link.target='_blank'; link.rel='noopener noreferrer';
            row.append(link);
          } catch (_) { row.textContent=item.title; }
          list.append(row);
        }
        sources.append(list);
      }
    } catch (_) { status.textContent='Chưa tải được tin công nghệ. Kiểm tra kết nối và token.'; }
  }
  function startCall() {
    stopCall();
    sources.replaceChildren(); content.textContent='';
    panel.showModal(); title.textContent='Cuộc gọi Aura';
    const Recognition=window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Recognition) { status.textContent='Trình duyệt chưa hỗ trợ nhận diện giọng nói. Dùng ứng dụng Android.'; return; }
    active=true; recognition=new Recognition(); recognition.lang='vi-VN'; recognition.continuous=true; recognition.interimResults=true;
    recognition.onspeechstart=()=>{stopTurn(); status.textContent='Đang nghe cậu…';};
    recognition.onresult=async event=>{
      for(let i=event.resultIndex;i<event.results.length;i++) {
        if(!event.results[i].isFinal) continue;
        const text=event.results[i][0].transcript.trim(); if(!text) continue;
        stopTurn(); const generation=sequence; content.textContent=`Cậu: ${text}`; status.textContent='Aura đang suy nghĩ…';
        try {
          const result=await request('/api/chat','POST',{message:text});
          if(!active || generation!==sequence) return;
          content.textContent+=`\nAura: ${result.reply}`; await speak(result.reply);
        } catch (_) { if(active && generation===sequence) status.textContent='Kết nối hoặc giọng đọc đang gián đoạn.'; }
      }
    };
    recognition.onerror=event=>{ status.textContent='Chưa nhận được giọng nói: '+event.error; if(['not-allowed','service-not-allowed'].includes(event.error)) active=false; };
    recognition.onend=()=>{if(active) recognitionTimer=setTimeout(()=>{try{recognition?.start();}catch(_){active=false;}},500);};
    try { recognition.start(); status.textContent='Đang nghe…'; } catch (_) { active=false; status.textContent='Không mở được micro.'; }
  }
  function stopCall() { active=false; clearTimeout(recognitionTimer); recognition?.abort(); recognition=null; stopTurn(); }
  controls.append(button('Ngắt lời',()=>{stopTurn();status.textContent='Đã dừng giọng đọc';}),button('Đóng',()=>panel.close()));
  panel.append(title,orb,status,content,sources,controls); document.body.append(panel);
  panel.addEventListener('close',stopCall);
  document.addEventListener('visibilitychange',()=>{if(document.hidden) stopCall();});
  window.addEventListener('pagehide',()=>{stopCall();for(const t of timers) clearTimeout(t);});
  const dock=make('aside'); dock.setAttribute('aria-label','Aura đồng hành');
  dock.style.cssText='display:flex;flex-wrap:wrap;align-items:center;justify-content:flex-end;gap:8px;padding:8px 16px;flex-shrink:0;border-bottom:1px solid #1e293b;background:#080d20';
  const countdown = make('span'); countdown.setAttribute('role','timer');
  let timer = null, deadline = 0;
  try { deadline=Number(localStorage.getItem('aura.pomodoro.deadline')) || 0; } catch (_) {}
  const tick = () => {
    const seconds=Math.max(0, Math.ceil((deadline-Date.now())/1000));
    countdown.textContent=seconds ? `${Math.floor(seconds/60)}:${String(seconds%60).padStart(2,'0')}` : '';
    if(!seconds && timer) {clearInterval(timer);timer=null;}
  };
  const startPomodoro=async()=>{
    deadline=Date.now()+25*60*1000;
    try { localStorage.setItem('aura.pomodoro.deadline',String(deadline)); } catch (_) {}
    if(timer)clearInterval(timer);timer=setInterval(tick,1000);tick();
    try{await request('/api/ambient/pomodoro','POST',{minutes:25});}catch(_){}
  };
  dock.append(button('Bản tin',briefing),button('Tin công nghệ',sentinel),button('Gọi Aura',startCall),button('25 phút',startPomodoro),countdown);
  const header=document.querySelector('.app-topbar');
  if(header)header.after(dock);else document.body.prepend(dock);
  if(deadline>Date.now() && deadline<Date.now()+180*60*1000) {timer=setInterval(tick,1000);tick();}
  window.addEventListener('pagehide',()=>clearInterval(timer));
  window.AuraCompanion={briefing,sentinel,startCall,stopCall,audioFeatures};
})();
