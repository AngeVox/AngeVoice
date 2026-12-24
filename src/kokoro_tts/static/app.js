import { bindAccessDialog } from './studio/access-dialog.js';
import { readPreference, savePreference } from './common/preferences.js';
import { createSharedVoices } from './studio/shared-voices.js';
import { translate as t } from './common/i18n.js';
import { requestStatuses } from './common/request-status.js';
import { selectCatalogModel } from './studio/model-catalog.js';
import { modelLabel, runtimeProviderLabel } from './studio/model-presentation.js';
import {
  modelNeedsWake,
  modelRequiresPromptAudio,
  modelRequiresPromptText,
  modelSupportsVoiceClone
} from './studio/model-capabilities.js';
import {
  builtinVoiceKind
} from './studio/voice-presentation.js';
import { createReferenceRecorderController } from './studio/recording.js';
import {
  createReferenceAudioFileChooserController,
  createReferenceAudioPreviewController,
  referenceAudioProfileKey,
  referenceAudioUploadKey
} from './studio/reference-audio-preview.js';
import { createVoiceProfileController } from './studio/voice-profiles.js';
import { createHttpSynthesisController } from './studio/http-synthesis.js';
import { createEngineParameters } from './studio/engine-parameters.js';
import { createOmniControls } from './studio/ming-omni.js';
import { createAudioOutputController } from './studio/audio-output.js';
import { createErrorPresentationPolicy } from './studio/error-presentation.js';
import { createStreamPlayer } from './studio/stream-player.js';
import { createStreamSynthesisController } from './studio/stream-synthesis.js';

const bootstrapEl = document.getElementById('angevoice-bootstrap');
const bootstrap = bootstrapEl ? JSON.parse(bootstrapEl.textContent || '{}') : {};
const draftKey = 'angevoice.composeDraft.v1';
const initialModels = Array.isArray(bootstrap.models) ? bootstrap.models : [];

const state = {
  models: initialModels,
  selectedModel: selectCatalogModel(initialModels, '', bootstrap.currentModel || bootstrap.defaultModel),
  catalogLoaded: initialModels.length > 0,
  voices: Array.isArray(bootstrap.voices) ? bootstrap.voices : [],
  selectedVoice: bootstrap.defaultVoice || '',
  activeFilter: 'all',
  token: '',
  theme: document.documentElement.dataset.theme || 'light',
  metricsCollapsed: readPreference('angevoice.metricsCollapsed.v1') !== 'false',
  favorites: readList('angevoice.favoriteVoices.v2'),
  recent: readList('angevoice.recentVoices.v2'),
  busy: false,
  promptAudioFile: null,
  lastAppliedModelId: '',
  lastProfileEngine: '',
  authRejected: false,
  hasCookieSession: false,
  toastTimer: null,
  progressTranslation: null,
  recordingTranslation: null,
  composeTextEdited: false,
  zipvoiceExpanded: false,
  textNormalization: readPreference('angevoice.textNormalization.v1') || 'default'
};
clearLegacyToken();
// Restore cookie session awareness from server-injected bootstrap (survives page refresh)
state.hasCookieSession = Boolean(bootstrap.hasCookieSession);

const els = {
  form: document.getElementById('tts-form'),
  text: document.getElementById('text'),
  charCount: document.getElementById('char-count'),
  maxCount: document.getElementById('max-count'),
  model: document.getElementById('model-select'),
  modelStatus: document.getElementById('model-status'),
  modelGuide: document.getElementById('model-guide'),
  mingOptions: document.getElementById('ming-options'),
  mingBalance: document.getElementById('ming-balance'),
  mingBalanceField: document.getElementById('ming-balance-field'),
  composeTitle: document.getElementById('compose-title'),
  mingControls: document.getElementById('ming-omni-controls'),
  mingStyle: document.getElementById('ming-style'),
  mingStyleField: document.getElementById('ming-style-field'),
  mingScene: document.getElementById('ming-scene'),
  mingBackgroundType: document.getElementById('ming-background-type'),
  mingBackground: document.getElementById('ming-background'),
  mingBackgroundField: document.getElementById('ming-background-field'),
  mingOfflineHint: document.getElementById('ming-offline-hint'),
  voice: document.getElementById('voice'),
  voiceField: document.getElementById('voice-field'),
  voicePanel: document.getElementById('voice-panel'),
  synthesisOptions: document.getElementById('synthesis-options'),
  speedField: document.getElementById('speed-field'),
  streamField: document.getElementById('stream-field'),
  voiceSearch: document.getElementById('voice-search'),
  voiceTabs: document.getElementById('voice-tabs'),
  voiceList: document.getElementById('voice-list'),
  favoriteBtn: document.getElementById('favorite-btn'),
  speed: document.getElementById('speed'),
  speedValue: document.getElementById('speed-value'),
  streamToggle: document.getElementById('stream-toggle'),
  textNormalization: document.getElementById('text-normalization'),
  textTools: document.getElementById('text-tools'),
  clonePanel: document.getElementById('clone-panel'),
  referenceInputs: document.getElementById('reference-inputs'),
  referenceTranscript: document.getElementById('reference-transcript'),
  promptAudio: document.getElementById('prompt-audio'),
  promptAudioPicker: document.getElementById('prompt-audio-picker'),
  promptAudioFileName: document.getElementById('prompt-audio-file-name'),
  clearPromptAudio: document.getElementById('clear-prompt-audio'),
  recordReference: document.getElementById('record-reference-btn'),
  stopRecordReference: document.getElementById('stop-record-reference-btn'),
  recordingStatus: document.getElementById('recording-status'),
  zipvoiceCard: document.getElementById('zipvoice-card'),
  zipvoiceDurationTip: document.getElementById('zipvoice-duration-tip'),
  profileSegmentedTip: document.getElementById('profile-segmented-tip'),
  profileOfflineTip: document.getElementById('profile-offline-tip'),
  zipvoiceToggle: document.getElementById('zipvoice-toggle'),
  zipvoiceDetails: document.getElementById('zipvoice-details'),
  zipvoiceReferencePreview: document.getElementById('zipvoice-reference-preview'),
  promptText: document.getElementById('prompt-text'),
  zipvoiceRecommendBtn: document.getElementById('zipvoice-recommend-btn'),
  zipvoiceRecommendedPrompts: document.getElementById('zipvoice-recommended-prompts'),
  zipvoiceProfileSelect: document.getElementById('zipvoice-profile-select'),
  zipvoiceProfileId: document.getElementById('zipvoice-profile-id'),
  zipvoiceProfileName: document.getElementById('zipvoice-profile-name'),
  zipvoiceSaveProfile: document.getElementById('zipvoice-save-profile'),
  zipvoiceReplaceProfile: document.getElementById('zipvoice-replace-profile'),
  zipvoiceUpdateProfile: document.getElementById('zipvoice-update-profile'),
  zipvoiceDeleteProfile: document.getElementById('zipvoice-delete-profile'),
  generateBtn: document.getElementById('generate-btn'),
  previewBtn: document.getElementById('preview-btn'),
  stopBtn: document.getElementById('stop-btn'),
  clearBtn: document.getElementById('clear-btn'),
  progress: document.getElementById('progress-track'),
  toastStack: document.getElementById('toast-stack'),
  audio: document.getElementById('audio-player'),
  sharedPreview: document.getElementById('shared-preview'),
  playbackLink: document.getElementById('playback-link'),
  downloadBtn: document.getElementById('download-btn'),
  healthPill: document.getElementById('health-pill'),
  requestLog: document.getElementById('request-log'),
  bootScreen: document.getElementById('boot-screen'),
  themeBtn: document.getElementById('theme-btn'),
  statsDrawer: document.getElementById('stats-drawer'),
  metricsToggle: document.getElementById('metrics-toggle'),
  settingsBtn: document.getElementById('settings-btn'),
  accessBtn: document.getElementById('access-btn'),
  settingsDialog: document.getElementById('settings-dialog'),
  settingsForm: document.getElementById('settings-form'),
  settingsClose: document.getElementById('settings-close'),
  settingsFeedback: document.getElementById('settings-feedback'),
  tokenInput: document.getElementById('api-token'),
  saveTokenBtn: document.getElementById('save-token-btn'),
  clearTokenBtn: document.getElementById('clear-token-btn'),
  metricRequests: document.getElementById('metric-requests'),
  metricCache: document.getElementById('metric-cache'),
  metricVoices: document.getElementById('metric-voices'),
  metricActive: document.getElementById('metric-active')
};

const engineParameters = createEngineParameters({
  basicPanel: document.getElementById('engine-parameters'),
  basicFields: document.getElementById('engine-parameter-fields'),
  advancedPanel: document.getElementById('engine-advanced'),
  advancedFields: document.getElementById('engine-advanced-fields'),
});

const groups = [
  { id: 'all', labelKey: 'voices.all', match: () => true },
  { id: 'female-zh', requiresMatch: true, labelKey: 'voices.female_zh', match: voice => voice.startsWith('zf_') },
  { id: 'male-zh', requiresMatch: true, labelKey: 'voices.male_zh', match: voice => voice.startsWith('zm_') },
  { id: 'en', requiresMatch: true, labelKey: 'voices.en', match: voice => /^[ab][fm]_/.test(voice) },
  { id: 'favorites', labelKey: 'voices.favorite', match: voice => state.favorites.includes(voice) },
  { id: 'recent', labelKey: 'voices.recent', match: voice => state.recent.includes(voice) }
];
let referenceRecorderController = null;
let referenceAudioPreviewController = null;
let referenceAudioFileChooserController = null;
let voiceProfileController = null;
let httpSynthesisController = null;
let audioOutputController = null;
let streamSynthesisController = null;
let latestSynthesisRefreshOwner = '';
let serviceStateRefreshGeneration = 0;

