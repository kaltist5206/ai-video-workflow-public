const form = document.querySelector('#course');
const rows = document.querySelector('#rows');
const files = form.elements.files;
const steps = form.elements.steps;
const budget = document.querySelector('#budget');
const bindings = document.querySelector('#bindings');
let urls = [];
let editing = false;
function updateTheme() {
  const disabled = form.elements.video_type.value === '操作演示' ||
    form.elements.visual_style.value === 'classic';
  form.elements.design_theme.disabled = disabled;
  form.elements.design_theme.closest('label').hidden = disabled;
}
form.addEventListener('change', updateTheme);
updateTheme();
function updateMediaNotice() {
  document.querySelector('#smart-notice').hidden = form.elements.media_mode.value !== 'smart';
  budget.textContent = '';
}
form.elements.media_mode.addEventListener('change', updateMediaNotice);
updateMediaNotice();

function addField(parent, label, name, choices, value = '') {
  const wrap = document.createElement('label');
  wrap.textContent = label;
  const input = document.createElement(choices ? 'select' : 'input');
  input.dataset.key = name;
  if (choices) {
    for (const option of choices) input.add(new Option(option || '无', option));
  }
  input.value = value;
  wrap.append(input);
  parent.append(wrap);
  return input;
}
function rowState(row) {
  return Object.fromEntries([...row.querySelectorAll('[data-key]')].map((el) => [el.dataset.key, el.value]));
}
function showRows() {
  const previous = [...rows.children];
  const saved = new Map(previous.map((row) => [row.dataset.step, rowState(row)]));
  const lines = steps.value.split(/\r?\n/).map((v) => v.trim()).filter(Boolean);
  // Preserve manual evidence when just one line was edited in place, never on a reorder.
  const changed = lines.filter((line, i) => previous[i] && JSON.parse(previous[i].dataset.step)[0] !== line);
  const singleEdit = lines.length === previous.length && changed.length === 1;
  urls.forEach((url) => URL.revokeObjectURL(url));
  urls = [];
  const names = ['', ...Array.from(files.files, (f) => f.name)];
  const occurrences = new Map();
  rows.replaceChildren();
  lines.forEach((step, i) => {
      const count = occurrences.get(step) || 0;
      occurrences.set(step, count + 1);
      const key = JSON.stringify([step, count]);
      const data = (singleEdit ? saved.get(previous[i].dataset.step) : saved.get(key)) || {};
      const row = document.createElement('fieldset');
      row.dataset.step = key;
      const legend = document.createElement('legend');
      legend.textContent = i + 1 + ' · ' + step;
      row.append(legend);
      const asset = addField(row, '定位截图', 'asset', names, data.asset ?? names[i + 1] ?? '');
      addField(row, '操作后截图（前后对照）', 'after', names, data.after);
      addField(row, '画面重点（短语）', 'screen', null, data.screen);
      if (form.elements.video_type.value !== '操作演示') {
        addField(row, '可外发的插画描述（可选）', 'visual', null, data.visual);
        addField(row, '镜内动作（可选）', 'motion', null, data.motion);
        addField(row, '左侧对照材料（标题｜内容）', 'left', null, data.left);
        addField(row, '右侧对照材料（标题｜内容）', 'right', null, data.right);
      }
      addField(row, '如何判断该怎么做？', 'criterion', null, data.criterion);
      addField(row, '什么结果能证明已完成？', 'result', null, data.result);
      const focus = addField(
        row,
        '高亮区域（可在图上框选，或填左、上、宽、高的百分比）',
        'focus',
        null,
        data.focus,
      );
      const picker = document.createElement('div');
      picker.className = 'picker';
      const img = document.createElement('img');
      img.alt = '定位截图';
      const rect = document.createElement('i');
      picker.append(img, rect);
      row.append(picker);
      function draw() {
        const coords = focus.value
          .trim()
          .split(/[,， ]+/)
          .map(Number);
        rect.style.display = coords.length === 4 && coords.every(Number.isFinite) ? 'block' : 'none';
        [rect.style.left, rect.style.top, rect.style.width, rect.style.height] = coords.map((n) => n + '%');
      }
      function preview() {
        const file = Array.from(files.files).find((f) => f.name === asset.value);
        picker.hidden = !file;
        if (file) {
          const url = URL.createObjectURL(file);
          urls.push(url);
          img.src = url;
        }
        draw();
      }
      let start;
      function point(e) {
        const box = picker.getBoundingClientRect();
        return [
          Math.min(100, Math.max(0, Math.round((100 * (e.clientX - box.left)) / box.width))),
          Math.min(100, Math.max(0, Math.round((100 * (e.clientY - box.top)) / box.height))),
        ];
      }
      picker.onpointerdown = (e) => {
        start = point(e);
        picker.setPointerCapture(e.pointerId);
      };
      picker.onpointermove = (e) => {
        if (!start) return;
        const [x, y] = point(e),
          [a, b] = start;
        if (a === x || b === y) return;
        focus.value = [Math.min(x, a), Math.min(y, b), Math.abs(x - a), Math.abs(y - b)].join(',');
        draw();
      };
      picker.onpointerup = picker.onpointercancel = () => {
        start = null;
      };
      asset.onchange = () => {
        focus.value = '';
        preview();
      };
      focus.oninput = draw;
      rows.append(row);
      preview();
    });
}
bindings.addEventListener('toggle', () => {
  if (bindings.open) {
    editing = true;
    showRows();
  }
});
steps.addEventListener('change', () => {
  if (editing) showRows();
});
form.elements.video_type.addEventListener('change', () => {
  if (editing) showRows();
});
files.addEventListener('change', () => {
  if (editing) showRows();
});
function details() {
  if (!editing) return null;
  return Array.from(rows.children, (row) => {
    const state = rowState(row);
    state.focus = state.focus.trim()
      ? state.focus
          .trim()
          .split(/[,， ]+/)
          .map(Number)
      : null;
    return state;
  });
}
form.addEventListener('formdata', (e) => {
  const data = details();
  if (data) e.formData.set('shot_details', JSON.stringify(data));
});
const button = document.querySelector('#estimate');
button.hidden = false;
button.onclick = async () => {
  if (!form.reportValidity()) return;
  const payload = Object.fromEntries(new FormData(form));
  delete payload.files;
  payload.shot_details = details();
  payload.filenames = Array.from(files.files, (f) => f.name);
  try {
    const response = await fetch('/estimate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const body = await response.json();
    budget.textContent = response.ok
      ? '预计 ' +
        body.estimated_seconds +
        ' 秒，目标 ' +
        body.target_range.join('–') +
        ' 秒。' +
        (body.narrator === 'local' ? '离线普通话。' :
          body.narrator ? '在线配音，可能计费。' : '静音预览。') +
        (body.script_requested ? (body.script_configured ? '将发送旁白给 DeepSeek 润色。' : '脚本未配置，保留原文。') : '') +
        (body.director_plan ? ' 导演选用' + body.director_plan.name + '。' : '') +
        (body.director_plan?.lesson ? '共 ' + body.director_plan.lesson.page_count + ' 个教学页。' +
          body.director_plan.lesson.suggestions.join(' ') : '') +
        body.next_action + (body.visual_plan?.checks || []).join(' ') +
        (body.visual_plan?.scenes.length
          ? ' 预排 ' + body.visual_plan.scenes.length + ' 镜图解动画，选用 ' +
            body.visual_plan.illustrations + ' 幅内置插画。' +
            (body.visual_plan.diagrams
              ? ' 本地教学动画 ' + body.visual_plan.diagrams + ' 镜，' +
                body.visual_plan.scenes.filter((s) => s.diagram).map((s) => s.scene + ' ' + s.layout).join('、') + '。'
              : '')
          : '') +
        (body.media_estimate
          ? ' 计划新增 ' +
            body.media_estimate.images +
            ' 张场景图、' +
            body.media_estimate.videos +
            ' 段视频（共 ' +
            body.media_estimate.video_seconds +
            ' 秒）。每片额度 ' +
            body.media_estimate.budget.max_images +
            ' 张图、' +
            body.media_estimate.budget.max_videos +
            ' 段视频。' +
            body.media_estimate.scenes
              .filter((s) => ['image', 'image_video', 'text_video'].includes(s.kind))
              .map((s) => s.scene + ' · ' + s.reason + (body.media_estimate.mode === 'smart'
                ? ' ' + [s.seed_prompt, s.prompt].filter(Boolean).join(' / ') : ''))
              .join('；') +
            (body.media_estimate.notes?.length ? '。' + body.media_estimate.notes.join('，') : '') +
            (body.media_estimate.unconfigured?.length
              ? '。' + body.media_estimate.unconfigured.join('、') + '尚未配置，将保留替代画面。'
              : '')
          : '')
      : body.detail || '估算失败';
  } catch {
    budget.textContent = '无法连接制作台，请重试。';
  }
};
form.addEventListener('submit', () => {
  form.querySelector('[type=submit]').disabled = true;
  budget.textContent = '正在生成微课…';
});
window.addEventListener('pageshow', () => {
  form.querySelector('[type=submit]').disabled = false;
});
const examples = document.querySelector('#examples');
examples.hidden = false;
examples.onclick = async (event) => {
  const topic = event.target.dataset.topic;
  if (!topic) return;
  if (
    (steps.value || form.elements.title.value || files.files.length) &&
    !window.confirm('用示例替换当前表单内容？')
  )
    return;
  try {
    const response = await fetch('/example?topic=' + topic);
    if (!response.ok) throw new Error();
    const data = await response.json();
    form.reset();
    Object.entries(data).forEach(([key, value]) => {
      if (form.elements[key]) form.elements[key].value = value;
    });
    updateTheme();
    updateMediaNotice();
    editing = Boolean(data.shot_details);
    bindings.open = false;
    rows.replaceChildren();
    if (editing) showRows();
    [...rows.children].forEach((row, i) => {
      Object.entries(data.shot_details[i]).forEach(([key, value]) => {
        row.querySelector('[data-key="' + key + '"]').value = value;
      });
    });
    budget.textContent = '已载入《' + data.title + '》。';
  } catch {
    budget.textContent = '示例未能载入，请重试。';
  }
};

const trial = document.querySelector('.trial');
trial.addEventListener('submit', () => {
  trial.querySelectorAll('button').forEach((button) => { button.disabled = true; });
});
window.addEventListener('pageshow', () => {
  trial.querySelectorAll('button').forEach((button) => { button.disabled = false; });
});

// The viewer has its own button and endpoint. Never submit the generation form from here.
const previewButton = document.querySelector('#preview');
const board = document.querySelector('#board');
const byId = (id) => document.getElementById(id);
let draftController;
let previewPage;
let currentShot = 0;
previewButton.hidden = false;
function invalidateBoard() {
  if (!draftController && !previewPage) return;
  draftController?.abort();
  draftController = previewPage = null;
  board.hidden = true;
  previewButton.disabled = false;
  budget.textContent = '内容有改动，请重新预览。';
  byId('large-frame').removeAttribute('src');
  byId('shot-frames').replaceChildren();
}
form.addEventListener('input', invalidateBoard);
form.addEventListener('reset', invalidateBoard);
form.addEventListener('change', invalidateBoard);
bindings.addEventListener('toggle', invalidateBoard);
bindings.addEventListener('pointerup', (event) => {
  if (event.target.closest('.picker')) invalidateBoard();
});

function loadShot(index) {
  const page = previewPage;
  if (!page || index < 0 || index >= page.scene_count) return;
  const scene = page.scenes[index - page.offset];
  if (!scene) {
    fetchBoard(Math.floor(index / page.page_size) * page.page_size, index);
    return;
  }
  currentShot = index;
  byId('back-shot').disabled = index === 0;
  byId('next-shot').disabled = index === page.scene_count - 1;
  const pageId = scene.directing?.page;
  if (pageId) byId('lesson-page').value = pageId;
  byId('shot-heading').textContent = (pageId ? pageId + ' · ' : '') + scene.scene_id + '　' + scene.layout +
    (scene.directing && scene.directing.framing !== scene.layout ? ' · ' + scene.directing.framing : '');
  byId('shot-text').textContent = scene.voice;
  byId('shot-reason').textContent = (scene.directing ? scene.directing.reason + '。' : '') + scene.reason;
  byId('shot-check').textContent = scene.check ||
    (scene.placeholder ? '此处用本地画面占位，正式生成可能替换。' : '');
  [...byId('shot-list').children].forEach((btn, i) => {
    btn.setAttribute('aria-pressed', String(i + page.offset === index));
  });
  const strip = byId('shot-frames');
  strip.replaceChildren();
  scene.frames.forEach((frame, i) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    const img = document.createElement('img');
    img.src = frame.src;
    img.alt = scene.scene_id + ' 第 ' + (i + 1) + ' 帧预览';
    btn.append(img, '+ ' + frame.second.toFixed(2) + ' 秒');
    btn.onclick = () => {
      byId('large-frame').src = img.src;
      byId('large-frame').alt = img.alt;
      [...strip.children].forEach((b) => b.setAttribute('aria-pressed', String(b === btn)));
    };
    strip.append(btn);
  });
  strip.firstElementChild.click();
  byId('locate-shot').onclick = () => {
    const line = [...steps.value.matchAll(/[^\r\n]+/g)].filter((m) => m[0].trim())[scene.step - 1];
    if (line) {
      steps.focus();
      const pos = line[0].indexOf(scene.voice);
      const start = line.index + Math.max(0, pos);
      steps.setSelectionRange(start, start + (pos < 0 ? line[0].length : scene.voice.length));
      steps.scrollIntoView({ block: 'center' });
    }
  };
}

