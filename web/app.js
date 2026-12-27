'use strict'

const $ = selector => document.querySelector(selector)
const $$ = selector => Array.from(document.querySelectorAll(selector))
const phone = document.body.classList.contains('phone')
const names = {open: '卧室开门', closed: '卧室关门', desk: '电脑前', night: '夜间'}
const labels = {
  alarm: '闹钟已停', activity: '持续离床 2 分钟', awake: '我起了', snooze: '稍后提醒',
  cat: '猫走过', back_to_bed: '回到床上', nap: '午睡', late_sync: '睡眠数据迟到',
  advance: '快进 11 分钟', midnight: '跨过午夜', new_cycle: '新建主睡眠周期'
}
const paths = {
  sun: 'M2 17h20 M6 21h12 M5.5 17a6.5 6.5 0 0 1 13 0 M12 3v3 M3.5 7l2.2 2.2 M20.5 7l-2.2 2.2 M1 13h1 M22 13h1',
  speaker: 'M6 2.5h12q2 0 2 2v15q0 2-2 2H6q-2 0-2-2v-15q0-2 2-2z M12 10a4.2 4.2 0 1 0 .01 0 M12 6.3h.01',
  phone: 'M7.5 2h9q2 0 2 2v16q0 2-2 2h-9q-2 0-2-2V4q0-2 2-2 M10.5 18.5h3',
  shield: 'M12 2 3.5 5v6c0 5.6 5.4 9 8.5 11 3.1-2 8.5-5.4 8.5-11V5L12 2 M8.5 11.5 11 14l4.5-5',
  clock: 'M12 2.5a9.5 9.5 0 1 0 .01 0 M12 6.5v6l4 2',
  replay: 'M4 11a8 8 0 1 1 1.5 6 M4 5v6h6',
  save: 'M5 3h11l4.5 4.5V19q0 2-2 2h-13q-2 0-2-2V5q0-2 1.5-2z M8 3v6h7V3 M8 21v-7h8v7',
  play: 'M6.5 4.6Q6.5 3 8 4l12 7q1.5 1 0 2L8 20q-1.5 1-1.5-.6z',
  stop: 'M6 5h12Q19 5 19 6v12q0 1-1 1H6q-1 0-1-1V6q0-1 1-1Z',
  minus: 'M5 12h14', plus: 'M5 12h14 M12 5v14',
  check: 'M4 13l5 5L20 6', wave: 'M2 10v4 M6 7v10 M10 3v18 M14 6v12 M18 8v8 M22 10v4'
}

// Only fixed markup and locally defined labels enter HTML. Device data is inserted as text.
function icon(name) {
  const solid = ['play', 'stop'].includes(name)
  return `<svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20"
    fill="${solid ? 'currentColor' : 'none'}" stroke="currentColor" stroke-width="1.8"
    stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`
}
$('#player').innerHTML = `
  <div class="hero">
    <div class="sky"></div>
    <div class="eyebrow">${icon('wave')}卧室试听</div>
    <h1 id="room">等待连接</h1>
    <div class="heroNote" id="speakerName">声音从电脑播放</div>
  </div>
  <div class="board">
    <p class="demoLabel" hidden>模拟音箱 · 不会出声</p>
    ${phone ? '' : `
    <div id="profiles" role="group" aria-label="校准档位">
      ${Object.entries(names).map(([id, name]) =>
        `<button data-profile="${id}" aria-pressed="false" disabled>${name}</button>`).join('')}
    </div>`}
    <div class="row gainRow">
      <label for="gain">管家音量 <strong id="gainText">—</strong></label>
      ${phone ? '<span id="phoneLimit"></span>' : `
      <form id="cap">
        <label for="limit">上限</label>
        <select id="limit" disabled aria-label="管家音量上限">
          ${Array.from({length:60}, (_, i) => `<option value="${i+1}">${i+1}%</option>`).join('')}
        </select>
      </form>`}
    </div>
    <div class="row slider">
      <button id="down" aria-label="小一点" title="小一点" disabled>${icon('minus')}</button>
      <input id="gain" type="range" min="0" max="25" step="1" value="0" disabled>
      <button id="up" aria-label="大一点" title="大一点" disabled>${icon('plus')}</button>
    </div>
    <div id="feedback" role="status" aria-atomic="true">
      <p id="receipt">等待主机状态</p>
      <p id="warning" hidden></p>
    </div>
    <div class="row actionRow">
      <button id="preview" class="primary" disabled>${icon('play')}<span>试听同一句</span></button>
      <button class="stop" disabled>${icon('stop')}停止</button>
    </div>
    ${phone ? '' : `
    <div class="row delay">
      <label for="delay">${icon('clock')}延迟试听</label>
      <select id="delay" aria-label="开始试听前的等待时间">
        <option value="0">立即播放</option>
        <option value="5">5 秒后</option>
        <option value="15">15 秒后</option>
        <option value="30">30 秒后</option>
        <option value="45">45 秒后</option>
        <option value="60">60 秒后</option>
        <option value="90">90 秒后</option>
      </select>
    </div>`}
    <div class="row saveRow">
      <button id="save" disabled>${icon('save')}保存当前档</button>
      ${phone ? '' : '<button id="makeDefault" disabled>设为默认晨报档</button>'}
    </div>
    <p id="saved" class="hint"></p>
    <p class="hint" id="voiceLabel"></p>
    <details>
      <summary>试听内容与音色</summary>
      <p id="phrase"></p>
    </details>
  </div>`

