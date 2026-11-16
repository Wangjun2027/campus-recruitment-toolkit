const SOURCE = "resume-workbench";

window.addEventListener("message", (event) => {
  if (event.source !== window) return;
  const data = event.data;
  if (!data || data.source !== SOURCE) return;

  if (data.type === "tata-link-ping") {
    window.postMessage({ source: SOURCE, type: "tata-link-ready" }, "*");
    return;
  }
  if (data.type === "tata-sync-queued") {
    chrome.runtime.sendMessage({ type: "tata-link-kick" }).catch(() => {});
  }
});

window.postMessage({ source: SOURCE, type: "tata-link-ready" }, "*");