function claimSynthesisRefresh(owner) {
  latestSynthesisRefreshOwner = owner;
}

function refreshForSynthesisOwner(owner) {
  if (latestSynthesisRefreshOwner !== owner) return;
  return refreshServiceState();
}

function clearLegacyToken() {
  // Some privacy modes block all access, even removal. Never read this key.
  try { localStorage.removeItem('angevoice.apiToken.v1'); } catch { /* retry on next visit */ }
}

function readList(key) {
  try {
    const value = JSON.parse(readPreference(key) || '[]');
    return Array.isArray(value) ? value.filter(item => typeof item === 'string') : [];
  } catch (_) {
    return [];
  }
}

function writeList(key, value) {
  savePreference(key, JSON.stringify(value));
}

function authHeaders(extra = {}) {
  const headers = { ...extra };
  if (state.token) {
    headers.Authorization = `Bearer ${state.token}`;
  }
  return headers;
}

async function apiFetch(url, options = {}) {
  const headers = authHeaders(options.headers || {});
  return fetch(url, { ...options, headers, credentials: 'same-origin' });
}

async function createApiSession(token) {
  const response = await fetch('/v1/auth/session', {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}` },
    credentials: 'same-origin'
  });
  if (!response.ok) {
    const copy = response.status === 401
      ? descriptor('studio.error.api_key_invalid')
      : descriptor('studio.error.session_save_failed_status', { status: response.status });
    throw presentationError(localErrorPresentation(copy));
  }
  return response.json().catch(() => ({ ok: true }));
}

async function clearApiSession() {
  const response = await fetch('/v1/auth/session', { method: 'DELETE', credentials: 'same-origin' });
  if (response.ok) return;
  const failure = await readError(response);
  if (failure.code === 'browser_origin_forbidden') throw presentationError(failure);
  throw new Error();
}

function setHealth(kind, label) {
  state.healthLabel = label;
  els.healthPill.className = `status-pill ${kind}`;
  els.healthPill.querySelector('b').textContent = label();
}

function applyTheme(theme) {
  state.theme = theme === 'dark' ? 'dark' : 'light';
  document.documentElement.dataset.theme = state.theme;
  savePreference('angevoice.theme.v1', state.theme);
  els.themeBtn.setAttribute('aria-pressed', String(state.theme === 'dark'));
}

function setMetricsCollapsed(collapsed) {
  state.metricsCollapsed = collapsed;
  els.statsDrawer.classList.toggle('collapsed', collapsed);
  els.metricsToggle.setAttribute('aria-expanded', String(!collapsed));
  els.metricsToggle.textContent = collapsed ? t('stats.expand') : t('stats.collapse');
  savePreference('angevoice.metricsCollapsed.v1', String(collapsed));
}

function finishBoot() {
  window.setTimeout(() => {
    els.bootScreen?.classList.add('boot-done');
  }, 650);
  window.setTimeout(() => {
    els.bootScreen?.remove();
  }, 1200);
}

function dismissToast() {
  if (state.toastTimer) {
    window.clearTimeout(state.toastTimer);
    state.toastTimer = null;
  }
  els.toastStack?.replaceChildren();
}

function localizeToastAccessibility() {
  const closeButton = els.toastStack?.querySelector('.toast-close');
  if (closeButton) closeButton.setAttribute('aria-label', t('toast.close'));
}

function translateDescriptor(copy) {
  return t(copy.key, copy.params);
}

function descriptor(key, params = null) {
  return { key, params };
}

function isTranslationDescriptor(value) {
  return Boolean(value && typeof value === 'object' && typeof value.key === 'string');
}

function localErrorPresentation(copy) {
  return Object.freeze({
    value: copy,
    source: 'fallback',
    code: '',
    backendMessage: '',
    rawBackend: false,
  });
}

function presentationError(presentation) {
  const value = presentation?.value;
  const error = new Error(typeof value === 'string' ? value : '');
  Object.defineProperty(error, 'presentation', {
    configurable: false,
    enumerable: false,
    value: presentation,
    writable: false,
  });
  return error;
}

function localizeTransientCopy() {
  localizeToastAccessibility();
  if (state.healthLabel) els.healthPill.querySelector('b').textContent = state.healthLabel();
  if (state.progressTranslation && els.progress) {
    els.progress.textContent = translateDescriptor(state.progressTranslation);
    if (!els.settingsFeedback.hidden) els.settingsFeedback.textContent = els.progress.textContent;
  }
  const toast = els.toastStack?.querySelector('.toast');
  if (toast?.angevoiceTranslation) {
    toast.querySelector('.toast-message').textContent = translateDescriptor(toast.angevoiceTranslation);
  }
  if (state.recordingTranslation && els.recordingStatus) {
    els.recordingStatus.textContent = translateDescriptor(state.recordingTranslation);
  }
  referenceAudioFileChooserController?.render(state.promptAudioFile);
}

const USER_ERROR_MESSAGES = {
  browser_origin_forbidden: descriptor('studio.error.browser_origin_forbidden'),
  invalid_api_key: descriptor('studio.error.api_key_invalid'),
  NO_SYNTHESIZABLE_TEXT: descriptor('studio.error.no_synthesizable_text'),
  INVALID_PINYIN_TAG: descriptor('studio.error.invalid_pinyin_tag'),
  zipvoice_assets_offline: descriptor('error.zipvoice_assets_offline'),
  engine_load_failed: descriptor('studio.error.model_load_failed'),
  queue_timeout: descriptor('studio.error.queue_timeout'),
  worker_timeout: descriptor('studio.error.worker_timeout'),
  synthesis_timeout: descriptor('studio.error.synthesis_timeout'),
  handshake_timeout: descriptor('studio.error.handshake_timeout'),
  worker_draining: descriptor('studio.error.worker_draining'),
  worker_process_failed: descriptor('studio.error.worker_process_failed'),
  FFMPEG_DISABLED: descriptor('studio.error.ffmpeg_disabled'),
  FFMPEG_UNAVAILABLE: descriptor('studio.error.ffmpeg_unavailable'),
  FFMPEG_CONVERSION_FAILED: descriptor('studio.error.ffmpeg_conversion_failed')
};

function looksLikeRawBackendError(message) {
  return /integer division|ZeroDivisionError|Traceback|TypeError:|ValueError:|tokens_lens|No English or Chinese characters/i.test(String(message || ''));
}

const DEFAULT_RAW_BACKEND_FALLBACK = descriptor('studio.error.synthesis_safe_fallback');
const errorPresentationPolicy = createErrorPresentationPolicy({
  resolveKnownCode: code => (
    Object.prototype.hasOwnProperty.call(USER_ERROR_MESSAGES, code)
      ? USER_ERROR_MESSAGES[code]
      : undefined
  ),
  isRawBackendError: looksLikeRawBackendError,
});

function userFacingErrorPresentation(
  payload,
  fallback = descriptor('studio.error.request_failed'),
  options = {},
) {
  const rawFallback = options.rawFallback === undefined
    ? DEFAULT_RAW_BACKEND_FALLBACK
    : options.rawFallback;
  return errorPresentationPolicy.present(payload, { fallback, rawFallback });
}

function showToast(text, kind = 'success', { sticky = false, translation = null } = {}) {
  if (!els.toastStack || !text) return;
  if (state.toastTimer) {
    window.clearTimeout(state.toastTimer);
    state.toastTimer = null;
  }
  let toast = els.toastStack.querySelector('.toast');
  if (!toast) {
    toast = document.createElement('section');
    toast.className = 'toast';
    const dot = document.createElement('span');
    dot.className = 'toast-dot';
    const message = document.createElement('div');
    message.className = 'toast-message';
    const closeButton = document.createElement('button');
    closeButton.type = 'button';
    closeButton.className = 'toast-close';
    closeButton.textContent = '×';
    closeButton.addEventListener('click', dismissToast);
    toast.append(dot, message, closeButton);
    els.toastStack.replaceChildren(toast);
  }
  localizeToastAccessibility();
  toast.className = `toast ${kind}`;
  toast.angevoiceTranslation = translation;
  toast.querySelector('.toast-message').textContent = text;
  if (!sticky) {
    state.toastTimer = window.setTimeout(dismissToast, kind === 'error' || kind === 'warning' ? 9000 : 4800);
  }
}

function setProgress(text, isError = false, options = {}) {
  state.progressTranslation = options.translation || null;
  if (els.progress) {
    els.progress.textContent = text;
    els.progress.classList.toggle('error', isError);
  }
  if (!text) {
    dismissToast();
    return;
  }
  const key = state.progressTranslation?.key || '';
  const loading = options.kind === 'loading';
  const inline = key.startsWith('studio.stream.') || key.startsWith('studio.synthesis.')
    || key === 'ming.fallback' || key === 'playback.manual' || key === 'studio.session.saved';
  els.progress.classList.toggle('inline-status', inline);
  if (els.settingsDialog.open && (key.startsWith('studio.session.') || key.startsWith('studio.error.'))) {
    els.settingsFeedback.hidden = false;
    els.settingsFeedback.textContent = text;
    els.settingsFeedback.classList.toggle('error', isError);
    dismissToast();
    return;
  }
  if (inline) {
    dismissToast();
    return;
  }
  const kind = options.kind || (isError ? 'error' : (loading ? 'loading' : 'success'));
  showToast(text, kind, {
    sticky: options.sticky ?? (loading || isError),
    translation: state.progressTranslation
  });
}

function setTranslatedProgress(key, params = null, isError = false, options = {}) {
  const translation = { key, params: params ? { ...params } : null };
  setTranslatedDescriptor(translation, isError, options);
}

function setTranslatedDescriptor(copy, isError = false, options = {}) {
  const translation = { key: copy.key, params: copy.params ? { ...copy.params } : null };
  setProgress(translateDescriptor(translation), isError, { ...options, translation });
}

function showErrorPresentation(presentation, options = {}) {
  const value = presentation?.value;
  if (isTranslationDescriptor(value)) {
    setTranslatedDescriptor(value, true, options);
    return;
  }
  setProgress(typeof value === 'string' ? value : '', true, options);
}

function showPresentationError(error, fallback, options = {}) {
  const presentation = error?.presentation
    || userFacingErrorPresentation(error, fallback);
  showErrorPresentation(presentation, options);
}

function setZipVoiceExpanded(expanded) {
  state.zipvoiceExpanded = Boolean(expanded);
  if (!els.zipvoiceCard || !els.zipvoiceDetails || !els.zipvoiceToggle) return;
  els.zipvoiceCard.classList.toggle('collapsed', !state.zipvoiceExpanded);
  els.zipvoiceDetails.hidden = !state.zipvoiceExpanded;
  els.zipvoiceToggle.textContent = state.zipvoiceExpanded ? t('action.collapse') : t('action.expand');
  els.zipvoiceToggle.setAttribute('aria-expanded', String(state.zipvoiceExpanded));
}

function warnReferenceDuration(seconds) {
  if (currentModel()?.id !== 'zipvoice' || !Number.isFinite(seconds) || seconds <= 3) return;
  setTranslatedProgress(
    'studio.reference_audio.duration_warning',
    { seconds: seconds.toFixed(1) },
    false,
    { kind: 'warning' },
  );
}

function ensureAuthToken() {
  if (!bootstrap.authRequired || state.token || state.hasCookieSession) {
    return true;
  }
  if (bootstrap.adminEnabled) {
    setTranslatedProgress('studio.auth.required_admin', null, true);
  } else {
    setTranslatedProgress(
      'studio.auth.required_file',
      { api_key_file: bootstrap.apiKeyFile || 'ANGEVOICE_API_KEY_FILE' },
      true
    );
  }
  els.tokenInput.value = '';
  els.settingsDialog.showModal();
  return false;
}

function updateAccessButton() {
  els.accessBtn.hidden = !bootstrap.authRequired || Boolean(state.token || state.hasCookieSession);
}

function updateDraft(text) {
  state.composeTextEdited = true;
  try {
    if (text) sessionStorage.setItem(activeDraft, text);
    else sessionStorage.removeItem(activeDraft);
  } catch (_) {
    // Restricted storage must not prevent editing or synthesis.
  }
}

function setBusy(value) {
  state.busy = value;
  updateButtons();
}

function makeClientRequestId() {
  const randomPart = (globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`).replace(/[^A-Za-z0-9]/g, '').slice(0, 18);
  return `av_${randomPart || Date.now().toString(36)}`;
}

