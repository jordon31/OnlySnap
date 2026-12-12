'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const extension = path.join(__dirname, '..', 'browser-extension');
if (!fs.existsSync(extension)) {
  test.skip('Optional browser extension is not included in this checkout', () => {});
  return;
}
const core = require(path.join(extension, 'bridge-core.js'));
const manifest = JSON.parse(fs.readFileSync(path.join(extension, 'manifest.json'), 'utf8'));
const ID = 'pgpglopdgbpcnebdoglpbdddknaepiam';
const ORIGIN = 'http://127.0.0.1:8765';
const clone = object => structuredClone(object);

function harness({approved = true, platform = 'onlyfans', restoredSession = {}} = {}) {
  const session = clone(restoredSession), local = {pairings: approved ? {[ORIGIN]: {approved: true, token: 'a'.repeat(64)}} : {}};
  const calls = [], tabs = [], removed = [], notices = [], timers = new Map();
  const event = () => ({listeners: [], addListener(fn) {this.listeners.push(fn);}});
  const storage = data => ({
    async get(key) {return {[key]: data[key] === undefined ? undefined : clone(data[key])};},
    async set(values) {Object.assign(data, clone(values));},
    async remove(key) {delete data[key];},
    async setAccessLevel() {}
  });
  const request = {requestId: 'fictional_request_123456', ticket: 'fictional_ticket_' + 'z'.repeat(32), platform, expiresAt: Date.now() / 1000 + 180};
  const server = {status: 'pending', failFetch: false, captures: []};
  const chrome = {
    storage: {session: storage(session), local: storage(local)},
    runtime: {onMessage: event(), getURL: name => `chrome-extension://${ID}/${name}`},
    tabs: {
      onRemoved: event(), async create(options) {const tab = {id: 101, ...options}; tabs.push(tab); return clone(tab);},
      async update(id, options) {tabs.find(tab => tab.id === id).url = options.url;},
      async remove(id) {removed.push(id);},
      async sendMessage(id, message) {notices.push({id, message});}
    },
    alarms: {onAlarm: event(), async create() {}, async clear() {}},
    webRequest: {onBeforeSendHeaders: event(), onCompleted: event(), onErrorOccurred: event()}
  };
  const context = vm.createContext({chrome, URL, Object, Uint8Array, Date, crypto: crypto.webcrypto, AbortSignal,
    setTimeout(callback) {const id = timers.size + 1; timers.set(id, callback); return id;}, clearTimeout(id) {timers.delete(id);},
    async fetch(url, options) {
      const action = url.split('/').at(-1), body = JSON.parse(options.body);
      calls.push({url, action, body, options});
      if (server.failFetch) throw new Error('offline');
      if (action === 'claim') {
        server.status = 'waiting';
        if (server.loseClaimResponse) {server.loseClaimResponse = false; throw new Error('response lost');}
      }
      if (action === 'complete') {server.status = 'complete'; server.captures.push(body.headers);}
      if (action === 'fail') server.status = 'error';
      return {ok: true, async json() {return {...request, status: server.status, message: 'Safe status'};}};
    },
    importScripts(file) {vm.runInContext(fs.readFileSync(path.join(extension, file), 'utf8'), context);}
  });
  vm.runInContext(fs.readFileSync(path.join(extension, 'background.js'), 'utf8'), context);
  const flush = () => vm.runInContext('queue', context);
  const sender = {url: `${ORIGIN}/#connections`, frameId: 0, tab: {id: 12, windowId: 7, incognito: false}};
  async function message(data, from = sender) {return new Promise(resolve => chrome.runtime.onMessage.listeners[0](data, from, resolve));}
  async function start() {await flush(); return message({type: 'connect', ...request});}
  async function emit(type, data) {chrome.webRequest[type].listeners[0](data); await flush();}
  async function poll() {await vm.runInContext('serial(poll)', context);}
  return {chrome, session, local, request, server, calls, tabs, removed, notices, sender, flush, message, start, emit, poll};
}

const onlyfansHeaders = [
  {name: 'Cookie', value: 'sess=fictional-session; auth_id=123'},
  {name: 'User-Agent', value: 'fictional-agent'},
  {name: 'User-Id', value: '123'}, {name: 'X-Bc', value: 'fictional-signature'},
  {name: 'Authorization', value: 'not-copied'},
];
const requestDetails = {tabId: 101, requestId: 'network-1', url: 'https://onlyfans.com/api2/v2/users/me', requestHeaders: onlyfansHeaders};

test('manifest ID is stable and permissions exclude tabs history cookie databases and wildcard sites', () => {
  const key = Buffer.from(manifest.key, 'base64');
  const id = [...crypto.createHash('sha256').update(key).digest().subarray(0, 16)].map(byte => String.fromCharCode(97 + (byte >> 4), 97 + (byte & 15))).join('');
  assert.equal(id, ID);
  assert.deepEqual(manifest.permissions, ['storage', 'webRequest', 'alarms']);
  assert.ok(manifest.host_permissions.every(value => !value.includes('*://') && !value.includes('<all_urls>')));
  assert.equal(manifest.content_scripts[0].all_frames, false);
});

