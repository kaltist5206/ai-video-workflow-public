(() => {
  const $ = id => document.getElementById(id);
  const form = $('studio'), fields = form.elements;
  let task, offset, revision = 0;
  const modes = {
    standard: ['按原稿讲授', '一页对应一段讲稿。可直接使用 PPTX 备注，或另交分页讲稿。只保留静态页面。PPT 转页使用本机 LibreOffice 或 Windows PowerPoint。'],
    advanced: ['先设计一门课', '从学员的结课任务出发，设计演示、练习和反馈。请选择编课方式，出片前核对分镜与外发范围。', '丰富要求', '例如，让新客服能独立交班。用一次真实交接串起示范、反例和练习，画面采用暖色插画。'],
    simple: ['用简笔画讲清楚', '画面在本机绘制，按讲稿逐步呈现。可用 MCP 指定每页的原文关键词和笔画。', '简笔画要求', '例如，蓝色钢笔，逐步画出种子发芽的过程。可选黑白、蓝色或绿色。']
  };
  function reset() {
    revision++;
    task = null;
    $('unitPlan').hidden = true;
    $('studioStatus').textContent = '';
    $('submitStatus').textContent = '';
    const mode = fields.mode.value;
    const standard = mode === 'standard';
    form.querySelectorAll('[data-mode]').forEach(block => {
      block.hidden = block.dataset.mode === 'creative' ? standard : mode !== block.dataset.mode;
      block.querySelectorAll('input,select,textarea').forEach(el => el.disabled = block.hidden);
    });
    const [title, help, label, example] = modes[mode];
    $('modeTitle').textContent = title;
    $('modeHelp').textContent = help;
    $('materialLabel').textContent = standard ? '上传 PPT 或导出的 PDF' : '上传材料 · PPT、PDF、Word、TXT 或 MD';
    fields.material.accept = standard ? '.pptx,.ppt,.pdf' : '.pptx,.ppt,.pdf,.docx,.txt,.md';
    fields.material.required = standard || !fields.text.value.trim();
    $('requestLabel').textContent = label || '';
    fields.brief.placeholder = example || '';
    $('prepare').textContent = !standard && fields.author_ai.checked ? '调用智能编课并预览 · 可能计费' : '免费预览分镜';
  }
  function add(parent, tag, text) {
    const e = document.createElement(tag);
    e.textContent = text;
    parent.append(e);
    return e;
  }
  function show(data) {
    task = data.task;
    offset = data.offset;
    $('studioStatus').textContent = '';
    $('unitPlan').hidden = false;
    $('summary').textContent = [data.author, data.scene_count+' 段', '约 '+Math.round(data.estimated_seconds)+' 秒',
      data.narrator === 'silent' ? '静音' : '配音', '计划生成 '+data.planned_images+' 张图、'+data.planned_videos+' 段视频'].join(' · ');
    $('criteria').textContent = data.goal+'　/　'+data.criteria.join('、');
    $('issues').replaceChildren();
    const errors = [...data.issues,...data.checks,...data.notes];
    if(data.unused.length) errors.push('未覆盖的材料页　'+data.unused.join('、'));
    for(const message of new Set(errors)) add($('issues'),'li',message);
    $('unitList').replaceChildren();
    for(const row of data.scenes) {
      const card=add($('unitList'),'article','');
      add(card,'h3',row.scene_id+'　'+row.title);
      const strip=add(card,'div','');
      if(data.mode !== 'standard') strip.className='strip';
      const pics=data.mode === 'standard' ? row.frames.slice(0,1) : row.frames;
      for(const frame of pics) {
        const image=add(strip,'img','');
        image.src=frame.src;
        image.alt=row.title+' '+frame.second+' 秒';
      }
      add(card,'p',row.voice);
      add(card,'small',row.ref+'　'+(row.quote || row.reason));
      for(const cite of row.citations || []) add(card,'p',cite.ref+'　'+cite.quote);
      for(const fact of row.evidence || []) {
        add(card,'p',[fact.value,fact.status,fact.pages.join('、')].filter(Boolean).join(' · '));
      }
      if(row.placeholder) {
        const detail=add(card,'details','');
        add(detail,'summary','本地占位 · 核对即将外发的描述');
        for(const prompt of [row.seed_prompt,row.prompt]) if(prompt) add(detail,'p',prompt);
      }
    }
    $('previous').hidden = !offset;
    $('more').hidden = offset + data.scenes.length >= data.scene_count;
    $('produce').disabled=false;
    const pay = data.planned_images || data.planned_videos || data.narrator==='auto';
    $('produce').textContent = pay ? '确认生成 · 可能计费' : (data.narrator==='silent'?'生成静音预览':'生成有声课程');
    $('unitPlan').scrollIntoView({block:'start'});
  }
  async function call(url, options) {
    const response=await fetch(url,options);
    const result=await response.json();
    if(!response.ok) throw Error(typeof result.detail==='string'?result.detail:'请检查输入、文件类型和长度。');
    return result;
  }
  form.addEventListener('input',reset);
  form.addEventListener('submit',async event=>{
    event.preventDefault();
    reset();
    const token=revision;
    $('studioStatus').textContent='正在整理材料和预览…';
    $('prepare').disabled=true;
    try{
      const result=await call('/studio/prepare',{method:'POST',body:new FormData(form)});
      if(revision===token) show(result);
    }catch(error){if(revision===token) $('studioStatus').textContent=error.message;}
    finally{$('prepare').disabled=false;}
  });
  async function page(delta) {
    const token=++revision;
    try {
      const data=await call('/studio/'+task+'?offset='+Math.max(0,offset+delta));
      if(token===revision) show(data);
    }catch(err){$('submitStatus').textContent=err.message;}
  }
  $('more').onclick=()=>page(8);
  $('previous').onclick=()=>page(-8);
  $('produce').onclick=async()=>{
    $('produce').disabled=true;
    try{
      const data=await call('/studio/'+task+'/render',{method:'POST'});
      location.assign(data.url);
    }catch(e){$('submitStatus').textContent=e.message;$('produce').disabled=false;}
  };
  reset();
})();
