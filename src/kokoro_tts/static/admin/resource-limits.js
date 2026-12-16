// Only report what the running service observed. Editing a draft does not change its limits.
export function cpuLimitSummary(limit, t) {
  const positive = value => Number.isFinite(value) && value > 0;
  const cores = value => {
    if (!positive(value)) return t('resources.unknown');
    const count = Number(value.toPrecision(4));
    return count === 1 ? t('resources.one_core', { count }) : t('resources.cores', { count });
  };
  const unavailable = { rows: [], message: t('resources.unavailable'), pending: false };
  if (!limit || !Number.isInteger(limit.percent) || limit.percent < 0 || limit.percent > 100
      || !positive(limit.effective_cpus)) return unavailable;

  const disabled = limit.mode === 'disabled' && limit.percent === 0;
  const hard = limit.mode === 'hard' && positive(limit.quota_cpus);
  const soft = limit.mode === 'soft';
  if (!disabled && (!(hard || soft) || !limit.percent || !positive(limit.target_cpus))) return unavailable;

  const rows = [
    [t('resources.active'), disabled ? t('resources.no_app_limit') : t('resources.percent', { percent: limit.percent })],
    [t('resources.available'), cores(limit.effective_cpus)],
    [t('resources.quota'), cores(limit.quota_cpus)],
  ];
  if (Number.isInteger(limit.active_concurrency) && limit.active_concurrency > 0) {
    rows.push([t('resources.concurrency'), String(limit.active_concurrency)]);
  }
  if (!disabled) {
    if (positive(limit.base_cpus)) rows.push([t('resources.base'), cores(limit.base_cpus)]);
    rows.push([t('resources.budget'), cores(limit.target_cpus)]);
    if (Number.isInteger(limit.threads) && limit.threads > 0) {
      rows.push([t('resources.pool'), String(limit.threads)]);
    }
  }
  if (soft && !positive(limit.quota_cpus) && limit.target_cpus >= 0.01) {
    // The fnOS wizard accepts at most two decimal places. Never round the cap up.
    const cap = Math.floor(limit.target_cpus * 100 + 1e-9) / 100;
    rows.push([t('resources.suggested_cap'), cores(cap)]);
  }
  const message = disabled ? t('resources.disabled')
    : hard ? t('resources.hard') : t('resources.soft');
  return { rows, message, pending: limit.pending_restart === true };
}

export function renderCpuLimit(card, limit, t) {
  const { rows, message, pending } = cpuLimitSummary(limit, t);
  const doc = card.ownerDocument;
  const values = rows.map(([name, value]) => {
    const entry = doc.createElement('div');
    const term = doc.createElement('dt');
    const detail = doc.createElement('dd');
    term.textContent = name;
    detail.textContent = value;
    entry.append(term, detail);
    return entry;
  });
  card.querySelector('dl').replaceChildren(...values);
  card.querySelector('[data-cpu-mode]').textContent = message;
  card.querySelector('[data-cpu-restart]').hidden = !pending;
  card.querySelector('[data-cpu-quota]').hidden = !rows.length || (limit.mode !== 'soft' && !(limit.quota_cpus > 0));
}
