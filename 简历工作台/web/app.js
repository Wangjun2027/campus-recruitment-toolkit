/* 简历工作台前端：无框架、无构建，所有状态保存在后端 SQLite。 */

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

// 兜底列表：模板令牌读不到时仍能选择；读到后由 syncDesigns() 覆盖
const DESIGNS = [
  { key: 'wangsh', label: '网申版', desc: '深灰章节条、左时间右机构、大名字与右上照片。网申表单友好。' },
  { key: 'classic', label: '经典', desc: '微软雅黑标题 + 宋体正文，绿色下划线。通用、稳妥。' },
  { key: 'modern', label: '现代', desc: '全无衬线，名字更大，章节标题带编号和细灰线。' },
  { key: 'compact', label: '紧凑', desc: '宋体小字号、窄边距，内容多时尽量压到一页。' },
];

function syncDesigns() {
  const list = ResumeKit.templates();
  if (!list.length) return;
  DESIGNS.length = 0;
  list.forEach((x) => DESIGNS.push(x));
}

let onlineSchema = null;
let onlineActive = 'basic';

const MODULES = [
  { title: '教育经历', desc: '学校、专业、学历、起止时间、GPA / 排名' },
  { title: '实习经历', desc: '公司、部门、岗位、起止、工作内容与成果' },
  { title: '工作经历', desc: '全职工作，字段同实习' },
  { title: '项目经历/实践活动', desc: '项目名、角色、起止、内容、职责、成果' },
  { title: '干部任职经历（在校职务）', desc: '组织、职务、起止、负责的事' },
  { title: '奖惩情况', desc: '奖项 / 处分、时间、颁发单位、级别' },
  { title: '外语能力', desc: '语种、考试、等级、分数、熟练度' },
  { title: '计算机技能（IT技能）', desc: '证书、等级、熟练度' },
  { title: '证书', desc: '证书名、时间、编号、颁发机构' },
  { title: '家庭情况', desc: '成员、关系、工作单位、职务' },
  { title: '培训经历', desc: '课程、机构、起止、证书' },
  { title: '论文和著作', desc: '标题、时间、级别（SCI / 核心…）' },
  { title: '专利', desc: '名称、时间、专利号、类型' },
  { title: '自我描述', desc: '一段话，不拆条目', type: 'text' },
];

const SEC_ICONS = {
  edu: '<svg viewBox="0 0 24 24"><path d="M3 9l9-4 9 4-9 4-9-4z"/><path d="M7 11.5V16c0 1.8 2.2 3 5 3s5-1.2 5-3v-4.5"/></svg>',
  work: '<svg viewBox="0 0 24 24"><rect x="3" y="7" width="18" height="12" rx="2"/><path d="M8 7V5.2c0-.7.5-1.2 1.2-1.2h5.6c.7 0 1.2.5 1.2 1.2V7"/></svg>',
  proj: '<svg viewBox="0 0 24 24"><path d="M12 3l9 5-9 5-9-5 9-5z"/><path d="M3 13l9 5 9-5"/></svg>',
  skill: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="3.2"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M19.1 4.9L17 7M7 17l-2.1 2.1"/></svg>',
  award: '<svg viewBox="0 0 24 24"><circle cx="12" cy="9" r="4.5"/><path d="M9 13.5L7.5 21l4.5-2.6 4.5 2.6L15 13.5"/></svg>',
  user: '<svg viewBox="0 0 24 24"><circle cx="12" cy="7.5" r="3.8"/><path d="M4.5 20.5c.5-3.8 3.7-5.8 7.5-5.8s7 2 7.5 5.8"/></svg>',
  doc: '<svg viewBox="0 0 24 24"><path d="M6.5 3.5h8l3.5 3.5v13.5H6.5z"/><path d="M14.5 3.5V7h3.5M9 11h6M9 15h6"/></svg>',
};

function secIcon(title) {
  if (/教育|学历/.test(title)) return 'edu';
  if (/实习|工作|任职|干部/.test(title)) return 'work';
  if (/项目|实践|培训/.test(title)) return 'proj';
  if (/技能|证书|外语|计算机|语言|专利/.test(title)) return 'skill';
  if (/奖惩|荣誉|奖项/.test(title)) return 'award';
  if (/自我|评价|描述|兴趣/.test(title)) return 'user';
  return 'doc';
}

const state = {
  rid: null,
  resume: null,
  mode: 'rule',
  model: '',
  sel: null,
  dirty: false,
  saving: false,
  savePending: false,
  savePromise: null,
  saveGeneration: 0,
  saveTimer: null,
  openSeq: 0,
  loading: false,
  analysis: null,
  analysisError: '',
  analysisSeq: 0,
  analyzing: false,
  rewriting: false,
  rewriteSeq: 0,
  llmInfo: null,
  tailor: null,
  tailorJd: '',
  tailorSeq: 0,
  tailoring: false,
  applyingTailor: false,
  tailorSelected: new Set(),
  tailorAfter: null,
  tailorError: '',
  expert: null,
  expertSeq: 0,
  expertLoading: false,
  applyingExpert: false,
  expertSelected: new Set(),
  expertAfter: null,
  expertError: '',
  tataJob: null,
  tataTimer: null,
  tataKick: null,
  currentJob: null,
  uploading: false,
  creating: false,
  exporting: { docx: false, pdf: false },
};

const TATA_SOURCE = 'resume-workbench';
let tataBridgeReady = false;
const appState = { items: [], loaded: false, kind: '', status: '', seq: 0 };

const esc = (s = '') => String(s).replace(/[&<>"']/g, (c) => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
));

let toastTimer = null;
function toast(msg, isErr = false) {
  const el = $('#toast');
  el.textContent = msg;
  el.classList.toggle('err', isErr);
  el.setAttribute('role', isErr ? 'alert' : 'status');
  el.classList.add('show');
  clearTimeout(toastTimer);
  // 错误需要更长阅读时间；成功提示不打断当前编辑。
  toastTimer = setTimeout(() => el.classList.remove('show'), isErr ? 5200 : 2800);
}

async function api(path, options = {}) {
  const opts = { ...options };
  if (opts.body && !(opts.body instanceof FormData)) {
    opts.headers = { 'Content-Type': 'application/json', ...(opts.headers || {}) };
    opts.body = JSON.stringify(opts.body);
  }
  let resp;
  try {
    resp = await fetch(path, opts);
  } catch (e) {
    if (e && e.name === 'AbortError') throw e;
    const err = new Error('无法连接本地后台，请确认 run.bat 已启动后重试');
    err.cause = e;
    throw err;
  }
  if (!resp.ok) {
    let detail = `请求失败 (${resp.status})`;
    try {
      const j = await resp.json();
      if (Array.isArray(j.detail)) {
        detail = j.detail.map((item) => {
          const where = Array.isArray(item.loc) ? item.loc.filter((x) => x !== 'body').join('.') : '';
          return `${where ? where + '：' : ''}${item.msg || JSON.stringify(item)}`;
        }).join('；');
      } else if (typeof j.detail === 'object' && j.detail !== null) {
        detail = JSON.stringify(j.detail);
      } else {
        detail = j.detail || detail;
      }
    } catch (e) { /* 非 JSON 错误页保留 HTTP 状态提示 */ }
    const err = new Error(String(detail));
    err.status = resp.status;
    throw err;
  }
  const ct = resp.headers.get('content-type') || '';
  return ct.includes('application/json') ? resp.json() : resp;
}

function apiErrorText(e) {
  if (!e) return '未知错误';
  if (e.name === 'AbortError') return '请求已取消';
  // 只有路由本身的 Not Found 才提示重启；业务 404（如简历不存在）必须保留原意。
  if (e.status === 404 && /^(请求失败|Not Found|404)/i.test(e.message || '')) {
    return '接口不存在：后台还是旧版本，请重新启动 run.bat 后刷新页面';
  }
  if (e.status === 413) return e.message || '文件过大，请压缩后重试';
  return e.message || '未知错误';
}

/* ---------------- 载入 ---------------- */

function setEmptyContent(title, description) {
  const titleEl = $('#emptyTitle');
  const descEl = $('#emptyDescription');
  if (titleEl) titleEl.textContent = title;
  if (descEl) descEl.textContent = description;
}

function showEmptyDefault() {
  setEmptyContent(
    '把简历拖进来',
    '支持 docx / pdf / txt / md。解析后会拆成可编辑条目，原文一字不动保留在「原始文本」里。',
  );
}

async function boot() {
  setEmptyContent('正在载入简历…', '正在读取本地简历库，请稍候。');
  try {
    await ResumeKit.load();
    syncDesigns();
  } catch (e) { toast('模板令牌读取失败：' + e.message, true); }
  try {
    const health = await api('/api/health');
    state.llmInfo = health.llm;
    state.mode = health.llm.configured ? 'llm' : 'rule';
    state.model = health.llm.model || '';
    paintMode();
  } catch (e) { toast('后端未响应：' + apiErrorText(e), true); }

  async function openMostRecent() {
    // 首次打开/清过缓存/上次简历已删除时，自动打开最近编辑的一份。
    try {
      const res = await api('/api/resumes');
      if (res.items && res.items.length) {
        await openResume(res.items[0].id);
        toast('已打开最近编辑的简历');
      } else {
        showEmptyDefault();
      }
    } catch (e) {
      if (!state.resume) {
        setEmptyContent('暂时无法读取简历库', `${apiErrorText(e)}。检查本地后台后刷新页面，也可以重新上传或空白新建。`);
      }
      toast('读取简历库失败：' + apiErrorText(e), true);
    }
  }

  const last = localStorage.getItem('rw.lastResume');
  if (last) {
    try { await openResume(last); }
    catch (e) { localStorage.removeItem('rw.lastResume'); await openMostRecent(); }
  } else {
    await openMostRecent();
  }
  refreshVersions();
  refreshLibBadge();
  refreshApplications();
  renderTailor();
  renderExpert();
}

function paintMode() {
  const llm = state.mode === 'llm';
  $('#modePill').textContent = llm ? '模型模式' : '规则模式';
  $('#modePill').classList.toggle('on', llm);
  $('#modeText').textContent = llm ? `模型模式 · ${state.model}` : '规则模式';
  $('#llmText').textContent = llm ? '已连接' : '未配置';
  const hint = $('#tailorHint');
  if (hint && !state.tailor) {
    hint.textContent = llm
      ? '先在“职位对齐”里粘贴 JD，再生成方案。只会改写简历里已有的事实，应用前自动存一份版本快照。'
      : '先在“API 设置”里填写接口地址、Key 和模型，再回来生成方案。也可以用下方按钮直接配置。';
  }
  const expertHint = $('#expertHint');
  if (expertHint && !state.expert) {
    expertHint.textContent = llm
      ? '按招聘经理视角看整份简历：结构、成果、岗位相关度、表达和事实风险。JD 可选，没有也能诊断；给出的是能直接替换的句子。'
      : '还没有配置模型 API。先在“API 设置”里填写接口地址、Key 和模型，再回来做诊断；Key 只存在本机。';
  }
  refreshTailorButton();
  refreshExpertButton();
}

/* ---------------- 侧栏页面与选中态 ---------------- */
// 简历库 / 投递看板 / 岗位发现 / 排版 / 样式 / 网申都改成右侧独立页面。
// 仍然复用原来的弹层容器和全部处理逻辑，只把展示方式从居中弹窗改成页面。
const NAV_MODAL_MAP = [
  ['modalLibrary', 'btnLibrary'],
  ['modalApplications', 'btnApplications'],
  ['modalJobs', 'btnJobs'],
  ['modalLayout', 'btnLayout'],
  ['modalDesign', 'btnDesign'],
  ['modalOnline', 'btnOnline'],
];
const NAV_LABELS = {
  navEditor: '简历编辑',
  btnLibrary: '简历库',
  btnApplications: '投递看板',
  btnJobs: '岗位发现',
  btnLayout: '排版总览',
  btnDesign: '简历样式',
  btnOnline: '网申填写',
};

function activeNavId() {
  let target = 'navEditor';
  let topZ = -1;
  for (const [modalId, navId] of NAV_MODAL_MAP) {
    const modal = $('#' + modalId);
    if (!modal || modal.hidden) continue;
    const z = Number(modal.style.zIndex) || 25;
    if (z >= topZ) { topZ = z; target = navId; }
  }
  return target;
}

let pageZ = 25;
function showPageModal(modalId) {
  const modal = $('#' + modalId);
  if (!modal) return;
  modal.hidden = false;
  pageZ = pageZ >= 28 ? 25 : pageZ + 1;
  modal.style.zIndex = String(pageZ);
  const body = modal.querySelector('.modal-body');
  if (body) body.scrollTop = 0;
  syncNavActive();
}

// 简历库里的名称独立于简历里的姓名：改名后固定，不因「姓名」字段改动被覆盖
function resumeDisplayName(r = state.resume) {
  if (!r) return '未命名简历';
  const title = (r.name || '').trim();
  if (title && title !== '未命名简历') return title;
  return ((r.data || {}).basics || {}).name || title || '未命名简历';
}

function updateDocTitle(navId = activeNavId()) {
  const title = $('#docTitle');
  if (!title) return;
  if (navId !== 'navEditor') {
    title.textContent = NAV_LABELS[navId] || '工作区';
    return;
  }
  if (!state.resume) {
    title.textContent = '等待载入';
    return;
  }
  const displayName = resumeDisplayName();
  title.innerHTML = `<b>${esc(displayName)}</b>`;
  const heroTitle = $('#docHead h1');
  if (heroTitle) heroTitle.textContent = displayName;
}

function syncNavActive() {
  const target = activeNavId();
  $$('.nav-item').forEach((el) => el.classList.toggle('is-active', el.id === target));
  updateDocTitle(target);
}

function closePageModals(exceptId = null) {
  NAV_MODAL_MAP.forEach(([modalId]) => {
    const modal = $('#' + modalId);
    if (modal && modal.id !== exceptId) modal.hidden = true;
  });
}

/* ---------------- 模型 API 设置 ---------------- */

let apiTesting = false;
let apiSaving = false;

function apiNotice(text, kind = '') {
  const el = $('#apiTestResult');
  if (!el) return;
  el.hidden = false;
  el.className = 'api-test' + (kind ? ` ${kind}` : '');
  el.textContent = text;
}

function apiFormPayload() {
  const base_url = $('#apiBase').value.trim();
  const model = $('#apiModel').value.trim();
  const timeout = Number($('#apiTimeout').value || 60);
  const rawExtra = $('#apiExtra').value.trim();
  let extra = {};
  if (rawExtra) {
    try {
      extra = JSON.parse(rawExtra);
    } catch (e) {
      throw new Error('附加请求参数不是合法 JSON：' + e.message);
    }
    if (!extra || typeof extra !== 'object' || Array.isArray(extra)) {
      throw new Error('附加请求参数必须是 JSON 对象');
    }
  }
  const payload = { base_url, model, timeout, extra };
  const key = $('#apiKey').value.trim();
  if (key) payload.api_key = key;
  return payload;
}

function fillApiForm(cfg) {
  state.llmInfo = cfg;
  $('#apiBase').value = cfg.base_url || '';
  $('#apiModel').value = cfg.model || '';
  $('#apiTimeout').value = cfg.timeout || 60;
  $('#apiExtra').value = cfg.extra && Object.keys(cfg.extra).length
    ? JSON.stringify(cfg.extra, null, 2) : '';
  $('#apiKey').value = '';
  $('#apiKey').placeholder = cfg.has_key ? '已保存 Key，留空表示不修改' : 'sk-...';
  $('#apiKeyHint').textContent = cfg.has_key
    ? '已有 Key 保存在本机。要更换直接输入新 Key；留空保存其它字段不会清掉。'
    : 'Key 只存在本机 data/llm.json，不会随代码或页面发出去。';
  $('#apiStatusPill').textContent = cfg.configured ? `已配置 · ${cfg.model}` : '未配置';
  $('#apiStatusPill').classList.toggle('on', !!cfg.configured);
  $('#btnApiClear').hidden = !cfg.has_key;
}

async function openApiSettings() {
  $('#modalApi').hidden = false;
  $('#apiTestResult').hidden = true;
  $('#apiTestResult').className = 'api-test';
  $('#apiTestResult').textContent = '';
  const body = $('#modalApi .modal-body');
  if (body) body.scrollTop = 0;
  try {
    fillApiForm(await api('/api/settings/llm'));
  } catch (e) {
    apiNotice('读取配置失败：' + apiErrorText(e), 'err');
  }
  setTimeout(() => { if (!$('#modalApi').hidden) $('#apiBase').focus(); }, 60);
}

async function testApiSettings() {
  if (apiTesting) return;
  let payload;
  try { payload = apiFormPayload(); } catch (e) { apiNotice(e.message, 'err'); return; }
  apiTesting = true;
  const btn = $('#btnApiTest');
  btn.disabled = true;
  btn.textContent = '测试中…';
  apiNotice('正在向接口发一条最小请求…');
  try {
    const res = await api('/api/settings/llm/test', { method: 'POST', body: payload });
    if (res.ok) {
      apiNotice(`连接成功 · ${res.model} · ${res.latency_ms}ms${res.reply ? `\n返回：${res.reply}` : ''}`, 'ok');
    } else {
      apiNotice('连接失败：' + (res.error || '接口没有返回错误说明'), 'err');
    }
  } catch (e) {
    apiNotice('测试失败：' + apiErrorText(e), 'err');
  } finally {
    apiTesting = false;
    btn.disabled = false;
    btn.textContent = '测试连接';
  }
}

async function saveApiSettings() {
  if (apiSaving) return;
  let payload;
  try { payload = apiFormPayload(); } catch (e) { apiNotice(e.message, 'err'); return; }
  apiSaving = true;
  const btn = $('#btnApiSave');
  btn.disabled = true;
  btn.textContent = '保存中…';
  try {
    const cfg = await api('/api/settings/llm', { method: 'PUT', body: payload });
    state.llmInfo = cfg;
    state.mode = cfg.configured ? 'llm' : 'rule';
    state.model = cfg.model || '';
    paintMode();
    fillApiForm(cfg);
    apiNotice(`已保存并启用 · ${cfg.model}`, 'ok');
    toast('模型 API 已保存，当前为模型模式');
  } catch (e) {
    apiNotice('保存失败：' + apiErrorText(e), 'err');
  } finally {
    apiSaving = false;
    btn.disabled = false;
    btn.textContent = '保存并启用';
  }
}

async function clearApiKey() {
  if (!confirm('清除本机保存的 API Key？\n\n地址和模型会保留，下次只需重新填 Key。')) return;
  try {
    const cfg = await api('/api/settings/llm', { method: 'DELETE' });
    state.llmInfo = cfg;
    state.mode = 'rule';
    state.model = cfg.model || '';
    paintMode();
    fillApiForm(cfg);
    apiNotice('Key 已清除，当前回到规则模式。', 'ok');
    toast('API Key 已清除');
  } catch (e) {
    apiNotice('清除失败：' + apiErrorText(e), 'err');
  }
}

async function openResume(rid) {
  if (!rid) return false;
  const seq = ++state.openSeq;

  // 先让旧简历的修改完整落盘，再切换上下文；失败时保留当前编辑现场。
  if (state.rid && state.resume && (state.dirty || state.saving || state.savePending)) {
    await saveNow();
  }
  if (seq !== state.openSeq) return false;

  state.loading = true;
  $('#editorScroll').setAttribute('aria-busy', 'true');
  if (!state.resume) setEmptyContent('正在打开简历…', '正在读取本地数据，请稍候。');
  try {
    const resume = await api(`/api/resumes/${encodeURIComponent(rid)}`);
    if (seq !== state.openSeq) return false;

    clearTimeout(state.saveTimer);
    state.saveTimer = null;
    state.saveGeneration = 0;
    state.savePending = false;
    state.dirty = false;
    state.rid = resume.id;
    state.resume = resume;
    state.sel = null;
    state.analysis = null;
    state.analysisError = '';
    state.analysisSeq += 1;
    state.analyzing = false;
    state.rewriteSeq += 1;
    state.rewriting = false;
    state.currentJob = null;
    state.tailor = null;
    state.tailorJd = '';
    state.tailorSeq += 1;
    state.tailoring = false;
    state.tailorSelected = new Set();
    state.tailorAfter = null;
    state.tailorError = '';
    state.expert = null;
    state.expertSeq += 1;
    state.expertLoading = false;
    state.expertSelected = new Set();
    state.expertAfter = null;
    state.expertError = '';
    state.applyingExpert = false;
    pendingImport = null;
    $('#modalSheet').hidden = true;
    renderTailor();
    renderExpert();
    $('#modalOnline').hidden = true;
    onlineActive = 'basic';
    localStorage.setItem('rw.lastResume', resume.id);
    const jd = localStorage.getItem(`rw.jd.${resume.id}`) || '';
    $('#jdInput').value = jd;
    renderJdSource();
    render();
    refreshVersions(resume.id);
    refreshApplications();
    saveStatus('已保存', 'ok');
    return true;
  } catch (e) {
    if (seq === state.openSeq && !state.resume) {
      setEmptyContent('暂时无法打开简历', `${apiErrorText(e)}。可以重试，或重新上传、空白新建。`);
    }
    throw e;
  } finally {
    if (seq === state.openSeq) {
      state.loading = false;
      $('#editorScroll').setAttribute('aria-busy', 'false');
    }
  }
}

/* ---------------- 渲染 ---------------- */

function render() {
  const has = !!state.resume;
  $('#emptyState').hidden = has;
  $('#editorInner').hidden = !has;
  $('#btnRaw').disabled = !has;
  $('#btnReparse').disabled = !has;
  $('#btnLayout').disabled = !has;
  $('#btnPreview').disabled = !has;
  $('#btnDesign').disabled = !has;
  $('#btnModules').disabled = !has;
  $('#btnOnline').disabled = !has;
  $('#btnTata').disabled = !has;
  $('#btnExport').disabled = !has;
  $('#exportDocxBtn').disabled = !has;
  $('#exportPdfBtn').disabled = !has;
  $('#btnSnapshot').disabled = !has;
  refreshAnalyzeButton();
  refreshRewriteButton();
  refreshTailorButton();
  refreshExpertButton();
  if (!has) {
    state.sel = null;
    state.analysis = null;
    state.analysisError = '';
    state.analyzing = false;
    state.rewriting = false;
    updateDocTitle();
    $('#sectionList').innerHTML = '<li class="rail-empty">尚未载入简历</li>';
    $('#cards').innerHTML = '';
    $('#docHead').innerHTML = `
      <div class="kicker">Resume · 简历工作台</div>
      <h1>等待载入一份简历</h1>
      <div class="sub">从简历库切换、上传 DOCX / PDF，或从空白开始</div>
    `;
    $('#statText').textContent = '—';
    saveStatus('未打开');
    updateOverview();
    return;
  }

  const r = state.resume;
  updateDocTitle();
  $('#docHead').innerHTML = `
    <div class="kicker">Resume · 简历</div>
    <h1>${esc(resumeDisplayName(r))}</h1>
    <div class="sub">${r.source ? '来源：' + esc(r.source) : '空白创建'} · 最后保存 ${esc(r.updated_at)}</div>
  `;
  $('#cards').innerHTML = basicsCard(r.data.basics) + r.data.sections.map(sectionCard).join('');
  renderRail();
  growAll($('#cards'));
  updateStats();
  $('#analysisBox').innerHTML = state.analysis
    ? analysisHTML(state.analysis)
    : (state.analysisError ? `<div class="notice notice-err" role="alert">${esc(state.analysisError)}</div>` : '');
  $('#rewriteBox').innerHTML = '';
  $('#selPill').textContent = '未选条目';
  $('#rewriteHint').hidden = false;
}