async function fetchBoard(offset, target) {
  if (!form.reportValidity()) return;
  draftController?.abort();
  const controller = new AbortController();
  draftController = controller;
  previewButton.disabled = true;
  budget.textContent = '正在本地绘制分镜，不会请求配音、图片或视频服务…';
  try {
    const response = await fetch('/preview?offset=' + offset, {
      method: 'POST', body: new FormData(form), signal: controller.signal,
    });
    const page = await response.json();
    if (controller.signal.aborted) return;
    if (!response.ok) throw new Error(typeof page.detail === 'string' ? page.detail : '请检查表单内容。');
    previewPage = page;
    const lesson = page.director_plan?.lesson;
    byId('lesson-navigation').hidden = !lesson;
    if (lesson) {
      const picker = byId('lesson-page');
      picker.replaceChildren(...lesson.pages.map((p) => {
        const label = p.scenes.length === 1 ? p.scenes[0] : p.scenes[0] + '–' + p.scenes.at(-1);
        return new Option(p.id + '　' + p.title + '　' + label, p.id);
      }));
      picker.onchange = () => loadShot(Number(lesson.pages[picker.selectedIndex].scenes[0].slice(1)) - 1);
    }
    byId('board-total').textContent = '分镜预览 · ' +
      (lesson ? lesson.page_count + ' 页 · ' : '') + page.scene_count + ' 镜' +
      (page.director_plan ? ' · ' + page.director_plan.name : '');
    byId('shot-list').replaceChildren(...page.scenes.map((s, i) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.textContent = s.scene_id + (s.check ? ' !' : '');
      btn.title = s.layout;
      btn.onclick = () => loadShot(offset + i);
      return btn;
    }));
    byId('board-note').textContent =
      (page.director_plan ? page.director_plan.reason + '。' : '') + '每镜三帧，点击可放大。镜内时间按原文静音估算，未润色、未烧录字幕。' +
      '正式制作预计生成图片 ' + page.planned_images + ' 张、视频 ' + page.planned_videos + ' 段，在线服务可能计费。';
    byId('board-checks').textContent = [...page.issues, ...page.checks, ...(lesson?.suggestions || [])].join(' ');
    budget.textContent = '本次预览外部请求 0 次 · 全片预计 ' + page.estimated_seconds +
      ' 秒 · 跨镜衔接 ' + page.links.length + ' 处';
    board.hidden = false;
    loadShot(target);
    if (!offset && !target) board.scrollIntoView({block: 'start'});
  } catch (error) {
    if (!controller.signal.aborted) {
      board.hidden = true;
      budget.textContent = '预览失败，请检查文字和素材。' + error.message;
    }
  } finally {
    if (controller === draftController) {
      previewButton.disabled = false;
      draftController = null;
    }
  }
}
previewButton.onclick = () => fetchBoard(0, 0);
byId('back-shot').onclick = () => loadShot(currentShot - 1);
byId('next-shot').onclick = () => loadShot(currentShot + 1);