function cancelRequestById(requestId) {
  if (!requestId) return Promise.resolve(null);
  return apiFetch(`/v1/audio/requests/${encodeURIComponent(requestId)}/cancel`, {
    method: 'POST'
  });
}

function updateButtons() {
  const replaceableHttpOperation = Boolean(httpSynthesisController?.active);
  const blocked = currentModel()?.available === false;
  els.mingControls.disabled = state.busy || blocked;
  els.mingBackgroundType.disabled = state.busy || blocked;
  const controlsBusy = (state.busy && !replaceableHttpOperation) || blocked;
  els.generateBtn.disabled = controlsBusy;
  const task = mingSelection()?.task;
  els.generateBtn.textContent = state.busy ? t('action.processing') : task === 'music' ? t('ming.generate_music')
    : task === 'sound' ? t('ming.generate_sound') : t('action.generate');
  els.previewBtn.disabled = controlsBusy;
  updateAccessButton();
  if (els.model) {
    els.model.disabled = state.busy || !state.catalogLoaded;
  }
  els.stopBtn.disabled = !(
    state.busy
    || Boolean(streamSynthesisController?.player?.playing)
    || audioOutputController?.playing
    || streamSynthesisController?.active
    || replaceableHttpOperation
  );
  const previous = audioOutputController?.previousResult;
  els.downloadBtn.disabled = !audioOutputController?.downloadableBlob;
  els.downloadBtn.textContent = previous ? t('playback.download_previous') : t('playback.download');
  els.playbackLink.hidden = els.downloadBtn.disabled;
  els.playbackLink.textContent = previous ? t('playback.previous') : t('playback.open');
  for (const audio of [els.audio, els.zipvoiceReferencePreview, els.sharedPreview]) {
    audio.inert = Boolean(streamSynthesisController?.active);
  }
}

function currentModel() {
  return state.models.find(model => model.id === state.selectedModel) || state.models.find(model => model.current) || state.models[0] || null;
}

function currentModelSpeedValue(model = currentModel()) {
  if ((model?.speed_supported ?? model?.supports_speed) === false) {
    return 1.0;
  }
  return Number(els.speed.value) || 1.0;
}

function modelSupportsProfiles(model = currentModel()) {
  return Boolean(model?.supports_saved_voice_profiles);
}

// Models offering both presets and cloning use the empty voice ID for a local recording.
function offersPresetsAndCloning(model = currentModel()) {
  return modelSupportsVoiceClone(model) && model?.modes?.includes('preset_voice');
}

function hasRecordingChoice(model = currentModel()) {
  return Boolean(state.promptAudioFile && offersPresetsAndCloning(model));
}

function profileEngineId(model = currentModel()) {
  return String(model?.id || state.selectedModel || '').toLowerCase();
}

function currentTextNormalization() {
  if (els.textTools.hidden) return 'default';
  const value = String(els.textNormalization?.value || state.textNormalization || 'default').trim().toLowerCase();
  return ['default', 'wetext', 'legacy', 'off'].includes(value) ? value : 'default';
}

function profileForVoiceId(voiceId) {
  if (!modelSupportsProfiles()) return null;
  return voiceProfileController?.findProfile(voiceId) || null;
}

function displayVoiceName(voiceId) {
  const profile = profileForVoiceId(voiceId);
  return profile?.name || voiceId;
}

function zipVoiceDescriptor(voiceId) {
  const profile = profileForVoiceId(voiceId);
  return profile
    ? t('profile.saved_voice', { voice_id: profile.voice_id })
    : t('profile.temporary_clone');
}

function zipVoiceProfileKey(voiceId) {
  const profile = profileForVoiceId(voiceId);
  return referenceAudioProfileKey({
    engineId: profileEngineId(),
    voiceId,
    revision: profile?.revision,
  });
}

function clearZipVoicePreview() {
  referenceAudioPreviewController?.clear();
}

function refreshModelReference() {
  if (sharedVoices.value || !modelSupportsVoiceClone(currentModel())) {
    clearZipVoicePreview();
  } else if (!modelSupportsProfiles()) {
    const file = state.promptAudioFile;
    if (!file || els.clonePanel?.hidden) clearZipVoicePreview();
    else referenceAudioPreviewController?.previewLocal(file, referenceAudioUploadKey({ engineId: profileEngineId(), file }));
  } else if (state.selectedVoice) {
    void loadSavedZipVoicePreview(state.selectedVoice, { force: true });
  } else if (state.promptAudioFile) {
    void normalizeUploadedZipVoicePreview(state.promptAudioFile, { force: true });
  }
}

async function normalizeUploadedZipVoicePreview(file, { force = false } = {}) {
  if (!modelSupportsProfiles() || !file || !els.zipvoiceReferencePreview || state.selectedVoice) return;
  if (bootstrap.authRequired && !state.token && !state.hasCookieSession) return;
  await referenceAudioPreviewController?.previewUploaded({
    file,
    key: referenceAudioUploadKey({ engineId: profileEngineId(), file }),
    force,
  });
}

async function loadSavedZipVoicePreview(voiceId, { force = false } = {}) {
  if (!modelSupportsProfiles() || !voiceId || !els.zipvoiceReferencePreview) return;
  if (!ensureAuthToken()) return;
  await referenceAudioPreviewController?.previewSaved({
    voiceId,
    name: displayVoiceName(voiceId),
    key: zipVoiceProfileKey(voiceId),
    force,
  });
}

function initializeReferenceAudioPreview() {
  referenceAudioPreviewController = createReferenceAudioPreviewController({
    element: els.zipvoiceReferencePreview,
    requests: {
      uploaded: (file, { signal }) => {
        const form = new FormData();
        form.append('reference_audio', file, file.name || 'reference.wav');
        return apiFetch(`/v1/reference-audio/${encodeURIComponent(profileEngineId())}/preview`, {
          method: 'POST',
          body: form,
          signal,
        });
      },
      saved: (voiceId, { signal }) => apiFetch(
        `/v1/voice-profiles/${encodeURIComponent(profileEngineId())}/${encodeURIComponent(voiceId)}/reference.wav`,
        { signal },
      ),
      readError: readErrorText,
    },
    callbacks: {
      onProgress: setTranslatedDescriptor,
      onDurationWarning: warnReferenceDuration,
    },
  });
}

function initializeReferenceAudioFileChooser() {
  referenceAudioFileChooserController = createReferenceAudioFileChooserController({
    element: els.promptAudioFileName,
    translate: t,
  });
  referenceAudioFileChooserController.render(state.promptAudioFile);
}