function photoSrc(b) {
  if (!b || !b.photo || !state.rid) return '';
  // 文件名没有变（换同格式照片还是 rid.jpg），加更新时间做缓存指纹，不然浏览器给旧图
  const stamp = (state.resume && state.resume.updated_at) || '';
  return `/api/resumes/${state.rid}/photo?v=${encodeURIComponent(b.photo + '@' + stamp)}`;
}

function basicsCard(b = {}) {
  const links = (b.links || []).join('  ');
  const photo = photoSrc(b);
  return `
  <section class="card" id="card-basics">
    <div class="card-head">
      <div class="sec-title" style="cursor:default">基本信息</div>
      <div class="tools"><span class="pill">必填</span></div>
    </div>
    <div class="basics">
      <div class="photo-row">
        <div class="avatar${photo ? '' : ' blank'}">${photo ? `<img src="${photo}" alt="证件照">` : '<span>无照片</span>'}</div>
        <div class="photo-copy">
          <b>证件照</b>
          <span>竖版 3:4 的 JPG / PNG，≤5MB。会出现在预览和导出的 DOCX 右上角；不传也不影响导出。</span>
        </div>
        <div class="photo-actions">
          <button class="btn ghost sm" data-act="photo-pick">${photo ? '更换照片' : '上传照片'}</button>
          ${photo ? '<button class="btn ghost sm" data-act="photo-del">移除</button>' : ''}
        </div>
      </div>
      <div class="grid-2">
        <label class="field"><span>姓名</span>
          <input class="input name-input" data-kind="basics" data-field="name" value="${esc(b.name)}" placeholder="你的名字">
        </label>
        <label class="field"><span>一句话定位</span>
          <input class="input" data-kind="basics" data-field="headline" value="${esc(b.headline)}" placeholder="如：交通运输专业应届生 · 数据分析方向">
        </label>
      </div>
      <div class="grid-3">
        <label class="field"><span>手机</span><input class="input" data-kind="basics" data-field="phone" value="${esc(b.phone)}"></label>
        <label class="field"><span>邮箱</span><input class="input" data-kind="basics" data-field="email" value="${esc(b.email)}"></label>
        <label class="field"><span>城市</span><input class="input" data-kind="basics" data-field="city" value="${esc(b.city)}"></label>
      </div>
      <label class="field"><span>主页 / 作品链接（空格分隔）</span>
        <input class="input" data-kind="basics" data-field="links" value="${esc(links)}" placeholder="https://github.com/xxx">
      </label>
      <div class="sub-block">
        <div class="sub-label">求职意向（选填）</div>
        <div class="grid-3">
          <label class="field"><span>意向岗位</span><input class="input" data-kind="basics" data-field="intent_role" value="${esc(b.intent_role)}" placeholder="数据分析 / 交通运输规划"></label>
          <label class="field"><span>意向城市</span><input class="input" data-kind="basics" data-field="intent_city" value="${esc(b.intent_city)}" placeholder="北京 / 长沙"></label>
          <label class="field"><span>到岗时间</span><input class="input" data-kind="basics" data-field="intent_available" value="${esc(b.intent_available)}" placeholder="2027.07"></label>
        </div>
        <div class="grid-3">
          <label class="field"><span>期望薪资</span><input class="input" data-kind="basics" data-field="intent_salary" value="${esc(b.intent_salary)}" placeholder="面议 / 15-20k"></label>
          <label class="field"><span>学历</span><input class="input" data-kind="basics" data-field="degree" value="${esc(b.degree)}" placeholder="硕士"></label>
          <label class="field"><span>毕业时间</span><input class="input" data-kind="basics" data-field="graduation" value="${esc(b.graduation)}" placeholder="2027.06"></label>
        </div>
      </div>
      <details class="more">
        <summary>更多网申信息（选填，不填也能导出）</summary>
        <div class="grid-3 more-grid">
          <label class="field"><span>性别</span><input class="input" data-kind="basics" data-field="gender" value="${esc(b.gender)}" placeholder="男 / 女"></label>
          <label class="field"><span>出生日期</span><input class="input" data-kind="basics" data-field="birth" value="${esc(b.birth)}" placeholder="2000-01-01"></label>
          <label class="field"><span>民族</span><input class="input" data-kind="basics" data-field="ethnicity" value="${esc(b.ethnicity)}" placeholder="汉族"></label>
          <label class="field"><span>政治面貌</span><input class="input" data-kind="basics" data-field="political" value="${esc(b.political)}" placeholder="中共党员 / 共青团员"></label>
          <label class="field"><span>籍贯</span><input class="input" data-kind="basics" data-field="native_place" value="${esc(b.native_place)}" placeholder="湖南 / 长沙"></label>
          <label class="field"><span>户籍</span><input class="input" data-kind="basics" data-field="household" value="${esc(b.household)}" placeholder="北京"></label>
          <label class="field"><span>婚姻状况</span><input class="input" data-kind="basics" data-field="marital" value="${esc(b.marital)}" placeholder="未婚"></label>
          <label class="field"><span>证件类型</span><input class="input" data-kind="basics" data-field="id_type" value="${esc(b.id_type)}" placeholder="身份证"></label>
          <label class="field"><span>证件号码</span><input class="input" data-kind="basics" data-field="id_no" value="${esc(b.id_no)}" placeholder="选填，只存本机"></label>
          <label class="field"><span>微信</span><input class="input" data-kind="basics" data-field="wechat" value="${esc(b.wechat)}"></label>
          <label class="field"><span>QQ</span><input class="input" data-kind="basics" data-field="qq" value="${esc(b.qq)}"></label>
          <label class="field"><span>邮编</span><input class="input" data-kind="basics" data-field="zip" value="${esc(b.zip)}"></label>
          <label class="field wide"><span>通信地址</span><input class="input" data-kind="basics" data-field="address" value="${esc(b.address)}"></label>
          <label class="field"><span>身高</span><input class="input" data-kind="basics" data-field="height" value="${esc(b.height)}" placeholder="175cm"></label>
          <label class="field"><span>体重</span><input class="input" data-kind="basics" data-field="weight" value="${esc(b.weight)}" placeholder="65kg"></label>
          <label class="field"><span>血型</span><input class="input" data-kind="basics" data-field="blood" value="${esc(b.blood)}"></label>
          <label class="field"><span>健康状况</span><input class="input" data-kind="basics" data-field="health" value="${esc(b.health)}" placeholder="健康"></label>
          <label class="field"><span>特长</span><input class="input" data-kind="basics" data-field="specialty" value="${esc(b.specialty)}"></label>
          <label class="field"><span>兴趣爱好</span><input class="input" data-kind="basics" data-field="hobbies" value="${esc(b.hobbies)}"></label>
          <label class="field"><span>紧急联系人</span><input class="input" data-kind="basics" data-field="emergency_name" value="${esc(b.emergency_name)}"></label>
          <label class="field"><span>紧急联系人电话</span><input class="input" data-kind="basics" data-field="emergency_phone" value="${esc(b.emergency_phone)}"></label>
        </div>
        <label class="check"><input type="checkbox" data-kind="basics" data-field="show_extra" ${b.show_extra ? 'checked' : ''}> 在简历里显示性别、出生、政治面貌、籍贯等信息</label>
      </details>
    </div>
  </section>`;
}

function sectionCard(sec) {
  const body = sec.type === 'text'
    ? `<div class="sec-text"><textarea class="area" rows="${Math.min(8, Math.max(2, (sec.text || '').split('\n').length + 1))}" data-kind="section-text" data-sid="${sec.id}" placeholder="每行一条">${esc(sec.text || '')}</textarea></div>`
    : (sec.entries || []).map((entry, ei) => entryCard(sec, entry, ei)).join('') +
      `<button class="add-line" data-act="add-entry" data-sid="${sec.id}">添加一条</button>`;

  return `
  <section class="card${sec.hidden ? ' sec-hidden' : ''}" data-card="${sec.id}" id="card-${sec.id}">
    <div class="card-head">
      <input class="sec-title" data-kind="section-title" data-sid="${sec.id}" value="${esc(sec.title)}">
      <div class="tools">
        ${sec.hidden ? '<span class="pill">未纳入</span>' : ''}
        <button class="icon-btn" data-act="move-up" data-sid="${sec.id}" title="上移">↑</button>
        <button class="icon-btn" data-act="move-down" data-sid="${sec.id}" title="下移">↓</button>
        <button class="icon-btn danger" data-act="del-section" data-sid="${sec.id}" title="删除章节">×</button>
      </div>
    </div>
    ${body}
  </section>`;
}

function entryCard(sec, entry, ei) {
  const bullets = (entry.bullets || []).map((b, bi) => `
    <div class="bullet-row" data-sid="${sec.id}" data-ei="${ei}" data-bi="${bi}">
      <textarea class="bullet" rows="1" data-kind="bullet" data-sid="${sec.id}" data-ei="${ei}" data-bi="${bi}" placeholder="做了什么 · 怎么做的 · 结果如何">${esc(b)}</textarea>
      <div class="bullet-tools">
        <button class="icon-btn danger" data-act="del-bullet" data-sid="${sec.id}" data-ei="${ei}" data-bi="${bi}" title="删除">×</button>
      </div>
    </div>`).join('');
  return `
  <div class="entry" data-sid="${sec.id}" data-ei="${ei}">
    <div class="entry-head">
      <input class="input header" data-kind="entry-header" data-sid="${sec.id}" data-ei="${ei}" value="${esc(entry.header)}" placeholder="单位 / 学校 / 项目名">
      <input class="input meta" data-kind="entry-meta" data-sid="${sec.id}" data-ei="${ei}" value="${esc(entry.meta)}" placeholder="2024.06 - 2024.09">
      <button class="icon-btn danger" data-act="del-entry" data-sid="${sec.id}" data-ei="${ei}" title="删除条目">×</button>
    </div>
    <div class="bullets">${bullets}</div>
    <button class="add-line" data-act="add-bullet" data-sid="${sec.id}" data-ei="${ei}">添加要点</button>
  </div>`;
}

function renderRail() {
  const secs = state.resume.data.sections;
  const active = state.sel ? state.sel.sid : '';
  $('#sectionList').innerHTML = secs.length ? secs.map((s, i) => {
    const count = s.type === 'entries' ? (s.entries || []).length : ((s.text || '').split('\n').filter(Boolean).length);
    return `<li class="rail-item ${s.id === active ? 'active' : ''}${s.hidden ? ' is-hidden' : ''}" data-goto="${s.id}">
      <span class="idx">${String(i + 1).padStart(2, '0')}</span>
      <span class="name">${esc(s.title)}</span>
      <span class="count">${s.hidden ? '排除' : count}</span>
    </li>`;
  }).join('') : '<li class="rail-empty">还没有章节</li>';
  $('#secCount').textContent = String(secs.length);
}

async function refreshVersions(rid = state.rid) {
  if (!rid) {
    $('#versionList').innerHTML = '<li class="rail-empty">还没有快照</li>';
    $('#verCount').textContent = '0';
    return;
  }
  try {
    const res = await api(`/api/resumes/${encodeURIComponent(rid)}/versions`);
    if (rid !== state.rid) return;
    $('#versionList').innerHTML = res.items.length ? res.items.map((v) => `
      <li class="rail-item" data-vid="${v.id}">
        <span class="idx">${esc(v.label)}</span>
        <span class="name">${esc(v.created_at.slice(5, 16))}</span>
      </li>`).join('') : '<li class="rail-empty">还没有快照</li>';
    $('#verCount').textContent = String(res.items.length);
  } catch (e) {
    if (rid !== state.rid) return;
    $('#versionList').innerHTML = `<li class="rail-empty">快照读取失败 <button class="text-btn" data-versions-retry>重试</button></li>`;
  }
}

function switchRailTab(name) {
  $$('.rail-tab').forEach((tab) => {
    const on = tab.dataset.railTab === name;
    tab.classList.toggle('active', on);
    tab.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  $$('.rail-pane').forEach((pane) => {
    pane.hidden = pane.dataset.railPane !== name;
  });
}

function switchPanelTab(name) {
  $$('.panel-tab').forEach((tab) => {
    const on = tab.dataset.panelTab === name;
    tab.classList.toggle('active', on);
    tab.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  $$('.panel-pane').forEach((pane) => {
    pane.hidden = pane.dataset.panelPane !== name;
  });
}

function updateStats() {
  const d = state.resume.data;
  const bullets = (d.sections || []).flatMap((s) => (s.entries || []).flatMap((e) => e.bullets || []));
  const chars = bullets.join('').length + (d.sections || []).reduce((n, s) => n + (s.text || '').length, 0);
  $('#statText').textContent = `${(d.sections || []).length} 节 · ${bullets.length} 条要点 · ${chars} 字`;
  updateOverview();
}

function updateOverview() {
  const has = !!(state.resume && state.resume.data);
  const data = has ? state.resume.data : { basics: {}, sections: [] };
  const secs = data.sections || [];
  const bullets = secs.flatMap((s) => (s.entries || []).flatMap((e) => e.bullets || []));
  const apps = (typeof appState !== 'undefined' && appState.items) ? appState.items : [];
  const intents = apps.filter((x) => (x.status || '') === '意向').length;
  const active = apps.filter((x) => ['已投递', '笔试', '一面', '二面', '终面'].includes(x.status || '已投递')).length;

  const set = (id, text) => { const el = $(id); if (el) el.textContent = text; };

  set('#statSections', String(secs.length));
  set('#statBullets', String(bullets.length));
  set('#statApps', String(apps.length));
  set('#statAppsFoot', apps.length ? `意向 ${intents} · 在途 ${active}` : '意向与在途进度');
  set('#statSectionsFoot', has ? `已排除 ${secs.filter((s) => s.hidden).length} 节` : '基本信息固定在顶部');
  set('#statBulletsFoot', has ? '可直接点选生成改写候选' : '经历要点会汇总到这里');

  const a = state.analysis;
  const blocked = !!(a && a.verdict && a.verdict.key === 'blocked');
  const score = a && !blocked ? String(a.score) : '—';
  set('#statMatch', score);
  set('#statMatchDelta', a ? (blocked ? '门槛未过' : (a.verdict && a.verdict.label) || '已分析') : '待分析');
  set('#statMatchFoot', a ? (a.summary || '匹配度来自右侧职位对齐') : '粘贴 JD 后给出匹配分');

  const b = data.basics || {};
  set('#sideName', has ? (b.name || state.resume.name || '未命名简历') : '未命名简历');
  set('#sideMeta', has ? `${secs.length} 节 · ${state.resume.source || '空白创建'}` : '在上方上传或新建');
  set('#heroSource', has ? (state.resume.source || '空白创建') : '本地存储');

  const avatar = $('#sideAvatar');
  if (avatar) avatar.textContent = has ? ((b.name || '简').slice(0, 1)) : '简';
}

function growOne(t) {
  if (!t || t.tagName !== 'TEXTAREA') return;
  t.style.height = 'auto';
  t.style.height = `${t.scrollHeight + 2}px`;
}

function growAll(scope = document) {
  scope.querySelectorAll('textarea').forEach(growOne);
}

/* ---------------- 数据变更 ---------------- */

function findSection(sid) { return state.resume.data.sections.find((s) => s.id === sid); }

function scheduleSave() {
  if (!state.rid || !state.resume) return;
  state.dirty = true;
  state.savePending = true;
  state.saveGeneration += 1;
  saveStatus('待保存', 'busy');
  clearTimeout(state.saveTimer);
  state.saveTimer = setTimeout(() => {
    state.saveTimer = null;
    // 自动保存的失败已落到保存状态和提示中，避免未处理 rejection。
    saveNow().catch(() => {});
  }, 900);
}

function saveNow(opts = {}) {
  clearTimeout(state.saveTimer);
  state.saveTimer = null;
  if (!state.rid || !state.resume) return Promise.resolve(true);
  if (state.savePromise) {
    if (state.dirty) state.savePending = true;
    return state.savePromise;
  }
  if (!state.dirty && !state.savePending && !opts.force) return Promise.resolve(true);

  state.savePending = true;
  state.saving = true;
  let run;
  run = Promise.resolve().then(async () => {
    let force = !!opts.force;
    try {
      while (state.savePending && state.rid && state.resume) {
        state.savePending = false;
        const rid = state.rid;
        const target = state.resume;
        const generation = state.saveGeneration;
        saveStatus('保存中…', 'busy');
        try {
          // 请求期间用户仍可能继续输入；发送快照，不用会被后续编辑改写的引用。
          const data = JSON.parse(JSON.stringify(target.data));
          const payload = { data };
          // 简历名是简历库里的标题：用户改过名后不能再被「姓名」覆盖。
          // 只有还是默认名（新上传/空白新建）时才用姓名自动补一次。
          const personName = String((data.basics || {}).name || '').trim();
          const title = String(target.name || '').trim();
          if (personName && (!title || title === '未命名简历')) payload.name = personName.slice(0, 60);
          if (!force && target.revision != null) payload.revision = target.revision;
          const updated = await api(`/api/resumes/${encodeURIComponent(rid)}`, { method: 'PUT', body: payload });
          if (!updated) throw new Error('简历不存在或已被删除');
          // 迟到响应只能更新它所属的那份简历，不能污染新打开的编辑上下文。
          if (state.rid === rid && state.resume === target) {
            target.updated_at = updated.updated_at;
            target.name = updated.name;
            if (updated.revision != null) target.revision = updated.revision;
            if (state.saveGeneration === generation) {
              state.dirty = false;
              saveStatus(`已保存 ${new Date().toLocaleTimeString('zh-CN', { hour12: false }).slice(0, 5)}`, 'ok');
            } else {
              state.dirty = true;
              state.savePending = true;
            }
          }
          force = false;
        } catch (e) {
          if (e && e.status === 409 && state.rid === rid && state.resume === target) {
            saveStatus('保存冲突', 'err');
            const overwrite = confirm('这份简历在另一个窗口被修改过。\n\n'
              + '点“确定”：用当前编辑器里的内容覆盖对方修改。\n'
              + '点“取消”：保留对方版本，当前改动仍留在编辑器中，可稍后手动保存。');
            if (overwrite) {
              force = true;
              state.savePending = true;
              continue;
            }
            state.dirty = true;
            toast('保存冲突：未覆盖另一窗口的修改，当前内容仍保留在编辑器中', true);
            throw e;
          }
          if (state.rid === rid && state.resume === target) {
            state.dirty = true;
            saveStatus('保存失败', 'err');
          }
          toast('保存失败：' + apiErrorText(e), true);
          throw e;
        }
      }
      return true;
    } finally {
      // 只有当前这一次队列可以清理自己的状态，避免旧队列误清新队列。
      if (state.savePromise === run) {
        state.saving = false;
        state.savePromise = null;
      }
    }
  });
  state.savePromise = run;
  return run;
}

function saveStatus(text, kind) {
  $('#saveText').textContent = text;
  $('#saveDot').className = 'dot' + (kind === 'busy' ? ' busy' : kind === 'err' ? ' err' : '');
  const chip = $('#saveChip');
  if (chip) {
    chip.classList.toggle('is-busy', kind === 'busy');
    chip.classList.toggle('is-err', kind === 'err');
    chip.title = text;
  }
}

/* ---------------- 事件 ---------------- */

function bindEvents() {
  ['#btnPick', '#btnUpload2'].forEach((s) => $(s).addEventListener('click', () => $('#fileInput').click()));
  $('#btnBlank2').addEventListener('click', blankResume);
  $('#btnBlank').addEventListener('click', blankResume);
  $('#fileInput').addEventListener('change', (e) => {
    const file = e.target.files[0];
    if (file) uploadFile(file);
    e.target.value = '';
  });

  const dz = $('#dropZone');
  ['dragenter', 'dragover'].forEach((ev) => dz.addEventListener(ev, (e) => {
    e.preventDefault(); dz.classList.add('hot');
  }));
  ['dragleave', 'drop'].forEach((ev) => dz.addEventListener(ev, (e) => {
    e.preventDefault(); dz.classList.remove('hot');
  }));
  dz.addEventListener('drop', (e) => {
    const file = e.dataTransfer.files[0];
    if (file) uploadFile(file);
  });

  $('#cards').addEventListener('input', onCardInput);
  $('#cards').addEventListener('click', onCardClick);
  $('#cards').addEventListener('focusin', (e) => {
    const t = e.target;
    if (t.matches('textarea.bullet')) selectBullet(t.dataset.sid, +t.dataset.ei, +t.dataset.bi);
    if (t.tagName === 'TEXTAREA') growOne(t);
  });

  $('#sectionList').addEventListener('click', (e) => {
    const li = e.target.closest('[data-goto]');
    if (!li) return;
    const card = document.getElementById(`card-${li.dataset.goto}`);
    if (card) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
    $$('#sectionList .rail-item').forEach((x) => x.classList.remove('active'));
    li.classList.add('active');
  });

  $('#versionList').addEventListener('click', async (e) => {
    if (e.target.closest('[data-versions-retry]')) { await refreshVersions(); return; }
    const li = e.target.closest('[data-vid]');
    if (!li) return;
    if (!confirm('恢复这个版本？当前未冻结的修改会被覆盖。')) return;
    try {
      const r = await api(`/api/resumes/${state.rid}/restore/${li.dataset.vid}`, { method: 'POST' });
      state.resume = r;
      render();
      toast('已恢复到 ' + li.querySelector('.idx').textContent);
    } catch (err) { toast('恢复失败：' + err.message, true); }
  });

  $('#btnSnapshot').addEventListener('click', async () => {
    try {
      await saveNow();
      const v = await api(`/api/resumes/${state.rid}/versions`, { method: 'POST', body: {} });
      await refreshVersions();
      toast('已冻结 ' + v.label);
    } catch (e) { toast('冻结失败：' + e.message, true); }
  });

  $('#btnAnalyze').addEventListener('click', analyze);
  $('#btnRewrite').addEventListener('click', rewrite);
  $('#btnApiSettings').addEventListener('click', openApiSettings);
  $('#btnApiSettings2').addEventListener('click', openApiSettings);
  $('#btnTailor').addEventListener('click', startTailor);
  $('#tailorBox').addEventListener('change', onTailorCheck);
  $('#tailorBox').addEventListener('click', onTailorClick);
  $('#btnExpert').addEventListener('click', startExpert);
  $('#expertBox').addEventListener('change', onExpertCheck);
  $('#expertBox').addEventListener('click', onExpertClick);
  $('#btnApiTest').addEventListener('click', testApiSettings);
  $('#btnApiSave').addEventListener('click', saveApiSettings);
  $('#btnApiClear').addEventListener('click', clearApiKey);
  $('#apiPresets').addEventListener('click', (e) => {
    const preset = e.target.closest('[data-base]');
    if (!preset) return;
    $('#apiBase').value = preset.dataset.base || '';
    if (preset.dataset.model && !$('#apiModel').value.trim()) {
      $('#apiModel').placeholder = preset.dataset.model;
    }
    $('#apiBase').focus();
  });
  const closeExportMenu = () => {
    $('#exportMenu').hidden = true;
    $('#btnExport').setAttribute('aria-expanded', 'false');
  };
  $('#btnExport').addEventListener('click', (e) => {
    e.stopPropagation();
    if ($('#btnExport').disabled) return;
    $('#moreMenu').hidden = true;
    $('#btnMore').setAttribute('aria-expanded', 'false');
    const open = $('#exportMenu').hidden;
    $('#exportMenu').hidden = !open;
    $('#btnExport').setAttribute('aria-expanded', open ? 'true' : 'false');
  });
  $('#exportMenu').addEventListener('click', (e) => {
    if (e.target.closest('.export-option')) closeExportMenu();
  });
  const runExport = (kind, ev) => {
    closeExportMenu();
    const top = $('#btnExport');
    const label = top.innerHTML;
    top.disabled = true;
    top.textContent = kind === 'pdf' ? '生成 PDF…' : '导出中…';
    const task = kind === 'pdf' ? exportPdf(ev) : exportDocx(ev);
    Promise.resolve(task).finally(() => {
      top.disabled = false;
      top.innerHTML = label;
    });
  };
  $('#exportDocxBtn').addEventListener('click', (e) => runExport('docx', e));
  $('#exportPdfBtn').addEventListener('click', (e) => runExport('pdf', e));
  $('#previewPdf').addEventListener('click', exportPdf);
  $('#previewDocx').addEventListener('click', exportDocx);
  $('#btnTata').addEventListener('click', openTata);
  $('#tataSyncBtn').addEventListener('click', syncTata);
  $('#tataRetryBtn').addEventListener('click', retryTata);
  $('#btnPreview').addEventListener('click', preview);
  bindLayoutEvents();
  $('#btnDesign').addEventListener('click', openDesign);
  $('#btnModules').addEventListener('click', openModules);
  $('#btnOnline').addEventListener('click', openOnline);
  $('#onlineNav').addEventListener('click', (e) => {
    const item = e.target.closest('[data-online-nav]');
    if (!item) return;
    onlineActive = item.dataset.onlineNav;
    renderOnline();
  });
  $('#onlineFields').addEventListener('input', onOnlineInput);
  $('#onlineFields').addEventListener('click', onOnlineClick);
  $('#onlinePrefill').addEventListener('click', prefillOnline);
  $('#onlineTata').addEventListener('click', syncOnlineTata);
  $('#onlineExport').addEventListener('click', exportOnline);
  $('#onlineImport').addEventListener('click', () => $('#onlineImportFile').click());
  $('#onlineImportFile').addEventListener('change', importOnline);
  $('#sheetApply').addEventListener('click', applyPendingImport);
  $('#onlineDone').addEventListener('click', async () => {
    try {
      await saveNow();
      $('#modalOnline').hidden = true;
    } catch (e) { /* 保存失败时保留弹窗，用户可继续检查并导出 */ }
  });
  $('#moduleGrid').addEventListener('click', (e) => {
    const card = e.target.closest('[data-module]');
    if (card) addModule(card.dataset.module);
  });
  $('#designGrid').addEventListener('click', async (e) => {
    const card = e.target.closest('[data-design]');
    if (!card || !state.resume) return;
    state.resume.data.design = card.dataset.design;
    $('#modalDesign').hidden = true;
    render();
    try { await saveNow(); toast('样式已切换'); } catch (err) { toast('保存失败：' + err.message, true); }
  });
  $('#photoInput').addEventListener('change', async (e) => {
    const f = e.target.files && e.target.files[0];
    e.target.value = '';
    if (!f || !state.rid) return;
    if (f.size > 5 * 1024 * 1024) { toast('照片超过 5MB，先压缩', true); return; }
    const fd = new FormData();
    fd.append('file', f);
    try {
      // 先把编辑器里的改动落盘，再传照片：后端只改 basics.photo，
      // 但 revision 必须是最新的，否则会拿到 409 / 覆盖未保存内容
      await saveNow();
      const rev = state.resume && state.resume.revision;
      if (rev != null) fd.append('revision', String(rev));
      const resp = await fetch(`/api/resumes/${state.rid}/photo`, { method: 'POST', body: fd });
      if (!resp.ok) {
        let msg = `上传失败 (${resp.status})`;
        try { msg = (await resp.json()).detail || msg; } catch (err) { /* ignore */ }
        throw new Error(msg);
      }
      const updated = await resp.json();
      // 只把照片和版本号合并回本地，不整份重取：整份重取会把刚编辑还没保存的内容冲掉
      if (state.resume) {
        if (updated.revision != null) state.resume.revision = updated.revision;
        state.resume.updated_at = updated.updated_at;
        const basics = state.resume.data.basics || (state.resume.data.basics = {});
        basics.photo = ((updated.data || {}).basics || {}).photo || basics.photo;
      }
      render();
      toast('照片已更新');
    } catch (err) { toast(err.message, true); }
  });
  $('#btnRaw').addEventListener('click', showRaw);
  $('#btnReparse').addEventListener('click', reparseResume);
  $('#railTabs').addEventListener('click', (e) => {
    const tab = e.target.closest('[data-rail-tab]');
    if (tab) switchRailTab(tab.dataset.railTab);
  });
  $('#panelTabs').addEventListener('click', (e) => {
    const tab = e.target.closest('[data-panel-tab]');
    if (tab) switchPanelTab(tab.dataset.panelTab);
  });
  $('#btnMore').addEventListener('click', (e) => {
    e.stopPropagation();
    $('#exportMenu').hidden = true;
    $('#btnExport').setAttribute('aria-expanded', 'false');
    const menu = $('#moreMenu');
    menu.hidden = !menu.hidden;
    $('#btnMore').setAttribute('aria-expanded', menu.hidden ? 'false' : 'true');
  });
  $('#moreMenu').addEventListener('click', () => {
    $('#moreMenu').hidden = true;
    $('#btnMore').setAttribute('aria-expanded', 'false');
  });
  document.addEventListener('click', (e) => {
    if (!$('#moreWrap').contains(e.target)) {
      $('#moreMenu').hidden = true;
      $('#btnMore').setAttribute('aria-expanded', 'false');
    }
    if (!$('#exportWrap').contains(e.target)) {
      $('#exportMenu').hidden = true;
      $('#btnExport').setAttribute('aria-expanded', 'false');
    }
  });
  $('#btnLibrary').addEventListener('click', showLibrary);

  // 把这些侧栏入口从居中弹窗改为占满右侧工作区的页面；返回箭头仍复用 data-close。
  const navTarget = { navEditor: null };
  NAV_MODAL_MAP.forEach(([modalId, navId]) => {
    navTarget[navId] = modalId;
    const modal = $('#' + modalId);
    if (!modal) return;
    modal.classList.add('page-modal');
    const back = modal.querySelector('.modal-head [data-close]');
    if (back) {
      back.textContent = '←';
      back.title = '返回简历编辑';
      back.setAttribute('aria-label', '返回简历编辑');
    }
  });
  $$('.nav-item').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (btn.disabled) return;
      closePageModals(navTarget[btn.id] || null);
    });
  });
  $('#libUpload').addEventListener('click', () => { $('#modalLibrary').hidden = true; $('#fileInput').click(); });
  $('#libBlank').addEventListener('click', async () => { $('#modalLibrary').hidden = true; await blankResume(); });
  $('#jdInput').addEventListener('input', () => {
    if (state.rid) localStorage.setItem(`rw.jd.${state.rid}`, $('#jdInput').value);
    if (state.currentJob) {
      state.currentJob = null;
      renderJdSource();
    }
    state.analysisSeq += 1;
    state.analyzing = false;
    state.analysis = null;
    state.analysisError = '';
    $('#analysisBox').innerHTML = '';
    updateOverview();
    refreshAnalyzeButton();
    refreshTailorButton();
    if (state.tailor && state.tailorJd && $('#jdInput').value.trim() !== state.tailorJd) {
      const hint = $('#tailorHint');
      if (hint) hint.textContent = 'JD 已经改过。当前方案是按旧 JD 生成的，建议重新生成后再应用。';
    }
  });

  $$('[data-close]').forEach((b) => b.addEventListener('click', () => {
    b.closest('.modal').hidden = true;
  }));
  $$('.modal').forEach((m) => m.addEventListener('click', (e) => {
    if (e.target === m) m.hidden = true;
  }));
  const navModalObserver = new MutationObserver(syncNavActive);
  NAV_MODAL_MAP.forEach(([modalId]) => {
    const modal = $('#' + modalId);
    if (modal) navModalObserver.observe(modal, { attributes: true, attributeFilter: ['hidden'] });
  });
  syncNavActive();

  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
      e.preventDefault();
      saveNow().then(() => toast('已保存')).catch(() => {});
    }
    if (e.key === 'Escape') {
      $$('.modal').forEach((m) => { m.hidden = true; });
      $('#moreMenu').hidden = true;
      $('#btnMore').setAttribute('aria-expanded', 'false');
      $('#exportMenu').hidden = true;
      $('#btnExport').setAttribute('aria-expanded', 'false');
    }
  });

  window.addEventListener('beforeunload', (e) => {
    if (state.dirty) { e.preventDefault(); e.returnValue = ''; }
  });
}

