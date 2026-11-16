const API = "http://127.0.0.1:8765";
const TATA_URL = "https://www.tatawangshen.com/*";
const POLL_ALARM = "tata-link-poll";

let busy = false;
let queued = false;   // 处理中又来了一次唤醒：别丢，跑完接着处理

async function getTataTab() {
  const tabs = await chrome.tabs.query({ url: TATA_URL });
  return tabs.find((tab) => tab.active) || tabs[0] || null;
}

async function report(jobId, result) {
  await fetch(`${API}/api/tata/jobs/${jobId}/result`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      ok: Boolean(result.ok),
      message: String(result.message || ""),
      tata_resume_id: String(result.tataResumeId || ""),
    }),
  });
}

async function toast(tabId, result) {
  try {
    await chrome.tabs.sendMessage(tabId, {
      type: "tata-link-toast",
      ok: Boolean(result.ok),
      text: String(result.message || ""),
    });
  } catch (error) {
    // 页面刚刷新时 content script 可能还没就绪，结果已经回写到工作台，忽略即可
  }
}

function badge(ok) {
  chrome.action.setBadgeText({ text: ok ? "✓" : "!" });
  chrome.action.setBadgeBackgroundColor({ color: ok ? "#15803d" : "#b91c1c" });
}

async function processJob() {
  if (busy) {
    // 上一轮还没收尾时收到唤醒，之前是直接丢掉，只能等 30 秒的 alarm 兜底
    queued = true;
    return;
  }
  busy = true;
  try {
    const tab = await getTataTab();
    if (!tab || !tab.id) {
      // 没打开塔塔就不领任务，任务留在工作台队列里等页面就绪
      return;
    }

    let token = "";
    try {
      const info = await chrome.tabs.sendMessage(tab.id, { type: "tata-link-token" });
      token = String(info?.token || "");
    } catch (error) {
      return;
    }
    if (!token) {
      // 没登录就不领任务，免得把队列里的任务判成失败
      return;
    }

    const response = await fetch(`${API}/api/tata/jobs/next`, { cache: "no-store" });
    if (response.status === 204) return;
    if (!response.ok) return;

    const job = await response.json();
    let result;
    try {
      result = await chrome.tabs.sendMessage(tab.id, { type: "tata-link-sync", job });
    } catch (error) {
      result = { ok: false, message: "塔塔页面没有响应，刷新页面后再同步" };
    }
    if (!result || typeof result.ok !== "boolean") {
      result = { ok: false, message: "塔塔页面没有返回同步结果" };
    }

    await report(job.id, result);
    await toast(tab.id, result);
    badge(result.ok);
  } catch (error) {
    console.warn("[tata-link] 同步失败", error);
  } finally {
    busy = false;
    if (queued) {
      queued = false;
      setTimeout(processJob, 0);
    }
  }
}

async function ensureAlarm() {
  // 同名 alarm 会被重建、周期从此刻重新计时。service worker 每次被页面事件
  // 唤醒都会走到这里，无脑重建会让 30 秒兜底轮询一直被推迟。
  const existing = await chrome.alarms.get(POLL_ALARM);
  if (existing) return;
  chrome.alarms.create(POLL_ALARM, { periodInMinutes: 0.5 });
}

chrome.runtime.onInstalled.addListener(ensureAlarm);
chrome.runtime.onStartup.addListener(ensureAlarm);
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === POLL_ALARM) processJob();
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || typeof message.type !== "string") return;
  if (message.type === "tata-link-kick" || message.type === "tata-link-page-ready") {
    processJob();
    sendResponse({ ok: true });
  }
});

chrome.tabs.onUpdated.addListener((_tabId, info, tab) => {
  if (info.status === "complete" && tab.url && tab.url.startsWith("https://www.tatawangshen.com")) {
    processJob();
  }
});

ensureAlarm();
