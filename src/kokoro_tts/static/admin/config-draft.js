export function recordDraft(drafts, input) {
  const key = input.dataset?.configField;
  if (!key) return false;
  input.ariaInvalid = null;
  let value = input.value;
  let initial = input.defaultValue;
  if (input.type === 'checkbox') {
    value = input.checked;
    initial = input.defaultChecked;
  } else if (input.options) {
    initial = Array.from(input.options).find(option => option.defaultSelected)?.value ?? input.options[0]?.value;
  }
  if (value === initial) drafts.delete(key);
  else drafts.set(key, {value, unit: input.dataset.configUnit});
  return true;
}

// Check the same numeric bounds as the API before a cross-panel save.
// MiB fields have already been converted to whole bytes at this point.
export function numericError(field, draft, number, t) {
  const integer = field.type === 'int';
  const valid = String(draft.value).trim() && Number.isFinite(number)
    && (!integer || Number.isSafeInteger(number))
    && (field.min == null || number >= field.min)
    && (field.max == null || number <= field.max);
  if (valid) return '';
  if (field.key === 'cpu_limit_percent') return t('resources.invalid_cpu');
  if (draft.unit === 'mib' || field.min == null || field.max == null) {
    return t('error.invalid_config_value');
  }
  const range = {min: field.min, max: field.max};
  return integer ? t('error.config_integer_range', range) : t('error.config_number_range', range);
}

// A successful write carries the normalized values, even if the next GET
// fails. Never compare a later undo against the pre-save input defaults.
export function savedConfigBaseline(previous, snapshot) {
  const values = {...previous.values};
  for (const key of Object.keys(values)) {
    if (Object.hasOwn(snapshot, key)) values[key] = snapshot[key];
  }
  return {...previous, values, config: snapshot, runtime_config: snapshot.runtime_config};
}