function onCardInput(e) {
  const t = e.target;
  const kind = t.dataset.kind;
  if (!kind || !state.resume) return;
  const d = state.resume.data;
  if (kind === 'basics') {
    const field = t.dataset.field;
    if (field === 'show_extra') {
      d.basics.show_extra = t.checked;
    } else if (field === 'links') {
      d.basics.links = t.value.split(/\s+/).filter(Boolean);
    } else {
      d.basics[field] = t.value;
      if (field === 'name') updateDocTitle();
    }
  } else if (kind === 'section-title') {
    findSection(t.dataset.sid).title = t.value;
  } else if (kind === 'section-text') {
    findSection(t.dataset.sid).text = t.value;
  } else if (kind === 'entry-header' || kind === 'entry-meta') {
    const sec = findSection(t.dataset.sid);
    const entry = sec.entries[+t.dataset.ei];
    if (kind === 'entry-header') entry.header = t.value; else entry.meta = t.value;
  } else if (kind === 'bullet') {
    const sec = findSection(t.dataset.sid);
    sec.entries[+t.dataset.ei].bullets[+t.dataset.bi] = t.value;
    if (state.sel && state.sel.sid === t.dataset.sid && state.sel.ei === +t.dataset.ei && state.sel.bi === +t.dataset.bi) {
      state.rewriteSeq += 1;
      state.rewriting = false;
      refreshRewriteButton();
    }
  }
  // 输入时只调整当前文本域，避免每个按键都遍历并重排整份简历。
  if (t.tagName === 'TEXTAREA') growOne(t);
  scheduleSave();
  updateStats();
}

async function onCardClick(e) {
  const btn = e.target.closest('[data-act]');
  if (!btn) return;
  const act = btn.dataset.act;
  if (act === 'photo-pick') { $('#photoInput').click(); return; }
  if (act === 'photo-del') {
    if (!confirm('移除这张照片？')) return;
    try {
      await saveNow();
      const rev = state.resume && state.resume.revision;
      const q = rev != null ? `?revision=${encodeURIComponent(rev)}` : '';
      const updated = await api(`/api/resumes/${state.rid}/photo${q}`, { method: 'DELETE' });
      if (state.resume) {
        if (updated.revision != null) state.resume.revision = updated.revision;
        state.resume.updated_at = updated.updated_at;
        const basics = state.resume.data.basics || (state.resume.data.basics = {});
        delete basics.photo;
      }
      render();
      toast('照片已移除');
    } catch (err) { toast('移除失败：' + err.message, true); }
    return;
  }
  const sid = btn.dataset.sid;
  const ei = btn.dataset.ei !== undefined ? +btn.dataset.ei : null;
  const bi = btn.dataset.bi !== undefined ? +btn.dataset.bi : null;
  const secs = state.resume.data.sections;
  const sec = sid ? findSection(sid) : null;

  if (act === 'add-entry') {
    sec.entries.push({ header: '', meta: '', bullets: [''] });
  } else if (act === 'del-entry') {
    if (!confirm('删除这一条？')) return;
    sec.entries.splice(ei, 1);
  } else if (act === 'add-bullet') {
    sec.entries[ei].bullets.push('');
  } else if (act === 'del-bullet') {
    sec.entries[ei].bullets.splice(bi, 1);
  } else if (act === 'del-section') {
    if (!confirm(`删除章节「${sec.title}」及其内容？`)) return;
    state.resume.data.sections = secs.filter((s) => s.id !== sid);
  } else if (act === 'move-up' || act === 'move-down') {
    const i = secs.findIndex((s) => s.id === sid);
    const j = act === 'move-up' ? i - 1 : i + 1;
    if (j >= 0 && j < secs.length) {
      [secs[i], secs[j]] = [secs[j], secs[i]];
    }
  } else { return; }

  render();
  scheduleSave();
}

function selectBullet(sid, ei, bi) {
  state.sel = { sid, ei, bi };
  $$('.bullet-row').forEach((row) => row.classList.remove('sel'));
  const row = document.querySelector(`.bullet-row[data-sid="${sid}"][data-ei="${ei}"][data-bi="${bi}"]`);
  if (row) row.classList.add('sel');
  const sec = findSection(sid);
  $('#selPill').textContent = `${sec ? sec.title : ''} · 第 ${ei + 1} 条`;
  state.rewriteSeq += 1;
  state.rewriting = false;
  refreshRewriteButton();
  switchPanelTab('rewrite');
}

/* ---------------- 上传 / 新建 ---------------- */

function setUploading(on) {
  state.uploading = on;
  ['#btnPick', '#btnUpload2', '#libUpload', '#fileInput'].forEach((sel) => {
    const el = $(sel);
    if (el) el.disabled = on;
  });
  $('#btnPick').textContent = on ? '解析中…' : '选择文件';
  $('#btnUpload2').textContent = on ? '正在解析…' : '上传新简历';
  $('#dropZone').setAttribute('aria-busy', String(on));
  if (!state.resume && on) {
    setEmptyContent('正在解析简历…', '正在提取并整理章节，请不要重复上传。');
  }
}

async function uploadFile(file) {
  if (!file || state.uploading) return;
  const ext = (file.name.split('.').pop() || '').toLowerCase();
  if (!['docx', 'pdf', 'txt', 'md'].includes(ext)) {
    toast('仅支持 docx / pdf / txt / md 文件', true);
    return;
  }
  if (!file.size) { toast('文件内容为空，请选择有效简历', true); return; }
  if (file.size > 15 * 1024 * 1024) { toast('文件不能超过 15MB，请压缩后重试', true); return; }
  setUploading(true);
  const fd = new FormData();
  fd.append('file', file);
  try {
    if (state.dirty || state.saving || state.savePending) await saveNow();
    const r = await api('/api/resumes/upload', { method: 'POST', body: fd });
    await openResume(r.id);
    refreshLibBadge();
    toast(`已解析「${r.name}」：${r.data.sections.length} 个章节`);
  } catch (e) {
    if (!state.resume) setEmptyContent('简历解析失败', `${apiErrorText(e)}。可以修正文件后重新上传。`);
    toast('解析失败：' + apiErrorText(e), true);
  } finally {
    setUploading(false);
    $('#fileInput').value = '';
  }
}

function setCreating(on) {
  state.creating = on;
  ['#btnBlank', '#btnBlank2', '#libBlank'].forEach((sel) => {
    const el = $(sel);
    if (el) el.disabled = on;
  });
  $('#btnBlank2').textContent = on ? '正在创建…' : '从空白开始';
}

async function blankResume() {
  if (state.creating) return;
  setCreating(true);
  try {
    if (state.dirty || state.saving || state.savePending) await saveNow();
    const r = await api('/api/resumes/new', { method: 'POST', body: { name: '未命名简历' } });
    await openResume(r.id);
    refreshLibBadge();
    toast('已创建空白简历');
  } catch (e) {
    toast('创建失败：' + apiErrorText(e), true);
  } finally {
    setCreating(false);
  }
}

/* ---------------- 投递库 ---------------- */

const APP_STATUSES = ['意向', '已投递', '笔试', '一面', '二面', '终面', 'Offer', '已结束'];

function applicationOf(jobId) {
  if (jobId === null || jobId === undefined) return null;
  return appState.items.find((item) => item.job_id !== null && Number(item.job_id) === Number(jobId)) || null;
}

// 岗位 id 每次同步都会重排，优先用稳定键匹配；老记录没有 job_key 才退回 job_id
function applicationOfJob(job) {
  if (!job) return null;
  const key = job.job_key;
  if (key) {
    const hit = appState.items.find((item) => item.job_key === key);
    if (hit) return hit;
  }
  return applicationOf(job.id);
}

function applicationItemHTML(item) {
  const company = esc(item.company || '未标注企业');
  const isOff = item.kind === '非校内';
  const isCampus = item.kind === '校内';
  const href = item.event_url || item.job_url || '';
  const head = href
    ? `<a class="app-company" href="${esc(href)}" target="_blank" rel="noopener" title="${isCampus ? '打开岗位原页' : isOff ? '打开公告原文' : '打开宣讲会入口'}">${company}</a>`
    : `<span class="app-company no-link" title="${isCampus ? '这条岗位没有原页链接' : isOff ? '这条岗位没有原文链接' : '这条岗位没有宣讲会链接'}">${company}</span>`;
  const when = (isCampus || isOff) ? (item.date ? `发布 ${item.date}` : '') : [item.date, item.time].filter(Boolean).join(' ');
  const meta = [item.school, when, isCampus ? '校内岗位' : isOff ? '非校内' : '宣讲会'].filter(Boolean).join(' · ');
  // job_id 为 null 说明这条岗位已经从岗位池里下线，但投递记录本身要保留
  const offline = item.job_id === null || item.job_id === undefined;
  const status = item.status || '已投递';
  const options = APP_STATUSES.includes(status) ? APP_STATUSES : [status].concat(APP_STATUSES);
  return `
    <li class="app-item${status === '意向' ? ' is-intent' : ''}" data-app="${item.id}">
      ${head}
      <span class="app-title">${esc(item.title || '未标注岗位')}${status === '意向' ? '<span class="app-tag">意向</span>' : ''}${offline ? '<span class="app-tag">岗位已下线</span>' : ''}</span>
      ${meta ? `<span class="app-meta">${esc(meta)}</span>` : ''}
      <div class="app-row">
        <select class="app-status" data-app-status="${item.id}" title="更新投递状态">
          ${options.map((s) => `<option value="${esc(s)}" ${s === status ? 'selected' : ''}>${esc(s)}</option>`).join('')}
        </select>
        <button class="icon-btn app-del" data-app-del="${item.id}" title="删除这条记录">×</button>
      </div>
    </li>`;
}

function filteredApplications() {
  const { kind, status } = appState;
  return appState.items.filter((item) => {
    if (kind && (item.kind || '宣讲会') !== kind) return false;
    if (status && (item.status || '已投递') !== status) return false;
    return true;
  });
}

function renderApplications() {
  const count = $('#appCount');
  if (!count) return;
  const n = appState.items.length;
  const intents = appState.items.filter((item) => (item.status || '') === '意向').length;
  count.textContent = String(n);
  const badge = $('#appBadge');
  if (badge) {
    badge.textContent = String(n);
    badge.hidden = n === 0;
  }
  const shown = filteredApplications();
  const modalCount = $('#appModalCount');
  if (modalCount) modalCount.textContent = (appState.kind || appState.status) ? `${shown.length}/${n} 条` : `${n} 条`;
  const summary = $('#appSummary');
  if (summary) {
    const parts = [`共 ${n} 条`, `意向 ${intents}`, `其他状态 ${n - intents}`];
    if (appState.kind) parts.push(appState.kind);
    if (appState.status) parts.push(`状态「${appState.status}」`);
    if (appState.kind || appState.status) parts.push(`筛出 ${shown.length} 条`);
    summary.textContent = parts.join(' · ');
  }
  const emptyAll = '<li class="rail-empty">还没有投递记录。到「找岗位」点岗位旁的「＋ 投递库」或「☆ 意向」。</li>';
  const emptyFiltered = '<li class="rail-empty">当前分类下没有记录，换个来源或状态看看。</li>';
  const html = n ? appState.items.map(applicationItemHTML).join('') : emptyAll;
  const list = $('#applicationList');
  if (list) list.innerHTML = html;
  const modalList = $('#appModalList');
  if (modalList) modalList.innerHTML = shown.length ? shown.map(applicationItemHTML).join('') : (n ? emptyFiltered : emptyAll);
  updateOverview();
}

async function refreshApplications() {
  const seq = ++appState.seq;
  try {
    const res = await api('/api/applications');
    if (seq !== appState.seq) return;
    appState.items = res.items || [];
    appState.loaded = true;
    renderApplications();
    renderJdSource();
    if (!$('#modalJobs').hidden) renderJobs();
  } catch (e) {
    if (seq === appState.seq) toast('读取投递库失败：' + apiErrorText(e), true);
  }
}

async function openApplications() {
  showPageModal('modalApplications');
  await refreshApplications();
}

async function recordApplication(jobId, button, status = '已投递') {
  if (!jobId) return;
  const isIntent = status === '意向';
  try {
    const res = await api('/api/applications', {
      method: 'POST',
      body: { job_id: Number(jobId), resume_id: state.rid || '', status },
    });
    await refreshApplications();
    switchRailTab('apps');
    if (button && button.isConnected) {
      button.disabled = true;
      button.textContent = isIntent ? '★ 意向' : '✓';
      button.title = isIntent ? '已加入意向' : '已在投递库';
    }
    const name = (res.item && (res.item.company || res.item.title)) || '这条岗位';
    toast(isIntent ? `已把「${name}」加入意向，点顶栏「投递」查看` : `已保存「${name}」到投递库，点顶栏「投递」查看`);
  } catch (e) {
    toast((status === '意向' ? '加入意向失败：' : '保存到投递库失败：') + e.message, true);
  }
}

async function updateApplicationStatus(appId, status) {
  try {
    await api(`/api/applications/${appId}`, { method: 'PATCH', body: { status } });
    await refreshApplications();
    toast(`状态已改为「${status}」`);
  } catch (e) {
    toast('更新投递状态失败：' + e.message, true);
    await refreshApplications();
  }
}

async function removeApplication(appId) {
  if (!confirm('删除这条投递记录？')) return;
  try {
    await api(`/api/applications/${appId}`, { method: 'DELETE' });
    await refreshApplications();
    toast('已删除投递记录');
  } catch (e) { toast('删除失败：' + e.message, true); }
}

function renderJdSource() {
  const box = $('#jdSource');
  if (!box) return;
  const job = state.currentJob;
  if (!job) { box.hidden = true; return; }
  box.hidden = false;
  const link = $('#jdCompanyLink');
  link.textContent = job.company || '未标注企业';
  const href = job.event_url || job.job_url || '';
  const isOff = job.kind === '非校内';
  const isCampus = job.kind === '校内';
  if (href) {
    link.href = href;
    link.classList.remove('no-link');
    link.title = isCampus ? '打开岗位原页' : isOff ? '打开公告原文' : '打开宣讲会入口';
  } else {
    link.removeAttribute('href');
    link.classList.add('no-link');
    link.title = isCampus ? '这条岗位没有原页链接' : isOff ? '这条岗位没有原文链接' : '这条岗位没有宣讲会链接';
  }
  $('#jdSourceTitle').textContent = job.title || '';
  const btn = $('#btnSaveApplication');
  const rec = applicationOfJob(job);
  const saved = !!rec;
  const status = rec ? (rec.status || '已投递') : '';
  btn.disabled = saved;
  btn.textContent = saved ? (status === '意向' ? '★' : '✓') : '＋';
  btn.title = saved ? (status === '意向' ? '已加入意向' : `已在投递库：${status}`) : '保存到投递库';
}

/* ---------------- JD 分析 ---------------- */

function refreshAnalyzeButton() {
  const btn = $('#btnAnalyze');
  btn.disabled = !state.rid || state.analyzing;
  btn.textContent = state.analyzing ? '分析中…' : '分析匹配度';
}

