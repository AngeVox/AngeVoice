import { renderTranslationTemplate, translate as t } from './common/i18n.js';
import { requestStatuses } from './common/request-status.js';
import { numericError, recordDraft, savedConfigBaseline } from './admin/config-draft.js';
import { renderCpuLimit } from './admin/resource-limits.js';
import { createResourceRefresh } from './admin/resource-refresh.js';
import {
  configPresentation,
  escapeHtml,
  healthPresentation,
  metricsHtml,
  miBToBytes,
  modelsHtml,
  profilesPresentation,
  qualityHtml,
  requestsHtml,
  securityPresentation,
} from './admin/presentation.js';

let lastData = null;
let lastConfigPayload = null;
const configDraft = new Map();
let configSaveInProgress = false;
let restartPending = false;
let lastUpdateData = null;
let updateCheckInProgress = false;
let apiKeyDisplayMode = 'summary';
let credentialFeedbackState = null;
const credentialPendingState = 'pending';
const credentialSuccessState = 'success';
const credentialErrorState = 'error';
let activeGroup = 'kokoro';
let activeAdminTab = location.hash === '#security' ? 'security' : 'overview';
const adminSubtabs = {
  config: [
    { key: 'config.runtime', labelKey: 'subnav.config.runtime' },
    { key: 'config.resources', labelKey: 'subnav.config.resources' },
    { key: 'config.text', labelKey: 'nav.config.text' },
    { key: 'config.quality', labelKey: 'subnav.config.quality' },
    { key: 'config.audio', labelKey: 'config.group.audio.label' },
    { key: 'config.service', labelKey: 'config.group.service.label' },
  ],
  security: [
    { key: 'security.auth', labelKey: 'subnav.security.auth' },
    { key: 'security.access', labelKey: 'config.group.security.label' },
    { key: 'security.deploy', labelKey: 'subnav.security.deploy' },
  ],
  api: [
    { key: 'api.diagnostics', labelKey: 'subnav.api.diagnostics' },
    { key: 'api.raw', labelKey: 'subnav.api.raw' },
  ],
};
const activeSubtab = { config: 'config.runtime', security: 'security.auth', api: 'api.diagnostics' };

function currentAdminPresentationCopy() {
  const weightPath = ({weights_env}) => t('presentation.asset_setup_weights', {name: weights_env});
  return {
    healthOk: t('presentation.health_ok'),
    healthErrors: count => t('presentation.health_errors', { count }),
    metricCurrentModel: t('presentation.metric_current_model'),
    metricLoaded: t('presentation.metric_loaded'),
    metricActiveRequests: t('presentation.metric_active_requests'),
    metricCache: t('presentation.metric_cache'),
    metricSuccessFailure: t('presentation.metric_success_failure'),
    metricAverageTime: t('presentation.metric_average_time'),
    metricMaxSilence: t('presentation.metric_max_silence'),
    metricClipRatio: t('presentation.metric_clip_ratio'),
    providerFallbackCpu: t('presentation.provider_fallback_cpu'),
    modelError: t('presentation.model_error'),
    modelLoaded: t('presentation.model_loaded'),
    modelSleepingOnDemand: t('presentation.model_sleeping_on_demand'),
    modelSleeping: t('presentation.model_sleeping'),
    modelUnloaded: t('presentation.model_unloaded'),
    modelUnavailable: t('presentation.model_unavailable'),
    assetIssues: {
      invalid_provider: t('presentation.asset_invalid_provider'),
      cpu_only_profile: t('presentation.asset_cpu_only_profile'),
      missing_model_spec: t('presentation.asset_missing_spec'),
      missing_library: t('presentation.asset_missing_library'),
      missing_weights: t('presentation.asset_missing_weights'),
      wrong_weight_size: t('presentation.asset_wrong_weight_size'),
      asset_access_failed: t('presentation.asset_access_failed'),
      zipvoice_assets_offline: t('error.zipvoice_assets_offline'),
    },
    assetSetup: {
      install: t('action.install_weights'),
      running: t('presentation.weight_running'),
      destination: t('presentation.weight_destination'),
      failed: t('presentation.weight_failed'),
      steps: {
        invalid_provider: ({provider_env}) => t('presentation.asset_setup_provider', {name: provider_env}),
        cpu_only_profile: ({provider_env}) => t('presentation.asset_setup_cpu', {name: provider_env}),
        missing_model_spec: ({spec_env}) => t('presentation.asset_setup_spec', {name: spec_env}),
        missing_library: ({library_env}) => t('presentation.asset_setup_library', {name: library_env}),
        missing_weights: weightPath,
        wrong_weight_size: ({weights_env}, format) => format
          ? t('presentation.asset_setup_new_weights', {name: weights_env, format})
          : weightPath({weights_env}),
      },
      location: t('presentation.asset_setup_run'),
      offline: t('presentation.asset_setup_offline'),
      download: (format) => format
        ? t('presentation.asset_setup_download_format', {format})
        : t('presentation.asset_setup_download'),
      manualOnly: t('presentation.asset_setup_manual_only'),
      bundleInstall: t('presentation.asset_setup_bundle_install'),
      providers: {
        huggingface: t('presentation.asset_source_huggingface'),
        modelscope: t('presentation.asset_source_modelscope'),
      },
    },
    processIsolated: t('presentation.process_isolated'),
    worker: t('presentation.worker'),
    workerOnline: t('presentation.worker_online'),
    workerExited: t('presentation.worker_exited'),
    threadLocalMemory: t('presentation.thread_local_memory'),
    current: t('presentation.current'),
    cache: t('presentation.cache'),
    cacheOccupied: t('presentation.cache_occupied'),
    empty: t('presentation.empty'),
    modes: t('presentation.modes'),
    modeLabels: {
      preset_voice: t('presentation.mode_preset_voice'),
      voice_clone: t('presentation.mode_voice_clone'),
      saved_voice_profile: t('presentation.mode_saved_voice_profile'),
      voice_design: t('presentation.mode_voice_design'),
      music_generation: t('presentation.mode_music_generation'),
      sound_generation: t('presentation.mode_sound_generation'),
      background_mix: t('presentation.mode_background_mix'),
    },
    longSilence: t('presentation.long_silence'),
    timeout: t('presentation.timeout'),
    pendingRebuild: t('presentation.pending_rebuild'),
    memoryReclaimable: t('presentation.memory_reclaimable'),
    lowVram: t('presentation.low_vram'),
    vramNormal: t('presentation.vram_normal'),
    fallbackReason: t('presentation.fallback_reason'),
    load: t('action.load'),
    switch: t('action.switch'),
    unload: t('action.unload'),
    forceStop: t('action.force_stop'),
    checkAssets: t('action.check_assets'),
    repairAssets: t('action.repair_assets'),
    emptyModels: t('presentation.empty_models'),
    restart: t('presentation.restart'),
    rebuild: t('presentation.rebuild'),
    immediate: t('presentation.immediate'),
    byteFieldHint: t('presentation.byte_field_hint'),
    enabled: t('presentation.enabled'),
    disabled: t('presentation.disabled'),
    keyUnavailable: t('api_key.unavailable'),
    autoGenerated: t('presentation.auto_generated'),
    manualOrEnvironment: t('presentation.manual_or_environment'),
    apiKeyStatus: (state, source, preview) => t('presentation.api_key_status', { state, source, preview }),
    publicModelList: t('presentation.public_model_list'),
    trustProxyIp: t('presentation.trust_proxy_ip'),
    downloadSource: t('presentation.download_source'),
    configFile: t('presentation.config_file'),
    persistentOverrides: t('presentation.persistent_overrides'),
    adminCredentialSource: t('presentation.admin_credential_source'),
    credentialPersistence: t('presentation.credential_persistence'),
    yes: t('presentation.yes'),
    no: t('presentation.no'),
    none: t('presentation.none'),
    itemCount: count => t('presentation.item_count', { count }),
    hashSaved: t('presentation.hash_saved'),
    notSaved: t('presentation.not_saved'),
    vramRemaining: t('presentation.vram_remaining'),
    vramMode: t('presentation.vram_mode'),
    lowVramProtection: t('presentation.low_vram_protection'),
    decodeProtection: t('presentation.decode_protection'),
    normal: t('presentation.normal'),
    notMeasured: t('presentation.not_measured'),
    maxSilence: t('presentation.max_silence'),
    silenceRatio: t('presentation.silence_ratio'),
    clipping: t('presentation.clipping'),
    repairedImpulses: t('presentation.repaired_impulses'),
    peak: t('presentation.peak'),
    characters: t('presentation.characters'),
    emptyRequests: t('presentation.empty_requests'),
    requestStatuses: requestStatuses(t),
  };
}

