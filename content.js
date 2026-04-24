const STORAGE_KEY = "enabled";
const MAX_AGE_MS = 3 * 60 * 60 * 1000;
const ARTICLE_SELECTOR = 'article[data-testid="tweet"]';
const TAB_SELECTOR = '[role="tab"]';

let enabled = true;
let scheduled = false;

// ルートから現在のホームタブ名を拾い、"おすすめ" か "フォロー中" を判定する。
function getActiveHomeTab() {
  const tabs = Array.from(document.querySelectorAll(TAB_SELECTOR));
  const selectedTab = tabs.find((tab) => tab.getAttribute("aria-selected") === "true");
  const tabText = (selectedTab?.textContent || "").trim();

  if (tabText.includes("フォロー中") || tabText.toLowerCase().includes("following")) {
    return "following";
  }

  if (tabText.includes("おすすめ") || tabText.toLowerCase().includes("for you")) {
    return "for-you";
  }

  return "unknown";
}

// tweet 内の time 要素から投稿時刻を読み取る。取れない場合は null を返す。
function getPostTime(article) {
  const timeEl = article.querySelector("time");
  if (!timeEl) return null;

  const datetime = timeEl.getAttribute("datetime");
  if (!datetime) return null;

  const time = new Date(datetime).getTime();
  if (Number.isNaN(time)) return null;

  return time;
}

// 古い投稿は消さずに display:none で隠す。時刻不明なら表示のままにする。
function updateArticleVisibility(article, shouldFilter) {
  if (!shouldFilter) {
    article.style.display = "";
    return;
  }

  const postTime = getPostTime(article);
  if (postTime === null) {
    article.style.display = "";
    return;
  }

  const isOld = Date.now() - postTime > MAX_AGE_MS;
  article.style.display = isOld ? "none" : "";
}

function applyFilter() {
  const shouldFilter = enabled && getActiveHomeTab() === "for-you";
  const articles = document.querySelectorAll(ARTICLE_SELECTOR);

  articles.forEach((article) => updateArticleVisibility(article, shouldFilter));
}

function scheduleApplyFilter() {
  if (scheduled) return;
  scheduled = true;

  requestAnimationFrame(() => {
    scheduled = false;
    applyFilter();
  });
}

// 新着読み込みやスクロールで増える投稿を追従するため、DOM 変化を監視する。
const observer = new MutationObserver(() => {
  scheduleApplyFilter();
});

function startObserver() {
  const root = document.body || document.documentElement;
  observer.observe(root, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ["aria-selected"],
  });
}

async function init() {
  const stored = await chrome.storage.local.get({ [STORAGE_KEY]: true });
  enabled = stored[STORAGE_KEY];

  startObserver();
  applyFilter();
}

chrome.storage.onChanged.addListener((changes, areaName) => {
  if (areaName !== "local") return;
  if (!(STORAGE_KEY in changes)) return;

  enabled = changes[STORAGE_KEY].newValue;
  applyFilter();
});

init();