async function analyze() {
  if (!state.rid || state.analyzing) return;
  const rid = state.rid;
  const jd = $('#jdInput').value.trim();
  if (!jd) { toast('先粘贴岗位 JD', true); $('#jdInput').focus(); return; }
  const seq = ++state.analysisSeq;
  state.analyzing = true;
  state.analysis = null;
  state.analysisError = '';
  refreshAnalyzeButton();
  updateOverview();
  $('#analysisBox').innerHTML = '<div class="async-state" role="status">正在按 JD 分析匹配度与缺口…</div>';
  try {
    await saveNow();
    if (seq !== state.analysisSeq || rid !== state.rid) return;
    const result = await api('/api/analyze', { method: 'POST', body: { resume_id: rid, jd } });
    if (seq !== state.analysisSeq || rid !== state.rid) return;
    state.analysis = result;
    $('#analysisBox').innerHTML = analysisHTML(result);
    updateOverview();
    if (state.analysis.mode === 'rule' && state.mode === 'llm') {
      toast('模型调用失败，已回落到规则分析');
    }
  } catch (e) {
    if (seq !== state.analysisSeq || rid !== state.rid) return;
    state.analysisError = '分析失败：' + apiErrorText(e);
    $('#analysisBox').innerHTML = `<div class="notice notice-err" role="alert">${esc(state.analysisError)}</div>`;
    toast(state.analysisError, true);
  } finally {
    if (seq === state.analysisSeq && rid === state.rid) {
      state.analyzing = false;
      refreshAnalyzeButton();
    }
  }
}

function analysisHTML(a) {
  const score = Math.max(0, Math.min(100, a.score || 0));
  const blocked = a.verdict && a.verdict.key === 'blocked';
  const r = 30, c = 2 * Math.PI * r;
  const dash = c * (blocked ? 0 : score / 100);
  const musts = (a.must_have || []).map((m) => `
    <span class="chip ${m.hit ? 'hit' : 'miss'}" title="${esc((m.where || []).join(' / '))}">
      ${m.hit ? '✓' : '✕'} ${esc(m.term)}${m.where && m.where.length ? `<span class="w">${esc(m.where[0])}</span>` : ''}
    </span>`).join('');
  const missing = (a.missing || []).map((t) => `<span class="chip miss">${esc(t)}</span>`).join('');
  const risks = (a.risks || []).map((t) => `<li>${esc(t)}</li>`).join('');
  const verdict = a.verdict && a.verdict.label
    ? `<span class="verdict v-${esc(a.verdict.key || 'good')}">${esc(a.verdict.label)}</span>` : '';
  const gates = (a.gates || []).length
    ? `<div class="kv-label">硬门槛</div><ul class="gate-list">${a.gates.map((g) => `
        <li class="gate-item g-${esc(g.status)}">
          <span class="g-ico">${g.status === 'pass' ? '✓' : g.status === 'fail' ? '✕' : '?'}</span>
          <span class="g-name">${esc(g.name)}</span>
          <span class="g-req">${esc(g.requirement || '')}</span>
          <span class="g-note">${esc(g.note || '')}</span>
        </li>`).join('')}</ul>` : '';
  const dims = (a.dimensions || []).length
    ? `<div class="kv-label">评分维度</div><div class="dims">${a.dimensions.map((d) => `
        <div class="dim-row">
          <span class="d-label">${esc(d.label)}</span>
          <span class="d-bar"><i style="width:${Math.max(0, Math.min(100, d.score || 0))}%"></i></span>
          <span class="d-score">${d.score}</span>
          <span class="d-note">${esc(d.note || '')}</span>
        </div>`).join('')}</div>` : '';
  const modeNote = a.mode === 'rule'
    ? `<div class="notice">当前是规则模式：按词表和数字/动词规则算的，能定位缺口，但不理解语义。填了模型 key 后同一份 JD 会给出更细的判断。</div>`
    : '';

  return `
  <div class="score-wrap">
    <div class="score-ring">
      <svg viewBox="0 0 74 74">
        <circle class="ring-track" cx="37" cy="37" r="${r}" fill="none" stroke-width="6"></circle>
        <circle class="ring-fill" cx="37" cy="37" r="${r}" fill="none" stroke-width="6"
          stroke-dasharray="${dash} ${c}" stroke-linecap="round" transform="rotate(-90 37 37)"></circle>
      </svg>
      <div class="score-num${blocked ? ' blocked' : ''}">${blocked ? '—' : score}<small>${blocked ? '门槛' : 'MATCH'}</small></div>
    </div>
    <div class="score-text">${verdict}${esc(a.summary || '')}</div>
  </div>
  ${gates}
  ${dims}
  ${musts ? `<div class="kv-label">硬性要求命中</div><div class="chips">${musts}</div>` : ''}
  ${missing ? `<div class="kv-label">简历里没有证据</div><div class="chips">${missing}</div>` : ''}
  ${risks ? `<div class="kv-label">风险</div><ul class="list">${risks}</ul>` : ''}
  ${modeNote}`;
}

/* ---------------- 改写建议 ---------------- */

function refreshRewriteButton() {
  const btn = $('#btnRewrite');
  btn.disabled = !state.rid || !state.sel || state.rewriting;
  btn.textContent = state.rewriting ? '生成中…' : '生成改写建议';
}

async function rewrite() {
  if (!state.sel || !state.rid || state.rewriting) return;
  const rid = state.rid;
  const sel = { ...state.sel };
  const jd = $('#jdInput').value.trim();
  const seq = ++state.rewriteSeq;
  state.rewriting = true;
  refreshRewriteButton();
  $('#rewriteHint').hidden = true;
  $('#rewriteBox').innerHTML = '<div class="async-state" role="status">正在生成可核对的改写建议…</div>';
  try {
    await saveNow();
    if (seq !== state.rewriteSeq || rid !== state.rid) return;
    const res = await api('/api/rewrite', {
      method: 'POST',
      body: {
        resume_id: rid,
        jd,
        section_id: sel.sid,
        entry_index: sel.ei,
        bullet_index: sel.bi,
      },
    });
    if (seq !== state.rewriteSeq || rid !== state.rid) return;
    $('#rewriteBox').innerHTML = res.suggestions && res.suggestions.length
      ? res.suggestions.map(rwCard).join('')
      : '<div class="notice">这条暂时没有可用建议。可能是这条已经带了数字，也可能是模型判断不需要改。</div>';
    if (res.error) toast(res.error, true);
  } catch (e) {
    if (seq !== state.rewriteSeq || rid !== state.rid) return;
    $('#rewriteBox').innerHTML = `<div class="notice notice-err" role="alert">生成失败：${esc(apiErrorText(e))}</div>`;
    toast('生成失败：' + apiErrorText(e), true);
  } finally {
    if (seq === state.rewriteSeq && rid === state.rid) {
      state.rewriting = false;
      refreshRewriteButton();
    }
  }
}

function rwCard(s) {
  const kindLabel = { rewrite: '改写', add_evidence: '需要证据', keyword: '关键词缺口' }[s.kind] || s.kind;
  return `
  <div class="rewrite-card" data-si="${s.id}">
    <div class="kind">${esc(kindLabel)}</div>
    ${s.original ? `<div class="orig">${esc(s.original)}</div>` : ''}
    ${s.proposed ? `<div class="new">${esc(s.proposed)}</div>` : `<div class="new" style="color:var(--muted)">（这一条需要你先补材料，系统不替你编）</div>`}
    <div class="why">${esc(s.reason || '')}</div>
    ${s.risk ? `<div class="risk">风险：${esc(s.risk)}</div>` : ''}
    <div class="do">
      <button class="btn tiny primary" data-apply="${esc(s.id)}" ${s.proposed ? '' : 'disabled'}>采纳</button>
      <button class="btn tiny ghost" data-drop="${esc(s.id)}">忽略</button>
    </div>
  </div>`;
}

document.addEventListener('click', async (e) => {
  const applyBtn = e.target.closest('[data-apply]');
  if (applyBtn) {
    if (!state.sel) return;
    const card = applyBtn.closest('.rewrite-card');
    const proposed = card.querySelector('.new').textContent;
    const sec = findSection(state.sel.sid);
    if (!sec) return;
    sec.entries[state.sel.ei].bullets[state.sel.bi] = proposed;
    render();
    selectBullet(state.sel.sid, state.sel.ei, state.sel.bi);
    await scheduleSave();
    toast('已替换为建议版本');
  }
  const dropBtn = e.target.closest('[data-drop]');
  if (dropBtn) {
    dropBtn.closest('.rewrite-card').remove();
  }
});

/* ---------------- AI 定制 ---------------- */

const TAILOR_FIELD_LABEL = { bullet: '要点', header: '条目标题', meta: '时间/机构', text: '整段' };

function tailorApplicable(edit) {
  return !!(edit && edit.proposed && !edit.needs_proof);
}

function tailorClip(text, max = 280) {
  const value = String(text || '');
  return value.length > max ? value.slice(0, max) + '…' : value;
}

function refreshTailorButton() {
  const btn = $('#btnTailor');
  if (!btn) return;
  const jd = $('#jdInput') ? $('#jdInput').value.trim() : '';
  btn.disabled = !state.rid || !jd || state.tailoring;
  btn.textContent = state.tailoring ? '生成中…' : '生成定制方案';
}

async function startTailor() {
  if (!state.rid) { toast('先打开一份简历', true); return; }
  if (state.tailoring) return;
  if (state.mode !== 'llm') {
    toast('先配置模型 API，再生成定制方案', true);
    await openApiSettings();
    return;
  }
  const jd = $('#jdInput').value.trim();
  if (!jd) {
    toast('先在“职位对齐”里粘贴 JD', true);
    switchPanelTab('jd');
    $('#jdInput').focus();
    return;
  }
  const rid = state.rid;
  const seq = ++state.tailorSeq;
  state.tailoring = true;
  state.tailorAfter = null;
  state.tailorError = '';
  $('#tailorPill').textContent = '生成中';
  $('#tailorBox').innerHTML = '<div class="tailor-empty">模型正在读 JD 和简历。深度思考模型可能要几十秒，请不要关闭页面。</div>';
  refreshTailorButton();
  try {
    await saveNow();
    if (state.dirty) throw new Error('简历还没保存成功，先处理保存冲突再生成');
    const res = await api('/api/tailor', {
      method: 'POST',
      body: { resume_id: rid, jd, max_edits: 12 },
    });
    if (seq !== state.tailorSeq || rid !== state.rid) return;
    state.tailor = res;
    state.tailorJd = jd;
    state.tailorSelected = new Set((res.edits || []).filter(tailorApplicable).map((x) => x.id));
    renderTailor();
    if (!res.edits || !res.edits.length) toast('模型没有给出可直接应用的改写，先看下面的缺口');
  } catch (e) {
    if (seq === state.tailorSeq && rid === state.rid) {
      state.tailor = null;
      state.tailorSelected = new Set();
      state.tailorError = apiErrorText(e);
      renderTailor();
      toast('生成定制方案失败：' + apiErrorText(e), true);
    }
  } finally {
    if (seq === state.tailorSeq) {
      state.tailoring = false;
      refreshTailorButton();
      renderTailor();
    }
  }
}

function renderTailor() {
  const box = $('#tailorBox');
  const pill = $('#tailorPill');
  if (!box || !pill) return;
  if (state.tailoring) {
    pill.textContent = '生成中';
    box.innerHTML = '<div class="tailor-empty">模型正在读 JD 和简历。深度思考模型可能要几十秒，请不要关闭页面。</div>';
    return;
  }
  if (!state.tailor) {
    if (state.tailorAfter) {
      pill.textContent = '已应用';
      box.innerHTML = `<div class="tailor-summary">已应用 ${state.tailorAfter.count} 处修改，并生成版本快照「${esc(state.tailorAfter.label)}」。<br>
        如果改坏了，打开左侧“版本”列表恢复这一份；也可以重新生成方案。</div>`;
      return;
    }
    pill.textContent = state.tailorError ? '生成失败' : '待生成';
    const error = state.tailorError
      ? `<div class="tailor-empty">生成失败：${esc(state.tailorError)}</div>` : '';
    const empty = state.mode === 'llm'
      ? '粘贴 JD 后点上方按钮，模型会给出逐条改写建议。'
      : '还没有配置模型 API。点下方按钮填写接口地址、Key 和模型；Key 只存在本机。';
    box.innerHTML = `${error}<div class="tailor-empty">${empty}</div>`
      + (state.mode === 'llm' ? '' : '<button class="btn btn-soft btn-block" id="tailorConfigBtn" type="button">配置模型 API</button>');
    return;
  }

  const t = state.tailor;
  const edits = t.edits || [];
  const applicable = edits.filter(tailorApplicable);
  pill.textContent = `${edits.length} 条建议`;
  const coverage = (t.keyword_coverage || []).length
    ? `<div class="tailor-coverage">${t.keyword_coverage.map((x) => `
        <span class="chip ${x.hit ? 'hit' : 'miss'}" title="${esc(x.where || '')}">${x.hit ? '✓' : '✕'} ${esc(x.term)}</span>`).join('')}</div>`
    : '';
  const gaps = (t.gaps || []).length
    ? `<div class="kv-label">JD 有要求、简历没证据</div><ul class="tailor-gaps">${t.gaps.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>`
    : '';
  const cards = edits.length ? edits.map((e) => {
    const on = state.tailorSelected.has(e.id);
    const applicableEdit = tailorApplicable(e);
    const fieldLabel = TAILOR_FIELD_LABEL[e.field] || e.field;
    return `
    <div class="tailor-card ${on ? 'is-on' : ''} ${e.needs_proof ? 'is-proof' : ''}" data-tailor-card="${esc(e.id)}">
      <div class="tc-head">
        <input class="tc-check" type="checkbox" data-tailor-pick="${esc(e.id)}" ${on ? 'checked' : ''} ${applicableEdit ? '' : 'disabled'} aria-label="选择这条修改">
        <div class="tc-title"><b>${esc(e.section_title || '未命名章节')}</b>${e.entry_header ? ` · ${esc(e.entry_header)}` : ''}</div>
        <span class="tc-field">${esc(fieldLabel)}</span>
      </div>
      ${e.original ? `<div class="tc-orig" title="${esc(e.original)}">${esc(tailorClip(e.original))}</div>` : ''}
      ${e.needs_proof
        ? `<div class="tc-proof">需补材料：${esc(e.reason || '这条需要你先补事实，系统不替你编')}</div>`
        : `<div class="tc-new">${esc(tailorClip(e.proposed, 360))}</div>`}
      ${e.reason && !e.needs_proof ? `<div class="tc-why">${esc(e.reason)}</div>` : ''}
      ${e.evidence ? `<div class="tc-evidence">依据：${esc(tailorClip(e.evidence, 220))}</div>` : ''}
      ${e.risk ? `<div class="tc-risk">风险：${esc(e.risk)}</div>` : ''}
    </div>`;
  }).join('') : `<div class="tailor-empty">模型没有给出可直接应用的改写。先看下面的缺口，补好事实后再生成。</div>`;

  box.innerHTML = `
    <div class="tailor-summary">${esc(t.summary || '')}</div>
    ${coverage}
    ${gaps}
    ${edits.length ? `<div class="tailor-bar">
      <label class="tailor-select"><input type="checkbox" id="tailorAll"> 全选可应用条目</label>
      <span class="tailor-count" id="tailorCount"></span>
    </div>` : ''}
    ${cards}
    ${edits.length ? `<div class="tailor-actions">
      <button class="btn btn-primary" id="btnTailorApply" type="button">应用选中修改</button>
    </div>
    <p class="fineprint">应用前会自动存一份“AI定制前”版本快照；应用后可在左侧“版本”里恢复。</p>` : ''}
    ${t.rejected ? `<div class="tailor-rejected">有 ${t.rejected} 条模型建议因原文对不上或字段不合法被丢弃，没有写入。</div>` : ''}
  `;
  updateTailorBar();
}

function updateTailorBar() {
  const t = state.tailor;
  const all = $('#tailorAll');
  const count = $('#tailorCount');
  const apply = $('#btnTailorApply');
  if (!t) {
    if (all) all.checked = false;
    if (count) count.textContent = '';
    if (apply) apply.disabled = true;
    return;
  }
  const applicable = (t.edits || []).filter(tailorApplicable);
  const selected = applicable.filter((e) => state.tailorSelected.has(e.id)).length;
  if (all) {
    all.checked = applicable.length > 0 && selected === applicable.length;
    all.indeterminate = selected > 0 && selected < applicable.length;
    all.disabled = applicable.length === 0;
  }
  if (count) count.textContent = `已选 ${selected}/${applicable.length} 条`;
  if (apply) {
    apply.disabled = selected === 0 || state.applyingTailor;
    apply.textContent = state.applyingTailor ? '应用中…' : `应用选中修改${selected ? `（${selected}）` : ''}`;
  }
}

function onTailorCheck(e) {
  const pick = e.target.closest('[data-tailor-pick]');
  if (pick) {
    const id = pick.dataset.tailorPick;
    if (pick.checked) state.tailorSelected.add(id); else state.tailorSelected.delete(id);
    const card = pick.closest('.tailor-card');
    if (card) card.classList.toggle('is-on', pick.checked);
    updateTailorBar();
    return;
  }
  if (e.target.id === 'tailorAll' && state.tailor) {
    const applicable = (state.tailor.edits || []).filter(tailorApplicable);
    state.tailorSelected = e.target.checked ? new Set(applicable.map((x) => x.id)) : new Set();
    renderTailor();
  }
}

function onTailorClick(e) {
  if (e.target.closest('#btnTailorApply')) applyTailor();
  if (e.target.closest('#tailorConfigBtn')) openApiSettings();
}

async function applyTailor() {
  if (!state.tailor || !state.rid || state.applyingTailor) return;
  const edits = (state.tailor.edits || []).filter((e) => state.tailorSelected.has(e.id) && tailorApplicable(e));
  if (!edits.length) { toast('先勾选要应用的修改', true); return; }
  if (!confirm(`应用 ${edits.length} 处修改？\n\n会先自动保存当前简历，并生成一份“AI定制前”版本快照，应用后可在版本列表恢复。`)) return;
  state.applyingTailor = true;
  updateTailorBar();
  try {
    await saveNow();
    if (state.dirty) throw new Error('简历还有未保存的修改，先处理保存冲突再应用');
    const res = await api('/api/tailor/apply', {
      method: 'POST',
      body: {
        resume_id: state.rid,
        revision: state.resume.revision,
        edits: edits.map((e) => ({
          section_id: e.section_id,
          entry_index: e.entry_index,
          field: e.field,
          bullet_index: e.bullet_index,
          original: e.original,
          proposed: e.proposed,
        })),
      },
    });
    state.resume = res.resume;
    state.dirty = false;
    state.tailorSeq += 1;
    state.tailor = null;
    state.tailorSelected = new Set();
    state.tailorAfter = { count: res.applied, label: res.snapshot_label };
    state.tailorError = '';
    render();
    renderTailor();
    refreshVersions();
    saveStatus('已保存', 'ok');
    toast(`已应用 ${res.applied} 处修改，并生成版本快照`);
  } catch (e) {
    const msg = apiErrorText(e);
    if (e.status === 409) {
      state.tailor = null;
      state.tailorSelected = new Set();
      state.tailorError = msg;
      renderTailor();
    }
    toast('应用失败：' + msg, true);
  } finally {
    state.applyingTailor = false;
    updateTailorBar();
  }
}

/* ---------------- 简历修改专家 ---------------- */

const EXPERT_SEVERITY = { high: '高', medium: '中', low: '低' };

function refreshExpertButton() {
  const btn = $('#btnExpert');
  if (!btn) return;
  btn.disabled = !state.rid || state.expertLoading;
  btn.textContent = state.expertLoading ? '诊断中…' : '开始专家诊断';
}

async function startExpert() {
  if (!state.rid) { toast('先打开一份简历', true); return; }
  if (state.expertLoading) return;
  if (state.mode !== 'llm') {
    toast('先配置模型 API，再做专家诊断', true);
    await openApiSettings();
    return;
  }
  const rid = state.rid;
  const jd = $('#jdInput') ? $('#jdInput').value.trim() : '';
  const seq = ++state.expertSeq;
  state.expertLoading = true;
  state.expertAfter = null;
  state.expertError = '';
  $('#expertPill').textContent = '诊断中';
  $('#expertBox').innerHTML = '<div class="tailor-empty">专家正在通读整份简历。深度思考模型可能要几十秒，请不要关闭页面。</div>';
  refreshExpertButton();
  try {
    await saveNow();
    if (state.dirty) throw new Error('简历还没保存成功，先处理保存冲突再诊断');
    const res = await api('/api/expert', {
      method: 'POST',
      body: { resume_id: rid, jd, max_edits: 12 },
    });
    if (seq !== state.expertSeq || rid !== state.rid) return;
    state.expert = res;
    state.expertSelected = new Set((res.edits || []).filter(tailorApplicable).map((x) => x.id));
    renderExpert();
    if (!res.edits || !res.edits.length) toast('没有可直接替换的句子，先看下面的问题清单');
  } catch (e) {
    if (seq === state.expertSeq && rid === state.rid) {
      state.expert = null;
      state.expertSelected = new Set();
      state.expertError = apiErrorText(e);
      renderExpert();
      toast('专家诊断失败：' + apiErrorText(e), true);
    }
  } finally {
    if (seq === state.expertSeq) {
      state.expertLoading = false;
      refreshExpertButton();
      renderExpert();
    }
  }
}