const $ = id => document.getElementById(id);

async function api(path, options = {}) {
  const res = await fetch(path, options);
  if (!res.ok) {
    const body = await res.text();
    let message = body;
    try {
      const payload = JSON.parse(body);
      const detail = payload.detail;
      switch (detail?.code) {
        case 'weight_download_unavailable': message = t('error.weight_unavailable'); break;
        case 'zipvoice_assets_offline': message = t('error.zipvoice_assets_offline'); break;
        case 'browser_origin_forbidden': message = t('error.browser_origin_forbidden'); break;
        case 'invalid_config_value': message = t('error.invalid_config_value'); break;
        case 'invalid_config_profile': message = t('error.invalid_config_profile'); break;
        case 'startup_preload_unavailable': message = t('error.startup_preload_unavailable', {model: detail.model}); break;
        default: message = detail?.message || (typeof detail === 'string' ? detail : body);
      }
    } catch (_) { /* Preserve non-JSON transport errors. */ }
    throw new Error(message);
  }
  return await res.json();
}

function toast(message, isError = false) {
  const el = $('admin-toast');
  el.textContent = message;
  el.classList.toggle('error', Boolean(isError));
  el.classList.add('show');
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => el.classList.remove('show'), 2400);
}

function renderAdminTab() {
  document.querySelectorAll('[data-admin-panel]').forEach(panel => {
    panel.classList.toggle('hidden-panel', panel.dataset.adminPanel !== activeAdminTab);
  });
  document.querySelectorAll('[data-admin-tab]').forEach(btn => {
    const selected = btn.dataset.adminTab === activeAdminTab;
    btn.classList.toggle('active', selected);
    btn.setAttribute('aria-pressed', String(selected));
  });
  renderAdminSubnav();
}

function renderAdminSubnav() {
  const holder = $('admin-subnav');
  const tabs = adminSubtabs[activeAdminTab] || [];
  if (!tabs.length) {
    holder.innerHTML = '';
    holder.classList.remove('show');
    // 不要移除所有 subpanel 的 hidden-panel，否则会把其他 tab 的面板全部显示出来
    return;
  }
  const focusedTab = document.activeElement?.dataset.adminSubtab;
  holder.classList.add('show');
  holder.innerHTML = tabs.map(tab => {
    const selected = activeSubtab[activeAdminTab] === tab.key;
    return `<button class="admin-subnav-btn ${selected ? 'active' : ''}" aria-pressed="${selected}" data-admin-subtab="${escapeHtml(tab.key)}" type="button">${escapeHtml(t(tab.labelKey))}</button>`;
  }).join('');
  Array.from(holder.children).find(btn => btn.dataset.adminSubtab === focusedTab)?.focus();
  document.querySelectorAll('[data-admin-subpanel]').forEach(el => {
    const key = el.dataset.adminSubpanel;
    if (!key.startsWith(`${activeAdminTab}.`)) return;
    el.classList.toggle('hidden-panel', key !== activeSubtab[activeAdminTab]);
  });
}

function renderHealth(models) {
  const pill = $('admin-health-pill');
  const presentation = healthPresentation(models, currentAdminPresentationCopy());
  pill.classList.toggle('ok', presentation.ok);
  pill.classList.toggle('error', presentation.error);
  pill.querySelector('b').textContent = presentation.label;
}

function renderUpdate(data = {}) {
  lastUpdateData = data;
  const card = $('update-card');
  const message = $('update-message');
  const link = $('update-release-link');
  const btn = $('check-update-btn');
  if (!card || !message || !link) return;
  const current = data.current_version || '-';
  if (btn) {
    btn.disabled = updateCheckInProgress;
    btn.textContent = updateCheckInProgress ? t('update.checking') : t('action.check_update');
  }
  card.classList.toggle('available', Boolean(data.update_available));
  if (updateCheckInProgress) {
    message.textContent = t('update.checking');
  } else if (!data.enabled) {
    message.textContent = t('update.disabled', { current });
  } else if (data.update_available) {
    message.textContent = t('update.available', { latest: data.latest_version, current });
  } else if (data.checked && data.error) {
    message.textContent = t('update.error', { current, error: data.error });
  } else if (data.checked) {
    message.textContent = t('update.up_to_date', { current });
  } else {
    message.textContent = t('update.not_checked', { current });
  }
  if (data.release_url) {
    link.href = data.release_url;
    link.classList.remove('hidden-panel');
  } else {
    link.removeAttribute('href');
    link.classList.add('hidden-panel');
  }
}

async function checkUpdate({ force = false, silent = false } = {}) {
  updateCheckInProgress = true;
  renderUpdate(lastUpdateData || {});
  try {
    const data = await api(`/admin/api/update/check?force=${force ? 'true' : 'false'}`, { method: 'POST' });
    renderUpdate(data);
    if (!silent && data.update_available) toast(t('toast.update_available', { version: data.latest_version }));
    if (!silent && data.error) toast(data.error, true);
  } catch (err) {
    if (!silent) toast(t('toast.update_check_failed', { message: err.message }), true);
  } finally {
    updateCheckInProgress = false;
    renderUpdate(lastUpdateData || {});
  }
}

function renderMetrics(data) {
  const models = data.models || [];
  $('admin-metrics').innerHTML = metricsHtml(data, currentAdminPresentationCopy());
  renderHealth(models);
  const current = models.find(model => model.id === data.current_model);
  const label = !current || current.available === false || current.healthy === false
    ? t('overview.model_unavailable')
    : current.loaded ? t('overview.model_loaded') : t('overview.model_on_demand');
  $('admin-model-readiness').textContent = label;
}

function renderConfigFeedback() {
  const feedback = $('admin-config-feedback');
  const notices = [];
  if (configDraft.size) notices.push(t('config.draft_count', { count: configDraft.size }));
  if (restartPending && configRefresh.state.phase === 'ready') notices.push(t('config.restart_pending'));
  feedback.hidden = !notices.length;
  const text = notices.join(' · ');
  if (feedback.textContent !== text) feedback.textContent = text;
}

function renderModels(data) {
  $('models-body').innerHTML = modelsHtml(data, currentAdminPresentationCopy());
}

