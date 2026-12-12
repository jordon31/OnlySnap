'use strict';

// Dependency-free behavioral checks for the production dashboard flows.
// Run with: node --test tests/test_frontend.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

test('sidebar GitHub and Telegram links show their names and open the correct destinations safely', () => {
  const html = fs.readFileSync(path.join(__dirname, '../Site/web/index.html'), 'utf8');
  const sidebar = html.match(/<aside\b[^>]*class="sidebar"[^>]*>([\s\S]*?)<\/aside>/);
  assert.ok(sidebar, 'Missing dashboard sidebar');
  const links = [...sidebar[1].matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/g)]
    .map(([, attrs, content]) => ({
      ...Object.fromEntries([...attrs.matchAll(/([\w-]+)="([^"]*)"/g)].map(([, key, value]) => [key, value])),
      label: content.replace(/<svg\b[\s\S]*?<\/svg>|<[^>]*>/g, '').trim(),
    }))
    .filter(link => link.class?.split(/\s+/).includes('community-link'));
  for (const [label, url] of [['GitHub', 'https://github.com/jordon31/OnlySnap'], ['Telegram', 'https://t.me/OnlySnap0']]) {
    const matches = links.filter(link => link.href === url);
    assert.equal(matches.length, 1, label);
    assert.equal(matches[0].target, '_blank');
    assert.equal(matches[0].rel, 'noopener noreferrer');
    assert.equal(matches[0].label, label);
  }
});

function createHarness(options = {}) {
  let now = Date.parse('2026-09-20T12:00:00Z');
  let timerId = 0;
  const timers = new Map();
  const elements = new Map();
  const requests = [];
  const windowEvents = new Map();
  const emittedEvents = [];
  const settingFields = ['#download-directory'];
  const storage = options.storage || new Map([['onlysnap-server-token', 'fictional-csrf-token']]);
  const server = {
    token: 'fictional-csrf-token',
    jobs: {active: null, history: []},
    platforms: Object.fromEntries(['onlyfans', 'patreon'].map(platform => [platform, {
      auth: {configured: true, status: 'unverified'},
      creators: {status: 'idle', creators: []},
      settings: {download_directory: ''},
      downloadDirectory: {path: `C:\\OnlySnap\\Profiles\\${platform}`, defaultPath: `C:\\OnlySnap\\Profiles\\${platform}`, custom: false},
    }])),
    browsers: {available: [], autoLoginAvailable: false},
    tools: [],
    dependencies: {items: []},
    folderPickerAvailable: true,
    browserLoginAvailable: true,
    browserLogin: {status: 'idle'},
  };
  function element(selector) {
    if (!elements.has(selector)) {
      const classes = new Set();
      const events = new Map();
      const el = {
        dataset: {}, value: selector === '#creator-filter' ? 'all' : '',
        textContent: '', innerHTML: '', hidden: false, disabled: false,
        checked: false, open: false, options: [], children: [], nextElementSibling: {textContent: ''},
        classList: {
          toggle(name, value) { if (value) classes.add(name); else classes.delete(name); },
          contains(name) { return classes.has(name); },
          add(...names) { names.forEach(name => classes.add(name)); },
          remove(...names) { names.forEach(name => classes.delete(name)); },
        },
        setAttribute() {}, removeAttribute() {}, focus() {}, close() { this.open=false; }, showModal() { this.open=true; },
        addEventListener(name, handler) { events.set(name, handler); },
        dispatch(name, event = {}) { return events.get(name)?.({type: name, currentTarget: this, preventDefault() {}, ...event}); },
        append(child) { this.children.push(child); }, remove() {},
        querySelector(child) { return element(`${selector} ${child}`); },
        querySelectorAll(child) { return selector === '#settings-form' && child === 'input[name]' ? settingFields.map(element) : []; },
      };
      if (selector === '#download-directory') Object.assign(el, {name: 'download_directory', type: 'text'});
      elements.set(selector, el);
    }
    return elements.get(selector);
  }
  const document = {
    documentElement: {dataset: {}},
    activeElement: {tagName: 'BODY'},
    querySelector: element, querySelectorAll: () => [],
    createElement: tag => element(`created-${tag}-${elements.size}`),
    addEventListener() {},
  };
  function response(data, status = 200) {
    return {ok: status < 400, status, json: async () => data};
  }
  let route = async (url, options) => {
    if (url === '/api/state') return response(structuredClone(server));
    if (url === '/api/creators/stop') return response({status: 'cancelled', creators: []});
    if (url.startsWith('/api/creators?')) return response({status: 'ready', creators: []});
    if (url === '/api/settings') {
      const {platform, settings} = JSON.parse(options.body);
      Object.assign(server.platforms[platform].settings, settings);
      const directory = server.platforms[platform].downloadDirectory;
      directory.path = server.platforms[platform].settings.download_directory || directory.defaultPath;
      directory.custom = !!server.platforms[platform].settings.download_directory;
      return response({settings: structuredClone(server.platforms[platform].settings)});
    }
    throw new Error(`Unexpected request: ${url}`);
  };
  const context = vm.createContext({
    document,
    window: {
      addEventListener(name, handler) { if (!windowEvents.has(name)) windowEvents.set(name, []); windowEvents.get(name).push(handler); },
      dispatchEvent(event) { emittedEvents.push(event); for (const handler of windowEvents.get(event.type) || []) handler(event); },
    },
    CustomEvent: class { constructor(type, options = {}) {this.type = type; this.detail = options.detail;} },
    location: {hash: '#library'},
    localStorage: {
      getItem: key => (storage.has(key) ? storage.get(key) : null),
      setItem: (key, value) => { storage.set(key, String(value)); },
      removeItem: key => { storage.delete(key); },
      clear: () => { storage.clear(); },
    },
    AbortController,
    Date: class extends Date { static now() { return now; } },
    setTimeout(callback, delay) {
      const id = ++timerId;
      timers.set(id, {at: now + delay, callback});
      return id;
    },
    clearTimeout: id => timers.delete(id),
    fetch: async (url, options) => {
      requests.push({url, options});
      return route(url, options);
    },
  });
  const source = fs.readFileSync(path.join(__dirname, '../Site/web/app.js'), 'utf8');
  assert.match(source, /navigate\(\);poll\(\);\s*$/);
  vm.runInContext(source.replace(/navigate\(\);poll\(\);\s*$/, '') + `
    globalThis.ui = {
      state, loadCreators, cancelCreatorLoad, clearCreators, refreshState,
      switchPlatform, render, sessionState, creatorRequests, navigate,
      loadTrials: typeof loadTrials === 'function' ? loadTrials : undefined,
      renderTrials: typeof renderTrials === 'function' ? renderTrials : undefined,
      checkTrial: typeof checkTrial === 'function' ? checkTrial : undefined,
      claimTrial: typeof claimTrial === 'function' ? claimTrial : undefined,
    };
  `, context, {filename: 'app.js'});
  const ui = context.ui;
  ui.state.data = structuredClone(server);
  ui.state.online = true;
  ui.render();
  async function flush() { for (let i = 0; i < 20; i++) await Promise.resolve(); }
  async function advance(milliseconds) {
    const target = now + milliseconds;
    await flush();
    while (true) {
      const due = [...timers.entries()].filter(([, timer]) => timer.at <= target)
        .sort((a, b) => a[1].at - b[1].at)[0];
      if (!due) break;
      now = due[1].at;
      timers.delete(due[0]);
      due[1].callback();
      await flush();
    }
    now = target;
    await flush();
  }
  return {
    ui, server, requests, response, element, context, flush, advance, emittedEvents, settingFields, storage,
    async dispatchWindow(type, detail) {context.window.dispatchEvent({type, detail}); await flush();},
    now: () => now,
    setRoute(callback) {
      const fallback = route;
      route = (url, options) => callback(url, options, fallback);
    },
    creatorCalls: () => requests.filter(request => request.url.startsWith('/api/creators?')),
    stopCalls: () => requests.filter(request => request.url === '/api/creators/stop'),
  };
}

test('expired OnlyFans session stops discovery and reconnects without retrying', async () => {
  const h = createHarness();
  h.server.platforms.onlyfans.auth.status = 'expired';
  h.server.platforms.onlyfans.creators = {status: 'error', errorCode: 'auth_expired'};
  h.setRoute((url, options, fallback) => {
    if (url.startsWith('/api/creators?')) {
      return h.response({status: 'error', creators: [], errorCode: 'auth_expired', error: 'Saved cookies expired.'});
    }
    return fallback(url, options);
  });
  await h.ui.loadCreators(true);
  await h.flush();
  assert.equal(h.ui.state.loading.onlyfans, false);
  assert.equal(h.ui.sessionState('onlyfans'), 'expired');
  assert.match(h.element('#empty-action').innerHTML, /Reconnect OnlyFans/);
  assert.equal(h.element('#empty-action').disabled, false);
  assert.equal(h.ui.creatorRequests.onlyfans, undefined);
  await h.advance(90000);
  assert.equal(h.creatorCalls().length, 1);
  await h.element('#empty-action').onclick();
  assert.equal(h.context.location.hash, 'connections');
  assert.equal(h.creatorCalls().length, 1);
});

for (const status of ['idle', 'error', 'cancelled']) {
  test(`${status} creator response ends polling until the user retries`, async () => {
    const h = createHarness();
    h.setRoute((url, options, fallback) => url.startsWith('/api/creators?')
      ? h.response({status, creators: [], error: status === 'error' ? 'Access denied.' : null, errorCode: status === 'error' ? 'access_denied' : null})
      : fallback(url, options));
    await h.ui.loadCreators(true);
    await h.advance(90000);
    assert.equal(h.ui.state.loading.onlyfans, false);
    assert.equal(h.creatorCalls().length, 1);
    assert.equal(h.ui.creatorRequests.onlyfans, undefined);
    assert.notEqual(h.ui.sessionState('onlyfans'), 'expired');
    await h.ui.loadCreators(true);
    assert.equal(h.creatorCalls().length, 2);
    assert.ok(h.creatorCalls().every(request => request.url.endsWith('&refresh=1')));
  });
}

test('a permanently loading server is stopped by the 70-second browser watchdog', async () => {
  const h = createHarness();
  const startedAt = new Date(h.now()).toISOString();
  h.setRoute((url, options, fallback) => url.startsWith('/api/creators?')
    ? h.response({status: 'loading', creators: [], startedAt, timeoutSeconds: 60})
    : fallback(url, options));
  await h.ui.loadCreators(true);
  await h.advance(69999);
  assert.equal(h.ui.state.loading.onlyfans, true);
  await h.advance(1);
  assert.equal(h.ui.state.loading.onlyfans, false);
  assert.equal(h.ui.state.creators.onlyfans.errorCode, 'timeout');
  assert.equal(h.stopCalls().length, 1);
  const completedCalls = h.creatorCalls().length;
  await h.advance(30000);
  assert.equal(h.creatorCalls().length, completedCalls);
  assert.equal(h.creatorCalls().filter(request => request.url.includes('refresh=1')).length, 1);
  assert.match(h.element('#empty-action').innerHTML, /Try again/);
});

test('an unresponsive HTTP request times out and releases discovery', async () => {
  const h = createHarness();
  h.setRoute((url, options, fallback) => {
    if (!url.startsWith('/api/creators?')) return fallback(url, options);
    return new Promise((resolve, reject) => options.signal.addEventListener('abort', () => {
      const error = new Error('Aborted');
      error.name = 'AbortError';
      reject(error);
    }, {once: true}));
  });
  const loading = h.ui.loadCreators(true);
  await h.advance(8000);
  await loading;
  assert.equal(h.ui.state.creators.onlyfans.errorCode, 'timeout');
  assert.equal(h.ui.state.loading.onlyfans, false);
  assert.equal(h.stopCalls().length, 1);
  await h.advance(90000);
  assert.equal(h.creatorCalls().length, 1);
});

test('a cancelled stale response cannot replace a newer successful request', async () => {
  const h = createHarness();
  let finishOld;
  h.setRoute((url, options, fallback) => {
    if (!url.startsWith('/api/creators?')) return fallback(url, options);
    if (h.creatorCalls().length === 1) return new Promise(resolve => { finishOld = resolve; });
    return h.response({status: 'ready', creators: [{id: 'new', name: 'Current result'}]});
  });
  const old = h.ui.loadCreators(true);
  await h.flush();
  await h.ui.cancelCreatorLoad();
  await h.ui.loadCreators(true);
  finishOld(h.response({status: 'error', creators: [], errorCode: 'auth_expired', error: 'Old failure'}));
  await old;
  assert.equal(h.ui.state.creators.onlyfans.status, 'ready');
  assert.equal(h.ui.state.creators.onlyfans.creators[0].id, 'new');
  assert.notEqual(h.ui.sessionState('onlyfans'), 'expired');
});

