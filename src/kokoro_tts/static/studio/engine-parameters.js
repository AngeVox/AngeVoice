import { getCurrentLocale, translate as t } from '../common/i18n.js';
import { modelParameterSchema } from './model-capabilities.js';

function parameterCopy() {
  return {
    omni_seed: [t('engine.parameter.seed'), t('engine.parameter.seed_help')],
    cosyvoice3_seed: [t('engine.parameter.seed'), t('engine.parameter.seed_help')],
    zipvoice_num_steps: [t('engine.parameter.steps'), t('engine.parameter.steps.help')],
    zipvoice_remove_long_sil: [t('engine.parameter.remove_silence'), t('engine.parameter.remove_silence.help')],
  };
}

function parameterField(doc, spec, value, copy, languageNames) {
  const field = doc.createElement('label');
  field.className = 'field engine-parameter-field';
  const title = doc.createElement('span');
  const [label, description] = copy[spec.key] || [spec.label || spec.key, spec.description || ''];
  title.textContent = label;
  let input;

  if (spec.type === 'boolean') {
    field.classList.add('toggle-row');
    input = doc.createElement('input');
    input.type = 'checkbox';
    input.checked = Boolean(value);
    field.append(input, title);
  } else {
    if (spec.type === 'enum') {
      input = doc.createElement('select');
      for (const choice of spec.choices || []) {
        const option = doc.createElement('option');
        option.value = String(choice);
        option.textContent = spec.key === 'language' && languageNames
          ? (languageNames.of(String(choice)) || String(choice))
          : String(choice);
        input.appendChild(option);
      }
    } else if (spec.type === 'string') {
      input = doc.createElement('textarea');
      input.rows = 2;
      field.classList.add('full');
      if (spec.min_length !== undefined) input.minLength = spec.min_length;
      if (spec.max_length !== undefined) input.maxLength = spec.max_length;
      input.placeholder = description;
    } else {
      input = doc.createElement('input');
      input.type = 'number';
      input.step = '1';
      if (spec.minimum !== undefined) input.min = String(spec.minimum);
      if (spec.maximum !== undefined) input.max = String(spec.maximum);
    }
    input.value = String(value ?? '');
    field.append(title, input);
  }

  input.required = Boolean(spec.required);
  input.dataset.engineParameter = spec.key;
  input.dataset.parameterType = spec.type;
  input.title = description;
  return field;
}

export function createEngineParameters({ basicPanel, basicFields, advancedPanel, advancedFields }) {
  const doc = basicPanel.ownerDocument;
  const drafts = new Map();
  let modelId;
  let viewKey;

  function inputs() {
    return [basicFields, advancedFields].flatMap(group => [...group.querySelectorAll('[data-engine-parameter]')]);
  }

  function collect() {
    const params = {};
    for (const input of inputs()) {
      const { engineParameter: key, parameterType: type } = input.dataset;
      if (type === 'boolean') {
        params[key] = input.checked;
      } else if (type === 'string' || type === 'enum') {
        if (input.value.trim()) params[key] = input.value.trim();
      } else if (input.value !== '' && Number.isFinite(input.valueAsNumber)) {
        params[key] = input.valueAsNumber;
      }
    }
    return params;
  }

  function render(model) {
    const schema = modelParameterSchema(model);
    const locale = getCurrentLocale();
    const nextKey = JSON.stringify([model?.id, locale, schema]);
    if (viewKey === nextKey) return;
    if (modelId) {
      const values = Object.fromEntries(inputs().map(input => [
        input.dataset.engineParameter, input.type === 'checkbox' ? input.checked : input.value,
      ]));
      drafts.set(modelId, { values, advancedOpen: advancedPanel.open });
    }
    modelId = model?.id;
    viewKey = nextKey;

    const draft = drafts.get(modelId);
    const copy = parameterCopy();
    const languageNames = typeof Intl.DisplayNames === 'function' && schema.some(spec => spec.key === 'language')
      ? new Intl.DisplayNames([locale], { type: 'language' })
      : null;
    const basic = [];
    const advanced = [];
    for (const spec of schema) {
      const value = draft?.values[spec.key] ?? spec.default;
      const field = parameterField(doc, spec, value, copy, languageNames);
      (spec.advanced && !spec.required ? advanced : basic).push(field);
    }
    basicFields.replaceChildren(...basic);
    advancedFields.replaceChildren(...advanced);
    basicPanel.hidden = !basic.length;
    advancedPanel.hidden = !advanced.length;
    advancedPanel.open = Boolean(advanced.length && draft?.advancedOpen);
  }

  function validate(onRequired) {
    for (const input of inputs()) {
      const missing = input.required && !input.value.trim();
      if (!missing && input.checkValidity()) continue;
      if (advancedFields.contains(input)) advancedPanel.open = true;
      if (missing) {
        onRequired(input.labels[0].textContent);
        input.focus();
      } else {
        input.reportValidity();
      }
      return false;
    }
    return true;
  }

  return { render, collect, validate };
}