test('origin and platform URL validation reject remote and suffix-confusion hosts', () => {
  for (const url of ['https://127.0.0.1/', 'http://127.0.0.1.evil/', 'http://user@localhost/', 'file:///tmp']) assert.equal(core.localOrigin(url), null);
  for (const url of ['https://onlyfans.com.evil/api2/users/me', 'http://onlyfans.com/api2/users/me', 'https://onlyfans.com/profile']) assert.equal(core.platformRequest('onlyfans', url), false);
});

test('requires complete matching headers from one request', () => {
  assert.ok(core.sessionHeaders('onlyfans', onlyfansHeaders));
  assert.equal(core.sessionHeaders('onlyfans', onlyfansHeaders.filter(header => header.name !== 'X-Bc')), null);
  assert.equal(core.sessionHeaders('onlyfans', onlyfansHeaders.map(header => header.name === 'User-Id' ? {...header, value: '456'} : header)), null);
  assert.equal(core.sessionHeaders('onlyfans', onlyfansHeaders.map(header => header.name === 'User-Id' ? {...header, value: '0'} : header)), null);
});

test('opens only a new tab in the dashboard window and records it before navigating', async () => {
  const h = harness();
  assert.equal((await h.start()).status, 'waiting');
  assert.equal(h.tabs.length, 1);
  assert.equal(h.tabs[0].windowId, 7);
  assert.equal(h.tabs[0].openerTabId, 12);
  assert.equal(h.tabs[0].url, 'https://onlyfans.com/');
  assert.equal(h.session.active.createdTabId, 101);
  assert.deepEqual(h.removed, []);
});

test('successful owned-tab API capture closes only the created tab and sends secrets directly to app', async () => {
  const h = harness(); await h.start();
  await h.emit('onBeforeSendHeaders', requestDetails);
  assert.equal(h.server.captures.length, 0);
  await h.emit('onCompleted', {...requestDetails, statusCode: 200});
  assert.equal(h.server.captures.length, 1);
  assert.equal(h.server.captures[0].cookie, 'sess=fictional-session; auth_id=123');
  assert.equal(h.server.captures[0].authorization, undefined);
  assert.deepEqual(h.removed, [101]);
  assert.equal(h.session.active, undefined);
  assert.ok(!JSON.stringify(h.notices).includes('fictional-session'));
  assert.ok(!JSON.stringify(h.notices).includes('pairing'));
  assert.ok(h.calls.every(call => call.url.startsWith(ORIGIN + '/api/browser-bridge/')));
});

test('ignores requests from pre-existing tabs and wrong platform', async () => {
  const h = harness(); await h.start();
  await h.emit('onBeforeSendHeaders', {...requestDetails, tabId: 88});
  await h.emit('onCompleted', {...requestDetails, tabId: 88, statusCode: 200});
  await h.emit('onBeforeSendHeaders', {...requestDetails, url: 'https://www.patreon.com/api/user'});
  assert.equal(h.server.captures.length, 0);
  assert.deepEqual(h.session.active.requests, {});
  assert.deepEqual(h.removed, []);
});

test('expired or incomplete requests do not save or close; later complete login succeeds', async () => {
  const h = harness(); await h.start();
  await h.emit('onBeforeSendHeaders', requestDetails);
  await h.emit('onCompleted', {...requestDetails, statusCode: 401});
  assert.equal(h.server.captures.length, 0);
  assert.deepEqual(h.removed, []);
  await h.emit('onBeforeSendHeaders', {...requestDetails, requestHeaders: onlyfansHeaders.slice(0, 2)});
  await h.emit('onCompleted', {...requestDetails, statusCode: 200});
  assert.equal(h.server.captures.length, 0);
  await h.emit('onBeforeSendHeaders', requestDetails);
  await h.emit('onCompleted', {...requestDetails, statusCode: 200});
  assert.equal(h.server.captures.length, 1);
});

test('unapproved endpoint asks on an extension page before observing credentials', async () => {
  const h = harness({approved: false}); await h.start();
  assert.equal(h.tabs[0].url, `chrome-extension://${ID}/approve.html`);
  await h.emit('onBeforeSendHeaders', requestDetails);
  assert.deepEqual(h.session.active.requests, {});
  const forged = await h.message({type: 'permission-accept'}, h.sender);
  assert.equal(forged.status, 'error');
  const approvalSender = {url: `chrome-extension://${ID}/approve.html`, frameId: 0, tab: {id: 101}};
  await h.message({type: 'permission-accept'}, approvalSender);
  assert.equal(h.local.pairings[ORIGIN].approved, true);
  assert.equal(h.tabs[0].url, 'https://onlyfans.com/');
});