if (!phone) {
  $('#pair').innerHTML = `
    <p id="pairInfo" class="hint"></p>
    <a id="mockPhone" target="_blank" rel="noopener noreferrer" href="/phone">在本机打开模拟手机页 ↗</a>
    <div id="pairCode" hidden>
      <img id="qr" width="136" height="136" alt="用 iPhone 扫描，打开 HTTPS 遥控页" hidden>
      <div id="url"></div>
      <strong id="pin"></strong>
      <p id="validFor" class="hint"></p>
    </div>
    <div id="pending" hidden>
      <strong id="check"></strong>
      <label class="opt-in"><input id="extra" type="checkbox">额外允许这台手机接续最近对话、操作普通待办和申请前台语音</label>
      <p class="hint">仅向本人手机开放。最近对话可能包含个人内容。此额外权限不含记忆库、审批、设备设置或账户访问。</p>
      <p class="hint">请核对手机显示的四位数。仅在两端一致时允许本次遥控。</p>
    </div>
    <div class="row">
      <button id="pairStart" disabled>生成配对码</button>
      <button id="approve" class="dark" hidden>核对一致，允许</button>
      <button id="revoke" hidden>撤销</button>
    </div>
    <p class="hint">默认授权试听、调音、停止和保存当前档。未配对时可在电脑选延迟试听。</p>`
  $('#events').innerHTML = `
    <label class="speak"><input type="checkbox" id="speak" disabled>允许本次从默认档朗读</label>
    <p class="hint" id="speakHint"></p>
    <div class="buttons">
      ${Object.entries(labels).map(([key, name]) =>
        `<button data-event="${key}" disabled>${name}</button>`).join('')}
    </div>`
}
$$('[data-symbol]').forEach(span => { span.innerHTML = icon(span.dataset.symbol) })


const storageKey = phone ? 'halo.remote' : 'halo.desktop'
const entry = new URLSearchParams(location.hash.slice(1)).get('token')
let token = (!phone && entry) || sessionStorage.getItem(storageKey)
if (entry) {
  history.replaceState(null, '', location.pathname)
  if (!phone) sessionStorage.setItem(storageKey, token)
}
let current = null
let pending = 0
let sequence = 0
let applied = 0
let polling = false
let online = false
let noticeTimer
let aliasDirty = false
let deviceDirty = false
let desiredVolume = null
let volumeBusy = false
let selected = null
let choosing = false
let stoppedAt = 0

