const $ = (id) => document.getElementById(id);
let lastPayload = null;

chrome.tabs.query({ active: true, currentWindow: true }).then(([tab]) => {
  const target = $("active-tab");
  if (!tab?.url || !/^https?:/.test(tab.url)) {
    target.textContent = "This browser page cannot be inspected. Switch to a regular public website tab.";
  } else {
    try { target.textContent = `Active page: ${new URL(tab.url).hostname}`; }
    catch { target.textContent = "Active tab URL is unavailable."; }
  }
}).catch(() => { $("active-tab").textContent = "Cannot read active tab information."; });

// executeScript serializes this function into the page's isolated world; keep
// every helper/data table inside it (closures from popup.js are not available).
function inspectPage() {
  const social = ["facebook.com", "instagram.com", "linkedin.com", "x.com", "twitter.com", "youtube.com", "youtu.be", "pinterest.com", "tiktok.com", "threads.net"];
  const directoryHints = ["directory", "chamber", "yellowpages", "yelp", "houzz", "bbb.org", "angi.com"];
  const hostIs = (host, base) => host === base || host.endsWith(`.${base}`);
  const normalize = (raw, pageHost) => {
    try {
      const parsed = new URL(raw);
      if (!/^https?:$/.test(parsed.protocol) || parsed.username || parsed.password || parsed.port && !["80", "443"].includes(parsed.port)) return null;
      const host = parsed.hostname.toLowerCase().replace(/^www\./, "");
      if (!host.includes(".") || host === "localhost" || host.endsWith(".local")) return null;
      // Only keep the business homepage; reject internal pages such as
      // /membership, /contact, /job-board, and linked directory subpages.
      if (parsed.pathname.replace(/\/+$/, "") !== "") return null;
      if (hostIs(host, pageHost) || social.some(base => hostIs(host, base))) return null;
      if (directoryHints.some(hint => host.includes(hint))) return null;
      parsed.hostname = host;
      parsed.hash = "";
      parsed.search = "";
      parsed.pathname = "/";
      return parsed.toString();
    } catch { return null; }
  };
  const host = location.hostname.toLowerCase().replace(/^www\./, "");
  const seen = new Set();
  const urls = [];
  let rejected = 0;
  let duplicates = 0;
  for (const anchor of document.querySelectorAll("a[href]")) {
    const href = anchor.href;
    if (!href || !/^https?:/i.test(href)) continue;
    const normalized = normalize(href, host);
    if (!normalized) { rejected++; continue; }
    if (seen.has(normalized)) { duplicates++; continue; }
    seen.add(normalized);
    urls.push(normalized);
  }
  return { pageUrl: location.href, pageHost: host, title: document.title, urls, rejected, duplicates };
}

$("collect").addEventListener("click", async () => {
  const button = $("collect");
  button.disabled = true;
  $("status").textContent = "Inspecting visible links on the active tab…";
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab?.id || !/^https?:/.test(tab.url || "")) {
      throw new Error("Chrome blocks extensions on this browser page. Open a normal public http:// or https:// directory results page and try again.");
    }
    let injection;
    try {
      injection = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: inspectPage });
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      if (/permission|cannot access|not allowed|host permission/i.test(message)) {
        throw new Error("Chrome did not grant access to this tab. Close the popup, click the extension while on the directory page, then retry. Check that the page is not chrome://, a Chrome Web Store page, or a protected browser page.");
      }
      throw new Error(`Could not inspect this page: ${message}`);
    }
    const execution = injection?.[0];
    if (execution?.error) throw new Error(`The page blocked extraction: ${execution.error.message || "script execution error"}`);
    const result = execution?.result;
    if (!result || !Array.isArray(result.urls)) throw new Error("The page script returned no result. Reload the directory page and try again.");
    lastPayload = {
      source: "cuibex-chrome-extension",
      version: 1,
      sourceHost: result.pageHost,
      sourceUrl: result.pageUrl,
      pageTitle: result.title,
      sourceStatus: "unverified",
      urls: result.urls,
      duplicatesRemoved: result.duplicates,
      excludedCount: result.rejected,
    };
    $("eligible").textContent = String(result.urls.length);
    $("duplicates").textContent = String(result.duplicates);
    $("rejected").textContent = String(result.rejected);
    $("results").replaceChildren(...result.urls.slice(0, 80).map(url => {
      const li = document.createElement("li"); li.textContent = url; return li;
    }));
    $("summary").hidden = false;
    $("status").textContent = result.urls.length
      ? `Collected ${result.urls.length} unique external candidates. This host is not permission-verified.`
      : "No eligible external website links were found on the visible page.";
  } catch (error) {
    lastPayload = null;
    $("summary").hidden = true;
    $("status").textContent = error instanceof Error ? error.message : "Extraction failed.";
  } finally { button.disabled = false; }
});

$("copy").addEventListener("click", async () => {
  if (!lastPayload) return;
  try {
    await navigator.clipboard.writeText(lastPayload.urls.join("\n"));
    $("status").textContent = lastPayload.urls.length
      ? `Copied ${lastPayload.urls.length} website URL(s). Paste them directly into the Cuibex URL field.`
      : "There are no website URLs to copy.";
  } catch {
    $("status").textContent = "Clipboard access failed. Copy the listed URLs and paste them into Cuibex manually.";
  }
});