function renderExpert() {
  const box = $('#expertBox');
  const pill = $('#expertPill');
  if (!box || !pill) return;
  if (state.expertLoading) {
    pill.textContent = '诊断中';
    box.innerHTML = '<div class="tailor-empty">专家正在通读整份简历。深度思考模型可能要几十秒，请不要关闭页面。</div>';
    return;
  }
  if (!state.expert) {
    if (state.expertAfter) {
      pill.textContent = '已应用';
      box.innerHTML = `<div class="tailor-summary">已应用 ${state.expertAfter.count} 处专家修改，并生成版本快照「${esc(state.expertAfter.label)}」。<br>
        如果改坏了，打开左侧“版本”列表恢复这一份；也可以重新诊断。</div>`;
      return;
    }
    pill.textContent = state.expertError ? '诊断失败' : '待诊断';
    const error = state.expertError
      ? `<div class="tailor-empty">诊断失败：${esc(state.expertError)}</div>` : '';
    const empty = state.mode === 'llm'
      ? '点上方按钮，专家会先给整份简历打分，再列出问题和可直接替换的句子。'
      : '还没有配置模型 API。点下方按钮填写接口地址、Key 和模型；Key 只存在本机。';
    box.innerHTML = `${error}<div class="tailor-empty">${empty}</div>`
      + (state.mode === 'llm' ? '' : '<button class="btn btn-soft btn-block" id="expertConfigBtn" type="button">配置模型 API</button>');
    return;
  }

  const t = state.expert;
  const edits = t.edits || [];
  const applicable = edits.filter(tailorApplicable);
  const score = t.score == null ? '—' : t.score;
  const band = t.score == null ? 'mid' : (t.score >= 80 ? 'high' : (t.score >= 60 ? 'mid' : 'low'));
  pill.textContent = edits.length ? `${edits.length} 条替换` : '诊断完成';

  const dims = (t.dimensions || []).length
    ? `<div class="kv-label">五维评分</div>
      <div class="expert-dims">${t.dimensions.map((d) => `
        <div class="ex-dim">
          <div class="ex-dim-head"><span>${esc(d.name)}</span><b>${d.score == null ? '—' : d.score}</b></div>
          <div class="ex-dim-bar"><i style="width:${Math.max(0, Math.min(100, d.score || 0))}%"></i></div>
          ${d.comment ? `<p>${esc(d.comment)}</p>` : ''}
        </div>`).join('')}</div>`
    : '';

  const issues = (t.issues || []).length
    ? `<div class="kv-label">优先修这些问题</div>
      <ul class="expert-issues">${t.issues.map((x) => `
        <li class="expert-issue sev-${esc(x.severity || 'medium')}">
          <span class="ex-sev">${esc(EXPERT_SEVERITY[x.severity] || '中')}</span>
          <div><b>${esc(x.title)}</b>${x.where ? `<em>${esc(x.where)}</em>` : ''}<p>${esc(x.detail)}</p></div>
        </li>`).join('')}</ul>`
    : '';

  const gaps = (t.gaps || []).length
    ? `<div class="kv-label">缺证据、不要硬编</div><ul class="tailor-gaps">${t.gaps.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>`
    : '';

  const cards = edits.length ? edits.map((e) => {
    const on = state.expertSelected.has(e.id);
    const applicableEdit = tailorApplicable(e);
    const fieldLabel = TAILOR_FIELD_LABEL[e.field] || e.field;
    return `
    <div class="tailor-card ${on ? 'is-on' : ''} ${e.needs_proof ? 'is-proof' : ''}" data-expert-card="${esc(e.id)}">
      <div class="tc-head">
        <input class="tc-check" type="checkbox" data-expert-pick="${esc(e.id)}" ${on ? 'checked' : ''} ${applicableEdit ? '' : 'disabled'} aria-label="选择这条替换">
        <div class="tc-title"><b>${esc(e.section_title || '未命名章节')}</b>${e.entry_header ? ` · ${esc(e.entry_header)}` : ''}</div>
        <span class="tc-field">${esc(fieldLabel)}</span>
      </div>
      ${e.original ? `<div class="tc-orig" title="${esc(e.original)}"><span class="tc-kicker">原文</span>${esc(tailorClip(e.original))}</div>` : ''}
      ${e.needs_proof
        ? `<div class="tc-proof">需补材料：${esc(e.reason || '这条需要你先补事实，系统不替你编')}</div>`
        : `<div class="tc-new"><span class="tc-kicker">替换为</span>${esc(tailorClip(e.proposed, 360))}</div>`}
      ${e.reason && !e.needs_proof ? `<div class="tc-why">${esc(e.reason)}</div>` : ''}
      ${e.evidence ? `<div class="tc-evidence">依据：${esc(tailorClip(e.evidence, 220))}</div>` : ''}
      ${e.risk ? `<div class="tc-risk">风险：${esc(e.risk)}</div>` : ''}
    </div>`;
  }).join('') : `<div class="tailor-empty">这次没有可直接替换的句子。先按上面的问题清单补事实，再诊断一次。</div>`;

  box.innerHTML = `
    <div class="expert-hero">
      <div class="expert-score ${band}"><b>${score}</b><span>/100</span><em>初筛评分</em></div>
      <div class="expert-hero-copy">
        <div class="expert-verdict">${esc(t.verdict || '')}</div>
        <div class="tailor-summary">${esc(t.summary || '')}</div>
      </div>
    </div>
    ${dims}
    ${issues}
    ${gaps}
    ${edits.length ? `<div class="tailor-bar">
      <label class="tailor-select"><input type="checkbox" id="expertAll"> 全选可替换条目</label>
      <span class="tailor-count" id="expertCount"></span>
    </div>` : ''}
    ${cards}
    ${edits.length ? `<div class="tailor-actions">
      <button class="btn btn-primary" id="btnExpertApply" type="button">应用选中替换</button>
    </div>
    <p class="fineprint">应用前会自动存一份“简历专家修改前”版本快照；应用后可在左侧“版本”里恢复。</p>` : ''}
    ${t.rejected ? `<div class="tailor-rejected">有 ${t.rejected} 条专家建议因原文对不上或字段不合法被丢弃，没有写入。</div>` : ''}
  `;
  updateExpertBar();
}

function updateExpertBar() {
  const t = state.expert;
  const all = $('#expertAll');
  const count = $('#expertCount');
  const apply = $('#btnExpertApply');
  if (!t) {
    if (all) all.checked = false;
    if (count) count.textContent = '';
    if (apply) apply.disabled = true;
    return;
  }
  const applicable = (t.edits || []).filter(tailorApplicable);
  const selected = applicable.filter((e) => state.expertSelected.has(e.id)).length;
  if (all) {
    all.checked = applicable.length > 0 && selected === applicable.length;
    all.indeterminate = selected > 0 && selected < applicable.length;
    all.disabled = applicable.length === 0;
  }
  if (count) count.textContent = `已选 ${selected}/${applicable.length} 条`;
  if (apply) {
    apply.disabled = selected === 0 || state.applyingExpert;
    apply.textContent = state.applyingExpert ? '应用中…' : `应用选中替换${selected ? `（${selected}）` : ''}`;
  }
}

function onExpertCheck(e) {
  const pick = e.target.closest('[data-expert-pick]');
  if (pick) {
    const id = pick.dataset.expertPick;
    if (pick.checked) state.expertSelected.add(id); else state.expertSelected.delete(id);
    const card = pick.closest('.tailor-card');
    if (card) card.classList.toggle('is-on', pick.checked);
    updateExpertBar();
    return;
  }
  if (e.target.id === 'expertAll' && state.expert) {
    const applicable = (state.expert.edits || []).filter(tailorApplicable);
    state.expertSelected = e.target.checked ? new Set(applicable.map((x) => x.id)) : new Set();
    renderExpert();
  }
}

function onExpertClick(e) {
  if (e.target.closest('#btnExpertApply')) applyExpert();
  if (e.target.closest('#expertConfigBtn')) openApiSettings();
}

async function applyExpert() {
  if (!state.expert || !state.rid || state.applyingExpert) return;
  const edits = (state.expert.edits || []).filter((e) => state.expertSelected.has(e.id) && tailorApplicable(e));
  if (!edits.length) { toast('先勾选要应用的替换', true); return; }
  if (!confirm(`应用 ${edits.length} 处专家替换？\n\n会先自动保存当前简历，并生成一份“简历专家修改前”版本快照，应用后可在版本列表恢复。`)) return;
  const rid = state.rid;
  const seq = state.expertSeq;
  state.applyingExpert = true;
  updateExpertBar();
  try {
    await saveNow();
    if (state.dirty) throw new Error('简历还有未保存的修改，先处理保存冲突再应用');
    const res = await api('/api/expert/apply', {
      method: 'POST',
      body: {
        resume_id: rid,
        revision: state.resume.revision,
        edits: edits.map((e) => ({
          section_id: e.section_id,
          entry_index: e.entry_index,
          field: e.field,
          bullet_index: e.bullet_index,
          original: e.original,
          proposed: e.proposed,
        })),
      },
    });
    if (seq !== state.expertSeq || rid !== state.rid) return;
    state.resume = res.resume;
    state.dirty = false;
    state.expertSeq += 1;
    state.expert = null;
    state.expertSelected = new Set();
    state.expertAfter = { count: res.applied, label: res.snapshot_label };
    state.expertError = '';
    render();
    renderExpert();
    refreshVersions();
    saveStatus('已保存', 'ok');
    toast(`已应用 ${res.applied} 处专家修改，并生成版本快照`);
  } catch (e) {
    if (seq !== state.expertSeq || rid !== state.rid) return;
    const msg = apiErrorText(e);
    if (e.status === 409) {
      state.expert = null;
      state.expertSelected = new Set();
      state.expertError = msg;
      renderExpert();
    }
    toast('应用失败：' + msg, true);
  } finally {
    if (seq === state.expertSeq && rid === state.rid) {
      state.applyingExpert = false;
      updateExpertBar();
    }
  }
}

/* ---------------- 塔塔同步 ---------------- */

function setTataStatus(text, kind = '') {
  const el = $('#tataStatus');
  el.textContent = text;
  el.className = 'tata-status' + (kind ? ` ${kind}` : '');
}

function updateTataBridgeState() {
  const el = $('#tataBridgeState');
  el.textContent = tataBridgeReady ? '桥接已连接' : '未检测到扩展';
  el.classList.toggle('on', tataBridgeReady);
}

// 唤醒桥接扩展去领队列里的任务。扩展的兜底轮询受 MV3 限制最快 30 秒，
// 任务在等的时候由工作台页面补唤醒，扩展接到就能立刻处理。
function kickTataBridge() {
  window.postMessage({ source: TATA_SOURCE, type: 'tata-sync-queued' }, '*');
}

function renderTataWarnings(warnings) {
  const box = $('#tataWarn');
  if (!warnings || !warnings.length) {
    box.hidden = true;
    box.innerHTML = '';
    return;
  }
  box.hidden = false;
  box.innerHTML = `<b>同步前先看这几条</b><ul>${warnings.map((w) => `<li>${esc(w)}</li>`).join('')}</ul>`;
}

async function openTata() {
  if (!state.rid) return;
  const btn = $('#btnTata');
  btn.disabled = true;
  btn.textContent = '准备中…';
  try {
    await saveNow();
    const preview = await api(`/api/tata/preview?resume_id=${encodeURIComponent(state.rid)}`);
    $('#tataName').textContent = preview.resume_name || '—';
    $('#tataBasic').innerHTML =
      `基础字段 <b>${preview.basic_count}</b> 项<br>` +
      `模块 <b>${preview.modules.length}</b> 个 · 字段 <b>${preview.total_fields}</b> 项`;
    $('#tataModules').innerHTML = preview.modules.length
      ? preview.modules.map((m) => `<div class="tata-mod"><span>${esc(m.name)}</span><b>${m.count}</b></div>`).join('')
      : '<div class="hint">没有可同步的结构化模块。先去补教育、项目、实习这些条目。</div>';
    renderTataWarnings(preview.warnings);
    $('#tataSyncBtn').disabled = preview.total_fields === 0;
    $('#tataSyncBtn').textContent = '写入塔塔';
    $('#tataRetryBtn').hidden = true;
    setTataStatus(preview.total_fields ? '尚未写入。点「写入塔塔」开始。' : '这份简历没有可写入的内容。');
    $('#modalTata').hidden = false;
    updateTataBridgeState();
    window.postMessage({ source: TATA_SOURCE, type: 'tata-link-ping' }, '*');

    const jobs = (await api('/api/tata/jobs')).jobs || [];
    const active = jobs.find((j) => j.resume_id === state.rid && ['pending', 'claimed'].includes(j.status));
    if (active) {
      state.tataJob = active;
      setTataStatus(active.status === 'claimed' ? '塔塔页面正在写入…' : '已排队，等待塔塔页面处理…');
      pollTataJob(active.id);
    } else {
      const latest = jobs.find((j) => j.resume_id === state.rid);
      if (latest?.status === 'done') {
        state.tataJob = latest;
        setTataStatus(`上次同步：${latest.message || '已写入塔塔'}`, 'ok');
        $('#tataSyncBtn').textContent = '再次写入';
      } else if (latest?.status === 'error') {
        state.tataJob = latest;
        setTataStatus(`上次失败：${latest.message || '未知原因'}`, 'err');
        $('#tataSyncBtn').textContent = '重新写入';
        $('#tataRetryBtn').hidden = false;
      }
    }
  } catch (e) {
    toast('读取塔塔预览失败：' + e.message, true);
  } finally {
    btn.disabled = !state.resume;
    btn.textContent = '同步塔塔';
  }
}

async function syncTata() {
  if (!state.rid) return;
  const btn = $('#tataSyncBtn');
  btn.disabled = true;
  btn.textContent = '写入中…';
  $('#tataRetryBtn').hidden = true;
  setTataStatus('正在保存并排队…');
  try {
    await saveNow();
    const r = await api('/api/tata/sync', { method: 'POST', body: { resume_id: state.rid } });
    state.tataJob = r.job;
    if (r.reused) {
      setTataStatus('已经有一条排队任务，等塔塔页面处理…');
    } else if (tataBridgeReady) {
      setTataStatus('已交给桥接扩展，正在写入塔塔…');
    } else {
      setTataStatus('已排队。打开塔塔网申页面并保持登录，装好桥接扩展后会自动写入。');
    }
    kickTataBridge();
    pollTataJob(r.job.id);
  } catch (e) {
    setTataStatus(e.message, 'err');
    btn.disabled = false;
    btn.textContent = '写入塔塔';
  }
}

const TATA_POLL_FAST = 300;      // 任务还在队列/写入中：0.3 秒看一次结果
const TATA_POLL_SLOW = 1500;     // 超过 FAST_WINDOW 还没结束，退到 1.5 秒，少打点本地请求
const TATA_POLL_FAST_WINDOW = 10000;
const TATA_POLL_GIVE_UP = 120000;
const TATA_KICK_EVERY = 2500;    // 每 2.5 秒补一次唤醒，顶替 30 秒的 alarm 兜底
const TATA_KICK_WINDOW = 60000;

function stopTataTimers() {
  clearTimeout(state.tataTimer);
  clearInterval(state.tataKick);
  state.tataTimer = null;
  state.tataKick = null;
}

function pollTataJob(jobId) {
  stopTataTimers();
  const started = Date.now();

  state.tataKick = setInterval(() => {
    if (Date.now() - started > TATA_KICK_WINDOW) {
      clearInterval(state.tataKick);
      state.tataKick = null;
      return;
    }
    kickTataBridge();
  }, TATA_KICK_EVERY);

  const tick = async () => {
    const elapsed = Date.now() - started;
    try {
      const job = await api(`/api/tata/jobs/${encodeURIComponent(jobId)}`);
      state.tataJob = job;
      if (job.status === 'done') {
        stopTataTimers();
        setTataStatus(job.message || '已写入塔塔', 'ok');
        toast('塔塔同步完成');
        $('#tataSyncBtn').disabled = false;
        $('#tataSyncBtn').textContent = '再次写入';
        $('#tataRetryBtn').hidden = true;
        return;
      }
      if (job.status === 'error') {
        stopTataTimers();
        setTataStatus(job.message || '写入失败', 'err');
        toast('塔塔同步失败：' + (job.message || '未知原因'), true);
        $('#tataSyncBtn').disabled = false;
        $('#tataSyncBtn').textContent = '重新写入';
        $('#tataRetryBtn').hidden = false;
        return;
      }
      if (elapsed > TATA_POLL_GIVE_UP) {
        stopTataTimers();
        setTataStatus('任务还在队列里。确认塔塔页面已打开并登录，桥接扩展会自动处理。');
        $('#tataSyncBtn').disabled = false;
        $('#tataSyncBtn').textContent = '继续等待';
        return;
      }
      setTataStatus(job.status === 'claimed' ? '塔塔页面正在写入…' : '排队中，等待塔塔页面…');
      state.tataTimer = setTimeout(
        tick,
        elapsed < TATA_POLL_FAST_WINDOW ? TATA_POLL_FAST : TATA_POLL_SLOW,
      );
    } catch (e) {
      stopTataTimers();
      setTataStatus('查询同步任务失败：' + e.message, 'err');
      $('#tataSyncBtn').disabled = false;
      $('#tataSyncBtn').textContent = '写入塔塔';
    }
  };
  state.tataTimer = setTimeout(tick, TATA_POLL_FAST);
}

async function retryTata() {
  if (!state.tataJob) return;
  $('#tataRetryBtn').hidden = true;
  setTataStatus('重新排队…');
  try {
    await api(`/api/tata/jobs/${encodeURIComponent(state.tataJob.id)}/retry`, { method: 'POST' });
    kickTataBridge();
    pollTataJob(state.tataJob.id);
  } catch (e) {
    setTataStatus(e.message, 'err');
    $('#tataRetryBtn').hidden = false;
  }
}

/* ---------------- 导出 / 预览 / 原文 ---------------- */

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = filename;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function filenameFrom(resp, fallback) {
  const cd = resp.headers.get('content-disposition') || '';
  const m = cd.match(/filename\*=UTF-8''([^;]+)/i) || cd.match(/filename="?([^";]+)"?/);
  if (!m) return fallback;
  try { return decodeURIComponent(m[1]); } catch (e) { return m[1] || fallback; }
}

async function exportDocx(ev) {
  if (!state.rid) return;
  if (state.exporting.docx) { toast('DOCX 正在导出，请稍候'); return; }
  const rid = state.rid;
  const btn = (ev && ev.currentTarget) || $('#exportDocxBtn') || $('#btnExport');
  const label = btn.innerHTML;
  state.exporting.docx = true;
  btn.disabled = true;
  btn.textContent = '导出中…';
  try {
    await saveNow();
    const resp = await api('/api/export', { method: 'POST', body: { resume_id: rid } });
    const filename = filenameFrom(resp, '简历.docx');
    downloadBlob(await resp.blob(), filename);
    toast('已导出 ' + filename);
  } catch (e) {
    toast('DOCX 导出失败：' + apiErrorText(e), true);
  } finally {
    state.exporting.docx = false;
    btn.disabled = !state.rid;
    btn.innerHTML = label;
  }
}

async function exportPdf(ev) {
  if (!state.rid) return;
  if (state.exporting.pdf) { toast('PDF 正在生成，请稍候'); return; }
  const rid = state.rid;
  const design = state.resume.data.design || 'wangsh';
  const btn = (ev && ev.currentTarget) || $('#exportPdfBtn') || $('#previewPdf');
  const label = btn.innerHTML;
  state.exporting.pdf = true;
  btn.disabled = true;
  btn.textContent = '排版中…';
  try {
    await saveNow();
    const resp = await api(`/api/resumes/${encodeURIComponent(rid)}/pdf?design=${encodeURIComponent(design)}`);
    const filename = filenameFrom(resp, '简历.pdf');
    downloadBlob(await resp.blob(), filename);
    toast('已导出 ' + filename);
  } catch (e) {
    toast('PDF 导出失败：' + apiErrorText(e), true);
  } finally {
    state.exporting.pdf = false;
    btn.disabled = !state.rid;
    btn.innerHTML = label;
  }
}

async function reparseResume() {
  if (!state.rid) return;
  try {
    const info = await api(`/api/resumes/${encodeURIComponent(state.rid)}/reparse?dry=1`, { method: 'POST' });
    const b = info.before; const af = info.after;
    const fmt = (n) => `${n[0]} 条 / ${n[1]} 要点`;
    const rows = (info.sections || []).filter((s) => s.action !== '不变').slice(0, 6).map((s) => (
      s.action === '新增' ? `+ ${s.title}（新增 ${fmt(s.after)}）`
        : s.action === '删除' ? `- ${s.title}（${s.reason === 'blank' ? '空白章节，将清理' : '旧重复章节，将删除'}；原 ${fmt(s.before)}）`
          : s.action === '保留' ? `= ${s.title}（源文件里没有，原样保留）`
            : `~ ${s.title}：${fmt(s.before)} → ${fmt(s.after)}`
    ));
    const more = (info.sections || []).filter((s) => s.action !== '不变').length;
    if (more > rows.length) rows.push(`…另有 ${more - rows.length} 项变化`);
    const msg = [
      `用源文件「${info.source}」重新解析这份简历：`,
      '',
      `章节 ${b.sections} → ${af.sections}`,
      `要点 ${b.bullets} → ${af.bullets} 条`,
      `残句 ${b.suspect} → ${af.suspect} 条`,
      ...(rows.length ? ['', '逐章节差异：', ...rows] : []),
      '',
      info.kept
        ? `名字、照片、模板样式保留；${info.kept} 个源文件里没有的章节原样保留；其余章节用新解析结果替换。`
        : '姓名、照片、模板样式保留；对得上的章节用新解析结果替换，章节 ID 与隐藏状态保留。',
      '写入前自动备份整份简历。继续？',
    ].join('\n');
    if (!confirm(msg)) return;
    const res = await api(`/api/resumes/${encodeURIComponent(state.rid)}/reparse?dry=0`, { method: 'POST' });
    await openResume(state.rid);
    toast(`已重新解析，备份在 ${String(res.backup || '').replace(/^.*backup/, 'data/backup')}`);
  } catch (e) {
    toast(apiErrorText(e), true);
  }
}

function openDesign() {
  if (!state.rid) return;
  const cur = state.resume.data.design || 'wangsh';
  // 缩略图就是真实渲染结果，不是画出来的灰条，选之前看到什么导出就是什么
  $('#designGrid').innerHTML = DESIGNS.map((d) => `
    <div class="design-card${d.key === cur ? ' on' : ''}" data-design="${d.key}">
      <div class="d-thumb">${sheetHTML(d.key)}<i class="d-mask"></i></div>
      <div class="d-info"><b>${esc(d.label)}${d.key === cur ? '<i>当前</i>' : ''}</b><span>${esc(d.desc || '')}</span></div>
    </div>`).join('');
  showPageModal('modalDesign');
  requestAnimationFrame(scaleThumbs);
}

function scaleThumbs() {
  $$('#designGrid .d-thumb').forEach((box) => {
    const sheet = box.querySelector('.sheet');
    if (!sheet || !box.clientWidth) return;
    sheet.style.zoom = String(Math.round((box.clientWidth / SHEET_W) * 1000) / 1000);
  });
}

function openModules() {
  if (!state.rid) return;
  const existing = new Set(state.resume.data.sections.map((s) => s.title));
  $('#moduleGrid').innerHTML = MODULES.map((m) => `
    <button class="module-card${existing.has(m.title) ? ' has' : ''}" data-module="${esc(m.title)}">
      <b>${esc(m.title)}</b><span>${esc(m.desc)}</span>
      <i>${existing.has(m.title) ? '已添加' : '＋'}</i>
    </button>`).join('');
  $('#modalModules').hidden = false;
}

