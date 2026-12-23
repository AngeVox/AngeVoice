// Studio owns the layout; the advertised schema decides which fields can be sent.
export function createMingPromptFields(root, t) {
  const groups = [...root.querySelectorAll('[data-prompt-task]')].map(panel => ({
    panel, inputs: [...panel.querySelectorAll('[data-prompt-key]')],
  }));
  const inputs = groups.flatMap(group => group.inputs);
  const owned = new Set(inputs.map(input => input.dataset.promptKey));

  function render(task, fields) {
    const schema = new Map(fields.map(spec => [spec.key, spec]));
    for (const { panel, inputs } of groups) {
      for (const input of inputs) {
        const spec = schema.get(input.dataset.promptKey);
        input.disabled = panel.dataset.promptTask !== task || !spec;
        input.closest('label').hidden = input.disabled;
        if (!spec) continue;
        input.dataset.promptLimit = spec.max_length ?? '';
        if (spec.minimum != null) input.min = spec.minimum;
        if (spec.maximum != null) input.max = spec.maximum;
        if (spec.minimum != null && spec.maximum != null) input.placeholder = spec.minimum + '–' + spec.maximum;
      }
      panel.hidden = inputs.every(input => input.disabled);
    }
  }

  function collect() {
    const params = {};
    for (const input of inputs) {
      if (input.disabled || !input.value.trim()) continue;
      const value = input.type === 'number' ? input.valueAsNumber : input.value.trim();
      if (typeof value !== 'number' || Number.isFinite(value)) params[input.dataset.promptKey] = value;
    }
    return params;
  }

  function invalid(input) {
    const value = input.value.trim();
    const limit = Number(input.dataset.promptLimit);
    const error = /[<>\u0000-\u001f]/u.test(value) ? t('ming.prompt_characters')
      : limit && Array.from(value).length > limit ? t('ming.field_too_long', { limit }) : '';
    input.setCustomValidity(error);
    return !input.checkValidity();
  }

  function validate(onInvalid) {
    const input = inputs.find(input => !input.disabled && invalid(input));
    if (!input) return true;
    const panel = input.closest('details');
    if (panel) panel.open = true;
    onInvalid(input.closest('label').querySelector('span').textContent);
    input.focus();
    input.reportValidity();
    return false;
  }

  return { owns: key => owned.has(key), render, collect, validate };
}