function renderRuntimeConfigNote(payload) {
  const runtime = payload.runtime_config || {};
  const note = $('runtime-config-note');
  if (note) {
    const count = Number(runtime.field_count || 0);
    if (runtime.exists) {
      const countNode = document.createElement('b');
      countNode.textContent = String(count);
      renderTranslationTemplate(note, 'config.runtime.has_overrides', { count: countNode });
    } else {
      note.textContent = t('config.runtime.no_overrides');
    }
    note.classList.toggle('warn', runtime.exists && count > 0);
  }
}

function currentRemainingAdminMetadataCopy() {
  return {
    fields: {
      default_speed: {
        label: t('config.field.default_speed.label'),
        help: t('config.field.default_speed.help'),
      },
      segment_length: {
        label: t('config.field.segment_length.label'),
        help: t('config.field.segment_length.help'),
      },
      moss_segment_length: {
        label: t('config.field.moss_segment_length.label'),
        help: t('config.field.moss_segment_length.help'),
      },
      moss_voice_clone_max_text_tokens: {
        label: t('config.field.moss_voice_clone_max_text_tokens.label'),
      },
      moss_max_new_frames: {
        label: t('config.field.moss_max_new_frames.label'),
      },
      moss_max_silence_ms: {
        label: t('config.field.moss_max_silence_ms.label'),
        help: t('config.field.moss_max_silence_ms.help'),
      },
      moss_crossfade_ms: {
        label: t('config.field.moss_crossfade_ms.label'),
      },
      moss_segment_pause_ms: {
        label: t('config.field.moss_segment_pause_ms.label'),
      },
      moss_runtime_pause_max_ms: {
        label: t('config.field.moss_runtime_pause_max_ms.label'),
      },
      moss_output_target_peak: {
        label: t('config.field.moss_output_target_peak.label'),
      },
      moss_output_gain: {
        label: t('config.field.moss_output_gain.label'),
      },
      moss_audio_polish_enabled: {
        label: t('config.field.moss_audio_polish_enabled.label'),
      },
      moss_trim_silence_enabled: {
        label: t('config.field.moss_trim_silence_enabled.label'),
      },
      moss_mixed_english_policy: {
        label: t('config.field.moss_mixed_english_policy.label'),
        help: t('config.field.moss_mixed_english_policy.help'),
        choices: {
          translate: t('config.field.moss_mixed_english_policy.choice.translate'),
          preserve: t('config.field.moss_mixed_english_policy.choice.preserve'),
          spell: t('config.field.moss_mixed_english_policy.choice.spell'),
        },
      },
      moss_realtime_streaming_decode: {
        label: t('config.field.moss_realtime_streaming_decode.label'),
        help: t('config.field.moss_realtime_streaming_decode.help'),
      },
      stream_chunk_seconds: {
        label: t('config.field.stream_chunk_seconds.label'),
      },
      stream_prebuffer_seconds: {
        label: t('config.field.stream_prebuffer_seconds.label'),
      },
      kokoro_process_isolation_enabled: {
        label: t('config.field.kokoro_process_isolation_enabled.label'),
        help: t('config.field.kokoro_process_isolation_enabled.help'),
      },
      moss_stream_chunk_seconds: {
        label: t('config.field.moss_stream_chunk_seconds.label'),
      },
      moss_stream_prebuffer_seconds: {
        label: t('config.field.moss_stream_prebuffer_seconds.label'),
        help: t('config.field.moss_stream_prebuffer_seconds.help'),
      },
      moss_stream_queue_max_items: {
        label: t('config.field.moss_stream_queue_max_items.label'),
      },
      cpu_limit_percent: {
        label: t('config.field.cpu_limit_percent.label'),
        help: t('config.field.cpu_limit_percent.help'),
      },
      max_concurrent_requests: {
        label: t('config.field.max_concurrent_requests.label'),
      },
      request_timeout_seconds: {
        label: t('config.field.request_timeout_seconds.label'),
        help: t('config.field.request_timeout_seconds.help'),
      },
      model_idle_timeout_seconds: {
        label: t('config.field.model_idle_timeout_seconds.label'),
      },
      model_idle_check_interval: {
        label: t('config.field.model_idle_check_interval.label'),
      },
      model_idle_unload_current: {
        label: t('config.field.model_idle_unload_current.label'),
      },
      restart_after_idle_unload_enabled: {
        label: t('config.field.restart_after_idle_unload_enabled.label'),
        help: t('config.field.restart_after_idle_unload_enabled.help'),
      },
      restart_after_idle_unload_delay_seconds: {
        label: t('config.field.restart_after_idle_unload_delay_seconds.label'),
        help: t('config.field.restart_after_idle_unload_delay_seconds.help'),
      },
      restart_after_idle_unload_cooldown_seconds: {
        label: t('config.field.restart_after_idle_unload_cooldown_seconds.label'),
        help: t('config.field.restart_after_idle_unload_cooldown_seconds.help'),
      },
      restart_after_idle_unload_exit_code: {
        label: t('config.field.restart_after_idle_unload_exit_code.label'),
        help: t('config.field.restart_after_idle_unload_exit_code.help'),
      },
      startup_preload_enabled: {
        label: t('config.field.startup_preload_enabled.label'),
        help: t('config.field.startup_preload_enabled.help'),
      },
      startup_preload_model: {
        label: t('config.field.startup_preload_model.label'),
        help: t('config.field.startup_preload_model.help'),
        choices: {
          kokoro: t('config.field.startup_preload_model.choice.kokoro'),
          moss: t('config.field.startup_preload_model.choice.moss'),
          zipvoice: t('config.field.startup_preload_model.choice.zipvoice'),
        },
      },
      engine_process_kill_grace_seconds: {
        label: t('config.field.engine_process_kill_grace_seconds.label'),
        help: t('config.field.engine_process_kill_grace_seconds.help'),
      },
      cache_max_items: {
        label: t('config.field.cache_max_items.label'),
      },
      cache_max_bytes: {
        label: t('config.field.cache_max_bytes.label'),
        help: t('config.field.cache_max_bytes.help'),
      },
      cache_skip_text_over_chars: {
        label: t('config.field.cache_skip_text_over_chars.label'),
        help: t('config.field.cache_skip_text_over_chars.help'),
      },
      cache_skip_audio_over_bytes: {
        label: t('config.field.cache_skip_audio_over_bytes.label'),
        help: t('config.field.cache_skip_audio_over_bytes.help'),
      },
      save_outputs: {
        label: t('config.field.save_outputs.label'),
      },
      ffmpeg_enabled: {
        label: t('config.field.ffmpeg_enabled.label'),
        help: t('config.field.ffmpeg_enabled.help'),
      },
      ffmpeg_binary: {
        label: t('config.field.ffmpeg_binary.label'),
        help: t('config.field.ffmpeg_binary.help'),
      },
      mp3_bitrate: {
        label: t('config.field.mp3_bitrate.label'),
        help: t('config.field.mp3_bitrate.help'),
      },
      audio_opus_bitrate: {
        label: t('config.field.audio_opus_bitrate.label'),
        help: t('config.field.audio_opus_bitrate.help'),
      },
      audio_aac_bitrate: {
        label: t('config.field.audio_aac_bitrate.label'),
        help: t('config.field.audio_aac_bitrate.help'),
      },
      ffmpeg_timeout_seconds: {
        label: t('config.field.ffmpeg_timeout_seconds.label'),
      },
      output_max_files: {
        label: t('config.field.output_max_files.label'),
      },
      moss_vram_guard_enabled: {
        label: t('config.field.moss_vram_guard_enabled.label'),
        help: t('config.field.moss_vram_guard_enabled.help'),
      },
      moss_vram_safe_free_mb: {
        label: t('config.field.moss_vram_safe_free_mb.label'),
      },
      moss_vram_critical_free_mb: {
        label: t('config.field.moss_vram_critical_free_mb.label'),
      },
      moss_low_vram_segment_length: {
        label: t('config.field.moss_low_vram_segment_length.label'),
      },
      moss_low_vram_max_new_frames: {
        label: t('config.field.moss_low_vram_max_new_frames.label'),
      },
      moss_low_vram_text_tokens: {
        label: t('config.field.moss_low_vram_text_tokens.label'),
      },
      moss_disable_full_codec_after_oom: {
        label: t('config.field.moss_disable_full_codec_after_oom.label'),
      },
      moss_full_codec_oom_cooldown_seconds: {
        label: t('config.field.moss_full_codec_oom_cooldown_seconds.label'),
      },
      moss_vram_snapshot_ttl_seconds: {
        label: t('config.field.moss_vram_snapshot_ttl_seconds.label'),
        help: t('config.field.moss_vram_snapshot_ttl_seconds.help'),
      },
      rate_limit_qps: {
        label: t('config.field.rate_limit_qps.label'),
      },
      rate_limit_burst: {
        label: t('config.field.rate_limit_burst.label'),
      },
      max_queue_length: {
        label: t('config.field.max_queue_length.label'),
      },
      websocket_max_connections: {
        label: t('config.field.websocket_max_connections.label'),
        help: t('config.field.websocket_max_connections.help'),
      },
      websocket_max_message_bytes: {
        label: t('config.field.websocket_max_message_bytes.label'),
        help: t('config.field.websocket_max_message_bytes.help'),
      },
      trust_proxy_headers: {
        label: t('config.field.trust_proxy_headers.label'),
        help: t('config.field.trust_proxy_headers.help'),
      },
      browser_allowed_origins: {
        label: t('config.field.browser_allowed_origins.label'),
        help: t('config.field.browser_allowed_origins.help'),
      },
      public_status_endpoints: {
        label: t('config.field.public_status_endpoints.label'),
      },
      model_source: {
        label: t('config.field.model_source.label'),
        choices: {
          auto: t('config.field.model_source.choice.auto'),
          modelscope: t('config.field.model_source.choice.modelscope'),
          huggingface: t('config.field.model_source.choice.huggingface'),
          offline: t('config.field.model_source.choice.offline'),
        },
      },
      moss_hf_repo: {
        label: t('config.field.moss_hf_repo.label'),
        help: t('config.field.moss_hf_repo.help'),
      },
      moss_prompt_audio_max_seconds: {
        label: t('config.field.moss_prompt_audio_max_seconds.label'),
      },
      moss_output_peak_normalize_enabled: {
        label: t('config.field.moss_output_peak_normalize_enabled.label'),
      },
      moss_output_declick_enabled: {
        label: t('config.field.moss_output_declick_enabled.label'),
      },
      moss_output_edge_fade_ms: {
        label: t('config.field.moss_output_edge_fade_ms.label'),
      },
      moss_trim_silence_db: {
        label: t('config.field.moss_trim_silence_db.label'),
      },
      moss_quality_gate_enabled: {
        label: t('config.field.moss_quality_gate_enabled.label'),
      },
      moss_process_isolation_enabled: {
        label: t('config.field.moss_process_isolation_enabled.label'),
        help: t('config.field.moss_process_isolation_enabled.help'),
      },
      zipvoice_process_isolation_enabled: {
        label: t('config.field.zipvoice_process_isolation_enabled.label'),
        help: t('config.field.zipvoice_process_isolation_enabled.help'),
      },
      cosyvoice3_prompt_audio_max_seconds: {
        label: t('config.reference_duration'),
        help: t('config.reference_limit', { limit: 15 }),
      },
      ming_omni_prompt_audio_max_seconds: {
        label: t('config.reference_duration'),
        help: t('config.reference_limit', { limit: 8 }),
      },
      cosyvoice3_seed: {
        label: t('config.native_seed'),
        help: t('config.native_seed_help'),
      },
      ming_omni_seed: {
        label: t('config.native_seed'),
        help: t('config.native_seed_help'),
      },
      zipvoice_num_steps: {
        label: t('config.field.zipvoice_num_steps.label'),
        help: t('config.field.zipvoice_num_steps.help'),
      },
      zipvoice_prompt_audio_max_seconds: {
        label: t('config.field.zipvoice_prompt_audio_max_seconds.label'),
        help: t('config.field.zipvoice_prompt_audio_max_seconds.help'),
      },
      zipvoice_remove_long_sil: {
        label: t('config.field.zipvoice_remove_long_sil.label'),
        help: t('config.field.zipvoice_remove_long_sil.help'),
      },
      zipvoice_guidance_scale: {
        label: t('config.field.zipvoice_guidance_scale.label'),
      },
      zipvoice_t_shift: {
        label: t('config.field.zipvoice_t_shift.label'),
      },
      zipvoice_target_rms: {
        label: t('config.field.zipvoice_target_rms.label'),
      },
      zipvoice_feat_scale: {
        label: t('config.field.zipvoice_feat_scale.label'),
      },
    },
    groups: {
      kokoro: { label: t('config.group.kokoro.label') },
      moss: { label: t('config.group.moss.label') },
      zipvoice: { label: t('config.group.zipvoice.label') },
      text: { label: t('config.group.text.label') },
      service: { label: t('config.group.service.label') },
      audio: { label: t('config.group.audio.label') },
      security: { label: t('config.group.security.label') },
    },
    profiles: {
      deploy_lan_default: {
        label: t('config.profile.deploy_lan_default.label'),
        description: t('config.profile.deploy_lan_default.description'),
      },
      deploy_public_hardened: {
        label: t('config.profile.deploy_public_hardened.label'),
        description: t('config.profile.deploy_public_hardened.description'),
      },
      nas_stable: {
        label: t('config.profile.nas_stable.label'),
        description: t('config.profile.nas_stable.description'),
      },
      nas_deep_sleep_cpu: {
        label: t('config.profile.nas_deep_sleep_cpu.label'),
        description: t('config.profile.nas_deep_sleep_cpu.description'),
      },
      balanced: {
        label: t('config.profile.balanced.label'),
        description: t('config.profile.balanced.description'),
      },
      long_narration: {
        label: t('config.profile.long_narration.label'),
        description: t('config.profile.long_narration.description'),
      },
      low_latency: {
        label: t('config.profile.low_latency.label'),
        description: t('config.profile.low_latency.description'),
      },
      clone_quality: {
        label: t('config.profile.clone_quality.label'),
        description: t('config.profile.clone_quality.description'),
      },
    },
  };
}