function initializeAudioOutput() {
  audioOutputController = createAudioOutputController({
    element: els.audio,
    previews: [els.zipvoiceReferencePreview, els.sharedPreview],
    createObjectURL: globalThis.URL['createObjectURL'].bind(globalThis.URL),
    revokeObjectURL: globalThis.URL['revokeObjectURL'].bind(globalThis.URL),
    triggerDownload: ({ url, filename }) => {
      const link = document.createElement('a');
      link.href = url;
      link.download = filename;
      link.click();
    },
    schedule: globalThis.setTimeout.bind(globalThis),
    cancelSchedule: globalThis.clearTimeout.bind(globalThis),
    callbacks: {
      onStateChange: updateButtons,
      onMediaPlay: () => {
        if (streamSynthesisController?.active) return false;
        if (streamSynthesisController?.player?.playing) streamSynthesisController.retirePlayer();
        return true;
      },
      onAutoplayRejected: () => setTranslatedProgress('playback.manual', null, false, { kind: 'warning' }),
    },
  });
}

function createStudioStreamPlayer(callbacks = {}) {
  return createStreamPlayer({
    createAudioContext: options => {
      const AudioContextCtor = window.AudioContext || window.webkitAudioContext;
      return new AudioContextCtor(options);
    },
    decodeBase64: value => {
      const raw = atob(value);
      const bytes = new Uint8Array(raw.length);
      for (let index = 0; index < raw.length; index += 1) {
        bytes[index] = raw.charCodeAt(index);
      }
      return bytes;
    },
    createBlob: (parts, options) => new Blob(parts, options),
    callbacks: {
      onPlayingChange: () => callbacks.onStateChange?.(),
    },
    defaults: {
      sampleRate: Number(bootstrap.sampleRate) || 24000,
      channels: 1,
      prebufferSeconds: 0.25,
    },
  });
}

const voiceProfileRequests = {
  list: ({ engineId }) => apiFetch(`/v1/voice-profiles?engine=${encodeURIComponent(engineId)}`),
  save: ({ file, promptText, voiceId, name, engineId, replaceVersion }) => {
    const form = new FormData();
    form.append('reference_audio', file, file.name);
    form.append('prompt_text', promptText);
    form.append('voice_id', voiceId);
    if (replaceVersion) form.append('replace_version', replaceVersion);
    else form.append('name', name);
    return apiFetch(`/v1/voice-profiles/${encodeURIComponent(engineId)}`, { method: 'POST', body: form });
  },
  update: ({ engineId, voiceId, name }) => apiFetch(
    `/v1/voice-profiles/${encodeURIComponent(engineId)}/${encodeURIComponent(voiceId)}`,
    { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }) },
  ),
  delete: ({ engineId, voiceId }) => apiFetch(
    `/v1/voice-profiles/${encodeURIComponent(engineId)}/${encodeURIComponent(voiceId)}`,
    { method: 'DELETE' },
  ),
  reference: ({ engineId, voiceId, signal }) => apiFetch(
    `/v1/voice-profiles/${encodeURIComponent(engineId)}/${encodeURIComponent(voiceId)}/reference.wav`, { signal },
  ),
  recommended: ({ engineId }) => apiFetch(`/v1/reference-audio/${encodeURIComponent(engineId)}/recommended-prompts`),
  readError: readErrorText,
};

const sharedVoices = createSharedVoices({
  root: document, requests: voiceProfileRequests, translate: t,
  authorize: ensureAuthToken, onProgress: setTranslatedProgress,
  getRecording: () => state.promptAudioFile,
  recordingActive: () => referenceRecorderController?.active,
  onChange: () => {
    void referenceRecorderController?.discard();
    applyModelUi();
    updateButtons();
  },
});

function initializeVoiceProfileController() {
  voiceProfileController?.dispose();
  els.zipvoiceProfileName.value = els.zipvoiceProfileId.value = '';
  voiceProfileController = createVoiceProfileController({
    elements: {
      profileSelect: els.zipvoiceProfileSelect,
      profileId: els.zipvoiceProfileId,
      profileName: els.zipvoiceProfileName,
      promptText: els.promptText,
      recommendedPrompts: els.zipvoiceRecommendedPrompts,
      recommendButton: els.zipvoiceRecommendBtn,
      saveButton: els.zipvoiceSaveProfile,
      replaceButton: els.zipvoiceReplaceProfile,
      updateButton: els.zipvoiceUpdateProfile,
      deleteButton: els.zipvoiceDeleteProfile,
    },
    requests: voiceProfileRequests,
    callbacks: {
      supportsProfiles: modelSupportsProfiles,
      currentEngineId: profileEngineId,
      getSelectedVoice: () => state.selectedVoice,
      setSelectedVoice: voiceId => { state.selectedVoice = voiceId; },
      getPromptAudioFile: () => state.promptAudioFile,
      isReferenceEditable: () => !sharedVoices.value,
      ensureSaveAuthorized: () => ensureAuthToken() && ensureRecordingFinished(),
      ensureDeleteAuthorized: ensureAuthToken,
      onProfilesChanged: ({ profiles, selectedVoice, changed, forcePreview }) => {
        state.voices = profiles.map(profile => profile.voice_id);
        if (!selectedVoice && state.selectedVoice) state.selectedVoice = '';
        renderVoiceSelect();
        renderVoices();
        renderReferenceInputs();
        if (!sharedVoices.value && selectedVoice && (
          forcePreview
          || referenceAudioPreviewController?.sourceKey !== zipVoiceProfileKey(selectedVoice)
        )) {
          void loadSavedZipVoicePreview(selectedVoice, { force: forcePreview });
        }
      },
      onSelection: (voiceId, { deleted = false } = {}) => {
        if (voiceId) void referenceRecorderController?.discard();
        if (els.voice) els.voice.value = voiceId;
        renderVoices();
        renderFavorite();
        renderReferenceInputs();
        if (voiceId) {
          void loadSavedZipVoicePreview(voiceId, { force: true });
        } else if (state.promptAudioFile) {
          setPromptAudioFile(state.promptAudioFile);
        } else if (deleted || !voiceId) {
          clearZipVoicePreview();
        }
      },
      onProgress: setTranslatedDescriptor,
      onError: (error, fallbackCopy) => {
        const message = String(error?.message || '').trim();
        const fallback = translateDescriptor(fallbackCopy);
        const isDeleteFailure = fallbackCopy?.key === 'profile.delete_failed';
        const separator = document.documentElement.dataset.locale === 'en' ? ': ' : '：';
        setProgress(isDeleteFailure && message ? `${fallback}${separator}${message}` : (message || fallback), true);
      },
    },
    translate: t,
  });
}

function selectZipVoiceTemporaryReference() {
  if (!modelSupportsProfiles()) return;
  voiceProfileController?.selectVoice('');
}

function setPromptAudioFile(file, { loadPreview = true } = {}) {
  const changed = state.promptAudioFile !== (file || null);
  state.promptAudioFile = file || null;
  referenceAudioFileChooserController?.render(state.promptAudioFile);
  if (modelSupportsProfiles()) {
    voiceProfileController?.renderCopy();
    renderVoiceSelect();
  } else if (changed && offersPresetsAndCloning()) {
    if (file) state.selectedVoice = '';
    renderVoiceSelect();
    renderVoices();
  }
  if (changed) clearZipVoicePreview();
  if (els.clearPromptAudio) {
    els.clearPromptAudio.disabled = !state.promptAudioFile;
  }
  if (loadPreview && (!modelSupportsProfiles() || !state.selectedVoice)) {
    if (state.promptAudioFile) refreshModelReference();
    else clearZipVoicePreview();
  }
  applyStreamToggleState();
}

function setRecordingStatus(copy, active = false) {
  state.recordingTranslation = copy;
  if (!els.recordingStatus) return;
  els.recordingStatus.textContent = translateDescriptor(copy);
  els.recordingStatus.classList.toggle('active', Boolean(active));
}

function initializeReferenceRecorder() {
  referenceRecorderController = createReferenceRecorderController({
    elements: {
      startButton: els.recordReference,
      stopButton: els.stopRecordReference,
      fileInput: els.promptAudio,
    },
    callbacks: {
      onStatus: setRecordingStatus,
      onProgress: setTranslatedDescriptor,
      onFile: file => setPromptAudioFile(file),
      onTemporaryReference: selectZipVoiceTemporaryReference,
      onLongRecording: warnReferenceDuration,
      maxSeconds: () => currentModel()?.reference_max_seconds,
      supportsVoiceClone: () => currentModel()?.available !== false && modelSupportsVoiceClone(currentModel())
        && !els.clonePanel.hidden && !els.referenceInputs.hidden,
      supportsProfiles: modelSupportsProfiles,
    },
  });
}

const omniControls = createOmniControls(els, engineParameters, t);
const mingSelection = omniControls.selection;
let activeDraft = draftKey;
let streamPreference;

function switchDraft(task) {
  const key = !task || task === 'read' ? draftKey : draftKey + '.' + task;
  if (key === activeDraft) return;
  mingDrafts.set(activeDraft, { text: els.text.value, edited: state.composeTextEdited });
  activeDraft = key;
  let draft = mingDrafts.get(key);
  if (!draft) {
    let text = '';
    try { text = sessionStorage.getItem(key) || ''; } catch (_) { /* memory only */ }
    draft = { text, edited: true };
  }
  els.text.value = draft.text;
  state.composeTextEdited = draft.edited;
}
const mingDrafts = new Map();

function applyMingUi(model) {
  const selection = omniControls.render(model);
  switchDraft(selection?.task);
  updateCounter();
  return selection;
}

