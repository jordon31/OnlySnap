'use strict';

const ICONS = {
  github: '<path fill="currentColor" stroke="none" d="M12 1a11 11 0 0 0-3.48 21.44c.55.1.75-.24.75-.53v-2.05c-3.06.67-3.7-1.3-3.7-1.3-.5-1.27-1.22-1.61-1.22-1.61-1-.68.08-.67.08-.67 1.1.08 1.68 1.13 1.68 1.13.98 1.68 2.58 1.2 3.2.92.1-.71.38-1.2.7-1.48-2.45-.28-5.02-1.22-5.02-5.44 0-1.2.43-2.18 1.14-2.95-.12-.28-.5-1.4.11-2.91 0 0 .93-.3 3.03 1.12a10.5 10.5 0 0 1 5.5 0c2.1-1.42 3.03-1.12 3.03-1.12.6 1.51.23 2.63.11 2.91.71.77 1.14 1.75 1.14 2.95 0 4.23-2.58 5.16-5.03 5.43.4.34.75 1.01.75 2.05v3.02c0 .29.2.64.76.53A11 11 0 0 0 12 1Z"/>',
  telegram: '<path fill="currentColor" stroke="none" d="M2.1 10.8 20.7 3c1.3-.5 2 .3 1.7 1.8l-3.2 15c-.2 1.2-1 1.5-2 .8l-6.3-4.7c-.8-.6-.8-1-.1-1.7l7-6.4c.5-.5.1-.7-.5-.3l-9.6 6.1c-.6.4-1.1.4-1.8.2l-3.8-1.2c-1.3-.4-1.3-1.2 0-1.8Z"/>',
  layers: '<path d="m12 3 9 5-9 5-9-5 9-5Z"/><path d="m3 12 9 5 9-5M3 16l9 5 9-5"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  download: '<path d="M12 3v12m-5-5 5 5 5-5M4 15v5a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-5"/>',
  link: '<path d="m10 13 4-4m-6 6-2 2a3.5 3.5 0 0 1-5-5l4-4a3.5 3.5 0 0 1 5 0m4 0 2-2a3.5 3.5 0 0 1 5 5l-4 4a3.5 3.5 0 0 1-5 0" transform="translate(1 0)"/>',
  tool: '<path d="M14 6a5 5 0 0 0-6 6l-5 5a2.1 2.1 0 0 0 3 3l5-5a5 5 0 0 0 6-6l-3 3-3-3 3-3Z"/>',
  sliders: '<path d="M4 7h4m4 0h8M4 17h9m4 0h3"/><circle cx="10" cy="7" r="2"/><circle cx="15" cy="17" r="2"/>',
  monitor: '<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8m-4-4v4"/>',
  moon: '<path d="M20.7 13.1A9 9 0 0 1 10.9 3.3a9 9 0 1 0 9.8 9.8Z"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/>',
  refresh: '<path d="M20 7v5h-5M4 17v-5h5"/><path d="M6 6a8 8 0 0 1 13 3M5 15a8 8 0 0 0 13 3"/>',
  'arrow-right': '<path d="M4 12h16m-6-6 6 6-6 6"/>',
  'arrow-up-right': '<path d="M6 18 18 6M6 6h12v12"/>',
  shield: '<path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6l8-3Z"/><path d="m8 12 3 3 5-6"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  'check-circle': '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
  users: '<circle cx="9" cy="7" r="3"/><path d="M3 21v-3a6 6 0 0 1 12 0v3M16 4a3 3 0 0 1 0 6m2 5a5 5 0 0 1 3 5v1"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
  folder: '<path d="M3 7V5a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10v.1"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  clipboard: '<rect x="5" y="5" width="14" height="16" rx="2"/><rect x="8" y="2" width="8" height="5" rx="1"/><path d="M9 12h6m-6 4h6"/>',
  globe: '<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>',
  external: '<path d="M14 3h7v7m0-7L11 13M10 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-5"/>',
  terminal: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m7 9 3 3-3 3m6 1h4"/>',
  palette: '<path d="M12 3a9 9 0 1 0 0 18h1a2 2 0 0 0 0-4 2 2 0 0 1 0-4h3a5 5 0 0 0 5-5c0-3-5-5-9-5Z"/><path d="M7 8h.1M12 6h.1M6 13h.1M17 8h.1"/>',
  alert: '<path d="m12 3 10 18H2L12 3Z"/><path d="M12 9v5m0 3v.1"/>',
  close: '<path d="m6 6 12 12M6 18 18 6"/>',
  film: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M7 3v18M17 3v18M3 8h4m-4 8h4m10-8h4m-4 8h4"/>',
  key: '<circle cx="8" cy="8" r="5"/><path d="m12 12 9 9m-3-3 3-3m-6 0 3-3"/>',
  box: '<path d="m12 3 9 5v9l-9 5-9-5V8l9-5Z"/><path d="m3 8 9 5 9-5m-9 5v9M7 5.5 17 11"/>',
  stop: '<rect x="5" y="5" width="14" height="14" rx="2"/>',
  ticket: '<path d="M4 5h16a1 1 0 0 1 1 1v4a2 2 0 0 0 0 4v4a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-4a2 2 0 0 0 0-4V6a1 1 0 0 1 1-1Z"/><path d="M15 5v2m0 4v2m0 4v2"/>',
};
const $ = (selector, scope = document) => scope.querySelector(selector);
const $$ = (selector, scope = document) => [...scope.querySelectorAll(selector)];
const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const icon = name => `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] || ICONS.info}</svg>`;
const platformName = value => value === 'patreon' ? 'Patreon' : 'OnlyFans';
const isMac = () => {
  if (typeof navigator !== 'undefined') {
    if (navigator.userAgentData?.platform) {
      return /mac/i.test(navigator.userAgentData.platform);
    }
    const ua = navigator.userAgent || '';
    const platform = navigator.platform || '';
    return /Macintosh|Mac OS X|MacIntel|MacPPC|Mac68K/i.test(ua) || /Mac/i.test(platform);
  }
  return false;
};
const isMacPlatform = () => isMac() || Boolean(state?.data?.isMac || state?.data?.browsers?.isMac || state?.data?.os === 'darwin');
const store = {get(key, fallback) { try { return localStorage.getItem(key) || fallback; } catch { return fallback; } }, set(key, value) { try { localStorage.setItem(key, value); } catch {} }};
const state = {data:null, platform:store.get('onlysnap-platform','onlyfans'), page:'library', login: isMac() ? 'manual' : 'auto', online:false, selections:{onlyfans:new Set(),patreon:new Set()}, creators:{onlyfans:{status:'idle',creators:[]},patreon:{status:'idle',creators:[]}}, loading:{}, requestGeneration:{onlyfans:0,patreon:0}, settingsDraft:{}, historyJob:null, signatures:{}, pending:0, disconnectPlatform:null, polling:false};
state.trials = {catalog:null,loading:false,error:'',notice:'',search:'',page:Math.max(1,parseInt(store.get('onlysnap-trials-page','1'),10)||1),selected:store.get('onlysnap-trials-selected')||null,selectedCode:null,pending:null,busy:'',generation:0,hydrated:new Set(),started:false};
const creatorRequests = {};
const creatorStops = {};
const MAX_CREATOR_WAIT = 70000;
const DEPENDENCIES_MESSAGE = 'Required dependencies are missing. Open "Tools & setup" and click "Install missing" under "Scraper dependencies", then try again.';
const VERIFICATION_MESSAGE = 'OnlyFans requires Yoti age verification. Complete verification on OnlyFans, then check your session again.';
if (!['onlyfans','patreon'].includes(state.platform)) state.platform = 'onlyfans';
function hydrateIcons(scope = document) { $$('[data-icon]', scope).forEach(el => { el.innerHTML = icon(el.dataset.icon); }); }
hydrateIcons();
function setTheme(theme) {
  theme = theme === 'light' ? 'light' : 'dark';
  document.documentElement.dataset.theme = theme;
  store.set('onlysnap-theme-v2', theme);
  store.set('onlysnap-theme', theme);
  $('#theme-toggle').innerHTML = icon(theme === 'dark' ? 'sun' : 'moon');
  $('#theme-toggle').setAttribute('aria-label', `Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`);
  $$('[data-theme-choice]').forEach(button => { button.classList.toggle('selected', button.dataset.themeChoice === theme); button.setAttribute('aria-pressed', button.dataset.themeChoice === theme); });
}
setTheme(store.get('onlysnap-theme-v2', 'dark'));
const isConfigured = (platform = state.platform) => !!state.data?.platforms?.[platform]?.auth?.configured;
function verificationRequired(platform = state.platform) {
  const auth = state.data?.platforms?.[platform]?.auth || {};
  return platform === 'onlyfans' && (auth.status === 'verification_required' || auth.errorCode === 'verification_required' || state.creators[platform]?.errorCode === 'verification_required');
}
function verificationMessage(platform = state.platform) {
  const auth = state.data?.platforms?.[platform]?.auth || {};
  if ((auth.status === 'verification_required' || auth.errorCode === 'verification_required') && auth.message) return auth.message;
  const remote = state.data?.platforms?.[platform]?.creators;
  if (remote?.errorCode === 'verification_required' && remote.error) return remote.error;
  const collection = state.creators[platform];
  if (collection?.errorCode === 'verification_required' && collection.error) return collection.error;
  return VERIFICATION_MESSAGE;
}
function verificationLabel(platform = state.platform) {
  const message = verificationMessage(platform);
  return /ondato/i.test(message) ? 'Ondato verification required' : /yoti/i.test(message) ? 'Yoti verification required' : 'Account verification required';
}
function sessionState(platform = state.platform) {
  const auth = state.data?.platforms?.[platform]?.auth || {};
  if (!auth.configured) return 'missing';
  if (verificationRequired(platform)) return state.loading[platform] ? 'checking' : 'verification_required';
  if (auth.status === 'expired' || state.creators[platform]?.errorCode === 'auth_expired') return 'expired';
  if (state.loading[platform]) return 'checking';
  if (auth.status === 'checking' && state.data?.platforms?.[platform]?.creators?.status !== 'loading') return 'unverified';
  return auth.status || 'unverified';
}
const needsReconnect = (platform = state.platform) => ['missing','expired'].includes(sessionState(platform));
const sessionLabel = (platform = state.platform) => sessionState(platform) === 'verification_required' ? verificationLabel(platform) : ({missing:'Not connected',unverified:'Session not checked',checking:'Checking session…',valid:'Session verified',expired:'Session expired',error:'Session check failed'})[sessionState(platform)] || 'Session not checked';
function setSessionDot(element, platform = state.platform) {
  const health = sessionState(platform);
  element.classList.toggle('ready', health === 'valid');
  element.classList.toggle('expired', health === 'expired');
  element.classList.toggle('verification', health === 'verification_required');
  element.classList.toggle('checking', health === 'checking');
}
const activeJob = () => state.data?.jobs?.active;
const authJob = () => activeJob()?.kind === 'auth' ? activeJob() : null;
const isBusy = () => !!activeJob() || state.pending > 0;
const selected = () => state.selections[state.platform];
function toast(message, error = false) {
  const el = document.createElement('div'); el.className = `toast${error ? ' error' : ''}`;
  el.innerHTML = `<span>${icon(error ? 'alert' : 'check-circle')}</span><p>${esc(message)}</p><button type="button" aria-label="Dismiss notification">${icon('close')}</button>`;
  $('button', el).onclick = () => el.remove(); $('#toast-region').append(el);
  setTimeout(() => el.remove(), error ? 11000 : 6000);
}
function feedback(id, message, error = false) { const node = $(id); node.textContent = message; node.classList.toggle('error', error); }
async function api(path, payload, {timeout = 45000, signal} = {}) {
  const options = {cache:'no-store', credentials:'same-origin', headers:{Accept:'application/json'}};
  if (payload !== undefined) {
    if (!state.data?.token) throw new Error('The local server is not ready. Please wait for it to reconnect.');
    options.method = 'POST'; options.headers['Content-Type'] = 'application/json'; options.headers['X-OnlySnap-Token'] = state.data.token; options.body = JSON.stringify(payload);
  }
  const controller = new AbortController(); const timer = setTimeout(() => controller.abort(), timeout); options.signal = controller.signal;
  const onAbort = () => controller.abort();
  if (signal?.aborted) controller.abort();
  signal?.addEventListener('abort', onAbort, {once:true});
  try {
    const response = await fetch(path, options);
    const data = await response.json();
    if (!response.ok) { const error = new Error(data.message || data.error || `Request failed (${response.status}).`); error.code = data.errorCode || data.error; error.status = response.status; error.data = data; throw error; }
    return data;
  } catch (error) {
    if (error.name === 'AbortError') { const timeoutError = new Error('The local server took too long to respond. Please try again.'); timeoutError.code = signal?.aborted ? 'cancelled' : 'timeout'; throw timeoutError; }
    if (error instanceof TypeError) { const networkError = new Error('Cannot reach the local server. Open the OnlySnap launcher again.'); networkError.code = 'network_error'; throw networkError; }
    throw error;
  } finally { clearTimeout(timer); signal?.removeEventListener('abort', onAbort); }
}
function invalidateRender(...names) { names.forEach(name => delete state.signatures[name]); }
function changed(name, value) { const signature = JSON.stringify(value); if (state.signatures[name] === signature) return false; state.signatures[name] = signature; return true; }
function updateOnline(online) { state.online = online; $('#offline-warning').hidden = online; $('#server-status').classList.toggle('offline', !online); $('#server-status').innerHTML = `<i></i>${online ? 'Local connection' : 'Server offline'}`; }
async function refreshState() {
  const before = state.data?.jobs?.active;
  const sessionsBefore = Object.fromEntries(['onlyfans','patreon'].map(platform => [platform, {
    health:sessionState(platform), updatedAt:state.data?.platforms?.[platform]?.auth?.updated_at ?? null,
    generation:state.requestGeneration[platform], loading:!!state.loading[platform],
  }]));
  const settingsBefore = downloadSettingsVersions();
  const data = await api('/api/state');
  mergeDownloadSettingsSnapshot(data, settingsBefore);
  const firstVisit = !state.data && store.get('onlysnap-server-token') !== data.token;
  const serverRestarted = !state.data || (state.data.token && state.data.token !== data.token) || store.get('onlysnap-server-token') !== data.token;
  if (state.data?.token && state.data.token !== data.token) { ['onlyfans','patreon'].forEach(clearCreators); state.historyJob = null; invalidateRender('creators','jobs'); }
  if (state.data && trialSourceKey(state.data) !== trialSourceKey(data)) resetTrials();
  state.data = data; updateOnline(true);
  if (serverRestarted) {
    store.set('onlysnap-server-token', data.token);
    // Only the default launch can redirect. Leave deep links, ongoing work and later polls alone.
    const showSetup = firstVisit && !location.hash && !data.jobs?.active && !state.pending
      && toolsList().some(tool => ['missing', 'broken', 'unsupported'].includes(tool.status || tool.state));
    if (showSetup) location.hash = '#tools';
    const needsPackages = showSetup && data.dependencies?.items?.some(item => !item.optional && !item.installed);
    const targetPlatform = isConfigured(state.platform) ? state.platform : (isConfigured('onlyfans') ? 'onlyfans' : null);
    if (!needsPackages && targetPlatform && data.platforms?.[targetPlatform]?.auth?.status === 'unverified' && !state.loading[targetPlatform] && data.platforms?.[targetPlatform]?.creators?.status === 'idle') {
      loadCreators(true, targetPlatform);
    }
  }
  // Reattach to existing work after a reload; a status poll never starts a new scrape.
  for (const platform of ['onlyfans','patreon']) {
    const remote = data.platforms?.[platform]?.creators;
    const auth = data.platforms?.[platform]?.auth;
    const previous = sessionsBefore[platform];
    // A CLI/browser helper can replace saved credentials outside this page.
    // Clear results for that session only when this snapshot has not been
    // overtaken by a creator request; ordinary local timeouts remain visible.
    const sessionReset = remote?.status === 'idle' && auth?.configured && auth.status === 'unverified'
      && (['expired','error','valid','verification_required'].includes(previous.health) || previous.updatedAt !== (auth.updated_at ?? null));
    if (sessionReset && !previous.loading && !state.loading[platform]
        && previous.generation === state.requestGeneration[platform]
        && state.creators[platform].status !== 'idle') clearCreators(platform);
    // A known verification requirement is terminal until the user checks again.
    // It also replaces cached results from an older session, without another scrape.
    if (platform === 'onlyfans' && (auth?.status === 'verification_required' || auth?.errorCode === 'verification_required')
        && !state.loading[platform] && previous.generation === state.requestGeneration[platform]) {
      state.creators[platform] = {status:'error',creators:[],errorCode:'verification_required',error:verificationMessage(platform)};
      state.selections[platform].clear();
    }
    if (!remote || state.loading[platform] || state.creators[platform].status !== 'idle') continue;
    if (['error','cancelled'].includes(remote.status)) state.creators[platform] = {...remote,creators:[]};
    else if (['loading','ready'].includes(remote.status)) loadCreators(false, platform);
  }
  if (before && !data.jobs.active) {
    const finished = data.jobs.history?.find(job => job.id === before.id);
    if (finished) {
      if (finished.status === 'failed') toast(finished.error || 'The operation could not finish. Check the activity log.', true);
      else if (finished.status === 'cancelled') toast('Operation stopped.');
      else if (finished.manualSetup) toast(finished.manualSetup);
      else toast(finished.kind === 'auth' ? (finished.status === 'completed' ? 'Session saved. Verifying account and subscriptions…' : 'Session saved.') : finished.kind === 'download' ? 'Download completed. See the details below.' : 'Setup finished.');
      if (finished.kind === 'auth') {
        clearCreators(finished.platform);
        if (finished.status === 'completed') {
          feedback('#auto-feedback', 'Session saved. Verifying account and checking subscriptions…');
          loadCreators(true, finished.platform);
        } else {
          feedback('#auto-feedback', finished.error || 'Login stopped.', finished.status === 'failed');
        }
      }
      invalidateRender('tools','connections');
    }
  }
  render();
  return data;
}
async function poll() {
  if (state.polling) return;
  state.polling = true;
  try { await refreshState(); } catch { updateOnline(false); renderLocks(); }
  finally { state.polling = false; setTimeout(poll, activeJob() ? 1500 : 4000); }
}
async function action(button, fn) {
  if (button?.disabled) return;
  state.pending++; renderLocks();
  if (button) button.disabled = true;
  try { await fn(); await refreshState(); }
  catch (error) { toast(error.message, true); }
  finally { state.pending--; if (button) button.disabled = false; renderLocks(); }
}
function navigate() {
  const route = location.hash.slice(1);
  const pages = {library:'Creators',downloads:'Downloads',trials:'Trial OnlyFans',connections:'Connections',tools:'Tools & setup',settings:'Preferences'};
  if (state.page === 'trials' && route !== 'trials') leaveTrials();
  state.page = Object.hasOwn(pages, route) ? route : 'library';
  if (state.page === 'trials' && state.platform !== 'onlyfans') { state.platform = 'onlyfans'; store.set('onlysnap-platform','onlyfans'); $('#auth-raw').value = ''; invalidateRender('creators','connections','settings'); }
  $$('[data-page]').forEach(page => page.hidden = page.dataset.page !== state.page);
  $$('[data-nav]').forEach(link => { link.classList.toggle('active', link.dataset.nav === state.page); if (link.dataset.nav === state.page) link.setAttribute('aria-current','page'); else link.removeAttribute('aria-current'); });
  $('#breadcrumb-page').textContent = pages[state.page];
  document.title = `${pages[state.page]} · OnlySnap`;
  render();
}
function clearCreators(platform) {
  if (!platform || !state.creators[platform]) return;
  stopCreatorPolling(platform);
  state.creators[platform] = {status:'idle',creators:[]}; state.selections[platform].clear(); state.loading[platform] = false; state.requestGeneration[platform]++;
  invalidateRender('creators');
}
function switchPlatform(platform) {
  if (state.platform === platform) return;
  state.platform = platform; store.set('onlysnap-platform',platform); $('#auth-raw').value = ''; $('#creator-search').value = ''; $('#creator-filter').value = 'all';
  feedback('#manual-feedback',''); feedback('#auto-feedback',''); feedback('#settings-feedback','');
  invalidateRender('creators','connections','settings');
  if (platform === 'patreon' && state.page === 'trials') { location.hash = 'library'; navigate(); } else render();
}
function render() {
  const name = platformName(state.platform);
  $('#breadcrumb-platform').textContent = name;
  renderDownloadDirectory();
  $$('[data-platform]').forEach(button => { const on = button.dataset.platform === state.platform; button.classList.toggle('active',on); button.setAttribute('aria-pressed',on); });
  setSessionDot($('#connection-dot')); $('#nav-activity').hidden = !activeJob();
  $('#trials-nav').hidden = state.platform !== 'onlyfans';
  if (state.data?.app?.version) $('#version').textContent = state.data.app.version;
  renderLibrary(); renderConnections(); renderJobs(); renderTools(); renderSettings(); renderTrials(); renderLocks();
  if (state.page === 'trials' && state.online && !state.trials.started) loadTrials();
}
function filteredCreators() {
  const search = $('#creator-search').value.toLowerCase().trim(); const filter = $('#creator-filter').value;
  return state.creators[state.platform].creators.filter(creator => {
    const matches = `${creator.name || ''} ${creator.username || ''}`.toLowerCase().includes(search);
    const tier = String(creator.tier || creator.type || 'Following').toLowerCase();
    return matches && (filter === 'all' || (filter === 'selected' ? selected().has(String(creator.id)) : tier.includes(filter)));
  });
}
function renderLibrary() {
  const name = platformName(state.platform); const configured = isConfigured(); const collection = state.creators[state.platform]; const count = collection.creators.length;
  const health = sessionState(); const expired = health === 'expired'; const checking = collection.status === 'loading'; const verification = verificationRequired();
  const auth = state.data?.platforms?.[state.platform]?.auth || {};
  $('#welcome-eyebrow').textContent = configured ? `YOUR ${name.toUpperCase()} WORKSPACE` : 'MAKE YOURSELF AT HOME';
  $('#welcome-title').textContent = checking ? 'Checking your session…' : verification ? `${verificationLabel()}.` : expired ? `Reconnect your ${name} account.` : health === 'error' ? 'Your session needs a check.' : health === 'unverified' ? 'Let’s check your saved session.' : configured ? 'Your session is ready.' : 'Good things, kept close.';
  $('#welcome-description').textContent = checking ? 'Verifying account access before loading your creators. You can cancel below at any time.' : verification ? verificationMessage() : expired ? 'Your saved cookies are no longer accepted. Sign in again or paste fresh request headers to load your creators.' : health === 'error' ? auth.message || collection.error || 'The last check did not finish. Try again, or refresh your session in Connections.' : health === 'unverified' ? 'Cookies are saved on this computer, but have not been verified. Check your session to load your creators.' : configured ? 'Your account access has been verified. Choose creators to download and follow their progress in Downloads.' : 'Connect your account, choose your creators, and bring your library together. Your downloads stay on your computer.';
  $('#welcome-action').innerHTML = `${checking ? 'Checking session…' : verification ? 'Check again' : expired ? `Reconnect ${name}` : !configured ? `Connect ${name}` : health === 'valid' ? 'Refresh creators' : 'Check session & load'}${icon('arrow-right')}`;
  $('#library-verification-link').hidden = !verification;
  $('#summary-session').textContent = sessionLabel(); setSessionDot($('#summary-session-dot'));
  $('.welcome-note').innerHTML = `${icon(expired || verification ? 'alert' : 'shield')}<span>${verification ? 'Your saved session is kept · Complete verification on OnlyFans' : expired ? 'Session expired · Reconnect to continue' : 'Cookies stored locally · No cloud account'}</span>`;
  $('#summary-creators').textContent = count; $('#nav-creator-count').textContent = count; $('#creator-count').textContent = count; $('#summary-selected').textContent = selected().size;
  $('#summary-creators').nextElementSibling.textContent = count === 1 ? 'creator loaded' : 'creators loaded';
  const visible = filteredCreators();
  if (changed('creators',[state.platform,collection,visible.map(c=>c.id),[...selected()]])) {
    $('#creator-list').innerHTML = visible.map(creator => {
      const id = String(creator.id); const display = creator.name || creator.username || id; const initials = display.split(/\s+/).map(part=>part[0]).slice(0,2).join('').toUpperCase();
      const photo = creator.avatar ? `<img src="/api/avatar?platform=${state.platform}&amp;id=${encodeURIComponent(id)}&amp;v=${encodeURIComponent(creator.avatarVersion || '')}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" width="48" height="48">` : '';
      return `<label class="creator-row${selected().has(id) ? ' selected' : ''}"><span class="creator-identity"><input type="checkbox" data-creator-id="${esc(id)}" aria-label="Select ${esc(display)}" ${selected().has(id)?'checked':''}><span class="creator-avatar"><span>${esc(initials)}</span>${photo}</span><span class="creator-meta"><strong>${esc(display)}</strong><small>${creator.username ? '@'+esc(creator.username) : 'Creator '+esc(id)}</small></span></span><span class="tier-badge">${esc(creator.tier || creator.type || 'Following')}</span><span class="platform-cell">${name}</span></label>`;
    }).join('');
  }
  const loading = collection.status === 'loading'; const failed = collection.status === 'error';
  $('#creators-empty').hidden = visible.length > 0;
  $('#empty-title').textContent = loading ? 'Checking access & loading creators…' : verification ? verificationLabel() : expired ? 'Your OnlyFans session has expired'.replace('OnlyFans',name) : failed ? collection.errorCode === 'timeout' ? 'The request timed out' : 'Could not load your creators' : collection.status === 'cancelled' ? 'Loading cancelled' : count ? 'No matching creators' : collection.status === 'ready' ? 'No creators found' : configured ? 'Check your session to get started' : 'Your library starts here';
  $('#empty-description').textContent = loading ? `This check stops automatically after ${collection.timeoutSeconds || 60} seconds if the platform does not respond.` : verification ? verificationMessage() : expired ? 'Reconnect your account with fresh cookies. Loading has stopped; your downloaded files are kept.' : failed ? collection.error || 'Check your saved session and try again.' : collection.status === 'cancelled' ? 'No new request will run until you choose to try again.' : count ? 'Try another name or change the filter.' : collection.status === 'ready' ? 'No accessible creators were returned for this account. You can refresh the list at any time.' : configured ? 'We will verify the saved cookies before loading your followed creators.' : `Connect your ${name} account to load the creators you follow.`;
  $('#empty-action').hidden = count > 0;
  $('#empty-action').innerHTML = `${loading ? 'Cancel loading' : verification ? 'Check again' : expired ? `Reconnect ${name}` : configured ? failed || collection.status === 'cancelled' ? 'Try again' : 'Check session & load' : 'Connect your account'}${icon(loading ? 'stop' : 'arrow-right')}`;
  $('#refresh-creators').innerHTML = `${icon(loading ? 'stop' : expired ? 'link' : 'refresh')}<span>${loading ? 'Cancel loading' : verification ? 'Check again' : expired ? `Reconnect ${name}` : count ? 'Refresh creators' : 'Load creators'}</span>`;
  $('#select-all').checked = visible.length > 0 && visible.every(creator => selected().has(String(creator.id)));
  $('#select-all').indeterminate = visible.some(creator => selected().has(String(creator.id))) && !$('#select-all').checked;
  $('#select-all').disabled = visible.length === 0;
  $('#selection-bar').hidden = selected().size === 0; $('#selection-count').textContent = selected().size;
  $('#selection-bar strong').textContent = selected().size === 1 ? 'creator selected' : 'creators selected';
  $('#full-scan-option').hidden = state.platform !== 'onlyfans';
  if (state.platform !== 'onlyfans' || !selected().size) $('#force-full-scan').checked = false;
  $('#table-footer-text').textContent = count ? `${visible.length} of ${count} creators shown` : loading ? 'Fetching your library…' : 'Your creators will appear here';
}
function stopCreatorPolling(platform) {
  const request = creatorRequests[platform];
  if (!request) return;
  clearTimeout(request.timer); clearTimeout(request.watchdog); request.controller.abort();
  delete creatorRequests[platform];
}
function finishCreatorLoad(platform, generation, data) {
  if (generation !== state.requestGeneration[platform]) return;
  stopCreatorPolling(platform);
  state.loading[platform] = false;
  if (data.errorCode === 'dependencies_required') data = {...data, status:'error', error:DEPENDENCIES_MESSAGE};
  state.creators[platform] = {...data, creators:Array.isArray(data.creators) ? data.creators : []};
  const available = new Set(state.creators[platform].creators.map(creator=>String(creator.id)));
  state.selections[platform].forEach(id=>{if(!available.has(id))state.selections[platform].delete(id);});
  if (data.errorCode === 'auth_expired' && state.data?.platforms?.[platform]?.auth) {
    Object.assign(state.data.platforms[platform].auth,{status:'expired',message:data.error,errorCode:'auth_expired'});
  } else if (data.errorCode === 'verification_required' && platform === 'onlyfans' && state.data?.platforms?.[platform]?.auth) {
    Object.assign(state.data.platforms[platform].auth,{status:'verification_required',message:data.error || data.message || VERIFICATION_MESSAGE,errorCode:'verification_required'});
  } else if (data.status === 'ready') {
    if (verificationRequired(platform) && state.data?.platforms?.[platform]?.auth) {
      Object.assign(state.data.platforms[platform].auth,{status:'valid',message:'',errorCode:null});
    }
    const count = (data.creators || []).length;
    const msg = `Account verified. ${count} creator${count === 1 ? '' : 's'} loaded.`;
    if (state.platform === platform) {
      feedback('#manual-feedback', msg);
      feedback('#auto-feedback', msg);
    }
    if (platform === 'onlyfans' && state.trials?.notice && state.trials.notice.includes('Updating subscriptions…')) {
      state.trials.notice = state.trials.notice.replace('Updating subscriptions…', 'Subscriptions updated.');
      if (state.page === 'trials') renderTrials();
    }
  } else if (data.status === 'error' && state.platform === platform) {
    const errorMsg = data.error || 'Verification failed.';
    feedback('#manual-feedback', errorMsg, true);
    feedback('#auto-feedback', errorMsg, true);
    if (data.errorCode === 'dependencies_required') {
      $('#dependencies-required-description').textContent = DEPENDENCIES_MESSAGE;
      const dialog = $('#dependencies-required-dialog');
      if (!dialog.open) dialog.showModal();
    }
  }
  if (platform === state.platform) render();
  refreshState().catch(()=>{});
}
function requestCreatorStop(platform) {
  if (creatorStops[platform]) return creatorStops[platform];
  const pending = api('/api/creators/stop',{platform},{timeout:8000}).finally(()=>{
    if (creatorStops[platform] === pending) delete creatorStops[platform];
    renderLocks();
  });
  creatorStops[platform] = pending;
  renderLocks();
  return pending;
}
async function cancelCreatorLoad(platform = state.platform) {
  ++state.requestGeneration[platform];
  stopCreatorPolling(platform);
  state.loading[platform] = false;
  state.creators[platform] = {status:'cancelled',creators:[],error:null,errorCode:null};
  state.selections[platform].clear();
  render();
  try { await requestCreatorStop(platform); await refreshState(); }
  catch(error) { toast(error.message,true); }
}
async function loadCreators(refresh = true, platform = state.platform) {
  if (creatorStops[platform]) {
    try { await creatorStops[platform]; } catch(error) { toast(error.message,true); return; }
  }
  if (refresh && needsReconnect(platform)) { if(platform !== state.platform)switchPlatform(platform); location.hash = 'connections'; return; }
  if (state.loading[platform]) return;
  state.loading[platform] = true; state.creators[platform] = {...state.creators[platform],status:'loading',error:null,errorCode:null};
  const generation = ++state.requestGeneration[platform];
  const request = {controller:new AbortController(),timer:null,watchdog:null,deadline:Date.now()+MAX_CREATOR_WAIT};
  creatorRequests[platform] = request;
  function timedOut() {
    if (generation !== state.requestGeneration[platform]) return;
    finishCreatorLoad(platform,generation,{status:'error',creators:[],errorCode:'timeout',error:'OnlyFans did not finish responding. Loading has stopped. Try again, or check your session in Connections.'.replace('OnlyFans',platformName(platform))});
    // Release server work too; keep the timeout message visible instead of polling forever.
    requestCreatorStop(platform).catch(()=>{});
  }
  request.watchdog = setTimeout(timedOut,MAX_CREATOR_WAIT);
  if (platform === state.platform) render();
  async function check(first) {
    if (generation !== state.requestGeneration[platform] || !state.loading[platform]) return;
    if (Date.now() >= request.deadline) { timedOut(); return; }
    try {
      const data = await api(`/api/creators?platform=${platform}${first && refresh ? '&refresh=1' : ''}`,undefined,{timeout:Math.min(8000,Math.max(1,request.deadline-Date.now())),signal:request.controller.signal});
      if (generation !== state.requestGeneration[platform] || !state.loading[platform] || creatorRequests[platform] !== request) return;
      state.creators[platform] = {...data,creators:Array.isArray(data.creators) ? data.creators : []};
      if (data.status === 'loading') {
        const started = Date.parse(data.startedAt);
        if (Number.isFinite(started)) {
          request.deadline = Math.min(request.deadline,started+(Math.min(60,Number(data.timeoutSeconds)||60)+10)*1000);
          clearTimeout(request.watchdog); request.watchdog = setTimeout(timedOut,Math.max(1,request.deadline-Date.now()));
        }
        request.timer = setTimeout(()=>check(false),1000);
      } else if (['ready','error','cancelled'].includes(data.status)) finishCreatorLoad(platform,generation,data);
      else {
        // An idle status means the server cancelled or reset the work. Do not start it again.
        finishCreatorLoad(platform,generation,{status:'cancelled',creators:[],error:null,errorCode:null});
      }
    } catch (error) {
      if (generation !== state.requestGeneration[platform] || !state.loading[platform]) return;
      finishCreatorLoad(platform,generation,{status:'error',creators:[],error:error.message,errorCode:error.code || 'network_error'});
      if (error.code !== 'dependencies_required') requestCreatorStop(platform).catch(()=>{});
    }
    if (platform === state.platform) render();
  }
  await check(true);
}
function renderConnections() {
  const browsers = state.data?.browsers || {};
  const available = browsers.available || [];
  const mac = isMacPlatform();
  const manualOnly = !!browsers.manualOnly || mac;
  const allowAuto = !!browsers.autoLoginAvailable && !manualOnly;
  if (manualOnly) state.login = 'manual';
  const connection = authJob();
  const health = ['onlyfans','patreon'].map(platform=>sessionState(platform));
  const lastConnection = state.data?.jobs?.history?.find(job=>job.kind==='auth' && job.platform===state.platform);
  // Local discovery can finish after the server has already reported valid.
  // Include derived health so a cached Checking label cannot survive completion.
  if (changed('connections',[state.platform,state.data?.platforms,browsers,health,connection,lastConnection,manualOnly])) {
    const name = platformName(state.platform);
    $('#connect-platform').textContent = name; $('#settings-platform').textContent = name;
    $('#connect-symbol').className = `platform-symbol ${state.platform === 'onlyfans' ? 'of' : 'patreon'}`; $('#connect-symbol').textContent = state.platform === 'onlyfans' ? 'of' : 'p';
    $('#account-strip').innerHTML = ['onlyfans','patreon'].map(platform=>`<div class="account-item${platform===state.platform?' current':''}"><span class="platform-symbol ${platform==='onlyfans'?'of':'patreon'}">${platform==='onlyfans'?'of':'p'}</span><div><span class="account-name">${platformName(platform)}</span><span class="account-status"><i class="small-dot ${connection?.platform===platform?'checking':sessionState(platform)==='valid'?'ready':sessionState(platform)==='expired'?'expired':sessionState(platform)==='verification_required'?'verification':''}"></i>${connection?.platform===platform?'Connecting…':sessionLabel(platform)}</span></div>${isConfigured(platform)?`<button type="button" class="text-button" data-disconnect="${platform}">Remove</button>`:`<button type="button" class="text-button" data-connect="${platform}">Connect</button>`}</div>`).join('');
    const currentAuth = state.data?.platforms?.[state.platform]?.auth || {};
    const verification = verificationRequired();
    $('#connection-session-notice').hidden = !verification && !['expired','error'].includes(sessionState());
    $('#connection-session-notice').classList.toggle('verification',verification);
    $('#connection-session-message').textContent = verification ? verificationMessage() : currentAuth.message || (sessionState()==='expired' ? `Your ${name} session has expired. Sign in again or paste fresh request headers below.` : 'Session check failed. Try again or replace your saved session below.');
    $('#connection-verification-actions').hidden = !verification;
    $('#verification-recheck').textContent = state.loading[state.platform] ? 'Cancel check' : 'Check again';
    const chosen = $('#browser-select').value || 'auto';
    $('#browser-select').innerHTML = '<option value="auto">Recommended available browser</option>' + available.map(browser=>`<option value="${esc(browser.id)}">${esc(browser.name)}</option>`).join('');
    $('#browser-select').value = chosen === 'auto' || available.some(browser=>browser.id===chosen) ? chosen : 'auto';
    $('#manual-hint').textContent = (manualOnly ? 'Use Paste manually on macOS, Linux, and servers. ' : '') + (state.platform === 'onlyfans' ? 'Include Cookie, User-Agent, User-Id and X-Bc from an authenticated OnlyFans API request.' : 'Include Cookie (with session_id) and User-Agent from an authenticated Patreon request.');
    $('#browser-session-note').textContent = state.platform === 'onlyfans' ? 'OnlySnap checks the OnlyFans account before saving and closing. Once signed in, account access and subscriptions are automatically verified.' : 'Your current session is kept until the new login succeeds. Once signed in, account access and subscriptions are automatically verified.';
    $('#site-login-link').href = state.platform === 'onlyfans' ? 'https://onlyfans.com/my/chats/' : 'https://www.patreon.com/messages/?mode=user&tab=chats';
    $('#site-login-link').innerHTML = `${name} ${state.platform === 'onlyfans' ? 'chats' : 'messages'}<span>${icon('arrow-up-right')}</span>`;
    $('#manual-step').textContent = state.platform === 'onlyfans' ? 'onlyfans.com/api2/v2/chats?limit=10&...' : 'patreon.com/_next/data/.../messages.json?mode=user&tab=chats';
    if (connection) feedback('#auto-feedback',connection.platform===state.platform ? connection.status==='stopping' ? 'Closing the login window…' : connection.message || 'Complete sign-in in the OnlySnap browser window.' : `Connecting ${platformName(connection.platform)}. Finish or cancel that connection first.`);
    else if (!allowAuto) feedback('#auto-feedback',browsers.message || (manualOnly ? 'Use Paste manually on macOS, Linux, and servers.' : 'Install browser login support in Tools, or use Paste manually.'));
    else if (state.loading[state.platform]) feedback('#auto-feedback', 'Verifying account and checking subscriptions…');
    else if (lastConnection) feedback('#auto-feedback',lastConnection.status==='completed' ? (sessionState()==='valid' ? `Account verified. ${state.creators[state.platform].creators.length} creator${state.creators[state.platform].creators.length === 1 ? '' : 's'} loaded.` : 'Session saved. Verifying account and checking subscriptions…') : lastConnection.status==='cancelled' ? 'Login cancelled. You can open the window again.' : lastConnection.error || 'Login could not finish. Try again or paste headers manually.',lastConnection.status==='failed');
    else feedback('#auto-feedback','No extension needed. Choose Switch account if you want to sign in with a different account.');
  }
  $('#cancel-browser-login').hidden = !connection;
  $('#cancel-browser-login').textContent = connection?.status==='stopping' ? 'Closing window…' : 'Cancel connection';
  $('#auto-tab').disabled = manualOnly;
  $('#auto-tab').hidden = manualOnly;
  if ($('#auto-tab').style) $('#auto-tab').style.display = manualOnly ? 'none' : '';
  $('#auto-tab').setAttribute('aria-disabled',String(manualOnly));
  $('#auto-tab').title = manualOnly ? (mac ? 'Browser login is unavailable on macOS due to TLS incompatibility. Use Paste manually.' : 'Browser login is available only on Windows desktops. Use Paste manually on this computer.') : '';
  $('#auto-tab').setAttribute('aria-selected',state.login === 'auto'); $('#manual-tab').setAttribute('aria-selected',state.login === 'manual');
  $$('[data-login]').forEach(button=>{button.classList.toggle('active',button.dataset.login===state.login);button.tabIndex=button.dataset.login===state.login?0:-1;});
  $('#auto-panel').hidden = manualOnly || state.login !== 'auto';
  $('#manual-panel').hidden = !manualOnly && state.login !== 'manual';
}
function trialSourceKey(data) {
  const source = data?.platforms?.onlyfans;
  return JSON.stringify([data?.token,source?.auth?.configured,source?.auth?.updated_at,source?.settings?.trial_links_file]);
}
function cancelTrialConfirmation() { state.trials.pending = null; $('#trial-confirm-dialog').close(); }
let trialAbort = null;
let profileAbort = null;
function leaveTrials() {
  if (trialAbort) { trialAbort.abort(); trialAbort = null; }
  if (profileAbort) { profileAbort.abort(); profileAbort = null; }
  cancelTrialConfirmation(); state.trials.generation++; state.trials.loading = false;
  // A request already submitted may finish, but it cannot open a dialog on another page.
  if (!state.trials.catalog) state.trials.started = false;
}
function resetTrials() {
  leaveTrials(); Object.assign(state.trials,{catalog:null,error:'',notice:'',started:false,selected:null,selectedCode:null,page:1,hydrated:new Set()});
  store.set('onlysnap-trials-page', '1');
  store.set('onlysnap-trials-selected', '');
  invalidateRender('trials-grid','trials-detail');
}
function selectedTrialGroup() { return state.trials.catalog?.groups?.find(group => group.key === state.trials.selected); }
function trialDuration(days) { return Number(days) > 0 ? `${Number(days)} day${Number(days) === 1 ? '' : 's'}` : 'Duration not checked'; }
function trialAvatar(group) {
  const initials = String(group.name || group.username || '?').trim().split(/\s+/).slice(0,2).map(part=>part[0]).join('').toUpperCase();
  const src = `/api/trials/avatar?username=${encodeURIComponent(group.username)}&v=${encodeURIComponent(group.avatarVersion || '0')}`;
  return `<span class="trial-avatar"><span>${esc(initials)}</span>${group.hasAvatar ? `<img src="${esc(src)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">` : ''}</span>`;
}
function renderTrials() {
  const t = state.trials, catalog = t.catalog, groups = catalog?.groups || [];
  const blocked = needsReconnect('onlyfans') || verificationRequired('onlyfans');
  if (blocked && t.pending) cancelTrialConfirmation();
  const notice = verificationRequired('onlyfans') ? verificationMessage('onlyfans') : t.error || t.notice || (needsReconnect('onlyfans') ? 'Connect your OnlyFans account in Connections to check and use trials.' : '');
  $('#trials-status').hidden = !notice; $('#trials-status').textContent = notice;
  $('#trials-status').classList.toggle('error',!!t.error);
  $('#trials-summary').textContent = catalog ? `${catalog.creatorCount} creators · ${catalog.visibleLinks} trial links · ${catalog.hiddenSubscribedLinks} subscribed links hidden` : t.loading ? 'Reading your saved trial links…' : 'Your saved links will appear here.';
  $('#trials-grid').setAttribute('aria-busy',String(t.loading));
  if (changed('trials-grid',[catalog,t.selected,groups.length ? null : t.loading,t.error])) {
    $('#trials-grid').innerHTML = groups.length ? groups.map(group=>`<button type="button" class="trial-card${t.selected === group.key ? ' selected' : ''}" data-trial-creator="${esc(group.key)}" aria-pressed="${t.selected === group.key}">${trialAvatar(group)}<span class="trial-card-copy"><strong>${esc(group.name || group.username)}</strong><span>@${esc(group.username)}</span><span class="trial-count">${Number(group.trialCount) || 0} trial${Number(group.trialCount) === 1 ? '' : 's'}${icon('arrow-right')}</span></span></button>`).join('')
      : `<div class="panel trials-empty"><span class="empty-icon">${icon(t.error ? 'alert' : 'ticket')}</span><h3>${t.loading ? 'Loading your trial catalog…' : t.error ? 'The catalog could not load' : t.search ? 'No creators match your search' : 'Add your trial links'}</h3><p>${t.loading ? 'Reading your local file and saved profiles.' : t.error ? 'Use Reload links to try again.' : t.search ? 'Try a different name or username.' : 'Set your existing TXT file in OnlyFans Preferences, then choose Reload links.'}</p>${!t.loading && !t.search ? '<a class="text-button" href="#settings">Open Preferences</a>' : ''}</div>`;
  }
  const group = selectedTrialGroup();
  if (changed('trials-detail',[group,t.selectedCode,t.busy,blocked,state.online,t.loading])) {
    if (!group) $('#trials-detail').innerHTML = `<div class="trials-detail-empty"><span class="method-icon">${icon('ticket')}</span><h3>Select a creator</h3><p>Choose a profile to see its saved trials and check a link.</p></div>`;
    else {
      const trials = group.trials || [];
      if (!trials.some(trial=>trial.code === t.selectedCode)) t.selectedCode = trials[0]?.code || null;
      $('#trials-detail').innerHTML = `<div class="trial-profile">${trialAvatar(group)}<div><h2>${esc(group.name || group.username)}</h2><p>@${esc(group.username)}</p></div></div><label class="field-label" for="trial-code">Choose a trial</label><select id="trial-code" class="full-width" ${t.busy || t.loading ? 'disabled' : ''}>${trials.map((trial,index)=>`<option value="${esc(trial.code)}" ${trial.code === t.selectedCode ? 'selected' : ''}>Trial ${index+1} · ${trialDuration(trial.days)}</option>`).join('')}</select><p class="field-hint">The duration is confirmed when you check the trial. You decide whether to subscribe after the check.</p><button type="button" class="button primary full-width" id="check-trial" ${t.busy || t.loading || !state.online || blocked || !trials.length ? 'disabled' : ''}>${icon(t.busy ? 'refresh' : 'ticket')}${t.busy === 'check' ? 'Checking trial…' : t.busy === 'claim' ? 'Subscribing…' : 'Check trial'}</button>${blocked ? '<a class="text-button trial-connect" href="#connections">Manage OnlyFans connection</a>' : ''}<p class="trial-file-note">Only confirmed invalid or used links are removed from your file. Unclear errors keep the link.</p>`;
    }
  }
  $('#reload-trials').disabled = !state.online || t.loading || !!t.busy;
  $('#trials-search').disabled = !!t.busy;
  $('#trials-prev').disabled = !state.online || t.loading || !!t.busy || !catalog || catalog.page <= 1;
  $('#trials-next').disabled = !state.online || t.loading || !!t.busy || !catalog || catalog.page >= catalog.pageCount;
  $('#trials-page-label').textContent = `Page ${catalog?.page || 1} of ${catalog?.pageCount || 1}`;
  $('#trial-confirm-accept').disabled = !state.online || !!t.busy || !t.pending;
}
async function hydrateTrialProfiles(groups, generation) {
  const t = state.trials;
  if (!isConfigured('onlyfans') || needsReconnect('onlyfans') || verificationRequired('onlyfans')) return;
  const usernames = groups.filter(group=>!group.profileComplete && !t.hydrated.has(group.username)).map(group=>group.username);
  if (!usernames.length) return;
  usernames.forEach(username=>t.hydrated.add(username));
  if (profileAbort) { profileAbort.abort(); profileAbort = null; }
  const controller = new AbortController();
  profileAbort = controller;
  try {
    const result = await api('/api/trials/profiles',{usernames},{timeout:35000, signal: controller.signal});
    if (!result.updated || generation !== t.generation || t.busy || state.page !== 'trials') return;
    const catalog = await api(`/api/trials/catalog?search=${encodeURIComponent(t.search)}&page=${t.page}`,undefined,{timeout:25000, signal: controller.signal});
    if (generation !== t.generation) return;
    t.catalog = catalog; t.page = catalog.page; renderTrials();
  } catch (error) {
    if (error.code === 'cancelled' || error.name === 'AbortError') return;
    /* Cached names and initials stay usable; explicit reload can retry. */
  } finally {
    if (profileAbort === controller) profileAbort = null;
  }
}
async function loadTrials({reload = false, background = false} = {}) {
  if (state.platform !== 'onlyfans' || !state.online) return;
  if (trialAbort) { trialAbort.abort(); trialAbort = null; }
  if (profileAbort) { profileAbort.abort(); profileAbort = null; }
  const controller = new AbortController();
  trialAbort = controller;
  const t = state.trials, generation = ++t.generation;
  t.started = true; t.loading = !background || !t.catalog; t.error = ''; cancelTrialConfirmation();
  if (reload) { t.hydrated.clear(); t.notice = ''; }
  renderTrials();
  try {
    if (reload) await api('/api/trials/reload',{}, {timeout:75000, signal: controller.signal});
    if (generation !== t.generation) return;
    const catalog = await api(`/api/trials/catalog?search=${encodeURIComponent(t.search)}&page=${t.page}`,undefined,{timeout:25000, signal: controller.signal});
    if (generation !== t.generation || state.platform !== 'onlyfans') return;
    t.catalog = catalog; t.page = catalog.page;
    store.set('onlysnap-trials-page', String(t.page));
    if (!catalog.groups?.some(group=>group.key === t.selected)) { t.selected = null; t.selectedCode = null; store.set('onlysnap-trials-selected', ''); }
    else if (t.selected) { store.set('onlysnap-trials-selected', t.selected); }
    hydrateTrialProfiles(catalog.groups || [],generation);
  } catch (error) {
    if (error.code === 'cancelled' || error.name === 'AbortError') return;
    if (generation === t.generation) t.error = error.message;
  }
  finally {
    if (trialAbort === controller) trialAbort = null;
    if (generation === t.generation) { t.loading = false; renderTrials(); }
  }
}
async function checkTrial(code) {
  const t = state.trials;
  if (state.platform !== 'onlyfans' || state.page !== 'trials' || !state.online || t.loading || t.busy || needsReconnect('onlyfans') || verificationRequired('onlyfans')) return;
  if (!t.catalog?.groups?.some(group=>group.trials?.some(trial=>trial.code === code))) return;
  const generation = t.generation;
  t.busy = 'check'; t.error = ''; t.notice = ''; cancelTrialConfirmation(); renderTrials();
  try {
    const result = await api('/api/trials/check',{code},{timeout:75000});
    if (generation !== t.generation || state.platform !== 'onlyfans' || state.page !== 'trials') return;
    if (!result.ok || !result.trial || result.trial.code !== code) throw new Error(result.message || 'The trial could not be verified.');
    t.pending = result.trial;
    $('#trial-confirm-description').textContent = `${result.trial.name || result.trial.username} · ${trialDuration(result.trial.days)}. This trial passed the availability check.`;
    $('#trial-confirm-dialog').showModal();
  } catch (error) {
    if (generation !== t.generation) return;
    if (error.data?.invalid || error.data?.alreadySubscribed) await loadTrials();
    t.error = error.message;
  } finally { t.busy = ''; renderTrials(); }
}
async function claimTrial() {
  const t = state.trials, trial = t.pending;
  if (!trial || t.busy || !state.online || state.platform !== 'onlyfans' || state.page !== 'trials' || needsReconnect('onlyfans') || verificationRequired('onlyfans')) return;
  const generation = t.generation;
  const claimedGroup = t.catalog?.groups?.find(group=>group.trials?.some(item=>item.code === trial.code));
  // Consume the local confirmation before sending; a timeout is never retried automatically.
  t.busy = 'claim'; t.error = ''; cancelTrialConfirmation(); renderTrials();
  try {
    const result = await api('/api/trials/claim',{code:trial.code},{timeout:75000});
    if (generation !== t.generation) return;
    if (!result.ok) throw new Error(result.message || 'The subscription could not be confirmed.');
    t.notice = `Subscribed to ${trial.name || trial.username}. Updating subscriptions…`;
    toast(t.notice);
    if (claimedGroup && t.catalog) {
      const removedLinks = claimedGroup.trialCount || claimedGroup.trials.length;
      t.catalog = {...t.catalog, creatorCount:Math.max(0,t.catalog.creatorCount-1),
        visibleLinks:Math.max(0,t.catalog.visibleLinks-removedLinks),
        hiddenSubscribedLinks:t.catalog.hiddenSubscribedLinks+removedLinks, ...result.stats,
        filteredCreators:Math.max(0,t.catalog.filteredCreators-1),
        groups:t.catalog.groups.filter(group=>group.key !== claimedGroup.key)};
      if (t.selected === claimedGroup.key) { t.selected = null; t.selectedCode = null; store.set('onlysnap-trials-selected',''); }
    }
    // The confirmed subscription is complete. Refresh both lists in the
    // background so the next creator stays immediately usable.
    loadTrials({background:true});
    loadCreators(true, 'onlyfans');
  } catch (error) {
    if (generation !== t.generation) return;
    if (error.data?.invalid || error.data?.alreadySubscribed) await loadTrials();
    t.error = error.code === 'timeout' || error.code === 'network_error' ? 'The subscription result could not be confirmed. Check your OnlyFans subscriptions before trying this trial again.' : error.message;
  } finally { t.busy = ''; renderTrials(); }
}
const jobName = job => ({download:`${platformName(job?.platform)} download`,auth:`${platformName(job?.platform)} connection`,tools:'Media tool setup',dependencies:'Dependency setup'})[job?.kind] || 'Operation';
const jobIcon = job => ({download:'download',auth:'link',tools:'tool',dependencies:'box'})[job?.kind] || 'info';
const statusText = status => ({queued:'Queued',running:'Running',stopping:'Stopping',completed:'Completed',failed:'Failed',cancelled:'Stopped'})[status] || status || 'Waiting';
function formatDate(value, timeOnly = false) { try { const date = new Date(value); if (Number.isNaN(date.getTime())) return ''; return timeOnly ? date.toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit',second:'2-digit'}) : date.toLocaleString('en-GB',{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}); } catch { return ''; } }
const folderRequests = new Set();
const folderRequestKey = (jobId, creatorId) => JSON.stringify([String(jobId), String(creatorId)]);
function renderJobFolders(job) {
  if (job.kind !== 'download' || !job.folders?.length) return '';
  return `<section class="job-folders" aria-label="Creator download folders"><h3 class="job-folder-heading">Download folders</h3>${job.folders.map(folder => {
    const opening = folderRequests.has(folderRequestKey(job.id, folder.creatorId));
    const canOpen = folder.available && state.data?.folderOpenAvailable;
    const note = !folder.available ? 'Folder is not available yet, or has been moved.' : !state.data?.folderOpenAvailable ? 'Open this path on the computer running OnlySnap. No desktop file manager is available.' : '';
    return `<div class="job-folder-row"><div class="job-folder-copy"><strong>${esc(folder.name || folder.creatorId)}</strong><span class="job-folder-path" title="${esc(folder.path)}">${esc(folder.path)}</span>${note ? `<small class="job-folder-note">${esc(note)}</small>` : ''}</div>${canOpen ? `<button type="button" class="button secondary open-folder-button" data-open-folder="${esc(folder.creatorId)}" data-folder-job="${esc(job.id)}" ${opening || !state.online ? 'disabled' : ''}>${icon('folder')}${opening ? 'Opening…' : 'Open folder'}</button>` : ''}</div>`;
  }).join('')}</section>`;
}
function renderActivityLog(job) {
  if (!job?.logs?.length) return '<div class="log-placeholder">Activity will appear when you start a download or setup task.</div>';
  const groups = [];
  for (const line of job.logs) {
    const time = formatDate(line.time, true);
    let group = groups[groups.length - 1];
    if (!group || group.time !== time) { group = {time, lines: []}; groups.push(group); }
    group.lines.push(line);
  }
  return groups.map(group => `<div class="log-group"><span class="log-time">${esc(group.time)}</span><div class="log-messages">${group.lines.map(line => {
    const level = ['error','success','warning'].includes(line.level) ? line.level : '';
    const completion = job.kind === 'download' && job.status === 'completed' && /^download completed\.?$/i.test(String(line.message).trim());
    return `<div class="log-entry ${level}${completion ? ' completion' : ''}">${completion ? icon('check-circle') : ''}<span>${esc(line.message)}</span></div>`;
  }).join('')}</div></div>`).join('');
}
async function openJobFolder(button) {
  if (button.disabled) return;
  const jobId = button.dataset.folderJob;
  const creatorId = button.dataset.openFolder;
  const jobs = state.data?.jobs;
  const job = [jobs?.active, ...(jobs?.history || [])].find(item => item?.id === jobId);
  const folder = job?.folders?.find(item => String(item.creatorId) === String(creatorId));
  if (job?.kind !== 'download' || !folder?.available || !state.data?.folderOpenAvailable || !state.online) return;
  const key = folderRequestKey(jobId, creatorId);
  if (folderRequests.has(key)) return;
  folderRequests.add(key); renderJobs();
  try {
    const result = await api('/api/folders/open', {jobId, creatorId});
    if (result.foreground === false) toast(result.message || 'The folder is open, but Windows kept it in the background. Select its Explorer window from the taskbar.', true);
  }
  catch (error) { toast(error.message, true); }
  finally { folderRequests.delete(key); renderJobs(); }
}
function renderJobs() {
  const jobs = state.data?.jobs || {active:null,history:[]};
  const focus = jobs.active || jobs.history.find(job=>job.id===state.historyJob) || jobs.history[0];
  if (!changed('jobs',[jobs,state.historyJob,state.data?.folderOpenAvailable,state.online,[...folderRequests]])) return;
  if (!focus) $('#active-job').innerHTML = `<div class="idle-job"><span class="empty-icon">${icon('download')}</span><div><h2>Nothing in the queue. Yet.</h2><p>Choose creators from your library to start a download.</p></div><a href="#library" class="button secondary">Browse creators ${icon('arrow-right')}</a></div>`;
  else {
    const progress = Math.max(0,Math.min(100,Number(focus.progress)||0)); const running = ['queued','running','stopping'].includes(focus.status);
    const creatorName = typeof focus.creator === 'object' && focus.creator ? (focus.creator.name || focus.creator.username || focus.creator.id) : focus.creator;
    const subtitle = creatorName ? `${creatorName} · Creator ${Math.min((focus.current||0)+1,focus.total||1)} of ${focus.total||1}` : focus.platform ? `${platformName(focus.platform)} workspace` : 'Local workspace';
    const completedDownload = focus.kind === 'download' && focus.status === 'completed';
    const title = completedDownload ? 'Download completed' : focus.kind === 'download' && focus.status === 'failed' ? 'Download failed' : focus.kind === 'download' && focus.status === 'cancelled' ? 'Download stopped' : jobName(focus);
    const message = completedDownload ? 'Download completed.' : focus.error || focus.message || 'Preparing…';
    $('#active-job').innerHTML = `<div class="job-top"><div class="job-title"><span class="method-icon">${icon(completedDownload ? 'check-circle' : jobIcon(focus))}</span><div><h2>${esc(title)}</h2><p>${esc(subtitle)}</p></div></div><span class="status-pill ${esc(focus.status)}">${esc(statusText(focus.status))}</span></div><div class="progress-caption"><span>${esc(message)}</span><strong>${progress}%</strong></div><div class="progress-track" role="progressbar" aria-label="Current operation" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${progress}"><div class="progress-fill${running && !progress ? ' indeterminate' : ''}" style="width:${running && !progress ? 25 : progress}%"></div></div><div class="job-bottom"><span>${focus.startedAt?'Started '+esc(formatDate(focus.startedAt)):'Preparing operation'}${focus.finishedAt?' · Finished '+esc(formatDate(focus.finishedAt)):''}</span>${running ? `<button type="button" class="text-button" id="stop-job" ${focus.status==='stopping'?'disabled':''}>${icon('stop')}${focus.status==='stopping'?'Stopping…':'Stop operation'}</button>` : '<span>View details below</span>'}</div>${renderJobFolders(focus)}`;
  }
  const log = $('#activity-log');
  log.innerHTML = renderActivityLog(focus);
  if ($('#follow-log').checked) log.scrollTop = log.scrollHeight;
  $('#job-history').innerHTML = jobs.history.length ? jobs.history.map(job=>`<button type="button" class="history-row" data-history="${esc(job.id)}"><span class="history-icon">${icon(jobIcon(job))}</span><div><strong>${esc(jobName(job))}</strong><small>${esc(formatDate(job.createdAt))}${job.total?' · '+esc(job.total)+(job.total===1?' creator':' creators'):''}</small></div><span class="status-pill ${esc(job.status)}">${esc(statusText(job.status))}</span></button>`).join('') : '<div class="history-empty">Completed operations will appear here.</div>';
}
function toolsList() { const tools = state.data?.tools; return Array.isArray(tools) ? tools : tools?.items || []; }
function renderTools() {
  const tools = toolsList(); const deps = state.data?.dependencies || {}; const running = isBusy();
  const manualOnly = !!state.data?.browsers?.manualOnly || isMacPlatform();
  if (!changed('tools',[tools,deps,running,manualOnly])) return;
  const ready = tools.filter(tool=>(tool.status || tool.state)==='ready').length; const installable = tools.some(tool=>(tool.status||tool.state)!=='ready' && tool.installable);
  const allReady = tools.length > 0 && ready === tools.length;
  $('#tools-overview').innerHTML = `<span class="method-icon">${icon(allReady?'check-circle':'tool')}</span><div><h2>${allReady?'All tools are ready.':tools.length?`${ready} of ${tools.length} tools are ready.`:'Checking your workspace…'}</h2><p>${allReady?'Everything is in place. Existing tools will be kept.':'Only missing or broken components need your attention.'}</p></div><button type="button" class="button ${allReady?'secondary':'primary'}" data-install-tool="missing" ${!installable || running?'disabled':''}>${icon(allReady?'check':'download')}${allReady?'You’re all set':'Install missing tools'}</button>`;
  const descriptions = {ffmpeg:'Processes and combines downloaded audio and video.',mp4decrypt:'Provides the decryption utility used by the existing scraper.','N_m3u8DL-RE':'Downloads media streams for the scraper’s video workflow.'};
  const icons = {ffmpeg:'film',mp4decrypt:'key','N_m3u8DL-RE':'download'};
  $('#tools-grid').innerHTML = tools.map(tool=>{
    const result = tool.status || tool.state; const ok = result === 'ready';
    const status = !ok && tool.installable === false ? 'unsupported' : result;
    const detail = [tool.version,tool.path,result === 'broken' && tool.installable && tool.message].filter(Boolean).join(' · ');
    return `<article class="tool-card"><div class="tool-card-head"><span class="tool-icon">${icon(icons[tool.id] || 'tool')}</span><span class="status-pill ${esc(status)}">${esc({ready:'Ready',missing:'Missing',broken:'Needs repair',unsupported:'Manual setup'}[status] || status)}</span></div><h3>${esc(tool.name)}</h3><p>${esc(descriptions[tool.id] || 'Media processing utility.')}</p><div class="tool-detail">${esc(detail || tool.detail || tool.message || 'Not found on this computer.')}</div>${ok?`<span class="tool-ready">${icon('check-circle')}Installed & checked</span>`:tool.installable?`<button type="button" class="button secondary" data-install-tool="${esc(tool.id)}" ${running?'disabled':''}>${icon('download')}${status==='broken'?'Repair tool':'Install tool'}</button>`:`<span class="tool-feedback">${esc(tool.message || 'Install this tool for your operating system, then check again.')}</span>`}</article>`;
  }).join('');
  const packages = deps.items || []; const core = packages.filter(item=>!item.optional); const missing = core.filter(item=>!item.installed); const browser = packages.find(item=>item.id==='playwright');
  const browserSupport = manualOnly ? `<div class="dependency-row"><span>${icon('clipboard')}</span><div><h3>Connection method</h3><p>Use Paste manually on macOS, Linux, and servers.</p></div><span class="status-pill">Manual login</span></div>` : `<div class="dependency-row"><span>${icon('globe')}</span><div><h3>Browser login support</h3><p>Opens the separate OnlySnap login window. No browser extension is required.</p></div>${browser?.installed?'<span class="status-pill ready">Ready</span>':`<button type="button" class="button secondary" data-install-deps="browser" ${running?'disabled':''}>Install support</button>`}</div>`;
  $('#dependencies-panel').innerHTML = `<div class="dependency-row"><span>${icon('box')}</span><div><h3>Scraper dependencies</h3><p>${core.length ? missing.length ? 'Missing: '+esc(missing.map(item=>item.name).join(', ')) : 'All Python packages required by the scrapers are available.' : 'Checking installed Python packages…'}</p></div>${missing.length?`<button type="button" class="button secondary" data-install-deps="scraper" ${running?'disabled':''}>Install missing</button>`:`<span class="status-pill ${core.length?'ready':''}">${core.length?'Ready':'Checking'}</span>`}</div>${browserSupport}`;
}
const SETTINGS = [
  ['thread_workers_count','Concurrent downloads','Number of files to download at once. Between 1 and 20.','number'],
  ['custom_filename_prefix','Filename prefix','Optional text before every filename. Changing it can cause files to download again.','text'],
  ['watermark_text','Photo watermark','Optional text to place on downloaded photos. Leave blank to keep the original.','text'],
  ['no_year_folders','Skip year folders','Save files without creating a folder for each year.','boolean'],
  ['use_month_names','Month names','Include month names in date folders.','boolean'],
  ['use_month_numbers','Month numbers','Include month numbers in date folders.','boolean'],
  ['disable_cover_highlights','Skip highlight covers','Download the highlight media without its cover image.','boolean'],
  ['disable_folder_highlights','Keep highlights together','Save highlights without creating individual highlight folders.','boolean'],
  ['disable_download_post_with_txt','Skip post text','Keep media organized by type instead of text-and-media post folders.','boolean'],
  ['download_tagged_posts','Include tagged posts','Include posts marked with advertising or promotional tags.','boolean'],
  ['merge_tagged_media','Keep tagged media together','Use one tagged-media folder when tagged posts are included.','boolean'],
  ['download_labels','Include custom lists','Download media from the creator’s labels and custom lists.','boolean']
];
const downloadFolderSaves = {};
function folderSave(platform = state.platform) {
  return downloadFolderSaves[platform] ||= {revision:0, status:'idle', error:'', timer:null, promise:null};
}
function downloadSettingsVersions() {
  return Object.fromEntries(['onlyfans','patreon'].map(platform => [platform,folderSave(platform).revision]));
}
function mergeDownloadSettingsSnapshot(data, versions) {
  for (const platform of ['onlyfans','patreon']) {
    const record = folderSave(platform); const current = state.data?.platforms?.[platform];
    if (current && data.platforms?.[platform] && (record.promise || record.revision !== versions[platform])) {
      data.platforms[platform].settings = {...current.settings};
      data.platforms[platform].downloadDirectory = {...current.downloadDirectory};
    }
  }
}
function folderDraft(platform = state.platform) {
  return String(state.settingsDraft[platform]?.download_directory ?? state.data?.platforms?.[platform]?.settings?.download_directory ?? '').trim();
}
function folderChanged(platform = state.platform) {
  return folderDraft(platform) !== String(state.data?.platforms?.[platform]?.settings?.download_directory ?? '').trim();
}
function folderPending(platform = state.platform) {
  const record = folderSave(platform);
  return !!record.promise || !!record.timer || folderChanged(platform) || record.status === 'error';
}
function pruneSettingsDraft(platform) {
  const draft = state.settingsDraft[platform]; const saved = state.data?.platforms?.[platform]?.settings || {};
  if (draft && !folderSave(platform).promise && Object.keys(draft).every(key => draft[key] === saved[key])) delete state.settingsDraft[platform];
}
function renderDownloadDirectory() {
  const directory = state.data?.platforms?.[state.platform]?.downloadDirectory?.path || `Profiles/${platformName(state.platform)}`;
  const record = folderSave();
  const prefix = record.status === 'error' ? 'Folder not saved · ' : folderPending() ? 'Saving folder… · ' : '';
  $('#folder-path').textContent = `${prefix}Saved in ${directory}`; $('#folder-path').title = directory;
}
function directoryFeedback() {
  const record = folderSave();
  const message = record.status === 'error' ? record.error : folderPending() ? 'Saving download folder…' : record.status === 'saved' ? 'Download folder saved.' : 'Folder changes save automatically.';
  feedback('#download-folder-feedback', message, record.status === 'error');
  renderDownloadDirectory();
}
function renderSettings() {
  const saved = state.data?.platforms?.[state.platform]?.settings;
  const directory = state.data?.platforms?.[state.platform]?.downloadDirectory;
  directoryFeedback();
  if (!changed('settings',[state.platform,saved,directory,state.data?.folderPickerAvailable])) return;
  const settings = saved ? {...saved,...state.settingsDraft[state.platform]} : state.settingsDraft[state.platform];
  $('#download-directory').value = settings?.download_directory || '';
  $('#download-directory').placeholder = directory?.defaultPath || `Profiles/${platformName(state.platform)}`;
  $('#browse-download-folder').hidden = !state.data?.folderPickerAvailable;
  updateDirectoryPreview();
  const fields = SETTINGS.filter(([key])=>settings && Object.hasOwn(settings,key));
  $('#settings-fields').innerHTML = fields.length ? `<div class="settings-group">${fields.map(([key,title,description,type])=>`<label class="setting-row" for="setting-${key}"><span><strong>${esc(title)}</strong><p>${esc(description)}</p></span><input id="setting-${key}" name="${key}" type="${type==='boolean'?'checkbox':type}" ${type==='boolean'?`class="toggle" ${settings[key]?'checked':''}`:`value="${esc(settings[key])}" ${type==='number'?'min="1" max="20" step="1" required':'maxlength="500"'}`}></label>`).join('')}</div>` : state.data ? '' : '<p class="settings-empty">Loading preferences…</p>';
  $('#settings-form button[type=submit]').hidden = !saved;
  const otherChanges = Object.entries(state.settingsDraft[state.platform] || {}).some(([key,value]) => key !== 'download_directory' && value !== saved?.[key]);
  feedback('#settings-feedback', otherChanges ? 'Unsaved preference changes' : '');
}
function updateDirectoryPreview() {
  $('#download-effective-path').textContent = $('#download-directory').value.trim() || state.data?.platforms?.[state.platform]?.downloadDirectory?.defaultPath || `Profiles/${platformName(state.platform)}`;
}
function saveSettingsDraft() {
  const draft = {...state.data?.platforms?.[state.platform]?.settings};
  $$('input[name]',$('#settings-form')).forEach(input=>{draft[input.name]=input.type==='checkbox'?input.checked:input.type==='number'?Number(input.value):input.name==='download_directory'?input.value.trim():input.value;});
  state.settingsDraft[state.platform] = draft;
  pruneSettingsDraft(state.platform);
  const otherChanges = Object.entries(state.settingsDraft[state.platform] || {}).some(([key,value]) => key !== 'download_directory' && value !== state.data?.platforms?.[state.platform]?.settings?.[key]);
  feedback('#settings-feedback',otherChanges ? 'Unsaved preference changes' : ''); updateDirectoryPreview();
}
function scheduleDownloadDirectory(platform = state.platform) {
  const record = folderSave(platform);
  clearTimeout(record.timer); record.timer = null; record.error = ''; record.status = folderChanged(platform) ? 'waiting' : 'idle';
  if (folderChanged(platform)) record.timer = setTimeout(() => {record.timer = null; persistDownloadDirectory(platform);},700);
  if (state.platform === platform) {directoryFeedback(); renderLocks();}
}
async function persistDownloadDirectory(platform = state.platform) {
  const record = folderSave(platform);
  clearTimeout(record.timer); record.timer = null;
  if (record.promise) return record.promise;
  if (!folderChanged(platform)) {record.status = 'idle'; record.error = ''; if(state.platform===platform){directoryFeedback();renderLocks();} return true;}
  record.status = 'saving'; record.error = ''; record.revision++;
  record.promise = (async () => {
    while (folderChanged(platform)) {
      const requested = folderDraft(platform);
      try {
        const result = await api('/api/settings',{platform,settings:{download_directory:requested}});
        const data = state.data.platforms[platform];
        data.settings = {...data.settings,...result.settings};
        const saved = data.settings.download_directory;
        data.downloadDirectory = {...data.downloadDirectory,path:saved || data.downloadDirectory?.defaultPath || `Profiles/${platformName(platform)}`,custom:!!saved,error:null};
        if (folderDraft(platform) === requested && state.settingsDraft[platform]) state.settingsDraft[platform].download_directory = saved;
        pruneSettingsDraft(platform); record.revision++;
        if(state.platform===platform){invalidateRender('settings');render();}
      } catch(error) {
        if (folderDraft(platform) !== requested) continue;
        record.status = 'error'; record.error = error.message; return false;
      }
    }
    record.status = 'saved'; return true;
  })();
  if(state.platform===platform){directoryFeedback();renderLocks();}
  try {return await record.promise;}
  finally {record.promise=null;record.revision++;pruneSettingsDraft(platform);if(!folderChanged(platform)){clearTimeout(record.timer);record.timer=null;}if(state.platform===platform){directoryFeedback();renderLocks();}}
}
function renderLocks() {
  const busy = isBusy(); const online = state.online; const loaded = state.creators[state.platform].status === 'loading';
  const stopping = !!creatorStops[state.platform];
  $('#refresh-creators').disabled = !online || stopping || (busy && !loaded);
  $('#start-download').disabled = !online || busy || loaded || folderPending() || needsReconnect() || verificationRequired() || selected().size === 0;
  $('#force-full-scan').disabled = $('#start-download').disabled;
  $('#verification-recheck').disabled = !online || stopping || (busy && !loaded);
  $('#welcome-action').disabled = !online || stopping || (!needsReconnect() && (busy || loaded));
  $('#empty-action').disabled = !online || stopping || (busy && !loaded && !needsReconnect());
  const manualOnly = !!state.data?.browsers?.manualOnly || isMacPlatform();
  const browserLoginBlocked = !online || busy || !state.data?.browsers?.autoLoginAvailable || manualOnly || Object.values(state.loading).some(Boolean);
  $('#start-login').disabled = browserLoginBlocked;
  $('#switch-login-account').disabled = browserLoginBlocked;
  $('#browser-select').disabled = !online || busy || manualOnly;
  $('#cancel-browser-login').disabled = !online || state.pending > 0 || authJob()?.status==='stopping';
  $('#manual-panel button[type=submit]').disabled = !online || busy;
  $('#settings-form button[type=submit]').disabled = !online || busy;
  $('#browse-download-folder').disabled = !online || busy;
  $('#reset-download-folder').disabled = !online || busy;
  $$('input[name]',$('#settings-form')).forEach(input=>input.disabled = !online || busy);
  $('#recheck-tools').disabled = !online || busy;
  $$('[data-disconnect]').forEach(button=>button.disabled = !online || busy);
  $$('[data-install-deps]').forEach(button=>button.disabled = !online || busy);
  $$('[data-install-tool]').forEach(button=>{ const tool = toolsList().find(item=>item.id===button.dataset.installTool); const installable = button.dataset.installTool==='missing' ? toolsList().some(item=>(item.status||item.state)!=='ready' && item.installable) : tool?.installable && (tool.status||tool.state)!=='ready'; button.disabled = !online || busy || !installable; });
  renderTrials();
}
window.addEventListener('hashchange',navigate);
$('#theme-toggle').onclick = () => setTheme(document.documentElement.dataset.theme === 'dark'?'light':'dark');
$$('[data-theme-choice]').forEach(button=>button.onclick=()=>setTheme(button.dataset.themeChoice));
$$('[data-platform]').forEach(button=>button.onclick=()=>switchPlatform(button.dataset.platform));
$$('[data-login]').forEach(button=>button.onclick=()=>{if(button.disabled||button.hidden||(button.dataset.login==='auto'&&(isMacPlatform()||!!state.data?.browsers?.manualOnly)))return;state.login=button.dataset.login;renderConnections();});
$('.login-tabs').addEventListener('keydown',event=>{if(isMacPlatform()||!!state.data?.browsers?.manualOnly)return;if(['ArrowLeft','ArrowRight','Home','End'].includes(event.key)){event.preventDefault();state.login=event.key==='Home'?'auto':event.key==='End'?'manual':state.login==='auto'?'manual':'auto';renderConnections();$(`#${state.login}-tab`).focus();}});
$('#creator-search').addEventListener('input',renderLibrary); $('#creator-filter').addEventListener('change',renderLibrary);
$('#creator-list').addEventListener('change',event=>{const id=event.target.dataset.creatorId;if(!id)return;if(event.target.checked)selected().add(id);else selected().delete(id);renderLibrary();renderLocks();});
$('#creator-list').addEventListener('load',event=>{if(event.target.tagName==='IMG')event.target.parentElement.classList.add('has-photo');},true);
$('#creator-list').addEventListener('error',event=>{if(event.target.tagName==='IMG'){event.target.hidden=true;event.target.parentElement.classList.remove('has-photo');}},true);
let trialSearchTimer;
$('#trials-search').addEventListener('input',event=>{
  clearTimeout(trialSearchTimer); state.trials.search = event.target.value.trim(); state.trials.page = 1;
  store.set('onlysnap-trials-page', '1');
  // Invalidate the old query as soon as the user types, before the debounce ends.
  state.trials.generation++; state.trials.loading = false; cancelTrialConfirmation();
  trialSearchTimer = setTimeout(()=>{if(state.page === 'trials')loadTrials();},250);
});
$('#reload-trials').onclick = () => { if (!$('#reload-trials').disabled) return loadTrials({reload:true}); };
$('#trials-prev').onclick = () => {
  if (!$('#trials-prev').disabled && !state.trials.loading) {
    $('#trials-prev').disabled = true;
    $('#trials-next').disabled = true;
    state.trials.page--;
    store.set('onlysnap-trials-page', String(state.trials.page));
    return loadTrials();
  }
};
$('#trials-next').onclick = () => {
  if (!$('#trials-next').disabled && !state.trials.loading) {
    $('#trials-prev').disabled = true;
    $('#trials-next').disabled = true;
    state.trials.page++;
    store.set('onlysnap-trials-page', String(state.trials.page));
    return loadTrials();
  }
};
$('#trials-grid').addEventListener('click',event=>{
  const button = event.target.closest('[data-trial-creator]');
  if (!button || state.trials.busy || state.trials.loading) return;
  state.trials.selected = button.dataset.trialCreator;
  state.trials.selectedCode = null;
  store.set('onlysnap-trials-selected', state.trials.selected);
  renderTrials();
});
$('#trials-detail').addEventListener('change',event=>{if(event.target.id === 'trial-code')state.trials.selectedCode = event.target.value;});
$('#trials-detail').addEventListener('click',event=>{const button = event.target.closest('#check-trial');if(button && !button.disabled)return checkTrial(state.trials.selectedCode);});
['#trials-grid','#trials-detail'].forEach(selector=>$(selector).addEventListener('error',event=>{if(event.target.tagName === 'IMG')event.target.hidden = true;},true));
$('#trial-confirm-accept').onclick = claimTrial;
$('#trial-confirm-cancel').onclick = cancelTrialConfirmation;
$('#trial-confirm-dialog').addEventListener('cancel',cancelTrialConfirmation);
$('#trial-confirm-dialog').addEventListener('close',()=>{state.trials.pending = null;});
$('#select-all').onchange = event => {filteredCreators().forEach(creator=>event.target.checked?selected().add(String(creator.id)):selected().delete(String(creator.id)));renderLibrary();renderLocks();};
$('#clear-selection').onclick = () => {selected().clear();renderLibrary();renderLocks();};
$('#refresh-creators').onclick = $('#empty-action').onclick = () => state.loading[state.platform] ? cancelCreatorLoad() : loadCreators(true);
$('#welcome-action').onclick = () => loadCreators(true);
$('#dependencies-required-close').onclick = () => $('#dependencies-required-dialog').close();
$('#dependencies-required-tools').onclick = () => { $('#dependencies-required-dialog').close(); location.hash = 'tools'; };
$('#verification-recheck').onclick = event => {if(event.currentTarget.disabled)return;return state.loading[state.platform] ? cancelCreatorLoad() : loadCreators(true);};
$('#start-download').onclick = event => action(event.currentTarget, async()=>{
  const platform = state.platform;
  if (verificationRequired(platform)) throw new Error(verificationMessage(platform));
  if (!await persistDownloadDirectory(platform)) throw new Error('Save a valid download folder in Preferences before starting.');
  if (verificationRequired(platform)) throw new Error(verificationMessage(platform));
  const payload = {platform, creators:[...state.selections[platform]]};
  if (platform === 'onlyfans' && $('#force-full-scan').checked) payload.forceFullScan = true;
  const result = await api('/api/jobs',payload);
  if (payload.forceFullScan) $('#force-full-scan').checked = false;
  if (result.job) state.data.jobs.active = result.job;
  state.historyJob = null;
  location.hash = 'downloads';
});
$('#active-job').addEventListener('click',event=>{const folderButton=event.target.closest('[data-open-folder]');if(folderButton)return openJobFolder(folderButton);const button=event.target.closest('#stop-job');if(button)return action(button,async()=>{await api('/api/jobs/stop',{});toast('Stopping the operation…');});});
$('#job-history').addEventListener('click',event=>{const row=event.target.closest('[data-history]');if(row){state.historyJob=row.dataset.history;renderJobs();if(activeJob())toast('The running operation is shown while it is active.');}});
function startBrowserLogin(button, switchAccount = false) {
  if (!state.online || isBusy() || !state.data?.browsers?.autoLoginAvailable || state.data?.browsers?.manualOnly || isMacPlatform() || Object.values(state.loading).some(Boolean)) return;
  const platform = state.platform, browser = $('#browser-select').value || 'auto';
  return action(button,async()=>{
    const payload = {platform,browser};
    if (switchAccount) payload.switchAccount = true;
    const result=await api('/api/auth/auto',payload);
    if(result.job)state.data.jobs.active=result.job;
    if(state.platform === platform) feedback('#auto-feedback',switchAccount ? 'Opening a clean OnlySnap login window. Sign in with the account you want to use.' : 'Opening the saved OnlySnap browser session. If it is already signed in, the window may close after saving that session.');
  });
}
$('#start-login').onclick = event => startBrowserLogin(event.currentTarget);
$('#switch-login-account').onclick = event => startBrowserLogin(event.currentTarget,true);
$('#cancel-browser-login').onclick = event => action(event.currentTarget,async()=>{const result=await api('/api/jobs/stop',{});if(result.job)state.data.jobs.active=result.job;});
$('#manual-panel').addEventListener('submit',async event=>{
  event.preventDefault();const platform=state.platform;const button=$('button[type=submit]',event.currentTarget);if(button.disabled)return;
  state.pending++;renderLocks();feedback('#manual-feedback','Saving session…');
  try {
    await api('/api/auth/manual',{platform,raw:$('#auth-raw').value});
    $('#auth-raw').value='';
    clearCreators(platform);
    feedback('#manual-feedback','Session saved. Verifying account and checking subscriptions…');
    toast('Session saved. Verifying account and subscriptions…');
    await refreshState();
    loadCreators(true, platform);
  }
  catch(error){feedback('#manual-feedback',error.message,true);}
  finally{state.pending--;renderLocks();}
});
$('#account-strip').addEventListener('click',event=>{
  const connect=event.target.closest('[data-connect]');if(connect){switchPlatform(connect.dataset.connect);return;}
  const button=event.target.closest('[data-disconnect]');if(!button || button.disabled)return;
  state.disconnectPlatform=button.dataset.disconnect;$('#confirm-description').textContent=`Remove the saved ${platformName(state.disconnectPlatform)} session? You can connect again at any time. Your downloaded files are kept.`;$('#confirm-dialog').showModal();
});
$('#confirm-cancel').onclick=()=>$('#confirm-dialog').close();
$('#confirm-accept').onclick=event=>action(event.currentTarget,async()=>{const platform=state.disconnectPlatform;await api('/api/auth/disconnect',{platform});clearCreators(platform);$('#confirm-dialog').close();toast(`${platformName(platform)} session removed.`);});
$('#tools-grid').addEventListener('click',installTool);$('#tools-overview').addEventListener('click',installTool);
function installTool(event){const button=event.target.closest('[data-install-tool]');if(!button)return;action(button,async()=>{const result=await api('/api/tools/install',{tool:button.dataset.installTool});if(result.job)state.data.jobs.active=result.job;state.historyJob=null;location.hash='downloads';});}
$('#dependencies-panel').addEventListener('click',event=>{const button=event.target.closest('[data-install-deps]');if(!button)return;action(button,async()=>{const result=await api('/api/dependencies/install',{group:button.dataset.installDeps});if(result.job)state.data.jobs.active=result.job;state.historyJob=null;location.hash='downloads';});});
$('#recheck-tools').onclick=event=>action(event.currentTarget,async()=>{await api('/api/tools/check',{});toast('Tool check complete.');});
$('#settings-form').addEventListener('input',event=>{
  if (!event.target.name) return;
  saveSettingsDraft();
  if(event.target.name==='download_directory')scheduleDownloadDirectory();
});
$('#download-directory').addEventListener('change',()=>persistDownloadDirectory());
$('#reset-download-folder').onclick = () => { $('#download-directory').value=''; saveSettingsDraft(); return persistDownloadDirectory(); };
$('#browse-download-folder').onclick = event => action(event.currentTarget,async()=>{
  const platform = state.platform;
  saveSettingsDraft();
  feedback('#settings-feedback','Choose a folder in the Windows dialog…');
  const result=await api('/api/folders/pick',{platform,initialPath:$('#download-directory').value || state.data?.platforms?.[platform]?.downloadDirectory?.path || ''},{timeout:190000});
  if(result.cancelled){if(state.platform===platform)feedback('#settings-feedback','Folder selection cancelled.');return;}
  state.settingsDraft[platform]={...state.data?.platforms?.[platform]?.settings,...state.settingsDraft[platform],download_directory:result.path};
  invalidateRender('settings');
  if(state.platform===platform)renderSettings();
  await persistDownloadDirectory(platform);
});
$('#settings-form').addEventListener('submit',async event=>{
  event.preventDefault();const form=event.currentTarget;const button=$('button[type=submit]',form);if(button.disabled)return;
  const settings={};$$('input[name]',form).forEach(input=>{settings[input.name]=input.type==='checkbox'?input.checked:input.type==='number'?Number(input.value):input.value;});
  const platform=state.platform;state.pending++;renderLocks();feedback('#settings-feedback','Saving…');
  try {if(!await persistDownloadDirectory(platform))throw new Error(folderSave(platform).error || 'Choose a valid download folder.');settings.download_directory=state.data.platforms[platform].settings.download_directory;folderSave(platform).revision++;const result=await api('/api/settings',{platform,settings});const previousTrialsSource=trialSourceKey(state.data);state.data.platforms[platform].settings={...state.data.platforms[platform].settings,...result.settings};if(previousTrialsSource!==trialSourceKey(state.data))resetTrials();pruneSettingsDraft(platform);folderSave(platform).revision++;invalidateRender('settings');await refreshState();if(state.platform===platform)feedback('#settings-feedback',state.settingsDraft[platform]?'Unsaved preference changes':'Preferences saved.');}
  catch(error){if(state.platform===platform)feedback('#settings-feedback',error.message,true);else toast(`${platformName(platform)} preferences: ${error.message}`,true);}
  finally{state.pending--;renderLocks();}
});
document.addEventListener('keydown',event=>{if(event.key==='/' && !['INPUT','TEXTAREA','SELECT'].includes(document.activeElement.tagName) && !event.ctrlKey && !event.metaKey){event.preventDefault();location.hash='library';$('#creator-search').focus();}});
navigate();poll();
