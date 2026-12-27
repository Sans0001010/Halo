(() => {
'use strict'
const states = new WeakMap()
const esc = value => String(value ?? '').replace(/[<>&"']/g, c =>
  ({'<':'&lt;', '>':'&gt;', '&':'&amp;', '"':'&quot;', "'":'&#39;'}[c]))
const glyphs = {
  sleep:'M20 14a9 9 0 0 1-10-11A9.2 9.2 0 1 0 20 14Z',
  health:'M2 13h5l3-9 4 16 3-7h5',
  meal:'M5 3v6a3 3 0 0 0 6 0V3M8 3v18M18 21V3c-2 1-3 5-3 9h3',
  agenda:'M3 8h18M7 3v4M17 3v4M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2M8 14l2 2 5-5',
  study:'M12 6c-3-2-6-2-10-1v14c4-1 7-1 10 1 3-2 6-2 10-1V5c-4-1-7-1-10 1v14',
  work:'M4 7h16q2 0 2 2v9q0 2-2 2H4q-2 0-2-2V9q0-2 2-2M8 7V5q0-2 2-2h4q2 0 2 2v2M2 12h20M12 11v3',
  play:'M8 6h8q4 0 5 5l1 6q-1 4-4 1l-3-3H9l-3 3q-3 3-4-1l1-6q1-5 5-5ZM6 11h4M8 9v4M15 12h.5M18 10h.5',
  pet:'M7 12q5-6 10 0l3 5q1 4-4 3-4-2-8 0-5 1-4-3ZM9 4a1 2 0 1 1-2 0 1 2 0 1 1 2 0ZM17 4a1 2 0 1 1-2 0 1 2 0 1 1 2 0ZM4 9a1 2 0 1 1-2 0 1 2 0 1 1 2 0ZM22 9a1 2 0 1 1-2 0 1 2 0 1 1 2 0Z',
  home:'M3 10l9-8 9 8v10H3ZM9 20v-7h6v7',
  money:'M4 6h15q2 0 2 2v10q0 2-2 2H5q-2 0-2-2V7q0-2 2-2l11-2v3M21 11h-4a2 2 0 0 0 0 4h4',
  mood:'M12 21C-7 10 5-2 12 6c7-8 19 4 0 15Z',
  growth:'M4 21Q9 13 17 8M7 17C2 6 11 4 21 3q0 18-14 14Z',
  info:'M16 16l5 5M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0Z',
  journal:'M6 3h12q2 0 2 2v14q0 2-2 2H6q-2 0-2-2V5q0-2 2-2ZM8 3v18M12 8h4M12 12h3',
  send:'M12 20V4m-7 7 7-7 7 7', add:'M4 12h16M12 4v16', check:'M4 12l5 5L20 6',
  close:'M6 6l12 12M6 18 18 6', dot:'M20 12a8 8 0 1 1-16 0 8 8 0 1 1 16 0Z',
  dialog:'M5 4h14q2 0 2 2v10q0 2-2 2H9l-6 4V6q0-2 2-2ZM8 9h8M8 13h5',
  voice:'M3 11v2M7 7v10M11 3v18M15 6v12M19 9v6M23 11v2',
  arrow:'M4 12h16M14 6l6 6-6 6'
}
const icon = name => '<svg class="life-icon" aria-hidden="true" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="' + (glyphs[name] || glyphs.dot) + '"/></svg>'
const when = v => v ? esc(v.slice(5,16).replace('T',' ')) : ''
const button = (action, title, extra='') => '<button type="button" class="life-lite" data-life="'+action+'" '+extra+'>'+title+'</button>'
const item = (s, id) => s.view.modules.find(m => m.id===id)
const formValue = (form, key) => String(new FormData(form).get(key) || '').trim()

function today(s) {
  s.root.innerHTML = '<div class="life-wrap life-today">'+
  '<section class="life-card life-talk"><header class="life-head"><h2>'+icon('dialog')+'对话</h2><span class="life-fine">本地指令</span></header>'+
  '<div class="life-log" role="log" aria-label="共享会话"></div>'+
  '<div class="life-prompts">'+[['今天第一件事是什么','第一件事？'],['十分钟后再叫我','10 分钟后'],['今天别催','今天别催']].map(([text,short]) =>
     button('prompt','<span class="life-long">'+text+'</span><span class="life-short">'+short+'</span>','aria-label="'+text+'" data-phrase="'+text+'"')).join('')+'</div>'+
  '<form class="life-chat" data-form="chat"><div class="life-compose"><input autocomplete="off" name="text" type="text" maxlength="240" aria-label="和 Halo 对话" required placeholder="告诉 Halo 你想做什么…"><button class="life-solid life-round" aria-label="发送给本机 Halo">'+icon('send')+'</button></div>'+
  '<label class="life-check"><input type="checkbox" name="private">本次不记，仅查询</label></form></section>'+
  '<section class="life-card life-plans"><header class="life-head"><h2>'+icon('agenda')+'我的待办</h2><span class="life-count"></span></header>'+
  '<form class="life-add" data-form="add"><label class="life-label">新待办<input name="title" maxlength="100" required type="text" autocomplete="off" placeholder="添加一件事"></label>'+
  '<select name="minutes" aria-label="多久后提醒"><option value="0">不提醒</option><option value="1">1 分钟</option><option value="10">10 分钟</option><option value="30">30 分钟</option><option value="60">1 小时</option></select>'+
  '<button class="life-solid" aria-label="添加待办">'+icon('add')+'</button></form>'+
  '<div class="life-tasks"></div><div class="life-quiet"></div></section></div>'
}

function updateToday(s) {
  const {view:v,root} = s
  const log = root.querySelector('.life-log')
  const messages = v.messages.map(m => '<div class="life-line"><p class="life-question">'+esc(m.q)+'</p>'+
   '<p class="life-answer">'+esc(m.a)+'</p><small class="life-time">'+(m.device==='companion'?'手机':'电脑')+' · '+when(m.ts)+'</small></div>').join('')
  const html = messages || '<div class="life-greeting"><span class="life-signal">'+icon('voice')+'</span><strong>从一件小事开始</strong><p>试试输入「添加任务 晚饭后散步」。<br>可以稍后提醒，也可以让今天安静下来。</p></div>'
  if (html!==s.chatHTML) {
    const atEnd = log.scrollHeight-log.scrollTop-log.clientHeight < 60 || !s.chatHTML
    log.innerHTML = html
    s.chatHTML = html
    if (atEnd) log.scrollTop = log.scrollHeight
  }
  const active = v.tasks.filter(t => t.active)
  const past = v.tasks.filter(t => !t.active).reverse()
  root.querySelector('.life-count').textContent = active.length+' 项待办'
  const lines = active.map(t => {
    const attrs = 'data-id="'+esc(t.id)+'" data-version="'+t.version+'"'
    const actions = (t.state==='doing' ? '' : button('doing','开始',attrs)) +
      button('later','稍后 10 分钟',attrs) + button('done','完成',attrs)+button('cancel','取消',attrs)
    return '<article class="life-task"><div class="life-taskrow"><button type="button" class="life-mark" aria-label="完成 '+esc(t.title)+'" data-life="done" '+attrs+'>'+icon('check')+'</button><div><strong>'+esc(t.title)+'</strong><small>'+(t.sample?'演示 · ':'')+esc(t.label)+(t.due?' · '+when(t.due)+' 提醒':'')+'</small></div></div>'+
      (t.reminder?'<p class="life-hint">'+esc(t.reminder)+'</p>':'')+'<div class="life-job-actions">'+actions+'</div></article>'
  }).join('') || '<p class="life-empty">暂时没有待办，给自己留点空闲。</p>'
  const pastHTML = past.length ? '<details><summary>已结束 · '+past.length+'</summary>'+past.map(t=>'<p class="life-past">'+esc(t.title)+' · '+esc(t.label)+'</p>').join('')+'</details>' : ''
  if (s.taskHTML!==lines+pastHTML) {
    const dest = root.querySelector('.life-tasks')
    const opened = dest.querySelector('details')?.open
    dest.innerHTML = s.taskHTML = lines+pastHTML
    if (opened && dest.querySelector('details')) dest.querySelector('details').open = true
  }
  root.querySelector('.life-quiet').innerHTML = '<span class="life-fine">'+(v.day_quiet?'今天已暂停追问': v.quiet?'提醒已延后':'仅在页面内提醒')+'</span>'+button('quiet', v.day_quiet?'恢复提醒':'今天别催')
}

function listCards(s, records, memory) {
  return records.map(r => {
    const name = item(s, r.module)?.name || ''
    const tag = r.tag && r.tag!==r.text ? ' · '+esc(r.tag) : ''
    return '<article class="life-entry"><div class="life-row"><span>'+esc(name)+tag+(r.sample?' · 演练':'')+'</span><time>'+when(r.at)+'</time></div>'+
    '<p>'+esc(r.text)+'</p>'+(r.detail?'<p class="life-detail">'+esc(r.detail)+'</p>':'')+
    '<small>'+esc(r.source)+(r.corrected_at?' · 已更正':'')+'</small>'+
    (memory?'<div class="life-row end">'+(!r.tag?button('correct','更正','data-id="'+esc(r.id)+'"'):'')+
      button('preview','遗忘范围','data-id="'+esc(r.id)+'"')+'</div>':'')+'</article>'
  }).join('') || '<div class="life-empty">这里还没有符合条件的记录。</div>'
}

function modules(s) {
  s.module = s.module || 'sleep'
  s.root.innerHTML = '<div class="life-wrap life-modules"><section class="life-card life-index"><header class="life-head"><h2>生活模块</h2><span class="life-fine">14 项</span></header><div class="life-nav"></div></section><div class="life-panel"></div></div>'
}
function updateModules(s) {
  const root = s.root, m = item(s,s.module)
  const nav = root.querySelector('.life-nav')
  if (!m) return
  const menu = s.view.modules.map(t => '<button type="button" data-life="module" data-module="'+esc(t.id)+'" aria-pressed="'+(s.module===t.id)+'">'+icon(t.id)+esc(t.name)+(t.paused?'<small>已暂停</small>':'')+'</button>').join('')
  if (s.menu!==menu) {
    nav.innerHTML=s.menu=menu
    nav.querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest',inline:'nearest'})
  }
  const revision=m.id+String(m.paused)
  const panel=root.querySelector('.life-panel')
  if (revision!==s.moduleKey) {
    s.moduleKey=revision
    const tags = m.tags.map(t=>button('tag',esc(t),'data-tag="'+esc(t)+'"')).join('')
    const needNote = ['growth','agenda'].includes(m.id)
    panel.innerHTML='<section class="life-card life-record"><header class="life-head"><h2>'+icon(m.id)+esc(m.name)+'</h2>'+button('pause',m.paused?'恢复此模块':'暂停此模块')+'</header>'+
      (m.paused ? '<p>已暂停并隐藏这部分记录。恢复后才会再次显示。</p>' :
      '<p class="life-intro">'+esc(m.intro)+'</p><div class="life-status">'+esc(m.status)+'</div>'+
      '<form data-form="record" class="life-form">'+
      (m.id==='info'?'<label>资料来源<input name="source" required maxlength="120" placeholder="'+esc(m.example)+'"></label>':'')+
      '<label>'+(m.id==='info'?'摘记':needNote?'先填写，再选下方类型':'新记录')+
      '<textarea name="text" rows="2" maxlength="'+(m.id==='agenda'?100:240)+'" placeholder="'+esc(m.id==='info'?'输入摘记，可在记忆页搜索':m.example)+'" required></textarea></label>'+
      '<div class="life-entry-actions">'+tags+(!needNote?'<button class="life-solid" type="submit">保存记录</button>':'')+'</div></form>'+
      '<p class="life-hint life-summary"></p>'+
      (m.id==='info'?'<form data-form="research" class="life-query"><input type="search" name="query" aria-label="在本地资料中查找" maxlength="60" placeholder="输入感兴趣的关键词" required><button type="submit" class="life-lite">查找资料</button></form><p class="life-fine">离线匹配近 30 天的手动摘记，按相关性与新鲜度展示最多 5 条。</p><div class="life-research"></div>':'')+
      (m.id==='work'?'<div class="life-virtual"></div>':''))+'</section><section class="life-card life-recent" '+(m.paused?'hidden':'')+'><header class="life-head"><h2>最近记录</h2>'+button('memory','查看时间线 '+icon('arrow'))+'</header><div class="life-results"></div></section>'
  }
  if (!m.paused) {
    panel.querySelector('.life-summary').textContent=m.summary
    const rows=s.view.records.filter(r=>r.module===s.module).slice(0,4)
    panel.querySelector('.life-results').innerHTML=listCards(s,rows,false)
    if(m.id==='info') panel.querySelector('.life-research').replaceChildren()
    if(m.id==='work') {
      const desk=s.view.virtual
      panel.querySelector('.life-virtual').innerHTML=desk?'<div class="life-window"><header class="life-head"><h2>演练 · '+esc(desk.window)+'</h2>'+button('desk','退出演练','data-op="close" data-version="'+desk.version+'"')+'</header>'+
        ['已确认保存进度','已记录遗留问题','已安排下次第一步'].map((name,i)=>button('desk',(desk.checked.includes(i)?icon('check'):icon('dot'))+name,'data-op="check" data-step="'+i+'" data-version="'+desk.version+'" '+(desk.checked.includes(i)?'disabled':''))).join('')+
        '<p class="life-fine">只操作虚拟清单。没有访问或保存真实项目。</p></div>':''
    }
  }
}

function showResults(s, limit=30) {
  const form=s.root.querySelector('.life-search')
  const term=formValue(form,'q').toLocaleLowerCase()
  const mod=formValue(form,'mod'), day=formValue(form,'day')
  const match=s.view.records.filter(r=>(!mod||r.module===mod) && (!day||r.at.startsWith(day)) &&
      [r.text,r.source,r.tag].join(' ').toLocaleLowerCase().includes(term))
  s.matched=match
  s.root.querySelector('.life-count').textContent=match.length+' 条'
  s.root.querySelector('.life-results').innerHTML=listCards(s,match.slice(0,limit),true)+
      (match.length>limit?button('more','再看 30 条','data-limit="'+(limit+30)+'"'):'')
  s.root.querySelector('[data-life="export"]').disabled=!match.length
}

function memory(s) {
  const opts=s.view.modules.map(m=>'<option value="'+esc(m.id)+'">'+esc(m.name)+'</option>').join('')
  s.root.innerHTML='<div class="life-wrap life-memory"><section class="life-card"><header class="life-head"><h2>'+icon('journal')+'私人时间线</h2><span class="life-count"></span></header>'+
  '<p class="life-fine">只在电脑上查看手记。暂停的模块会隐藏，搜索不会联网。</p>'+
  '<form class="life-search"><input type="search" name="q" placeholder="搜索文字或来源" aria-label="查找记录"><select name="mod" aria-label="筛选模块"><option value="">所有模块</option>'+opts+'</select><input type="date" name="day" aria-label="按日期筛选">'+button('reset','重置')+'</form>'+
  '<div class="life-row">'+button('sample','新增遗忘演练样本')+button('export','导出所选范围')+'</div><div class="life-results"></div></section></div>'
  s.root.querySelector('.life-search').addEventListener('input',()=>showResults(s))
}

function review(s, title, description, label, text, ok, submit) {
  const d=document.createElement('dialog')
  d.className='life-dialog'
  d.setAttribute('aria-label',title)
  d.innerHTML='<form><header class="life-head"><h2>'+esc(title)+'</h2><button type="button" data-life="close-dialog" class="life-lite" aria-label="取消">'+icon('close')+'</button></header>'+
      '<p>'+esc(description)+'</p>'+(label?'<label>'+esc(label)+'<textarea name="value" required maxlength="240">'+esc(text)+'</textarea></label>':'')+
      '<div class="life-row end"><button type="button" data-life="close-dialog" class="life-lite">取消</button><button class="life-solid">'+esc(ok)+'</button></div></form>'
  s.root.append(d)
  d.onclose=()=>d.remove()
  d.querySelector('form').onsubmit=async e=>{
    e.preventDefault()
    const btn=e.currentTarget.querySelector('.life-solid')
    btn.disabled=true
    try {
      const result=await submit(formValue(e.currentTarget,'value'))
      if (result) d.close()
    } finally { btn.disabled=false }
  }
  d.showModal()
}

async function act(s, action, body) {
  if (s.busy) return null
  const before=s.view.revision
  s.busy=true
  try {
    const result=await s.api.act(action, body)
    if (result?.stop) await s.api.stop()
    if (result?.reply && (action!=='chat'||body.private||result.stop||before===s.view.revision||s.view.messages?.at(-1)?.a!==result.reply)) s.api.notice(result.reply)
    return result
  } finally { s.busy=false }
}

function chat(s,text,privateMode=false) {
  const task=s.view.tasks.find(t=>t.id===s.view.target) || s.view.tasks.find(t=>t.active)
  const body={text,private:privateMode}
  if(task) Object.assign(body,{target:task.id,version:task.version})
  return act(s,'chat',body)
}

async function click(s, e) {
  const btn=e.target.closest('[data-life]')
  if (!btn || !s.root.contains(btn)) return
  const a=btn.dataset.life
  if(a==='close-dialog') { btn.closest('dialog')?.close(); return }
  const m=s.view.modules && item(s,s.module)
  if(a==='prompt') return chat(s,btn.dataset.phrase,!!s.root.querySelector('input[name=private]')?.checked)
  if(a==='quiet') return act(s,'quiet',{enabled:!s.view.day_quiet})
  if(['doing','later','done','cancel'].includes(a)) {
    return act(s,'task',{id:btn.dataset.id, version:Number(btn.dataset.version),state:a})
  }
  if(a==='module') {s.module=btn.dataset.module;updateModules(s);return}
  if(a==='pause') return act(s,'pause',{module:m.id,paused:!m.paused})
  if(a==='memory') return s.api.go('memory')
  if(a==='desk'){
    const params={op:btn.dataset.op,version:Number(btn.dataset.version)}
    if(params.op==='check') params.step=Number(btn.dataset.step)
    return act(s,'desk',params)
  }
  if(a==='tag') {
    const form=btn.closest('form')
    const tag=btn.dataset.tag
    const text=formValue(form,'text')
    if (['agenda','growth'].includes(m.id) && !text) return form.reportValidity()
    const saved=await act(s,'record',{module:m.id,text,tag})
    if(saved && formValue(form,'text')===text)form.reset()
    return
  }
  if(a==='sample') return act(s,'sample',{})
  if(a==='more') return showResults(s,Number(btn.dataset.limit))
  if(a==='reset') {s.root.querySelector('.life-search').reset();showResults(s);return}
  if(a==='export') {
    const data=s.matched.slice()
    return review(s,'导出手记','将生成包含当前 '+data.length+' 条手记、来源和时间的本地明文 JSON 文件。仅供自己保管，不上传。','','','导出到本机',()=>{
      if(s.matched!==data && JSON.stringify(data)!==JSON.stringify(s.matched)) {
        s.api.notice('记录已变化，请重新核对。'); return true
      }
      const link=document.createElement('a')
      link.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}))
      link.download='Halo-手记-'+crypto.randomUUID()+'.json'
      link.click()
      setTimeout(()=>URL.revokeObjectURL(link.href),1000)
      return true
    })
  }
  const r=s.view.records?.find(row=>row.id===btn.dataset.id)
  if (!r) return
  const scope={id:r.id,version:r.version}
  if(a==='correct') return review(s,'更正手记','此次更正仅作用于「'+r.text+'」，相关汇总和搜索也会更新。','修正内容',r.text,'确认更正',
    value=>act(s,'correct',{...scope,text:value,confirmed:true}))
  if(a==='preview') {
    const result=await s.api.act('preview',scope)
    if(!result)return
    if(!result.ticket)return review(s,'遗忘范围',result.reply,'','','知道了',()=>true)
    return review(s,'再次核对遗忘范围','「'+r.text+'」\n'+result.reply,'输入「遗忘演练样本」确认','','确认遗忘',
      value=>act(s,'forget',{...scope,ticket:result.ticket,confirmation:value}))
  }
}