function applyStreamToggleState() {
  if (!els.streamToggle) return;
  const model = currentModel();
  const streamAvailable = Boolean(model && bootstrap.streamEnabled)
    && model.available !== false && model.streaming !== false && model.supports_stream !== false
    && mingSelection()?.transport !== 'offline' && String(model.stream_mode || '').toLowerCase() !== 'non_streaming';
  if (!streamAvailable) {
    if (!els.streamToggle.disabled) streamPreference = els.streamToggle.checked;
    els.streamToggle.checked = false;
    els.streamToggle.disabled = true;
    els.streamToggle.title = t('studio.stream.runtime_unsupported');
    return;
  }
  const cloneUploadActive = modelSupportsVoiceClone(model) && Boolean(state.promptAudioFile)
    && !sharedVoices.value && !state.selectedVoice && (mingSelection()?.clone ?? true);
  if (els.streamToggle.disabled && streamPreference !== undefined) els.streamToggle.checked = streamPreference;
  els.streamToggle.disabled = false;
  if (String(model?.stream_mode || '') === 'segmented') {
    els.streamToggle.title = t('studio.stream.segmented');
  } else {
    els.streamToggle.title = cloneUploadActive ? t('studio.stream.reference_first_frame') : '';
  }
}

function modelGuide(model, selection, zipvoiceRecommendations) {
  const task = selection?.task;
  if (model.available === false) {
    if (model.availability_reason === 'missing_weights') return t('guide.missing_weights');
    if (model.availability_reason === 'missing_library') return t('guide.missing_library');
    return t('guide.unavailable');
  }
  if (task === 'music') return t('guide.music');
  if (task === 'sound') return t('guide.sound');
  if (task === 'clone' && selection.mixed) return t('guide.clone_scene', { limit: model.reference_max_seconds });
  if (task === 'clone') return t('guide.clone', { limit: model.reference_max_seconds });
  if (task === 'read') return t('guide.read');
  if (modelSupportsProfiles(model)) {
    const params = { limit: model.reference_max_seconds };
    return zipvoiceRecommendations ? t('guide.long_form', params) : t('guide.profile', params);
  }
  if (modelSupportsVoiceClone(model)) return t('guide.reference');
  if (model.modes?.includes('preset_voice')) return model.voices?.length ? t('guide.preset') : t('guide.preset_empty');
  return '';
}

function applyModelUi() {
  const model = currentModel();
  if (!model) return;
  els.modelStatus.hidden = false;
  els.modelStatus.textContent = model.loaded ? runtimeProviderLabel(model, t) : t('studio.model.unloaded');
  els.modelStatus.className = model.available === false ? 'warn-text' : '';
  if (els.speed) {
    const speedSupported = model.available !== false && (model.speed_supported ?? model.supports_speed) !== false;
    els.speed.disabled = !speedSupported;
    els.speed.title = speedSupported ? '' : t('studio.speed.unsupported');
    // Requests for fixed-speed models use 1.0 without overwriting the slider draft.
    els.speedValue.textContent = currentModelSpeedValue(model).toFixed(1);
  }
  if (modelNeedsWake(model)) {
    const idleLabel = model.idle_unloaded ? t('studio.model.sleeping') : t('studio.model.not_loaded');
    els.modelStatus.textContent = idleLabel;
    els.modelStatus.className = 'warn-text';
  }
  if (model.available === false) {
    els.modelStatus.textContent = t('studio.model.blocked');
  }
  const ming = applyMingUi(model);
  const badge = document.querySelector('.zipvoice-badge');
  if (badge) {
    badge.hidden = !model.reference_max_seconds;
    badge.textContent = badge.hidden ? '' : t('profile.duration_badge', { limit: model.reference_max_seconds });
  }
  sharedVoices.sync(model, state.models, ming ? ming.clone : modelSupportsVoiceClone(model));
  const zipvoiceRecommendations = model.id === 'zipvoice';
  const hint = model.available !== false && sharedVoices.value
    ? t('profile.shared_using') : modelGuide(model, ming, zipvoiceRecommendations);
  els.textTools.hidden = model.text_rules_enabled === false || Boolean(ming && !ming.narration);
  if (model.available === false || !modelSupportsVoiceClone(model) || (ming && !ming.clone)) {
    void referenceRecorderController?.discard();
  }
  els.modelGuide.hidden = !hint;
  if (els.modelGuide.textContent !== hint) els.modelGuide.textContent = hint;
  const cloneSupported = modelSupportsVoiceClone(model);
  if (!referenceRecorderController?.active) els.recordReference.disabled = model.available === false;
  const hasVoices = modelSupportsProfiles(model) || model.voices?.length;
  els.voiceField.hidden = Boolean(sharedVoices.value) || Boolean(ming) || !hasVoices;
  els.voicePanel.hidden = els.voiceField.hidden;
  const cloneWasHidden = els.clonePanel?.hidden;
  if (els.clonePanel) {
    els.clonePanel.hidden = Boolean(sharedVoices.value) || (ming ? !ming.clone : !cloneSupported);
  }
  if (els.promptAudio) {
    els.promptAudio.accept = modelSupportsProfiles(model) ? '.wav,audio/wav' : 'audio/*,.wav,.mp3,.flac,.ogg,.m4a,.aac';
    els.promptAudio.title = modelSupportsProfiles(model) ? t('studio.reference_audio.wav_only_title') : '';
  }
  if (els.zipvoiceDurationTip) els.zipvoiceDurationTip.hidden = !zipvoiceRecommendations;
  if (els.zipvoiceRecommendBtn) els.zipvoiceRecommendBtn.hidden = !zipvoiceRecommendations;
  if (!zipvoiceRecommendations && els.zipvoiceRecommendedPrompts) els.zipvoiceRecommendedPrompts.hidden = true;
  if (els.profileSegmentedTip) els.profileSegmentedTip.hidden = model.stream_mode !== 'segmented';
  if (els.profileOfflineTip) els.profileOfflineTip.hidden = model.stream_mode !== 'non_streaming';
  if (els.zipvoiceCard) {
    els.zipvoiceCard.hidden = !modelSupportsProfiles(model);
    if (modelSupportsProfiles(model) && state.lastAppliedModelId !== model.id) setZipVoiceExpanded(false);
  }
  const modelChanged = state.lastAppliedModelId !== model.id;
  state.lastAppliedModelId = model.id;
  if (modelChanged && modelSupportsProfiles(model)) {
    // A failed list request must not leave the previous engine's IDs editable.
    if (state.lastProfileEngine !== model.id) {
      initializeVoiceProfileController();
      voiceProfileController.renderCopy();
      state.lastProfileEngine = model.id;
    }
    const profiles = voiceProfileController?.profiles || [];
    state.voices = profiles.map(profile => profile.voice_id);
    const selectedVoice = voiceProfileController?.selectVoice(state.selectedVoice, { notify: false });
    if (!selectedVoice) clearZipVoicePreview();
    renderVoiceSelect();
    renderVoices();
  }
  if (modelSupportsProfiles(model) && (modelChanged || !voiceProfileController?.profilesLoaded)) {
    void loadZipVoiceProfiles({ forcePreview: modelChanged });
  }
  // Switching to a preset model hides the recording without discarding the user's draft.
  if (modelChanged || cloneWasHidden !== els.clonePanel?.hidden) refreshModelReference();
  if (els.previewBtn) {
    els.previewBtn.textContent = modelSupportsProfiles(model) ? t('studio.preview.generate') : t('action.preview');
    els.previewBtn.title = modelSupportsProfiles(model) ? t('studio.preview.generate_title') : '';
  }
  renderReferenceInputs();
  applyStreamToggleState();
  els.speedField.hidden = els.speed.disabled;
  els.streamField.hidden = els.streamToggle.disabled;
  els.synthesisOptions.hidden = els.speedField.hidden && els.streamField.hidden;
}

function renderReferenceInputs() {
  els.referenceInputs.hidden = modelSupportsProfiles() && Boolean(state.selectedVoice);
  document.getElementById('reference-jump').hidden = els.clonePanel.hidden || els.referenceInputs.hidden;
  const saved = profileForVoiceId(state.selectedVoice);
  sharedVoices.showModelVoice(saved?.name || saved?.voice_id || '');
  const ming = mingSelection();
  els.referenceTranscript.hidden = !(ming ? ming.requiresTranscript : modelRequiresPromptText(currentModel()));
}

function renderModelSelect() {
  if (!els.model) return;
  if (!state.models.length) {
    const needsKey = bootstrap.authRequired && !(state.token || state.hasCookieSession);
    const label = needsKey ? t('studio.model.unlock_list') : t('studio.model.loading_list');
    els.model.replaceChildren(new Option(label, ''));
    els.synthesisOptions.hidden = els.previewBtn.hidden = els.textTools.hidden = true;
    return;
  }
  const unchanged = els.model.options.length === state.models.length && state.models.every((model, index) => {
    const option = els.model.options[index];
    return option.value === model.id && option.textContent === modelLabel(model, t)
      && option.disabled === (model.available === false);
  });
  if (!unchanged) {
    els.model.replaceChildren(...state.models.map(model => {
      const option = document.createElement('option');
      option.value = model.id;
      option.textContent = modelLabel(model, t);
      option.disabled = model.available === false;
      return option;
    }));
  }
  if (els.model.value !== state.selectedModel) els.model.value = state.selectedModel;
  applyModelUi();
}

function updateModelData(models = [], current = '') {
  if (!Array.isArray(models) || !models.length) return;
  const previous = state.selectedModel;
  state.selectedModel = selectCatalogModel(models, previous, current);
  if (previous !== state.selectedModel) {
    void referenceRecorderController?.discard();
    state.selectedVoice = '';
  }
  state.catalogLoaded = true;
  state.models = models;
  renderModelSelect();
  const model = currentModel();
  updatePresetVoices(model?.voices, model?.default_voice);
  updateButtons();
}

