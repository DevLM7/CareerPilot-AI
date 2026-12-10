const supported = new Set([
  'https://infergent.com/careers/ai-fullstack-engineering-intern',
  'https://careers.codfleet.com/careers/ai-ml-intern-product-ai-r-d-intern-codfleet-in-a8a5',
]);
function supports(url) {
  return supported.has(url) || /^https:\/\/jobs(?:\.eu)?\.lever\.co\/[\w-]+\/[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}\/apply$/i.test(url);
}

async function approvedPacket(sender) {
  const page = new URL(sender.url);
  const destination = page.origin + page.pathname;
  if (sender.frameId !== 0 || !supports(destination)) throw new Error('Unsupported page');
  const [workspace] = await chrome.tabs.query({url: 'http://127.0.0.1:8765/*'});
  if (!workspace) throw new Error('Open your signed-in CareerPilot dashboard in this browser.');
  const [reply] = await chrome.scripting.executeScript({
    target: {tabId: workspace.id},
    args: [destination],
    func: async (url) => {
      if (location.origin !== 'http://127.0.0.1:8765') return;
      const response = await fetch('/api/approved-form?' + new URLSearchParams({url}), {cache: 'no-store'});
      if (response.ok) return await response.json();
      return {error: response.status === 401 ? 'Sign in to CareerPilot.' : 'Check the application in Approval Center.'};
    },
  });
  return reply?.result ?? {error: 'Reopen the CareerPilot dashboard.'};
}

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (message !== 'fill-approved-application' || sender.id !== chrome.runtime.id) return;
  approvedPacket(sender).then(respond, (error) => respond({error: error.message}));
  return true;
});

async function openApprovedForms() {
  const [workspace] = await chrome.tabs.query({url: 'http://127.0.0.1:8765/*'});
  if (!workspace) return;
  const [reply] = await chrome.scripting.executeScript({
    target: {tabId: workspace.id},
    func: async () => {
      if (location.origin !== 'http://127.0.0.1:8765') return [];
      const result = await fetch('/api/approved-forms', {cache: 'no-store'});
      return result.ok ? result.json() : [];
    },
  });
  for (const {url, version} of reply?.result ?? []) {
    if (!supports(url) || !/^[a-f0-9]{64}$/.test(version)) continue;
    const previous = await chrome.storage.local.get(url);
    if (previous[url] === version) continue;
    await chrome.tabs.create({url, active: false});
    await chrome.storage.local.set({[url]: version});
  }
}

async function scheduleChecks() {
  if (!await chrome.alarms.get('approved-forms')) {
    await chrome.alarms.create('approved-forms', {periodInMinutes: 2});
  }
}
void scheduleChecks();
chrome.alarms.onAlarm.addListener(alarm => {
  if (alarm.name === 'approved-forms') openApprovedForms().catch(() => {});
});
