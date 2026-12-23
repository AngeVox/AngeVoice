const MIB = 1024 * 1024;

const frozen = value => Object.freeze(value);

export function escapeHtml(value) {
  return String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

export function formatBytes(value) {
  const n = Number(value || 0);
  if (!Number.isFinite(n) || n <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  let size = n;
  let index = 0;
  while (size >= 1024 && index < units.length - 1) {
    size /= 1024;
    index += 1;
  }
  return `${size.toFixed(index ? 1 : 0)} ${units[index]}`;
}

export function isByteConfigField(field) {
  return field?.type === 'int' && /(^|_)bytes$|max_bytes/.test(String(field.key || ''));
}

export function bytesToMiB(value) {
  const n = Number(value || 0);
  if (!Number.isFinite(n) || n <= 0) return 0;
  return Math.round((n / MIB) * 100) / 100;
}

export function miBToBytes(value) {
  if (!String(value ?? '').trim()) return NaN;
  const bytes = Number(value) * MIB;
  return Number.isFinite(bytes) ? Math.round(bytes) : bytes;
}

export function providerLabel(model, copy) {
  const provider = String(model.actual_provider || model.device || model.provider || '-').toLowerCase();
  const label = provider === 'cuda_pytorch' || provider === 'cuda' ? 'CUDA'
    : provider === 'cpu_onnx_int8' ? 'CPU ONNX INT8'
      : provider === 'cpu' ? 'CPU' : provider;
  return model.fallback ? `${label} · ${copy.providerFallbackCpu}` : label;
}

export function healthPresentation(models, copy) {
  const unhealthy = (models || []).filter(item => item.loaded && item.healthy === false);
  return frozen({
    label: unhealthy.length ? copy.healthErrors(unhealthy.length) : copy.healthOk,
    ok: unhealthy.length === 0,
    error: unhealthy.length > 0,
  });
}

export function metricCardHtml(title, value, tone = '') {
  const safeTone = tone === 'warn' ? 'warn' : '';
  return `<article class="metric-card admin-metric ${safeTone}"><span>${escapeHtml(title)}</span><strong title="${escapeHtml(value)}">${escapeHtml(value)}</strong></article>`;
}

export function metricsHtml(data, copy) {
  const models = data.models || [];
  const stats = data.stats || {};
  const loaded = models.filter(model => model.loaded).length;
  const busy = models.reduce((sum, model) => sum + Number(model.active_count || 0), 0);
  const currentModel = models.find(model => model.current) || {};
  const quality = currentModel.last_output_quality || {};
  const ok = Number(stats.requests_ok || 0);
  const average = ok ? Number(stats.synthesis_seconds_total || 0) / ok : 0;
  return [
    metricCardHtml(copy.metricCurrentModel, data.current_model || '-'),
    metricCardHtml(copy.metricLoaded, loaded),
    metricCardHtml(copy.metricActiveRequests, busy, busy ? 'warn' : ''),
    metricCardHtml(copy.metricCache, `${data.cache_items ?? 0} / ${formatBytes(data.cache_bytes || 0)}`),
    metricCardHtml(copy.metricSuccessFailure, `${stats.requests_ok || 0}/${stats.requests_error || 0}`),
    metricCardHtml(copy.metricAverageTime, average ? `${average.toFixed(2)}s` : '-'),
    metricCardHtml(copy.metricMaxSilence, quality.max_silence_ms != null ? `${quality.max_silence_ms}ms` : '-'),
    metricCardHtml(copy.metricClipRatio, quality.clip_ratio ?? '-'),
  ].join('');
}

function assetDistributionHtml(distribution, copy) {
  if (!distribution) return '';
  const hosts = {huggingface: 'huggingface.co', modelscope: 'modelscope.cn'};
  const links = Object.entries(distribution.weight_sources || {}).flatMap(([source, value]) => {
    if (!Object.hasOwn(hosts, source) || typeof value !== 'string') return [];
    try {
      const url = new URL(value);
      if (url.protocol !== 'https:' || url.host !== hosts[source] || url.username || url.password) return [];
      const label = copy.assetSetup.providers[source];
      return [`<a href="${escapeHtml(url.href)}" target="_blank" rel="noopener noreferrer">${escapeHtml(label)}</a>`];
    } catch {
      return [];
    }
  });
  if (!links.length) {
    return distribution.weights_manual_only
      ? `<p class="model-asset-setup">${escapeHtml(copy.assetSetup.manualOnly)}</p>` : '';
  }
  const candidate = distribution.weight_sha256 || '';
  const hash = /^[a-f0-9]{64}$/.test(candidate) ? candidate : '';
  return `<details class="model-asset-setup">
    <summary>${escapeHtml(copy.assetSetup.download(distribution.weight_format))}</summary>
    <p>${links.join(' · ')}</p>
    ${distribution.weights_manual_only ? `<p>${escapeHtml(copy.assetSetup.bundleInstall)}</p>` : ''}
    ${hash ? `<code title="SHA-256">SHA-256: ${hash}</code>` : ''}
  </details>`;
}

function weightDownloadHtml(id, state, copy) {
  const running = state === 'running';
  const hint = state === 'failed' ? copy.assetSetup.failed : copy.assetSetup.destination;
  return `<div class="model-asset-setup" role="status">
    <button type="button" class="primary-button small" data-asset-download="${id}" ${running ? 'disabled' : ''}>
      ${escapeHtml(running ? copy.assetSetup.running : copy.assetSetup.install)}
    </button>
    <p>${escapeHtml(hint)}</p>
  </div>`;
}

function assetSetupHtml(issue, reason, setup, copy, distribution) {
  const nextStep = copy.assetSetup.steps[reason]?.(setup, distribution?.weight_format);
  const command = setup.prepare_command;
  const hint = command ? copy.assetSetup.location : (setup.offline ? copy.assetSetup.offline : '');
  return `<div class="model-asset-setup">
    <strong>${escapeHtml(issue)}</strong>
    ${nextStep ? `<p>${escapeHtml(nextStep)}</p>` : ''}
    ${hint ? `<p>${escapeHtml(hint)}</p>` : ''}
    ${command ? `<code>${escapeHtml(command)}</code>` : ''}
  </div>`;
}

export function modelCardHtml(model, copy, setup, distribution, downloadState) {
  const blocked = Boolean(model.availability_reason) && model.available === false;
  const assetIssue = blocked ? (copy.assetIssues?.[model.availability_reason] || copy.modelUnavailable) : '';
  const state = blocked ? copy.modelUnavailable : model.loaded
    ? (model.healthy === false ? copy.modelError : copy.modelLoaded)
    : (model.process_isolated ? copy.modelSleepingOnDemand : (model.idle_unloaded ? copy.modelSleeping : copy.modelUnloaded));
  const active = Number(model.active_count || 0);
  const provider = providerLabel(model, copy);
  const isolation = model.process_isolated
    ? `${copy.processIsolated} · ${copy.worker} ${model.process_alive ? `${copy.workerOnline}${model.worker_pid ? ` #${model.worker_pid}` : ''}` : copy.workerExited}`
    : copy.threadLocalMemory;
  const quality = model.last_output_quality || {};
  const id = escapeHtml(model.id);
  const modes = (model.modes || []).map(mode => escapeHtml(copy.modeLabels?.[mode] ?? mode)).join(' · ') || '-';
  const lifecycleFact = model.pending_rebuild ? copy.pendingRebuild
    : (model.process_isolated && !model.process_alive ? copy.memoryReclaimable : (model.low_vram_mode ? copy.lowVram : copy.vramNormal));
  return `<article class="model-card ${model.current ? 'current' : ''}">
    <div class="model-card-main">
      <div>
        <h3>${escapeHtml(model.name || model.id)} ${model.current ? `<b class="badge">${escapeHtml(copy.current)}</b>` : ''}</h3>
        <p>${id} · ${escapeHtml(provider)} · ${escapeHtml(isolation)}</p>
      </div>
      <span class="model-state ${blocked || model.healthy === false ? 'bad' : ''}">${escapeHtml(state)}${active ? ` · ${escapeHtml(copy.metricActiveRequests)}: ${active}` : ''}</span>
    </div>
    <div class="model-facts">
      <span>${escapeHtml(copy.cache)} ${escapeHtml(model.loaded ? copy.cacheOccupied : copy.empty)}</span>
      <span>${escapeHtml(copy.modes)} ${modes}</span>
      <span>${escapeHtml(copy.longSilence)} ${escapeHtml(quality.long_silence_count ?? '-')}</span>
      <span>${escapeHtml(copy.timeout)} ${escapeHtml(model.consecutive_timeouts ?? 0)}</span>
      <span>${escapeHtml(lifecycleFact)}</span>
      ${assetIssue && !setup ? `<span>${escapeHtml(assetIssue)}</span>` : ''}
      ${model.fallback_reason ? `<span title="${escapeHtml(model.fallback_reason)}">${escapeHtml(copy.fallbackReason)}${escapeHtml(model.fallback_reason)}</span>` : ''}
    </div>
    ${downloadState === 'running' || setup?.can_download
      ? weightDownloadHtml(id, downloadState, copy)
      : assetIssue && setup ? assetSetupHtml(assetIssue, model.availability_reason, setup, copy, distribution) : ''}
    ${assetDistributionHtml(distribution, copy)}
    <div class="button-row compact">
      <button class="ghost-button small" data-load="${id}" type="button" ${blocked ? 'disabled' : ''}>${escapeHtml(copy.load)}</button>
      <button class="ghost-button small" data-switch="${id}" type="button" ${blocked ? 'disabled' : ''}>${escapeHtml(copy.switch)}</button>
      <button class="ghost-button small" data-unload="${id}" type="button">${escapeHtml(copy.unload)}</button>
      <button class="danger-button small" data-force-unload="${id}" type="button">${escapeHtml(copy.forceStop)}</button>
      <button class="ghost-button small" data-asset-check="${id}" type="button">${escapeHtml(copy.checkAssets)}</button>
      <button class="ghost-button small" data-asset-repair="${id}" type="button" ${model.asset_repair_supported === false ? 'hidden' : ''}>${escapeHtml(copy.repairAssets)}</button>
    </div>
  </article>`;
}

export function modelsHtml(data, copy) {
  return (data.models || []).map(model => modelCardHtml(model, copy, data.asset_setup?.[model.id], data.asset_distribution?.[model.id], data.asset_downloads?.[model.id])).join('')
    || `<p class="empty-state">${escapeHtml(copy.emptyModels)}</p>`;
}

export function fieldBadgeHtml(field, copy) {
  if (field.restart) return `<b class="badge">${escapeHtml(copy.restart)}</b>`;
  if (field.rebuild_moss) return `<b class="badge">${escapeHtml(copy.rebuild)}</b>`;
  return `<b class="badge">${escapeHtml(copy.immediate)}</b>`;
}

export function configFieldHtml(field, value, copy) {
  const key = escapeHtml(field.key);
  if (field.type === 'bool') {
    return `<label class="config-toggle">
      <input data-config-field="${key}" type="checkbox" ${value ? 'checked' : ''}>
      <span class="config-toggle-copy"><b>${escapeHtml(field.label)} ${fieldBadgeHtml(field, copy)}</b>${field.help ? `<small>${escapeHtml(field.help)}</small>` : ''}</span>
    </label>`;
  }
  if (field.type === 'choice') {
    const options = (field.choices || [])
      .map(choice => `<option value="${escapeHtml(choice.value)}" ${String(value) === String(choice.value) ? 'selected' : ''}>${escapeHtml(choice.label)}</option>`)
      .join('');
    return `<label class="config-field">
      <span>${escapeHtml(field.label)} ${fieldBadgeHtml(field, copy)}</span>
      <select data-config-field="${key}">${options}</select>
      ${field.help ? `<small>${escapeHtml(field.help)}</small>` : ''}
    </label>`;
  }
  const type = field.type === 'int' || field.type === 'float' ? 'number' : 'text';
  const byteField = isByteConfigField(field);
  const displayValue = byteField ? bytesToMiB(value) : value;
  const minValue = byteField && field.min != null ? bytesToMiB(field.min) : field.min;
  const maxValue = byteField && field.max != null ? bytesToMiB(field.max) : field.max;
  const stepValue = byteField ? 1 : field.step;
  const min = minValue != null ? ` min="${escapeHtml(minValue)}"` : '';
  const max = maxValue != null ? ` max="${escapeHtml(maxValue)}"` : '';
  const step = stepValue != null ? ` step="${escapeHtml(stepValue)}"` : '';
  const unit = byteField ? ' <b class="badge">MiB</b>' : '';
  const help = byteField ? [copy.byteFieldHint, field.help].filter(Boolean).join(' ') : field.help;
  return `<label class="config-field">
    <span>${escapeHtml(field.label)}${unit} ${fieldBadgeHtml(field, copy)}</span>
    <input data-config-field="${key}" ${byteField ? 'data-config-unit="mib"' : ''} type="${type}" value="${escapeHtml(displayValue)}"${min}${max}${step}>
    ${help ? `<small>${escapeHtml(help)}</small>` : ''}
  </label>`;
}

// These groups have dedicated pages in the admin navigation.
const configSections = ['service', 'audio', 'security', 'idle'];
const cpuFields = new Set(['cpu_limit_percent', 'max_concurrent_requests']);

function sectionFor(field) {
  if (field.key === 'model_source') return 'service';
  if (field.group !== 'service') return field.group;
  if (cpuFields.has(field.key)) return 'cpu';
  if (/^(model_idle_|restart_after_idle_unload_)/.test(field.key)) return 'idle';
  return field.group;
}

const webAccessFields = new Set(['browser_allowed_origins', 'public_status_endpoints', 'trust_proxy_headers']);

export function configTabsPresentation(schema, requestedGroup) {
  const tabs = (schema.groups || []).filter(group => !['advanced', 'text', ...configSections].includes(group.key));
  const activeGroup = tabs.some(group => group.key === requestedGroup) ? requestedGroup : (tabs[0]?.key || 'kokoro');
  const html = tabs.map(group => {
    const selected = group.key === activeGroup;
    return `<button class="${selected ? 'active' : ''}" aria-pressed="${selected}" data-config-group="${escapeHtml(group.key)}" type="button">${escapeHtml(group.label)}</button>`;
  }).join('');
  return frozen({ html, activeGroup });
}

function configGroupPresentation(fields, renderField) {
  const standard = fields.filter(field => !field.advanced);
  const advanced = fields.filter(field => field.advanced);
  return frozen({
    standardHtml: standard.map(renderField).join(''),
    advancedHtml: advanced.map(renderField).join(''),
    hasAdvanced: advanced.length > 0,
  });
}

export function configPresentation(payload, requestedGroup, copy) {
  const schema = payload.schema || {};
  const values = payload.values || {};
  const tabs = configTabsPresentation(schema, requestedGroup);
  const fields = schema.fields || [];
  const renderField = field => configFieldHtml(field, values[field.key] ?? field.default, copy);
  const groups = new Map();
  fields.forEach(field => {
    const group = sectionFor(field);
    if (!groups.has(group)) groups.set(group, []);
    const advancedAccessField = group === 'security' && !webAccessFields.has(field.key);
    groups.get(group).push(advancedAccessField ? { ...field, advanced: true } : field);
  });

  const security = groups.get('security') || [];
  // Put the address users need to configure for reverse proxies first.
  const addressIndex = security.findIndex(field => field.key === 'browser_allowed_origins');
  if (addressIndex > 0) security.unshift(...security.splice(addressIndex, 1));

  return frozen({
    tabsHtml: tabs.html,
    activeGroup: tabs.activeGroup,
    ...configGroupPresentation(groups.get(tabs.activeGroup) || [], renderField),
    cpuHtml: (groups.get('cpu') || []).map(renderField).join(''),
    textHtml: (groups.get('text') || []).map(renderField).join(''),
    sections: frozen(Object.fromEntries(configSections.map(group => [
      group, configGroupPresentation(groups.get(group) || [], renderField),
    ]))),
  });
}

const profileCardHtml = profile => `<button class="profile-card" data-profile="${escapeHtml(profile.key)}" type="button">
    <b>${escapeHtml(profile.label)}</b>
    <span>${escapeHtml(profile.description)}</span>
  </button>`;

export function profilesPresentation(payload) {
  const profiles = payload.schema?.profiles || [];
  const tuning = profiles.filter(profile => !String(profile.key).startsWith('deploy_'));
  const deploy = profiles.filter(profile => String(profile.key).startsWith('deploy_'));
  return frozen({
    tuningHtml: tuning.map(profileCardHtml).join(''),
    deployHtml: deploy.map(profileCardHtml).join(''),
  });
}

export function securityPresentation(data, copy) {
  const security = data.security || {};
  const config = data.config || {};
  const keyState = security.api_key_unavailable ? copy.keyUnavailable
    : security.api_key_enabled ? copy.enabled : copy.disabled;
  const source = security.api_key_auto_generated ? copy.autoGenerated : copy.manualOrEnvironment;
  const items = [
    [copy.publicModelList, config.public_status_endpoints ? copy.yes : copy.no],
    [copy.trustProxyIp, config.trust_proxy_headers ? copy.yes : copy.no],
    [copy.downloadSource, config.model_source_effective || config.model_source || 'auto'],
    [copy.configFile, config.runtime_config_file || '-'],
    [copy.persistentOverrides, config.runtime_config?.exists ? copy.itemCount(config.runtime_config.field_count || 0) : copy.none],
    [copy.adminCredentialSource, security.admin_auth_source || '-'],
    [copy.credentialPersistence, security.admin_credentials?.persisted ? copy.hashSaved : copy.notSaved],
  ];
  return frozen({
    apiKeyStatus: copy.apiKeyStatus(keyState, source, security.api_key_preview || '-'),
    summaryHtml: items.map(([key, value]) => `<div><span>${escapeHtml(key)}</span><b>${escapeHtml(value)}</b></div>`).join(''),
    warningText: security.admin_security_warning || '',
    showWarning: Boolean(security.admin_default_credentials_active),
  });
}

export function qualityHtml(data, copy) {
  const currentModel = (data.models || []).find(model => model.current) || {};
  const quality = currentModel.last_output_quality || {};
  const vram = currentModel.vram || {};
  const measured = vram.available !== false && vram.free_mb != null;
  const total = vram.total_mb == null ? '' : ` / ${vram.total_mb}`;
  let mode = null;
  if (currentModel.low_vram_mode) mode = copy.lowVramProtection;
  else if (currentModel.full_decode_disabled) mode = copy.decodeProtection;
  else if (measured && currentModel.low_vram_mode === false) mode = copy.normal;

  const metrics = items => items.map(([key, value]) => `<div><dt>${escapeHtml(key)}</dt><dd${value == null ? ' class="unavailable"' : ''}>${escapeHtml(value ?? copy.notMeasured)}</dd></div>`).join('');
  return frozen({
    vram: metrics([
      [copy.vramRemaining, measured ? `${vram.free_mb}${total} MB` : null],
      [copy.vramMode, mode],
    ]),
    audio: metrics([
      [copy.longSilence, quality.long_silence_count],
      [copy.maxSilence, quality.max_silence_ms != null ? `${quality.max_silence_ms} ms` : null],
      [copy.silenceRatio, quality.silence_ratio != null ? `${(Number(quality.silence_ratio) * 100).toFixed(1)}%` : null],
      [copy.clipping, quality.clip_ratio != null ? `${(Number(quality.clip_ratio) * 100).toFixed(3)}%` : null],
      [copy.repairedImpulses, quality.repaired_impulses],
      [copy.peak, quality.max_abs_after],
    ]),
  });
}

export function requestsHtml(data, copy) {
  const requests = [...(data.active_requests || [])]
    .sort((left, right) => Number(right.updated_at || 0) - Number(left.updated_at || 0))
    .slice(0, 6);
  return requests.map(request => {
    const status = copy.requestStatuses?.[request.status] || request.status;
    const label = request.error ? `${status} · ${request.error}` : status;
    return `<article class="request-item">
      <b>${escapeHtml(request.model || '-')} · ${escapeHtml(request.voice || '-')}</b>
      <span>${escapeHtml(label || '-')}</span>
      <small>${escapeHtml(request.chars || 0)} ${escapeHtml(copy.characters)} · ${request.elapsed_seconds == null ? escapeHtml(copy.notMeasured) : `${escapeHtml(request.elapsed_seconds)} s`}</small>
    </article>`;
  }).join('') || `<p class="empty-state">${escapeHtml(copy.emptyRequests)}</p>`;
}
