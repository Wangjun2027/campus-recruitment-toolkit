/* 简历工作台 · 视觉参考版 —— 纯前端交互演示，无后端依赖 */
(() => {
  'use strict';

  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const RING_C = 326.7;
  const CIRC = 2 * Math.PI * 52;

  /* ---------------- 基础工具 ---------------- */
  const toast = (msg, opts = {}) => {
    const box = $('#toasts');
    while (box.children.length >= 3) box.firstElementChild.remove();
    const el = document.createElement('div');
    el.className = 'toast' + (opts.warn ? ' is-warn' : '');
    el.innerHTML = `<svg class="ic"><use href="#${opts.warn ? 'i-target' : 'i-check'}"/></svg><span>${msg}</span>`;
    if (opts.action) {
      const b = document.createElement('button');
      b.textContent = opts.action.label;
      b.addEventListener('click', () => { opts.action.run(); dismiss(); });
      el.appendChild(b);
    }
    box.appendChild(el);
    const dismiss = () => {
      el.classList.add('is-out');
      setTimeout(() => el.remove(), 220);
    };
    setTimeout(dismiss, opts.duration || 3200);
  };
  window.__toast = toast;

  const countUp = (el, target, dur = 720) => {
    const start = performance.now();
    const from = Number(el.textContent) || 0;
    const tick = (now) => {
      const p = Math.min(1, (now - start) / dur);
      const eased = 1 - Math.pow(1 - p, 3);
      el.textContent = Math.round(from + (target - from) * eased);
      if (p < 1) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  };

  const setSaved = (txt, busy) => {
    const chip = $('#saveChip');
    chip.classList.toggle('is-busy', !!busy);
    chip.querySelector('span').textContent = txt;
  };

  const nowHM = () => {
    const d = new Date();
    return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  };

  /* ---------------- 主题 ---------------- */
  const themeToggle = $('#themeToggle');
  const applyTheme = (t) => {
    document.documentElement.setAttribute('data-theme', t);
    themeToggle.innerHTML = `<svg class="ic"><use href="#${t === 'dark' ? 'i-sun' : 'i-moon'}"/></svg>`;
  };
  const savedTheme = localStorage.getItem('rw-theme');
  applyTheme(savedTheme || 'light');
  themeToggle.addEventListener('click', () => {
    const next = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    applyTheme(next);
    localStorage.setItem('rw-theme', next);
    toast(next === 'dark' ? '已切换到深色主题' : '已切换到浅色主题');
  });

  /* ---------------- 导航 / 视图 ---------------- */
  const META = {
    editor: ['工作区', '简历编辑'],
    library: ['工作区', '简历库'],
    board: ['工作区', '投递看板'],
    jobs: ['求职', '岗位发现'],
    style: ['输出', '排版与样式'],
  };

  const go = (name) => {
    if (!META[name]) return;
    $$('.view').forEach(v => {
      const on = v.dataset.view === name;
      v.hidden = !on;
      v.classList.toggle('is-active', on);
    });
    $$('.nav-item[data-nav]').forEach(n => n.classList.toggle('is-active', n.dataset.nav === name));
    $('#crumb').innerHTML = `<span>${META[name][0]}</span><i>/</i><strong>${META[name][1]}</strong>`;
    if (location.hash !== '#' + name) history.replaceState(null, '', '#' + name);
    window.scrollTo({ top: 0, behavior: 'smooth' });
    closePalette();
  };

  $$('[data-nav]').forEach(el => {
    el.addEventListener('click', (e) => {
      e.preventDefault();
      go(el.dataset.nav);
    });
  });
  $$('[data-nav-jump]').forEach(el => el.addEventListener('click', () => go(el.dataset.navJump)));

  // 收起导航
  const collapsed = localStorage.getItem('rw-rail') === '1';
  if (collapsed) document.body.classList.add('rail-collapsed');
  $('#btnCollapse').addEventListener('click', () => {
    document.body.classList.toggle('rail-collapsed');
    localStorage.setItem('rw-rail', document.body.classList.contains('rail-collapsed') ? '1' : '0');
  });

  // 折叠态提示文案
  $$('.nav-item').forEach(n => {
    const t = n.querySelector('span')?.textContent;
    if (t) n.title = t;
  });

  /* ---------------- 通用 toast 触发器 ---------------- */
  $$('[data-toast]').forEach(el => {
    el.addEventListener('click', () => toast(el.dataset.toast));
  });

  /* ---------------- 右栏标签 ---------------- */
  const setTab = (name) => {
    $$('[data-tab-btn]').forEach(b => {
      const on = b.dataset.tabBtn === name;
      b.classList.toggle('is-active', on);
      b.setAttribute('aria-selected', String(on));
    });
    $$('[data-tab-pane]').forEach(p => { p.hidden = p.dataset.tabPane !== name; });
  };
  $$('[data-tab-btn]').forEach(b => b.addEventListener('click', () => setTab(b.dataset.tabBtn)));
  $$('[data-tab-jump]').forEach(b => b.addEventListener('click', () => setTab(b.dataset.tabJump)));

  /* ---------------- 章节折叠 ---------------- */
  $$('.sec-toggle').forEach(btn => {
    btn.addEventListener('click', () => btn.closest('.sec').classList.toggle('is-collapsed'));
  });
  const expandAll = $('#btnExpandAll');
  expandAll.addEventListener('click', () => {
    const secs = $$('.sec');
    const anyCollapsed = secs.some(s => s.classList.contains('is-collapsed'));
    secs.forEach(s => s.classList.toggle('is-collapsed', !anyCollapsed));
    expandAll.textContent = anyCollapsed ? '全部折叠' : '全部展开';
    toast(anyCollapsed ? '已展开全部章节' : '已折叠全部章节');
  });
  $('#btnAddSection').addEventListener('click', () => toast('添加章节：可从「教育 / 实习 / 项目 / 技能」中选择'));
  $('#addSectionBig').addEventListener('click', () => toast('添加章节：可从「教育 / 实习 / 项目 / 技能」中选择'));

  /* ---------------- 章节拖拽排序 ---------------- */
  const list = $('#sectionList');
  let dragEl = null;
  $$('.sec', list).forEach(sec => {
    sec.addEventListener('dragstart', (e) => {
      dragEl = sec;
      sec.classList.add('is-dragging');
      e.dataTransfer.effectAllowed = 'move';
      try { e.dataTransfer.setData('text/plain', sec.dataset.key); } catch (_) {}
    });
    sec.addEventListener('dragend', () => {
      sec.classList.remove('is-dragging');
      $$('.sec', list).forEach(s => s.classList.remove('drop-target'));
      dragEl = null;
    });
    sec.addEventListener('dragover', (e) => {
      if (!dragEl || dragEl === sec) return;
      e.preventDefault();
      sec.classList.add('drop-target');
    });
    sec.addEventListener('dragleave', () => sec.classList.remove('drop-target'));
    sec.addEventListener('drop', (e) => {
      e.preventDefault();
      sec.classList.remove('drop-target');
      if (!dragEl || dragEl === sec) return;
      const rect = sec.getBoundingClientRect();
      const after = e.clientY > rect.top + rect.height / 2;
      list.insertBefore(dragEl, after ? sec.nextElementSibling : sec);
      toast('章节顺序已调整，保存后立即生效');
    });
  });

  /* ---------------- 要点选择 / 改写 ---------------- */
  const selState = { el: null, text: '', key: '', from: '' };
  const btnSuggest = $('#btnSuggest');
  const selEmpty = $('#selEmpty');
  const selBox = $('#selBox');
  const suggestBox = $('#suggestBox');

  $$('.bullet').forEach(b => {
    b.addEventListener('click', (e) => {
      if (e.target.closest('.bullet-act')) return;
      selectBullet(b);
    });
    const act = b.querySelector('.bullet-act');
    if (act) act.addEventListener('click', (e) => {
      e.stopPropagation();
      selectBullet(b);
      setTab('rewrite');
      setTimeout(() => btnSuggest.focus(), 60);
    });
  });

  function selectBullet(b) {
    $$('.bullet').forEach(x => x.classList.remove('is-sel'));
    b.classList.add('is-sel');
    selState.el = b;
    selState.text = b.dataset.text || b.querySelector('span').textContent;
    if (!b.dataset.rwkey) b.dataset.rwkey = selState.text;
    selState.key = b.dataset.rwkey;
    const sec = b.closest('.sec');
    const secName = sec?.querySelector('.sec-title h3')?.textContent || '简历';
    const ent = b.closest('.entry')?.querySelector('.entry-top h4')?.textContent || '';
    selState.from = `${secName} · ${ent}`.trim();
    $('#selText').textContent = selState.text;
    $('#selFrom').textContent = selState.from;
    selEmpty.hidden = true;
    selBox.hidden = false;
    btnSuggest.disabled = false;
    suggestBox.hidden = true;
    setTab('rewrite');
  }

  /* 每条要点各自的改写候选：避免出现「选中教育经历却给实习建议」的错配 */
  const REWRITE_RULES = [
    { test: /GPA 3\.8/, list: [
      'GPA 3.8/4.0（专业前 5%），连续三年获校一等奖学金；数据结构、数据库、统计学等核心课程平均 92 分',
      '专业排名 6/128（前 5%），GPA 3.8/4.0；连续三年校一等奖学金，核心课程全部 90 分以上',
    ] },
    { test: /主修：/, list: [
      '主修数据结构、数据库原理、统计学与用户研究，辅修心理学 12 学分，课程项目均以数据结论交付',
      '系统学习数据结构、数据库原理、统计学与用户研究，辅修心理学 12 学分，能独立完成从取数到结论的分析闭环',
    ] },
    { test: /巨量引擎/, list: [
      '独立负责巨量引擎 2 个行业（教育、本地生活）客户的投放复盘，用 SQL + 自动化看板搭建 12 张周报，把每周 6 小时的重复统计压缩到 40 分钟，复盘方法被 3 个行业组复用',
      '面向 2 个行业客户搭建 12 张投放复盘看板，沉淀 SQL 取数与异常归因模板，周均节省 6 小时人工统计，报表被 3 个小组直接复用',
      '负责 2 个行业客户的投放数据分析，主导 12 张自动化看板从 0 到 1 落地，人工统计时长每周减少 6 小时，并输出可复用的复盘模板',
    ] },
    { test: /素材冷启动/, list: [
      '主导「素材冷启动」A/B 实验：用 SQL 圈选 4.2 万条曝光样本，首日 CTR 从 2.1% 提升到 3.4%，结论被 3 个行业组复用',
      '设计并落地「素材冷启动」A/B 实验，实验组首日 CTR 提升 1.3 个百分点（2.1% → 3.4%），方法论推广到 3 个行业组',
    ] },
    { test: /28 页运营 SOP/, list: [
      '把开户、审核、跑量 3 个环节沉淀为 28 页 SOP 和 6 张检查清单，新人独立上手周期从 3 周缩短到 11 天',
      '梳理开户、审核、跑量全流程，输出 28 页运营 SOP，新人上手周期缩短 40%，同类问题重复率下降 30%',
    ] },
    { test: /6 家代理商/, list: [
      '对接 6 家代理商，拆解开户到投放的 9 个卡点并推动产品化，平均开户时长从 3 天压缩到 1.5 天',
      '负责 6 家代理商的日常对接，定位开户到投放的 9 个效率卡点，推动 2 项流程改造，开户时长缩短 50%',
    ] },
    { test: /5 个 2000\+ 人用户社群/, list: [
      '维护 5 个 2000+ 人用户社群，设计 4 轮分层召回活动，月活回升 18%，活动成本降低 22%',
      '运营 5 个 2000+ 人社群，按活跃度分层设计 4 轮召回活动，月活回升 18%，召回成本下降 22%',
    ] },
    { test: /30 万条行为日志/, list: [
      '用 SQL 拉取 30 万条行为日志做漏斗归因，定位 3 个流失节点，输出 4 类人群的分层运营策略',
      '基于 30 万条行为日志搭建流失漏斗，用 SQL 定位 3 个关键流失节点，产出覆盖 4 类人群的分层策略',
    ] },
    { test: /社群分层标签体系/, list: [
      '搭建社群分层标签体系，高价值用户识别准确率 82%，复购活动转化率提升 12%',
      '设计社群分层标签（活跃 / 付费 / 内容偏好），高价值用户识别准确率 82%，带动复购转化率提升 12%',
    ] },
    { test: /校园宣讲会信息聚合工具/, list: [
      '从 0 搭建校园宣讲会聚合小程序，覆盖 12 所高校、4,300 名用户，次周留存 41%',
      '独立完成「校招情报站」小程序从 0 到 1，覆盖 12 所高校、4,300 名用户，次周留存 41%',
    ] },
    { test: /订阅 \+ 提醒/, list: [
      '设计「订阅 + 提醒」核心链路并推动 3 次迭代，用户日均打开 2.7 次，提醒点击率提升 11%',
      '主导「订阅 + 提醒」功能设计与 3 次版本迭代，用户日均打开 2.7 次，提醒点击率提升 11%',
    ] },
    { test: /埋点数据/, list: [
      '每周复盘埋点数据，把「宣讲会提醒」点击率从 18% 优化到 29%，无效推送减少 35%',
      '建立埋点周报机制，优化「宣讲会提醒」文案与发送时机，点击率从 18% 提升到 29%，无效推送减少 35%',
    ] },
    { test: /12 所高校地推/, list: [
      '用微信群 + 问卷完成 12 所高校地推，单校获客成本控制在 0.8 元，转化率高于大盘 6 个百分点',
      '策划 12 所高校的社群地推，以问卷 + 微信群完成冷启动，单校获客成本 0.8 元，转化率高于大盘 6 个百分点',
    ] },
    { test: /校级公众号/, list: [
      '带 8 人小组运营校级公众号，策划 6 场校园活动，单篇最高阅读 1.2 万，一年涨粉 3,400',
      '管理 8 人内容小组，运营校级公众号并策划 6 场活动，单篇最高阅读 1.2 万，一年涨粉 3,400',
    ] },
    { test: /校级招聘会物料/, list: [
      '统筹 2 场校级招聘会的物料与 40 名志愿者排班，服务 60+ 家企业，现场零事故',
      '负责 2 场校级招聘会的物料、场地与 40 名志愿者排班，服务 60+ 家企业，现场零事故',
    ] },
  ];

  let currentList = [];
  let sugIdx = 0;

  // 只给数字/量化结果和关键工具加高亮，最多 4 处，避免满屏 mark
  const markSuggest = (text) => {
    let n = 0;
    return text.replace(
      /(SQL|A\/B 实验|自动化|分层|漏斗|\d+(?:\.\d+)?\s*(?:%|个百分点|天|小时|分钟|周|张|所|名|家|个|轮|次|页|元))/g,
      (m) => (n++ < 4 ? `<mark>${m}</mark>` : m)
    );
  };

  const renderSuggestion = (i) => {
    $('#suggestText').innerHTML = markSuggest(currentList[i % currentList.length]);
  };

  const generate = () => {
    if (!selState.el) return;
    suggestBox.hidden = true;
    btnSuggest.disabled = true;
    btnSuggest.innerHTML = '<svg class="ic spin"><use href="#i-refresh"/></svg>正在生成…';
    setTimeout(() => {
      const rule = REWRITE_RULES.find(r => r.test.test(selState.key));
      currentList = rule ? rule.list : [selState.text];
      sugIdx = 0;
      btnSuggest.disabled = false;
      btnSuggest.innerHTML = '<svg class="ic"><use href="#i-spark"/></svg>重新生成建议';
      renderSuggestion(0);
      suggestBox.hidden = false;
      setSaved('已保存 · ' + nowHM(), false);
      toast('已生成改写候选，请核对数字');
    }, 1050);
  };
  btnSuggest.addEventListener('click', generate);
  $('#btnRegen').addEventListener('click', () => {
    if (currentList.length < 2) { toast('该要点只有 1 条候选'); return; }
    sugIdx += 1;
    renderSuggestion(sugIdx);
    toast(`已换一条（${sugIdx % currentList.length + 1}/${currentList.length}）`);
  });
  $('#btnIgnore').addEventListener('click', () => {
    suggestBox.hidden = true;
    toast('已忽略这条建议');
  });
  $('#btnApply').addEventListener('click', () => {
    if (!selState.el) return;
    const span = selState.el.querySelector('span');
    const prevText = span.textContent;
    const nextText = currentList[sugIdx % currentList.length];
    span.textContent = nextText;
    selState.el.dataset.text = nextText;
    $('#selText').textContent = nextText;
    suggestBox.hidden = true;
    setSaved('已保存 · ' + nowHM(), false);
    toast('已采用建议，内容已更新', {
      action: {
        label: '撤销',
        run: () => {
          span.textContent = prevText;
          selState.el.dataset.text = prevText;
          $('#selText').textContent = prevText;
          toast('已撤销改写');
        },
      },
      duration: 5000,
    });
  });

  /* ---------------- 匹配分析 ---------------- */
  const ring = $('#scoreRing');
  const setRing = (v) => {
    ring.style.strokeDashoffset = String(326.7 * (1 - v / 100));
    countUp($('#scoreNum'), v);
  };
  ring.style.strokeDasharray = String(CIRC);
  ring.style.strokeDashoffset = String(CIRC);

  const BAR_TARGETS = [
    [88, '关键词覆盖'],
    [82, '经历相关度'],
    [92, '学历与专业'],
    [74, '城市与到岗'],
  ];

  const animateBars = () => {
    $$('.bar-row', $('#bars')).forEach((row, i) => {
      const fill = row.querySelector('i');
      const label = row.querySelector('b');
      const [v] = BAR_TARGETS[i];
      fill.style.setProperty('--v', '0%');
      label.textContent = '0%';
      label.textContent = v + '%';
      setTimeout(() => {
        fill.style.setProperty('--v', v + '%');
      }, 80 + i * 70);
    });
  };

  const renderKeywords = () => {
    const cloud = $('.kw-cloud');
    const hits = ['数据分析', 'A/B 实验', 'SQL', '用户分层', '商业化投放'];
    const miss = ['ROI 优化', '跨部门协同'];
    cloud.innerHTML = hits.map(t => `<span class="kw hit">${t}<svg class="ic"><use href="#i-check"/></svg></span>`)
      .concat(miss.map(t => `<span class="kw miss">${t}</span>`)).join('');
    $$('.kw', cloud).forEach((el, i) => {
      el.style.animation = `rise .34s ${i * 0.035}s cubic-bezier(.2,.8,.2,1) both`;
    });
  };

  $('#btnAnalyze').addEventListener('click', () => {
    const btn = $('#btnAnalyze');
    if (btn.disabled) return;
    btn.disabled = true;
    setSaved('正在分析…', true);
    const steps = [
      ['解析 JD 关键词…', '#i-search'],
      ['比对经历与技能…', '#i-target'],
      ['计算匹配分…', '#i-spark'],
    ];
    steps.forEach((s, i) => setTimeout(() => {
      btn.innerHTML = `<svg class="ic spin"><use href="${s[1]}"/></svg>${s[0]}`;
    }, i * 480));
    setTimeout(() => {
      btn.disabled = false;
      btn.innerHTML = '<svg class="ic"><use href="#i-spark"/></svg>重新分析匹配度';
      setRing(88);
      animateBars();
      renderKeywords();
      $('#scoreGrade').innerHTML = '匹配优秀 <span class="pill pill-ok">建议投递</span>';
      $('#scoreNote').textContent = '7 项关键要求命中 5 项，量化结果充分；建议补 1 条 ROI 相关表述。';
      $('.score-tags').innerHTML = '<span class="dot-ok"></span>命中 5<span class="dot-miss"></span>缺失 2';
      const kpi = document.querySelector('.stat .stat-value');
      const kpiOld = kpi ? parseInt(kpi.textContent, 10) : 82;
      if (kpi) {
        const num = document.createElement('span');
        num.textContent = String(kpiOld);
        kpi.innerHTML = '';
        kpi.appendChild(num);
        const unit = document.createElement('span');
        unit.className = 'unit';
        unit.textContent = '%';
        kpi.appendChild(unit);
        countUp(num, 88);
      }
      const delta = document.querySelector('.stat .delta.up');
      if (delta) delta.textContent = '+6';
      setSaved('已保存 · ' + nowHM(), false);
      toast('分析完成：匹配度 88%，较上次 +6');
    }, 1650);
  });

  /* ---------------- 版本 ---------------- */
  $('#btnSnapshot').addEventListener('click', () => {
    const ul = $('#verList');
    $$('.ver-item', ul).forEach(li => {
      li.classList.remove('is-current');
      const chip = li.querySelector('.chip');
      if (chip) chip.remove();
    });
    const li = document.createElement('li');
    li.className = 'ver-item is-current';
    li.innerHTML = `<i></i><div><strong>冻结于 ${nowHM()}</strong><span>刚刚 · 1,284 字</span></div><span class="chip chip-ok">当前</span>`;
    li.style.animation = 'rise .4s cubic-bezier(.2,.8,.2,1) both';
    ul.prepend(li);
    setSaved('已保存 · ' + nowHM(), false);
    toast('已冻结当前版本，可在「版本」里回滚');
  });

  /* ---------------- 简历库筛选 ---------------- */
  const libCards = $$('.lib-card');
  let libTag = 'all';
  const filterLib = () => {
    const q = ($('#libSearch').value || '').trim().toLowerCase();
    libCards.forEach(card => {
      const tags = card.dataset.tags || '';
      const text = card.textContent.toLowerCase();
      const okTag = libTag === 'all' || tags.includes(libTag);
      const okQ = !q || text.includes(q);
      card.hidden = !(okTag && okQ);
    });
  };
  $('#libSearch').addEventListener('input', filterLib);
  $$('#libFilters .fchip').forEach(b => {
    b.addEventListener('click', () => {
      $$('#libFilters .fchip').forEach(x => x.classList.remove('is-on'));
      b.classList.add('is-on');
      libTag = b.dataset.libfilter;
      filterLib();
    });
  });
  $('#libNew').addEventListener('click', () => toast('已创建一份空白简历（演示）'));
  $('#btnNewResume').addEventListener('click', () => {
    toast('已创建一份空白简历（演示）', {
      action: { label: '去编辑', run: () => go('editor') },
    });
  });

  /* ---------------- 岗位筛选 / 投递 ---------------- */
  const jobRows = $$('.job-row');
  let jobTag = 'all';
  const filterJobs = () => {
    const q = ($('#jobSearch').value || '').trim().toLowerCase();
    jobRows.forEach(row => {
      const tags = row.dataset.tags || '';
      const text = row.textContent.toLowerCase();
      row.hidden = !((jobTag === 'all' || tags.includes(jobTag)) && (!q || text.includes(q)));
    });
  };
  $('#jobSearch').addEventListener('input', filterJobs);
  $$('#jobFilters .fchip').forEach(b => {
    b.addEventListener('click', () => {
      $$('#jobFilters .fchip').forEach(x => x.classList.remove('is-on'));
      b.classList.add('is-on');
      jobTag = b.dataset.jobfilter;
      filterJobs();
    });
  });

  const LOGO_MAP = { 蓝: 'logo-blue', 粉: 'logo-pink', 橙: 'logo-amber', 灰: 'logo-slate', 绿: 'logo-green' };

  const addCard = (stage, data) => {
    const col = $(`.kcol[data-stage="${stage}"] .kcol-body`);
    if (!col) return null;
    const el = document.createElement('article');
    el.className = 'kcard glass';
    el.draggable = true;
    el.style.animation = 'rise .4s cubic-bezier(.2,.8,.2,1) both';
    el.innerHTML = `
      <div class="kc-top">
        <div class="logo ${LOGO_MAP[data.color] || 'logo-blue'}">${data.company.slice(0, 1)}</div>
        <div class="kc-title"><h4>${data.role}</h4><p>${data.company} · ${data.city}</p></div>
        <button class="icon-btn" aria-label="更多" data-toast="编辑 / 删除（演示）"><svg class="ic"><use href="#i-more"/></svg></button>
      </div>
      <div class="kc-tags"><span class="chip">秋招</span><span class="chip">新加入</span></div>
      <div class="kc-foot"><span><svg class="ic"><use href="#i-clock"/></svg>刚刚加入</span><span class="score-mini">匹配 —</span></div>`;
    col.appendChild(el);
    bindCard(el);
    updateCounts();
    return el;
  };

  $$('[data-apply]').forEach(btn => {
    btn.addEventListener('click', () => {
      const [company, role, city, color] = btn.dataset.apply.split('|');
      addCard('意向', { company, role, city, color });
      btn.disabled = true;
      btn.classList.remove('btn-primary');
      btn.classList.add('btn-soft');
      btn.textContent = '已加入意向';
      toast(`已加入投递看板 · 意向：${company} ${role}`, {
        action: { label: '去看看', run: () => go('board') },
      });
    });
  });

  /* ---------------- 看板拖拽 ---------------- */
  const updateCounts = () => {
    $$('.kcol').forEach(col => {
      const c = col.querySelectorAll('.kcard').length;
      col.querySelector('.kcount').textContent = c;
    });
    const total = $$('.kcard').length;
    const badge = $('.nav-item[data-nav="board"] .nav-badge');
    if (badge) badge.textContent = total;
  };

  function bindCard(card) {
    card.addEventListener('dragstart', (e) => {
      card.classList.add('is-dragging');
      e.dataTransfer.effectAllowed = 'move';
      try { e.dataTransfer.setData('text/plain', card.querySelector('h4')?.textContent || 'card'); } catch (_) {}
    });
    card.addEventListener('dragend', () => {
      card.classList.remove('is-dragging');
      $$('.kcol-body').forEach(b => b.classList.remove('drop-hover'));
    });
  }
  $$('.kcard').forEach(bindCard);

  $$('.kcol-body').forEach(body => {
    body.addEventListener('dragover', (e) => {
      if (!document.querySelector('.kcard.is-dragging')) return;
      e.preventDefault();
      body.classList.add('drop-hover');
    });
    body.addEventListener('dragleave', () => body.classList.remove('drop-hover'));
    body.addEventListener('drop', (e) => {
      e.preventDefault();
      body.classList.remove('drop-hover');
      const card = document.querySelector('.kcard.is-dragging');
      if (!card) return;
      const stage = body.closest('.kcol').dataset.stage;
      body.appendChild(card);
      updateCounts();
      toast(`已移动到「${stage}」阶段`);
    });
  });
  updateCounts();

  /* ---------------- 排版与样式 ---------------- */
  const paperVars = { accent: '#1f2937', font: 'serif', size: 10, line: 1.5, margin: 16 };
  const FONT_MAP = {
    sans: '"Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Segoe UI", sans-serif',
    serif: 'Georgia, "Songti SC", "SimSun", "Noto Serif CJK SC", serif',
    mono: '"Cascadia Mono", Consolas, "SF Mono", monospace',
  };
  const applyPaper = () => {
    $$('.paper').forEach(p => {
      p.style.setProperty('--pacc', paperVars.accent);
      p.style.setProperty('--pf', FONT_MAP[paperVars.font]);
      p.style.setProperty('--pfs', paperVars.size + 'pt');
      p.style.setProperty('--plh', String(paperVars.line));
      p.style.setProperty('--pp', paperVars.margin + 'mm');
    });
  };
  applyPaper();

  let tplLabel = '墨黑 · 单列';
  $$('.tpl-card').forEach(card => {
    card.addEventListener('click', () => {
      $$('.tpl-card').forEach(c => c.classList.remove('is-on'));
      card.classList.add('is-on');
      paperVars.accent = card.dataset.accent;
      paperVars.font = card.dataset.font;
      tplLabel = `${card.querySelector('strong').textContent}`;
      applyPaper();
      $('#previewMeta').textContent = `A4 · 1 页 · ${card.querySelector('strong').textContent.split(' · ')[0]}`;
      $('#pvTpl').textContent = tplLabel;
      toast(`已切换模板：${tplLabel}`);
    });
  });

  const bindRange = (id, key, fmt, out) => {
    const input = $('#' + id);
    const label = $('#' + out);
    input.addEventListener('input', () => {
      paperVars[key] = Number(input.value);
      label.textContent = fmt(paperVars[key]);
      applyPaper();
    });
  };
  bindRange('fSize', 'size', v => v.toFixed(1) + ' pt', 'vSize');
  bindRange('fLine', 'line', v => v.toFixed(2), 'vLine');
  bindRange('fMargin', 'margin', v => v + ' mm', 'vMargin');

  $$('[data-font]').forEach(b => {
    b.addEventListener('click', () => {
      const group = b.parentElement;
      $$('.fchip', group).forEach(x => x.classList.remove('is-on'));
      b.classList.add('is-on');
      paperVars.font = b.dataset.font;
      applyPaper();
      toast('正文字体已更新');
    });
  });

  /* ---------------- 弹窗 ---------------- */
  const openModal = (id) => {
    const m = $('#' + id);
    if (!m) return;
    m.hidden = false;
    document.body.style.overflow = 'hidden';
    const focusable = m.querySelector('button, [href], input, textarea');
    if (focusable) setTimeout(() => focusable.focus(), 50);
  };
  const closeModal = (m) => {
    m.hidden = true;
    document.body.style.overflow = '';
  };

  $$('[data-open]').forEach(el => el.addEventListener('click', () => openModal('modal' + el.dataset.open.replace(/^./, c => c.toUpperCase()))));
  $$('.modal').forEach(m => {
    $$('[data-close]', m).forEach(x => x.addEventListener('click', () => closeModal(m)));
  });
  $('#btnExport').addEventListener('click', () => simulateExport());
  $('#btnExport2').addEventListener('click', () => simulateExport());

  function simulateExport() {
    setSaved('正在生成 DOCX…', true);
    toast('正在排版并生成 DOCX…');
    setTimeout(() => {
      setSaved('已保存 · ' + nowHM(), false);
      toast('导出完成：陈屿_产品运营_2027届.docx（演示）', {
        action: { label: '预览', run: () => openModal('modalPreview') },
      });
    }, 1500);
  }

  /* ---------------- 命令面板 ---------------- */
  const palette = $('#palette');
  const pInput = $('#paletteInput');
  const pItems = $$('#paletteList li');
  let pIndex = 0;

  const openPalette = () => {
    palette.hidden = false;
    document.body.style.overflow = 'hidden';
    pInput.value = '';
    pItems.forEach(i => i.classList.remove('is-hidden', 'is-on'));
    pIndex = 0;
    pItems[0].classList.add('is-on');
    setTimeout(() => pInput.focus(), 40);
  };
  const closePalette = () => {
    if (palette.hidden) return;
    palette.hidden = true;
    document.body.style.overflow = '';
  };

  const runCmd = (cmd) => {
    closePalette();
    if (META[cmd]) { go(cmd); return; }
    if (cmd === 'preview') { openModal('modalPreview'); return; }
    if (cmd === 'export') { simulateExport(); return; }
    if (cmd === 'theme') { themeToggle.click(); return; }
    if (cmd === 'snapshot') {
      go('editor');
      setTab('versions');
      setTimeout(() => $('#btnSnapshot').click(), 320);
    }
  };

  $('#searchTrigger').addEventListener('click', openPalette);
  palette.addEventListener('click', (e) => { if (e.target.dataset.close !== undefined || e.target.closest('.modal-backdrop')) closePalette(); });

  const filterPalette = () => {
    const q = pInput.value.trim().toLowerCase();
    let vis = [];
    pItems.forEach(li => {
      const on = !q || li.textContent.toLowerCase().includes(q);
      li.classList.toggle('is-hidden', !on);
      if (on) vis.push(li);
    });
    pItems.forEach(li => li.classList.remove('is-on'));
    pIndex = 0;
    if (vis[0]) vis[0].classList.add('is-on');
    return vis;
  };
  pInput.addEventListener('input', filterPalette);
  pInput.addEventListener('keydown', (e) => {
    const vis = pItems.filter(li => !li.classList.contains('is-hidden'));
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      if (!vis.length) return;
      pIndex = (pIndex + (e.key === 'ArrowDown' ? 1 : -1) + vis.length) % vis.length;
      pItems.forEach(li => li.classList.remove('is-on'));
      vis[pIndex].classList.add('is-on');
      vis[pIndex].scrollIntoView({ block: 'nearest' });
    }
    if (e.key === 'Enter') {
      e.preventDefault();
      const li = vis[pIndex] || vis[0];
      if (li) runCmd(li.dataset.cmd);
    }
  });
  pItems.forEach(li => li.addEventListener('click', () => runCmd(li.dataset.cmd)));

  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      palette.hidden ? openPalette() : closePalette();
    }
    if (e.key === 'Escape') {
      const openM = $$('.modal').find(m => !m.hidden);
      if (!palette.hidden) closePalette();
      else if (openM) closeModal(openM);
    }
  });

  /* ---------------- 初始化 ---------------- */
  setTimeout(() => setRing(82), 220);

  // 深链接：支持 #library / #board / #jobs / #style；?theme=dark&rail=1&open=preview 仅用于演示预览
  const params = new URLSearchParams(location.search);
  if (params.get('noanim') === '1') document.documentElement.classList.add('no-anim');
  if (params.get('theme') === 'dark') applyTheme('dark');
  if (params.get('rail') === '1') document.body.classList.add('rail-collapsed');
  const initView = location.hash.slice(1);
  if (META[initView] && initView !== 'editor') go(initView);
  const openName = params.get('open');
  if (openName) {
    const id = 'modal' + openName.replace(/^./, c => c.toUpperCase());
    if (document.getElementById(id)) setTimeout(() => openModal(id), 300);
  }

  // 首次进入的轻提示
  if (params.get('nohint') !== '1') setTimeout(() => {
    toast('参考版：所有操作均为本地演示，不会写入真实简历', { duration: 4200 });
  }, 900);
})();
