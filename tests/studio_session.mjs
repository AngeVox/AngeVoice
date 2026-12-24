// Exercise the shipped entry point with the template's IDs; only browser I/O is faked.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { setImmediate as settle } from 'node:timers/promises';

class Element extends EventTarget {
  value = ''; dataset = {}; style = {}; children = []; className = '';
  classList = { add() {}, remove() {}, toggle() {} };
  get options() { return this.children; }
  get childElementCount() { return this.children.length; }
  set innerHTML(html) { assert.equal(html, ''); this.replaceChildren(); }
  replaceChildren(...nodes) { this.children = nodes; }
  append(...nodes) { this.children.push(...nodes); }
  appendChild(node) { this.append(node); return node; }
  setAttribute(name, value) { this[name] = value; }
  removeAttribute(name) { delete this[name]; }
  pause() {} load() {} reset() {} close() {}
  focus() { document.activeElement = this; }
  querySelectorAll() { return []; }
  querySelector(selector) {
    if (selector === 'b' || selector === '.counter') return new Element();
    return this.children.find(node => node.className.split(' ').includes(selector.slice(1)))
      ?? this.children.map(node => node.querySelector(selector)).find(Boolean);
  }
}

const html = readFileSync(new URL('../src/kokoro_tts/templates/index.html', import.meta.url), 'utf8');
const ids = new Map([...html.matchAll(/\bid="([^"]+)"/g)].map(([, id]) => [id, new Element()]));
const el = id => ids.get(id);
const healthLabel = new Element();
el('health-pill').querySelector = () => healthLabel;
const storage = new Map([['angevoice.locale.v1', 'zh-CN']]);
const scenario = process.argv[2];
const restored = '文'.repeat(999) + '𠀀尾';
const protectedCatalog = scenario === 'protected-catalog';
const models = Array.from({length: 6}, (_, i) => ({
  id: 'fixture-' + i, available: i !== 1, loaded: true, modes: ['preset_voice'], voices: ['zf_test'],
}));
if (scenario === 'profiles') {
  Object.assign(models[2], {
    id: 'zipvoice', modes: ['voice_clone', 'saved_voice_profile'], voices: [],
    supports_saved_voice_profiles: true, requires_prompt_audio: true, requires_prompt_text: true,
    reference_max_seconds: 7,
  });
  Object.assign(models[3], models[2], {id: 'cosyvoice3'});
  models[4].speed_supported = false;
  Object.assign(models[5], {
    id: 'ming-omni', modes: ['voice_clone', 'background_mix', 'voice_design'],
    reference_max_seconds: 8, parameter_schema: [
      {key: 'omni_mode', choices: ['speech', 'speech_sound']}, {key: 'omni_background'},
    ],
  });
  const tasks = ['read', 'clone'].map(value => Object.assign(new Element(), {
    value, name: 'ming-task', parentElement: new Element(), checked: value === 'clone',
  }));
  el('ming-omni-controls').querySelectorAll = () => tasks;
  const summary = new Element();
  el('ming-scene').querySelector = () => summary;
  el('ming-background-type').value = 'none';
}
if (scenario === 'providers') {
  Object.assign(models[0], {provider: 'cuda', actual_provider: 'cpu', fallback: true});
}
if (scenario === 'model') {
  Object.assign(models.at(-1), {id: 'moss', voices: ['Junhao', 'Yunfei'], modes: ['preset_voice', 'voice_clone']});
}
if (scenario === 'logout') models[0].modes.push('voice_clone');
if (scenario === 'shared-limit') {
  for (const i of [0, 2]) models[i].modes.push('voice_clone');
  models[3].supports_saved_voice_profiles = true;
  models[0].reference_max_seconds = 15;
  models[2].reference_max_seconds = 8;
}
el('angevoice-bootstrap').textContent = JSON.stringify({
  models: protectedCatalog ? [] : models,
  currentModel: models[0].id, voices: protectedCatalog ? [] : models[0].voices, defaultVoice: 'zf_test',
  maxTextLength: 1000, streamEnabled: true, authRequired: true, hasCookieSession: !protectedCatalog,
});
let sharedListing = 'normal', peerFailed = false;
let counters = {requests_total: 24, active_requests: 2, cache_items: 4};
let poll, logoutStatus, profile, loginStatus = 200, modelStatus = 200, statsStatus = 200;
const writes = [];
const requests = [], sent = {};
Object.assign(globalThis, {
  document: Object.assign(new Element(), {
    documentElement: new Element(), getElementById: el, createElement: () => new Element(),
  }),
  window: globalThis, location: new URL('http://studio.invalid/'),
  addEventListener() {}, setTimeout() {}, setInterval(fn) { poll = fn; },
  localStorage: { getItem: key => storage.get(key), setItem: (k,v) => storage.set(k,v), removeItem: k => storage.delete(k) },
  sessionStorage: { getItem(key) {
    if (scenario === 'model' && key === 'angevoice.composeDraft.v1') return restored;
  }, setItem() {}, removeItem() {} },
  Option: class extends Element { constructor(text, value) { super(); this.textContent = text; this.value = value; } },
  async fetch(url, options) {
    requests.push(url);
    if (url === '/health') {
      if (protectedCatalog) return Response.json({status: 'ok', auth_required: true, catalog_protected: true});
      const summary = scenario === 'providers'
        ? models.map(model => ({...model, actual_provider: null, fallback: false})) : models;
      return Response.json({status: 'ok', models: summary, current_model: models[0].id});
    }
    if (url === '/stats' && scenario === 'providers') return Response.json(counters, {status: statsStatus});
    if (url === '/stats' && protectedCatalog) return Response.json({}, {status: statsStatus});
    if (url === '/v1/models' && (scenario === 'providers' || protectedCatalog)) {
      return Response.json({models, current_model: models[0].id}, {status: modelStatus});
    }
    if (url === '/v1/auth/session' && options.method === 'POST') {
      return Response.json({}, { status: loginStatus });
    }
    if (url === '/v1/auth/session' && options.method === 'DELETE') {
      if (!logoutStatus) throw new Error('offline');
      return Response.json({code: 'browser_origin_forbidden'}, {status: logoutStatus});
    }
    if (url === '/api/tts') {
      sent.http = options.body.get('model');
      if (scenario === 'model') sent.upload = options.body.has('prompt_audio');
      if (scenario === 'profiles') {
        sent.reference = options.body.has('prompt_audio') || options.body.has('prompt_text');
      }
      return Response.json({}, {status: 503}); // do not play audio
    }
    if (scenario === 'profiles') {
      if (url === '/v1/reference-audio/zipvoice/recommended-prompts') return Response.json({items: ['Hello.']});
      if (url === '/v1/voice-profiles?engine=zipvoice') return Response.json({profiles: profile ? [profile] : []});
      if (url.startsWith('/v1/voice-profiles/') && options.method) {
        const {method, credentials, body} = options;
        writes.push([method, url, credentials, body]);
        if (method === 'DELETE') return Response.json({deleted: true});
        if (method === 'POST') profile = {
          voice_id: body.get('voice_id'), name: body.get('name') ?? profile?.name, edit_version: 'v' + writes.length,
        };
        if (method === 'PATCH') profile.name = JSON.parse(body).name;
        return Response.json({profile});
      }
    }
    if (scenario === 'shared-limit' && peerFailed && url.endsWith('?engine=' + models[3].id)) return Response.json({}, {status: 503});
    if (scenario === 'shared-limit' && url === '/v1/voice-profiles?engine=shared') {
      if (sharedListing === 'failed') return Response.json({}, {status: 503});
      if (sharedListing === 'empty') return Response.json({profiles: []});
      return Response.json({profiles: [
        {voice_id: 'long', name: 'Alex', duration_seconds: 9},
        {voice_id: 'second', name: 'Alex', duration_seconds: 9},
        {voice_id: 'unique', name: 'Jo', duration_seconds: 4},
      ]});
    }
    return Response.json({profiles: []});
  },
  WebSocket: class {
    constructor() { queueMicrotask(() => this.onopen()); }
    send(body) {
      const data = JSON.parse(body);
      sent.ws = data.model;
      if (scenario === 'model') sent.streamingVoice = data.voice;
    }
  },
});

if (scenario === 'blocked') {
  Object.defineProperty(globalThis, 'localStorage', {
    get() { throw new DOMException('Storage disabled', 'SecurityError'); },
  });
} else if (scenario === 'quota') {
  localStorage.setItem = () => { throw new DOMException('Storage full', 'QuotaExceededError'); };
}

if (scenario === 'profiles') {
  globalThis.isSecureContext = true;
  globalThis.AudioContext = class {};
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true, value: { mediaDevices: { getUserMedia: () => new Promise(() => {}) } },
  });
}

