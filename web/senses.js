(() => {
  'use strict'
  const mounted = new WeakMap()
  const safe = s => String(s ?? '').replace(/[&<>"']/g, x => (
    {'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[x]))
  const time = stamp => stamp ? safe(stamp.slice(11, 19)) : '暂无'
  const date = stamp => safe(stamp.slice(5, 10).replace('-', ' 月 ') + ' 日')
  const first = {alarm: '闹钟停止', activity: '持续离床 2 分钟', interaction: '本人操作电脑', awake: '我起了'}
  const more = {snooze: '稍后提醒', returned: '回到床上', pet: '猫经过', unlock: '自动解锁', nap: '午睡',
    skip: '今天不播', advance: '推进 11 分钟', night: '深夜仍在电脑前', midnight: '跨过午夜'}
  const feeds = {sleep_end:'主睡眠结束', health_copy:'健康记录副本', late_sync:'旧睡眠记录',
    weather:'天气更新', old_weather:'天气过期', calendar:'一项日程'}
  const scenes = {idle:'空闲', meeting:'会议中', game:'对局中', work:'专注创作', quiet:'安静时段',
    visitor:'模拟访客', locked:'锁屏', boot:'重启未登录', logged_out:'已注销', switched:'切换用户', sleep:'系统休眠'}
  const levels = {empty: '空碗', low: '偏少', full: '足量'}
  const faults = {covered:'猫挡住', move:'机位变化', freeze:'冻结', glare:'反光', switch:'切换红外', offline:'断线'}
  const btn = (id, label, type='', props='') =>
    '<button type="button" data-sense-do="' + id + '" class="sense-btn ' + type + '" ' + props + '>' + label + '</button>'
  function batch(items, prefix='signal:', disable=false) {
    return Object.entries(items).map(([key, label]) =>
      btn(prefix + key, label, '', disable ? 'disabled' : '')).join('')
  }
  function list(items, value) {
    return Object.entries(items).map(([k, name]) =>
      '<option value="' + k + '"' + (k === value ? ' selected' : '') + '>' + name + '</option>').join('')
  }
  function detail(id, label, fragment) {
    return '<details class="sense-detail" data-sense-fold="' + id + '"><summary>' + label + '</summary>' + fragment + '</details>'
  }
  const scopes = v => '<div class="sense-tile sense-scopes">' + detail('access',
    '接入前核对范围 · 全部未授权',
    '<p>当前没有连接下面的设备或账户。以下是将来要逐项确认的最小读取范围。真实接入前还需要机主确认授权期限和撤销方式。</p>' +
    v.sources.map(([name, scope, state]) => '<div class="sense-scope"><b>' + safe(name) +
      '</b><span>' + safe(scope) + '</span><small>' + safe(state) + '</small></div>').join('')) + '</div>'
  const privacy = v => '<div class="sense-tile sense-trust"><div><h3>隐私与访客</h3>' +
    '<p>影响当前 Halo 会话。开启会停止外放并暂停感知。真实摄像头未接入。</p></div>' +
    '<div class="sense-row">' + ['privacy','guest'].map((id, i) => btn(id,
      (v[id] ? '退出' : '开启') + (i ? '访客模式' : '隐私模式'), v[id] ? 'sense-active' : '',
      'aria-pressed="' + v[id] + '"')).join('') + '</div></div>'
  function arc(v) {
    const markers = Array.from({length: 33}, (_, i) =>
      '<path transform="rotate(' + (i * 5.625 - 90) + ' 108 110)" d="M108 15v' + (i % 4 ? 4 : 9) + '"/>').join('')
    const minute = Number(v.now.slice(11, 13)) * 60 + Number(v.now.slice(14, 16))
    const angle = (minute / 1440) * 180 - 90
    return '<svg class="sense-arc" aria-hidden="true" viewBox="0 0 216 122" fill="none">' +
      '<path d="M7 110A101 101 0 0 1 209 110" stroke="#a2c3b9"/><g stroke="#7da69a">' + markers +
      '</g><circle r="8" cx="108" cy="9" transform="rotate(' + angle + ' 108 110)" fill="#f4b076" stroke="#fbfaf4" stroke-width="2"/>' +
      '<text x="108" y="78" text-anchor="middle" fill="#153d33" font-size="32" font-weight="600">' +
      time(v.now).slice(0, 5) + '</text><text x="108" y="101" text-anchor="middle" fill="#42685c" font-size="12">' +
      date(v.now) + ' · 模拟时钟</text></svg>'
  }
  function settings(v) {
    return detail('clock','晨间窗口与休息日',
      '<form class="sense-parameters" data-sense-form="window">' +
      ['start','end','late'].map((k,i) => '<label>' + ['开始','结束','晚睡时点'][i] +
        '<input type="time" required name="' + k + '" value="' + safe(v[k]) + '"></label>').join('') +
      '<label>开启日期<select name="schedule">' + list({daily:'每天', weekday:'周一至周五'},v.schedule) +
      '</select></label><button type="submit" class="sense-btn">保存观察时段</button></form>')
  }
  function summary(v) {
    const weather = v.weather?.payload, agenda = v.calendar?.payload
    const sleep = v.sleep_card
    const rows = [
      ['天气', weather ? safe(weather.place + ' · ' + weather.summary + ' ' + weather.degrees + ' °' + weather.unit) : '未更新，晨报略去'],
      ['日程', agenda ? safe(agenda.title) + ' · ' + time(agenda.start).slice(0,5) : '无可用日程'],
      ['睡眠', sleep ? date(sleep.observed_at) + ' · ' + Math.floor(sleep.payload.duration_s / 60) + ' 分钟' +
        (sleep.expires_at <= v.now ? ' · 已过期' : '') : '未同步']
    ]
    return '<div class="sense-facts">' + rows.map(([name, data]) =>
      '<div><span>' + name + '</span><b>' + data + '</b></div>').join('') + '</div>'
  }
  function observation(v) {
    const held = ['locked','boot','logged_out','switched','sleep'].includes(v.scene)
    const timeline = v.history.slice(0,5).map(e =>
      '<li><time>' + time(e.at) + '</time><span>' + safe(e.text) + '</span></li>').join('')
    const events = v.events.map(e =>
      '<span class="sense-pill">' + safe(first[e.kind] || feeds[e.kind]) + ' · 至 ' + time(e.expires_at).slice(0,5) + '</span>').join('')
    return '<div class="sense-state" role="status">' + arc(v) +
      '<div class="sense-content"><div class="sense-kicker">观察模式　/　主睡眠周期 ' + v.cycle +
      '</div><h2>' + safe(v.state) + '</h2><p>' + safe(v.reason) +
      '</p><p>仅使用本地模拟信号，不会播放音频或发出通知。</p></div>' +
      btn('signal:next','新建主睡眠周期','sense-outline') + '</div>' +
      '<div class="sense-layout"><div class="sense-stack"><div class="sense-tile">' +
      '<div class="sense-title"><h3>起床判断</h3><span class="sense-pill">已记录 ' + v.observations + ' 次</span></div>' +
      '<p>先点「持续离床」，再点「本人操作电脑」模拟自然醒。也可搭配闹钟停止。</p>' +
      '<div class="sense-actions sense-first">' + batch(first,'signal:',held) + '</div>' +
      (events ? '<div class="sense-row">' + events + '</div>' : '') +
      (v.delivery ? '<div class="sense-note"><b>本轮预览 · ' + safe(v.delivery.evidence.join(' + ')) +
         '</b><p>' + safe(v.delivery.text) + '</p></div>' : '') +
      (v.late_note ? '<div class="sense-note">晚睡观察已记录，本周期不再追问。</div>' : '') +
      detail('rare','其他信号与时间演练','<div class="sense-actions">' + batch(more) + '</div>') + settings(v) +
      '</div><div class="sense-tile"><div class="sense-title"><h3>模拟信息源</h3>' +
      btn('signal:' + (v.network ? 'network_loss' : 'network_back'), v.network ? '模拟断网' : '恢复模拟网络') +
      '</div>' + summary(v) + '<div class="sense-actions">' + batch(feeds,'signal:',!v.network || held) +
      '</div></div></div><div class="sense-stack"><div class="sense-tile"><h3>打扰判断</h3>' +
      '<div class="sense-parameters"><label>所在位置<select data-sense-select="home">' +
      list({home:'已确认在家',away:'在外',unknown:'无法确认'},v.home) +
      '</select></label><label>当前情境<select data-sense-select="scene">' + list(scenes,v.scene) +
      '</select></label></div>' + btn('signal:reminder','模拟普通提醒到期','sense-main sense-wide') +
      (v.reminder ? '<div class="sense-note" role="status">提醒去向 · ' + safe(v.routes[v.reminder.route]) +
        '<p>有效至 ' + time(v.reminder.expires) + '，过期后跳过。</p></div>' :
        '<p>切换为会议、对局或模拟访客，观察接下来的提醒会如何处理。</p>') +
      '</div><div class="sense-tile"><h3>最近的判断</h3>' +
      (timeline ? '<ol class="sense-log">' + timeline + '</ol>' : '<p>演练记录将在这里出现。</p>') +
      '</div></div></div>'
  }
  function chart(c) {
    function box(area, attrs) {
      const [x,y,w,h] = area
      return '<rect x="' + x * 3.6 + '" y="' + y * 1.4 + '" width="' + w * 3.6 +
        '" height="' + h * 1.4 + '" ' + attrs + '/>'
    }
    const dark = c.light === 'night'
    const base = dark ? '#183740' : '#e2eee9'
    const accent = dark ? '#74d6bd' : '#14675b'
    const stripes = Array.from({length:29}, (_,i) => '<path d="M' + (i*14) + ' 0v140"/>').join('')
    const food = c.result === '足量' ? 19 : c.result === '偏少' ? 5 : 0
    const grains = Array.from({length:food},(_,i) => '<circle cx="' + (180 + Math.cos(i*2.39)*Math.sqrt(i)*7) +
      '" cy="' + (70 + Math.sin(i*2.39)*Math.sqrt(i)*4) + '" r="3.3" fill="#d89e5c" stroke="#af7940"/>').join('')
    return '<svg viewBox="0 0 360 140" class="sense-map" aria-label="合成猫碗。绿框为观察区域，灰块为遮挡区" role="img">' +
      '<rect width="360" height="140" fill="' + base + '"/><g stroke="' + accent + '" opacity=".08">' + stripes +
      '<path d="M0 28H360 M0 56H360 M0 84H360 M0 112H360"/></g>' +
      '<g stroke="' + accent + '"><ellipse cx="180" cy="70" rx="47" ry="29" opacity=".5" fill="#fff"/>' +
      '<ellipse cx="180" cy="70" rx="36" ry="22" fill="' + base + '"/></g>' + grains +
      (c.result === '未知' ? '<text x="180" y="76" text-anchor="middle" font-size="18" fill="' + accent + '">?</text>' : '') +
      box(c.area, 'fill="none" stroke="' + accent + '" stroke-dasharray="5 3" stroke-width="2"') +
      box(c.room_area, 'fill="none" stroke="' + accent + '" stroke-dasharray="2 3" stroke-width="1"') +
      box(c.mask, 'fill="#506365" fill-opacity=".82"') +
      '<text x="348" y="19" fill="' + accent + '" text-anchor="end" font-size="11">合成示意</text>' +
      '<text x="' + (c.room_area[0] + c.room_area[2]/2)*3.6 + '" y="' +
      ((c.room_area[1] + c.room_area[3]/2)*1.4 + 4) + '" fill="' + accent +
      '" text-anchor="middle" font-size="11">' + (c.room_area[2] >= 18 && c.room_area[3] >= 10 ? '房间活动区' : '') + '</text></svg>'
  }
  function zoneForm(slot, c) {
    function rect(values, prefix, label) {
      return '<p>' + label + ' · 百分比</p><div class="sense-area">' +
        values.map((value,i) => '<label>' + ['左边距','上边距','宽','高'][i] +
        '<input name="' + prefix + i + '" type="number" inputmode="numeric" required step="1" min="' + (i<2 ? 0 : 1) +
        '" max="100" value="' + value + '"></label>').join('') + '</div>'
    }
    return detail('zone'+slot,'区域、遮挡与明暗校准',
      '<form data-sense-form="zone:' + slot + '">' + rect(c.area,'a','猫碗观察框') +
      rect(c.room_area,'r','房间活动区') + rect(c.mask,'m','遮挡区') +
      '<p>修改区域后，需要重新校准。校准仅使用合成的空碗、偏少和足量样本。</p>' +
      '<div class="sense-row"><button class="sense-btn" type="submit">保存区域</button>' +
      btn('preset:' + slot, '示例框') + '</div></form><div class="sense-row">' +
      ['day','night'].map((mode,i) => btn('calibrate:'+slot+':'+mode,
        '校准' + (i ? '夜视' : '白天') + (c.refs[mode] ? ' · 已校准' : ''),'',c.enabled ? '' : 'disabled')).join('') +
      '</div>')
  }
  function camera(slot, c) {
    const label = c.light === 'day' ? '切换夜视' : '切换白天'
    const off = !c.enabled
    return '<div class="sense-tile" data-sense-channel="' + slot + '"><div class="sense-title"><h3>' + slot +
      '　' + safe(c.name) + '</h3><span class="sense-pill">模拟 · ' + safe(c.status) + '</span></div>' +
      chart(c) + '<div class="sense-title" role="status"><b class="sense-readout">' + safe(c.result) +
      '</b><span>' + safe(c.reason) + '</span></div><div class="sense-ticks">' +
      Array.from({length:3},(_,i) => '<i class="' + (i < c.streak ? 'sense-lit' : '') + '"></i>').join('') +
      '</div><div class="sense-title"><span>连续低量 ' + c.streak + ' / 3</span><span>记录提示 ' + c.notices + ' 次</span></div>' +
      (c.alert ? '<p class="sense-note">请检查猫粮 · 连续两次足量后解除。已见 ' + c.filled + ' 次。</p>' : '') +
      '<div class="sense-actions sense-samples">' + batch(levels,'sample:'+slot+':',off) + '</div>' +
      '<div class="sense-row">' + btn('channel:'+slot,off ? '恢复本路演练' : '暂停本路') +
      btn('light:'+slot, label, '', off ? 'disabled' : '') +
      '</div><p>最后有效样本　' + (c.valid ? date(c.valid) + ' ' + time(c.valid) : '暂无') + '</p>' +
      detail('room'+slot,'房间活动演练','<p>' + safe(c.activity) + '</p><div class="sense-actions">' +
        batch(slot === 'A' ? {person:'区域变化',clear:'区域静止',bed_exit:'持续离床',returned:'回到床上'} :
          {person:'区域变化',clear:'区域静止'}, 'room:'+slot+':',off) + '</div>' +
        (slot === 'A' ? '<p>只有模拟持续离床才提供起床证据。需在观察页补充另一类独立信号。</p>' : '')) +
      detail('faults'+slot,'中断和异常演练','<div class="sense-actions">' + batch(faults,'sample:'+slot+':',off) + '</div>') +
      zoneForm(slot,c) + '</div>'
  }
  function home(v) {
    return '<div class="sense-tile sense-intro"><div><h3>双路合成画面</h3><p>每次取样推进模拟时钟 30 秒。连续三次清晰且偏少或空碗才提示一次。遮挡或断线会中断计数。</p></div>' +
      '<span class="sense-pill">模拟时间　' + time(v.now) + '</span></div><div class="sense-pair">' +
      camera('A',v.cameras.A) + camera('B',v.cameras.B) + '</div>'
  }
  function render(root, view, api) {
    if (!view?.cameras) return
    const key = [api.page, view.serial, view.privacy, view.guest].join(':')
    let box = mounted.get(root)
    if (!box) {
      box = {api,view,loading:false}
      mounted.set(root, box)
      async function run(action, data) {
        if (box.loading) return
        box.loading = true
        box.saving = action === 'zone' ? 'zone:'+data.slot : action === 'window' ? 'window' : null
        try {
          const result = await box.api.act(action, data)
          if (result?.message && action !== 'signal') box.api.notice(result.message)
        } finally {
          box.loading = false
          box.saving = null
        }
      }
      root.addEventListener('click', event => {
        const button = event.target.closest('[data-sense-do]')
        if (!button || button.disabled) return
        const [action, id, value] = button.dataset.senseDo.split(':')
        const sensor = box.view.cameras[id]
        if (action === 'signal') run(action,{kind:id})
        else if (action === 'privacy' || action === 'guest') run(action,{enabled:!box.view[action]})
        else if (action === 'channel') run(action,{slot:id,enabled:!sensor.enabled})
        else if (action === 'light') run(action,{slot:id,light:sensor.light === 'day' ? 'night' : 'day'})
        else if (action === 'sample' || action === 'room') run(action,{slot:id,sample:value})
        else if (action === 'calibrate') run(action,{slot:id,light:value})
        else if (action === 'preset') run('zone',{slot:id,area:[25,25,50,50],room_area:[18,5,64,16],mask:[0,0,15,100]})
      })
      root.addEventListener('change', event => {
        if (event.target.dataset.senseSelect) run(event.target.dataset.senseSelect,{value:event.target.value})
      })
      root.addEventListener('submit', event => {
        const form = event.target
        if (!form.dataset.senseForm) return
        event.preventDefault()
        const [action,slot] = form.dataset.senseForm.split(':')
        const fields = new FormData(form)
        const coords = prefix => [0,1,2,3].map(i => Number(fields.get(prefix+i)))
        run(action, slot ? {slot,area:coords('a'),room_area:coords('r'),mask:coords('m')} : Object.fromEntries(fields))
      })
    }
    box.api = api
    box.view = view
    if (box.key === key && root.querySelector('.sense-shell')) return
    const opened = [...root.querySelectorAll('details[data-sense-fold][open]')].map(el=>el.dataset.senseFold)
    const focused = root.contains(document.activeElement) ? document.activeElement?.dataset : null
    const drafts = new Map()
    for (const form of root.querySelectorAll('[data-sense-form]')) {
      if (box.saving === form.dataset.senseForm) continue
      const changed = [...form.querySelectorAll('[name]')].filter(field =>
        field.value !== (field.defaultValue ?? field.querySelector('option[selected]')?.value))
      drafts.set(form.dataset.senseForm, changed.map(field=>[field.name, field.value]))
    }
    const hidden = view.privacy || view.guest
    const page = hidden ? '<div class="sense-tile"><h3>感知已暂停</h3><p>临时证据已清空。退出上方开启的模式后，可重新演练。实际设备仍需单独授权。</p></div>' :
      api.page === 'scenes' ? observation(view) : home(view)
    root.innerHTML = '<div class="sense-shell">' + (api.page === 'home' || hidden ? privacy(view) : '') +
      page + scopes(view) + '</div>'
    box.key = key
    for (const form of root.querySelectorAll('[data-sense-form]')) {
      for (const [name, value] of drafts.get(form.dataset.senseForm) || []) {
        if (form.elements.namedItem(name)) form.elements.namedItem(name).value = value
      }
    }
    root.querySelectorAll('[data-sense-fold]').forEach(el=> { el.open = opened.includes(el.dataset.senseFold) })
    for (const key of ['senseDo','senseSelect']) {
      if (focused?.[key]) Array.from(root.querySelectorAll('button,select')).find(el =>
        el.dataset[key] === focused[key])?.focus({preventScroll:true})
    }
  }
  window.HaloSenses = {render}
})()