async function addModule(title) {
  const d = state.resume.data;
  if (d.sections.some((s) => s.title === title)) {
    $('#modalModules').hidden = true;
    toast('这个模块已经有了');
    return;
  }
  const m = MODULES.find((x) => x.title === title);
  const sec = m.type === 'text'
    ? { id: 'm' + Math.random().toString(16).slice(2, 10), title, type: 'text', text: '' }
    : { id: 'm' + Math.random().toString(16).slice(2, 10), title, type: 'entries', entries: [{ header: '', meta: '', bullets: [''] }] };
  d.sections.push(sec);
  $('#modalModules').hidden = true;
  render();
  try { await saveNow(); toast('已添加「' + title + '」'); } catch (e) { toast('保存失败：' + e.message, true); }
  const card = document.getElementById('card-' + sec.id);
  if (card) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

/* ---------------- 独立网申填写 ---------------- */

function onlineData() {
  if (!state.resume) return null;
  const d = state.resume.data;
  if (!d.online || typeof d.online !== 'object') d.online = {};
  if (!d.online.basic || typeof d.online.basic !== 'object') d.online.basic = {};
  if (!d.online.modules || typeof d.online.modules !== 'object') d.online.modules = {};
  return d.online;
}

function onlineModule(key) {
  return ((onlineSchema && onlineSchema.modules) || []).find((m) => m.key === key) || null;
}

function onlineLongField(field) {
  return field.key === 'self_evaluation'
    || /描述|内容|职责|成果|评价|备注|情况/.test(field.chinese || '');
}

function onlineFieldHTML(module, entry, index, field) {
  const value = entry && entry[field.key] != null ? String(entry[field.key]) : '';
  const attrs = `data-online-module="${esc(module.key)}" data-online-entry="${index}" data-online-field="${esc(field.key)}"`;
  const control = onlineLongField(field)
    ? `<textarea class="online-control" rows="2" ${attrs} placeholder="选填">${esc(value)}</textarea>`
    : `<input class="online-control" type="text" ${attrs} value="${esc(value)}" placeholder="选填" autocomplete="off">`;
  return `<label class="online-field${onlineLongField(field) ? ' span2' : ''}">
    <span>${esc(field.chinese || field.key)}</span>${control}
  </label>`;
}

function onlineNavHTML() {
  const o = onlineData();
  if (!onlineSchema) return '';
  const nav = [{ key: 'basic', chinese: '基本信息' }, ...(onlineSchema.modules || [])];
  return nav.map((item) => {
    let count = 0;
    if (item.key === 'basic') {
      count = Object.values(o.basic || {}).filter((v) => String(v || '').trim()).length;
    } else {
      const entries = o.modules[item.key];
      count = Array.isArray(entries) ? entries.length : 0;
    }
    return `<button class="online-nav-item${item.key === onlineActive ? ' active' : ''}" data-online-nav="${esc(item.key)}">
      <span>${esc(item.chinese || item.key)}</span>${count ? `<em>${count}</em>` : ''}
    </button>`;
  }).join('');
}

function renderOnlineBasic() {
  const o = onlineData();
  const fields = (onlineSchema && onlineSchema.basic) || [];
  $('#onlineTitle').textContent = '基本信息';
  $('#onlineFields').innerHTML = `
    <div class="online-note">按塔塔网申字段填写。留空时不会覆盖简历里原有的同名信息；填了就会优先用于塔塔预览和同步。</div>
    <div class="online-grid">
      ${fields.map((f) => `<label class="online-field${onlineLongField(f) ? ' span2' : ''}">
        <span>${esc(f.chinese || f.key)}</span>
        <input class="online-control" type="text" data-online-basic="${esc(f.key)}"
          value="${esc(o.basic[f.key] != null ? o.basic[f.key] : '')}" placeholder="选填" autocomplete="off">
      </label>`).join('')}
    </div>`;
}

function renderOnlineModule() {
  const module = onlineModule(onlineActive);
  if (!module) {
    onlineActive = 'basic';
    renderOnlineBasic();
    return;
  }
  const o = onlineData();
  const entries = Array.isArray(o.modules[module.key]) ? o.modules[module.key] : [];
  $('#onlineTitle').textContent = module.chinese || module.key;
  const entryHTML = entries.map((entry, i) => `
    <div class="online-entry" data-online-entry-box="${i}">
      <div class="online-entry-head">
        <span>第 ${i + 1} 条</span>
        <button class="icon-btn danger" type="button" data-online-del="${i}" title="删除这一条">×</button>
      </div>
      <div class="online-grid">
        ${(module.fields || []).map((f) => onlineFieldHTML(module, entry, i, f)).join('')}
      </div>
    </div>`).join('');
  $('#onlineFields').innerHTML = `
    <div class="online-note">${esc(module.chinese || module.key)}的塔塔字段。可以留空，也可以加多条；这里的内容不会出现在简历章节里。</div>
    ${entries.length ? entryHTML : '<div class="online-empty">还没有条目。<button class="btn tiny" type="button" data-online-add>＋ 添加第一条</button></div>'}
    ${entries.length ? '<div class="online-add-row"><button class="btn tiny" type="button" data-online-add>＋ 加一条</button></div>' : ''}`;
}

function renderOnline() {
  if (!state.rid || !onlineSchema) return;
  if (onlineActive !== 'basic' && !onlineModule(onlineActive)) onlineActive = 'basic';
  $('#onlineNav').innerHTML = onlineNavHTML();
  if (onlineActive === 'basic') renderOnlineBasic();
  else renderOnlineModule();
}

async function openOnline() {
  if (!state.rid || !state.resume) return;
  onlineData();
  showPageModal('modalOnline');
  $('#onlineNav').innerHTML = '';
  $('#onlineFields').innerHTML = '<div class="hint">正在读取塔塔模板…</div>';
  $('#onlineTitle').textContent = '基本信息';
  $('#onlineStatus').textContent = '独立保存，不进入简历预览和 DOCX';
  if (!onlineSchema) {
    try {
      const schema = await api('/api/tata/schema');
      if (!schema || !Array.isArray(schema.basic) || !Array.isArray(schema.modules)) {
        throw new Error('塔塔模板字段不完整');
      }
      onlineSchema = schema;
    } catch (e) {
      $('#onlineFields').innerHTML = `<div class="online-error">读取塔塔模板失败：${esc(e.message)}</div>`;
      return;
    }
  }
  renderOnline();
}

function onOnlineInput(e) {
  const el = e.target.closest('[data-online-basic], [data-online-module]');
  if (!el || !state.resume) return;
  const o = onlineData();
  if (el.dataset.onlineBasic) {
    o.basic[el.dataset.onlineBasic] = el.value;
  } else {
    const key = el.dataset.onlineModule;
    const index = Number(el.dataset.onlineEntry);
    const field = el.dataset.onlineField;
    if (!Array.isArray(o.modules[key])) o.modules[key] = [];
    if (!o.modules[key][index]) o.modules[key][index] = {};
    o.modules[key][index][field] = el.value;
  }
  scheduleSave();
}

function addOnlineEntry() {
  if (onlineActive === 'basic') return;
  const module = onlineModule(onlineActive);
  if (!module) return;
  const o = onlineData();
  if (!Array.isArray(o.modules[module.key])) o.modules[module.key] = [];
  o.modules[module.key].push({});
  renderOnline();
  scheduleSave();
}

function onOnlineClick(e) {
  const add = e.target.closest('[data-online-add]');
  if (add) {
    addOnlineEntry();
    return;
  }
  const del = e.target.closest('[data-online-del]');
  if (!del) return;
  const index = Number(del.dataset.onlineDel);
  const module = onlineModule(onlineActive);
  if (!module) return;
  if (!confirm('删除这一条网申记录？')) return;
  const o = onlineData();
  if (Array.isArray(o.modules[module.key])) o.modules[module.key].splice(index, 1);
  renderOnline();
  scheduleSave();
}

async function prefillOnline() {
  if (!state.rid) return;
  const btn = $('#onlinePrefill');
  btn.disabled = true;
  btn.textContent = '带入中…';
  try {
    const values = await api(`/api/tata/form?resume_id=${encodeURIComponent(state.rid)}`);
    const o = onlineData();
    let count = 0;
    Object.entries(values.basic || {}).forEach(([key, value]) => {
      if (!String(o.basic[key] || '').trim() && String(value || '').trim()) {
        o.basic[key] = String(value);
        count += 1;
      }
    });
    Object.entries(values.modules || {}).forEach(([key, items]) => {
      if (!Array.isArray(items) || !items.length) return;
      const existing = Array.isArray(o.modules[key]) ? o.modules[key] : [];
      const hasValue = existing.some((entry) => Object.values(entry || {}).some((v) => String(v || '').trim()));
      if (hasValue) return;
      o.modules[key] = items.map((entry) => ({ ...(entry || {}) }));
      count += items.length;
    });
    renderOnline();
    if (count) {
      scheduleSave();
      toast(`已从简历带入 ${count} 处，留空的字段仍可手动补`);
    } else {
      toast('没有新的可带入内容');
    }
  } catch (e) {
    toast('带入失败：' + e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = '从当前简历带入';
  }
}

async function syncOnlineTata() {
  if (!state.rid) return;
  try {
    await saveNow();
    $('#modalOnline').hidden = true;
    await openTata();
  } catch (e) {
    toast('同步准备失败：' + e.message, true);
  }
}

async function exportOnline() {
  if (!state.rid) return;
  const rid = state.rid;
  const btn = $('#onlineExport');
  btn.disabled = true;
  try {
    // 导出读的是库里的版本，先等待防抖和飞行中的保存全部完成。
    if (state.dirty || state.saving || state.savePending) await saveNow();
    const a = document.createElement('a');
    a.href = `/api/resumes/${encodeURIComponent(rid)}/online-export`;
    a.rel = 'noopener';
    a.style.display = 'none';
    document.body.appendChild(a);
    a.click();
    a.remove();
    toast('已导出 Excel：每个模块一张表，一行一条经历，只改内容不删表头');
  } catch (e) {
    toast('导出前保存失败：' + apiErrorText(e), true);
  } finally {
    btn.disabled = false;
  }
}

let pendingImport = null;

function sheetRowLabel(item) {
  const where = item.sheet || '工作簿';
  const row = item.row && item.row !== '-' ? `第 ${item.row} 行` : '表头';
  const field = item.field ? ` · ${item.field}` : '';
  return `${where} · ${row}${field}`;
}

// 导入核对：模板版本、将写入内容、错误与提醒都摆在一屏里，有错就不让写
function renderSheetCheck(preview, file) {
  const tpl = preview.template || {};
  const ok = !!preview.ok;
  const shown = (preview.errors || []).length;
  const total = preview.error_count || 0;
  const pill = $('#sheetPill');
  pill.textContent = ok ? '校验通过' : `${total} 处错误`;
  pill.classList.toggle('err', !ok);
  $('#sheetFile').textContent = file && file.name ? file.name : '';

  const d = preview.diff || {};
  const willWrite = ok
    ? `基本信息 ${(d.basic_new || 0) + (d.basic_changed || 0)} 项（新增 ${d.basic_new || 0} / 修改 ${d.basic_changed || 0}）`
      + ` · 模块 ${d.entries || 0} 条 / ${d.fields || 0} 个字段`
    : '—（先修错误）';
  const sheetNames = tpl.sheets || [];
  const sheetText = sheetNames.length > 6
    ? `${sheetNames.length} 张：${sheetNames.slice(0, 4).join(' / ')} …`
    : sheetNames.join(' / ') || '—';
  $('#sheetMeta').innerHTML = [
    ['文件', file && file.name ? file.name : '（未命名）'],
    ['模板', `v${tpl.file_version || '?'} · ${tpl.file_id || '未识别'}`],
    ['工作表', sheetText],
    ['将写入', willWrite],
  ].map(([key, value]) => `<div class="row"><span class="k">${key}</span><span class="v">${esc(value)}</span></div>`).join('');

  $('#sheetErrors').hidden = !shown;
  $('#sheetErrCount').textContent = shown ? ` ${shown}${total > shown ? ` / 共 ${total}` : ''} 处` : '';
  $('#sheetErrList').innerHTML = (preview.errors || []).map((item) => `
    <li><span class="loc">${esc(sheetRowLabel(item))}</span><span class="msg">${esc(item.message || '')}</span></li>`).join('');

  const warns = preview.warnings || [];
  $('#sheetWarns').hidden = !warns.length;
  $('#sheetWarnCount').textContent = warns.length ? ` ${warns.length} 条` : '';
  $('#sheetWarnList').innerHTML = warns.map((text) => `
    <li><span class="msg">${esc(text)}</span></li>`).join('');

  $('#sheetDiff').hidden = !ok;
  $('#sheetDiffList').innerHTML = ok ? [
    `基本信息：新增 ${d.basic_new || 0} 项 · 修改 ${d.basic_changed || 0} 项 · 未变 ${d.basic_same || 0} 项`,
    `经历模块：${d.entries || 0} 条记录 · ${d.fields || 0} 个字段`,
    ...(d.notes || []),
  ].map((text) => `<li><span class="msg">${esc(text)}</span></li>`).join('') : '';

  const apply = $('#sheetApply');
  apply.disabled = !ok;
  apply.textContent = ok ? '确认导入' : '有错误，暂不能导入';
  $('#sheetHint').textContent = ok
    ? '默认合并：空单元格不会清空原有内容'
    : '按「工作表 · 行号 · 字段」逐条改完，再导入同一份文件';
}

async function importOnline(e) {
  const input = e.target;
  const file = input.files && input.files[0];
  input.value = '';                       // 允许再次选同一个文件
  if (!file || !state.rid) return;
  const btn = $('#onlineImport');
  btn.disabled = true;
  btn.textContent = '解析中…';
  try {
    clearTimeout(state.saveTimer);
    if (state.dirty) await saveNow();

    const probe = new FormData();
    probe.append('file', file);
    const preview = await api(`/api/resumes/${state.rid}/online-import`, { method: 'POST', body: probe });
    pendingImport = { file, preview };
    renderSheetCheck(preview, file);
    $('#modalSheet').hidden = false;
  } catch (e) {
    toast('导入失败：' + apiErrorText(e), true);
  } finally {
    btn.disabled = false;
    btn.textContent = '导入 Excel';
  }
}

async function applyPendingImport() {
  if (!pendingImport || !pendingImport.preview || !pendingImport.preview.ok) return;
  const btn = $('#sheetApply');
  btn.disabled = true;
  btn.textContent = '写入中…';
  try {
    const form = new FormData();
    form.append('file', pendingImport.file);
    form.append('apply', 'true');
    form.append('mode', 'merge');
    if (state.resume.revision != null) form.append('revision', String(state.resume.revision));
    const done = await api(`/api/resumes/${state.rid}/online-import`, { method: 'POST', body: form });

    const fresh = await api(`/api/resumes/${state.rid}`);
    state.resume = fresh;
    renderOnline();
    if (done.revision != null) state.resume.revision = done.revision;
    saveStatus('已导入', 'ok');
    $('#modalSheet').hidden = true;
    pendingImport = null;
    const d = done.diff || {};
    toast(`导入完成：基本信息 ${(d.basic_new || 0) + (d.basic_changed || 0)} 项，模块 ${d.entries || 0} 条`);
  } catch (e) {
    toast('导入失败：' + apiErrorText(e), true);
  } finally {
    btn.disabled = false;
    btn.textContent = '确认导入';
  }
}

const SHEET_W = 793.7; // 210mm @96dpi：A4 在屏幕上的实际宽度

function sheetHTML(design) {
  const d = state.resume && state.resume.data;
  if (!d) return '';
  const data = design ? Object.assign({}, d, { design }) : d;
  return ResumeKit.render(data, { photo: photoSrc(d.basics || {}) });
}

function fitSheet(stage, maxWidth) {
  const sheet = stage && stage.querySelector('.sheet');
  if (!sheet) return;
  const avail = Math.max(200, maxWidth || (stage.clientWidth - 44));
  const scale = Math.min(1, avail / SHEET_W);
  sheet.style.zoom = String(Math.round(scale * 1000) / 1000);
}

function previewHTML() {
  return `<div class="preview-stage">${sheetHTML()}</div>`;
}

function preview() {
  const d = state.resume.data;
  const design = d.design || 'wangsh';
  $('#previewBody').innerHTML = previewHTML();
  $('#previewMode').textContent = `A4 · ${(DESIGNS.find((x) => x.key === design) || {}).label || '网申版'}`;
  $('#modalPreview').hidden = false;
  const stage = $('#previewBody .preview-stage');
  requestAnimationFrame(() => {
    fitSheet(stage, Math.min(880, window.innerWidth * 0.92) - 44);
    const sheet = stage && stage.querySelector('.sheet');
    if (sheet) {
      const pages = Math.max(1, Math.ceil((sheet.scrollHeight - 2) / (296.8 * 3.7795)));
      $('#previewMode').textContent = `A4 · ${(DESIGNS.find((x) => x.key === design) || {}).label || '网申版'} · ${pages} 页`;
    }
  });
}

/* ---------------- 排版总览 ---------------- */

function sectionSummary(sec) {
  if (sec.type === 'text') {
    const first = (sec.text || '').split('\n').map((x) => x.trim()).filter(Boolean)[0];
    if (first) return first.slice(0, 54) + (first.length > 54 ? '…' : '');
    return '空白文本';
  }
  const entries = (sec.entries || []).filter((x) => (x.header || '').trim() || (x.meta || '').trim()
    || (x.bullets || []).some((y) => y && y.trim()));
  if (!entries.length) return '空白条目';
  const first = entries[0];
  return [first.header, first.meta].filter(Boolean).join(' · ').slice(0, 62)
    + (entries.length > 1 ? ` 等 ${entries.length} 条` : '');
}

function sectionCount(sec) {
  if (sec.type === 'text') {
    return (sec.text || '').split('\n').filter((x) => x.trim()).length + ' 行';
  }
  return (sec.entries || []).length + ' 条';
}

function layoutItemHTML(sec, i, total) {
  return `
    <li class="layout-item${sec.hidden ? ' is-hidden' : ''}" draggable="true" data-lsid="${sec.id}">
      <span class="layout-grip" aria-hidden="true">⠿</span>
      <span class="layout-num">${String(i + 1).padStart(2, '0')}</span>
      <span class="layout-ico">${SEC_ICONS[secIcon(sec.title)]}</span>
      <div class="layout-copy">
        <div class="layout-title">${esc(sec.title)}<span class="layout-count">${sectionCount(sec)}</span></div>
        <div class="layout-sub">${esc(sectionSummary(sec))}</div>
      </div>
      <div class="layout-tools">
        <button class="layout-include${sec.hidden ? ' off' : ''}" data-layout-act="toggle" data-lsid="${sec.id}" title="${sec.hidden ? '重新纳入简历' : '从预览/导出中排除'}">${sec.hidden ? '排除' : '纳入'}</button>
        <button class="icon-btn" data-layout-act="up" data-lsid="${sec.id}" title="上移" ${i === 0 ? 'disabled' : ''}>↑</button>
        <button class="icon-btn" data-layout-act="down" data-lsid="${sec.id}" title="下移" ${i === total - 1 ? 'disabled' : ''}>↓</button>
        <button class="layout-jump" data-layout-act="jump" data-lsid="${sec.id}">定位</button>
        <button class="icon-btn danger layout-del" data-layout-act="del" data-lsid="${sec.id}" title="删除章节">×</button>
      </div>
    </li>`;
}

function fitLayoutPreview() {
  const stage = $('#layoutPreview');
  if (!stage) return;
  const sheet = stage.querySelector('.sheet');
  if (!sheet) return;
  fitSheet(stage.querySelector('.preview-stage') || stage, Math.max(220, stage.clientWidth - 18));
}

function renderLayout() {
  if (!state.resume) return;
  const d = state.resume.data;
  const secs = d.sections || [];
  const list = $('#layoutList');
  const keepTop = list ? list.scrollTop : 0;
  const basic = `
    <li class="layout-item layout-basic">
      <span class="layout-grip fixed" aria-hidden="true">▣</span>
      <span class="layout-num">00</span>
      <span class="layout-ico">${SEC_ICONS.user}</span>
      <div class="layout-copy">
        <div class="layout-title">基本信息<span class="layout-count">固定</span></div>
        <div class="layout-sub">姓名、联系方式、照片与求职意向，始终在简历最前面</div>
      </div>
      <div class="layout-tools"><button class="layout-jump" data-layout-act="jump-basics">定位</button></div>
    </li>`;
  $('#layoutList').innerHTML = basic + (secs.length
    ? secs.map((s, i) => layoutItemHTML(s, i, secs.length)).join('')
    : '<li class="layout-empty">还没有章节。先在「网申模块」里添加，或点左侧空白新建。</li>');
  const visible = secs.filter((s) => !s.hidden).length;
  $('#layoutCount').textContent = visible === secs.length ? `${secs.length} 个章节` : `${visible}/${secs.length} 纳入`;
  $('#layoutDesign').textContent = DESIGNS.find((x) => x.key === (d.design || 'wangsh'))?.label || '网申版';
  $('#layoutTemplates').innerHTML = DESIGNS.map((tpl) => `
    <button class="layout-tpl${(d.design || 'wangsh') === tpl.key ? ' active' : ''}" data-layout-tpl="${tpl.key}" title="${esc(tpl.desc)}">${esc(tpl.label)}</button>`).join('');
  const available = MODULES.filter((m) => !secs.some((s) => s.title === m.title));
  const addSelect = $('#layoutAddSelect');
  const oldAdd = addSelect.value;
  addSelect.innerHTML = available.length
    ? available.map((m) => `<option value="${esc(m.title)}">${esc(m.title)}</option>`).join('')
    : '<option value="">没有可添加的模块</option>';
  if (available.some((m) => m.title === oldAdd)) addSelect.value = oldAdd;
  $('#layoutAddBtn').disabled = !available.length;
  $('#layoutPreview').innerHTML = previewHTML();
  if (list) list.scrollTop = keepTop;
  requestAnimationFrame(fitLayoutPreview);
}

function openLayout() {
  if (!state.rid) return;
  showPageModal('modalLayout');
  renderLayout();
}

function moveLayoutSection(sid, dir) {
  const secs = state.resume.data.sections;
  const i = secs.findIndex((s) => s.id === sid);
  const j = i + dir;
  if (i < 0 || j < 0 || j >= secs.length) return;
  [secs[i], secs[j]] = [secs[j], secs[i]];
  render();
  renderLayout();
  scheduleSave();
}

function toggleLayoutSection(sid) {
  const sec = state.resume.data.sections.find((s) => s.id === sid);
  if (!sec) return;
  sec.hidden = !sec.hidden;
  render();
  renderLayout();
  scheduleSave();
}

function deleteLayoutSection(sid) {
  const sec = state.resume.data.sections.find((s) => s.id === sid);
  if (!sec) return;
  if (!confirm(`删除章节「${sec.title}」及其内容？`)) return;
  state.resume.data.sections = state.resume.data.sections.filter((s) => s.id !== sid);
  if (state.sel && state.sel.sid === sid) state.sel = null;
  render();
  renderLayout();
  scheduleSave();
  toast(`已删除「${sec.title}」`);
}

function addLayoutModule(title) {
  if (!title || !state.resume) return;
  const d = state.resume.data;
  if (d.sections.some((s) => s.title === title)) {
    toast('这个模块已经有了');
    return;
  }
  const m = MODULES.find((x) => x.title === title);
  if (!m) return;
  const id = 'm' + Math.random().toString(16).slice(2, 10);
  const sec = m.type === 'text'
    ? { id, title, type: 'text', text: '', hidden: false }
    : { id, title, type: 'entries', hidden: false, entries: [{ header: '', meta: '', bullets: [''] }] };
  d.sections.push(sec);
  render();
  renderLayout();
  scheduleSave();
  toast(`已添加「${title}」，可在左侧继续编辑`);
}

function setLayoutDesign(key) {
  if (!state.resume || !DESIGNS.some((x) => x.key === key)) return;
  state.resume.data.design = key;
  renderLayout();
  scheduleSave();
}

function dropLayoutSection(targetId, before, fromId) {
  const secs = state.resume.data.sections;
  const from = secs.findIndex((s) => s.id === fromId);
  let to = targetId ? secs.findIndex((s) => s.id === targetId) : secs.length;
  if (from < 0 || to < 0) return;
  if (!targetId) before = false;
  let insert = to + (before ? 0 : 1);
  if (from < insert) insert -= 1;
  if (insert < 0 || insert > secs.length || from === insert) return;
  const [moved] = secs.splice(from, 1);
  secs.splice(insert, 0, moved);
  render();
  renderLayout();
  scheduleSave();
}

let layoutDragId = '';
let layoutDropBefore = true;

function bindLayoutEvents() {
  $('#btnLayout').addEventListener('click', openLayout);
  $('#layoutDone').addEventListener('click', () => { $('#modalLayout').hidden = true; });
  $('#layoutList').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-layout-act]');
    if (!btn) return;
    const act = btn.dataset.layoutAct;
    if (act === 'up' || act === 'down') moveLayoutSection(btn.dataset.lsid, act === 'up' ? -1 : 1);
    if (act === 'toggle') toggleLayoutSection(btn.dataset.lsid);
    if (act === 'del') deleteLayoutSection(btn.dataset.lsid);
    if (act === 'jump' || act === 'jump-basics') {
      $('#modalLayout').hidden = true;
      const card = document.getElementById(act === 'jump-basics' ? 'card-basics' : `card-${btn.dataset.lsid}`);
      if (card) card.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  });
  $('#layoutTemplates').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-layout-tpl]');
    if (btn) setLayoutDesign(btn.dataset.layoutTpl);
  });
  $('#layoutAddBtn').addEventListener('click', () => addLayoutModule($('#layoutAddSelect').value));
  const list = $('#layoutList');
  list.addEventListener('dragstart', (e) => {
    const item = e.target.closest('[data-lsid]');
    if (!item) return;
    layoutDragId = item.dataset.lsid;
    item.classList.add('dragging');
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', layoutDragId);
  });
  list.addEventListener('dragend', () => {
    layoutDragId = '';
    list.querySelectorAll('.layout-item').forEach((x) => x.classList.remove('dragging', 'drop-before', 'drop-after'));
  });
  list.addEventListener('dragover', (e) => {
    const item = e.target.closest('[data-lsid]');
    if (!item) return;
    e.preventDefault();
    const rect = item.getBoundingClientRect();
    const before = e.clientY < rect.top + rect.height / 2;
    list.querySelectorAll('.layout-item').forEach((x) => x.classList.remove('drop-before', 'drop-after'));
    item.classList.add(before ? 'drop-before' : 'drop-after');
    layoutDropBefore = before;
  });
  list.addEventListener('dragleave', (e) => {
    if (!list.contains(e.relatedTarget)) {
      list.querySelectorAll('.layout-item').forEach((x) => x.classList.remove('drop-before', 'drop-after'));
    }
  });
  list.addEventListener('drop', (e) => {
    e.preventDefault();
    const item = e.target.closest('[data-lsid]');
    const targetId = item ? item.dataset.lsid : '';
    const before = layoutDropBefore;
    list.querySelectorAll('.layout-item').forEach((x) => x.classList.remove('drop-before', 'drop-after'));
    if (layoutDragId) dropLayoutSection(targetId, before, layoutDragId);
    layoutDragId = '';
  });
}