function localizeTextConfigField(field) {
  if (field?.group !== 'text') return field;

  let label;
  let help;
  let localizeChoice;
  switch (field.key) {
    case 'angevoice_tn_engine':
      label = t('config.field.angevoice_tn_engine.label');
      help = t('config.field.angevoice_tn_engine.help');
      localizeChoice = choice => {
        switch (choice.value) {
          case 'wetext':
            return t('config.field.angevoice_tn_engine.choice.wetext');
          case 'legacy':
            return t('config.field.angevoice_tn_engine.choice.legacy');
          case 'off':
            return t('config.field.angevoice_tn_engine.choice.off');
          default:
            return null;
        }
      };
      break;
    case 'text_single_newline_policy':
      label = t('config.field.text_single_newline_policy.label');
      help = t('config.field.text_single_newline_policy.help');
      localizeChoice = choice => {
        switch (choice.value) {
          case 'auto':
            return t('config.field.text_single_newline_policy.choice.auto');
          case 'preserve':
            return t('config.field.text_single_newline_policy.choice.preserve');
          case 'space':
            return t('config.field.text_single_newline_policy.choice.space');
          default:
            return null;
        }
      };
      break;
    case 'moss_apply_angevoice_rules':
      label = t('config.field.moss_apply_angevoice_rules.label');
      help = t('config.field.moss_apply_angevoice_rules.help');
      localizeChoice = choice => {
        switch (choice.value) {
          case 'auto':
            return t('config.field.moss_apply_angevoice_rules.choice.auto');
          case 'true':
            return t('config.field.moss_apply_angevoice_rules.choice.true');
          case 'false':
            return t('config.field.moss_apply_angevoice_rules.choice.false');
          default:
            return null;
        }
      };
      break;
    default:
      return field;
  }

  const choices = Array.isArray(field.choices)
    ? field.choices.map(choice => {
      const localizedLabel = localizeChoice(choice);
      return localizedLabel === null ? choice : { ...choice, label: localizedLabel };
    })
    : field.choices;
  return { ...field, label, help, choices };
}

