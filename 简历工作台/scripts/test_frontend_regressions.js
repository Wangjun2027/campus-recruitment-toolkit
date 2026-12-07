/* 前端关键并发与错误提示回归：直接执行 app.js 中的原函数，不依赖浏览器。 */
'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '..', 'web', 'app.js'), 'utf8');

function functionSource(name) {
  const match = new RegExp(`(?:async\\s+)?function\\s+${name}\\s*\\(`).exec(source);
  if (!match) throw new Error(`找不到函数 ${name}`);
  const start = match.index;
  const signatureEnd = source.indexOf(')', start + match[0].length - 1);
  const open = source.indexOf('{', signatureEnd + 1);
  let depth = 0;
  let quote = '';
  let escaped = false;
  let lineComment = false;
  let blockComment = false;
  for (let i = open; i < source.length; i += 1) {
    const ch = source[i];
    const next = source[i + 1];
    if (lineComment) {
      if (ch === '\n') lineComment = false;
      continue;
    }
    if (blockComment) {
      if (ch === '*' && next === '/') { blockComment = false; i += 1; }
      continue;
    }
    if (quote) {
      if (escaped) { escaped = false; continue; }
      if (ch === '\\') { escaped = true; continue; }
      if (ch === quote) quote = '';
      continue;
    }
    if (ch === '/' && next === '/') { lineComment = true; i += 1; continue; }
    if (ch === '/' && next === '*') { blockComment = true; i += 1; continue; }
    if (ch === '"' || ch === "'" || ch === '`') { quote = ch; continue; }
    if (ch === '{') depth += 1;
    if (ch === '}' && --depth === 0) return source.slice(start, i + 1);
  }
  throw new Error(`函数 ${name} 没有完整结束`);
}

function loadFunctions(names, context) {
  const code = names.map(functionSource).join('\n')
    + `\nObject.assign(globalThis, { ${names.map((name) => `${name}: ${name}`).join(', ')} });`;
  const sandbox = { clearTimeout, setTimeout, ...context };
  vm.runInNewContext(code, sandbox, { filename: 'app.js' });
  return sandbox;
}

function resume(revision = 1) {
  return { name: '原简历', revision, updated_at: 'before', data: { basics: { name: '第一版' }, sections: [] } };
}

test('资源 404 保留后端原始错误，不误报为旧后台', () => {
  const context = loadFunctions(['apiErrorText'], {});
  const error = new Error('简历不存在');
  error.status = 404;
  assert.equal(context.apiErrorText(error), '简历不存在');
});

test('保存失败必须拒绝 Promise，后续动作不能误以为成功', async () => {
  const state = { rid: 'r1', resume: resume(), saving: false, savePending: false, dirty: true };
  const context = loadFunctions(['saveNow', 'apiErrorText'], {
    state,
    api: async () => { throw new Error('offline'); },
    saveStatus: () => {},
    toast: () => {},
    confirm: () => false,
  });
  await assert.rejects(context.saveNow(), /offline/);
  assert.equal(state.saving, false);
  assert.equal(state.dirty, true);
});

test('迟到的保存响应不能修改已经切换后的简历状态', async () => {
  const first = resume(1);
  const second = resume(99);
  const state = { rid: 'r1', resume: first, saving: false, savePending: false, dirty: true };
  let release;
  const context = loadFunctions(['saveNow', 'apiErrorText'], {
    state,
    api: () => new Promise((resolve) => { release = resolve; }),
    saveStatus: () => {},
    toast: () => {},
    confirm: () => false,
  });
  const pending = context.saveNow();
  await Promise.resolve();
  state.rid = 'r2';
  state.resume = second;
  release({ name: '原简历', revision: 2, updated_at: 'after' });
  await pending;
  assert.equal(second.revision, 99);
  assert.equal(second.updated_at, 'before');
});

test('重叠保存调用会等待后续修改落盘，而不是提前返回', async () => {
  const state = { rid: 'r1', resume: resume(1), saving: false, savePending: false, dirty: true };
  const calls = [];
  let releaseFirst;
  let releaseSecond;
  const context = loadFunctions(['saveNow', 'apiErrorText'], {
    state,
    api: (path, options) => {
      calls.push(options.body);
      if (calls.length === 1) return new Promise((resolve) => { releaseFirst = resolve; });
      return new Promise((resolve) => { releaseSecond = resolve; });
    },
    saveStatus: () => {},
    toast: () => {},
    confirm: () => false,
  });
  let firstDone = false;
  let secondDone = false;
  const first = context.saveNow().then(() => { firstDone = true; });
  await Promise.resolve();
  state.resume.data.basics.name = '第二版';
  state.dirty = true;
  const second = context.saveNow().then(() => { secondDone = true; });
  releaseFirst({ name: '原简历', revision: 2, updated_at: 'after-1' });
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(calls.length, 2);
  assert.equal(firstDone, false, '首次调用应等待后续保存');
  assert.equal(secondDone, false, '重叠调用不应提前返回');
  releaseSecond({ name: '原简历', revision: 3, updated_at: 'after-2' });
  await Promise.all([first, second]);
  assert.equal(state.resume.data.basics.name, '第二版');
  assert.equal(state.resume.revision, 3);
  assert.equal(state.dirty, false);
});