test('OnlyFans failure cannot overwrite the visible Patreon workspace', async () => {
  const h = createHarness();
  let finishOnlyFans;
  h.setRoute((url, options, fallback) => {
    if (url.includes('/api/creators?platform=onlyfans')) return new Promise(resolve => { finishOnlyFans = resolve; });
    if (url.includes('/api/creators?platform=patreon')) return h.response({status: 'ready', creators: [{id: 'p1', name: 'Patreon creator'}]});
    return fallback(url, options);
  });
  const onlyFans = h.ui.loadCreators(true);
  await h.flush();
  h.ui.switchPlatform('patreon');
  await h.ui.loadCreators(true);
  h.server.platforms.onlyfans.auth.status = 'expired';
  h.server.platforms.onlyfans.creators = {status: 'error', errorCode: 'auth_expired'};
  finishOnlyFans(h.response({status: 'error', creators: [], errorCode: 'auth_expired', error: 'Old OnlyFans cookies'}));
  await onlyFans;
  await h.flush();
  assert.equal(h.ui.state.platform, 'patreon');
  assert.equal(h.ui.state.creators.patreon.status, 'ready');
  assert.equal(h.ui.state.creators.patreon.creators[0].id, 'p1');
  assert.equal(h.ui.state.creators.onlyfans.errorCode, 'auth_expired');
  assert.doesNotMatch(h.element('#welcome-title').textContent, /Reconnect/);
  assert.equal(h.element('#creators-empty').hidden, true);
});

test('a saved replacement session clears the expired error and permits a fresh request', async () => {
  const h = createHarness();
  h.ui.state.creators.onlyfans = {status: 'error', creators: [], errorCode: 'auth_expired'};
  h.ui.state.data.platforms.onlyfans.auth.status = 'expired';
  h.server.platforms.onlyfans.auth.status = 'unverified';
  h.ui.clearCreators('onlyfans');
  await h.ui.refreshState();
  h.setRoute((url, options, fallback) => url.startsWith('/api/creators?')
    ? h.response({status: 'ready', creators: [{id: 'recovered', name: 'Recovered creator'}]})
    : fallback(url, options));
  await h.ui.loadCreators(true);
  assert.equal(h.ui.state.creators.onlyfans.status, 'ready');
  assert.equal(h.ui.state.creators.onlyfans.creators[0].id, 'recovered');
  assert.equal(h.creatorCalls().length, 1);
});

test('retry waits for the previous stop request before starting server work', async () => {
  const h = createHarness();
  let finishStop;
  h.setRoute((url, options, fallback) => {
    if (url === '/api/creators/stop') return new Promise(resolve => { finishStop = resolve; });
    if (url.startsWith('/api/creators?')) return h.response({status: 'loading', creators: []});
    return fallback(url, options);
  });
  await h.ui.loadCreators(true);
  const cancel = h.ui.cancelCreatorLoad();
  await h.flush();
  assert.equal(h.element('#refresh-creators').disabled, true);
  const retry = h.ui.loadCreators(true);
  await h.flush();
  assert.equal(h.creatorCalls().length, 1, 'no new scrape may begin while the old stop is pending');
  finishStop(h.response({status: 'cancelled', creators: []}));
  await Promise.all([cancel, retry]);
  assert.equal(h.creatorCalls().length, 2);
  assert.equal(h.ui.state.loading.onlyfans, true);
});

test('a late success after the browser deadline cannot erase the timeout', async () => {
  const h = createHarness();
  let finishLate;
  h.setRoute((url, options, fallback) => {
    if (url.startsWith('/api/creators?')) {
      // Deliberately ignores abort to exercise the stale-response guard itself.
      return new Promise(resolve => { finishLate = resolve; });
    }
    return fallback(url, options);
  });
  const loading = h.ui.loadCreators(true);
  await h.advance(70000);
  assert.equal(h.ui.state.creators.onlyfans.errorCode, 'timeout');
  finishLate(h.response({status: 'ready', creators: [{id: 'late', name: 'Too late'}]}));
  await loading;
  assert.equal(h.ui.state.creators.onlyfans.errorCode, 'timeout');
  assert.equal(h.ui.state.creators.onlyfans.creators.length, 0);
  assert.equal(h.ui.state.loading.onlyfans, false);
});

test('reloading the page reattaches to existing work without launching another scrape', async () => {
  const h = createHarness();
  h.server.platforms.onlyfans.creators = {status: 'loading', creators: []};
  h.setRoute((url, options, fallback) => url.startsWith('/api/creators?')
    ? h.response({status: 'error', creators: [], errorCode: 'auth_expired', error: 'Expired'})
    : fallback(url, options));
  await h.ui.refreshState();
  await h.flush();
  assert.equal(h.creatorCalls().length, 1);
  assert.equal(h.creatorCalls()[0].url, '/api/creators?platform=onlyfans');
  await h.ui.refreshState();
  await h.advance(90000);
  assert.equal(h.creatorCalls().length, 1);
  assert.equal(h.ui.state.loading.onlyfans, false);
});

test('externally replaced cookies clear the old expired state without starting a scrape', async () => {
  const h = createHarness();
  h.ui.state.data.platforms.onlyfans.auth.status = 'expired';
  h.ui.state.creators.onlyfans = {status: 'error', creators: [], errorCode: 'auth_expired', error: 'Old session expired'};
  h.ui.state.data.platforms.patreon.auth.status = 'valid';
  h.ui.state.creators.patreon = {status: 'ready', creators: [{id: 'p1', name: 'Patreon creator'}]};
  h.ui.state.selections.patreon.add('p1');
  h.server.platforms.patreon.auth.status = 'valid';
  h.server.platforms.patreon.creators.status = 'ready';
  // A CLI edit need not include or update the app's updated_at metadata.
  h.ui.render();
  assert.match(h.element('#empty-action').innerHTML, /Reconnect OnlyFans/);
  await h.ui.refreshState();
  assert.equal(h.ui.state.creators.onlyfans.status, 'idle');
  assert.equal(h.ui.state.creators.onlyfans.errorCode, undefined);
  assert.equal(h.ui.sessionState('onlyfans'), 'unverified');
  assert.match(h.element('#empty-action').innerHTML, /Check session &amp; load|Check session & load/);
  assert.equal(h.creatorCalls().length, 0);
  assert.equal(h.ui.state.creators.patreon.creators[0].id, 'p1');
  assert.equal(h.ui.state.selections.patreon.has('p1'), true);
  h.setRoute((url, options, fallback) => url.startsWith('/api/creators?')
    ? h.response({status: 'ready', creators: [{id: 'new', name: 'New session creator'}]})
    : fallback(url, options));
  await h.element('#empty-action').onclick();
  assert.equal(h.creatorCalls().length, 1);
  assert.equal(h.ui.state.creators.onlyfans.creators[0].id, 'new');
});

test('an external session-reset snapshot does not interrupt an in-flight creator request', async () => {
  const h = createHarness();
  h.ui.state.data.platforms.onlyfans.auth.status = 'valid';
  let completeRequest;
  h.setRoute((url, options, fallback) => url.startsWith('/api/creators?')
    ? new Promise(resolve => { completeRequest = resolve; })
    : fallback(url, options));
  const loading = h.ui.loadCreators(true);
  await h.flush();
  const generation = h.ui.state.requestGeneration.onlyfans;
  await h.ui.refreshState();
  assert.equal(h.ui.state.loading.onlyfans, true);
  assert.equal(h.ui.state.creators.onlyfans.status, 'loading');
  assert.equal(h.ui.state.requestGeneration.onlyfans, generation);
  completeRequest(h.response({status: 'cancelled', creators: []}));
  await loading;
  assert.equal(h.ui.state.loading.onlyfans, false);
});

test('a snapshot predating a newer creator request cannot erase its results', async () => {
  const h = createHarness();
  h.ui.state.data.platforms.onlyfans.auth.status = 'valid';
  h.ui.state.creators.onlyfans = {status: 'ready', creators: [{id: 'old', name: 'Previous list'}]};
  let completeOldSnapshot;
  let heldSnapshot = false;
  const oldSnapshot = structuredClone(h.server);
  h.server.platforms.onlyfans.auth.status = 'valid';
  h.server.platforms.onlyfans.creators.status = 'ready';
  h.setRoute((url, options, fallback) => {
    if (url === '/api/state' && !heldSnapshot) {
      heldSnapshot = true;
      return new Promise(resolve => { completeOldSnapshot = resolve; });
    }
    if (url.startsWith('/api/creators?')) return h.response({status: 'ready', creators: [{id: 'current', name: 'Current list'}]});
    return fallback(url, options);
  });
  const snapshot = h.ui.refreshState();
  await h.flush();
  await h.ui.loadCreators(true);
  await h.flush();
  completeOldSnapshot(h.response(oldSnapshot));
  await snapshot;
  assert.equal(h.ui.state.creators.onlyfans.status, 'ready');
  assert.equal(h.ui.state.creators.onlyfans.creators[0].id, 'current');
});

test('download destinations and unsaved drafts stay separate across platforms', async () => {
  const h = createHarness();
  h.server.platforms.onlyfans.settings.download_directory = 'D:\\OnlyFans saved';
  h.server.platforms.patreon.settings.download_directory = 'E:\\Patreon saved';
  await h.ui.refreshState();
  assert.equal(h.element('#download-directory').value, 'D:\\OnlyFans saved');
  const input = h.element('#download-directory');
  input.value = 'F:\\OnlyFans draft';
  h.element('#settings-form').dispatch('input', {target: input});
  h.ui.switchPlatform('patreon');
  assert.equal(input.value, 'E:\\Patreon saved');
  input.value = 'G:\\Patreon draft';
  h.element('#settings-form').dispatch('input', {target: input});
  h.ui.switchPlatform('onlyfans');
  assert.equal(input.value, 'F:\\OnlyFans draft');
  assert.equal(h.ui.state.settingsDraft.patreon.download_directory, 'G:\\Patreon draft');
  assert.equal(h.element('#download-effective-path').textContent, 'F:\\OnlyFans draft');
  assert.equal(h.requests.filter(item => item.url === '/api/settings').length, 0);
});

test('cancelling Browse preserves the entered folder and does not save settings', async () => {
  const h = createHarness();
  h.element('#download-directory').value = 'D:\\Keep this folder';
  h.setRoute((url, options, fallback) => url === '/api/folders/pick'
    ? h.response({cancelled: true, path: ''}) : fallback(url, options));
  const button = h.element('#browse-download-folder');
  await button.onclick({currentTarget: button});
  assert.equal(h.element('#download-directory').value, 'D:\\Keep this folder');
  assert.equal(h.ui.state.settingsDraft.onlyfans.download_directory, 'D:\\Keep this folder');
  assert.equal(h.server.platforms.onlyfans.settings.download_directory, '');
  assert.equal(h.requests.filter(item => item.url === '/api/settings').length, 0);
});

test('a delayed folder selection saves its original platform immediately', async () => {
  const h = createHarness();
  h.server.platforms.patreon.settings.download_directory = 'E:\\Patreon saved';
  await h.ui.refreshState();
  let finishPicker;
  h.setRoute((url, options, fallback) => {
    if (url === '/api/folders/pick') return new Promise(resolve => { finishPicker = resolve; });
    return fallback(url, options);
  });
  const button = h.element('#browse-download-folder');
  const browsing = button.onclick({currentTarget: button});
  await h.flush();
  assert.equal(JSON.parse(h.requests.find(item => item.url === '/api/folders/pick').options.body).platform, 'onlyfans');
  h.ui.switchPlatform('patreon');
  finishPicker(h.response({cancelled: false, path: 'F:\\Selected for OnlyFans'}));
  await browsing;
  assert.equal(h.element('#download-directory').value, 'E:\\Patreon saved');
  assert.equal(h.ui.state.settingsDraft.onlyfans, undefined);
  assert.equal(h.ui.state.settingsDraft.patreon, undefined);
  assert.equal(h.requests.filter(item => item.url === '/api/settings').length, 1);
  h.ui.switchPlatform('onlyfans');
  assert.equal(h.element('#download-directory').value, 'F:\\Selected for OnlyFans');
  const saves = h.requests.filter(item => item.url === '/api/settings');
  assert.equal(saves.length, 1);
  assert.deepEqual(JSON.parse(saves[0].options.body), {platform: 'onlyfans', settings: {download_directory: 'F:\\Selected for OnlyFans'}});
  assert.equal(h.ui.state.settingsDraft.onlyfans, undefined);
  assert.equal(h.server.platforms.patreon.settings.download_directory, 'E:\\Patreon saved');
  assert.equal(h.element('#folder-path').textContent, 'Saved in F:\\Selected for OnlyFans');
});

test('Browse from pristine preferences retains the complete preference form after saving', async () => {
  const h = createHarness();
  Object.assign(h.server.platforms.onlyfans.settings,{no_year_folders:true,thread_workers_count:4});
  await h.ui.refreshState();
  assert.match(h.element('#settings-fields').innerHTML,/name="no_year_folders"/);
  assert.match(h.element('#settings-fields').innerHTML,/name="thread_workers_count"/);
  assert.equal(h.ui.state.settingsDraft.onlyfans,undefined);
  h.setRoute((url,options,fallback)=>url==='/api/folders/pick'
    ?h.response({cancelled:false,path:'D:\\Selected folder'}) :fallback(url,options));
  const button=h.element('#browse-download-folder');
  await button.onclick({currentTarget:button});
  assert.equal(h.ui.state.settingsDraft.onlyfans,undefined);
  assert.match(h.element('#settings-fields').innerHTML,/name="no_year_folders"/);
  assert.match(h.element('#settings-fields').innerHTML,/name="thread_workers_count"/);
  assert.equal(h.server.platforms.onlyfans.settings.no_year_folders,true);
  assert.equal(h.server.platforms.onlyfans.settings.thread_workers_count,4);
  assert.equal(h.element('#folder-path').textContent,'Saved in D:\\Selected folder');
  await h.ui.refreshState();
  assert.match(h.element('#settings-fields').innerHTML,/name="no_year_folders"/);
});

