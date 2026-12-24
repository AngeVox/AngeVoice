import { createReferenceAudioPreviewController } from './reference-audio-preview.js';
import { createSharedVoiceEditor } from './shared-voice-editor.js';

const library = { id: 'shared' };
const key = entry => entry ? 'profile:' + entry.source.id + ':' + entry.profile.voice_id : '';

// A qualified selection shadows (but never replaces) the temporary upload or
// model-owned selection. Closing the picker only changes its visibility.
export function createSharedVoices(options) {
  const { root, requests, translate, authorize, onChange, onProgress } = options;
  const byId = id => root.getElementById(id);
  const panel = byId('profile-shortcuts');
  const manage = byId('profile-manage');
  const toggle = byId('shared-open');
  const list = byId('shared-list');
  const select = byId('shared-voice');
  const current = byId('shared-current');
  const clear = byId('shared-clear');
  const edit = byId('shared-edit');
  const status = byId('shared-status');
  const player = byId('shared-preview');
  let ownsProfiles = false;
  let modelVoice = '';
  let scope = '';
  let sources = [];
  let entries = [];
  const duplicateNames = new Set();
  const displayName = item => item.profile.name || item.profile.voice_id;
  const nameKey = item => item.source.id + ':' + displayName(item);
  let selected = null;
  let generation = 0;
  let loading = false;
  let failed = false;
  let limit = 0;
  let localeLabel = '';

  const preview = createReferenceAudioPreviewController({
    element: player,
    requests: {
      saved: (voiceId, { signal }) => requests.reference({
        engineId: selected.source.id, voiceId, signal,
      }),
      readError: requests.readError,
    },
    callbacks: {
      onProgress: (copy, error) => { if (error) onProgress(copy.key, copy.params, true); },
    },
  });
  const editor = createSharedVoiceEditor({ ...options, onSaved });

  function label({ source, profile }, withDuration = true) {
    const owner = source === library ? translate('profile.shared') : (source.name || source.id);
    const duration = withDuration && profile.duration_seconds ? ' · ' + Number(profile.duration_seconds).toFixed(1) + ' s' : '';
    const item = { source, profile };
    const id = duplicateNames.has(nameKey(item)) ? ' · ' + profile.voice_id : '';
    return owner + ' · ' + displayName(item) + id + duration;
  }

  const tooLong = () => limit > 0 && selected?.profile.duration_seconds > limit;

  function validate() {
    if (!tooLong()) return true;
    onProgress('profile.shared_limit', { limit }, true);
    (list.hidden || select.disabled ? toggle : select).focus();
    return false;
  }

  // Opening the picker does not change the voice used for synthesis.
  function renderSelection() {
    let copy = '';
    const blocked = tooLong();
    if (selected) {
      copy = blocked ? label(selected) : translate('profile.shared_selected', { name: label(selected, false) });
    } else if (modelVoice) copy = translate('profile.model_selected', { name: modelVoice });
    toggle.classList.toggle('has-selection', Boolean(selected) && !blocked);
    current.classList.toggle('is-selected', Boolean(copy) && !blocked);
    if (current.textContent !== copy) current.textContent = copy;
  }

  function showModelVoice(name) {
    modelVoice = name;
    renderSelection();
  }

  function render() {
    const expanded = !list.hidden;
    toggle.setAttribute('aria-expanded', String(expanded));
    renderSelection();
    clear.hidden = !selected;
    edit.hidden = selected?.source !== library;
    byId('shared-owner').hidden = !selected || selected.source === library;
    manage.hidden = Boolean(selected) || !ownsProfiles;
    status.textContent = loading ? translate('profile.shared_loading')
      : tooLong() ? translate('profile.shared_limit', { limit })
      : failed ? translate('profile.shared_error') : '';
    status.hidden = !status.textContent || (!expanded && !tooLong());
    select.disabled = loading || !entries.length;
    select.value = key(selected);
  }

  function renderOptions() {
    duplicateNames.clear();
    const names = new Set();
    for (const entry of entries) {
      const name = nameKey(entry);
      if (names.has(name)) duplicateNames.add(name);
      names.add(name);
    }
    localeLabel = translate('profile.shared');
    const placeholder = entries.length || failed ? translate('profile.shared_none') : translate('profile.shared_empty');
    select.replaceChildren(new Option(placeholder, ''), ...entries.map(item => new Option(label(item), key(item))));
    render();
  }

  function playReference() {
    preview.clear();
    if (selected && !list.hidden) void preview.previewSaved({
      voiceId: selected.profile.voice_id, name: selected.profile.name || selected.profile.voice_id, key: key(selected),
    });
  }

  function choose(entry) {
    selected = entry || null;
    render();
    playReference();
    onChange();
  }

  function onSaved(action, profile) {
    generation++;
    loading = false;
    const entry = { source: library, profile };
    entries = entries.filter(item => key(item) !== key(entry));
    if (action !== 'delete') entries.unshift(entry);
    selected = action === 'delete' ? null : entry;
    renderOptions();
    choose(selected);
    const name = profile.name || profile.voice_id;
    if (action === 'delete') onProgress('profile.deleted', { name });
    else if (action === 'save') onProgress('profile.saved', { name });
    else onProgress('profile.name_updated');
    (list.hidden || select.disabled ? toggle : select).focus();
  }

  async function expand() {
    const ticket = ++generation;
    list.hidden = false;
    loading = true;
    render();
    const queried = [...sources];
    const results = await Promise.allSettled(queried.map(async source => {
      const response = await requests.list({ engineId: source.id });
      if (!response.ok) throw new Error();
      const { profiles } = await response.json();
      return profiles.filter(profile => profile.voice_id).map(profile => ({ source, profile }));
    }));
    if (ticket !== generation) return;
    loading = false;
    failed = results.some(item => item.status === 'rejected');
    entries = results.flatMap(item => item.value || []);
    let removed = false;
    if (selected) {
      const owner = queried.findIndex(source => source.id === selected.source.id);
      const found = entries.find(item => key(item) === key(selected));
      if (found) selected = found;
      else if (results[owner]?.status === 'fulfilled') { selected = null; removed = true; }
      else { entries.unshift(selected); failed = true; }
    }
    renderOptions();
    playReference();
    if (removed) {
      onChange();
      onProgress('profile.shared_removed', null, false, { kind: 'warning' });
    }
    if (root.activeElement === toggle && !select.disabled) select.focus();
  }

  function collapse() {
    generation++;
    list.hidden = true;
    loading = false;
    preview.clear();
    render();
  }

  function reset(keepCommon = false) {
    editor.reset();
    modelVoice = '';
    if (!keepCommon || selected?.source !== library) selected = null;
    entries = selected ? [selected] : [];
    failed = false;
    collapse();
    renderOptions();
  }

  function sync(model, models, cloning) {
    sources = [library, ...models.filter(item => item.supports_saved_voice_profiles && item.id !== model.id)];
    const next = JSON.stringify([model.id, cloning, ...sources.map(item => item.id).sort()]);
    if (scope !== next) reset(cloning);
    scope = next;
    panel.hidden = !cloning;
    limit = Number(model.reference_max_seconds);
    ownsProfiles = Boolean(model.supports_saved_voice_profiles);
    if (localeLabel && localeLabel !== translate('profile.shared')) renderOptions();
    else render();
  }

  toggle.addEventListener('click', () => {
    if (!list.hidden) collapse();
    else if (authorize()) void expand();
  });
  select.addEventListener('change', () => choose(entries.find(item => key(item) === select.value)));
  clear.addEventListener('click', () => { choose(null); toggle.focus(); });
  edit.addEventListener('click', () => { if (selected?.source === library) editor.open(selected.profile); });
  return { sync, reset, validate, showModelVoice, dispose() { reset(); preview.dispose(); }, get value() { return key(selected); } };
}