function localizeRemainingConfigField(field, copy) {
  const fieldCopy = copy.fields[field?.key];
  if (!fieldCopy) return field;
  const choices = Array.isArray(field.choices) && fieldCopy.choices
    ? field.choices.map(choice => {
      const localizedLabel = fieldCopy.choices[choice.value];
      return localizedLabel === undefined ? choice : { ...choice, label: localizedLabel };
    })
    : field.choices;
  return {
    ...field,
    label: fieldCopy.label,
    ...('help' in fieldCopy ? { help: fieldCopy.help } : {}),
    choices,
  };
}

function localizeConfigGroup(group, copy) {
  const groupCopy = copy.groups[group?.key];
  return groupCopy ? { ...group, label: groupCopy.label } : group;
}

function localizeConfigProfile(profile, copy) {
  const profileCopy = copy.profiles[profile?.key];
  return profileCopy
    ? { ...profile, label: profileCopy.label, description: profileCopy.description }
    : profile;
}

function localizedConfigPayload(payload) {
  const schema = payload?.schema;
  if (!schema) return payload;
  const copy = currentRemainingAdminMetadataCopy();
  const fields = schema.fields;
  const groups = schema.groups;
  const profiles = schema.profiles;
  const localizedFields = Array.isArray(fields)
    ? fields.map(field => localizeRemainingConfigField(localizeTextConfigField(field), copy))
    : fields;
  const localizedGroups = Array.isArray(groups)
    ? groups.map(group => localizeConfigGroup(group, copy))
    : groups;
  const localizedProfiles = Array.isArray(profiles)
    ? profiles.map(profile => localizeConfigProfile(profile, copy))
    : profiles;
  const fieldsChanged = Array.isArray(fields)
    && localizedFields.some((field, index) => field !== fields[index]);
  const groupsChanged = Array.isArray(groups)
    && localizedGroups.some((group, index) => group !== groups[index]);
  const profilesChanged = Array.isArray(profiles)
    && localizedProfiles.some((profile, index) => profile !== profiles[index]);
  if (!fieldsChanged && !groupsChanged && !profilesChanged) return payload;
  return {
    ...payload,
    schema: {
      ...schema,
      ...(fieldsChanged ? { fields: localizedFields } : {}),
      ...(groupsChanged ? { groups: localizedGroups } : {}),
      ...(profilesChanged ? { profiles: localizedProfiles } : {}),
    },
  };
}

// Use the live catalog for readiness, including deployments with provider-specific aliases.
function syncPreloadModels() {
  const select = document.querySelector('[data-config-field="startup_preload_model"]');
  if (!select || !lastData?.models?.length) return;
  const labels = new Map(lastConfigPayload?.schema?.groups?.map(group => [group.key, group.label]));
  for (const model of lastData.models) {
    if (!labels.has(model.id)) continue;
    let option = Array.from(select.options).find(item => item.value === model.id);
    if (!option) {
      option = new Option(labels.get(model.id), model.id, lastConfigPayload.values.startup_preload_model === model.id);
      select.add(option);
    }
    option.disabled = model.available === false;
  }
}

function renderConfigForms(payload) {
  renderRuntimeConfigNote(payload);
  const localizedPayload = localizedConfigPayload(payload);
  const presentation = configPresentation(localizedPayload, activeGroup, currentAdminPresentationCopy());
  activeGroup = presentation.activeGroup;
  $('config-tabs').innerHTML = presentation.tabsHtml;
  const formSections = { model: presentation, ...presentation.sections };
  for (const [section, content] of Object.entries(formSections)) {
    $(`${section}-config-form`).innerHTML = content.standardHtml;
    $(`${section}-advanced-config-form`).innerHTML = content.advancedHtml;
    const details = $(`${section}-config-details`);
    details.classList.toggle('hidden-panel', !content.hasAdvanced);
    if (!content.hasAdvanced) details.open = false;
  }
  $('cpu-config-form').innerHTML = presentation.cpuHtml;
  renderCpuLimit($('cpu-runtime'), payload.config?.cpu_limit, t);
  $('text-config-form').innerHTML = presentation.textHtml;
  syncPreloadModels();
  document.querySelectorAll('[data-config-field]').forEach(input => {
    const draft = configDraft.get(input.dataset.configField);
    if (draft) {
      if (input.type === 'checkbox') input.checked = draft.value;
      else input.value = draft.value;
    }
    input.disabled = configSaveInProgress;
  });
}

function updateConfigDraft(event) {
  if (recordDraft(configDraft, event.target)) renderConfigFeedback();
}

document.addEventListener('input', updateConfigDraft);
document.addEventListener('change', updateConfigDraft);

function captureConfigFormUiState() {
  const fields = new Map();
  let focusedKey = null;
  document.querySelectorAll('[data-config-field]').forEach(field => {
    const key = field.dataset.configField;
    if (!key) return;
    const state = field instanceof HTMLInputElement && field.type === 'checkbox'
      ? { checked: field.checked }
      : { value: field.value };
    try {
      if (typeof field.selectionStart === 'number' && typeof field.selectionEnd === 'number') {
        state.selection = {
          start: field.selectionStart,
          end: field.selectionEnd,
          direction: field.selectionDirection || 'none',
        };
      }
    } catch (_) {
      // Number inputs and some browser controls do not expose a text selection.
    }
    if (document.activeElement === field) focusedKey = key;
    fields.set(key, state);
  });
  const advancedDetails = $('advanced-config-details');
  return {
    fields,
    activeGroup,
    advancedOpen: Boolean(advancedDetails?.open),
    focusedKey,
    scrollX: window.scrollX,
    scrollY: window.scrollY,
  };
}

