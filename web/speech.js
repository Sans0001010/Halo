(() => {
  'use strict'
  const dlg=document.createElement('dialog')
  dlg.className='halo-dialog'
  dlg.setAttribute('aria-labelledby','grantTitle')
  dlg.innerHTML='<h2 id="grantTitle">说给 Halo 听</h2><p role="status"></p><input type="text" aria-label="核对识别内容" maxlength="240" autocomplete="off" hidden><button class="primary" type="button"></button><button type="button">取消</button>'
  document.body.append(dlg)
  const [main,close]=dlg.querySelectorAll('button')
  const hint=dlg.querySelector('p')
  const input=dlg.querySelector('input')
  let stream, context, node, source, timer, samples=[], count=0, gen=0, recording=false, waiting=false
  const release=()=>{
    clearInterval(timer)
    if(node){node.onaudioprocess=null;node.disconnect()}
    source?.disconnect()
    stream?.getTracks().forEach(t=>t.stop())
    context?.close().catch(()=>{})
    stream=context=node=source=null
    recording=false
    samples.length=0
    count=0
  }
  function cancel(notify=true) {
    const mustStop=recording||waiting
    gen++
    release()
    input.value=''
    waiting=false
    dlg.close()
    if(notify&&mustStop)send('playback/stop')
  }
  close.onclick=()=>cancel()
  dlg.oncancel=e=>{e.preventDefault();cancel()}
  document.addEventListener('visibilitychange',()=>{if(document.hidden) cancel()})
  window.addEventListener('pagehide',()=>cancel())
  function showError(message){
    release()
    waiting=false
    main.hidden=true
    close.textContent='关闭'
    hint.textContent=message
  }
  function begin() {
    input.hidden=true
    main.disabled=false
    main.hidden=false
    main.textContent='允许本次并开始'
    close.textContent='取消'
    dlg.showModal()
    if(current?.demo){
      hint.textContent='无声演示不会打开麦克风。可用这句模拟转写测试本地接话。'
      input.hidden=false
      input.value='今天第一件事是什么'
      main.textContent='提交模拟指令'
      main.onclick=confirmText
      return
    }
    if(!current?.speech?.available || !navigator.mediaDevices?.getUserMedia)
      return showError('本地识别模型或前台麦克风不可用，请使用文字。')
    hint.textContent='只使用本次前台麦克风，最长 8 秒。先停电脑声音并请求回声消除，再把短句交给这台 Windows 主机在内存中识别。原音不写盘，不发往云端。你可以核对或取消，确认的文本会进入本机会话。'
    main.onclick=start
  }
  async function confirmText(){
    if (!input.value.trim()) return
    main.disabled=true
    const result=await window.HaloUI.moduleAct('life','voice',{text:input.value.trim()})
    main.disabled=false
    if(result){
      if(result.stop) await window.HaloUI.stop()
      if(result.meal) notice('已识别餐食意图。请在生活页核对后手动保存。')
      cancel(false)
    }
  }
  async function start() {
    const id=++gen
    waiting=true
    main.disabled=true
    hint.textContent='正在停止外放并申请单次前台权限…'
    try{
      context=new AudioContext()
      await context.resume()
      if(id!==gen)return
      const grant=await window.HaloUI.moduleAct('speech','arm')
      if(!grant?.ticket||id!==gen)throw new Error()
      const tracks=await navigator.mediaDevices.getUserMedia({video:false,audio:{channelCount:1,echoCancellation:true,noiseSuppression:true,autoGainControl:false}})
      if(gen!==id||document.hidden||!current?.speech.active){tracks.getTracks().forEach(t=>t.stop());throw new Error()}
      stream=tracks
      source=context.createMediaStreamSource(stream)
      // Keep a short, single channel buffer. The output connection stays zero.
      node=context.createScriptProcessor(2048,1,1)
      const mute=context.createGain()
      mute.gain.value=0
      node.onaudioprocess=e=>{
        if(!recording)return
        const buf=new Float32Array(e.inputBuffer.getChannelData(0))
        if (count+buf.length <= context.sampleRate*8){samples.push(buf);count+=buf.length}
        else finish(id,grant.ticket)
      }
      source.connect(node)
      node.connect(mute)
      mute.connect(context.destination)
      recording=true
      const startAt=performance.now()
      main.disabled=false
      main.textContent='结束并识别'
      main.onclick=()=>finish(id,grant.ticket)
      hint.textContent='正在听 · 最长 8 秒'
      timer=setInterval(()=>{
        const left=8-(performance.now()-startAt)/1000
        if(left<=0)finish(id,grant.ticket)
        else hint.textContent='正在听 · 剩余 '+Math.ceil(left)+' 秒。切到后台将取消本次输入。'
      },150)
    }catch(e){
      if(gen!==id)return
      showError('本次没有启用麦克风。请核对权限或用文字接话。')
      send('playback/stop')
    }
  }
  async function finish(id,ticket) {
    if(id!==gen||!recording)return
    const raw=new Float32Array(count)
    const ratio=context.sampleRate/16000
    let offset=0
    for(const a of samples){raw.set(a,offset);offset+=a.length}
    release()
    main.disabled=true
    hint.textContent='麦克风已释放。正在电脑上识别…'
    const pcm=new Int16Array(Math.floor(raw.length/ratio))
    for(let i=0;i<pcm.length;i++){
      let value=0
      const x=Math.floor(i*ratio),y=Math.max(x+1,Math.floor((i+1)*ratio))
      for(let j=x;j<y;j++) value+=raw[j]
      pcm[i]=Math.max(-1,Math.min(1,value/(y-x)))*32767
    }
    raw.fill(0)
    try{
      const res=await fetch('/v1/speech/pcm',{method:'POST',body:pcm,cache:'no-store',headers:{
        'Authorization':'Bearer '+token,'X-Voice-Ticket':ticket,'Content-Type':'application/octet-stream'}})
      const data=await res.json()
      if(id!==gen)return
      waiting=false
      if(!res.ok||!data.text)return showError(data.error||'没有听清，请用文字接续。')
      hint.textContent='请核对识别内容。确认后才会交给本地指令处理。'
      input.hidden=false
      input.value=data.text
      main.textContent='确认这句话'
      main.disabled=false
      main.onclick=confirmText
    }catch(e){if(id===gen)showError('主机没有返回结果，本次不重试。')}
    finally{pcm.fill(0)}
  }
  window.HaloSpeech={begin,cancel,active:()=>recording||waiting,check:active=>{
    if(recording&&!active)cancel(false)
  }}
})()