function selectModel(modelId) {
  if (!modelId || modelId === state.selectedModel || !state.models.some(item => item.id === modelId && item.available !== false)) return;
  void referenceRecorderController?.discard();
  state.selectedModel = modelId;
  state.selectedVoice = '';
  const model = currentModel();
  applyModelUi();
  updatePresetVoices(model?.voices, model?.default_voice);
  updateButtons();
}

function ensureRecordingFinished() {
  if (!referenceRecorderController?.active) return true;
  setTranslatedProgress('studio.record.finish_first', null, true);
  if (!els.stopRecordReference.disabled) els.stopRecordReference.focus();
  return false;
}

function ensureSynthesisReady() {
  if (!ensureAuthToken() || !ensureRecordingFinished()) return false;
  if (!state.catalogLoaded) {
    setTranslatedProgress('studio.model.catalog_wait', null, true);
    return false;
  }
  const model = currentModel();
  if (model?.available === false) {
    setTranslatedProgress('studio.model.unavailable', null, true);
    els.model.focus();
    return false;
  }
  if (!engineParameters.validate(name => setTranslatedProgress('engine.parameter.required', { name }, true))) {
    return false;
  }
  if (sharedVoices.value) return sharedVoices.validate();
  const ming = mingSelection();
  if (ming) {
    if (ming.clone && !state.promptAudioFile) {
      if (ming.requiresTranscript) {
        setTranslatedProgress('ming.reference_required', null, true);
      } else {
        setTranslatedProgress('studio.synthesis.http.reference_required', null, true);
      }
      els.promptAudioPicker.focus();
      return false;
    }
    if (ming.requiresTranscript && !els.promptText.value.trim()) {
      setTranslatedProgress('studio.synthesis.http.prompt_text_required', null, true);
      els.promptText.focus();
      return false;
    }
    return true;
  }
  if (!modelRequiresPromptAudio(model) || els.voice.value) return true;
  if (!state.promptAudioFile) {
    setTranslatedProgress('studio.synthesis.http.reference_required', null, true);
    els.promptAudioPicker.focus();
    return false;
  }
  if (modelRequiresPromptText(model) && !els.promptText.value.trim()) {
    setTranslatedProgress('studio.synthesis.http.prompt_text_required', null, true);
    els.promptText.focus();
    return false;
  }
  return true;
}

function voiceKind(voice) {
  if (modelSupportsProfiles()) return zipVoiceDescriptor(voice);
  if (currentModel()?.backend === 'moss-tts-nano-onnx') return t('studio.voices.moss_preset');
  return builtinVoiceKind(voice, t);
}

function matchingVoices() {
  const keyword = els.voiceSearch.value.trim().toLowerCase();
  const group = groups.find(item => item.id === state.activeFilter) || groups[0];
  return state.voices
    .filter(group.match)
    .filter(voice => {
      if (!keyword) return true;
      return voice.toLowerCase().includes(keyword) || displayVoiceName(voice).toLowerCase().includes(keyword);
    });
}

async function loadZipVoiceProfiles({ forcePreview = false } = {}) {
  return voiceProfileController?.load({ forcePreview });
}

function renderVoiceSelect() {
  els.voice.innerHTML = '';
  if (modelSupportsProfiles() || hasRecordingChoice()) {
    const tempOption = document.createElement('option');
    tempOption.value = '';
    tempOption.textContent = state.promptAudioFile
      ? t('profile.temporary_clone_uploaded')
      : t('profile.temporary_clone');
    els.voice.appendChild(tempOption);
  }
  state.voices.forEach(voice => {
    const option = document.createElement('option');
    option.value = voice;
    option.textContent = displayVoiceName(voice);
    option.title = modelSupportsProfiles() ? t('studio.voices.id_title', { voice_id: voice }) : '';
    els.voice.appendChild(option);
  });
  if (!state.voices.includes(state.selectedVoice)) {
    state.selectedVoice = modelSupportsProfiles() || hasRecordingChoice() ? '' : (state.voices[0] || '');
  }
  els.voice.value = state.selectedVoice;
}

function renderVoiceTabs() {
  els.voiceTabs.innerHTML = '';
  const visible = groups.filter(group => !group.requiresMatch || state.voices.some(group.match));
  if (!visible.some(group => group.id === state.activeFilter)) state.activeFilter = 'all';
  visible.forEach(group => {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = group.id === state.activeFilter ? 'active' : '';
    button.textContent = `${t(group.labelKey)} ${state.voices.filter(group.match).length}`;
    button.addEventListener('click', () => {
      state.activeFilter = group.id;
      renderVoices();
    });
    els.voiceTabs.appendChild(button);
  });
}

function renderVoices() {
  renderVoiceTabs();
  const list = matchingVoices();
  els.voiceList.innerHTML = '';
  list.forEach(voice => {
    const item = document.createElement('button');
    item.type = 'button';
    item.className = `voice-item ${voice === state.selectedVoice ? 'active' : ''}`;
    const text = document.createElement('span');
    const name = document.createElement('span');
    name.className = 'voice-name';
    name.textContent = displayVoiceName(voice);
    const kind = document.createElement('span');
    kind.className = 'voice-kind';
    kind.textContent = voiceKind(voice);
    const fav = document.createElement('span');
    fav.className = 'voice-fav';
    fav.textContent = state.favorites.includes(voice) ? '★' : '';
    text.append(name, kind);
    item.append(text, fav);
    item.addEventListener('click', () => {
      if (modelSupportsProfiles()) {
        voiceProfileController?.selectVoice(voice);
        return;
      }
      state.selectedVoice = voice;
      els.voice.value = voice;
      applyStreamToggleState();
      renderVoices();
      renderFavorite();
    });
    els.voiceList.appendChild(item);
  });
  if (!list.length) {
    const empty = document.createElement('div');
    empty.className = 'request-log-item';
    empty.textContent = t('voices.none');
    els.voiceList.appendChild(empty);
  }
  renderFavorite();
}

function renderFavorite() {
  const active = state.favorites.includes(state.selectedVoice);
  els.favoriteBtn.textContent = active ? t('voices.favorited') : t('voices.favorite');
}

function addRecent(voice) {
  if (!voice) return;
  state.recent = [voice, ...state.recent.filter(item => item !== voice)].slice(0, 8);
  writeList('angevoice.recentVoices.v2', state.recent);
}

function toggleFavorite() {
  const voice = state.selectedVoice;
  if (!voice) return;
  if (state.favorites.includes(voice)) {
    state.favorites = state.favorites.filter(item => item !== voice);
  } else {
    state.favorites = [voice, ...state.favorites];
  }
  writeList('angevoice.favoriteVoices.v2', state.favorites);
  renderVoices();
}

function composeLimit(selection) {
  const limit = Number(bootstrap.maxTextLength) || 10000;
  return Math.min(limit, selection?.textLimit ?? Infinity);
}

function updateCounter() {
  const max = composeLimit(mingSelection());
  const count = Array.from(els.text.value.trim()).length;
  els.charCount.textContent = String(count);
  els.maxCount.textContent = String(max);
  document.querySelector('.counter').className = `counter ${count > max * 0.95 ? 'danger' : count > max * 0.8 ? 'warning' : ''}`;
}

function updateMetrics(stats = {}) {
  animateNumber(els.metricRequests, stats.requests_total);
  animateNumber(els.metricCache, stats.cache_items);
  if (state.catalogLoaded) animateNumber(els.metricVoices, state.voices.length);
  animateNumber(els.metricActive, stats.active_requests);
}

function animateNumber(el, value) {
  if (!Number.isFinite(value) || value < 0) return;
  const next = value;
  if (el.dataset.value === String(next)) return;
  el.dataset.value = String(next);
  el.animate?.([{ transform: 'translateY(4px)', opacity: 0.5 }, { transform: 'translateY(0)', opacity: 1 }], {
    duration: 180,
    easing: 'ease-out'
  });
  el.textContent = String(next);
}

let recentRequests = [];

function renderRequests(items) {
  // The server returns most recently updated first.
  recentRequests = items.slice(0, 5);
  const statuses = requestStatuses(t);
  els.requestLog.replaceChildren();
  recentRequests.forEach(item => {
    const row = document.createElement('div');
    row.className = 'request-log-item';
    const detail = document.createElement('span');
    const id = document.createElement('b');
    id.textContent = item.id || '-';
    const meta = document.createElement('span');
    meta.textContent = `${item.voice || ''} ${item.format || ''}`.trim();
    detail.append(id, document.createElement('br'), meta);
    const status = document.createElement('span');
    status.textContent = Object.hasOwn(statuses, item.status) ? statuses[item.status] : (item.status || '-');
    row.append(detail, status);
    els.requestLog.appendChild(row);
  });
}

function updatePresetVoices(voices, defaultVoice) {
  if (modelSupportsProfiles()) return;
  if (!Array.isArray(voices)) voices = [];
  const previousVoice = state.selectedVoice;
  const changed = voices.join('|') !== state.voices.join('|');
  state.voices = voices;
  if (!voices.includes(previousVoice) && !(hasRecordingChoice() && !previousVoice)) {
    state.selectedVoice = defaultVoice || voices[0] || '';
  }
  if (!changed && previousVoice === state.selectedVoice) return;
  renderVoiceSelect();
  renderVoices();
}