test('path previews render literal text and reset immediately saves the current platform', async () => {
  const h = createHarness();
  const unusual = 'C:\\A & B\\<folder>"example';
  h.server.platforms.onlyfans.downloadDirectory.path = unusual;
  h.server.platforms.onlyfans.settings.download_directory = unusual;
  await h.ui.refreshState();
  assert.equal(h.element('#folder-path').textContent, `Saved in ${unusual}`);
  h.element('#download-directory').value = unusual;
  h.element('#settings-form').dispatch('input', {target: h.element('#download-directory')});
  assert.equal(h.element('#download-effective-path').textContent, unusual);
  await h.element('#reset-download-folder').onclick();
  assert.equal(h.ui.state.settingsDraft.onlyfans, undefined);
  assert.equal(h.ui.state.settingsDraft.patreon, undefined);
  assert.equal(h.element('#download-effective-path').textContent, h.server.platforms.onlyfans.downloadDirectory.defaultPath);
  assert.equal(h.requests.filter(item => item.url === '/api/settings').length, 1);
  assert.equal(h.server.platforms.onlyfans.settings.download_directory, '');
  assert.equal(h.element('#folder-path').textContent, `Saved in ${h.server.platforms.onlyfans.downloadDirectory.defaultPath}`);
});

test('full post scan applies to one OnlyFans job and clears on platform or selection reset', async () => {
  const h = createHarness();
  const button = h.element('#start-download');
  const scan = h.element('#force-full-scan');
  const submit = async () => {
    await button.onclick({currentTarget:button});
    return JSON.parse(h.requests.filter(item => item.url === '/api/jobs').at(-1).options.body);
  };
  h.setRoute((url, options, fallback) => url === '/api/jobs' ? h.response({job:null}, 202) : fallback(url, options));
  h.ui.state.selections.onlyfans.add('1').add('2');
  h.ui.render();
  assert.equal(h.element('#full-scan-option').hidden, false);
  assert.equal(scan.checked, false);
  scan.checked = true;
  assert.deepEqual(await submit(), {platform:'onlyfans', creators:['1','2'], forceFullScan:true});
  assert.equal(scan.checked, false);
  assert.deepEqual(await submit(), {platform:'onlyfans', creators:['1','2']});
  scan.checked = true;
  h.element('#clear-selection').onclick();
  assert.equal(scan.checked, false);
  h.ui.state.selections.onlyfans.add('1');
  h.ui.state.selections.patreon.add('3');
  h.ui.render();
  scan.checked = true;
  h.ui.switchPlatform('patreon');
  assert.equal(h.element('#full-scan-option').hidden, true);
  assert.equal(scan.checked, false);
  assert.deepEqual(await submit(), {platform:'patreon', creators:['3']});
});

test('typing a download folder saves only the latest value after the debounce', async () => {
  const h = createHarness();
  const input = h.element('#download-directory');
  h.ui.state.selections.onlyfans.add('creator');
  input.value = 'D:\\First';
  h.element('#settings-form').dispatch('input', {target: input});
  await h.advance(400);
  input.value = 'D:\\Final';
  h.element('#settings-form').dispatch('input', {target: input});
  assert.equal(h.element('#start-download').disabled, true);
  await h.advance(699);
  assert.equal(h.requests.filter(item => item.url === '/api/settings').length, 0);
  await h.advance(1);
  assert.equal(h.requests.filter(item => item.url === '/api/settings').length, 1);
  assert.equal(h.server.platforms.onlyfans.settings.download_directory, 'D:\\Final');
  assert.equal(h.element('#folder-path').textContent, 'Saved in D:\\Final');
  assert.equal(h.element('#download-folder-feedback').textContent, 'Download folder saved.');
  assert.equal(h.element('#start-download').disabled, false);
});

test('folder autosaves preserve unrelated unsaved preferences', async () => {
  const h = createHarness();
  h.server.platforms.onlyfans.settings.download_posts = false;
  await h.ui.refreshState();
  h.settingFields.push('#setting-download_posts');
  const checkbox = h.element('#setting-download_posts');
  Object.assign(checkbox,{name:'download_posts',type:'checkbox',checked:true});
  h.element('#settings-form').dispatch('input', {target: checkbox});
  const input = h.element('#download-directory');
  input.value = 'D:\\Folder only';
  h.element('#settings-form').dispatch('input', {target: input});
  await h.advance(700);
  const saves = h.requests.filter(item => item.url === '/api/settings');
  assert.deepEqual(JSON.parse(saves[0].options.body), {platform:'onlyfans',settings:{download_directory:'D:\\Folder only'}});
  assert.equal(h.server.platforms.onlyfans.settings.download_posts, false);
  assert.equal(h.ui.state.settingsDraft.onlyfans.download_posts, true);
  assert.equal(h.ui.state.settingsDraft.onlyfans.download_directory, 'D:\\Folder only');
  assert.match(h.element('#settings-feedback').textContent,/Unsaved/);
});

test('folder autosaves for both platforms finish after switching workspaces', async () => {
  const h = createHarness();
  const input = h.element('#download-directory');
  input.value = 'D:\\OnlyFans';
  h.element('#settings-form').dispatch('input', {target:input});
  h.ui.switchPlatform('patreon');
  input.value = 'E:\\Patreon';
  h.element('#settings-form').dispatch('input', {target:input});
  await h.advance(700);
  assert.equal(h.server.platforms.onlyfans.settings.download_directory,'D:\\OnlyFans');
  assert.equal(h.server.platforms.patreon.settings.download_directory,'E:\\Patreon');
  assert.equal(h.element('#folder-path').textContent,'Saved in E:\\Patreon');
  h.ui.switchPlatform('onlyfans');
  assert.equal(input.value,'D:\\OnlyFans');
  assert.equal(h.element('#folder-path').textContent,'Saved in D:\\OnlyFans');
});

test('an invalid folder keeps the saved destination and blocks downloads until corrected', async () => {
  const h = createHarness();
  h.setRoute((url,options,fallback) => url === '/api/settings' && JSON.parse(options.body).settings.download_directory === 'invalid'
    ? h.response({message:'Enter an absolute folder path.',errorCode:'invalid_download_directory'},400)
    : fallback(url,options));
  h.ui.state.selections.onlyfans.add('creator');
  const input = h.element('#download-directory'); input.value='invalid';
  h.element('#settings-form').dispatch('input',{target:input});
  await h.advance(700);
  assert.equal(h.element('#start-download').disabled,true);
  assert.equal(h.element('#download-folder-feedback').textContent,'Enter an absolute folder path.');
  assert.match(h.element('#folder-path').textContent,/Folder not saved/);
  assert.equal(h.server.platforms.onlyfans.settings.download_directory,'');
  await h.element('#start-download').onclick({currentTarget:h.element('#start-download')});
  assert.equal(h.requests.filter(item=>item.url==='/api/jobs').length,0);
  input.value='D:\\Corrected';
  h.element('#settings-form').dispatch('input',{target:input});
  await h.advance(700);
  assert.equal(h.element('#start-download').disabled,false);
  assert.equal(h.element('#folder-path').textContent,'Saved in D:\\Corrected');
});

test('a late snapshot cannot revert a folder save completed after the snapshot began', async () => {
  const h = createHarness();
  const oldSnapshot = structuredClone(h.server);
  let finishSnapshot;
  h.setRoute((url,options,fallback)=>url==='/api/state'
    ?new Promise(resolve=>{finishSnapshot=resolve;}) :fallback(url,options));
  const snapshot=h.ui.refreshState(); await h.flush();
  const input=h.element('#download-directory'); input.value='D:\\Latest';
  h.element('#settings-form').dispatch('input',{target:input});
  await h.advance(700);
  finishSnapshot(h.response(oldSnapshot)); await snapshot;
  assert.equal(h.ui.state.data.platforms.onlyfans.settings.download_directory,'D:\\Latest');
  assert.equal(h.element('#folder-path').textContent,'Saved in D:\\Latest');
  assert.equal(input.value,'D:\\Latest');
});

test('new folder input waits for an earlier save and cannot be lost to its response', async () => {
  const h = createHarness(); let finishFirst;
  h.setRoute((url,options,fallback)=>{
    if(url==='/api/settings' && JSON.parse(options.body).settings.download_directory==='D:\\First') {
      return new Promise(resolve=>{finishFirst=()=>resolve(fallback(url,options));});
    }
    return fallback(url,options);
  });
  const input=h.element('#download-directory'); input.value='D:\\First';
  h.element('#settings-form').dispatch('input',{target:input});
  await h.advance(700);
  input.value='D:\\Newest'; h.element('#settings-form').dispatch('input',{target:input});
  await h.advance(700);
  assert.equal(h.requests.filter(item=>item.url==='/api/settings').length,1);
  finishFirst(); await h.flush();
  assert.equal(h.requests.filter(item=>item.url==='/api/settings').length,2);
  assert.equal(h.server.platforms.onlyfans.settings.download_directory,'D:\\Newest');
  assert.equal(input.value,'D:\\Newest');
  assert.equal(h.element('#folder-path').textContent,'Saved in D:\\Newest');
});

test('reverting to the saved folder while an earlier write is pending still persists the revert', async () => {
  const h = createHarness(); let finishFirst;
  h.setRoute((url,options,fallback)=>{
    if(url==='/api/settings' && JSON.parse(options.body).settings.download_directory==='D:\\Temporary') {
      return new Promise(resolve=>{finishFirst=()=>resolve(fallback(url,options));});
    }
    return fallback(url,options);
  });
  const input=h.element('#download-directory'); input.value='D:\\Temporary';
  h.element('#settings-form').dispatch('input',{target:input});
  await h.advance(700);
  input.value=''; h.element('#settings-form').dispatch('input',{target:input});
  finishFirst(); await h.flush();
  assert.equal(h.requests.filter(item=>item.url==='/api/settings').length,2);
  assert.equal(h.server.platforms.onlyfans.settings.download_directory,'');
  assert.equal(input.value,'');
  assert.equal(h.ui.state.settingsDraft.onlyfans,undefined);
  assert.equal(h.element('#folder-path').textContent,`Saved in ${h.server.platforms.onlyfans.downloadDirectory.defaultPath}`);
});

test('Save preferences waits for an active folder save and keeps its original platform', async () => {
  const h = createHarness(); let finishFolder;
  h.server.platforms.onlyfans.settings.download_posts = false;
  await h.ui.refreshState();
  h.settingFields.push('#setting-download_posts');
  const checkbox=h.element('#setting-download_posts');
  Object.assign(checkbox,{name:'download_posts',type:'checkbox',checked:true});
  h.element('#settings-form').dispatch('input',{target:checkbox});
  h.setRoute((url,options,fallback)=>{
    if(url==='/api/settings' && Object.keys(JSON.parse(options.body).settings).length===1) {
      return new Promise(resolve=>{finishFolder=()=>resolve(fallback(url,options));});
    }
    return fallback(url,options);
  });
  const input=h.element('#download-directory');input.value='D:\\Final OnlyFans';
  h.element('#settings-form').dispatch('input',{target:input});
  await h.advance(700);
  const saving=h.element('#settings-form').dispatch('submit'); await h.flush();
  assert.equal(input.disabled,true);
  assert.equal(checkbox.disabled,true);
  assert.equal(h.requests.filter(item=>item.url==='/api/settings').length,1);
  h.ui.switchPlatform('patreon');
  finishFolder();await saving;
  const saves=h.requests.filter(item=>item.url==='/api/settings').map(item=>JSON.parse(item.options.body));
  assert.equal(saves.length,2);
  assert.deepEqual(saves[1],{platform:'onlyfans',settings:{download_directory:'D:\\Final OnlyFans',download_posts:true}});
  assert.equal(h.ui.state.settingsDraft.onlyfans,undefined);
  assert.equal(h.server.platforms.patreon.settings.download_directory,'');
  assert.equal(h.element('#folder-path').textContent,`Saved in ${h.server.platforms.patreon.downloadDirectory.path}`);
  assert.equal(h.element('#settings-feedback').textContent,'');
  assert.equal(input.disabled,false);
});

test('a failed preferences save after switching platforms leaves the new form untouched', async () => {
  const h = createHarness(); let finishSave;
  h.setRoute((url,options,fallback)=>url==='/api/settings'
    ?new Promise(resolve=>{finishSave=resolve;}) :fallback(url,options));
  const saving=h.element('#settings-form').dispatch('submit');await h.flush();
  h.ui.switchPlatform('patreon');
  finishSave(h.response({message:'Cannot save this file.'},400));await saving;
  assert.equal(h.element('#settings-feedback').textContent,'');
  assert.equal(h.element('#toast-region').children.length,1);
  assert.match(h.element('#toast-region').children[0].innerHTML,/OnlyFans preferences: Cannot save this file/);
  assert.equal(h.ui.state.platform,'patreon');
  assert.equal(h.element('#settings-form button[type=submit]').disabled,false);
});