function showRaw() {
  $('#rawBody').innerHTML = `<div class="raw">${esc(state.resume.raw_text || '（这份简历没有原始文本）')}</div>`;
  $('#modalRaw').hidden = false;
}

async function refreshLibBadge() {
  try {
    const res = await api('/api/resumes');
    const badge = $('#libBadge');
    badge.textContent = String(res.items.length);
    badge.hidden = !res.items.length;
  } catch (e) { /* 计数失败不影响主流程 */ }
}

async function showLibrary() {
  showPageModal('modalLibrary');
  $('#libCount').hidden = true;
  $('#libraryBody').innerHTML = '<div class="async-state" role="status">正在读取简历库…</div>';
  try {
    const res = await api('/api/resumes');
    $('#libCount').textContent = res.items.length + ' 份';
    $('#libCount').hidden = !res.items.length;
    const badge = $('#libBadge');
    badge.textContent = String(res.items.length);
    badge.hidden = !res.items.length;
    $('#libraryBody').innerHTML = res.items.length ? res.items.map((r) => `
      <div class="lib-row" data-open="${r.id}">
        <div class="lib-main">
          <div class="n">${esc(r.name || '未命名简历')}${state.rid === r.id ? '<i class="cur">当前</i>' : ''}</div>
          <div class="m">${esc(r.source || '空白')} · ${esc(r.updated_at)}</div>
        </div>
        <div class="lib-acts">
          <button class="text-btn" data-rename="${r.id}" data-name="${esc(r.name || '')}" title="改简历库里的名称">改名</button>
          <button class="icon-btn x danger" data-del="${r.id}" title="删除">×</button>
        </div>
      </div>`).join('') : '<div class="job-empty">还没有简历。<span class="muted">上传一份或空白新建即可开始。</span></div>';
  } catch (e) {
    $('#libraryBody').innerHTML = `<div class="job-empty"><b>简历库读取失败</b><span class="muted">${esc(apiErrorText(e))}</span><button class="btn tiny" data-library-retry>重试</button></div>`;
    toast('读取失败：' + apiErrorText(e), true);
  }
}

$('#libraryBody').addEventListener('click', async (e) => {
  if (e.target.closest('[data-library-retry]')) { await showLibrary(); return; }
  const del = e.target.closest('[data-del]');
  if (del) {
    e.stopPropagation();
    if (!confirm('删除这份简历及其所有版本？')) return;
    try {
      if (state.rid === del.dataset.del && state.savePromise) await state.savePromise;
      await api(`/api/resumes/${del.dataset.del}`, { method: 'DELETE' });
      if (state.rid === del.dataset.del) {
        state.openSeq += 1;
        clearTimeout(state.saveTimer);
        state.rid = null;
        state.resume = null;
        state.sel = null;
        state.dirty = false;
        state.savePending = false;
        state.analysis = null;
        state.analysisError = '';
        localStorage.removeItem('rw.lastResume');
        showEmptyDefault();
        render();
        refreshVersions();
        $('#modalLibrary').hidden = true;
        refreshLibBadge();
      } else {
        showLibrary();
      }
    } catch (err) { toast('删除失败：' + apiErrorText(err), true); }
    return;
  }
  const ren = e.target.closest('[data-rename]');
  if (ren) {
    e.stopPropagation();
    const rid = ren.dataset.rename;
    const current = ren.dataset.name || '';
    const next = prompt('简历库里的名称（只用来区分各版，不改简历里的姓名）', current);
    if (next === null) return;
    const name = next.trim();
    if (!name) { toast('名称不能为空', true); return; }
    if (name === current) return;
    try {
      const updated = await api(`/api/resumes/${encodeURIComponent(rid)}`, { method: 'PATCH', body: { name } });
      if (state.rid === rid && state.resume) {
        state.resume.name = updated.name;
        updateDocTitle();
        render();
      }
      toast(`已改名为「${updated.name}」`);
      await showLibrary();
    } catch (err) { toast('改名失败：' + apiErrorText(err), true); }
    return;
  }
  const row = e.target.closest('[data-open]');
  if (row) {
    try {
      await openResume(row.dataset.open);
      $('#modalLibrary').hidden = true;
    } catch (err) {
      toast('打开简历失败：' + apiErrorText(err), true);
    }
  }
});

/* ---------------- 找岗位 ---------------- */

const jobState = { items: [], total: 0, limit: 40, school: '', q: '', kind: '', sort: 'fresh', meta: null, timer: null, view: 'jobs' };
const companyState = { items: [], total: 0, expanded: new Set(), jobs: new Map(), loading: new Set(), keys: [], scope: '', fromPortal: null };
// 国企招聘入口：与「按岗位 / 按公司」两套学校岗位视图并列的第三类，数据来自 config/soe-portals.json
const portalState = { items: [], total: 0, configured: 0, missing: 0, jobs: 0, status: '', editing: '', config: '', scored: false };
// 带简历时后端要对全池打分，首查数秒；用户连着改筛选会让旧请求晚到，
// 把已经渲染好的新列表覆盖成旧结果。这里每次请求先中止上一次，再用序号掐掉过期响应。
const jobReq = { ctl: null, seq: 0 };

function newJobSignal() {
  if (jobReq.ctl) jobReq.ctl.abort();
  jobReq.ctl = new AbortController();
  return { signal: jobReq.ctl.signal, seq: ++jobReq.seq };
}

function staleJobReply(seq) {
  return seq !== jobReq.seq;
}

const isAbort = (e) => e && (e.name === 'AbortError' || e.code === 20);

function jobScoreClass(score) {
  return score >= 70 ? 's-hi' : score >= 50 ? 's-mid' : 's-low';
}

function jobKindLabel(kind) {
  if (kind === '宣讲会-已结束') return '已结束宣讲会';
  if (kind === '宣讲会') return '宣讲会（未开始）';
  if (kind === '校内') return '校内岗位';
  return '非校内';
}

function jobSchoolCount(s) {
  if (jobState.kind === '宣讲会') return s.xuan_now || 0;
  if (jobState.kind === '宣讲会-已结束') return s.xuan_past || 0;
  if (jobState.kind === '校内') return s.campus || 0;
  if (jobState.kind === '非校内') return s.off || 0;
  return s.jobs || 0;
}

async function openJobs() {
  showPageModal('modalJobs');
  syncJobsToolbar();
  await refreshApplications();
  await refreshJobsMeta();
  await loadJobs(true);
}

// 三种浏览方式共用一条工具栏，但筛选语义不同：学校/来源只对学校岗位成立，
// 国企入口按「是否已配链接」筛，硬把学校下拉留着会让人以为筛选生效了。
function syncJobsToolbar() {
  const portals = jobState.view === 'portals';
  $('#portalFilter').hidden = !portals;
  $('#portalFilter').value = portalState.status;
  $('#jobKind').hidden = portals;
  $('#jobSchool').hidden = portals;
  $('#jobRandom').hidden = portals;
  // 排序只作用于「按岗位」且要打开简历才有匹配分；公司/国企视图各有自己的排序口径
  const jobsView = jobState.view === 'jobs';
  $('#jobSort').hidden = portals || !jobsView || !state.rid;
  $('#jobSort').value = jobState.sort;
  $('#jobSearch').placeholder = portals
    ? '搜国企名称 / 行业 / 分公司'
    : '搜岗位 / 企业 / 专业 / 城市';
}

async function refreshJobsMeta() {
  try {
    const meta = await api('/api/jobs/meta');
    jobState.meta = meta;
    const sel = $('#jobSchool');
    const cur = sel.value;
    const kinds = meta.kinds || {};
    const list = (meta.schools || []).filter((s) => jobSchoolCount(s) > 0);
    sel.innerHTML = ['<option value="">全部学校</option>'].concat(
      list.map((s) => {
        const n = jobSchoolCount(s);
        return `<option value="${esc(s.school)}">${esc(s.school)}（${n}）</option>`;
      }),
    ).join('');
    if (cur) sel.value = cur;
    const pill = $('#jobsMeta');
    const x = (kinds['宣讲会'] || {}).jobs || 0;
    const xp = (kinds['宣讲会'] || {}).past || 0;
    const c = (kinds['校内'] || {}).jobs || 0;
    const o = (kinds['非校内'] || {}).jobs || 0;
    pill.textContent = meta.total
      ? `宣讲会 ${x}（已结束 ${xp}） · 校内岗位 ${c} · 非校内 ${o} · ${meta.companies || 0} 家公司`
      : '岗位库为空';
    pill.classList.toggle('on', !!meta.total);
  } catch (e) { toast('读取岗位库失败：' + apiErrorText(e), true); }
}

async function loadJobs(reset) {
  if (jobState.view === 'companies') return loadCompanies(reset);
  if (jobState.view === 'portals') return loadPortals(reset);
  const { signal, seq } = newJobSignal();
  if (reset) jobState.items = [];
  if (reset && state.rid) {
    $('#jobsBody').innerHTML = '<div class="job-empty">正在按当前简历给全池岗位打分并排序…</div>';
  }
  const uiKind = jobState.kind;
  const params = new URLSearchParams({
    limit: String(jobState.limit), offset: String(jobState.items.length),
    school: jobState.school, q: jobState.q,
    kind: uiKind === '宣讲会-已结束' ? '宣讲会' : uiKind,
  });
  if (uiKind === '宣讲会') params.set('status', 'upcoming');
  else if (uiKind === '宣讲会-已结束') params.set('status', 'past');
  if (state.rid) {
    params.set('resume_id', state.rid);
    params.set('sort', jobState.sort);
  }
  try {
    const res = await api('/api/jobs?' + params.toString(), { signal });
    if (staleJobReply(seq)) return;   // 已有更新的筛选，丢掉这次晚到的结果
    jobState.total = res.total;
    jobState.items = jobState.items.concat(res.items);
    renderJobs();
  } catch (e) {
    if (isAbort(e) || staleJobReply(seq)) return;
    toast('读取岗位失败：' + apiErrorText(e), true);
  }
}

async function loadCompanies(reset) {
  const { signal, seq } = newJobSignal();
  if (reset) {
    companyState.items = [];
    companyState.expanded.clear();
    companyState.jobs.clear();
  }
  // 带简历时要对全池岗位打分再按公司排序，全来源下约 2–4 秒，先给出等待提示
  if (reset && state.rid) {
    $('#jobsBody').innerHTML = '<div class="job-empty">正在按当前简历给全池岗位打分并排序…</div>';
  }
  const uiKind = jobState.kind;
  const params = new URLSearchParams({
    limit: '30', offset: String(companyState.items.length),
    school: jobState.school, q: jobState.q,
    kind: uiKind === '宣讲会-已结束' ? '宣讲会' : uiKind,
  });
  if (companyState.keys.length) params.set('keys', companyState.keys.join(','));
  if (state.rid) params.set('resume_id', state.rid);
  try {
    const res = await api('/api/companies?' + params.toString(), { signal });
    if (staleJobReply(seq)) return;
    companyState.total = res.total;
    companyState.items = companyState.items.concat(res.items);
    renderCompanies();
  } catch (e) {
    if (isAbort(e) || staleJobReply(seq)) return;
    toast('读取公司失败：' + apiErrorText(e), true);
  }
}

async function loadCompanyJobs(key) {
  if (companyState.jobs.has(key) || companyState.loading.has(key)) return;
  companyState.loading.add(key);
  try {
    const params = new URLSearchParams({ limit: '200' });
    if (jobState.kind && jobState.kind !== '宣讲会-已结束') params.set('kind', jobState.kind);
    if (jobState.kind === '宣讲会-已结束') params.set('kind', '宣讲会');
    if (state.rid) params.set('resume_id', state.rid);
    const res = await api('/api/companies/' + encodeURIComponent(key) + '?' + params.toString());
    companyState.jobs.set(key, res.items || []);
  } catch (e) {
    toast('读取该公司岗位失败：' + apiErrorText(e), true);
    companyState.jobs.set(key, []);
  } finally {
    companyState.loading.delete(key);
    renderCompanies();
  }
}

function companyCard(c) {
  const open = companyState.expanded.has(c.key);
  const jobs = companyState.jobs.get(c.key);
  const best = c.best;
  const score = best && best.verdict
    ? `<div class="co-score ${jobScoreClass(best.score)}">${best.verdict.key === 'blocked' ? '—' : best.score}<small>${esc(best.verdict.label || '')}</small></div>`
    : '';
  const meta = [
    c.property ? `<span class="job-tag">${esc(c.property)}</span>` : '',
    c.industry ? `<span class="job-tag kind-c">${esc(c.industry)}</span>` : '',
    c.scale ? `<span class="job-tag">${esc(c.scale)}</span>` : '',
    c.schools.length ? `<span class="job-tag">覆盖 ${c.schools.length} 所学校</span>` : '',
    c.last_date ? `<span class="job-tag">最近发布 ${esc(c.last_date)}</span>` : '',
  ].join('');
  const preview = (c.job_titles || []).slice(0, 4).map((t) => esc(t)).join(' · ');
  const body = open
    ? (jobs
      ? (jobs.length
        ? jobs.map(jobCard).join('')
        : '<div class="job-empty">这家公司在当前筛选下没有岗位。</div>')
      : '<div class="job-empty">正在读取该公司岗位…</div>')
    : '';
  return `
  <div class="co-card${open ? ' open' : ''}">
    <button class="co-head" data-co-toggle="${esc(c.key)}" aria-expanded="${open ? 'true' : 'false'}">
      ${c.logo ? `<img class="co-logo" src="${esc(c.logo)}" alt="" loading="lazy">` : '<span class="co-logo co-initial">' + esc((c.name || '?').slice(0, 2)) + '</span>'}
      <span class="co-main">
        <span class="co-title">${esc(c.name)}<span class="co-count">${c.job_count} 个岗位</span></span>
        <span class="job-tags">${meta}</span>
        ${open ? '' : (preview ? `<span class="co-preview">${preview}</span>` : '')}
      </span>
      ${score}
      <span class="co-chev">${open ? '收起' : '展开'}</span>
    </button>
    ${body}
  </div>`;
}

function renderCompanies() {
  const body = $('#jobsBody');
  renderJobsBack();
  if (!companyState.items.length) {
    body.innerHTML = '<div class="job-empty">没有符合条件的公司。换个学校、来源或关键词试试。</div>';
    $('#jobMore').hidden = true;
    $('#jobsSummary').textContent = `${jobState.school || '全部学校'} · 0 家公司`;
    return;
  }
  const totalJobs = companyState.items.reduce((sum, c) => sum + (c.job_count || 0), 0);
  const scope = companyState.scope && companyState.keys.length
    ? `仅看「${companyState.scope}」下属 ${companyState.keys.length} 家单位 · `
    : '';
  $('#jobsSummary').textContent = scope
    + `${jobState.kind ? jobKindLabel(jobState.kind) : '全部来源'} · ${jobState.school || '全部学校'}`
    + ` · 显示 ${companyState.items.length}/${companyState.total} 家公司（${totalJobs} 个岗位）`
    + (state.rid ? ' · 分数取该公司最高匹配岗' : ' · 打开一份简历后才有匹配分');
  body.innerHTML = companyState.items.map(companyCard).join('');
  $('#jobMore').hidden = companyState.items.length >= companyState.total;
}

/* ---------- 国有企业招聘入口（企业为条目，点击直达企业招聘官网） ---------- */

const portalKey = (p) => p.id || ('n:' + p.name);

async function loadPortals(reset) {
  // 和其它两个视图共用同一个请求序号：切到国企分类时，先前没回来的岗位请求
  // 必须判为过期，否则它晚到一步会把国企列表覆盖成岗位列表
  const { signal, seq } = newJobSignal();
  if (reset) {
    portalState.items = [];
    portalState.editing = '';
  }
  const params = new URLSearchParams({
    limit: '200', offset: String(portalState.items.length),
    q: jobState.q, status: portalState.status,
  });
  if (state.rid) params.set('resume_id', state.rid);
  try {
    const res = await api('/api/portals?' + params.toString(), { signal });
    if (staleJobReply(seq)) return;
    portalState.total = res.total;
    portalState.configured = res.configured || 0;
    portalState.missing = res.missing || 0;
    portalState.jobs = res.jobs || 0;
    portalState.scored = !!res.scored;
    portalState.config = res.config_path || '';
    portalState.items = reset ? res.items : portalState.items.concat(res.items);
    renderPortals();
  } catch (e) {
    if (isAbort(e) || staleJobReply(seq)) return;
    toast('读取国企招聘入口失败：' + apiErrorText(e), true);
  }
}

function portalCard(p) {
  const key = portalKey(p);
  const editing = portalState.editing === key;
  const subNames = (p.companies || []).filter((n) => n !== p.name).slice(0, 2).join('、');
  const campus = !p.has_url && p.job_count > 0;   // 没配官网但有校招岗位：条目落到校园招聘
  const tags = [
    p.has_url
      ? '<span class="job-tag kind-c">已配置招聘链接</span>'
      : `<span class="job-tag kind-p">${campus ? '未配置链接 · 走校园招聘' : '未配置招聘链接'}</span>`,
    p.property ? `<span class="job-tag">${esc(p.property)}</span>` : '',
    p.industry ? `<span class="job-tag">${esc(p.industry)}</span>` : '',
    p.job_count ? `<span class="job-tag">校招岗位 ${p.job_count}</span>` : '<span class="job-tag">岗位库暂无校招岗位</span>',
    p.schools && p.schools.length ? `<span class="job-tag">覆盖 ${p.schools.length} 所学校</span>` : '',
    p.last_date ? `<span class="job-tag">最近发布 ${esc(p.last_date)}</span>` : '',
  ].join('');
  const extra = p.companies && p.companies.length > 1
    ? `<span class="co-preview">含 ${esc(subNames || p.companies[1])} 等 ${p.companies.length} 家单位</span>`
    : '';
  const m = p.match;
  const blocked = m && m.verdict && m.verdict.key === 'blocked';
  const score = m
    ? `<div class="co-score ${jobScoreClass(m.score)}">${blocked ? '—' : m.score}<small>${esc((m.verdict && m.verdict.label) || '')}</small></div>`
    : (portalState.scored ? '<div class="co-score"><small>无岗位</small></div>' : '');
  const bestLine = m && m.title
    ? `<span class="portal-match">最高匹配岗位：${esc(m.title)}</span>`
    : '';
  const hint = p.has_url
    ? ''
    : campus
      ? '<span class="portal-missing">未配置企业招聘官网：点击条目进入校园招聘；也可以补充链接后直达官网。</span>'
      : '<span class="portal-missing">岗位库暂无该校招岗位，也未配置招聘链接：补充链接后本条目直达官网。</span>';
  const openAttr = p.has_url
    ? ` data-portal-open="${esc(p.url)}"`
    : (campus ? ` data-portal-campus="${esc(p.name)}"` : '');
  return `
  <div class="portal-card${p.has_url ? ' has-url' : ''}${campus ? ' to-campus' : ''}${editing ? ' editing' : ''}"${openAttr}>
    <div class="portal-head">
      <span class="co-logo co-initial">${esc((p.name || '?').slice(0, 2))}</span>
      <span class="portal-main">
        <span class="portal-title">${p.has_url
          ? `<a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.name)}</a>`
          : esc(p.name)}</span>
        <span class="job-tags">${tags}</span>
        ${bestLine}
        ${extra}
        ${p.note ? `<span class="portal-note">${esc(p.note)}</span>` : ''}
      </span>
      ${score}
      <span class="portal-actions">
        ${p.has_url
          ? `<a class="btn primary sm" href="${esc(p.url)}" target="_blank" rel="noopener">打开招聘官网</a>
             <button class="btn ghost sm" data-portal-edit="${esc(key)}">改链接</button>`
          : `${campus
              ? `<button class="btn primary sm" data-portal-jobs="${esc(p.name)}" title="切到「按公司」视图查看该校招岗位">查看校园招聘</button>`
              : ''}
             <button class="btn ${campus ? 'ghost' : 'primary'} sm" data-portal-edit="${esc(key)}">补充链接</button>`}
        ${p.has_url && p.job_count
          ? `<button class="btn ghost sm" data-portal-jobs="${esc(p.name)}" title="切到「按公司」视图查看该校招岗位">校招岗位 ${p.job_count}</button>`
          : ''}
      </span>
    </div>
    ${hint ? `<div class="portal-hint-row">${hint}</div>` : ''}
    ${editing ? portalEditor(p) : ''}
  </div>`;
}

function portalEditor(p) {
  return `
  <div class="portal-edit">
    <input class="input" data-portal-url placeholder="https:// 企业招聘官网地址" value="${esc(p.url || '')}">
    <input class="input" data-portal-note placeholder="备注（可选，例如投递方式）" value="${esc(p.note || '')}">
    <button class="btn primary sm" data-portal-save="${esc(p.name)}">保存链接</button>
    ${p.has_url && p.id ? `<button class="btn ghost sm" data-portal-clear="${esc(p.id)}">清除链接</button>` : ''}
    <button class="btn ghost sm" data-portal-cancel="1">取消</button>
    <span class="hint">写入 ${esc(portalState.config || 'config/soe-portals.json')}，保存后立即生效；只接受 http(s) 地址。</span>
  </div>`;
}

function renderPortals() {
  const body = $('#jobsBody');
  renderJobsBack();
  const label = portalState.status === 'linked' ? '已配置链接'
    : portalState.status === 'missing' ? '待补充链接' : '全部国企';
  if (!portalState.items.length) {
    body.innerHTML = '<div class="job-empty">没有符合条件的国有企业。换个关键词，或把筛选切回「全部国企」；岗位库为空时先点「同步岗位数据」。</div>';
    $('#jobMore').hidden = true;
    $('#jobsSummary').textContent = `${label} · 0 家`
      + (jobState.q ? ` · 关键词「${jobState.q}」` : '');
    return;
  }
  $('#jobsSummary').textContent = `${label} · 已配置 ${portalState.configured} 家 / 待补充 ${portalState.missing} 家`
    + ` · 显示 ${portalState.items.length}/${portalState.total} 家`
    + (portalState.jobs ? ` · 覆盖 ${portalState.jobs} 个校招岗位` : '')
    + ' · 已配置的直达官网，未配置的走校园招聘'
    + (portalState.scored ? ' · 已按当前简历排序（取最高分岗）' : ' · 打开一份简历后才有匹配分');
  body.innerHTML = portalState.items.map(portalCard).join('');
  $('#jobMore').hidden = portalState.items.length >= portalState.total;
}

