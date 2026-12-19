import type { Platform } from '../../platform';

export const extensionPlatform: Platform = {
  storage: {
    async get(key) { const r = await chrome.storage.session.get(key); return (r[key] as string) ?? null; },
    async set(key, value) { await chrome.storage.session.set({ [key]: value }); },
    async remove(key) { await chrome.storage.session.remove(key); },
  },
  async getMicrophone() {
    return null;
  },
  async notify() { return; },
  openUrl(url) { chrome.tabs.create({ url }); },
  openTab(url, changed) {
    // without the "tabs" permission the events carry no address, only the tab id and its loading status
    let tabId: number | undefined;
    const updated = (id: number, info: chrome.tabs.TabChangeInfo) => { if (id === tabId && info.status === 'complete') changed(false); };
    const removed = (id: number) => { if (id === tabId) changed(true); };
    chrome.tabs.onUpdated.addListener(updated);
    chrome.tabs.onRemoved.addListener(removed);
    void chrome.tabs.create({ url }).then((tab) => { tabId = tab.id; });
    return () => { chrome.tabs.onUpdated.removeListener(updated); chrome.tabs.onRemoved.removeListener(removed); };
  },
  async scheduleReminder() {
    return;
  },
};