test('profile pictures use the local proxy, escape creator text, and retain initials', () => {
  const h = createHarness();
  const suspiciousID = '42"&<';
  h.ui.state.creators.onlyfans = {status: 'ready', creators: [
    {id: suspiciousID, name: 'Alice Baker', username: '<script>alert(1)</script>', avatar: 'https://untrusted.invalid/private?token=secret', avatarVersion: '1"&<'},
    {id: '43', name: 'Charlie Delta', avatar: ''},
  ]};
  h.ui.render();
  const html = h.element('#creator-list').innerHTML;
  assert.match(html, /src="\/api\/avatar\?platform=onlyfans&amp;id=42%22%26%3C&amp;v=1%22%26%3C"/);
  assert.doesNotMatch(html, /untrusted\.invalid|token=secret|<script>/);
  assert.match(html, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);
  assert.match(html, /<span>AB<\/span><img/);
  assert.match(html, /<span>CD<\/span><\/span>/);
  assert.equal((html.match(/<img /g) || []).length, 1);
});

test('a failed avatar image restores initials after a successful image had loaded', () => {
  const h = createHarness();
  const avatar = h.element('fixture-avatar');
  const image = {tagName: 'IMG', parentElement: avatar, hidden: false};
  h.element('#creator-list').dispatch('load', {target: image});
  assert.equal(avatar.classList.contains('has-photo'), true);
  h.element('#creator-list').dispatch('error', {target: image});
  assert.equal(image.hidden, true);
  assert.equal(avatar.classList.contains('has-photo'), false);
});

test('browser login starts without an extension and uses the selected platform and browser', async () => {
  const h = createHarness();
  const button = h.element('#start-login');
  assert.equal(button.disabled, true);
  await button.onclick({currentTarget: button});
  assert.equal(h.requests.filter(item => item.url === '/api/auth/auto').length, 0);
  h.server.browsers = {autoLoginAvailable:true, available:[{id:'chrome',name:'Google Chrome'}]};
  await h.ui.refreshState();
  assert.equal(button.disabled, false);
  h.ui.switchPlatform('patreon');
  h.element('#browser-select').value = 'chrome';
  h.setRoute((url, options, fallback) => {
    if (url === '/api/auth/auto') {
      const payload = JSON.parse(options.body);
      h.server.jobs.active = {id:'login',kind:'auth',status:'running',platform:payload.platform,message:'Sign in in the OnlySnap window.'};
      return h.response({job:structuredClone(h.server.jobs.active)},202);
    }
    return fallback(url, options);
  });
  await button.onclick({currentTarget: button});
  assert.deepEqual(JSON.parse(h.requests.find(item => item.url === '/api/auth/auto').options.body),{platform:'patreon',browser:'chrome'});
  assert.equal(h.emittedEvents.filter(event => event.type === 'onlysnap:connect').length,0);
  assert.equal(h.element('#cancel-browser-login').hidden, false);
  assert.match(h.element('#account-strip').innerHTML,/Connecting/);
  assert.match(h.element('#auto-feedback').textContent,/Sign in in the OnlySnap window/);
});

test('an active browser connection blocks settings, scraping, downloads, and manual saves', async () => {
  const h = createHarness();
  for (const status of ['queued', 'running', 'stopping']) {
    h.ui.state.data.jobs.active = {status,id:'active',kind:'auth',platform:'onlyfans'};
    h.ui.render();
    for (const selector of ['#start-login', '#switch-login-account', '#settings-form button[type=submit]', '#browse-download-folder', '#reset-download-folder', '#refresh-creators', '#start-download', '#manual-panel button[type=submit]']) {
      assert.equal(h.element(selector).disabled, true, `${selector} must be blocked during ${status}`);
    }
    assert.equal(h.element('#cancel-browser-login').disabled,status==='stopping');
  }
});

test('cancelling browser login stops its job and preserves a previously valid session', async () => {
  const h = createHarness();
  h.server.browsers.autoLoginAvailable = true;
  h.server.platforms.onlyfans.auth.status = 'valid';
  h.server.jobs.active = {id:'active',kind:'auth',status:'running',platform:'onlyfans'};
  await h.ui.refreshState();
  h.setRoute((url, options, fallback) => {
    if (url === '/api/jobs/stop') {
      h.server.jobs.active.status = 'stopping';
      return h.response({job:structuredClone(h.server.jobs.active)});
    }
    return fallback(url, options);
  });
  const button=h.element('#cancel-browser-login');
  await button.onclick({currentTarget:button});
  const cancellations = h.requests.filter(item => item.url === '/api/jobs/stop');
  assert.equal(cancellations.length, 1);
  assert.equal(button.disabled,true);
  assert.match(h.element('#auto-feedback').textContent,/Closing the login window/);
  h.server.jobs.history=[{...h.server.jobs.active,status:'cancelled'}];
  h.server.jobs.active=null;
  await h.ui.refreshState();
  assert.equal(button.hidden,true);
  assert.equal(h.element('#settings-form button[type=submit]').disabled, false);
  assert.match(h.element('#auto-feedback').textContent,/Login cancelled/);
  assert.equal(h.ui.sessionState('onlyfans'),'valid');
  assert.doesNotMatch(h.element('#account-strip').innerHTML,/Checking session/);
});

test('Connections refreshes a cached Checking label when local creator loading finishes', () => {
  const h=createHarness();
  h.ui.state.data.platforms.onlyfans.auth.status='valid';
  h.ui.state.loading.onlyfans=true;
  h.ui.render();
  assert.match(h.element('#account-strip').innerHTML,/Checking session/);
  h.ui.state.loading.onlyfans=false;
  h.ui.render();
  assert.match(h.element('#account-strip').innerHTML,/Session verified/);
  assert.doesNotMatch(h.element('#account-strip').innerHTML,/Checking session/);
});

test('an abandoned checking state with no creator operation does not leave a permanent spinner', async () => {
  const h=createHarness();
  h.server.platforms.onlyfans.auth.status='checking';
  await h.ui.refreshState();
  assert.equal(h.ui.sessionState('onlyfans'),'unverified');
  assert.doesNotMatch(h.element('#account-strip').innerHTML,/Checking session/);
  h.server.platforms.onlyfans.auth.status='expired';
  h.server.platforms.onlyfans.creators={status:'error',errorCode:'auth_expired'};
  await h.ui.refreshState();
  assert.equal(h.ui.sessionState('onlyfans'),'expired');
  assert.match(h.element('#account-strip').innerHTML,/Session expired/);
});

const yotiMessage = 'OnlyFans requires Yoti age verification. Complete verification on OnlyFans, then check your session again.';
function requireYoti(h) {
  h.server.platforms.onlyfans.auth = {configured:true,status:'verification_required',errorCode:'verification_required',message:yotiMessage};
  h.server.platforms.onlyfans.creators = {status:'error',creators:[],errorCode:'verification_required',error:yotiMessage};
}

test('Yoti verification stops discovery, preserves the session, and waits for an explicit recheck', async () => {
  const h = createHarness();
  h.setRoute((url, options, fallback) => {
    if (!url.startsWith('/api/creators?')) return fallback(url, options);
    requireYoti(h);
    return h.response(structuredClone(h.server.platforms.onlyfans.creators));
  });
  await h.ui.loadCreators(true);
  await h.flush();
  assert.equal(h.ui.state.loading.onlyfans,false);
  assert.equal(h.ui.creatorRequests.onlyfans,undefined);
  assert.equal(h.ui.sessionState('onlyfans'),'verification_required');
  assert.equal(h.ui.state.data.platforms.onlyfans.auth.configured,true);
  assert.match(h.element('#account-strip').innerHTML,/Yoti verification required/);
  assert.equal(h.element('#welcome-title').textContent,'Yoti verification required.');
  assert.equal(h.element('#welcome-description').textContent,yotiMessage);
  assert.equal(h.element('#empty-description').textContent,yotiMessage);
  assert.equal(h.element('#connection-session-message').textContent,yotiMessage);
  assert.equal(h.element('#connection-session-notice').hidden,false);
  assert.equal(h.element('#connection-verification-actions').hidden,false);
  assert.equal(h.element('#library-verification-link').hidden,false);
  assert.match(h.element('#empty-action').innerHTML,/Check again/);
  assert.equal(h.element('#verification-recheck').disabled,false);
  assert.doesNotMatch(h.element('#welcome-action').innerHTML + h.element('#empty-action').innerHTML,/Reconnect/);
  await h.advance(90000);
  await h.ui.refreshState();
  await h.ui.refreshState();
  assert.equal(h.creatorCalls().length,1);
  assert.equal(h.stopCalls().length,0);
  assert.equal(h.requests.some(item=>item.url==='/api/auth/disconnect'),false);
});

test('an authoritative Yoti requirement replaces a stale expired result and does not load a cached library', async () => {
  const h = createHarness();
  h.ui.state.data.platforms.onlyfans.auth.status='expired';
  h.ui.state.creators.onlyfans={status:'error',creators:[],errorCode:'auth_expired'};
  requireYoti(h);
  h.server.platforms.onlyfans.creators={status:'ready',creators:[{id:'old'}]};
  await h.ui.refreshState();
  assert.equal(h.ui.sessionState('onlyfans'),'verification_required');
  assert.equal(h.ui.state.creators.onlyfans.errorCode,'verification_required');
  assert.equal(h.creatorCalls().length,0);
  assert.match(h.element('#welcome-action').innerHTML,/Check again/);
  assert.doesNotMatch(h.element('#empty-title').textContent,/expired/);
});

test('Yoti Check again performs one new request and clears the requirement after success', async () => {
  const h = createHarness();
  requireYoti(h);
  await h.ui.refreshState();
  h.setRoute((url, options, fallback) => {
    if (!url.startsWith('/api/creators?')) return fallback(url, options);
    h.server.platforms.onlyfans.auth={configured:true,status:'valid',errorCode:null};
    h.server.platforms.onlyfans.creators={status:'ready',creators:[{id:'recovered',name:'Recovered creator'}]};
    return h.response(structuredClone(h.server.platforms.onlyfans.creators));
  });
  const button=h.element('#verification-recheck');
  await button.onclick({currentTarget:button});
  await h.flush();
  assert.equal(h.creatorCalls().length,1);
  assert.match(h.creatorCalls()[0].url,/platform=onlyfans&refresh=1$/);
  assert.equal(h.ui.sessionState('onlyfans'),'valid');
  assert.equal(h.ui.state.creators.onlyfans.status,'ready');
  assert.equal(h.ui.state.creators.onlyfans.creators[0].id,'recovered');
  assert.equal(h.element('#connection-session-notice').hidden,true);
  assert.equal(h.element('#connection-verification-actions').hidden,true);
  assert.equal(h.element('#library-verification-link').hidden,true);
  assert.doesNotMatch(h.element('#account-strip').innerHTML,/Yoti|Checking session/);
  h.ui.state.selections.onlyfans.add('recovered');
  h.ui.render();
  assert.equal(h.element('#start-download').disabled,false);
  await h.advance(90000);
  assert.equal(h.creatorCalls().length,1);
});

test('cancelling a Yoti recheck stops the request and keeps the verification notice', async () => {
  const h = createHarness();
  requireYoti(h);
  await h.ui.refreshState();
  h.setRoute((url, options, fallback) => url.startsWith('/api/creators?')
    ? h.response({status:'loading',creators:[]}) : fallback(url,options));
  const button=h.element('#verification-recheck');
  await button.onclick({currentTarget:button});
  assert.equal(h.ui.state.loading.onlyfans,true);
  assert.equal(button.textContent,'Cancel check');
  assert.equal(button.disabled,false);
  assert.equal(h.element('#start-download').disabled,true);
  await button.onclick({currentTarget:button});
  await h.advance(90000);
  assert.equal(h.ui.state.loading.onlyfans,false);
  assert.equal(h.ui.creatorRequests.onlyfans,undefined);
  assert.equal(h.creatorCalls().length,1);
  assert.equal(h.stopCalls().length,1);
  assert.equal(h.ui.sessionState('onlyfans'),'verification_required');
  assert.equal(button.textContent,'Check again');
});

test('Yoti blocks download submission even when a stale enabled button is invoked', async () => {
  const h = createHarness();
  requireYoti(h);
  await h.ui.refreshState();
  h.ui.state.creators.onlyfans={status:'ready',creators:[{id:'cached'}]};
  h.ui.state.selections.onlyfans.add('cached');
  h.ui.render();
  const button=h.element('#start-download');
  assert.equal(button.disabled,true);
  button.disabled=false;
  await button.onclick({currentTarget:button});
  assert.equal(h.requests.filter(item=>item.url==='/api/jobs').length,0);
  assert.match(h.element('#toast-region').children[0].innerHTML,/OnlyFans requires Yoti age verification/);
  assert.equal(button.disabled,true);
});

test('an OnlyFans Yoti requirement does not block or alter Patreon', async () => {
  const h = createHarness();
  requireYoti(h);
  h.server.platforms.patreon.auth={configured:true,status:'valid'};
  await h.ui.refreshState();
  h.ui.state.creators.patreon={status:'ready',creators:[{id:'p1',name:'Patreon creator'}]};
  h.ui.state.selections.patreon.add('p1');
  h.ui.switchPlatform('patreon');
  assert.equal(h.ui.sessionState('patreon'),'valid');
  assert.equal(h.element('#connection-session-notice').hidden,true);
  assert.equal(h.element('#connection-verification-actions').hidden,true);
  assert.equal(h.element('#library-verification-link').hidden,true);
  assert.equal(h.element('#start-download').disabled,false);
  assert.doesNotMatch(h.element('#welcome-title').textContent,/Yoti|verification required/);
  h.ui.switchPlatform('onlyfans');
  assert.equal(h.element('#connection-session-notice').hidden,false);
  assert.equal(h.element('#start-download').disabled,true);
});

