(() => {
  'use strict'
  const el = id => document.getElementById(id)
  const mobile = document.body.classList.contains('phone')
  const titles = {today:'今天', writer:'本地问答', life:'生活与成长', memory:'私人时间线', listen:'声音与手机',
    demo:'晨报演练', scenes:'起床与情境', home:'家与设备', platform:'开放平台', controls:'权限与隐私'}
  const strokes = {
    writer:'M3 5q0-2 2-2h14q2 0 2 2v11q0 2-2 2H9l-6 4zM8 9h8m-8 4h5',
    today:'M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0M12 7v5l3 2',
    life:'M3 4h7v7H3zM14 4h7v7h-7zM3 15h7v6H3zM14 15h7v6h-7z',
    memory:'M7 4h13v16H7zM3 7h5M3 12h5M3 17h5M11 8h5M11 12h3',
    listen:'M3 10v4M7 6v12M12 3v18M17 7v10M21 10v4',
    demo:'M2 18h20M6 21h12M6 18a6 6 0 0 1 12 0M12 3v4M4 7l2 2M18 9l2-2M2 13h2M20 13h2',
    scenes:'M5 19V5M12 19V5M19 19V5M2 9h6M9 15h6M16 10h6',
    home:'M3 10 12 3l9 7v10h-6v-7H9v7H3z',
    platform:'M12 3 3 8l9 5 9-5-9-5ZM3 12l9 5 9-5M3 16l9 5 9-5',
    controls:'M12 2 4 5v6q0 6 8 11 8-5 8-11V5Z M8 12l3 3 5-6',
    stop:'M5 5h14v14H5z', mic:'M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0ZM5 10v2a7 7 0 0 0 14 0v-2M12 19v3',
    read:'M3 9h4l5-5v16l-5-5H3ZM16 8q4 4 0 8M19 5q7 7 0 14', more:'M4 12h1m6 0h1m6 0h1'
  }
  const glyph = k => '<svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20" stroke="currentColor" stroke-width="1.7" fill="none" stroke-linecap="round" stroke-linejoin="round"><path d="'+strokes[k]+'"/></svg>'
  const link = (k,title) => '<a href="#'+k+'">'+glyph(k)+'<span>'+(title||titles[k])+'</span></a>'
  let page, state, lastPage
  if (!mobile) {
    const group=(label,keys)=>'<div class="side-group"><small>'+label+'</small>'+keys.map(k=>link(k)).join('')+'</div>'
    el('sideNav').innerHTML=group('个人空间',['today','writer','life','memory'])+group('家与日常',['listen','demo','scenes','home'])+group('管理',['platform','controls'])
    el('dock').innerHTML=link('today')+link('life','生活')+link('listen','声音')+link('home','设备')+link('controls','更多')
    el('privacyBtn').innerHTML=glyph('controls')+'<span>隐私模式</span>'
    el('privacyBtn').onclick=()=>{if(state?.senses.privacy) go('controls');else moduleAct('senses','privacy',{enabled:true})}
    el('readReply').innerHTML=glyph('read')+'朗读回复'
    el('readReply').onclick=()=>moduleAct('speech','reply',{revision:state.life.revision})
    el('controls').innerHTML='<div class="jump">'+Object.keys(titles).filter(k=>k!=='controls').map(k=>link(k)).join('')+'</div>'+
      '<div class="guard-grid"><section><h2>随时暂停</h2><p>开启任一模式会停止播放、取消语音输入并撤销手机配对。退出模式不会恢复采集。</p>'+
      '<button id="priv"></button><button id="guest"></button><div id="guardReport"></div></section>'+
      '<section><h2>iPhone 授权</h2><p id="phoneInfo"></p><p>默认仅试听。只有电脑核对时额外勾选，手机才可接续对话与普通待办。随时可以撤销。</p>'+
      '<button id="cut">撤销配对并停止</button><a href="#listen">打开声音与手机</a></section>'+
      '<section><h2>声音与采集</h2><p id="voiceInfo"></p><p>麦克风只在前台、逐次确认后使用，最多 8 秒。片段在主机内存中识别，不保存原始录音。识别文本由你核对后提交。</p><p>实际摄像头、Oura、健康与日历账户均未接入。</p><a href="#home">查看各路设备的申请范围</a></section>'+
      '<section><h2>本机数据</h2><p>提醒按本地规则运行。长期手记、个人设置和对话由 Windows 账户加密保护。演练数据与个人空间分开。</p><p>未开启付费调用、自动开发、外发或自动发布。平台页的授权演练不能操作真实文件和账户。</p><a href="#platform">查看权限和费用演练</a></section></div>'
    el('priv').onclick=()=>moduleAct('senses','privacy',{enabled:!state.senses.privacy})
    el('guest').onclick=()=>moduleAct('senses','guest',{enabled:!state.senses.guest})
    el('cut').onclick=()=>send('pair/revoke')
  } else if ('serviceWorker' in navigator && location.protocol==='https:' && !navigator.userAgent.includes('HaloTextIOS/1')) {
    navigator.serviceWorker.register('/offline.js',{scope:'/phone'}).catch(()=>{})
  }
  el('quickStop').innerHTML=glyph('stop')+'停止播放'
  el('quickStop').onclick=()=>stop()
  el('speakHere').innerHTML=glyph('mic')+'说句话'
  el('speakHere').onclick=()=>window.HaloSpeech.begin()
  function go(id){location.hash=id}
  async function stop(){
    window.HaloSpeech.cancel(false)
    stoppedAt=sequence+1
    desiredVolume=null
    if (await send('playback/stop')) notice(mobile?'已请求停止播放与语音':'已请求停止播放、语音和生成')
  }
  async function moduleAct(area,action,data={}){
    if (!state || !online) return null
    const serial=++sequence
    pending++
    try {
      const response=await request('work/'+area,{action,data})
      const res=response.result||{}
      delete response.result
      if(serial<stoppedAt) return null
      receive(response,serial)
      return res
    } catch(err){failed(err,serial);return null}
    finally{pending--}
  }
  function navigate(){
    const key=location.hash.slice(1)
    page=mobile?(key==='today'?'today':'listen'):(Object.hasOwn(titles,key)?key:'today')
    if(lastPage!==page){
      if(lastPage)window.HaloSpeech?.cancel(true)
      if(lastPage)el('widgets').replaceWith(Object.assign(document.createElement('div'),{id:'widgets'}))
      lastPage=page
      window.scrollTo(0,0)
    }
    document.title='Halo · '+titles[page]
    document.querySelectorAll('nav a').forEach(a=>{
      if(a.hash==='#'+page)a.setAttribute('aria-current','page')
      else a.removeAttribute('aria-current')
    })
    if(!mobile){
      el('pageTitle').textContent=titles[page]
      for(const k of ['demo','listen','controls'])el(k).hidden=page!==k
      el('greeting').hidden=page!=='today'
    }
    if(state) render(state)
  }
  function render(data){
    if (state && state.speech?.guest!==data.speech?.guest) {
      el('widgets').replaceWith(Object.assign(document.createElement('div'),{id:'widgets'}))
      for(const dlg of document.querySelectorAll('dialog[open]'))dlg.close()
    }
    state=data
    if(!page){navigate();return}
    const {life:l,senses:s,pairing:p,audio:a,speech:v}=data
    window.HaloSpeech.check(v?.active)
    if(mobile){
      el('companionNav').hidden=!l
      el('player').hidden=!!l && page==='today'
      el('personal').hidden=el('player').hidden===false
      if(!l || page!=='today') return
    } else {
      el('personal').hidden=['demo','listen','controls'].includes(page)
      el('modeBadge').hidden=!data.demo
      el('privacyBtn').classList.toggle('private',s.privacy)
      el('privacyBtn').querySelector('span').textContent=s.privacy?'隐私已开启':'隐私模式'
      el('priv').textContent=s.privacy?'退出隐私模式':'开启隐私模式'
      el('guest').textContent=s.guest?'退出访客模式':'开启访客模式'
      el('guardReport').textContent=s.guest?'访客模式下已隐藏私人内容。':s.privacy?'隐私模式已保存。':'无后台音视频采集。'
      el('phoneInfo').textContent=p.connected?(p.companion?'已授权接续对话与待办':'当前手机仅有试听权限'):'未配对'
      el('voiceInfo').textContent=a.voice+' · '+(v.available?'本地中文识别可用':'前台语音未启用')
      el('cut').disabled=!(p.connected||p.code||p.check)
      el('privacyBtn').disabled=el('priv').disabled=el('guest').disabled=false
      const title=data.writer?.busy?'全部停止':'停止播放'
      if(el('quickStop').textContent!==title) el('quickStop').innerHTML=glyph('stop')+title
      el('quickStop').disabled=!data.writer?.busy&&!busy()&&!v.active&&!window.HaloSpeech?.active()
      el('sensorStatus').textContent=v.active?'前台语音授权中':'无后台采集'
      const now=new Date()
      const h=now.getHours()
      el('localDate').textContent=new Intl.DateTimeFormat('zh-CN',{month:'long',day:'numeric',weekday:'long'}).format(now)
      el('todayStatus').textContent=s.privacy?'隐私模式':s.guest?'访客模式':l.focus?'专注中':l.quiet?'今天不追问':'个人空间'
      el('hello').textContent=h<5?'夜深了，早点休息。':h<11?'早上好。':h<14?'中午好。':h<18?'下午好。':'晚上好。'
      const n=l.tasks.filter(t=>t.active).length
      el('todayInfo').textContent=s.guest?'私人内容已隐藏。':n?'今天还有 '+n+' 件事。想先从哪一件开始？':'今天想先做些什么？'
      el('readReply').disabled=(!v.ready&&!data.demo)||!l.reply||s.privacy||s.guest||busy()
      if(s.guest||s.privacy)window.HaloSpeech?.cancel(false)
    }
    el('speakHere').disabled=v.privacy||v.guest
    el('speakHere').hidden=navigator.userAgent.includes('HaloTextIOS/1')
    if(el('personal').hidden)return
    const group=page==='writer'?'writer':page==='platform'?'platform':['home','scenes'].includes(page)?'senses':'life'
    const target={writer:window.HaloWriter,life:window.HaloLife,senses:window.HaloSenses,platform:window.HaloPlatform}[group]
    const root=el('widgets')
    if(s?.guest&&group==='platform'){
      root.replaceChildren()
      root.textContent='访客模式已隐藏平台数据。'
      return
    }
    target.render(root,data[group],{page,role:data.role,go,stop,notice,act:(k,d={})=>moduleAct(group,k,d)})
  }
  function offline(){
    state=null
    window.HaloSpeech?.cancel(false)
    el('personal').hidden=true
    if(mobile)el('companionNav').hidden=true
    el('widgets').replaceWith(Object.assign(document.createElement('div'),{id:'widgets'}))
    for(const d of document.querySelectorAll('dialog[open]'))d.close()
  }
  window.HaloUI={render,navigate,offline,moduleAct,stop}
})()