test('cancellation received from app closes owned tab and discards pending headers', async () => {
  const h = harness(); await h.start();
  await h.emit('onBeforeSendHeaders', requestDetails);
  h.server.status = 'cancelled'; await h.poll();
  assert.deepEqual(h.removed, [101]);
  assert.equal(h.session.active, undefined);
  assert.equal(h.server.captures.length, 0);
});

test('closing unrelated tabs has no effect; closing sign-in cancels capture', async () => {
  const h = harness(); await h.start();
  h.chrome.tabs.onRemoved.listeners[0](88); await h.flush();
  assert.ok(h.session.active);
  h.chrome.tabs.onRemoved.listeners[0](101); await h.flush();
  assert.equal(h.session.active, undefined);
  assert.equal(h.calls.at(-1).body.errorCode, 'tab_closed');
});

test('timeout and unreachable app stop instead of polling forever', async () => {
  const h = harness(); await h.start(); h.session.active.expiresAt = 1; await h.poll();
  assert.equal(h.session.active, undefined);
  assert.equal(h.calls.at(-1).body.errorCode, 'timeout');
  const offline = harness(); await offline.start(); offline.server.failFetch = true;
  await offline.poll(); await offline.poll(); await offline.poll();
  assert.equal(offline.session.active, undefined);
  assert.deepEqual(offline.removed, [101]);
});

test('remote pages, child frames, incognito and concurrent starts are rejected', async () => {
  const h = harness(); await h.flush();
  for (const sender of [{...h.sender, url: 'https://evil.test/'}, {...h.sender, frameId: 1}, {...h.sender, tab: {...h.sender.tab, incognito: true}}]) {
    assert.equal((await h.message({type: 'connect', ...h.request}, sender)).status, 'error');
  }
  assert.equal(h.tabs.length, 0);
  await h.start();
  assert.equal((await h.start()).status, 'error');
  assert.equal(h.tabs.length, 1);
});

test('Patreon captures session_id and user-agent from successful API traffic', async () => {
  const h = harness({platform: 'patreon'}); await h.start();
  assert.equal(h.tabs[0].url, 'https://www.patreon.com/home');
  const details = {...requestDetails, url: 'https://www.patreon.com/api/current_user', requestHeaders: [
    {name: 'Cookie', value: 'session_id=fictional-patreon'}, {name: 'User-Agent', value: 'test-agent'}
  ]};
  await h.emit('onBeforeSendHeaders', details);
  await h.emit('onCompleted', {...details, statusCode: 200});
  assert.equal(h.server.captures[0].cookie, 'session_id=fictional-patreon');
  assert.deepEqual(h.removed, [101]);
});

test('content bridge consumes one trusted Connect activation and rejects synthetic or repeated starts', async () => {
  const handlers = {}, documentHandlers = {}, sent = [], emitted = [];
  const window = {addEventListener(name, callback) {handlers[name] = callback;}, dispatchEvent(event) {emitted.push(event);}};
  window.top = window;
  const context = vm.createContext({window, Date,
    document: {addEventListener(name, callback) {documentHandlers[name] = callback;}},
    CustomEvent: class {constructor(type, options) {this.type = type; this.detail = options.detail;}},
    chrome: {runtime: {onMessage: {addListener() {}}, async sendMessage(value) {sent.push(value); return {status: 'waiting'};}}}
  });
  vm.runInContext(fs.readFileSync(path.join(extension, 'content.js'), 'utf8'), context);
  const click = trusted => documentHandlers.click({isTrusted: trusted, target: {closest: () => ({disabled: false})}});
  const connect = () => handlers['onlysnap:connect']({detail: {requestId: 'fictional'}});
  await connect(); assert.equal(sent.length, 0);
  click(false); await connect(); assert.equal(sent.length, 0);
  click(true); await connect(); assert.equal(sent.length, 1);
  await connect(); assert.equal(sent.length, 1);
  assert.equal(emitted.at(-1).detail.status, 'error');
});

test('a lost claim response releases the server attempt and does not open a tab', async () => {
  const h = harness(); h.server.loseClaimResponse = true;
  assert.equal((await h.start()).status, 'error');
  assert.equal(h.server.status, 'error');
  assert.equal(h.calls.at(-1).action, 'fail');
  assert.equal(h.session.active, undefined);
  assert.equal(h.tabs.length, 0);
});

test('worker restart restores owned-tab capture from session storage without creating another tab', async () => {
  const first = harness(); await first.start();
  await first.emit('onBeforeSendHeaders', requestDetails);
  const resumed = harness({restoredSession: first.session}); await resumed.flush();
  await resumed.emit('onCompleted', {...requestDetails, statusCode: 200});
  assert.equal(resumed.server.captures.length, 1);
  assert.equal(resumed.tabs.length, 0);
  assert.deepEqual(resumed.removed, [101]);
  assert.equal(resumed.session.active, undefined);
});