test('分析流程在保存失败后停止，不继续请求分析接口', async () => {
  const state = {
    rid: 'r1', resume: resume(), saving: false, savePending: false, dirty: true,
    saveGeneration: 0, analysisSeq: 0, analyzing: false, analysis: null, analysisError: '', mode: 'rule',
  };
  const elements = {
    '#jdInput': { value: '岗位职责', focus() {} },
    '#btnAnalyze': { disabled: false, textContent: '' },
    '#analysisBox': { innerHTML: '' },
  };
  let analysisCalls = 0;
  const context = loadFunctions(['analyze', 'refreshAnalyzeButton', 'saveNow', 'apiErrorText'], {
    state,
    $: (selector) => elements[selector],
    api: async (path, options = {}) => {
      if (options.method === 'PUT') throw new Error('offline');
      analysisCalls += 1;
      return { score: 80 };
    },
    updateOverview: () => {},
    saveStatus: () => {},
    toast: () => {},
    confirm: () => false,
    esc: (value) => String(value),
  });
  await context.analyze();
  assert.equal(analysisCalls, 0);
  assert.match(state.analysisError, /分析失败/);
  assert.equal(state.analyzing, false);
  assert.equal(elements['#btnAnalyze'].disabled, false);
});

test('保存前的同步序列化异常也会清理队列并反馈失败', async () => {
  const item = resume();
  item.data.circular = item.data;
  const state = { rid: 'r1', resume: item, saving: false, savePending: false, savePromise: null, dirty: true };
  const notices = [];
  const context = loadFunctions(['saveNow', 'apiErrorText'], {
    state,
    api: async () => { throw new Error('不应发出请求'); },
    saveStatus: () => {},
    toast: (message) => notices.push(message),
    confirm: () => false,
  });
  await assert.rejects(context.saveNow(), /circular|cyclic/i);
  assert.equal(state.saving, false);
  assert.equal(state.savePromise, null);
  assert.equal(state.dirty, true);
  assert.equal(notices.length, 1);
});

test('改名后的简历保存时不再被姓名覆盖', async () => {
  const item = {
    name: '秋招-交通运输版', revision: 1, updated_at: 'before',
    data: { basics: { name: '张伟' }, sections: [] },
  };
  const state = { rid: 'r1', resume: item, saving: false, savePending: false, dirty: true };
  let body = null;
  const context = loadFunctions(['saveNow', 'apiErrorText'], {
    state,
    api: async (path, options) => {
      body = options.body;
      return { name: '秋招-交通运输版', revision: 2, updated_at: 'after', data: item.data };
    },
    saveStatus: () => {},
    toast: () => {},
    confirm: () => false,
  });
  await context.saveNow();
  assert.equal(body.name, undefined, '改名后的标题不应再随姓名写回');
  assert.equal(state.resume.name, '秋招-交通运输版');
});

test('默认名的简历首次保存用姓名补标题', async () => {
  const item = {
    name: '未命名简历', revision: 0, updated_at: 'before',
    data: { basics: { name: '张伟' }, sections: [] },
  };
  const state = { rid: 'r1', resume: item, saving: false, savePending: false, dirty: true };
  let body = null;
  const context = loadFunctions(['saveNow', 'apiErrorText'], {
    state,
    api: async (path, options) => {
      body = options.body;
      return { name: '张伟', revision: 1, updated_at: 'after', data: item.data };
    },
    saveStatus: () => {},
    toast: () => {},
    confirm: () => false,
  });
  await context.saveNow();
  assert.equal(body.name, '张伟');
  assert.equal(state.resume.name, '张伟');
});

test('简历库标题优先于简历里的姓名', () => {
  const state = {
    resume: { name: '中铁-交通运输版', data: { basics: { name: '张伟' }, sections: [] } },
  };
  const context = loadFunctions(['resumeDisplayName'], { state });
  assert.equal(context.resumeDisplayName(), '中铁-交通运输版');
  state.resume.name = '未命名简历';
  assert.equal(context.resumeDisplayName(), '张伟');
});

