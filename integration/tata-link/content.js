const API_BASE = `${location.origin}/api`;

function getToken() {
  let raw = "";
  try {
    raw = localStorage.getItem("token") || sessionStorage.getItem("token") || "";
  } catch (error) {
    return "";
  }
  raw = String(raw).trim().replace(/^"|"$/g, "");
  if (raw.startsWith("{")) {
    try {
      const parsed = JSON.parse(raw);
      return String(parsed.token || parsed.access_token || "").trim();
    } catch (error) {
      return "";
    }
  }
  return raw;
}

async function api(path, options = {}) {
  const token = getToken();
  if (!token) throw new Error("塔塔没有登录，先在页面右上角登录");
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      ...(options.headers || {}),
    },
  });
  const text = await response.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch (error) {
    data = null;
  }
  if (!response.ok) {
    throw new Error(`塔塔接口 ${path} 返回 ${response.status}${data?.message ? `：${data.message}` : ""}`);
  }
  const code = Number(data?.code);
  if (code && ![0, 200, 201].includes(code)) {
    throw new Error(data?.message || data?.msg || `塔塔接口 ${path} 返回 code ${code}`);
  }
  return data;
}

function pickList(data) {
  const value = data?.data ?? data;
  if (Array.isArray(value)) return value;
  return value?.list || value?.resumes || value?.items || [];
}

function pickId(data) {
  const value = data?.data ?? data;
  if (typeof value === "number" || typeof value === "string") return String(value);
  return String(value?.resume_id || value?.id || value?.value || "");
}

function nameOf(item) {
  return String(item?.label || item?.name || item?.resume_name || "").trim();
}

function idOf(item) {
  return String(item?.value || item?.resume_id || item?.id || "").trim();
}

function currentResumeId() {
  try {
    return new URL(location.href).searchParams.get("resume_id") || "";
  } catch (error) {
    return "";
  }
}

function reusableResume(names) {
  const withId = names.filter((item) => idOf(item));
  const current = currentResumeId();
  const currentItem = withId.find((item) => idOf(item) === current);
  if (currentItem && !Number(currentItem.test) && !Number(currentItem.default)) return currentItem;
  return withId.find((item) => !Number(item.test) && !Number(item.default)) || null;
}

function isQuotaError(message) {
  return /最大份数|份数已满|简历数量|升级\s*VIP|VIP\s*获得/.test(String(message || ""));
}

async function runSync(job) {
  const targetName = String(job?.target_name || job?.payload?.resume_name || "").trim();
  if (!targetName) return { ok: false, message: "任务里没有简历名称" };

  const names = pickList(await api("/resume/names", { method: "GET" }));
  const matched = names.find((item) => nameOf(item) === targetName);
  let resumeId = matched ? idOf(matched) : "";
  let created = false;
  let reusedName = "";

  if (!resumeId) {
    try {
      const added = await api("/resume/add", {
        method: "POST",
        body: JSON.stringify({
          resume_name: targetName,
          clone_resume: { clone_resume_id: null, clone_keys: [] },
        }),
      });
      resumeId = pickId(added);
      created = true;
      if (!resumeId) return { ok: false, message: "塔塔没有返回新简历的 resume_id" };
    } catch (error) {
      if (!isQuotaError(error?.message)) throw error;
      const reusable = reusableResume(names);
      if (!reusable) {
        return { ok: false, message: "塔塔免费份数已满，且没有可覆盖的非模板简历。请先删除一份塔塔简历或升级会员。" };
      }
      resumeId = idOf(reusable);
      reusedName = nameOf(reusable) || "现有简历";
    }
  }

  const payload = { ...(job.payload || {}), resume_id: resumeId };
  if (reusedName) payload.resume_name = reusedName;
  await api("/resume/data", {
    method: "POST",
    body: JSON.stringify(payload),
  });

  return {
    ok: true,
    message: created
      ? `已在塔塔新建并写入「${targetName}」`
      : reusedName
        ? `塔塔免费份数已满，已写入现有简历「${reusedName}」，没有新建`
        : `已更新塔塔里的「${targetName}」`,
    tataResumeId: resumeId,
  };
}

function showToast(text, ok) {
  let el = document.getElementById("tata-link-toast");
  if (!el) {
    el = document.createElement("div");
    el.id = "tata-link-toast";
    el.style.cssText = [
      "position:fixed", "top:20px", "right:20px", "z-index:2147483647",
      "max-width:360px", "padding:12px 16px", "border-radius:10px",
      "font:13px/1.6 -apple-system,BlinkMacSystemFont,'Segoe UI','Microsoft YaHei',sans-serif",
      "color:#fff", "background:#111827", "box-shadow:0 8px 28px rgba(0,0,0,.22)",
      "white-space:pre-wrap", "word-break:break-word",
    ].join(";");
    document.documentElement.appendChild(el);
  }
  el.style.borderLeft = `4px solid ${ok ? "#22c55e" : "#ef4444"}`;
  el.textContent = `${ok ? "塔塔同步完成" : "塔塔同步失败"}\n${text}`;
  clearTimeout(el._hideTimer);
  el._hideTimer = setTimeout(() => el.remove(), 5200);
}

let announced = false;

function announceIfReady() {
  if (announced || !getToken()) return;
  announced = true;
  chrome.runtime.sendMessage({ type: "tata-link-page-ready" }).catch(() => {});
}

announceIfReady();
setInterval(announceIfReady, 5000);

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || typeof message.type !== "string") return;
  if (message.type === "tata-link-token") {
    sendResponse({ token: getToken() });
    return;
  }
  if (message.type === "tata-link-toast") {
    showToast(String(message.text || ""), Boolean(message.ok));
    sendResponse({ ok: true });
    return;
  }
  if (message.type === "tata-link-sync") {
    runSync(message.job)
      .then((result) => sendResponse(result))
      .catch((error) => sendResponse({ ok: false, message: error?.message || String(error) }));
    return true;
  }
});