function restoreConfigFormUiState(state) {
  state.fields.forEach((fieldState, key) => {
    const field = Array.from(document.querySelectorAll('[data-config-field]'))
      .find(node => node.dataset.configField === key);
    if (!field) return;
    if ('checked' in fieldState && field instanceof HTMLInputElement) {
      field.checked = fieldState.checked;
    } else if ('value' in fieldState) {
      field.value = fieldState.value;
    }
    if (!fieldState.selection || typeof field.setSelectionRange !== 'function') return;
    try {
      const length = field.value.length;
      const start = Math.min(fieldState.selection.start, length);
      const end = Math.min(Math.max(fieldState.selection.end, start), length);
      field.setSelectionRange(start, end, fieldState.selection.direction);
    } catch (_) {
      // Preserve the rest of the locale rerender when a control rejects selection.
    }
  });
  const advancedDetails = $('advanced-config-details');
  if (advancedDetails && !advancedDetails.classList.contains('hidden-panel')) {
    advancedDetails.open = state.advancedOpen;
  }
  if (state.focusedKey) {
    const focusedField = Array.from(document.querySelectorAll('[data-config-field]'))
      .find(node => node.dataset.configField === state.focusedKey);
    if (focusedField) {
      try {
        focusedField.focus({ preventScroll: true });
      } catch (_) {
        focusedField.focus();
      }
    }
  }
  window.scrollTo(state.scrollX, state.scrollY);
}

function renderConfigFormsForLocale(payload) {
  const state = captureConfigFormUiState();
  activeGroup = state.activeGroup;
  renderConfigForms(payload);
  restoreConfigFormUiState(state);
}

function renderProfiles(payload) {
  const localizedPayload = localizedConfigPayload(payload);
  const presentation = profilesPresentation(localizedPayload);
  $('profile-grid').innerHTML = presentation.tuningHtml;
  $('deploy-profile-grid').innerHTML = presentation.deployHtml;
}

function renderApiKeySummary(presentation) {
  $('api-key-status').textContent = presentation.apiKeyStatus;
  apiKeyDisplayMode = 'summary';
}

function renderApiKeyDisabledStatus() {
  $('api-key-status').textContent = t('api_key.disabled');
  apiKeyDisplayMode = 'disabled';
}

function renderApiKeySecretStatus(mode, apiKey) {
  const holder = $('api-key-status');
  const prefix = document.createElement('span');
  const prefixText = mode === 'current' ? t('api_key.current_prefix') : t('api_key.new_prefix');
  prefix.dataset.apiKeyPrefix = '';
  prefix.textContent = prefixText;
  const secret = document.createElement('code');
  secret.dataset.apiKeySecret = '';
  secret.textContent = apiKey;
  holder.replaceChildren(prefix, secret);
  apiKeyDisplayMode = mode;
}

function renderApiKeyStatusForLocale(data) {
  if (apiKeyDisplayMode === 'summary') {
    renderApiKeySummary(securityPresentation(data, currentAdminPresentationCopy()));
  } else if (apiKeyDisplayMode === 'disabled') {
    renderApiKeyDisabledStatus();
  } else {
    const prefix = $('api-key-status').querySelector('[data-api-key-prefix]');
    if (prefix) {
      const prefixText = apiKeyDisplayMode === 'current' ? t('api_key.current_prefix') : t('api_key.new_prefix');
      prefix.textContent = prefixText;
    }
  }
}

function renderSecurity(data, { preserveApiKeyStatus = false } = {}) {
  const presentation = securityPresentation(data, currentAdminPresentationCopy());
  if (!preserveApiKeyStatus) {
    renderApiKeySummary(presentation);
  }
  $('security-summary').innerHTML = presentation.summaryHtml;
  const warning = $('default-admin-warning');
  if (warning) {
    warning.textContent = presentation.warningText;
    warning.classList.toggle('hidden-panel', !presentation.showWarning);
  }
}

function renderQuality(data) {
  const quality = qualityHtml(data, currentAdminPresentationCopy());
  $('vram-grid').innerHTML = quality.vram;
  $('quality-grid').innerHTML = quality.audio;
}

function renderRequests(data) {
  $('request-list').innerHTML = requestsHtml(data, currentAdminPresentationCopy());
}

function revealInvalidField(field) {
  const find = () => Array.from(document.querySelectorAll('[data-config-field]'))
    .find(input => input.dataset.configField === field.key);
  let input = find();
  if (!input) {
    // Only the selected model's inputs exist in the DOM.
    activeGroup = field.group;
    renderConfigForms(lastConfigPayload);
    input = find();
  }
  const panel = input?.closest('[data-admin-subpanel]');
  if (!panel) return;
  activeAdminTab = panel.dataset.adminPanel;
  activeSubtab[activeAdminTab] = panel.dataset.adminSubpanel;
  renderAdminTab();
  const details = input.closest('details');
  if (details) details.open = true;
  input.ariaInvalid = 'true';
  input.focus({preventScroll: true});
  input.scrollIntoView({block: 'center'});
}

function collectConfigValues() {
  const body = {};
  for (const field of lastConfigPayload?.schema?.fields || []) {
    const draft = configDraft.get(field.key);
    if (!draft) continue;
    const {value, unit} = draft;
    if (field.type === 'int' || field.type === 'float') {
      const number = unit === 'mib' ? miBToBytes(value) : Number(value);
      const error = numericError(field, draft, number, t);
      if (error) {
        revealInvalidField(field);
        throw new Error(error);
      }
      body[field.key] = number;
    } else {
      body[field.key] = value;
    }
  }
  return body;
}

function renderRefreshState(label, resource, {phase, updatedAt}) {
  const time = updatedAt == null ? '' : new Intl.DateTimeFormat(document.documentElement.lang, {
    hour: '2-digit', minute: '2-digit', second: '2-digit',
  }).format(updatedAt);
  label.classList.toggle('failed', phase === 'failed');
  if (phase === 'ready') label.textContent = t('refresh.updated', {resource, time});
  else if (phase === 'loading') label.textContent = t('refresh.loading', {resource});
  else if (time) label.textContent = t('refresh.stale', {resource, time});
  else label.textContent = t('refresh.unavailable', {resource});
}

const statusRefresh = createResourceRefresh({
  load: signal => api('/admin/api/status', {signal}),
  apply(status) {
    lastData = status;
    watchDownloads(status.asset_downloads);
    syncPreloadModels();
    renderMetrics(status);
    renderModels(status);
    renderSecurity(status);
    renderUpdate(status.update || {});
    renderQuality(status);
    renderRequests(status);
    $('admin-json').textContent = JSON.stringify(status, null, 2);
  },
  onStateChange: state => renderRefreshState($('status-refresh-state'), t('refresh.service'), state),
});

const configRefresh = createResourceRefresh({
  load: signal => api('/admin/api/config', {signal}),
  apply(configPayload) {
    lastConfigPayload = configPayload;
    restartPending = Boolean(configPayload.pending_restart_fields?.length || configPayload.config?.cpu_limit?.pending_restart);
    renderProfiles(configPayload);
    renderConfigForms(configPayload);
    $('env-patch').value = configPayload.env_patch || '';
  },
  onStateChange(state) {
    renderRefreshState($('config-refresh-state'), t('refresh.config'), state);
    renderConfigFeedback();
  },
});

let latestRefresh;
function refresh() {
  const current = Promise.all([statusRefresh.refresh(), configRefresh.refresh()])
    .then(results => current === latestRefresh ? results.every(Boolean) : latestRefresh);
  latestRefresh = current;
  return current;
}

async function loadModel(modelId) {
  toast(t('toast.model_loading', { model: modelId }));
  await api(`/admin/api/models/${encodeURIComponent(modelId)}/load`, {method: 'POST'});
  await refresh();
  toast(t('toast.model_loaded'));
}

async function switchModel(modelId) {
  toast(t('toast.model_switching', { model: modelId }));
  await api('/admin/api/models/switch', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({model: modelId, load: true, unload_previous: false})
  });
  await refresh();
  toast(t('toast.model_switched'));
}