const {applyLocale, translate: t} = await import('../src/kokoro_tts/static/common/i18n.js');
await import('../src/kokoro_tts/static/app.js');
await settle();
const text = el('text'), model = el('model-select');
function submitAccess() {
  const event = new Event('submit', {cancelable: true});
  el('settings-form').dispatchEvent(event);
  assert(event.defaultPrevented);
}
if (scenario === 'profiles') {
  const click = async id => { el(id).dispatchEvent(new Event('click')); await settle(); };
  function changeInForm(target) {
    const event = new Event('change');
    Object.defineProperty(event, 'target', {value: target});
    el('tts-form').dispatchEvent(event);
  }
  const name = el('zipvoice-profile-name'), remove = el('zipvoice-delete-profile');
  assert.equal(el('model-guide').textContent, t('guide.preset'));
  const voices = models[0].voices;
  models[0].voices = [];
  await poll();
  assert.equal(el('voice-field').hidden, true);
  assert.equal(el('voice-panel').hidden, true);
  assert.equal(el('model-guide').textContent, t('guide.preset_empty'));
  models[0].voices = voices;
  await poll();
  assert.equal(el('voice-field').hidden, false);
  assert.equal(el('voice-panel').hidden, false);
  assert.equal(el('voice').value, voices[0]);
  model.value = 'ming-omni';
  model.dispatchEvent(new Event('change'));
  await settle();
  await click('record-reference-btn');
  assert.equal(el('stop-record-reference-btn').disabled, false);
  el('ming-background-type').value = 'sound';
  changeInForm(el('ming-background-type'));
  assert.equal(el('ming-background-field').hidden, false);
  assert.equal(el('stop-record-reference-btn').disabled, false);
  const [read, clone] = el('ming-omni-controls').querySelectorAll('input');
  clone.checked = false;
  read.checked = true;
  changeInForm(read);
  assert.equal(el('stop-record-reference-btn').disabled, true);
  model.value = models[2].id;
  model.dispatchEvent(new Event('change'));
  await settle();
  assert.equal(el('model-guide').textContent, t('guide.long_form', {limit: 7}));
  await click('zipvoice-recommend-btn');
  el('zipvoice-recommended-prompts').children[0].dispatchEvent(new Event('click'));
  assert.equal(el('prompt-text').value, 'Hello.');
  model.value = 'cosyvoice3';
  model.dispatchEvent(new Event('change'));
  await settle();
  el('speed').value = '1.3';
  model.value = models[4].id;
  model.dispatchEvent(new Event('change'));
  assert.equal(el('speed').disabled, true);
  assert.equal(el('speed-value').textContent, '1.0');
  model.value = 'cosyvoice3';
  model.dispatchEvent(new Event('change'));
  await settle();
  assert.equal(el('speed').value, '1.3');
  model.value = 'zipvoice';
  model.dispatchEvent(new Event('change'));
  await settle();
  el('prompt-text').value = '';
  await click('zipvoice-recommend-btn');
  el('zipvoice-recommended-prompts').children[0].dispatchEvent(new Event('click'));
  assert.equal(el('prompt-text').value, 'Hello.');
  el('prompt-audio').files = [Object.assign(new Blob(['audio']), {name: 'ref.wav'})];
  el('prompt-audio').dispatchEvent(new Event('change'));
  model.value = models[0].id;
  model.dispatchEvent(new Event('change'));
  await settle();
  assert.equal(el('clear-prompt-audio').disabled, false);
  el('stream-toggle').checked = false;
  el('tts-form').dispatchEvent(new Event('submit'));
  await settle();
  assert.deepEqual(sent, {http: models[0].id, reference: false});
  delete sent.http;
  delete sent.reference;
  model.value = 'zipvoice';
  model.dispatchEvent(new Event('change'));
  await settle();
  el('zipvoice-profile-id').value = 'demo';
  name.value = 'Original';
  await click('record-reference-btn');
  el('tts-form').dispatchEvent(new Event('submit'));
  await click('preview-btn');
  await click('zipvoice-save-profile');
  assert.deepEqual(sent, {});
  assert.equal(writes.length, 0);
  assert.equal(el('progress-track').textContent, t('studio.record.finish_first'));
  await click('stop-record-reference-btn');
  await click('zipvoice-save-profile');
  assert.equal(writes[0][3].get('reference_audio').name, 'ref.wav');
  assert.equal(writes[0][3].get('prompt_text'), 'Hello.');
  assert.equal(el('voice').value, 'demo');
  assert.equal(name.value, 'Original');
  const id = el('zipvoice-profile-id');
  assert.equal(id.value, '');
  assert(!writes[0][3].has('replace_version'));
  assert.equal(el('reference-inputs').hidden, true);
  assert.equal(el('zipvoice-save-profile').disabled, true);
  id.value = 'wrong-new';
  await click('zipvoice-save-profile'); // Guard even if a stale event reaches the disabled button.
  assert.equal(writes.length, 1);
  name.value = 'Another';
  await click('zipvoice-save-profile'); // Changing just the name must not overwrite the last voice.
  id.value = 'demo';
  id.dispatchEvent(new Event('input'));
  assert.equal(el('zipvoice-replace-profile').hidden, false);
  assert.equal(el('zipvoice-replace-profile').disabled, true);
  await click('zipvoice-save-profile'); // Even a retyped ID is not consent.
  let confirmCount = 0;
  globalThis.confirm = message => { assert.match(message, /demo/); return ++confirmCount === 2; };
  await click('zipvoice-replace-profile');
  assert.equal(confirmCount, 0); // No replacement from a hidden draft.
  el('zipvoice-profile-select').value = '';
  el('zipvoice-profile-select').dispatchEvent(new Event('change'));
  await click('zipvoice-replace-profile');
  assert.equal(confirmCount, 1);
  assert.equal(writes.length, 1);
  assert.equal(id.value, 'demo');
  await click('zipvoice-replace-profile');
  assert.equal(writes[1][3].get('replace_version'), 'v1');
  assert.equal(id.value, '');
  assert.equal(el('zipvoice-replace-profile').hidden, true);
  await click('zipvoice-delete-profile');
  assert.equal(remove.dataset.confirming, 'demo');
  assert.equal(writes.length, 2);
  name.value = 'Updated';
  await click('zipvoice-update-profile');
  assert.equal(el('zipvoice-profile-select').options[1].textContent, 'Updated');
  assert.equal(remove.dataset.confirming, '');

  logoutStatus = 200;
  await click('clear-token-btn');
  let prompts = 0;
  el('settings-dialog').showModal = () => prompts++;
  el('zipvoice-profile-select').value = '';
  el('zipvoice-profile-select').dispatchEvent(new Event('change'));
  await click('zipvoice-save-profile');
  assert.equal(prompts, 1);
  el('zipvoice-profile-select').value = 'demo';
  el('zipvoice-profile-select').dispatchEvent(new Event('change'));
  const promptsBeforeDelete = prompts;
  await click('zipvoice-delete-profile');
  assert.equal(prompts, promptsBeforeDelete + 1);
  assert.equal(writes.length, 3);
  assert.equal(remove.dataset.confirming, '');
  el('api-token').value = 'test-session';
  submitAccess();
  await settle();
  await click('zipvoice-delete-profile');
  assert.equal(writes.length, 3);
  await click('zipvoice-delete-profile');
  assert.equal(el('voice').value, '');
  assert.deepEqual(writes.map(entry => entry.slice(0, 3)), [
    ['POST', '/v1/voice-profiles/zipvoice', 'same-origin'],
    ['POST', '/v1/voice-profiles/zipvoice', 'same-origin'],
    ['PATCH', '/v1/voice-profiles/zipvoice/demo', 'same-origin'],
    ['DELETE', '/v1/voice-profiles/zipvoice/demo', 'same-origin'],
  ]);
} else if (scenario === 'providers') {
  assert.equal(el('metric-requests').textContent, '24');
  statsStatus = 503;
  await poll();
  assert.equal(el('metric-requests').textContent, '24');
  assert.equal(el('metric-active').textContent, '2');
  assert.equal(el('metric-cache').textContent, '4');
  statsStatus = 200;
  counters = {requests_total: 0, active_requests: 0, cache_items: 0};
  await poll();
  assert.equal(el('metric-requests').textContent, '0');
  assert.equal(el('metric-active').textContent, '0');
  assert.equal(el('metric-cache').textContent, '0');

  const device = el('model-status');
  assert.equal(device.textContent, t('studio.model.fallback', {provider: 'CPU'}));
  modelStatus = 503;
  await poll();
  assert.equal(device.textContent, t('studio.model.loaded'));
  modelStatus = 200;
  Object.assign(models[0], {actual_provider: 'cuda', fallback: false});
  await poll();
  assert.equal(device.textContent, 'CUDA');
  for (const entry of models) entry.loaded = false;
  requests.length = 0;
  await poll();
  assert(!requests.includes('/v1/models'));
  assert.equal(device.textContent, t('studio.model.not_loaded'));
} else if (protectedCatalog) {
  assert.deepEqual(requests, ['/health']);
  assert.equal(healthLabel.textContent, t('studio.health.key_required'));

  async function signIn() {
    requests.length = 0;
    el('api-token').value = 'fixture';
    submitAccess();
    await settle();
    assert.deepEqual(requests, ['/v1/auth/session', '/health', '/v1/models', '/stats', '/requests']);
    assert.equal(model.value, models[0].id);
  }

  await signIn();
  // The server rotates the key while this Studio tab still remembers its cookie.
  statsStatus = 401;
  requests.length = 0;
  await poll();
  assert.deepEqual(requests, ['/health', '/v1/models', '/stats']);
  assert.equal(el('progress-track').textContent, t('studio.error.api_key_rotated'));
  assert.equal(el('access-btn').hidden, false);

  for (let cycle = 0; cycle < 2; cycle += 1) {
    requests.length = 0;
    await poll();
    assert.deepEqual(requests, ['/health']);
  }
  statsStatus = 200;
  await signIn();
} else if (scenario === 'logout') {
  el('shared-open').dispatchEvent(new Event('click'));
  await settle();
  assert.equal(el('shared-list').hidden, false);
  for (const [status, key] of [
    [0, 'studio.error.session_remove_failed'],
    [403, 'studio.error.browser_origin_forbidden'],
    [200, 'studio.session.removed'],
  ]) {
    logoutStatus = status;
    requests.length = 0;
    el('clear-token-btn').dispatchEvent(new Event('click'));
    await settle();
    assert.equal(el('progress-track').textContent, t(key));
    assert.equal(el('access-btn').hidden, status !== 200);
    assert.equal(el('shared-list').hidden, status === 200);
    assert.deepEqual(requests, status === 200 ? ['/v1/auth/session', '/health'] : ['/v1/auth/session']);
  }
  // Enter and a Save click must target the same native form action, not Close.
  const form = html.match(/<form\b[^>]*id="settings-form"[^>]*>[\s\S]*?<\/form>/)[0];
  const submits = form.match(/<button\b(?![^>]*type="button")[^>]*>/g);
  assert.equal(submits.length, 1);
  assert.match(submits[0], /id="save-token-btn"/);
  const dialog = el('settings-dialog'), token = el('api-token');
  dialog.open = true;
  dialog.close = () => { dialog.open = false; };
  for (const code of [401, 200]) {
    loginStatus = code;
    token.value = 'fixture';
    requests.length = 0;
    submitAccess();
    submitAccess();
    await settle();
    assert.equal(requests.filter(url => url === '/v1/auth/session').length, 1);
    assert.equal(dialog.open, code === 401);
    assert.equal(el('save-token-btn').disabled, false);
    if (dialog.open) {
      assert.equal(el('settings-feedback').textContent, t('studio.error.api_key_invalid'));
      assert.equal(document.activeElement, token);
    }
  }
  assert.equal(token.value, '');
} else if (scenario === 'shared-limit') {
  el('shared-open').dispatchEvent(new Event('click'));
  await settle();
  const picker = el('shared-voice');
  assert.match(picker.options[1].textContent, /Alex · long/);
  assert.match(picker.options[2].textContent, /Alex · second/);
  assert.doesNotMatch(picker.options[3].textContent, /unique/);
  picker.value = 'profile:shared:long';
  picker.dispatchEvent(new Event('change'));
  model.value = models[2].id;
  model.dispatchEvent(new Event('change'));
  for (const stream of [false, true]) {
    el('stream-toggle').checked = stream;
    el('tts-form').dispatchEvent(new Event('submit'));
    await settle();
  }
  el('preview-btn').dispatchEvent(new Event('click'));
  await settle();
  assert.deepEqual(sent, {});
  assert.equal(el('progress-track').textContent, t('profile.shared_limit', {limit: 8}));
  assert.equal(document.activeElement, el('shared-open'));
  models[2].reference_max_seconds = 0;
  await poll();
  el('stream-toggle').checked = false;
  el('tts-form').dispatchEvent(new Event('submit'));
  await settle();
  assert.equal(sent.http, models[2].id);
  const toggleLibrary = async () => { el('shared-open').dispatchEvent(new Event('click')); await settle(); };
  sharedListing = 'failed';
  await toggleLibrary();
  assert.equal(picker.value, 'profile:shared:long', 'an unavailable source is not proof of deletion');
  await toggleLibrary();
  sharedListing = 'empty';
  peerFailed = true;
  await toggleLibrary();
  assert.equal(picker.value, '', 'successful owner result supersedes old data, even if another source failed');
  assert(!picker.options.some(option => option.value === 'profile:shared:long'));
  assert.equal(el('progress-track').textContent, t('profile.shared_removed'));
} else if (scenario === 'locale') {
  assert.match(html, /<textarea\b[^>]*\bid="text"[^>]*>\s*<\/textarea>/);
  assert.equal(text.value, t('studio.compose.default_text'));
  submitAccess();
  const initial = text.value;
  applyLocale('en');
  assert.equal(healthLabel.textContent, t('studio.health.ready'));
  assert.notEqual(text.value, initial);
  assert.equal(text.value, t('studio.compose.default_text'));
  assert.equal(el('progress-track').textContent, t('studio.session.token_required'));
  assert.equal(el('model-status').textContent, t('studio.model.loaded'));
  assert.equal(model.options[1].textContent, t('studio.model.disabled', {name: models[1].id}));
  assert.equal(el('voice-tabs').children[0].textContent, t('voices.all') + ' 1');
  assert.equal(el('voice-list').querySelector('.voice-kind').textContent, t('voices.female_zh'));
  assert.equal(el('favorite-btn').textContent, t('voices.favorite'));
  assert.equal(el('generate-btn').textContent, t('action.generate'));
  text.value = '用户草稿';
  text.dispatchEvent(new Event('input'));
  applyLocale('zh-CN');
  assert.equal(text.value, '用户草稿');
} else {
  assert(['model', 'blocked', 'quota'].includes(scenario));
  if (scenario !== 'model') {
    assert(requests.includes('/health'));
    applyLocale('zh-CN');
    const before = el('generate-btn').textContent;
    applyLocale('en');
    assert.notEqual(el('generate-btn').textContent, before);
    assert.equal(el('generate-btn').textContent, t('action.generate'));
  }
  if (scenario === 'model') {
    assert.equal(text.value, restored);
    el('tts-form').dispatchEvent(new Event('submit'));
    await settle();
    assert.deepEqual(sent, {});
    assert.equal(el('progress-track').textContent, t('studio.compose.too_long', {limit: 1000}));
    text.value = restored.slice(0, -1);
    text.dispatchEvent(new Event('input'));
    assert.equal(el('char-count').textContent, '1000');
  }
  const choice = models.at(-1).id;
  model.value = choice;
  model.dispatchEvent(new Event('change'));
  models[0].name = 'Catalog refreshed';
  await poll();
  assert.equal(model.options[0].textContent, models[0].name);
  assert.equal(model.value, choice);
  if (scenario === 'model') {
    const file = Object.assign(new Blob(['wav']), {name: 'my.wav'});
    el('prompt-audio').files = [file];
    el('prompt-audio').dispatchEvent(new Event('change'));
    await poll();
    assert.equal(el('voice').value, '');
    el('stream-toggle').checked = false;
    el('tts-form').dispatchEvent(new Event('submit'));
    await settle();
    assert.equal(sent.upload, true);
    el('voice').value = 'Yunfei';
    el('voice').dispatchEvent(new Event('change'));
    await poll();
    assert.equal(el('voice').value, 'Yunfei');
  }
  for (const stream of [false, true]) {
    el('stream-toggle').checked = stream;
    el('tts-form').dispatchEvent(new Event('submit'));
    await settle();
  }
  if (scenario === 'model') {
    assert.deepEqual(sent, {http: choice, upload: false, ws: choice, streamingVoice: 'Yunfei'});
  } else assert.deepEqual(sent, {http: choice, ws: choice});
  assert(!requests.some(url => new URL(url, location).pathname === '/v1/models/switch'));
}
