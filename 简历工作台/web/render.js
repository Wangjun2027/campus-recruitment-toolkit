/* 简历渲染器（唯一实现）
 *
 * 三个出口共用这里的 HTML 与 app/templates.json 的令牌：
 *   1. 应用内预览（index.html 引入）
 *   2. 样式缩略图（同一份 render，缩放到 26%）
 *   3. 打印 / PDF（print.html 引入，Chrome 无头打印）
 * 单位一律 pt / mm，和 A4 纸张 1:1，所以屏幕预览、PDF、Word 的几何关系是同一套。
 *
 * 用法：
 *   await ResumeKit.load();                 // 取模板令牌
 *   el.innerHTML = ResumeKit.render(data);  // 渲染成一页 A4
 */
const ResumeKit = (() => {
  const state = { tokens: null, loading: null };
  const FALLBACK_KEY = 'wangsh';

  const ICONS = {
    edu: '<svg viewBox="0 0 24 24"><path d="M3 9l9-4 9 4-9 4-9-4z"/><path d="M7 11.5V16c0 1.8 2.2 3 5 3s5-1.2 5-3v-4.5"/></svg>',
    work: '<svg viewBox="0 0 24 24"><rect x="3" y="7" width="18" height="12" rx="2"/><path d="M8 7V5.2c0-.7.5-1.2 1.2-1.2h5.6c.7 0 1.2.5 1.2 1.2V7"/></svg>',
    proj: '<svg viewBox="0 0 24 24"><path d="M12 3l9 5-9 5-9-5 9-5z"/><path d="M3 13l9 5 9-5"/></svg>',
    skill: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="3.2"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M19.1 4.9L17 7M7 17l-2.1 2.1"/></svg>',
    award: '<svg viewBox="0 0 24 24"><circle cx="12" cy="9" r="4.5"/><path d="M9 13.5L7.5 21l4.5-2.6 4.5 2.6L15 13.5"/></svg>',
    user: '<svg viewBox="0 0 24 24"><circle cx="12" cy="7.5" r="3.8"/><path d="M4.5 20.5c.5-3.8 3.7-5.8 7.5-5.8s7 2 7.5 5.8"/></svg>',
    doc: '<svg viewBox="0 0 24 24"><path d="M6.5 3.5h8l3.5 3.5v13.5H6.5z"/><path d="M14.5 3.5V7h3.5M9 11h6M9 15h6"/></svg>',
  };

  function iconFor(title) {
    const t = title || '';
    if (/教育|学历/.test(t)) return 'edu';
    if (/实习|工作|任职|干部/.test(t)) return 'work';
    if (/项目|实践|培训/.test(t)) return 'proj';
    if (/技能|证书|外语|计算机|语言|专利/.test(t)) return 'skill';
    if (/奖惩|荣誉|奖项/.test(t)) return 'award';
    if (/自我|评价|描述|兴趣/.test(t)) return 'user';
    return 'doc';
  }

  const esc = (s) => String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');

  // 原文里的「• 负责…」会变成「• ● 负责…」，渲染前统一去掉自带符号（与 app/textnorm.strip_bullet 同一规则）
  const LEAD_BULLET = /^[\s\u3000]*(?:[•·▪◆●○◦※‣∙*]+[ \u3000]*)+/;
  const stripBullet = (s) => String(s == null ? '' : s).replace(LEAD_BULLET, '').trim();

  const mm = (v) => `${+v}mm`;
  const pt = (v) => `${+v}pt`;

  /* ---------- 令牌 → CSS 变量 ---------- */

  function styleText(tk) {
    const t = tk || state.tokens;
    if (!t) return '';
    const fonts = t.fonts || {};
    let css = ':root{';
    Object.entries(fonts).forEach(([k, v]) => { css += `--r-font-${k}:${v};`; });
    css += '}\n';
    Object.entries(t.templates || {}).forEach(([key, s]) => {
      const c = s.color || {};
      const rows = [];
      rows.push(`--r-font:var(--r-font-${s.family || 'sans'})`);
      rows.push(`--r-ink:${c.ink}`, `--r-soft:${c.soft || c.ink}`, `--r-muted:${c.muted || c.ink}`);
      rows.push(`--r-accent:${c.accent || c.ink}`, `--r-bar:${c.bar || c.accent || c.ink}`);
      rows.push(`--r-bar-text:${c.barText || '#fff'}`, `--r-rule:${c.rule || c.ink}`);
      rows.push(`--r-tint:${c.tint || '#f4f3f0'}`);
      rows.push(`--r-page-top:${mm(s.page.top)}`, `--r-page-side:${mm(s.page.side)}`);
      rows.push(`--r-name-size:${pt(s.name.size)}`, `--r-name-weight:${s.name.weight}`);
      rows.push(`--r-name-track:${+s.name.tracking}em`, `--r-name-align:${s.name.align || 'left'}`);
      rows.push(`--r-ct-size:${pt(s.contact.size)}`, `--r-ct-label:${pt(s.contact.label)}`);
      rows.push(`--r-ct-line:${s.contact.line}`, `--r-ct-gap:${mm(s.contact.gap)}`);
      rows.push(`--r-photo-w:${mm(s.photo.w)}`, `--r-photo-h:${mm(s.photo.h)}`);
      rows.push(`--r-sec-size:${pt(s.section.size)}`, `--r-sec-weight:${s.section.weight}`);
      rows.push(`--r-sec-track:${+s.section.tracking}em`, `--r-sec-h:${mm(s.section.height)}`);
      rows.push(`--r-sec-before:${mm(s.section.before)}`, `--r-sec-after:${mm(s.section.after)}`);
      rows.push(`--r-sec-rule:${s.section.rule}pt`);
      rows.push(`--r-entry-title:${pt(s.entry.title)}`, `--r-entry-title-w:${s.entry.titleWeight}`);
      rows.push(`--r-entry-meta:${pt(s.entry.meta)}`, `--r-entry-meta-w:${s.entry.metaWeight}`);
      rows.push(`--r-entry-meta-c:var(--r-${s.entry.metaColor === 'muted' ? 'muted' : 'soft'})`);
      rows.push(`--r-entry-meta-font:var(--r-font-${s.entry.metaFont || s.family || 'sans'})`);
      rows.push(`--r-entry-gap:${mm(s.entry.gap)}`);
      rows.push(`--r-entry-before:${mm(s.entry.before)}`, `--r-entry-after:${mm(s.entry.after)}`);
      rows.push(`--r-bul-size:${pt(s.bullet.size)}`, `--r-bul-line:${s.bullet.line}`);
      rows.push(`--r-bul-indent:${mm(s.bullet.indent)}`, `--r-bul-space:${mm(s.bullet.space)}`);
      rows.push(`--r-bul-glyph:${JSON.stringify(s.bullet.glyph || '·')}`);
      rows.push(`--r-para-size:${pt(s.para.size)}`, `--r-para-line:${s.para.line}`);
      css += `.tpl-${key}{${rows.join(';')}}\n`;
    });
    return css;
  }

  function applyTokens(doc) {
    const d = doc || document;
    let el = d.getElementById('resume-tokens');
    if (!el) {
      el = d.createElement('style');
      el.id = 'resume-tokens';
      d.head.appendChild(el);
    }
    el.textContent = styleText();
  }

  async function load(force) {
    if (state.tokens && !force) return state.tokens;
    if (!state.loading || force) {
      state.loading = fetch('/api/templates', { cache: 'no-cache' })
        .then((r) => {
          if (!r.ok) throw new Error(`模板令牌读取失败：HTTP ${r.status}`);
          return r.json();
        })
        .then((json) => { state.tokens = json; applyTokens(); return json; });
    }
    return state.loading;
  }

  function templates() {
    const t = (state.tokens && state.tokens.templates) || {};
    return Object.entries(t).map(([key, s]) => ({ key, label: s.label, desc: s.desc }));
  }

  function spec(design) {
    const t = (state.tokens && state.tokens.templates) || {};
    return t[design] || t[FALLBACK_KEY] || null;
  }

  /* ---------- 内容 → 结构 ---------- */

  function contactRows(b) {
    const rows = [];
    const add = (pairs) => {
      const items = pairs.filter(([, v]) => String(v == null ? '' : v).trim());
      if (items.length) rows.push(items);
    };
    add([['电话', b.phone], ['邮箱', b.email], ['城市', b.city]]);
    if (b.links && b.links.length) add([['GitHub', b.links.join(' / ')]]);
    add([['学历', b.degree], ['毕业时间', b.graduation]]);
    const intent = [b.intent_role, b.intent_city, b.intent_available, b.intent_salary]
      .filter(Boolean).join(' · ');
    if (intent) rows.push([['求职意向', intent]]);
    else if (b.headline) rows.push([['求职意向', b.headline]]);
    if (b.show_extra) {
      add([
        ['性别', b.gender], ['出生', b.birth], ['民族', b.ethnicity], ['政治面貌', b.political],
        ['籍贯', b.native_place], ['户籍', b.household], ['婚姻', b.marital],
        ['健康', b.health], ['特长', b.specialty],
      ]);
    }
    return rows;
  }

  function contactItems(b) {
    const items = [];
    const push = (v) => { if (String(v == null ? '' : v).trim()) items.push(String(v).trim()); };
    push(b.phone); push(b.email); push(b.city);
    (b.links || []).forEach((x) => push(x));
    push(b.degree); push(b.graduation);
    const intent = [b.intent_role, b.intent_city, b.intent_available, b.intent_salary]
      .filter(Boolean).join(' · ');
    (intent ? intent.split(' · ') : []).forEach(push);
    if (b.show_extra) {
      ['gender', 'birth', 'ethnicity', 'political', 'native_place', 'household', 'marital', 'health']
        .forEach((k) => push(b[k]));
      push(b.specialty);
    }
    return items;
  }

  function headerHTML(b, s, opt) {
    const layout = (s.contact && s.contact.layout) || 'rows';
    const sep = (s.contact && s.contact.sep) || '·';
    let contact = '';
    if (layout === 'rows') {
      contact = contactRows(b).map((row) => `<div class="r-crow">${row.map(([k, v]) => (
        `<span class="r-ci"><i>${esc(k)}</i><b>${esc(v)}</b></span>`
      )).join('')}</div>`).join('');
    } else {
      const items = contactItems(b);
      contact = items.length
        ? `<div class="r-crow">${items.map((v, i) => (
          `${i ? `<span class="r-sep">${esc(sep)}</span>` : ''}<span class="r-ci"><b>${esc(v)}</b></span>`
        )).join('')}</div>`
        : '';
    }
    const tagline = layout !== 'rows' && b.headline
      ? `<div class="r-tagline">${esc(b.headline)}</div>` : '';
    const photo = opt.photo
      ? `<img class="r-photo" src="${esc(opt.photo)}" alt="">` : '';
    return `<header class="r-head${photo ? ' has-photo' : ''}">
      <div class="r-id">
        <h1 class="r-name">${esc(b.name || '姓名')}</h1>
        ${tagline}
        <div class="r-contact layout-${layout}">${contact}</div>
      </div>
      ${photo}
    </header>`;
  }

  function sectionTitleHTML(sec, s, index) {
    const style = (s.section && s.section.style) || 'rule';
    const num = style === 'index'
      ? `<span class="r-sec-num">${String(index).padStart(2, '0')}</span>` : '';
    const ico = style === 'bar' && s.section.icon
      ? `<span class="r-sec-ico">${ICONS[iconFor(sec.title)]}</span>` : '';
    return `<h2 class="r-sec-t style-${style}">${num}${ico}<span class="r-sec-tx">${esc(sec.title)}</span></h2>`;
  }

  function render(data, opt) {
    const d = data || {};
    const b = d.basics || {};
    const design = spec(d.design) ? d.design : FALLBACK_KEY;
    const s = spec(design) || {};
    const options = opt || {};
    const order = (s.entry && s.entry.order) || 'title-first';

    let index = 0;
    const body = (d.sections || []).filter((sec) => sec && !sec.hidden && (sec.title || '').trim())
      .map((sec) => {
        if (sec.type === 'text') {
          const lines = String(sec.text || '').split('\n').map((x) => x.trim()).filter(Boolean);
          if (!lines.length) return '';
          index += 1;
          return `<section class="r-sec">${sectionTitleHTML(sec, s, index)}
            <div class="r-body">${lines.map((l) => `<p class="r-para">${esc(l)}</p>`).join('')}</div>
          </section>`;
        }
        const entries = (sec.entries || []).filter((e) => e && (
          String(e.header || '').trim() || String(e.meta || '').trim()
          || (e.bullets || []).some((x) => String(x || '').trim())
        ));
        if (!entries.length) return '';
        index += 1;
        const inner = entries.map((e) => {
          const title = String(e.header || '').trim();
          const meta = String(e.meta || '').trim();
          const bullets = (e.bullets || []).map((x) => stripBullet(x)).filter(Boolean);
          let head = '';
          if (title && meta) {
            head = `<div class="r-entry-h order-${order}">
              <span class="r-entry-t">${esc(title)}</span>
              <span class="r-entry-m">${esc(meta)}</span>
            </div>`;
          } else if (title) {
            head = `<div class="r-entry-h order-title-first"><span class="r-entry-t">${esc(title)}</span></div>`;
          } else if (meta) {
            head = `<div class="r-entry-h order-title-first"><span class="r-entry-m">${esc(meta)}</span></div>`;
          }
          const list = bullets.length
            ? `<ul class="r-bullets">${bullets.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : '';
          return `<article class="r-entry">${head}${list}</article>`;
        }).join('');
        return `<section class="r-sec">${sectionTitleHTML(sec, s, index)}
          <div class="r-body">${inner}</div>
        </section>`;
      }).join('');

    return `<div class="sheet tpl-${design}">${headerHTML(b, s, options)}${body}</div>`;
  }

  return { load, styleText, applyTokens, render, templates, spec, iconFor, ICONS };
})();

if (typeof window !== 'undefined') window.ResumeKit = ResumeKit;