test('a generic HTTP 400 response is not labeled as a Yoti verification requirement', async () => {
  const h = createHarness();
  h.setRoute((url, options, fallback) => url.startsWith('/api/creators?')
    ? h.response({status:'error',creators:[],errorCode:'http_error',error:'The platform rejected this request (HTTP 400). Try again later.'})
    : fallback(url,options));
  await h.ui.loadCreators(true);
  await h.flush();
  assert.notEqual(h.ui.sessionState('onlyfans'),'verification_required');
  assert.equal(h.element('#library-verification-link').hidden,true);
  assert.equal(h.element('#connection-verification-actions').hidden,true);
  assert.match(h.element('#empty-description').textContent,/HTTP 400/);
});

test('verification links always open the fixed OnlyFans site', () => {
  const html=fs.readFileSync(path.join(__dirname,'../Site/web/index.html'),'utf8');
  assert.match(html,/<a id="library-verification-link"[^>]+href="https:\/\/onlyfans\.com\/"[^>]+rel="noopener noreferrer"/);
  assert.match(html,/id="connection-verification-actions"[^>]*><a[^>]+href="https:\/\/onlyfans\.com\/"[^>]+rel="noopener noreferrer"/);
});

function downloadJob(overrides = {}) {
  return {
    id:'download-one', kind:'download', platform:'onlyfans', status:'completed',
    message:'Download completed.', progress:100, total:1,
    createdAt:'2026-09-20T12:00:00Z', startedAt:'2026-09-20T12:00:00Z', finishedAt:'2026-09-20T12:00:05Z',
    folders:[{creatorId:'17',name:'Example creator',path:'C:\\Saved downloads\\Example creator',available:true}],
    logs:[], ...overrides,
  };
}

test('manual-only computers select Paste manually and never suggest installing automatic capture', async () => {
  const h=createHarness();
  assert.match(h.element('#dependencies-panel').innerHTML,/data-install-deps="browser"/);
  // Changing capability must invalidate a previously rendered Tools panel.
  h.ui.state.data.browsers={available:[],autoLoginAvailable:false,manualOnly:true};
  h.ui.render();
  assert.equal(h.ui.state.login,'manual');
  assert.equal(h.element('#manual-panel').hidden,false);
  assert.equal(h.element('#auto-panel').hidden,true);
  assert.equal(h.element('#auto-tab').disabled,true);
  assert.equal(h.element('#start-login').disabled,true);
  assert.equal(h.element('#switch-login-account').disabled,true);
  assert.equal(h.element('#browser-select').disabled,true);
  assert.match(h.element('#manual-hint').textContent,/Use Paste manually on macOS, Linux, and servers/);
  assert.match(h.element('#manual-hint').textContent,/User-Id and X-Bc/);
  assert.match(h.element('#dependencies-panel').innerHTML,/Use Paste manually on macOS, Linux, and servers/);
  assert.doesNotMatch(h.element('#dependencies-panel').innerHTML,/data-install-deps="browser"|Install support|separate OnlySnap login window/);
  assert.doesNotMatch(h.element('#auto-feedback').textContent,/Install/);
  await h.element('#start-login').onclick({currentTarget:h.element('#start-login')});
  assert.equal(h.requests.length,0);
  h.ui.switchPlatform('patreon');
  assert.equal(h.ui.state.login,'manual');
  assert.match(h.element('#manual-hint').textContent,/Use Paste manually on macOS, Linux, and servers/);
  assert.match(h.element('#manual-hint').textContent,/session_id/);
  // Moving back to a capable server restores the controls and Tools card.
  h.ui.state.data.browsers={available:[{id:'edge',name:'Microsoft Edge'}],autoLoginAvailable:true,manualOnly:false};
  h.ui.render();
  assert.equal(h.element('#auto-tab').disabled,false);
  assert.equal(h.element('#auto-tab').hidden,false);
  assert.match(h.element('#dependencies-panel').innerHTML,/data-install-deps="browser"/);
});

test('macOS detection hides auto-login tab and panel, showing only manual paste', async () => {
  const h=createHarness();
  h.ui.state.data.isMac = true;
  h.ui.render();
  assert.equal(h.ui.state.login,'manual');
  assert.equal(h.element('#manual-panel').hidden,false);
  assert.equal(h.element('#auto-panel').hidden,true);
  assert.equal(h.element('#auto-tab').disabled,true);
  assert.equal(h.element('#auto-tab').hidden,true);
  assert.equal(h.element('#start-login').disabled,true);
  assert.equal(h.element('#switch-login-account').disabled,true);
  assert.match(h.element('#manual-hint').textContent,/Use Paste manually on macOS/);
});
function displayDownload(h, job = downloadJob(), canOpen = true) {
  h.ui.state.data.folderOpenAvailable = canOpen;
  h.ui.state.data.jobs = {active:['queued','running','stopping'].includes(job.status) ? job : null,history:['queued','running','stopping'].includes(job.status) ? [] : [job]};
  h.ui.render();
  return job;
}
function clickFolder(h, jobId = 'download-one', creatorId = '17') {
  const button = {disabled:false,dataset:{folderJob:jobId,openFolder:creatorId}};
  return h.element('#active-job').dispatch('click',{target:{closest:selector=>selector==='[data-open-folder]' ? button : null}});
}

test('Open folder uses the selected completed job and creator, without starting a download', async () => {
  const h = createHarness();
  const oldJob = downloadJob({id:'older-download',folders:[{creatorId:'23',name:'Previous creator',path:'D:\\Previous location\\Creator',available:true}]});
  h.ui.state.data.folderOpenAvailable = true;
  h.ui.state.data.jobs.history = [downloadJob(),oldJob];
  h.ui.state.historyJob = oldJob.id;
  h.ui.state.data.platforms.onlyfans.downloadDirectory.path = 'E:\\New location';
  h.ui.render();
  const html=h.element('#active-job').innerHTML;
  assert.match(html,/Open folder/);
  assert.match(html,/D:\\Previous location\\Creator/);
  assert.doesNotMatch(html,/E:\\New location/);
  h.setRoute((url,options,fallback)=>url==='/api/folders/open' ? h.response({opened:true,foregroundRequested:true}) : fallback(url,options));
  await clickFolder(h,oldJob.id,'23');
  const requests=h.requests.filter(request=>request.url==='/api/folders/open');
  assert.equal(requests.length,1);
  assert.deepEqual(JSON.parse(requests[0].options.body),{jobId:'older-download',creatorId:'23'});
  assert.equal(h.requests.filter(request=>request.url==='/api/jobs').length,0);
});

test('running downloads can open folders already created and suppress duplicate clicks', async () => {
  const h = createHarness();
  displayDownload(h,downloadJob({status:'running',progress:40,finishedAt:null}));
  let finishOpen;
  h.setRoute((url,options,fallback)=>url==='/api/folders/open'
    ? new Promise(resolve=>{finishOpen=()=>resolve(h.response({opened:true}));}) : fallback(url,options));
  const first=clickFolder(h);
  await h.flush();
  assert.match(h.element('#active-job').innerHTML,/disabled[^>]*>[\s\S]*Opening…/);
  await clickFolder(h);
  assert.equal(h.requests.filter(request=>request.url==='/api/folders/open').length,1);
  finishOpen();
  await first;
  assert.match(h.element('#active-job').innerHTML,/Open folder/);
  assert.doesNotMatch(h.element('#active-job').innerHTML,/Opening…/);
});

test('unavailable desktops show the folder path and explanation without an Open folder button', async () => {
  const h = createHarness();
  displayDownload(h,downloadJob(),false);
  const html=h.element('#active-job').innerHTML;
  assert.match(html,/C:\\Saved downloads\\Example creator/);
  assert.match(html,/No desktop file manager is available/);
  assert.doesNotMatch(html,/data-open-folder/);
  await clickFolder(h);
  assert.equal(h.requests.length,0);
});

test('missing or moved folders cannot be opened and offline folder buttons are disabled', async () => {
  const h = createHarness();
  displayDownload(h,downloadJob({folders:[{creatorId:'17',name:'Creator',path:'C:\\Moved',available:false}]}));
  assert.match(h.element('#active-job').innerHTML,/Folder is not available yet, or has been moved/);
  assert.doesNotMatch(h.element('#active-job').innerHTML,/data-open-folder/);
  await clickFolder(h);
  displayDownload(h);
  h.ui.state.online=false;
  h.ui.render();
  assert.match(h.element('#active-job').innerHTML,/data-folder-job="download-one" disabled/);
  await clickFolder(h);
  assert.equal(h.requests.length,0);
});

test('folder API failure reports the real error and allows another attempt', async () => {
  const h = createHarness();
  displayDownload(h);
  h.setRoute((url,options,fallback)=>url==='/api/folders/open' ? h.response({message:'The creator folder has been moved.'},404) : fallback(url,options));
  await clickFolder(h);
  assert.match(h.element('#toast-region').children.at(-1).innerHTML,/The creator folder has been moved/);
  assert.match(h.element('#active-job').innerHTML,/Open folder/);
  assert.doesNotMatch(h.element('#active-job').innerHTML,/Opening…/);
});

test('a folder opened in the background shows the returned foreground warning', async () => {
  const h=createHarness();
  displayDownload(h);
  h.setRoute((url,options,fallback)=>url==='/api/folders/open'
    ? h.response({opened:true,foreground:false,message:'Windows kept the creator folder in the background. Select Explorer from the taskbar.'})
    : fallback(url,options));
  await clickFolder(h);
  assert.equal(h.element('#toast-region').children.length,1);
  assert.match(h.element('#toast-region').children[0].innerHTML,/Windows kept the creator folder in the background\. Select Explorer from the taskbar\./);
  assert.match(h.element('#active-job').innerHTML,/Open folder/);
  assert.doesNotMatch(h.element('#active-job').innerHTML,/Opening…/);
});

for (const result of [{opened:true,foreground:true},{opened:true}]) {
  test(`opening a folder remains quiet when foreground is ${String(result.foreground)}`, async () => {
    const h=createHarness();
    displayDownload(h);
    h.setRoute((url,options,fallback)=>url==='/api/folders/open' ? h.response(result) : fallback(url,options));
    await clickFolder(h);
    assert.equal(h.element('#toast-region').children.length,0);
  });
}