async function refreshServiceState() {
  const generation = ++serviceStateRefreshGeneration;
  const isCurrent = () => generation === serviceStateRefreshGeneration;
  let health;
  try {
    health = await fetch('/health').then(resp => resp.json());
    if (!isCurrent()) return;
    const needsKey = health.auth_required && !(state.token || state.hasCookieSession);
    const status = health.status;
    const connected = ['ok', 'idle'].includes(status);
    const healthLabel = () => needsKey ? t('studio.health.key_required')
      : connected ? t('studio.health.ready')
        : status === 'degraded' ? t('studio.health.degraded') : t('studio.health.loading');
    setHealth(connected && !needsKey ? 'ok' : '', healthLabel);
    updateMetrics({ cache_items: health.cache_items });
  } catch (_) {
    if (isCurrent()) setHealth('error', () => t('studio.health.offline'));
    return;
  }

  const catalogProtected = Boolean(health.catalog_protected);
  const hasSession = () => !state.authRejected && Boolean(state.token || state.hasCookieSession);
  const needsSession = bootstrap.authRequired && !hasSession();
  let models = catalogProtected || !Array.isArray(health.models) ? [] : health.models;
  let current = health.current_model || health.model?.id || '';
  // The cheap health snapshot omits runtime metadata. For loaded models, use
  // the catalog's observed provider, not the configured provider in /health.
  if ((!catalogProtected && !needsSession && models.some(model => model.loaded))
      || (catalogProtected && hasSession())) {
    try {
      const response = await apiFetch('/v1/models');
      if (response.ok) {
        const catalog = await response.json();
        if (Array.isArray(catalog.models) && catalog.models.length) {
          models = catalog.models;
          current = catalog.current_model;
        }
      }
    } catch (_) {
      // The public summary still shows a loaded model without claiming a device.
    }
  }
  if (!isCurrent()) return;
  if (!catalogProtected || hasSession()) updateModelData(models, current);
  if (bootstrap.authRequired && !hasSession()) return;

  try {
    const statsResp = await apiFetch('/stats');
    if (!isCurrent()) return;
    if (statsResp.status === 401) {
      void referenceRecorderController?.discard();
      sharedVoices.reset();
      state.authRejected = true;
      state.hasCookieSession = false;
      updateAccessButton();
      showErrorPresentation(localErrorPresentation(descriptor('studio.error.api_key_rotated')));
      return;
    }
    if (statsResp.ok) {
      const stats = await statsResp.json();
      if (isCurrent()) updateMetrics(stats);
    }
  } catch (_) {
    // 认证可能未启用，或指标接口暂不可用。
  }

  if (!isCurrent()) return;
  try {
    const requestsResp = await apiFetch('/requests');
    if (requestsResp.ok) {
      const data = await requestsResp.json();
      if (isCurrent() && Array.isArray(data.requests)) {
        renderRequests(data.requests);
        httpSynthesisController?.observeQueue(data.requests);
      }
    }
  } catch (_) {
    // 队列状态接口可能未启用。
  }
}

function referenceSnapshot(model, ming) {
  if (!modelSupportsVoiceClone(model)) return {
    promptAudioFile: null, promptText: '', supportsVoiceClone: false, supportsProfiles: false,
    requiresPromptText: false, requiresPromptAudio: false,
  };
  if (sharedVoices.value) return {
    promptAudioFile: null, promptText: '', supportsVoiceClone: true, supportsProfiles: true,
    requiresPromptText: false, requiresPromptAudio: false,
  };
  const reference = {
    promptAudioFile: hasRecordingChoice(model) && state.selectedVoice ? null : state.promptAudioFile,
    promptText: els.promptText.value.trim(),
    supportsVoiceClone: modelSupportsVoiceClone(model),
    supportsProfiles: modelSupportsProfiles(model),
    requiresPromptText: modelRequiresPromptText(model),
    requiresPromptAudio: modelRequiresPromptAudio(model),
  };
  if (!ming) return reference;
  return {
    ...reference,
    promptAudioFile: ming.clone ? reference.promptAudioFile : null,
    promptText: ming.requiresTranscript ? reference.promptText : '',
    supportsVoiceClone: ming.clone,
    requiresPromptText: ming.requiresTranscript,
    requiresPromptAudio: ming.clone,
  };
}

function synthesisInputs(text, voice, speed) {
  const model = currentModel();
  const ming = mingSelection();
  return Object.freeze({
    model: state.selectedModel,
    text,
    voice: sharedVoices.value || (ming ? '' : voice),
    speed,
    textNormalization: currentTextNormalization(),
    engineParams: Object.freeze({ ...(ming?.params || engineParameters.collect()) }),
    ...referenceSnapshot(model, ming),
    waking: modelNeedsWake(model),
  });
}

function httpSynthesisSnapshot(text, voice, speed, autoplay = true) {
  return Object.freeze({ ...synthesisInputs(text, voice, speed), autoplay });
}

function synthesizeHttp(text, voice, speed, autoplay = true) {
  if (!httpSynthesisController) {
    httpSynthesisController = createHttpSynthesisController({
      request: apiFetch,
      cancelRequest: cancelRequestById,
      readError,
      createRequestId: makeClientRequestId,
      callbacks: {
        onBusyChange: setBusy,
        onStart: () => {
          const retirement = streamSynthesisController.retirePlayer();
          if (retirement.completion) void retirement.completion;
          audioOutputController.beginResult();
        },
        onProgress: setTranslatedDescriptor,
        onAuthRequired: () => {
          void referenceRecorderController?.discard();
          sharedVoices.reset();
          state.hasCookieSession = false;
          state.authRejected = true;
          showErrorPresentation(localErrorPresentation(descriptor('studio.error.session_expired')));
          els.settingsDialog.showModal();
        },
        onRequestError: error => showPresentationError(
          error,
          descriptor('studio.error.generation_failed'),
        ),
        onBlob: (blob, { autoplay: shouldAutoplay }) => {
          audioOutputController.setBlob(blob, { autoplay: shouldAutoplay });
        },
        onRefresh: () => refreshForSynthesisOwner('http'),
      },
    });
  }
  claimSynthesisRefresh('http');
  return httpSynthesisController.start(httpSynthesisSnapshot(text, voice, speed, autoplay));
}

function readPromptAudioFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(reader.error || new Error());
    reader.onload = () => {
      const value = String(reader.result || '');
      resolve(value.includes(',') ? value.split(',', 2)[1] : value);
    };
    reader.readAsDataURL(file);
  });
}

function streamSynthesisSnapshot(text, voice, speed) {
  return Object.freeze({
    ...synthesisInputs(text, voice, Number(speed)),
    token: state.token,
    prebufferSeconds: currentModel()?.recommended_prebuffer_seconds,
  });
}

function initializeStreamSynthesis() {
  streamSynthesisController = createStreamSynthesisController({
    createSocket: () => {
      const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
      return new WebSocket(`${protocol}//${location.host}/ws/v1/tts`);
    },
    readPromptAudio: readPromptAudioFile,
    cancelRequest: cancelRequestById,
    createPlayer: callbacks => createStudioStreamPlayer(callbacks),
    callbacks: {
      onBusyChange: setBusy,
      onProgress: (copy, options = {}) => {
        const { isError = false, ...progressOptions } = options;
        setTranslatedDescriptor(copy, Boolean(isError), progressOptions);
      },
      onOutputBegin: () => audioOutputController.beginResult(),
      onBlob: (blob, options) => audioOutputController.setBlob(blob, options),
      onServerError: payload => {
        showErrorPresentation(userFacingErrorPresentation(
          payload,
          descriptor('studio.error.stream_synthesis_failed'),
          {
            rawFallback: USER_ERROR_MESSAGES.NO_SYNTHESIZABLE_TEXT,
          },
        ));
      },
      onPlaybackError: error => {
        showErrorPresentation(userFacingErrorPresentation(
          error,
          descriptor('studio.error.stream_playback_failed'),
        ));
      },
      onSocketError: () => showErrorPresentation(
        localErrorPresentation(descriptor('studio.error.websocket_failed')),
      ),
      onPromptReadError: () => showErrorPresentation(
        localErrorPresentation(descriptor('studio.error.reference_audio_read_failed')),
      ),
      onSessionInvalid: () => {
        void referenceRecorderController?.discard();
        sharedVoices.reset();
        state.hasCookieSession = false;
        state.authRejected = true;
        showErrorPresentation(localErrorPresentation(descriptor('studio.error.session_expired')));
        els.settingsDialog.showModal();
      },
      onRefresh: () => refreshForSynthesisOwner('stream'),
      onStateChange: updateButtons,
    },
  });
}

function synthesizeStream(text, voice, speed) {
  claimSynthesisRefresh('stream');
  return streamSynthesisController.start(streamSynthesisSnapshot(text, voice, speed));
}

async function readError(response) {
  return errorPresentationPolicy.readResponseError(response, {
    fallback: descriptor('studio.error.request_failed'),
    rawFallback: DEFAULT_RAW_BACKEND_FALLBACK,
  });
}

async function readErrorText(response) {
  const presentation = await readError(response);
  return isTranslationDescriptor(presentation.value)
    ? translateDescriptor(presentation.value)
    : presentation.value;
}

async function stopCurrent() {
  const interrupted = httpSynthesisController?.active || streamSynthesisController.active;
  audioOutputController.stopPlayback();
  const httpStop = httpSynthesisController?.stop();
  if (httpStop?.completion) void httpStop.completion;
  const streamStop = streamSynthesisController.stop();
  if (streamStop.completion) void streamStop.completion;
  if (interrupted) setTranslatedProgress('studio.synthesis.stop_requested', null, false, { kind: 'warning' });
  else setTranslatedProgress('studio.synthesis.stopped', null, false, { kind: 'warning' });
  updateButtons();
}

