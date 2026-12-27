(() => {
  'use strict'
  window.HaloWriter = {render(root, state, {act}) {
    if(!state.available){
      root.textContent=Object.hasOwn(state,'available')?'尚未找到完整的本地模型。请在「今天」页使用离线指令。':'隐私或访客模式已暂停问答，临时内容已清空。'
      return
    }
    if(!root.querySelector('.writer')){
      root.innerHTML='<section class="writer"><div class="writer-intro"><img width="48" height="48" src="/halo.png" alt=""><div><small>Qwen3 · 0.6B　/　仅本机 CPU</small><h2>一起想一想。</h2></div></div>'+
        '<p>每次只读你在这里输入的短问题。时间、计算和事实都可能答错，请核实。不会查阅私人记录、添加待办或执行动作。</p>'+
        '<div class="writer-ideas"><button>帮我把十五分钟的英语练习分成三步。</button><button>给我一个简单的周末散步计划。</button></div>'+
        '<label for="prompt">本次问题</label><textarea id="prompt" rows="4" maxlength="160" spellcheck="false" autocomplete="off" placeholder="输入简短问题，最多 160 字"></textarea>'+
        '<div class="writer-line"><span>独立问答 · 不记入时间线</span><button id="clearAnswer">清空</button><button class="primary" id="ask">开始生成</button></div>'+
        '<div role="status" id="answer"></div></section>'
      const box=root.querySelector('textarea')
      for(const btn of root.querySelectorAll('.writer-ideas button')) btn.onclick=()=>{box.value=btn.textContent;box.focus()}
      root.querySelector('#clearAnswer').onclick=async()=>{box.value='';await act('clear')}
    }
    const submit=root.querySelector('#ask'), box=root.querySelector('textarea')
    box.readOnly=state.busy
    root.querySelectorAll('.writer-ideas button').forEach(b=>b.disabled=state.busy)
    submit.textContent=state.busy?'停止生成':'开始生成'
    submit.onclick=async()=>{
      if(!box.value.trim()&&!state.busy){box.focus();return}
      submit.disabled=true
      try{await (state.busy?act('cancel'):act('ask',{text:box.value.trim()}))}
      finally {submit.disabled=false}
    }
    const reply=root.querySelector('#answer')
    const msg=state.busy?'正在本机加载模型并生成… 可以随时停止。':state.error||state.answer
    reply.hidden=!msg
    reply.classList.toggle('thinking',state.busy)
    if(reply.textContent!==msg)reply.textContent=msg
  }}
})()