function setText(selector, value) {
  const el = $(selector)
  const text = String(value ?? '')
  if (el.textContent !== text) el.textContent = text
}
function notice(message, failure = false) {
  clearTimeout(noticeTimer)
  setText('#notice', message)
  $('#notice').classList.toggle('error', failure)
  noticeTimer = setTimeout(() => setText('#notice', ''), failure ? 6000 : 3200)
}
function connection(ok, label) {
  online = ok
  setText('.connection', label)
  $('.connection').classList.toggle('online', ok)
  $('#offline').hidden = true
}
function disconnected(reason) {
  if(current){delete current.life;delete current.writer;delete current.platform;delete current.senses}
  window.HaloUI.offline()
  connection(false, token ? '主机离线' : '尚未连接')
  setText('#offline', reason)
  $('#offline').hidden = false
  if (phone) {
    $('#join').hidden = !!token
    $('#player').hidden = !token
    $('#connect').disabled = !!token
  }
  $$('main button, main input, main select').forEach(el => {
    if (!el.closest('#join') && !el.matches('.stop')) el.disabled = true
  })
  if (current) {
    setText('#receipt', '回执中断，播放状态未知')
    if (!phone) {
      setText('#outcome', '主机断开，当前记录可能已过期')
      $('#speak').checked = false
      $('#pairCode').hidden = true
      $('#pending').hidden = true
    }
  }
}
async function request(path, body, method = body === undefined ? 'GET' : 'POST') {
  const headers = {}
  if (token) headers.Authorization = 'Bearer ' + token
  if (body !== undefined) {
    headers['X-Request-ID'] = crypto.randomUUID()
    if (token) headers['X-Control-Epoch'] = current?.epoch || ''
    headers['Content-Type'] = 'application/json'
  }
  const abort = new AbortController()
  const timer = setTimeout(() => abort.abort(), 6000)
  try {
    const response = await fetch('/v1/' + path, {
      method, headers, body: JSON.stringify(body), signal: abort.signal, cache: 'no-store'
    })
    const data = await response.json()
    if (!response.ok) {
      const error = new Error(data.error || '主机未接受操作')
      error.status = response.status
      throw error
    }
    return data
  } finally {
    clearTimeout(timer)
  }
}
function receive(data, serial) {
  if (serial < applied) return
  applied = serial
  if (phone && data.pending) {
    connection(false, '等待电脑确认')
    $('#connect').disabled = true
    $('#join').hidden = false
    $('#player').hidden = true
    $('#code').disabled = true
    setText('#joinStatus', '核对号 ' + data.check + '。请在电脑端核对并允许本次遥控。')
    return
  }
  if (!data.audio) return
  current = data
  $$('.demoLabel').forEach(el => { el.hidden = !data.demo })
  connection(true, phone ? '已配对' : '本机在线')
  if (phone) {
    $('#join').hidden = true
    $('#player').hidden = false
    $('#code').value = ''
  } else {
    showDevice(data)
    showPair(data.pairing)
    showMorning(data)
  }
  showPlayer(data.audio)
  if (phone && document.hidden && data.life) {
    window.HaloUI.offline()
    delete current.life
    return
  }
  window.HaloUI.render(data)
}
function failed(err, serial) {
  if (serial < applied) return
  if (err.status === 401 || (phone && err.status === 403)) {
    token = ''
    sessionStorage.removeItem(storageKey)
    if (phone) {
      $('#code').disabled = false
      setText('#joinStatus', '')
    }
    disconnected(phone ? '配对已失效，请在电脑生成新配对码。' : '会话已结束，请从托盘重新打开控制台。')
    return
  }
  if (err.status === 423 || err.status >= 500) {
    disconnected(err.message)
    return
  }
  if (!err.status) {
    disconnected('未收到主机回执。请检查连接，必要时在电脑托盘停止播放。')
    return
  }
  notice(err.message, true)
}
async function poll() {
  if (!token || pending || polling || document.hidden) return
  polling = true
  const serial = ++sequence
  try {
    const data = await request('state')
    if (serial === sequence) receive(data, serial)
  } catch (err) {
    if (serial === sequence) failed(err, serial)
  } finally {
    polling = false
  }
}
async function send(path, body = {}, method = 'POST') {
  if (!token) return false
  pending++
  const serial = ++sequence
  try {
    const data = await request(path, body, method)
    if (serial < stoppedAt) return false
    receive(data, serial)
    return true
  } catch (err) {
    failed(err, serial)
    return false
  } finally {
    pending--
  }
}
function busy() {
  return ['queued', 'starting', 'playing'].includes(current?.audio.playback.state)
}
function drawGain(volume) {
  const limit = current.audio.limit
  const input = $('#gain')
  input.max = limit
  input.value = volume
  input.setAttribute('aria-valuetext', volume + '%')
  setText('#gainText', volume + '%')
  const disabled = !online || choosing || (phone ? !current.audio.ready : !current.device_id)
    || (busy() && current.audio.playback.morning)
  input.disabled = disabled
  $('#down').disabled = disabled || volume <= 0
  $('#up').disabled = disabled || volume >= limit
}
function formatTime(value) {
  if (!value) return ''
  return String(value).replace('T', ' ').slice(0, 16)
}
function showPlayer(a) {
  const selectedDevice = phone || !!current.device_id
  const active = busy()
  const pb = a.playback
  const key = [a.profile, current.device_id, a.alias, a.limit].join('|')
  if (selected !== key) {
    desiredVolume = null
    selected = key
  }
  setText('#room', names[a.profile])
  setText('#speakerName', phone && !a.ready ? '请在电脑检查音箱' :
    selectedDevice && a.alias ? a.alias : '请先确认电脑音箱')
  setText('#phrase', a.phrase)
  setText('#voiceLabel', a.voice)
  drawGain(desiredVolume ?? a.volume)
  if (!phone) {
    $$('#profiles button').forEach(btn => {
      const id = btn.dataset.profile
      const suffix = a.default_profile === id ? '，默认晨报档' : current.profiles[id] ? '，已保存' : ''
      btn.setAttribute('aria-pressed', id === a.profile)
      btn.setAttribute('aria-label', names[id] + suffix)
      btn.disabled = !selectedDevice || choosing || active || volumeBusy
    })
    const isDefault = a.default_profile === a.profile
    setText('#makeDefault', isDefault ? '已设为默认晨报档' : '设为默认晨报档')
    $('#makeDefault').disabled = !a.saved || isDefault || active || !selectedDevice || volumeBusy
    $('#limit').disabled = !selectedDevice || active || volumeBusy || choosing
    if (document.activeElement !== $('#limit')) $('#limit').value = a.limit
    $('#delay').disabled = active
  } else {
    setText('#phoneLimit', '上限 ' + a.limit + '%')
  }
  let text = pb.message || (a.ready ? '等待试听' : '')
  if (pb.state === 'queued' && pb.remaining > 0) text = '已排队，约 ' + Math.ceil(pb.remaining) + ' 秒后试听'
  if (pb.morning && active) text = '正在播报晨报，仅可停止'
  if (!a.volume && a.ready && !active) text = '管家音量为零，请手动调高后再试听'
  setText('#receipt', text)
  $('#receipt').dataset.state = pb.state
  $('#warning').hidden = !a.reason || a.ready || a.reason === text
  setText('#warning', a.reason)
  $('#preview').disabled = !a.ready || active || !selectedDevice || !a.volume || volumeBusy || choosing
  $$('.stop').forEach(btn => { btn.disabled = !token })
  $('#save').disabled = !selectedDevice || !a.ready || active || volumeBusy || choosing
  const ref = a.reference == null ? '' : (current.demo ? ' · 模拟系统音量 ' : ' · 校准时系统音量 ') + a.reference + '%'
  const saved = a.saved ? '已保存 ' + formatTime(a.calibrated_at) + ref : '当前设置尚未保存'
  const defaultName = a.default_profile ? names[a.default_profile] : '未指定'
  setText('#saved', saved + (phone ? '' : ' · 默认晨报档 ' + defaultName))
}

