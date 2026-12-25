// One click saves one selection (P6-17, D94). Nothing here scrolls, opens pages, follows links or runs
// without a click, and nothing is sent anywhere: the result is a file in Downloads/MountainCaptures.
const FOLDER = "MountainCaptures";
const MAX_CHARS = 50000; // the same limit as capture.py
const HINT = "Select a post's text, then click to save it";

// Runs inside the page, once per click. Must not use anything from outside its own body.
function grab() {
  const sel = window.getSelection();
  const text = sel ? sel.toString() : "";
  const isPost = (u) =>
    /\/(posts|permalink|reel|reels|videos|p|tv)\/[^/]+/.test(u.pathname) || u.searchParams.has("story_fbid") || u.searchParams.has("fbid");
  const key = (u) => u.origin + u.pathname.replace(/\/$/, "") + "?" + (u.searchParams.get("story_fbid") || u.searchParams.get("fbid") || "");
  let url = location.href;
  if (text && !isPost(new URL(url))) {
    // In a feed the page's address is not the post's. Take the post link nearest the selection, but only
    // when there is exactly one: two different links mean we have climbed out of the post.
    let node = sel.getRangeAt(0).commonAncestorContainer;
    if (node.nodeType !== Node.ELEMENT_NODE) node = node.parentElement;
    for (; node && node !== document.body; node = node.parentElement) {
      const found = new Map();
      for (const a of node.querySelectorAll("a[href]")) {
        try {
          const u = new URL(a.href);
          if (u.hostname === location.hostname && isPost(u) && !found.has(key(u))) found.set(key(u), u.href);
        } catch { /* not a web link */ }
      }
      if (found.size === 1) url = [...found.values()][0];
      if (found.size) break;
    }
  }
  return { text, url };
}

async function tell(tabId, badge, colour, title) {
  await chrome.action.setBadgeBackgroundColor({ tabId, color: colour });
  await chrome.action.setBadgeText({ tabId, text: badge });
  await chrome.action.setTitle({ tabId, title });
  setTimeout(() => {
    chrome.action.setBadgeText({ tabId, text: "" }).catch(() => {});
    chrome.action.setTitle({ tabId, title: HINT }).catch(() => {});
  }, 6000);
}

async function finished(id) {
  for (let i = 0; i < 50; i++) {
    const [d] = await chrome.downloads.search({ id });
    if (d && d.state === "complete") return d.filename;
    if (d && d.state === "interrupted") throw new Error(d.error || "the file was not written");
    await new Promise((r) => setTimeout(r, 100));
  }
  throw new Error("the file was not written in 5 seconds");
}

async function save(tab) {
  const fail = (why) => tell(tab.id, "!", "#8a4b9e", `Not saved: ${why}`);
  try {
    const [{ result }] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: grab });
    const text = (result.text || "").trim();
    if (!text) return await fail("select the post's text first");
    if (text.length > MAX_CHARS) return await fail("the selection is too long; select one post");
    const now = new Date().toISOString();
    const body = JSON.stringify({ format: "mountain-capture-1", saved_utc: now, url: result.url, text });
    const id = await chrome.downloads.download({
      url: "data:application/json;charset=utf-8," + encodeURIComponent(body),
      filename: `${FOLDER}/post-${now.replace(/[:.]/g, "-")}.json`,
      conflictAction: "uniquify",
      saveAs: false,
    });
    const path = await finished(id);
    await tell(tab.id, "OK", "#2f7f95", `Saved ${text.length} characters to ${path}`);
  } catch (e) {
    await fail(e.message);
  }
}

chrome.action.onClicked.addListener(save);
chrome.runtime.onInstalled.addListener(() =>
  chrome.contextMenus.create({ id: "save", title: "Save this post to Mountain Software", contexts: ["selection"] }));
chrome.contextMenus.onClicked.addListener((info, tab) => save(tab));