async function savePortalLink(name, card) {
  if (!card) return;
  const url = (card.querySelector('[data-portal-url]') || {}).value || '';
  const note = (card.querySelector('[data-portal-note]') || {}).value || '';
  const btn = card.querySelector('[data-portal-save]');
  if (!url.trim()) { toast('请先填企业招聘页地址', true); return; }
  if (btn) { btn.disabled = true; btn.textContent = '保存中…'; }
  try {
    await api('/api/portals/link', { method: 'POST', body: { name, url: url.trim(), note: note.trim() } });
    portalState.editing = '';
    toast('招聘链接已写入配置，该条目现在直达企业招聘官网');
    await loadPortals(true);
  } catch (e) {
    toast('保存失败：' + apiErrorText(e), true);
    if (btn) { btn.disabled = false; btn.textContent = '保存链接'; }
  }
}

async function clearPortalLink(pid) {
  if (!confirm('清除这个企业的招聘链接？条目会回到「待补充」，配置本身保留。')) return;
  try {
    await api('/api/portals/' + encodeURIComponent(pid) + '/link', { method: 'DELETE' });
    portalState.editing = '';
    toast('已清除招聘链接');
    await loadPortals(true);
  } catch (e) { toast('清除失败：' + apiErrorText(e), true); }
}

// 「找岗位」整块内容的滚动容器：返回时要恢复它的位置，不是 window
const jobsScroller = () => $('#modalJobs .modal-body');

function renderJobsBack() {
  const bar = $('#jobsBack');
  if (!bar) return;
  const from = companyState.fromPortal;
  const show = !!(from && jobState.view === 'companies');
  bar.hidden = !show;
  if (show) {
    $('#jobsBackHint').textContent = (companyState.keys.length && from.name)
      ? `当前只看「${from.name}」下属单位的校园招聘；返回后回到进入前的位置`
      : '返回国有企业入口，回到进入前的位置';
  }
}

// 显式的次级入口：只有用户自己点，才切到学校岗位视图，默认绝不跳过去。
// 传整行而不是企业名：集团行的公司名在岗位库里对不上（「中国建筑集团」没有岗位，
// 岗位挂在 30 多家工程局上），必须按 company_key 限定范围才点得开。
async function openCompanyFor(row) {
  if (!row || !(row.pool_keys || []).length) {
    toast('这家企业暂无校园招聘岗位，可以先补充招聘链接', true);
    return;
  }
  const scroller = jobsScroller();
  // 记下进入前的视图位置与关键词，返回时原样还原（不重新请求，列表高度不变）
  companyState.fromPortal = {
    scroll: scroller ? scroller.scrollTop : 0,
    q: jobState.q,
    name: row.name || '',
  };
  jobState.view = 'companies';
  jobState.q = '';
  $('#jobSearch').value = '';
  companyState.keys = (row.pool_keys || []).slice(0, 200);
  companyState.scope = row.name || '';
  [...$('#jobView').querySelectorAll('.vs-btn')].forEach((b) => b.classList.toggle('on', b.dataset.view === 'companies'));
  syncJobsToolbar();
  await loadJobs(true);
  if (scroller) scroller.scrollTop = 0;
  renderJobsBack();
}

function backToPortals() {
  const from = companyState.fromPortal;
  const scroller = jobsScroller();
  jobState.view = 'portals';
  jobState.q = from ? (from.q || '') : '';
  $('#jobSearch').value = jobState.q;
  companyState.keys = [];
  companyState.scope = '';
  companyState.fromPortal = null;
  portalState.editing = '';
  [...$('#jobView').querySelectorAll('.vs-btn')].forEach((b) => b.classList.toggle('on', b.dataset.view === 'portals'));
  syncJobsToolbar();
  const restore = () => { if (scroller) scroller.scrollTop = from ? from.scroll : 0; };
  if (portalState.items.length) {
    // 用已加载的列表回渲染，避免重新请求导致位置与高度变化
    renderPortals();
    restore();
  } else {
    loadPortals(true).then(restore);
  }
  renderJobsBack();
}

function jobCard(j) {
  const m = j.match;
  const blocked = m && m.verdict && m.verdict.key === 'blocked';
  const isOff = j.kind === '非校内';
  const isCampus = j.kind === '校内';
  const isPast = !!j.past;
  const companyHref = j.event_url || j.job_url || '';
  const companyTitle = isOff ? '打开公告原文' : isCampus ? '打开岗位原页' : '打开宣讲会入口';
  const company = j.company
    ? (companyHref
      ? `<a class="job-company" href="${esc(companyHref)}" target="_blank" rel="noopener" title="${companyTitle}">${esc(j.company)}</a>`
      : esc(j.company))
    : '未标注企业';
  const score = m
    ? `<div class="job-score ${jobScoreClass(m.score)}">${blocked ? '—' : m.score}<small>${esc((m.verdict && m.verdict.label) || '')}</small></div>`
    : '<div class="job-score"><small>未评分</small></div>';
  const degreeBoost = m && m.degree_bonus && !blocked
    ? `<span class="job-tag hot" title="岗位学历门槛与简历层次匹配，排序时加分；不代表录用概率">${esc(m.degree_label)}</span>`
    : '';
  const tags = [
    `<span class="job-tag ${isCampus ? 'kind-c' : isOff ? 'kind-o' : isPast ? 'kind-p' : 'kind-x'}">${isCampus ? '校内岗位' : isOff ? '非校内' : isPast ? '已结束宣讲会' : '宣讲会'}</span>`,
    j.degree ? `<span class="job-tag">${esc(j.degree)}</span>` : '',
    degreeBoost,
    j.salary ? `<span class="job-tag">${esc(j.salary)}</span>` : '',
    j.city ? `<span class="job-tag">${esc(j.city)}</span>` : '',
    j.headcount ? `<span class="job-tag">招 ${esc(j.headcount)} 人</span>` : '',
    j.has_detail ? '<span class="job-tag hot">有职责原文</span>' : '<span class="job-tag">仅摘要</span>',
  ].join('');
  const gates = m && m.gates && m.gates.length
    ? `<div class="job-gates">${m.gates.map((g) => `
        <span class="g-${esc(g.status)}" title="${esc(g.note || '')}">
          ${g.status === 'pass' ? '✓' : g.status === 'fail' ? '✕' : '?'} ${esc(g.name)}：${esc(g.requirement || '')}
        </span>`).join('')}</div>`
    : '';
  // 岗位数据缺项时不给正分也不给零分，这里把「几个维度真有数据」说清楚，避免把排序分当录用概率
  const coverage = m && m.coverage && m.coverage.percent < 100
    ? `<div class="job-coverage">该岗位 ${m.coverage.known}/${m.coverage.total} 个维度有数据，分数仅供参考</div>`
    : '';
  const sub = (isOff
    ? [j.school, j.date ? `发布 ${j.date}` : '', j.city]
    : isCampus
      ? [j.school, j.date ? `发布 ${j.date}` : '', j.city]
      : [j.school, [j.date, j.time].filter(Boolean).join(' '), j.loc]
  ).filter(Boolean).map(esc).join(' · ');
  const rec = applicationOfJob(j);
  const recStatus = rec ? (rec.status || '已投递') : '';
  const isIntent = recStatus === '意向';
  const addBtn = rec
    ? `<button class="btn sm app-add" disabled title="已在投递库：${esc(recStatus)}">${isIntent ? '★ 意向' : '✓ 已保存'}</button>`
    : `<button class="btn sm app-add" data-app-job="${j.id}" title="保存到投递库">＋ 投递库</button>
       <button class="btn sm app-intent" data-intent-job="${j.id}" title="还没投，先收藏成意向">☆ 意向</button>`;
  return `
  <div class="job-card">
    <div class="job-head">
      <div class="job-title">${esc(j.title)}</div>
      ${score}
    </div>
    <div class="job-sub">${company} · ${sub}</div>
    <div class="job-tags">${tags}</div>
    ${j.majors ? `<div class="job-majors">需求专业：${esc(j.majors)}</div>` : ''}
    ${gates}
    ${coverage}
    <div class="job-actions">
      <button class="btn primary sm" data-jd="${j.id}">用这份 JD 去分析</button>
      ${addBtn}
      ${isOff
        ? (j.event_url ? `<a href="${esc(j.event_url)}" target="_blank" rel="noopener">公告原文</a>` : '')
        : isCampus
          ? (j.job_url ? `<a href="${esc(j.job_url)}" target="_blank" rel="noopener">岗位原页</a>` : '')
          : (j.event_url ? `<a href="${esc(j.event_url)}" target="_blank" rel="noopener">宣讲会详情</a>` : '')}
      ${j.job_url && j.job_url !== j.event_url ? `<a href="${esc(j.job_url)}" target="_blank" rel="noopener">岗位原页</a>` : ''}
    </div>
  </div>`;
}

function renderJobs() {
  const body = $('#jobsBody');
  renderJobsBack();
  if (!jobState.items.length) {
    body.innerHTML = '<div class="job-empty">没有符合条件的岗位。换个学校或关键词试试；「已结束宣讲会」只显示开场时间已过的场次。整个岗位池为空时，点右上「同步岗位数据」从爬虫的 jobs.json 导入。</div>';
    $('#jobMore').hidden = true;
    $('#jobsSummary').textContent = `${jobState.school || '全部学校'} · 0 个岗位`
      + (jobState.q ? ` · 关键词「${jobState.q}」` : '');
    return;
  }
  const sortNote = !state.rid
    ? '按最新优先排序'
    : (jobState.sort === 'score' ? '已按匹配分排序' : '已按最新优先排序（同日按匹配分）');
  const head = `${jobState.kind ? jobKindLabel(jobState.kind) : '全部来源'} · ${jobState.school || '全部学校'} · 显示 ${jobState.items.length}/${jobState.total} 个岗位`
    + ' · ' + sortNote
    + (!state.rid ? ' · 打开一份简历后才有匹配分' : '');
  $('#jobsSummary').textContent = head;
  body.innerHTML = jobState.items.map(jobCard).join('');
  $('#jobMore').hidden = jobState.items.length >= jobState.total;
}

async function useJobJd(id) {
  try {
    const res = await api('/api/jobs/jd', { method: 'POST', body: { id: +id } });
    $('#modalJobs').hidden = true;
    $('#jdInput').value = res.jd;
    if (state.rid) localStorage.setItem(`rw.jd.${state.rid}`, res.jd);
    state.currentJob = res;
    renderJdSource();
    toast(`已填入「${res.title}」的 JD`);
    $('#jdInput').scrollIntoView({ behavior: 'smooth', block: 'center' });
    if (state.rid) await analyze();
  } catch (e) { toast('读取岗位 JD 失败：' + e.message, true); }
}

$('#btnJobs').addEventListener('click', openJobs);

$('#jobSchool').addEventListener('change', (e) => {
  jobState.school = e.target.value;
  loadJobs(true);
});

$('#jobKind').addEventListener('change', (e) => {
  jobState.kind = e.target.value;
  jobState.school = '';
  $('#jobSchool').value = '';
  refreshJobsMeta();
  loadJobs(true);
});

$('#jobSort').addEventListener('change', (e) => {
  jobState.sort = e.target.value === 'score' ? 'score' : 'fresh';
  const scroller = jobsScroller();
  loadJobs(true).then(() => { if (scroller) scroller.scrollTop = 0; });
});

$('#jobRandom').addEventListener('click', () => {
  const list = ((jobState.meta && jobState.meta.schools) || []).filter((s) => jobSchoolCount(s) > 0);
  if (!list.length) { toast('岗位库是空的，先同步', true); return; }
  const pick = list[Math.floor(Math.random() * list.length)].school;
  $('#jobSchool').value = pick;
  jobState.school = pick;
  loadJobs(true);
});

$('#jobView').addEventListener('click', (e) => {
  const btn = e.target.closest('[data-view]');
  if (!btn || btn.dataset.view === jobState.view) return;
  jobState.view = btn.dataset.view;
  // 手动切换视图即退出「只看某家国企」的限定范围，也不再显示返回条
  companyState.keys = [];
  companyState.scope = '';
  companyState.fromPortal = null;
  [...$('#jobView').querySelectorAll('.vs-btn')].forEach((b) => b.classList.toggle('on', b === btn));
  syncJobsToolbar();
  renderJobsBack();
  loadJobs(true);
});

$('#btnJobsBack').addEventListener('click', backToPortals);

$('#portalFilter').addEventListener('change', (e) => {
  portalState.status = e.target.value;
  loadJobs(true);
});

$('#jobSearch').addEventListener('input', (e) => {
  clearTimeout(jobState.timer);
  const value = e.target.value.trim();
  jobState.timer = setTimeout(() => {
    jobState.q = value;
    // 手动输入关键词视为新的检索，不再限定在某家国企的下属单位里
    companyState.keys = [];
    companyState.scope = '';
    loadJobs(true);
  }, 320);
});

$('#jobMore').addEventListener('click', () => loadJobs(false));

$('#jobSync').addEventListener('click', async () => {
  const btn = $('#jobSync');
  btn.disabled = true;
  btn.textContent = '同步中…';
  try {
    const r = await api('/api/jobs/sync', { method: 'POST' });
    const kinds = r.kinds || {};
    const x = kinds['宣讲会'] || {};
    const c = kinds['校内'] || {};
    const o = kinds['非校内'] || {};
    toast(`已导入：宣讲会 ${x.jobs || 0} 个岗位（${x.events || 0} 场，其中已结束 ${x.events_past || 0} 场 / ${x.past || 0} 个岗位）`
      + `、校内岗位 ${c.jobs || 0} 个、非校内 ${o.jobs || 0} 个岗位`);
    await refreshJobsMeta();
    await loadJobs(true);
  } catch (e) {
    toast('同步失败：' + e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = '同步岗位数据';
  }
});

$('#jobsBody').addEventListener('click', (e) => {
  // 国企入口：所有交互先于「整卡跳转」判断，否则点保存会把页面带走
  const portalEdit = e.target.closest('[data-portal-edit]');
  if (portalEdit) {
    portalState.editing = portalEdit.dataset.portalEdit;
    renderPortals();
    const input = $('#jobsBody .portal-card.editing [data-portal-url]');
    if (input) input.focus();
    return;
  }
  const portalSave = e.target.closest('[data-portal-save]');
  if (portalSave) {
    savePortalLink(portalSave.dataset.portalSave, portalSave.closest('.portal-card'));
    return;
  }
  const portalClear = e.target.closest('[data-portal-clear]');
  if (portalClear) { clearPortalLink(portalClear.dataset.portalClear); return; }
  const portalCancel = e.target.closest('[data-portal-cancel]');
  if (portalCancel) { portalState.editing = ''; renderPortals(); return; }
  const portalJobs = e.target.closest('[data-portal-jobs]');
  if (portalJobs) {
    const row = portalState.items.find((p) => p.name === portalJobs.dataset.portalJobs);
    if (row) openCompanyFor(row);
    return;
  }
  const portalOpen = e.target.closest('[data-portal-open]');
  if (portalOpen && !e.target.closest('a, button, input, .portal-edit')) {
    window.open(portalOpen.dataset.portalOpen, '_blank', 'noopener');
    return;
  }
  // 没配招聘链接的条目：整卡点击落到校园招聘（按公司），不从校外门户绕
  const portalCampus = e.target.closest('[data-portal-campus]');
  if (portalCampus && !e.target.closest('a, button, input, .portal-edit')) {
    const row = portalState.items.find((p) => p.name === portalCampus.dataset.portalCampus);
    if (row) openCompanyFor(row);
    return;
  }

  const co = e.target.closest('[data-co-toggle]');
  if (co) {
    const key = co.dataset.coToggle;
    if (companyState.expanded.has(key)) {
      companyState.expanded.delete(key);
      renderCompanies();
    } else {
      companyState.expanded.add(key);
      renderCompanies();
      if (!companyState.jobs.has(key)) loadCompanyJobs(key);
    }
    return;
  }
  const add = e.target.closest('[data-app-job]');
  if (add) { recordApplication(add.dataset.appJob, add, '已投递'); return; }
  const intent = e.target.closest('[data-intent-job]');
  if (intent) { recordApplication(intent.dataset.intentJob, intent, '意向'); return; }
  const btn = e.target.closest('[data-jd]');
  if (btn) useJobJd(btn.dataset.jd);
});

$('#jobsBody').addEventListener('keydown', (e) => {
  if (e.key !== 'Enter') return;
  const field = e.target.closest('[data-portal-url], [data-portal-note]');
  if (!field) return;
  e.preventDefault();
  const btn = field.closest('.portal-card') && field.closest('.portal-card').querySelector('[data-portal-save]');
  if (btn) btn.click();
});

$('#btnAddApplication').addEventListener('click', openJobs);
$('#btnApplications').addEventListener('click', openApplications);

$('#btnSaveApplication').addEventListener('click', () => {
  if (state.currentJob) recordApplication(state.currentJob.id, $('#btnSaveApplication'));
});

function bindApplicationList(list) {
  if (!list) return;
  list.addEventListener('change', (e) => {
    const sel = e.target.closest('[data-app-status]');
    if (sel) updateApplicationStatus(sel.dataset.appStatus, sel.value);
  });
  list.addEventListener('click', (e) => {
    const del = e.target.closest('[data-app-del]');
    if (del) removeApplication(del.dataset.appDel);
  });
}

bindApplicationList($('#applicationList'));
bindApplicationList($('#appModalList'));

$('#appKind').addEventListener('change', (e) => {
  appState.kind = e.target.value;
  renderApplications();
});
$('#appStatusFilter').addEventListener('change', (e) => {
  appState.status = e.target.value;
  renderApplications();
});
$('#btnExportApps').addEventListener('click', () => {
  if (!appState.items.length) { toast('投递库是空的，先加一条再导出', true); return; }
  toast('正在导出 Excel…');
  window.location.href = '/api/applications/export';
});

window.addEventListener('message', (event) => {
  if (event.source !== window) return;
  const data = event.data;
  if (!data || data.source !== TATA_SOURCE) return;
  if (data.type === 'tata-link-ready') {
    tataBridgeReady = true;
    updateTataBridgeState();
  }
});

bindEvents();
boot();

/* ---------------- 参考版外壳交互（独立于既有业务流程） ---------------- */
(function initShell() {
  const root = document.documentElement;
  const THEME_KEY = 'rw.theme';
  const setTheme = (theme) => {
    root.dataset.theme = theme;
    try { localStorage.setItem(THEME_KEY, theme); } catch (_) { /* 忽略隐私模式限制 */ }
    const btn = $('#themeToggle');
    if (btn) {
      btn.innerHTML = `<svg class="ic"><use href="#i-${theme === 'dark' ? 'sun' : 'moon'}"/></svg>`;
      btn.setAttribute('aria-label', theme === 'dark' ? '切换到浅色主题' : '切换到深色主题');
    }
  };
  let theme = 'light';
  try { theme = localStorage.getItem(THEME_KEY) || 'light'; } catch (_) { /* 忽略 */ }
  setTheme(theme);
  const themeBtn = $('#themeToggle');
  if (themeBtn) themeBtn.addEventListener('click', () => setTheme(root.dataset.theme === 'dark' ? 'light' : 'dark'));

  const RAIL_KEY = 'rw.railCollapsed';
  const applyCollapse = (on) => {
    document.body.classList.toggle('rail-collapsed', on);
    try { localStorage.setItem(RAIL_KEY, on ? '1' : '0'); } catch (_) { /* 忽略 */ }
  };
  let collapsed = false;
  try { collapsed = localStorage.getItem(RAIL_KEY) === '1'; } catch (_) { /* 忽略 */ }
  if (collapsed) applyCollapse(true);
  const collapseBtn = $('#btnCollapse');
  if (collapseBtn) collapseBtn.addEventListener('click', () => applyCollapse(!document.body.classList.contains('rail-collapsed')));

  $$('[data-click]').forEach((b) => b.addEventListener('click', () => {
    const target = $(b.dataset.click);
    if (target && !target.disabled) target.click();
  }));

  /* 命令面板 */
  const palette = $('#palette');
  const input = $('#paletteInput');
  const list = $('#paletteList');
  const items = list ? $$('#paletteList li') : [];
  let filtered = items.slice();
  let cursor = 0;

  const closePalette = () => {
    if (!palette) return;
    palette.hidden = true;
    if (input) input.value = '';
    items.forEach((li) => { li.hidden = false; li.classList.remove('is-on'); });
    filtered = items.slice();
    cursor = 0;
  };
  const highlight = () => {
    filtered.forEach((li, i) => li.classList.toggle('is-on', i === cursor));
    const on = filtered[cursor];
    if (on && on.scrollIntoView) on.scrollIntoView({ block: 'nearest' });
  };
  const needsResume = (id) => {
    const btn = $(id);
    if (btn && btn.disabled) { toast('请先打开一份简历', true); return true; }
    return false;
  };
  const runCmd = (cmd) => {
    closePalette();
    switch (cmd) {
      case 'library': $('#btnLibrary').click(); break;
      case 'apps': $('#btnApplications').click(); break;
      case 'jobs': $('#btnJobs').click(); break;
      case 'layout': if (!needsResume('#btnLayout')) $('#btnLayout').click(); break;
      case 'design': if (!needsResume('#btnDesign')) $('#btnDesign').click(); break;
      case 'online': if (!needsResume('#btnOnline')) $('#btnOnline').click(); break;
      case 'preview': if (!needsResume('#btnPreview')) $('#btnPreview').click(); break;
      case 'export': if (!needsResume('#btnExport')) exportDocx(); break;
      case 'snapshot': {
        const tab = $('.rail-tab[data-rail-tab="versions"]');
        if (tab) tab.click();
        if (!needsResume('#btnSnapshot')) $('#btnSnapshot').click();
        break;
      }
      case 'theme': $('#themeToggle').click(); break;
      case 'upload': $('#fileInput').click(); break;
      case 'blank': $('#btnBlank').click(); break;
      default: break;
    }
  };
  const openPalette = () => {
    if (!palette) return;
    palette.hidden = false;
    if (input) { input.value = ''; input.focus(); }
    items.forEach((li) => { li.hidden = false; li.classList.remove('is-on'); });
    filtered = items.slice();
    cursor = 0;
    highlight();
  };
  const trigger = $('#searchTrigger');
  if (trigger) trigger.addEventListener('click', openPalette);
  $$('[data-close-palette]').forEach((el) => el.addEventListener('click', closePalette));
  if (input) {
    input.addEventListener('input', () => {
      const q = input.value.trim().toLowerCase();
      filtered = items.filter((li) => !q || (li.textContent || '').toLowerCase().includes(q));
      cursor = 0;
      items.forEach((li) => { li.hidden = true; li.classList.remove('is-on'); });
      filtered.forEach((li) => { li.hidden = false; });
      highlight();
    });
    input.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown') { e.preventDefault(); cursor = Math.min(cursor + 1, Math.max(0, filtered.length - 1)); highlight(); }
      if (e.key === 'ArrowUp') { e.preventDefault(); cursor = Math.max(cursor - 1, 0); highlight(); }
      if (e.key === 'Enter') { e.preventDefault(); const li = filtered[cursor]; if (li) runCmd(li.dataset.cmd); }
      if (e.key === 'Escape') { e.preventDefault(); closePalette(); }
    });
  }
  if (list) {
    list.addEventListener('click', (e) => {
      const li = e.target.closest('li[data-cmd]');
      if (li) runCmd(li.dataset.cmd);
    });
  }
  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      if (palette && !palette.hidden) closePalette(); else openPalette();
    }
    if (e.key === 'Escape' && palette && !palette.hidden) closePalette();
  });
})();