let deviceList = ''
function selectedDevice() {
  return current.devices.find(d => d.id === $('#device').value)
}
function deviceInfo() {
  const d = selectedDevice()
  const valid = d?.kind === 'speaker' && d.default
  $('#choose').disabled = !valid || choosing || busy() || !$('#alias').value.trim()
  if (!d) {
    setText('#deviceInfo', '未找到可确认的音箱。请检查连接、Windows 默认输出与设备类型。仍可演示文字晨报。')
    return
  }
  const loud = d.volume >= 80 ? '音量较高，请核实接的是外放音箱，并在电脑前低音量试听。' : '请先核实是外放音箱，保持实体旋钮在平时的位置。'
  const message = d.muted ? '已静音，管家不会解除静音。' : loud
  setText('#deviceInfo', current.demo ? '模拟总音量 ' + d.volume + '%。所有调音操作均为演示。' :
    'Windows 总音量 ' + d.volume + '%（只读）。' + message)
  $('#deviceInfo').classList.toggle('caution', !!d.muted || d.volume >= 80)
}
function showDevice(data) {
  const preset = $('#preset')
  $('#presetBox').hidden = data.presets.length < 2
  if (preset.options.length !== data.presets.length) {
    preset.replaceChildren(...data.presets.map(name=>new Option(name,name)))
  }
  preset.disabled = busy() || choosing || data.speech.privacy || data.speech.guest
  if (document.activeElement !== preset) preset.value=data.audio.voice
  const select = $('#device')
  const entries = JSON.stringify(data.devices.map(({id, name, kind, default: primary}) => [id, name, kind, primary]))
  if (deviceList !== entries) {
    const previous = select.value
    select.replaceChildren()
    let first = ''
    for (const d of data.devices) {
      const kind = {headphones: '耳机', speaker: '扬声器', unknown: '类型未知'}[d.kind] || '类型未知'
      const available = d.kind === 'speaker' && d.default
      if (!first && available) first = d.id
      const suffix = (d.default ? '默认 · ' : '') + kind
      const option = new Option(d.name + '（' + suffix + '）', d.id)
      option.disabled = !available
      select.add(option)
    }
    if (!first) select.add(new Option('没有可用的默认音箱', ''), 0)
    select.value = data.devices.some(d => d.id === previous && d.default && d.kind === 'speaker') ? previous : first
    deviceList = entries
  }
  if (!deviceDirty && data.device_id && data.devices.some(d => d.default && d.kind === 'speaker' && d.id === data.device_id)) {
    select.value = data.device_id
  }
  if (!aliasDirty && document.activeElement !== $('#alias')) $('#alias').value = data.audio.alias || '电脑房音箱'
  select.disabled = busy() || choosing
  $('#alias').disabled = busy() || choosing
  deviceInfo()
}
function showPair(pair) {
  setText('#mockPhone', current.demo ? '在本机打开模拟手机页 ↗' : '在本机打开模拟手机页（仍用电脑音箱）↗')
  const pending = !!pair.check
  if (!pending || $('#approve').dataset.check !== pair.check) $('#extra').checked = false
  const active = !!pair.connected
  const hasCode = !!pair.code && !pending && !active
  setText('#pairInfo', pair.reason + (pair.companion?' 已另授对话和普通待办。':''))
  setText('#pairState', active ? '已配对 · 剩余 ' + Math.ceil(pair.expires / 60) + ' 分钟' : pending ? '待核对' : hasCode ? '等待配对' : '未配对')
  $('#pairCode').hidden = !hasCode
  $('#pending').hidden = !pending
  $('#pairStart').disabled = !pair.enabled
  $('#pairStart').hidden = active || pending || hasCode
  $('#revoke').hidden = !(active || pending || hasCode)
  $('#revoke').disabled = false
  $('#approve').hidden = !pending
  $('#extra').disabled = false
  $('#approve').disabled = false
  setText('#revoke', pending ? '拒绝' : hasCode ? '取消配对' : '撤销配对')
  setText('#check', pending ? '核对号 ' + pair.check : '')
  $('#approve').dataset.check = pair.check || ''
  setText('#url', hasCode ? pair.url : '')
  setText('#pin', hasCode ? pair.code : '')
  setText('#validFor', hasCode ? '一次性配对码 · 剩余 ' + Math.ceil(pair.expires) + ' 秒' : '')
  const qr = $('#qr')
  const source = hasCode && pair.qr?.startsWith('data:image/png;base64,') && pair.qr
  qr.hidden = !source
  if (!source) qr.removeAttribute('src')
  else if (qr.src !== source) qr.src = source
}
const outcomes = {
  completed: '播放端已完成', failed: '播放失败', stopped: '已停止', text_only: '仅显示文字',
  claimed: '已认领，等待回执', unknown: '结果待核对，请按需手动重播'
}
function showMorning(data) {
  const m = data.morning
  const a = data.audio
  setText('#clock', formatTime(m.now))
  setText('#cycle', m.cycle + ' · 模拟时钟')
  setText('#wakeState', m.state)
  setText('#reason', m.reason)
  setText('#report', (m.delivery_id ? '本次晨报' : '晨报预览') + ' · ' + m.text)
  setText('#outcome', m.outcome ? (outcomes[m.outcome] || m.outcome) : '尚未投递')
  setText('#delivery', m.delivery_id || '无')
  setText('#conversation', m.conversation_id || '无')
  setText('#demoHint', '先点「闹钟已停」，再点「持续离床 2 分钟」。同一主睡眠周期只触发一次。')
  const allow = !!a.default_profile && a.profile === a.default_profile && a.saved && a.ready && !busy()
  $('#speak').disabled = !allow
  if (!allow) $('#speak').checked = false
  let hint = '当前只显示文字。请先在卧室试听页保存并指定默认晨报档。'
  if (a.default_profile) {
    hint = allow
      ? '只对下一步生效。默认档为' + names[a.default_profile] + '，未勾选时仅显示文字。'
      : '要朗读，请先回到已保存的默认档「' + names[a.default_profile] + '」，核实音箱并结束试听。'
  }
  setText('#speakHint', hint + (allow ? ' 音色为' + a.voice + '。' : ''))
  $('#replay').disabled = !m.can_replay || busy()
  $$('#events button').forEach(btn => { btn.disabled = busy() })
}
function navigate() {
  if (new URLSearchParams(location.hash.slice(1)).has('token')) return location.reload()
  if (!phone) $('#speak').checked = false
  window.HaloUI.navigate()
}
async function selectSpeaker(profile) {
  const device = selectedDevice()
  if (choosing || busy() || !device || !device.default || device.kind !== 'speaker') return
  choosing = true
  showPlayer(current.audio)
  deviceInfo()
  const ok = await send('audio/select', {
    device_id: device.id,
    alias: $('#alias').value.trim(),
    profile
  })
  choosing = false
  if (ok) {
    aliasDirty = false
    deviceDirty = false
    notice('已确认音箱 · ' + names[profile])
  }
  if (online) {
    showDevice(current)
    showPlayer(current.audio)
  }
}
// Coalesce slider input. At most one gain write may be in flight at a time.
async function updateVolume(value) {
  if (!online || choosing || (busy() && current.audio.playback.morning)) return
  desiredVolume = Math.min(current.audio.limit, Math.max(0, value))
  drawGain(desiredVolume)
  if (volumeBusy) return
  volumeBusy = true
  $('#preview').disabled = true
  $('#save').disabled = true
  if (!phone) $('#makeDefault').disabled = true
  while (desiredVolume !== null && online) {
    const next = desiredVolume
    const ok = await send('audio/volume', {volume: next})
    if (!ok || desiredVolume === next) desiredVolume = null
  }
  volumeBusy = false
  if (online) showPlayer(current.audio)
}
$('#gain').addEventListener('input', e => updateVolume(Number(e.target.value)))
$('#down').onclick = () => updateVolume(Number($('#gain').value) - 1)
$('#up').onclick = () => updateVolume(Number($('#gain').value) + 1)
$('#preview').onclick = async event => {
  event.currentTarget.disabled = true
  setText('#receipt', '已请求试听，等待主机回执')
  await send('voice/preview', {delay: phone ? 0 : Number($('#delay').value)})
  if (online) showPlayer(current.audio)
}
$$('.stop').forEach(btn => {
  btn.onclick = async () => {
    window.HaloSpeech.cancel(false)
    desiredVolume = null
    stoppedAt = sequence + 1
    setText('#receipt', '正在请求停止')
    if (await send('playback/stop')) notice('主机已收到停止请求')
    else notice('请检查停止结果，必要时在电脑托盘停止播放。', true)
  }
})
$('#save').onclick = async event => {
  event.currentTarget.disabled = true
  const profile = current.audio.profile
  if (await send('audio/profiles/' + profile, {}, 'PUT')) notice('已保存 · ' + names[profile])
  if (online) showPlayer(current.audio)
}