test('folder names, paths and identifiers are escaped in generated controls', () => {
  const h = createHarness();
  displayDownload(h,downloadJob({id:'job" onclick="bad',folders:[{creatorId:'17" autofocus',name:'<img src=x onerror=bad>',path:'C:\\A&B\\<script>',available:true}]}));
  const html=h.element('#active-job').innerHTML;
  assert.match(html,/&lt;img src=x onerror=bad&gt;/);
  assert.match(html,/C:\\A&amp;B\\&lt;script&gt;/);
  assert.match(html,/data-open-folder="17&quot; autofocus"/);
  assert.match(html,/data-folder-job="job&quot; onclick=&quot;bad"/);
  assert.doesNotMatch(html,/<img|<script| onclick="bad/);
});

test('activity groups consecutive timestamps and keeps counts, warnings and errors before the completion marker', () => {
  const h = createHarness();
  displayDownload(h,downloadJob({logs:[
    {time:'2026-09-20T12:52:25Z',level:'info',message:'Scanning files'},
    {time:'2026-09-20T12:52:26.001Z',level:'info',message:'Total files scanned: 35'},
    {time:'2026-09-20T12:52:26.120Z',level:'info',message:'New files downloaded: 35'},
    {time:'2026-09-20T12:52:26.140Z',level:'warning',message:'One optional preview was unavailable'},
    {time:'2026-09-20T12:52:26.180Z',level:'error',message:'A retry was needed'},
    {time:'2026-09-20T12:52:26.999Z',level:'success',message:'Download completed.'},
  ]}));
  const html=h.element('#activity-log').innerHTML;
  assert.equal((html.match(/class="log-time"/g)||[]).length,2);
  assert.equal((html.match(/class="log-entry /g)||[]).length,6);
  assert.match(html,/class="log-entry warning">[\s\S]*One optional preview was unavailable/);
  assert.match(html,/class="log-entry error">[\s\S]*A retry was needed/);
  assert.match(html,/class="log-entry success completion"/);
  assert.ok(html.indexOf('New files downloaded: 35')<html.indexOf('Download completed.'));
  assert.match(h.element('#active-job').innerHTML,/<h2>Download completed<\/h2>/);
});

for (const [status,title] of [['failed','Download failed'],['cancelled','Download stopped']]) {
  test(`${status} downloads retain their outcome and never style an old success line as completion`, () => {
    const h=createHarness();
    displayDownload(h,downloadJob({status,error:status==='failed' ? 'Download request failed.' : null,message:'Operation stopped.',logs:[{time:'2026-09-20T12:52:26Z',level:'success',message:'Download completed.'}]}));
    assert.match(h.element('#active-job').innerHTML,new RegExp(`<h2>${title}</h2>`));
    assert.doesNotMatch(h.element('#activity-log').innerHTML,/success completion/);
    if (status==='failed') assert.match(h.element('#active-job').innerHTML,/Download request failed\./);
  });
}

const TRIAL_CODE_ONE='0123456789abcdef0123456789abcdef';
const TRIAL_CODE_TWO='fedcba9876543210fedcba9876543210';
function trialGroup(overrides={}) {
  return {
    key:'example-creator',username:'example_creator',name:'Example Creator',userId:'101',
    hasAvatar:true,avatarVersion:'picture-v1',profileComplete:true,
    trialCount:2,knownDays:0,knownDurations:0,allDurationsKnown:false,
    trials:[{code:TRIAL_CODE_ONE,days:0,checked:false},{code:TRIAL_CODE_TWO,days:0,checked:false}],
    ...overrides,
  };
}
function trialCatalog(groups=[trialGroup()],overrides={}) {
  return {groups,page:1,pageCount:1,filteredCreators:groups.length,totalTxtLinks:2,visibleLinks:2,creatorCount:groups.length,hiddenSubscribedLinks:0,...overrides};
}
function prepareTrialsHarness(catalog=trialCatalog(), options={}) {
  const h=createHarness(options);
  h.ui.state.page='trials';
  h.context.location.hash='#trials';
  h.ui.state.data.platforms.onlyfans.auth.status='valid';
  h.server.platforms.onlyfans.auth.status='valid';
  h.trialsCatalog=catalog;
  h.setRoute((url,options,fallback)=>{
    if(url.startsWith('/api/trials/catalog?')) return h.response(structuredClone(h.trialsCatalog));
    if(url==='/api/trials/profiles') return h.response({updated:0});
    if(url==='/api/trials/reload') return h.response({ok:true});
    if(url==='/api/trials/check') {
      const {code}=JSON.parse(options.body);
      return h.response({ok:true,trial:{code,days:14,username:'example_creator',name:'Example Creator',userId:'101'}});
    }
    if(url==='/api/trials/claim') return h.response({ok:true,message:'Subscribed successfully',expiresAt:'2026-10-04T12:00:00Z'});
    return fallback(url,options);
  });
  h.trialCalls=action=>h.requests.filter(request=>request.url==='/api/trials/'+action);
  return h;
}

test('opening the trial catalog and selecting a creator never checks or claims a code', async () => {
  const h=prepareTrialsHarness();
  await h.ui.loadTrials();
  await h.flush();
  assert.match(h.element('#trials-grid').innerHTML,/Example Creator/);
  assert.equal(h.ui.state.trials.loading,false);
  h.ui.state.trials.selected='example-creator';
  h.ui.renderTrials();
  assert.match(h.element('#trials-detail').innerHTML,/Example Creator/);
  assert.equal(h.trialCalls('check').length,0);
  assert.equal(h.trialCalls('claim').length,0);
  assert.equal(h.trialCalls('profiles').length,0);
});

test('checking one trial sends only that code and waits for explicit confirmation', async () => {
  const h=prepareTrialsHarness();
  await h.ui.loadTrials();
  await h.ui.checkTrial(TRIAL_CODE_TWO);
  assert.equal(h.trialCalls('check').length,1);
  assert.deepEqual(JSON.parse(h.trialCalls('check')[0].options.body),{code:TRIAL_CODE_TWO});
  assert.equal(h.trialCalls('claim').length,0);
  assert.equal(h.ui.state.trials.pending.code,TRIAL_CODE_TWO);
  assert.equal(h.element('#trial-confirm-dialog').open,true);
  assert.match(h.element('#trial-confirm-description').textContent,/Example Creator/);
  assert.match(h.element('#trial-confirm-description').textContent,/14/);
});

test('confirming a checked trial claims its exact code once and clears the confirmation', async () => {
  const h=prepareTrialsHarness();
  await h.ui.loadTrials();
  await h.ui.claimTrial();
  assert.equal(h.trialCalls('claim').length,0);
  await h.ui.checkTrial(TRIAL_CODE_TWO);
  let finishClaim;
  h.setRoute((url,options,fallback)=>url==='/api/trials/claim'
    ? new Promise(resolve=>{finishClaim=()=>resolve(h.response({ok:true,message:'Subscribed successfully'}));})
    : fallback(url,options));
  const first=h.element('#trial-confirm-accept').onclick({currentTarget:h.element('#trial-confirm-accept')});
  await h.flush();
  assert.equal(h.trialCalls('claim').length,1);
  assert.deepEqual(JSON.parse(h.trialCalls('claim')[0].options.body),{code:TRIAL_CODE_TWO});
  await h.ui.claimTrial();
  assert.equal(h.trialCalls('claim').length,1);
  finishClaim();
  await first;
  await h.flush();
  assert.equal(h.ui.state.trials.pending,null);
  assert.equal(h.element('#trial-confirm-dialog').open,false);
  assert.equal(h.ui.state.trials.busy,'');
});

test('a confirmed trial disappears immediately and the next creator works during slow background refreshes', async () => {
  const next = trialGroup({key:'next-creator',username:'next_creator',name:'Next Creator',userId:'102',
    trials:[{code:'next-code',days:7}],trialCount:1});
  const h = prepareTrialsHarness(trialCatalog([trialGroup(),next],{visibleLinks:3,totalTxtLinks:3}));
  await h.ui.loadTrials();
  h.ui.state.trials.selected = 'example-creator';
  await h.ui.checkTrial(TRIAL_CODE_TWO);
  let finishCatalog;
  h.setRoute((url,options,fallback)=>{
    if (url.startsWith('/api/trials/catalog?')) return new Promise(resolve=>{finishCatalog=resolve;});
    if (url.startsWith('/api/creators?')) return h.response({status:'loading',creators:[]});
    return fallback(url,options);
  });
  await h.ui.claimTrial();
  assert.equal(h.ui.state.trials.busy,'');
  assert.equal(h.ui.state.trials.loading,false);
  assert.equal(h.ui.state.loading.onlyfans,true);
  assert.equal(h.ui.state.trials.catalog.creatorCount,1);
  assert.equal(h.ui.state.trials.catalog.visibleLinks,1);
  assert.equal(h.ui.state.trials.catalog.hiddenSubscribedLinks,2);
  assert.doesNotMatch(h.element('#trials-grid').innerHTML,/Example Creator/);
  h.element('#trials-grid').dispatch('click',{target:{closest:()=>({dataset:{trialCreator:next.key}})}});
  assert.equal(h.ui.state.trials.selected,next.key);
  assert.match(h.element('#trials-detail').innerHTML,/Next Creator/);
  await h.ui.checkTrial('next-code');
  assert.equal(h.ui.state.trials.pending.code,'next-code');
  finishCatalog(h.response(trialCatalog([next],{totalTxtLinks:3,visibleLinks:1,hiddenSubscribedLinks:2})));
  await h.flush();
  assert.equal(h.ui.state.trials.pending.code,'next-code');
  assert.equal(h.element('#trial-confirm-dialog').open,true);
  assert.doesNotMatch(h.element('#trials-grid').innerHTML,/Example Creator/);
  assert.equal(h.trialCalls('claim').length,1);
});

test('a profile refresh started before a claim cannot bring the subscribed creator back', async () => {
  const h = prepareTrialsHarness(trialCatalog([trialGroup({profileComplete:false})]));
  let finishProfiles, finishStaleCatalog;
  let catalogCalls = 0;
  h.setRoute((url,options,fallback)=>{
    if (url === '/api/trials/profiles') return new Promise(resolve=>{finishProfiles=resolve;});
    if (url.startsWith('/api/trials/catalog?') && ++catalogCalls === 2) {
      return new Promise(resolve=>{finishStaleCatalog=resolve;});
    }
    return fallback(url,options);
  });
  await h.ui.loadTrials();
  finishProfiles(h.response({updated:1}));
  await h.flush();
  await h.ui.checkTrial(TRIAL_CODE_TWO);
  h.trialsCatalog = trialCatalog([],{visibleLinks:0,hiddenSubscribedLinks:2});
  await h.ui.claimTrial();
  await h.flush();
  finishStaleCatalog(h.response(trialCatalog()));
  await h.flush();
  assert.equal(h.ui.state.trials.catalog.groups.length,0);
  assert.doesNotMatch(h.element('#trials-grid').innerHTML,/Example Creator/);
});

test('confirming a checked trial automatically refreshes subscriptions and creators', async () => {
  const h = prepareTrialsHarness();
  await h.ui.loadTrials();
  await h.ui.checkTrial(TRIAL_CODE_TWO);
  h.setRoute((url, options, fallback) => {
    if (url === '/api/trials/claim') {
      return h.response({ok: true, message: 'Subscribed successfully'});
    }
    if (url.startsWith('/api/creators?')) {
      return h.response({
        status: 'ready',
        creators: [
          {id: '101', name: 'Example Creator', username: 'example_creator', type: 'Trial'},
        ],
      });
    }
    return fallback(url, options);
  });
  await h.element('#trial-confirm-accept').onclick({currentTarget: h.element('#trial-confirm-accept')});
  await h.flush();
  assert.equal(h.ui.state.creators.onlyfans.status, 'ready');
  assert.equal(h.ui.state.creators.onlyfans.creators.length, 1);
  assert.equal(h.ui.state.creators.onlyfans.creators[0].id, '101');
  assert.ok(h.creatorCalls().some(req => req.url.includes('platform=onlyfans') && req.url.includes('refresh=1')));
});

for (const cancellation of ['button','escape']) {
  test(`trial confirmation ${cancellation} cancellation clears the pending claim without subscribing`, async () => {
    const h=prepareTrialsHarness();
    await h.ui.loadTrials();
    await h.ui.checkTrial(TRIAL_CODE_ONE);
    if(cancellation==='button') h.element('#trial-confirm-cancel').onclick();
    else h.element('#trial-confirm-dialog').dispatch('cancel');
    await h.flush();
    assert.equal(h.ui.state.trials.pending,null);
    await h.ui.claimTrial();
    assert.equal(h.trialCalls('claim').length,0);
  });
}

test('concurrent trial checks cannot open multiple confirmations or claim anything', async () => {
  const h=prepareTrialsHarness();
  await h.ui.loadTrials();
  let finishCheck;
  h.setRoute((url,options,fallback)=>url==='/api/trials/check'
    ? new Promise(resolve=>{finishCheck=()=>resolve(h.response({ok:true,trial:{code:TRIAL_CODE_ONE,days:7,name:'Example Creator',username:'example_creator'}}));})
    : fallback(url,options));
  const first=h.ui.checkTrial(TRIAL_CODE_ONE);
  await h.flush();
  await h.ui.checkTrial(TRIAL_CODE_TWO);
  assert.equal(h.trialCalls('check').length,1);
  finishCheck();
  await first;
  assert.equal(h.ui.state.trials.pending.code,TRIAL_CODE_ONE);
  assert.equal(h.trialCalls('claim').length,0);
});

test('an inconclusive trial check leaves the catalog entry intact and does not invite a claim', async () => {
  const h=prepareTrialsHarness();
  await h.ui.loadTrials();
  h.setRoute((url,options,fallback)=>url==='/api/trials/check'
    ? h.response({message:'OnlyFans requested age verification. Trial kept in TXT.',kept:true,category:'verification'},428)
    : fallback(url,options));
  await h.ui.checkTrial(TRIAL_CODE_ONE);
  assert.equal(h.ui.state.trials.pending,null);
  assert.equal(h.element('#trial-confirm-dialog').open,false);
  assert.equal(h.trialCalls('claim').length,0);
  assert.ok(h.ui.state.trials.catalog.groups[0].trials.some(trial=>trial.code===TRIAL_CODE_ONE));
  assert.match(h.element('#trials-status').textContent,/age verification/);
});

test('a stale trial catalog response cannot overwrite a newer search', async () => {
  const h=prepareTrialsHarness();
  let finishOld;
  h.setRoute((url,options,fallback)=>{
    if(url.startsWith('/api/trials/catalog?')) {
      const query=new URL(url,'http://127.0.0.1:8765').searchParams;
      if(query.get('search')==='old search') return new Promise(resolve=>{finishOld=()=>resolve(h.response(trialCatalog([trialGroup({name:'Old result'})])));});
      if(query.get('search')==='new search') return h.response(trialCatalog([trialGroup({name:'New result'})]));
    }
    return fallback(url,options);
  });
  h.ui.state.trials.search='old search';
  const old=h.ui.loadTrials();
  await h.flush();
  h.ui.state.trials.search='new search';
  await h.ui.loadTrials();
  finishOld();
  await old;
  assert.equal(h.ui.state.trials.catalog.groups[0].name,'New result');
  assert.equal(h.ui.state.trials.search,'new search');
  assert.equal(h.ui.state.trials.loading,false);
  assert.doesNotMatch(h.element('#trials-grid').innerHTML,/Old result/);
});

test('reloading the TXT reloads the catalog without checking or claiming trials', async () => {
  const h=prepareTrialsHarness();
  await h.ui.loadTrials();
  await h.ui.loadTrials({reload:true});
  assert.equal(h.trialCalls('reload').length,1);
  assert.deepEqual(JSON.parse(h.trialCalls('reload')[0].options.body),{});
  assert.equal(h.requests.filter(request=>request.url.startsWith('/api/trials/catalog?')).length,2);
  assert.equal(h.trialCalls('check').length,0);
  assert.equal(h.trialCalls('claim').length,0);
  assert.equal(h.ui.state.trials.loading,false);
});

test('trial profile hydration targets visible incomplete profiles without checking codes', async () => {
  const h=prepareTrialsHarness(trialCatalog([
    trialGroup({key:'visible-new',username:'visible_new',profileComplete:false}),
    trialGroup({key:'already-ready',username:'already_ready',profileComplete:true}),
  ]));
  await h.ui.loadTrials();
  await h.flush();
  assert.equal(h.trialCalls('profiles').length,1);
  assert.deepEqual(JSON.parse(h.trialCalls('profiles')[0].options.body),{usernames:['visible_new']});
  assert.equal(h.trialCalls('check').length,0);
  assert.equal(h.trialCalls('claim').length,0);
});

test('trial creator text and trial codes are escaped in catalog and details', async () => {
  const h=prepareTrialsHarness(trialCatalog([trialGroup({
    name:'<img src=x onerror=bad>',username:'creator"><script>',key:'key" onclick="bad',
    trials:[{code:'code" onclick="bad',days:14,checked:false}],trialCount:1,
  })]));
  await h.ui.loadTrials();
  h.ui.state.trials.selected='key" onclick="bad';
  h.ui.renderTrials();
  const html=h.element('#trials-grid').innerHTML+h.element('#trials-detail').innerHTML;
  assert.match(html,/&lt;img src=x onerror=bad&gt;/);
  assert.match(html,/&quot;/);
  assert.doesNotMatch(html,/<script>|<img src=x| onclick="bad/);
  assert.equal(h.trialCalls('check').length,0);
});

test('Patreon hides Trials and refuses catalog, check and claim requests', async () => {
  const h=prepareTrialsHarness();
  await h.ui.loadTrials();
  await h.ui.checkTrial(TRIAL_CODE_ONE);
  h.ui.switchPlatform('patreon');
  const count=h.requests.length;
  assert.equal(h.element('#trials-nav').hidden,true);
  assert.notEqual(h.ui.state.page,'trials');
  assert.equal(h.ui.state.trials.pending,null);
  assert.equal(h.element('#trial-confirm-dialog').open,false);
  await h.ui.loadTrials();
  await h.ui.checkTrial(TRIAL_CODE_ONE);
  await h.ui.claimTrial();
  assert.equal(h.requests.length,count);
  assert.equal(h.trialCalls('claim').length,0);
});

test('a late trial check cannot reopen confirmation after leaving OnlyFans Trials', async () => {
  const h=prepareTrialsHarness();
  await h.ui.loadTrials();
  let finishCheck;
  h.setRoute((url,options,fallback)=>url==='/api/trials/check'
    ? new Promise(resolve=>{finishCheck=()=>resolve(h.response({ok:true,trial:{code:TRIAL_CODE_ONE,days:7,name:'Example Creator',username:'example_creator'}}));})
    : fallback(url,options));
  const check=h.ui.checkTrial(TRIAL_CODE_ONE);
  await h.flush();
  h.ui.switchPlatform('patreon');
  finishCheck();
  await check;
  assert.equal(h.ui.state.trials.pending,null);
  assert.equal(h.element('#trial-confirm-dialog').open,false);
  assert.equal(h.ui.state.trials.busy,'');
  assert.equal(h.trialCalls('claim').length,0);
});

test('typing a trial search invalidates the previous query before the debounce finishes', async () => {
  const h=prepareTrialsHarness();
  let finishOld;
  h.setRoute((url,options,fallback)=>{
    if(url.startsWith('/api/trials/catalog?') && !new URL(url,'http://127.0.0.1:8765').searchParams.get('search')) {
      return new Promise(resolve=>{finishOld=()=>resolve(h.response(trialCatalog([trialGroup({name:'Stale creator'})])));});
    }
    return fallback(url,options);
  });
  const old=h.ui.loadTrials();
  await h.flush();
  h.element('#trials-search').dispatch('input',{target:{value:'  new & name  '}});
  finishOld();
  await old;
  assert.equal(h.ui.state.trials.catalog,null);
  assert.equal(h.ui.state.trials.search,'new & name');
  assert.equal(h.requests.filter(request=>request.url.startsWith('/api/trials/catalog?')).length,1);
  await h.advance(250);
  const calls=h.requests.filter(request=>request.url.startsWith('/api/trials/catalog?'));
  assert.equal(calls.length,2);
  assert.equal(new URL(calls[1].url,'http://127.0.0.1:8765').searchParams.get('search'),'new & name');
  assert.doesNotMatch(h.element('#trials-grid').innerHTML,/Stale creator/);
});

test('an uncertain trial claim is never retried automatically or by a repeated confirmation', async () => {
  const h=prepareTrialsHarness();
  await h.ui.loadTrials();
  await h.ui.checkTrial(TRIAL_CODE_ONE);
  h.setRoute((url,options,fallback)=>{
    if(url==='/api/trials/claim') return Promise.reject(vm.runInContext('new TypeError("Connection lost")',h.context));
    return fallback(url,options);
  });
  await h.ui.claimTrial();
  assert.equal(h.ui.state.trials.pending,null);
  assert.equal(h.element('#trial-confirm-dialog').open,false);
  assert.match(h.element('#trials-status').textContent,/subscription result could not be confirmed/);
  await h.ui.claimTrial();
  await h.advance(90000);
  assert.equal(h.trialCalls('claim').length,1);
});

test('trial pagination and selected creator persist in localStorage and across page refreshes', async () => {
  const catalogPage4 = trialCatalog([trialGroup({key: 'creator-page-4', name: 'Creator Page Four'})], {page: 4, pageCount: 10});
  const h1 = prepareTrialsHarness(catalogPage4);
  await h1.ui.loadTrials();
  assert.equal(h1.ui.state.trials.page, 4);
  assert.equal(h1.storage.get('onlysnap-trials-page'), '4');

  // Select creator on page 4
  h1.element('#trials-grid').dispatch('click', {target: {closest: () => ({dataset: {trialCreator: 'creator-page-4'}})}});
  assert.equal(h1.ui.state.trials.selected, 'creator-page-4');
  assert.equal(h1.storage.get('onlysnap-trials-selected'), 'creator-page-4');

  // Simulate refresh: instantiate harness with the same storage and route
  const h2 = prepareTrialsHarness(catalogPage4, {storage: h1.storage});
  assert.equal(h2.ui.state.trials.page, 4);
  assert.equal(h2.ui.state.trials.selected, 'creator-page-4');

  // Trigger loadTrials on refreshed harness
  await h2.ui.loadTrials();
  const catalogRequests = h2.requests.filter(r => r.url.startsWith('/api/trials/catalog?'));
  assert.ok(catalogRequests.length > 0);
  const requestedUrl = new URL(catalogRequests[0].url, 'http://127.0.0.1:8765');
  assert.equal(requestedUrl.searchParams.get('page'), '4');
  assert.equal(h2.ui.state.trials.selected, 'creator-page-4');

  // Typing a new search resets page to 1 in state and storage
  h2.element('#trials-search').dispatch('input', {target: {value: 'new query'}});
  assert.equal(h2.ui.state.trials.page, 1);
  assert.equal(h2.storage.get('onlysnap-trials-page'), '1');
});

test('manual setup switches the exact site, network request and required headers with the platform', () => {
  const h=createHarness();
  assert.equal(h.element('#site-login-link').href,'https://onlyfans.com/my/chats/');
  assert.equal(h.element('#manual-step').textContent,'onlyfans.com/api2/v2/chats?limit=10&...');
  assert.match(h.element('#manual-hint').textContent,/Cookie, User-Agent, User-Id and X-Bc/);
  h.ui.switchPlatform('patreon');
  assert.equal(h.element('#site-login-link').href,'https://www.patreon.com/messages/?mode=user&tab=chats');
  assert.equal(h.element('#manual-step').textContent,'patreon.com/_next/data/.../messages.json?mode=user&tab=chats');
  assert.match(h.element('#manual-hint').textContent,/Cookie \(with session_id\) and User-Agent/);
  assert.doesNotMatch(h.element('#manual-step').textContent,/onlyfans/);
  h.ui.switchPlatform('onlyfans');
  assert.equal(h.element('#site-login-link').href,'https://onlyfans.com/my/chats/');
  assert.equal(h.element('#manual-step').textContent,'onlyfans.com/api2/v2/chats?limit=10&...');
});

for (const changedPath of [true,false]) {
  test(`saving ${changedPath ? 'a changed' : 'the same'} trial links path ${changedPath ? 'invalidates' : 'preserves'} the loaded catalog`, async () => {
    const h=prepareTrialsHarness();
    const original='C:\\Trials\\original.txt';
    h.ui.state.data.platforms.onlyfans.settings.trial_links_file=original;
    h.server.platforms.onlyfans.settings.trial_links_file=original;
    await h.ui.loadTrials();
    const previousCatalog=h.ui.state.trials.catalog;
    h.context.location.hash='#settings';
    h.ui.navigate();
    h.settingFields.push('#setting-trial_links_file');
    const input=h.element('#setting-trial_links_file');
    Object.assign(input,{name:'trial_links_file',type:'text',value:changedPath ? 'C:\\Trials\\replacement.txt' : original});
    h.element('#settings-form').dispatch('input',{target:input});
    await h.element('#settings-form').dispatch('submit');
    assert.equal(h.server.platforms.onlyfans.settings.trial_links_file,input.value);
    if(changedPath) {
      assert.equal(h.ui.state.trials.catalog,null);
      assert.equal(h.ui.state.trials.started,false);
      h.trialsCatalog=trialCatalog([trialGroup({name:'Replacement file creator'})]);
    } else {
      assert.equal(h.ui.state.trials.catalog,previousCatalog);
      assert.equal(h.ui.state.trials.started,true);
    }
    h.context.location.hash='#trials';
    h.ui.navigate();
    await h.flush();
    const calls=h.requests.filter(request=>request.url.startsWith('/api/trials/catalog?'));
    assert.equal(calls.length,changedPath ? 2 : 1);
    assert.equal(h.ui.state.trials.catalog.groups[0].name,changedPath ? 'Replacement file creator' : 'Example Creator');
    assert.equal(h.trialCalls('check').length,0);
    assert.equal(h.trialCalls('claim').length,0);
  });
}

for (const health of ['missing','expired','verification_required']) {
  test(`a ${health} session cancels trial confirmation and blocks a stale claim action`, async () => {
    const h=prepareTrialsHarness();
    await h.ui.loadTrials();
    await h.ui.checkTrial(TRIAL_CODE_ONE);
    assert.equal(h.element('#trial-confirm-dialog').open,true);
    h.ui.state.data.platforms.onlyfans.auth={configured:health!=='missing',status:health};
    // Exercise the action guard before rendering can remove the old dialog.
    await h.ui.claimTrial();
    assert.equal(h.trialCalls('claim').length,0);
    h.ui.renderTrials();
    assert.equal(h.ui.state.trials.pending,null);
    assert.equal(h.element('#trial-confirm-dialog').open,false);
    assert.equal(h.element('#trial-confirm-accept').disabled,true);
    await h.ui.checkTrial(TRIAL_CODE_TWO);
    assert.equal(h.trialCalls('check').length,1);
  });
}

for (const platform of ['onlyfans','patreon']) {
  test(`Switch account requests a clean ${platform} login without removing the saved session`, async () => {
    const h=createHarness();
    h.server.browsers={autoLoginAvailable:true,available:[{id:'chrome',name:'Google Chrome'}]};
    h.server.platforms[platform].auth={configured:true,status:'valid'};
    await h.ui.refreshState();
    h.ui.switchPlatform(platform);
    h.element('#browser-select').value='chrome';
    h.setRoute((url,options,fallback)=>{
      if(url==='/api/auth/auto') {
        const body=JSON.parse(options.body);
        h.server.jobs.active={id:'switch-account',kind:'auth',status:'running',platform:body.platform,message:'Sign in with a different account.'};
        return h.response({job:structuredClone(h.server.jobs.active)},202);
      }
      return fallback(url,options);
    });
    const button=h.element('#switch-login-account');
    assert.equal(button.disabled,false);
    await button.onclick({currentTarget:button});
    const calls=h.requests.filter(request=>request.url==='/api/auth/auto');
    assert.equal(calls.length,1);
    assert.deepEqual(JSON.parse(calls[0].options.body),{platform,browser:'chrome',switchAccount:true});
    assert.equal(h.requests.some(request=>request.url==='/api/auth/disconnect'),false);
    assert.equal(h.ui.state.data.platforms[platform].auth.configured,true);
    assert.equal(h.ui.state.data.platforms[platform].auth.status,'valid');
    assert.equal(h.element('#start-login').disabled,true);
    assert.equal(h.element('#switch-login-account').disabled,true);
  });
}

test('an in-flight account switch keeps the clicked platform and browser and blocks both duplicate actions', async () => {
  const h=createHarness();
  h.server.browsers={autoLoginAvailable:true,available:[{id:'edge',name:'Microsoft Edge'},{id:'chrome',name:'Google Chrome'}]};
  await h.ui.refreshState();
  h.element('#browser-select').value='edge';
  let finishStart;
  h.setRoute((url,options,fallback)=>url==='/api/auth/auto'
    ? new Promise(resolve=>{finishStart=()=>{h.server.jobs.active={id:'first-account-switch',kind:'auth',status:'running',platform:'onlyfans'};resolve(h.response({job:structuredClone(h.server.jobs.active)},202));};})
    : fallback(url,options));
  const button=h.element('#switch-login-account');
  const first=button.onclick({currentTarget:button});
  await h.flush();
  h.ui.switchPlatform('patreon');
  h.element('#browser-select').value='chrome';
  for(const id of ['#start-login','#switch-login-account']) {
    const duplicate=h.element(id);
    assert.equal(duplicate.disabled,true);
    await duplicate.onclick({currentTarget:duplicate});
  }
  const calls=h.requests.filter(request=>request.url==='/api/auth/auto');
  assert.equal(calls.length,1);
  assert.deepEqual(JSON.parse(calls[0].options.body),{platform:'onlyfans',browser:'edge',switchAccount:true});
  finishStart();
  await first;
  assert.equal(h.ui.state.platform,'patreon');
  assert.equal(h.ui.state.data.jobs.active.platform,'onlyfans');
  assert.match(h.element('#auto-feedback').textContent,/Connecting OnlyFans/);
});

test('both browser login actions reject stale clicks while offline, busy, loading or manual-only', async () => {
  const conditions=[
    h=>{h.ui.state.online=false;},
    h=>{h.ui.state.pending=1;},
    h=>{h.ui.state.data.jobs.active={id:'active',kind:'auth',status:'running',platform:'onlyfans'};},
    h=>{h.ui.state.loading.onlyfans=true;},
    h=>{h.ui.state.loading.patreon=true;},
    h=>{h.ui.state.data.browsers.manualOnly=true;},
    h=>{h.ui.state.data.browsers.autoLoginAvailable=false;},
  ];
  for(const condition of conditions) {
    const h=createHarness();
    h.ui.state.data.browsers={autoLoginAvailable:true,available:[]};
    condition(h);
    h.ui.render();
    for(const id of ['#start-login','#switch-login-account']) {
      const button=h.element(id);
      assert.equal(button.disabled,true);
      button.disabled=false; // Simulate a click queued before the latest state arrived.
      await button.onclick({currentTarget:button});
    }
    assert.equal(h.requests.filter(request=>request.url==='/api/auth/auto').length,0);
  }
});

const ondatoMessage='OnlyFans is waiting for Ondato identity verification. Open OnlyFans to complete verification or check its status, then check your session again.';
function requireOndato(h) {
  h.server.platforms.onlyfans.auth={configured:true,status:'verification_required',errorCode:'verification_required',message:ondatoMessage};
  h.server.platforms.onlyfans.creators={status:'error',creators:[],errorCode:'verification_required',error:ondatoMessage};
}

test('Ondato verification preserves its message throughout discovery, Connections, Trials and download guards without retrying', async () => {
  const h=createHarness();
  h.setRoute((url,options,fallback)=>{
    if(url.startsWith('/api/creators?')) {
      requireOndato(h);
      return h.response(structuredClone(h.server.platforms.onlyfans.creators));
    }
    return fallback(url,options);
  });
  await h.ui.loadCreators(true);
  await h.flush();
  assert.equal(h.ui.state.loading.onlyfans,false);
  assert.equal(h.ui.creatorRequests.onlyfans,undefined);
  assert.equal(h.ui.sessionState('onlyfans'),'verification_required');
  assert.equal(h.ui.state.data.platforms.onlyfans.auth.configured,true);
  assert.equal(h.ui.state.data.platforms.onlyfans.auth.message,ondatoMessage);
  assert.equal(h.ui.state.creators.onlyfans.error,ondatoMessage);
  assert.equal(h.element('#welcome-title').textContent,'Ondato verification required.');
  assert.equal(h.element('#empty-title').textContent,'Ondato verification required');
  assert.match(h.element('#account-strip').innerHTML,/Ondato verification required/);
  for(const id of ['#welcome-description','#empty-description','#connection-session-message']) {
    assert.equal(h.element(id).textContent,ondatoMessage);
  }
  h.ui.state.trials.error='An old Yoti verification message';
  h.ui.renderTrials();
  assert.equal(h.element('#trials-status').textContent,ondatoMessage);
  const button=h.element('#start-download');
  assert.equal(button.disabled,true);
  button.disabled=false;
  await button.onclick({currentTarget:button});
  assert.equal(h.requests.filter(request=>request.url==='/api/jobs').length,0);
  assert.match(h.element('#toast-region').children.at(-1).innerHTML,/Ondato identity verification/);
  assert.doesNotMatch(h.element('#account-strip').innerHTML+h.element('#welcome-title').textContent+h.element('#trials-status').textContent,/Yoti/);
  assert.equal(h.element('#library-verification-link').hidden,false);
  assert.equal(h.element('#connection-verification-actions').hidden,false);
  await h.advance(90000);
  await h.ui.refreshState();
  await h.ui.refreshState();
  assert.equal(h.creatorCalls().length,1);
  assert.equal(h.requests.some(request=>request.url==='/api/auth/disconnect'),false);
});

test('an authoritative Ondato snapshot replaces previously rendered Yoti messages', async () => {
  const h=createHarness();
  requireYoti(h);
  await h.ui.refreshState();
  assert.match(h.element('#account-strip').innerHTML,/Yoti verification required/);
  requireOndato(h);
  await h.ui.refreshState();
  assert.equal(h.ui.state.creators.onlyfans.error,ondatoMessage);
  assert.match(h.element('#account-strip').innerHTML,/Ondato verification required/);
  assert.doesNotMatch(h.element('#account-strip').innerHTML,/Yoti/);
  assert.equal(h.element('#connection-session-message').textContent,ondatoMessage);
  assert.equal(h.creatorCalls().length,0);
});

test('verification copy can come from a current creator error when the auth snapshot omits it', async () => {
  const h=createHarness();
  requireYoti(h);
  await h.ui.refreshState();
  requireOndato(h);
  delete h.server.platforms.onlyfans.auth.message;
  await h.ui.refreshState();
  assert.equal(h.ui.state.creators.onlyfans.error,ondatoMessage);
  assert.equal(h.element('#connection-session-message').textContent,ondatoMessage);
  assert.equal(h.element('#welcome-title').textContent,'Ondato verification required.');
});

test('verification without a named provider uses a generic account label and preserves the server instruction', async () => {
  const h=createHarness();
  const message='OnlyFans requires account verification. Open OnlyFans to complete it, then check again.';
  h.server.platforms.onlyfans.auth={configured:true,status:'verification_required',message};
  h.server.platforms.onlyfans.creators={status:'error',creators:[],errorCode:'verification_required',error:message};
  await h.ui.refreshState();
  assert.equal(h.element('#welcome-title').textContent,'Account verification required.');
  assert.equal(h.element('#connection-session-message').textContent,message);
  assert.match(h.element('#account-strip').innerHTML,/Account verification required/);
  assert.doesNotMatch(h.element('#account-strip').innerHTML,/Yoti|Ondato/);
});

test('saving manual session automatically verifies account and loads subscriptions', async () => {
  const h = createHarness();
  h.server.browsers = {autoLoginAvailable: true, available: [{id: 'chrome', name: 'Google Chrome'}]};
  h.setRoute((url, options, fallback) => {
    if (url === '/api/auth/manual') {
      h.server.platforms.onlyfans.auth.configured = true;
      h.server.platforms.onlyfans.auth.status = 'valid';
      return h.response({status: 'ok'});
    }
    if (url.startsWith('/api/creators?')) {
      return h.response({
        status: 'ready',
        creators: [
          {id: 'c1', name: 'Creator One', username: 'c1'},
          {id: 'c2', name: 'Creator Two', username: 'c2'},
        ],
      });
    }
    return fallback(url, options);
  });
  h.element('#auth-raw').value = 'cookie: test_cookie; user-id: 12345';
  await h.element('#manual-panel').dispatch('submit');
  await h.flush();
  assert.equal(h.ui.state.creators.onlyfans.status, 'ready');
  assert.equal(h.ui.state.creators.onlyfans.creators.length, 2);
  assert.match(h.element('#manual-feedback').textContent, /Account verified\. 2 creators loaded\./);
  assert.equal(h.element('#auth-raw').value, '');
  assert.ok(h.creatorCalls().some(req => req.url.includes('platform=onlyfans') && req.url.includes('refresh=1')));
});

test('completed browser login automatically verifies account and loads subscriptions', async () => {
  const h = createHarness();
  h.server.browsers.autoLoginAvailable = true;
  h.server.jobs.active = {id: 'login-1', kind: 'auth', status: 'running', platform: 'onlyfans'};
  await h.ui.refreshState();

  h.setRoute((url, options, fallback) => {
    if (url.startsWith('/api/creators?')) {
      return h.response({
        status: 'ready',
        creators: [
          {id: 'c1', name: 'Creator One', username: 'c1'},
        ],
      });
    }
    return fallback(url, options);
  });

  h.server.platforms.onlyfans.auth.configured = true;
  h.server.platforms.onlyfans.auth.status = 'valid';
  h.server.jobs.history = [{id: 'login-1', kind: 'auth', status: 'completed', platform: 'onlyfans'}];
  h.server.jobs.active = null;

  await h.ui.refreshState();
  await h.flush();

  assert.equal(h.ui.state.creators.onlyfans.status, 'ready');
  assert.equal(h.ui.state.creators.onlyfans.creators.length, 1);
  assert.match(h.element('#auto-feedback').textContent, /Account verified\. 1 creator loaded\./);
  assert.ok(h.creatorCalls().some(req => req.url.includes('platform=onlyfans') && req.url.includes('refresh=1')));
});

function freshToolLaunch(items, hash = '') {
  const h = createHarness({storage: new Map()});
  h.ui.state.data = null;
  h.server.tools = {items};
  h.server.platforms.onlyfans.auth = {configured:false, status:'missing'};
  h.context.location.hash = hash;
  h.ui.navigate();
  return h;
}

test('a fresh installation opens Tools once, without starting an installation', async () => {
  const h = freshToolLaunch(['ffmpeg','mp4decrypt','N_m3u8DL-RE'].map(id =>
    ({id, name:id, state:'missing', installable:true})));
  await h.ui.refreshState();
  assert.equal(h.context.location.hash, '#tools');
  h.ui.navigate();
  assert.equal(h.ui.state.page, 'tools');
  assert.match(h.element('#tools-overview').innerHTML, /0 of 3 tools are ready/);
  assert.match(h.element('#tools-overview').innerHTML, /Install missing tools/);
  h.context.location.hash = '#library';
  h.ui.navigate();
  await h.ui.refreshState();
  assert.equal(h.context.location.hash, '#library');
  assert.ok(h.requests.every(r => r.url === '/api/state'));
});

test('a broken tool opens setup and reports what failed alongside the path', async () => {
  const h = freshToolLaunch([
    {id:'ffmpeg', name:'FFmpeg', state:'broken', installable:true, path:'test/ffmpeg', message:'Version check failed'},
    {id:'other', name:'Other tool', state:'missing', installable:false},
  ]);
  await h.ui.refreshState();
  assert.equal(h.context.location.hash, '#tools');
  const html = h.element('#tools-grid').innerHTML;
  assert.match(html, /Version check failed/);
  assert.match(html, /Repair tool/);
  assert.match(html, /Manual setup/);
  assert.doesNotMatch(html, /data-install-tool="other"/);
});

test('setup respects working tools outside dmr, existing jobs and explicit links', async () => {
  for (const [hash, status, active] of [
    ['', 'ready', false], ['#connections', 'missing', false], ['#library', 'broken', false],
    ['', 'missing', true],
  ]) {
    const h = freshToolLaunch([{id:'ffmpeg', name:'FFmpeg', status, path:'/usr/bin/ffmpeg'}], hash);
    if (active) h.server.jobs.active = {id:'test', kind:'tools', status:'running', logs:[]};
    await h.ui.refreshState();
    assert.equal(h.context.location.hash, hash);
  }
});

test('missing packages do not open a second dialog over first-run media setup', async () => {
  const h = freshToolLaunch([{id:'ffmpeg', name:'FFmpeg', status:'missing', installable:true}]);
  h.server.platforms.onlyfans.auth = {configured:true,status:'unverified'};
  h.server.dependencies.items = [{id:'requests', name:'requests', installed:false}];
  await h.ui.refreshState();
  assert.equal(h.context.location.hash, '#tools');
  assert.equal(h.creatorCalls().length, 0);
  assert.equal(h.element('#dependencies-required-dialog').open, false);
  assert.match(h.element('#dependencies-panel').innerHTML, /Install missing/);
});

test('when server restarts, opening the page automatically checks account validity', async () => {
  const h = createHarness({storage: new Map()});
  h.server.token = 'new-server-token-after-restart';
  h.setRoute((url, options, fallback) => {
    if (url.startsWith('/api/creators?')) {
      return h.response({
        status: 'ready',
        creators: [{id: '1', name: 'Creator 1'}],
      });
    }
    return fallback(url, options);
  });
  await h.ui.refreshState();
  await h.flush();
  assert.equal(h.creatorCalls().length, 1);
  assert.ok(h.creatorCalls()[0].url.includes('platform=onlyfans') && h.creatorCalls()[0].url.includes('refresh=1'));
  assert.equal(h.ui.state.creators.onlyfans.status, 'ready');
  assert.equal(h.storage.get('onlysnap-server-token'), 'new-server-token-after-restart');
});