async function submit(s,e) {
  e.preventDefault()
  const form=e.target
  const kind=form.dataset.form
  if(!kind) return
  const text=formValue(form,'text')
  const title=formValue(form,'title')
  let result
  if(kind==='chat')result=await chat(s,text,form.elements.private.checked)
  if(kind==='add')result=await act(s,'add',{title,minutes:Number(formValue(form,'minutes'))})
  if(kind==='record')result=await act(s,'record',{text,module:s.module,source:formValue(form,'source')})
  if(kind==='research'){
    const result=await act(s,'research',{query:formValue(form,'query')})
    if(result?.matches && form.isConnected){
      const hits=result.matches.map(id=>s.view.records.find(r=>r.id===id)).filter(Boolean)
      s.root.querySelector('.life-research').innerHTML=listCards(s,hits,false)
    }
    return
  }
  if(result && text===formValue(form,'text') && title===formValue(form,'title')) form.reset()
}

function render(root,view,api) {
  if(!root || !view) return
  let s=states.get(root)
  const key=api.page+'|'+api.role+'|'+String(!!view.guest)
  if(!s || s.key!==key || !root.querySelector('.life-wrap')) {
    if(s) s.listeners.abort()
    s={root,view,api,key,listeners:new AbortController()}
    states.set(root,s)
    const options={signal:s.listeners.signal}
    root.addEventListener('submit',e=>submit(s,e),options)
    root.addEventListener('click',e=>click(s,e),options)
    if(view.guest || (api.role==='companion' && api.page!=='today')) {
      root.innerHTML='<div class="life-wrap life-card">当前模式已隐藏私人信息。</div>';return
    }
    if(api.page==='today') today(s)
    else if(api.page==='life') modules(s)
    else if(api.page==='memory') memory(s)
    else return
  }
  s.view=view
  s.api=api
  if(view.guest || (api.role==='companion' && api.page!=='today'))return
  const fingerprint=[view.revision,view.quiet,view.day_quiet,view.modules?.find(m=>m.id==='study')?.summary].join('|')
  if(s.fingerprint===fingerprint)return
  s.fingerprint=fingerprint
  if(api.page==='today') updateToday(s)
  if(api.page==='life') updateModules(s)
  if(api.page==='memory') showResults(s)
}
window.HaloLife={render}
})()
