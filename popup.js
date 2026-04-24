const STORAGE_KEY = "enabled";
const toggle = document.getElementById("toggle");

async function loadState() {
  const result = await chrome.storage.local.get({ [STORAGE_KEY]: true });
  toggle.checked = result[STORAGE_KEY];
}

toggle.addEventListener("change", async () => {
  await chrome.storage.local.set({ [STORAGE_KEY]: toggle.checked });
});

loadState();