if (phone) {
  window.addEventListener("hashchange", navigate)
  $('#joinForm').onsubmit = async e => {
    e.preventDefault()
    const code = $('#code').value.trim()
    if (!/^\d{8}$/.test(code)) {
      setText('#joinStatus', '请输入电脑显示的 8 位数字。')
      return
    }
    $('#connect').disabled = true
    setText('#joinStatus', '正在请求配对，等待确认后即可试听。')
    try {
      const data = await request('pair', {code})
      token = data.token
      sessionStorage.setItem(storageKey, token)
      await poll()
    } catch (err) {
      setText('#joinStatus', err.status ? err.message : '无法连接。请检查 HTTPS 地址和主机状态。')
      $('#connect').disabled = false
    }
  }
} else {
  navigate()
  window.addEventListener('hashchange', navigate)
  $('#alias').oninput = () => { aliasDirty = true; deviceInfo() }
  $('#preset').onchange = async e=>{
    const menu=e.target
    menu.disabled=true
    if (await send('voice/preset',{name:menu.value})) notice('请确认电脑音箱，重新试听后保存')
    if(online){menu.value=current.audio.voice;showDevice(current);showPlayer(current.audio)}
  }
  $('#device').onchange = () => { deviceDirty = true; deviceInfo() }
  $('#deviceForm').onsubmit = e => {
    e.preventDefault()
    selectSpeaker(current.audio.profile)
  }
  $$('#profiles button').forEach(btn => {
    btn.onclick = () => {
      if (deviceDirty || aliasDirty || current.device_id !== selectedDevice()?.id) {
        notice('请先确认电脑音箱。', true)
        return
      }
      selectSpeaker(btn.dataset.profile)
    }
  })
  $('#limit').onchange = async e => {
    e.target.disabled = true
    const ok = await send('audio/limit', {limit: Number(e.target.value)})
    if (online) {
      showPlayer(current.audio)
      e.target.value = current.audio.limit
    }
    if (ok) notice('上限已调整，请试听后保存')
  }
  $('#delay').onchange = e => {
    setText('#preview span', Number(e.target.value) ? e.target.value + ' 秒后试听' : '试听同一句')
  }
  $('#makeDefault').onclick = async () => {
    if (await send('audio/default', {profile: current.audio.profile})) notice('已更新默认晨报档')
  }
  $('#pairStart').onclick = async () => {
    $('#pairStart').disabled = true
    await send('pair/start')
    if (online) showPair(current.pairing)
  }
  $('#approve').onclick = async e => {
    const check = e.currentTarget.dataset.check
    if (check && await send('pair/approve', {check,companion:$('#extra').checked})) notice('已允许本次遥控')
  }
  $('#revoke').onclick = async () => {
    if (await send('pair/revoke')) notice('已撤销本次配对')
  }
  async function simulate(kind) {
    const speak = $('#speak').checked
    $('#speak').checked = false
    $('#replay').disabled = true
    $$('#events button').forEach(btn => { btn.disabled = true })
    if (kind) await send('events', {kind, speak})
    else await send('morning/replay', {speak})
    if (online) showMorning(current)
  }
  $$('#events button').forEach(btn => { btn.onclick = () => simulate(btn.dataset.event) })
  $('#replay').onclick = () => simulate()
}
if (token) poll()
else if (!phone) disconnected('请从 Windows 托盘重新打开控制台。')
document.addEventListener('visibilitychange', () => {
  if (document.hidden && !phone) $('#speak').checked = false
  if (document.hidden && phone && current?.life) {
    window.HaloUI.offline()
    delete current.life
  }
  poll()
})
setInterval(poll, 1100)
