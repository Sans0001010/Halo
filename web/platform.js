/* Halo · local exercises. No external calls, images or plugin-supplied markup. */
(() => {
  'use strict'
  const tabs = {extensions: '插件与技能', budget: '费用与额度', safety: '权限自检', releases: '更新演练'}
  const engines = {'food-tile.v1': '模拟猫碗', 'pulse.v1': '模拟心跳'}
  const kinds = {development:'开发', research:'研究', voice:'语音', text:'文本', tools:'工具', search:'搜索'}
  const reason = {clear:'清晰', frozen:'画面冻结', occluded:'遮挡', shifted:'移位', offline:'离线'}
  const levels = {full:'足量', empty:'空', low:'偏少', unknown:'未知'}
  const states = new WeakMap()
  const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({
    '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
  })[ch])
  const options = (items, current) => Object.entries(items).map(([key,label]) =>
    `<option value="${esc(key)}" ${key === String(current) ? 'selected' : ''}>${esc(label)}</option>`).join('')
  const action = (id,label,primary=false,disabled=false) =>
    `<button type="button" data-plat-action="${id}" class="plat-btn ${primary ? 'plat-primary' : ''}" ${disabled ? 'disabled':''}>${label}</button>`
  const badge = (s,on=false) => `<span class="plat-badge ${on ? 'plat-on' : ''}">${esc(s)}</span>`
  const field = (key,label,content) =>
    `<label class="plat-field"><span>${label}</span><select name="${key}">${content}</select></label>`
  const amount = (key,label,value,max=100,placeholder='未设置') =>
    `<label class="plat-field"><span>${label}</span><input type="number" min="0" max="${max}" step="0.01"
        name="${key}" value="${value == null ? '' : value / 100}" placeholder="${placeholder}"></label>`
  const heading = (a,b) => `<div class="plat-split"><h3>${a}</h3>${b}</div>`
  const svg = kind => `<svg class="plat-icon" width="34" height="34" viewBox="0 0 24 24" aria-hidden="true"
    stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" fill="none">${kind === 'food-tile.v1' ?
      '<path d="M3 11h18a9 9 0 0 1-18 0Z M6 11a3 3 0 0 1 4-4 3 3 0 0 1 6 0 3 3 0 0 1 3 4 M8 20h8"/>' :
      '<path d="M2 12h4l3-8 5 16 3-8h5"/>'}</svg>`

  function plugin(row) {
    const list = row.versions
    const entry = row.entry
    const active = row.valid && entry.granted
    const on = active && entry.enabled
    const current = row.valid ? list.find(m => m.key === entry.key) : list[0]
    const choice = list.find(m => m.key !== current.key)
    const bowl = current.engine === 'food-tile.v1'
    const source = bowl ? '8 × 8 合成猫碗区域' : '单次模拟时钟值'
    const target = bowl ? '余量等级和画面质量' : '在线状态'
    const output = entry?.result
    const feedback = !output ? '' : bowl
      ? `余量${levels[output.level]} · ${reason[output.quality]}`
      : '已收到一次模拟心跳'
    const apply = !active ? current : choice
    const scenes = bowl ? {low:'偏少样本',empty:'空碗样本',full:'足量样本',occluded:'遮挡',frozen:'冻结',shifted:'移位',offline:'离线'} : {tick:'模拟心跳'}
    return `<article class="plat-card" data-plat-plugin="${esc(row.id)}" data-plat-key="${esc(apply?.key)}">
      <div class="plat-split">
        <div class="plat-identity">${svg(current.engine)}
          <div><h3>${esc(current.name)}</h3><small>v${esc(current.version)} · ${esc(current.id)}</small></div>
        </div>
        ${badge(!entry ? '待登记' : !row.valid ? '清单已变更' : !active ? '已撤权' : on ? '已启用' : '已停用', on)}
      </div>
      <p>只接收${source}，输出${target}。不读家庭数据，无网络权限。</p>
      ${active ? `<div class="plat-line">${action(on ? 'disable' : 'enable',on ? '停用' : '启用示例',!on)}
         ${action('revoke','撤权')}${row.can_revert ? action('rollback','回退版本') : ''}</div>` : ''}
      ${on ? `<div class="plat-line">${field('scene','测试输入',options(scenes))}
          ${action('test','运行样例',true)}</div>
          ${feedback ? `<output class="plat-note" aria-live="polite">${esc(feedback)}</output>` : ''}
          ${bowl ? `<div class="plat-line">${field('threshold','偏少阈值',options(Object.fromEntries([10,20,25,35,45,60,entry.threshold].map(n=>[n,n+'%'])),entry.threshold))}${action('configure','保存阈值')}</div>` : ''}
        ` : ''}
      ${apply ? `<details class="plat-details" ${!active ? 'open' : ''}><summary>${!active ? '登记前核对' : '可选版本'} · v${esc(apply.version)}</summary>
        <p>演练区只登记声明，授权 ${engines[apply.engine]}，样本保留 0 秒。登记后默认停用。</p>
        <div class="plat-line">${action('install',active ? '切换到此版本' : '同意并登记示例',!active)}</div></details>` : ''}
      <details class="plat-details"><summary>接口与权限</summary>
        <p>${esc(current.subscribes[0])} → ${esc(current.publishes[0])}</p>
        <p>固定解释器 · 800 毫秒超时 · 不接受外部代码 · 无系统动作</p>
        ${entry ? action('uninstall','移出演练区') : ''}</details>
    </article>`
  }

  function extensions(v) {
    const skill = v.skills[0] || {engine:'food-tile.v1',threshold:3,cooldown:90,cancel:'guest'}
    return `<div class="plat-grid">${v.catalog.map(plugin).join('')}</div>
      ${!v.catalog.length || v.rejected ? `<p>没有更多可用声明。拦截不兼容清单 ${v.rejected} 份。</p>` : ''}
      <article class="plat-card">
        ${heading('组合模拟技能',badge('仅本页演练'))}
        <p>合成输入 15 秒一次，连续达到条件时记录一条提醒，取消条件会清除累计。</p>
        <div class="plat-line">
          ${field('engine','触发源',options({'food-tile.v1':'模拟猫粮偏少','pulse.v1':'模拟时钟心跳'},skill.engine))}
          ${field('threshold','连续满足',options({1:'1 次',2:'2 次',3:'3 次',4:'4 次',5:'5 次'},skill.threshold))}
          ${field('effect','动作',options({card:'提醒卡片',marker:'时间线标记'},skill.effect))}
          ${field('cooldown','冷却',options({30:'30 秒',90:'90 秒',300:'5 分钟'},skill.cooldown))}
          ${field('cancel','取消条件',options({guest:'出现访客',offline:'离线'},skill.cancel))}
        </div>
        <div class="plat-line">${action('skill','保存并演练',true)}${action('skill_back','恢复上一版',false,v.skills.length<2)}</div>
        ${v.trace.length ? `<ol class="plat-trace">${v.trace.map(line=>`<li>${esc(line)}</li>`).join('')}</ol>` : ''}
      </article>`
  }

  function budget(v) {
    const b = v.budget
    const pct = n => n == null ? '未知' : (n/100) + '%'
    const usd = n => n == null ? '未设置' : '$' + (n/100).toFixed(2)
    const spent = Object.values(b.spent).reduce((x,y)=>x+y,0)
    const rows = Object.entries(b.pending).map(([key,row])=>
      `<div class="plat-reservation" data-plat-reservation="${esc(key)}">
        <span>${kinds[row.kind]} · ${row.provider==='week' ? pct(row.estimate) : usd(row.estimate)}</span>
        ${action('settle','按预估结算')}${action('cancel','取消预留')}</div>`).join('')
    return `<article class="plat-card">
      ${heading('实际账户',badge('未接入'))}
      <div class="plat-line"><span>共享周用量未知</span><span>API 月预算未设置</span><span>自动开发、研究与付费均关闭</span></div>
      </article>
      <article class="plat-card">
        ${heading('模拟预算',badge(b.week))}
        <p>试算以百分比和美元分开记账。下方设置不会改变真实预算或发起付费调用。</p>
        <div class="plat-grid">
          <div class="plat-box">
            <small>模拟共享周余额</small><strong>${pct(b.remaining)}</strong>
            <p>开发已用 ${pct(b.used.development)} · 研究已用 ${pct(b.used.research)} · 在途 ${pct(b.reserved_week)}</p>
            <p class="plat-status">${esc(b.weekly_status)}</p>
          </div>
          <div class="plat-box">
            <small>本模拟月已结算 / 上限</small><strong>${usd(spent)} / ${usd(b.month_limit)}</strong>
            <p>预留 ${usd(b.reserved_api)} · ${b.warning ? '已达到 80% 预警线' : '预警线 80%'}</p>
            <p class="plat-status">${esc(b.api_status)}</p>
          </div>
        </div>
        <div class="plat-line">
          ${amount('remaining','可用周余额 %',b.remaining,100,'读数未知')}
          ${amount('development','开发上限 %',b.limits.development)}
          ${amount('research','研究上限 %',b.limits.research)}
          ${amount('month_limit','月上限 USD',b.month_limit,10000)}
        </div>
        <div class="plat-line">
          ${field('fresh','读数时效',options({yes:'最新',no:'已过期'},b.fresh?'yes':'no'))}
          ${field('paused','开发与研究',options({yes:'本周暂停',no:'试算允许'},b.paused?'yes':'no'))}
          ${action('setup','保存试算',true)}${action('example','代入示例值')}
        </div>
        <p>周余额触及 30% 即停止。示例使用余额 68%、开发 10%、研究 5% 与 50 美元模拟月上限。</p>
        <details class="plat-details"><summary>下个窗口与分类账</summary>
          <div class="plat-line">${amount('next_development','下个窗口开发 %',b.next.development)}${amount('next_research','下个窗口研究 %',b.next.research)}
          ${action('schedule','暂存分配')}${action('advance','模拟进入下个窗口')}</div>
          <p>${Object.entries(b.spent).map(([k,n])=>kinds[k]+' '+usd(n)).join(' · ')}</p>
        </details>
      </article>
      <article class="plat-card">
        ${heading('模拟在途预留',badge(Object.keys(b.pending).length+' 项'))}
        <div class="plat-line">
          ${field('category','预留项目',options(Object.fromEntries(['week.development','week.research','api.voice','api.text','api.tools','api.search','api.development']
              .map(key=>[key,(key.startsWith('week')?'周额度 · ':'API · ')+kinds[key.split('.')[1]]]))))}
          ${amount('estimate','份额 % 或美元',100,10000,'未知则拦截')}${action('reserve','试算预留',true)}
        </div>${rows}
      </article>`
  }

  function safety(v) {
    return `<article class="plat-card">
      ${heading('敏感动作核验',badge('无实际执行端'))}
      <p>可信设备、机主身份、每次请求的具体对象和有效期都要一致。永久删除和付款需二次核准。网页、旁人语音或插件都不能授权。</p>
      <div class="plat-grid">
        <div class="plat-box"><small>模拟外发</small><h4>示例联系人甲 · 模拟信箱</h4><p>“下午三点确认练习时间。” 无附件。</p></div>
        <div class="plat-box"><small>模拟付款</small><h4>演示商店 · 25.00 元</h4><p>人民币。回执丢失时先核对，禁止重试。</p></div>
      </div>
      <p>模拟删除目标为「模拟:/练习/示例.txt」，只对虚构条目进行策略判断。</p>
      <div class="plat-line">${action('guard','运行核准自检',true)}</div>
      ${v.guard.length ? `<ul class="plat-trace">${v.guard.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>` : ''}
      </article>`
  }

  function releases(v) {
    const r = v.latest
    return `<article class="plat-card">
      ${heading('英语提醒修复',badge('模拟运行 v'+v.current,true))}
      <p>重现手机离线完成任务、重新上线后又收到旧提醒的问题。每次检查都使用虚构任务和隔离进程，只切换演练规则。</p>
      <div class="plat-line">${field('candidate','候选版本',options({
        fixed:'1.0.1 · 取消旧提醒',broken:'1.0.2 · 启动失败',lost_task:'1.0.3 · 任务恢复故障',expanded:'1.1.0 · 请求摄像头权限',regress:'1.1.1 · 旧缺陷重现'}))}
        ${action('check','复现并检查',true)}</div>
      ${r ? `<div class="plat-box">
          ${r.version ? `<small>v${esc(r.source)} → v${esc(r.version)}</small>` : ''}
          <h4>${esc(r.reason)}</h4>
          ${r.extra ? `<p>新增权限 · ${r.extra.length ? '摄像头视频流，已拦截' : '无'}</p>` : ''}
          ${r.baseline!=null ? `<p>已完成任务重复提醒 ${r.baseline} 次 → ${r.reminders} 次。正常提醒 ${r.normal} 次。旧版恢复检查${r.recovery?'通过':'失败'}。</p>` : ''}
          ${v.review ? `<p>只影响演练规则。批准后检查启动与任务恢复，异常将自动退回旧版。核准两分钟内有效。</p>
            <div class="plat-line">${action('reject','拒绝')}${action('approve','批准演练切换',true)}</div>` : ''}
        </div>` : ''}
      ${v.previous ? action('restore','手动回退到 v'+esc(v.previous)):''}
      </article>`
  }

  function paint(root,s) {
    const v=s.view
    const body={extensions,budget,safety,releases}[s.tab](v)
    root.innerHTML=`<div class="plat-shell">
      <div class="plat-top"><div class="plat-tabs" role="group" aria-label="平台分区">
      ${Object.entries(tabs).map(([k,title])=>`<button type="button" data-plat-tab="${k}" aria-pressed="${s.tab===k}">${title}</button>`).join('')}
      </div>${badge('本机演练 · 不发布',true)}</div>
      ${body}
      ${v.history.length ? `<details class="plat-card plat-details"><summary>最近的演练记录</summary>
        <ul class="plat-trace">${v.history.map(log=>`<li><time>${esc(new Date(log.at).toLocaleTimeString('zh-CN'))}</time>　${esc(log.what)}</li>`).join('')}</ul>
      </details>` : ''}
      </div>`
  }

  async function click(root,s,event) {
    const btn=event.target.closest('button[data-plat-action],button[data-plat-tab]')
    if (!btn || s.busy || !root.contains(btn)) return
    if (btn.dataset.platTab) {
      s.tab=btn.dataset.platTab
      paint(root,s)
      root.querySelector('[aria-pressed="true"]')?.focus({preventScroll:true})
      return
    }
    const id=btn.dataset.platAction
    const card=btn.closest('.plat-card')
    const val=k=>card.querySelector('[name="'+k+'"]').value
    const cents=k=>val(k)===''?null:Math.round(Number(val(k))*100)
    const row=card.dataset.platPlugin
    let name=id, data={}
    if (row) {
      name='extension_'+id
      data={id:row}
      if (id==='install') data.key=card.dataset.platKey
      if (id==='test') data.scene=val('scene')
      if (id==='configure') data.threshold=Number(val('threshold'))
    } else if (id==='skill') {
      data={engine:val('engine'),threshold:Number(val('threshold')),effect:val('effect'),cooldown:Number(val('cooldown')),cancel:val('cancel')}
    } else if (s.tab==='budget') {
      name='budget_'+id
      if (id==='example') {
        name='budget_setup'
        data={remaining:6800,development:1000,research:500,month_limit:5000,fresh:true,paused:false}
      } else if (id==='setup') {
        data={remaining:cents('remaining'),development:cents('development'),research:cents('research'),
              month_limit:cents('month_limit'),fresh:val('fresh')==='yes',paused:val('paused')==='yes'}
      } else if (id==='schedule') data={development:cents('next_development'),research:cents('next_research')}
      else if (id==='reserve') {
        const [provider,kind]=val('category').split('.')
        data={provider,kind,estimate:cents('estimate')}
      } else if (id==='settle'||id==='cancel') {
        name='budget_settle'
        const key=btn.closest('[data-plat-reservation]').dataset.platReservation
        data={key,actual:id==='cancel'?0:s.view.budget.pending[key].estimate}
      }
    } else if (s.tab==='releases') {
      name='release_'+id
      if (id==='check') data={candidate:val('candidate')}
      else if (id==='restore') { name='release_rollback'; data={current:s.view.current} }
      else if (s.view.review) data={ticket:s.view.review.ticket,fingerprint:s.view.review.fingerprint}
    }
    s.busy=true
    btn.disabled=true
    try {
      const result=await s.api.act(name,data)
      if (result?.message) s.api.notice(result.message)
    } finally { s.busy=false; btn.disabled=false }
  }

  window.HaloPlatform={render(root,view,api) {
    if (!view?.catalog) {
      root.textContent='当前会话无法访问平台演练，请在电脑端检查访客模式。'
      const old=states.get(root)
      if (old) { old.view=null; old.signature=null }
      return
    }
    let s=states.get(root)
    if (!s) {
      s={tab:'extensions'}
      states.set(root,s)
      root.addEventListener('click',event=>click(root,s,event))
    }
    s.api=api
    s.view=view
    const signature=JSON.stringify(view)
    if (s.signature!==signature || !root.querySelector('.plat-shell')) {
      s.signature=signature
      paint(root,s)
    }
  }}
})()
