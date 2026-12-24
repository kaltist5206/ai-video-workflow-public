"use strict";
(() => {
  const el = id => document.getElementById(id);
  const key = location.hash.slice(1) || sessionStorage.getItem('microcourse-session');
  const restarted=location.search.includes('restarted');
  history.replaceState(null, '', '/_desktop');
  if (key) sessionStorage.setItem('microcourse-session', key);
  let info, offer, running = false, reconnecting = false, page = 'create', confirmation, offline;
  const wait = ms => new Promise(resolve => setTimeout(resolve,ms));
  async function request(op, data='') {
    const response = await fetch('/_desktop/'+op, {method:'POST', headers:{'X-Desktop':key},
      body:data, cache:'no-store', signal:AbortSignal.timeout(op === 'check' ? 155000 : 35000)});
    if (response.status===403) throw Error('本次连接已过期，请双击 MicroCourse.exe 重新打开。');
    const result = await response.json();
    if (!response.ok) throw Error(result.error || '服务暂不可用，请稍后再试。');
    return result;
  }
  function alertText(text, bad=false) {
    el('alert').textContent = text;
    el('alert').classList.toggle('error',bad);
    el('alert').hidden = !text;
  }
  function select(tab) {
    const settings=tab==='settings';
    el('content').hidden=settings;
    el('desk').hidden=!settings;
    if (!settings && page!==tab) {
      el('content').src=tab==='library'?'/library':'/';
      page=tab;
    }
    document.querySelectorAll('nav button').forEach(b=>b.removeAttribute('aria-current'));
    el(tab).setAttribute('aria-current','page');
  }
  ['create','library','settings'].forEach(tab=>el(tab).onclick=()=> {
    if (reconnecting) return;
    select(tab);
    if (tab==='settings' && !running) execute('test');
  });
  el('content').onload=()=>{
    let path;
    try { path=el('content').contentWindow.location.pathname; } catch { return; }
    if(path==='/') {
      const doc=el('content').contentDocument;
      const title=doc.querySelector('.masthead h1');
      if (title) title.textContent='制作课程';
      const link=doc.querySelector('.masthead .library-link');
      if (link) link.remove();
    }
    page=path==='/'?'create':(path==='/library'?'library':'job');
    if (el('desk').hidden && page!=='job') select(page);
  };
  function state(s) {
    info=s;
    el('version').textContent=el('current').textContent='v'+s.version;
    el('restore').hidden=!s.previous;
    el('restore').textContent='恢复 v'+s.previous;
    el('host').textContent=s.mcp?'检测到本目录的 MCP 进程。更新前请在 AiWork 中断开，更新后重新连接。':
      '连接后，在 AiWork 新对话中发送验证指令，核对客户端实际使用的版本。';
    el('work').textContent=s.busy?'正在制作或提交，请等待完成后再重启。':'保留密钥、作品、导入素材及客户端配置。';
  }
  function metric(id,value,bad) {
    el(id).textContent=value;
    el(id).toggleAttribute('data-bad',!!bad);
  }
  async function test() {
    state(await request('status'));
    el('detail').textContent='正在通过本机 MCP 检查制作环境…';
    const t=await request('test');
    metric('service',t.ready?'正常':'需检查',!t.ready);
    metric('tools',t.tools+' 个',!t.tools);
    metric('ffmpeg',t.ffmpeg?'FFmpeg '+t.ffmpeg.split('-')[0]:'不可用',!t.ffmpeg);
    metric('voice',t.voice?'可用':'未就绪',!t.voice);
    el('detail').textContent=new Date().toLocaleTimeString()+' · 本机 MCP v'+t.version+'。仅检查本机，无外部生成请求。';
  }
  function controls(disabled) {
    for(const id of ['check','choose','apply','restart','restore','quit','test']) el(id).disabled=disabled;
  }
  async function reconnect() {
    const last=info.instance;
    reconnecting=true;
    select('settings');
    alertText('正在重启，等待制作服务完成自检…');
    for (let i=0;i<190;i++) {
      await wait(1000);
      let next;
      try { next=await request('status'); } catch {continue;}
      if (next.instance===last || next.closing) continue;
      location.replace('/_desktop?restarted=1#'+key);
      return;
    }
    throw Error('尚未检测到新服务，请稍后重新打开 MicroCourse.exe。');
  }
  async function execute(op, file) {
    if (running) return;
    running=true;
    controls(true);
    try {
      if (op==='test') {
        await test();
      } else if (op==='check'||op==='import') {
        el('offer').hidden=true;
        offer=null;
        offline=op==='import';
        alertText(offline?'正在检查文件和版本…':'正在检查 GitHub 最新正式版，若有新版会下载并校验升级包…');
        if (file && file.size>40*1024*1024) throw Error('请选择 windows-fix 增量包。');
        const result=await request(op,offline?file:'');
        if (result.digest) {
          offer=result;
          el('target').textContent='可更新至 v'+result.latest+' · '+Math.ceil(result.size/1024)+' KB';
          el('hash').textContent='SHA-256  '+result.digest;
          el('offer').hidden=false;
          alertText(offline?'本地包通过清单校验。请确认文件来自本项目的正式发布页。':'升级包已下载，文件校验通过。');
        } else {
          alertText(result.latest===info.version?'当前已是最新正式版。':'当前版本高于最新正式版 v'+result.latest+'，保留当前版本。');
        }
      } else {
        await request(op, op==='apply'?offer.digest:'');
        if (op==='quit') {
          reconnecting=true;
          window.close();
          document.body.textContent='制作台已退出。可以关闭本窗口。';
        } else {
          await reconnect();
        }
      }
    } catch (e) {
      select('settings');
      alertText(e.message || '连接失败，请重新打开应用。', true);
      if (op==='test') el('detail').textContent='未完成检查，请重试。';
    } finally {
      running=false;
      if(!reconnecting) controls(false);
    }
  }
  el('test').onclick=()=>execute('test');
  el('check').onclick=()=>execute('check');
  el('choose').onclick=()=>el('zip').click();
  el('zip').onchange=()=>{
    const f=el('zip').files[0];el('zip').value='';
    if(f) execute('import',f);
  };
  for (const op of ['apply','restart','restore','quit']) el(op).onclick=()=>{
    if(!info || running) return;
    confirmation=op;
    const title=op==='apply'?'更新至 v'+offer.latest+' 并重启':op==='quit'?'退出制作台':el(op).textContent;
    el('question').textContent=title+'？';
    el('warning').textContent=(op==='apply' && offline?'本地 ZIP 可以替换程序。请只安装来自官方仓库的文件。':'')+
      (op==='apply'||op==='restore'?'请备份手工修改的程序文件。密钥、作品及素材会保留。':'')+
      '未提交的表单内容会丢失。正在制作时将取消此操作。';
    el('proceed').textContent=op==='apply'?'更新并重启':'确认';
    el('confirm').showModal();
  };
  el('cancel').onclick=()=>el('confirm').close();
  el('proceed').onclick=()=>{el('confirm').close();execute(confirmation);};
  el('copy').onclick=async()=>{
    if(!info) return;
    const text='请仅调用微课 MCP 的 check_services 一次，核对实际版本是否为 '+info.version+'，报告 ready、local_voice、FFmpeg、三种课程模式及错误。不要建稿、渲染、联网调用生成服务或展示密钥。';
    try {await navigator.clipboard.writeText(text);alertText('验证指令已复制，请粘贴到 AiWork 的新对话。');}
    catch {alertText(text);}
  };
  request('status').then(s=>{
    state(s);
    if (restarted || s.notice || !s.ready) {
      select('settings');alertText(s.notice || '请先检查本机环境。', !s.ready || /失败|取消/.test(s.notice));execute('test');
    }
  }).catch(e=>{select('settings');alertText(e.message,true);});
  setInterval(async()=>{
    if(running||reconnecting) return;
    try {
      const s=await request('status');
      if(info && s.instance!==info.instance) location.replace('/_desktop?restarted=1#'+key);
      else state(s);
    } catch { /* a restart in another window may be in progress */ }
  },15000);
})();