async function unloadModel(modelId, force = false) {
  if (force && !confirm(t('confirm.force_unload_model', { model: modelId }))) return;
  const previous = lastData?.models?.find(item => item.id === modelId);
  const result = await api(`/admin/api/models/${encodeURIComponent(modelId)}/unload`, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({force})
  });
  const refreshed = await statusRefresh.refresh();
  const model = refreshed ? lastData?.models?.find(item => item.id === modelId) : null;
  if (!force && Number(model?.active_count || 0) > 0) {
    toast(t('toast.model_unload_busy'), true);
  } else if (model?.loaded === false && !model.process_alive) {
    if (result.unloaded === true && (previous?.loaded || previous?.process_alive)) {
      toast(force ? t('toast.force_unloaded') : t('toast.model_unloaded'));
    } else {
      toast(t('toast.model_already_unloaded'));
    }
  } else {
    toast(t('toast.model_unload_not_confirmed'), true);
  }
}

async function checkAsset(modelId) {
  const model = lastData?.models?.find(item => item.id === modelId);
  if (model?.asset_repair_supported === false) {
    if (!await statusRefresh.refresh()) return;
    const updated = lastData.models.find(item => item.id === modelId);
    const issue = currentAdminPresentationCopy().assetIssues[updated?.availability_reason];
    const ready = updated?.available === true;
    const message = ready ? t('toast.asset_local_files_found', {model: modelId})
      : issue || t('toast.asset_check_missing', {model: modelId});
    toast(message, !ready);
    return;
  }

  const key = modelId.startsWith('moss') ? 'moss' : modelId;
  const endpoint = key === 'zipvoice' ? '/admin/api/assets?full_verify_zipvoice=true' : '/admin/api/assets';
  const data = await api(endpoint);
  const asset = data.models?.[key] || {};
  const issue = currentAdminPresentationCopy().assetIssues[asset.reason];
  toast(
    asset.ready
      ? t('toast.asset_check_ready', { model: modelId })
      : issue || t('toast.asset_check_missing', { model: modelId }),
    !asset.ready,
  );
}

let downloadTimer;
function watchDownloads(states = {}) {
  clearTimeout(downloadTimer);
  const active = Object.keys(states).filter(id => states[id] === 'running');
  if (!active.length) return;
  downloadTimer = setTimeout(async () => {
    try {
      const next = await api('/admin/api/assets/downloads');
      if (active.some(id => next[id] !== 'running')) {
        await statusRefresh.refresh();
      } else {
        watchDownloads(next);
      }
    } catch (err) {
      toast(err.message, true);
    }
  }, 5000);
}

async function installWeights(modelId, button) {
  button.disabled = true;
  try {
    await api(`/admin/api/assets/${encodeURIComponent(modelId)}/download`, {method: 'POST'});
  } finally {
    button.disabled = false;
    await statusRefresh.refresh();
  }
}

async function repairAsset(modelId) {
  if (!confirm(t('confirm.repair_asset', { model: modelId }))) return;
  const data = await api(`/admin/api/assets/${encodeURIComponent(modelId)}/repair`, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({force_unload: false})
  });
  await refresh();
  toast(
    data.ok
      ? t('toast.asset_repair_complete', { model: modelId })
      : t('toast.asset_repair_incomplete', { model: modelId }),
    !data.ok,
  );
}

async function refreshAfterConfigWrite(result) {
  await refresh();
  if (configRefresh.state.phase === 'ready') return;
  if (lastConfigPayload && result.config) {
    lastConfigPayload = savedConfigBaseline(lastConfigPayload, result.config);
    renderConfigForms(lastConfigPayload);
  }
  throw new Error(t('error.config_stale'));
}

async function saveConfig() {
  if (configSaveInProgress) return;
  const body = collectConfigValues();
  if (!Object.keys(body).length) {
    if (configRefresh.state.phase !== 'ready') {
      if (!await configRefresh.refresh()) throw new Error(t('error.config_stale'));
      toast(t('toast.refreshed'));
      return;
    }
    toast(t('toast.config_unchanged'));
    return;
  }
  const controls = () => [
    ...document.querySelectorAll('[data-config-field]'),
    ...document.querySelectorAll('[data-config-save]'),
  ];
  configSaveInProgress = true;
  controls().forEach(control => { control.disabled = true; });
  let result;
  try {
    result = await api('/admin/api/config', {
      method: 'PATCH',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body)
    });
    configDraft.clear();
    await refreshAfterConfigWrite(result);
  } finally {
    configSaveInProgress = false;
    controls().forEach(control => { control.disabled = false; });
  }
  const changed = (result.changed || []).length;
  if (!changed) {
    toast(t('toast.config_unchanged'));
  } else if ((result.rebuilt_models || []).length) {
    toast(t('toast.config_saved_rebuilt', { count: changed }));
  } else if (result.model_rebuild_required) {
    toast(t('toast.config_saved_rebuild_pending', { count: changed }));
  } else if ((result.restart_required || []).length) {
    const pending = lastConfigPayload.pending_restart_fields;
    const needsRestart = result.restart_required.some(key => !pending || pending.includes(key));
    toast(needsRestart ? t('toast.config_saved_restart_required', { count: changed })
      : t('toast.config_saved', { count: changed }));
  } else {
    toast(t('toast.config_saved', { count: changed }));
  }
}

async function applyProfile(profile) {
  if (profile === 'deploy_public_hardened') {
    if (!confirm(t('confirm.apply_public_hardened'))) return;
  }
  const result = await api('/admin/api/config/profile', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({profile})
  });
  await refreshAfterConfigWrite(result);
  toast(t('toast.profile_applied', { profile: result.profile }));
}

document.addEventListener('click', async event => {
  try {
    const target = event.target.closest('button');
    if (!target) return;
    const adminTab = target.dataset.adminTab;
    const adminSubtab = target.dataset.adminSubtab;
    const loadId = target.dataset.load;
    const switchId = target.dataset.switch;
    const unloadId = target.dataset.unload;
    const forceUnloadId = target.dataset.forceUnload;
    const assetCheckId = target.dataset.assetCheck;
    const assetRepairId = target.dataset.assetRepair;
    const group = target.dataset.configGroup;
    const profile = target.dataset.profile;
    if (adminTab) {
      activeAdminTab = adminTab;
      renderAdminTab();
    }
    if (adminSubtab) {
      const [group] = adminSubtab.split('.', 1);
      activeSubtab[group] = adminSubtab;
      renderAdminSubnav();
    }
    if (loadId) await loadModel(loadId);
    if (switchId) await switchModel(switchId);
    if (unloadId) await unloadModel(unloadId, false);
    if (forceUnloadId) await unloadModel(forceUnloadId, true);
    if (assetCheckId) await checkAsset(assetCheckId);
    if (target.dataset.assetDownload) await installWeights(target.dataset.assetDownload, target);
    if (assetRepairId) await repairAsset(assetRepairId);
    if (group) {
      activeGroup = group;
      renderConfigForms(lastConfigPayload);
      $('config-tabs').querySelector('[aria-pressed="true"]')?.focus();
    }
    if (profile) await applyProfile(profile);
  } catch (err) {
    toast(t('toast.action_failed', { message: err.message }), true);
  }
});