function downloadAudio() {
  const lastResult = audioOutputController.downloadableBlob;
  if (!lastResult) return;
  audioOutputController.download({
    blob: lastResult,
    filename: `angevoice_${new Date().toISOString().replace(/[:.]/g, '-')}.wav`,
  });
}

function bindSpotlights() {
  document.querySelectorAll('.spotlight').forEach(card => {
    card.addEventListener('pointermove', event => {
      const rect = card.getBoundingClientRect();
      card.style.setProperty('--spotlight-x', `${event.clientX - rect.left}px`);
      card.style.setProperty('--spotlight-y', `${event.clientY - rect.top}px`);
    });
  });
}

async function saveAccessToken(token) {
  if (!token) {
    setTranslatedProgress('studio.session.token_required', null, true);
    return;
  }
  try {
    await createApiSession(token);
    void referenceRecorderController?.discard();
    sharedVoices.reset();
    state.token = '';
    state.authRejected = false;
    state.hasCookieSession = true;
    updateAccessButton();
    if (!state.catalogLoaded) renderModelSelect();
    els.tokenInput.value = '';
    clearLegacyToken();
    els.settingsDialog.close();
    setTranslatedProgress('studio.session.saved');
    refreshServiceState();
  } catch (err) {
    showPresentationError(err, descriptor('studio.error.session_save_failed'));
  }
}

async function removeAccessToken() {
  void referenceRecorderController?.discard();
  try {
    await clearApiSession();
    void referenceRecorderController?.discard();
    sharedVoices.reset();
  } catch (error) {
    showErrorPresentation(error?.presentation || localErrorPresentation(descriptor('studio.error.session_remove_failed')));
    return;
  }
  state.token = '';
  state.authRejected = false;
  state.hasCookieSession = false;
  updateAccessButton();
  els.tokenInput.value = '';
  clearLegacyToken();
  setTranslatedProgress('studio.session.removed');
  refreshServiceState();
}

function bindEvents() {
  els.form.addEventListener('change', event => {
    if (event.target.name === 'ming-task' || event.target === els.mingBackgroundType) {
      // applyModelUi releases the microphone only when leaving a compatible clone task.
      applyModelUi();
      updateButtons();
    }
  });
  window.addEventListener('pagehide', event => {
    void referenceRecorderController?.discard();
    if (!event.persisted) sharedVoices.dispose();
    if (!event.persisted) referenceAudioPreviewController?.dispose();
    if (!event.persisted) httpSynthesisController?.dispose();
    if (!event.persisted) audioOutputController?.dispose();
    if (!event.persisted) streamSynthesisController?.dispose();
  });
  els.form.addEventListener('submit', async event => {
    event.preventDefault();
    // WebSocket remains single-owner; an active HTTP operation may be replaced.
    if (state.busy && !httpSynthesisController?.active) return;
    const text = els.text.value.trim();
    const ming = mingSelection();
    if (ming?.task === 'sound' && omniControls.converting()) {
      setTranslatedProgress('ming.sound_busy');
      return;
    }
    // Native maxlength counts UTF-16 units and silently truncates pasted drafts.
    if (Array.from(text).length > composeLimit(ming)) {
      setTranslatedProgress('studio.compose.too_long', { limit: composeLimit(ming) }, true);
      els.text.focus();
      return;
    }
    if (ming?.mixed && !ming.params.omni_background) {
      els.mingScene.open = true;
      setTranslatedProgress('ming.background_required', null, true);
      els.mingBackground.focus();
      return;
    }
    if (!text) {
      setTranslatedProgress('studio.compose.text_required', null, true);
      els.text.focus();
      return;
    }
    if (!omniControls.validate(name => setTranslatedProgress('ming.invalid_field', { name }, true))) return;
    if (!ensureSynthesisReady()) {
      return;
    }
    state.selectedVoice = els.voice.value;
    if (!sharedVoices.value) addRecent(state.selectedVoice);
    renderVoices();
    if (streamSynthesisController.active || (httpSynthesisController?.active && els.streamToggle.checked)) {
      await stopCurrent();
    }
    const speed = currentModelSpeedValue();
    if (els.streamToggle.checked && !els.streamToggle.disabled && ming?.transport !== 'offline') {
      await synthesizeStream(text, state.selectedVoice, speed);
    } else {
      synthesizeHttp(text, state.selectedVoice, speed, true);
    }
  });

  els.previewBtn.addEventListener('click', () => {
    if (state.busy && !httpSynthesisController?.active) return;
    if (!ensureSynthesisReady()) {
      return;
    }
    state.selectedVoice = els.voice.value;
    if (!sharedVoices.value) addRecent(state.selectedVoice);
    synthesizeHttp(t('studio.preview.default_text'), state.selectedVoice, currentModelSpeedValue(), true);
  });
  els.stopBtn.addEventListener('click', stopCurrent);
  els.clearBtn.addEventListener('click', () => {
    els.text.value = '';
    omniControls.sourceChanged();
    updateDraft('');
    updateCounter();
  });
  els.downloadBtn.addEventListener('click', downloadAudio);
  els.favoriteBtn.addEventListener('click', toggleFavorite);
  els.model?.addEventListener('change', event => {
    selectModel(event.target.value);
  });
  els.voice.addEventListener('change', () => {
    if (modelSupportsProfiles()) {
      voiceProfileController?.selectVoice(els.voice.value);
      return;
    }
    state.selectedVoice = els.voice.value;
    applyStreamToggleState();
    renderVoices();
  });
  document.getElementById('profile-manage').addEventListener('click', () => {
    setZipVoiceExpanded(true);
    els.zipvoiceDetails.scrollIntoView({ block: 'center' });
    (state.selectedVoice ? els.zipvoiceProfileName : els.zipvoiceProfileId).focus({ preventScroll: true });
  });
  els.zipvoiceToggle?.addEventListener('click', () => setZipVoiceExpanded(!state.zipvoiceExpanded));
  els.voiceSearch.addEventListener('input', renderVoices);
  els.promptAudio?.addEventListener('change', () => {
    void referenceRecorderController?.discard();
    const file = els.promptAudio.files?.[0] || null;
    if (file && modelSupportsProfiles()) {
      selectZipVoiceTemporaryReference();
    }
    setPromptAudioFile(file);
  });
  document.getElementById('reference-jump').addEventListener('click', () => {
    els.promptAudioPicker.focus({ preventScroll: true });
    els.promptAudioPicker.scrollIntoView({ block: 'center' });
  });
  els.promptAudioPicker?.addEventListener('click', () => els.promptAudio?.click());
  els.recordReference?.addEventListener('click', () => referenceRecorderController?.start());
  els.stopRecordReference?.addEventListener('click', () => referenceRecorderController?.stop());
  els.clearPromptAudio?.addEventListener('click', () => {
    void referenceRecorderController?.discard();
    setPromptAudioFile(null);
    if (els.promptAudio) {
      els.promptAudio.value = '';
    }
  });
  els.speed.addEventListener('input', () => {
    els.speedValue.textContent = Number(els.speed.value).toFixed(1);
  });
  els.textNormalization?.addEventListener('change', () => {
    state.textNormalization = currentTextNormalization();
    savePreference('angevoice.textNormalization.v1', state.textNormalization);
  });
  els.text.addEventListener('input', () => {
    updateDraft(els.text.value);
    updateCounter();
  });
  els.themeBtn.addEventListener('click', () => {
    applyTheme(state.theme === 'dark' ? 'light' : 'dark');
  });
  els.metricsToggle.addEventListener('click', () => {
    setMetricsCollapsed(!state.metricsCollapsed);
  });
  bindAccessDialog(els, { save: saveAccessToken, remove: removeAccessToken });
  document.addEventListener('angevoice:locale-changed', () => {
    localizeTransientCopy();
    renderRequests(recentRequests);
    if (!state.composeTextEdited) {
      els.text.value = t('studio.compose.default_text');
      updateCounter();
    }
    setMetricsCollapsed(state.metricsCollapsed);
    setZipVoiceExpanded(state.zipvoiceExpanded);
    voiceProfileController?.renderCopy();
    renderModelSelect();
    renderVoiceTabs();
    renderVoices();
    renderFavorite();
    updateButtons();
  });
}

function init() {
  document.querySelectorAll('[data-admin-only]').forEach(element => {
    element.hidden = !bootstrap.adminEnabled;
  });
  document.getElementById('settings-ask-admin').hidden = Boolean(bootstrap.adminEnabled);
  if (Number(bootstrap.defaultSpeed)) {
    els.speed.value = String(bootstrap.defaultSpeed);
    els.speedValue.textContent = Number(bootstrap.defaultSpeed).toFixed(1);
  }
  if (els.textNormalization) {
    els.textNormalization.value = currentTextNormalization();
  }
  let draft = '';
  try {
    draft = sessionStorage.getItem(draftKey) || '';
  } catch (_) {
    // A blocked session store still allows using the built-in example.
  }
  state.composeTextEdited = Boolean(draft);
  els.text.value = draft || t('studio.compose.default_text');
  initializeAudioOutput();
  initializeStreamSynthesis();
  initializeReferenceAudioPreview();
  initializeReferenceAudioFileChooser();
  initializeReferenceRecorder();
  applyStreamToggleState();
  applyTheme(state.theme);
  setMetricsCollapsed(state.metricsCollapsed);
  renderModelSelect();
  renderVoiceSelect();
  renderVoices();
  updateCounter();
  updateButtons();
  bindSpotlights();
  bindEvents();
  refreshServiceState();
  setInterval(refreshServiceState, 8000);
  finishBoot();
}

init();