document.addEventListener('angevoice:locale-changed', () => {
  clearTimeout(toast.timer);
  $('admin-toast').classList.remove('show');
  $('admin-toast').textContent = '';
  renderConfigFeedback();
  renderRefreshState($('status-refresh-state'), t('refresh.service'), statusRefresh.state);
  renderRefreshState($('config-refresh-state'), t('refresh.config'), configRefresh.state);
  renderAdminSubnav();
  if (lastData) {
    renderMetrics(lastData);
    renderModels(lastData);
    renderSecurity(lastData, { preserveApiKeyStatus: true });
    renderApiKeyStatusForLocale(lastData);
    renderQuality(lastData);
    renderRequests(lastData);
  }
  if (lastConfigPayload) {
    renderConfigFormsForLocale(lastConfigPayload);
    renderProfiles(lastConfigPayload);
  }
  if (lastUpdateData) renderUpdate(lastUpdateData);
  renderCredentialFeedback();
});


$('reset-runtime-config-btn').onclick = async () => {
  if (!confirm(t('confirm.reset_runtime_config'))) return;
  const data = await api('/admin/api/config/runtime', {method: 'DELETE'});
  await refresh();
  toast(data.removed ? t('toast.runtime_config_cleared') : t('toast.runtime_config_not_found'));
};
$('refresh-btn').onclick = async () => {
  if (await refresh()) toast(t('toast.refreshed'));
};
$('check-update-btn').onclick = () => checkUpdate({force: true}).catch(err => toast(err.message, true));
$('clear-cache-btn').onclick = async () => {
  await api('/admin/api/cache', {method: 'DELETE'});
  await refresh();
  toast(t('toast.cache_cleared'));
};
async function unloadModels(force) {
  if (!confirm(force ? t('confirm.force_unload_all') : t('confirm.unload_all'))) return;
  const before = new Set((lastData?.models || []).filter(model => model.loaded || model.process_alive).map(model => model.id));
  try {
    const result = await api('/admin/api/models/unload', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({include_current: true, force}),
    });
    const refreshed = await statusRefresh.refresh();
    const running = new Set((lastData?.models || []).filter(model => model.loaded || model.process_alive).map(model => model.id));
    // The endpoint can include dormant engine instances in its acknowledgements.
    const released = refreshed && Array.isArray(result.unloaded)
      && result.unloaded.some(id => before.has(id) && !running.has(id));
    if (released) {
      toast(running.size ? t('toast.models_unload_partial')
        : force ? t('toast.force_unloaded') : t('toast.idle_models_unloaded'));
    } else if (refreshed && !running.size) {
      toast(t('toast.no_models_to_unload'));
    } else {
      toast(t('toast.model_unload_not_confirmed'), true);
    }
  } catch (error) {
    toast(t('toast.action_failed', {message: error.message}), true);
  }
}
$('unload-btn').onclick = () => unloadModels(false);
$('force-unload-btn').onclick = () => unloadModels(true);
document.querySelectorAll('[data-config-save]').forEach(button => {
  button.onclick = () => saveConfig().catch(err => toast(err.message, true));
});
$('reveal-key-btn').onclick = async () => {
  const data = await api('/admin/api/security?reveal=true');
  if (data.api_key_unavailable) {
    renderApiKeySummary(securityPresentation({ security: data }, currentAdminPresentationCopy()));
  } else if (data.api_key) {
    renderApiKeySecretStatus('current', data.api_key);
  } else {
    renderApiKeyDisabledStatus();
  }
};
$('rotate-key-btn').onclick = async () => {
  if (!confirm(t('confirm.rotate_api_key'))) return;
  const data = await api('/admin/api/security/key', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({rotate: true})});
  renderApiKeySecretStatus('new', data.api_key);
  toast(t('toast.api_key_rotated'));
};

function renderCredentialFeedback() {
  const el = $('admin-credentials-feedback');
  const feedback = credentialFeedbackState;
  if (!feedback) {
    el.textContent = '';
    el.classList.remove(credentialPendingState, credentialSuccessState, credentialErrorState);
    return;
  }
  const feedbackRenderers = {
    'credentials.confirm_save': () => t('credentials.confirm_save'),
    'credentials.cancelled': () => t('credentials.cancelled'),
    'credentials.saving': () => t('credentials.saving'),
    'credentials.saved': () => t('credentials.saved'),
    'credentials.save_failed': () => t('credentials.save_failed', { message: t('credentials.check_and_retry') }),
  };
  el.textContent = feedbackRenderers[feedback.key] ? feedbackRenderers[feedback.key]() : '';
  el.classList.remove(credentialPendingState, credentialSuccessState, credentialErrorState);
  if (feedback.state) el.classList.add(feedback.state);
}

function setCredentialFeedback(key = null, params = {}, state = '') {
  credentialFeedbackState = key ? { key, params: { ...params }, state } : null;
  renderCredentialFeedback();
}

function toggleCredentialConfirmation(show) {
  $('confirm-admin-credentials-btn').classList.toggle('hidden-panel', !show);
  $('cancel-admin-credentials-btn').classList.toggle('hidden-panel', !show);
  $('save-admin-credentials-btn').classList.toggle('hidden-panel', show);
}

$('save-admin-credentials-btn').onclick = () => {
  const username = $('admin-username-input').value.trim();
  const password = $('admin-password-input').value;
  if (!username || !password) { toast(t('credentials.enter_username_password'), true); return; }
  toggleCredentialConfirmation(true);
  setCredentialFeedback('credentials.confirm_save', {}, credentialPendingState);
};
$('cancel-admin-credentials-btn').onclick = () => {
  toggleCredentialConfirmation(false);
  setCredentialFeedback('credentials.cancelled');
};
$('confirm-admin-credentials-btn').onclick = async () => {
  const username = $('admin-username-input').value.trim();
  const password = $('admin-password-input').value;
  const confirmBtn = $('confirm-admin-credentials-btn');
  const cancelBtn = $('cancel-admin-credentials-btn');
  if (!username || !password) { toggleCredentialConfirmation(false); toast(t('credentials.enter_username_password'), true); return; }
  confirmBtn.disabled = true;
  cancelBtn.disabled = true;
  setCredentialFeedback('credentials.saving', {}, credentialPendingState);
  try {
    await api('/admin/api/security/credentials', {
      method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({username, password})
    });
    $('admin-password-input').value = '';
    toggleCredentialConfirmation(false);
    setCredentialFeedback('credentials.saved', {}, credentialSuccessState);
    toast(t('toast.credentials_saved'));
  } catch {
    // A failed credential request is never allowed to echo response data.
    setCredentialFeedback('credentials.save_failed', {}, credentialErrorState);
    toast(t('credentials.save_failed', { message: t('credentials.check_and_retry') }), true);
  } finally {
    confirmBtn.disabled = false;
    cancelBtn.disabled = false;
  }
};
$('download-diagnostics-btn').onclick = async () => {
  try {
    const response = await fetch('/admin/api/diagnostics/bundle');
    if (!response.ok) throw new Error(String(response.status));
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement('a');
    link.href = url; link.download = 'angevoice-diagnostics.zip'; link.click();
    URL.revokeObjectURL(url);
    toast(t('toast.diagnostics_downloaded'));
  } catch (err) {
    toast(t('toast.action_failed', { message: err.message }), true);
  }
};
$('export-env-btn').onclick = async () => {
  try {
    const data = await api('/admin/api/config/env');
    const patch = $('env-patch');
    patch.value = data.env || '';
    patch.closest('details').open = true;
    patch.focus();
  } catch (err) {
    toast(t('toast.action_failed', { message: err.message }), true);
  }
};

refresh().then(() => {
  if (lastUpdateData?.enabled) return checkUpdate({silent: true});
}).catch(err => toast(err.message, true));
renderAdminTab();
