import { bindSoundConversion } from './sound-conversion.js';
import { createMingPromptFields } from './ming-prompt-fields.js';
import { modelParameterSchema, modelSupportsVoiceClone } from './model-capabilities.js';

// Request mode selection is independent from the transport and model cache.
const tasks = new Set(["read", "clone", "music", "sound"]);

export function mingOmniSelection(task, bg, background, style, seed, balance = 10) {
  if (!tasks.has(task)) throw new TypeError("Unknown Ming-Omni task");
  const narration = task === "read" || task === "clone";
  const mix = narration && ["sound", "music"].includes(bg);
  const mode = mix ? ("speech_" + bg) : narration ? "speech" : task;
  const params = { omni_mode: mode };
  if (seed !== undefined && seed !== "" && seed !== null) params.omni_seed = seed;
  if (mix) {
    params.omni_background = String(background || "").trim();
    params.omni_snr_db = Number(balance);
  }
  if (task === "read" && String(style || "").trim()) params.omni_style = String(style).trim();
  return { params, transport: mode === "speech" ? "streamable" : "offline",
           clone: task === "clone", requiresTranscript: task === "clone" && !mix, narration, mixed: mix, task,
           textLimit: mode === "speech" ? Infinity : 240 };
}

// The schema owns which Omni tasks and settings exist. Keep UI-specific
// controls out of the generic parameter panel, but allow new advanced fields.
const taskFields = new Set(['omni_mode', 'omni_background', 'omni_style', 'omni_snr_db']);

export function createOmniControls(els, engineParameters, t) {
  const conversion = bindSoundConversion(els.form, els.text, t);
  const prompts = createMingPromptFields(els.form, t);
  let task = null;
  let mixing = false;
  let style = false;
  let balance = false;

  function selection() {
    if (!task) return null;
    const values = engineParameters.collect();
    const selected = mingOmniSelection(task, mixing ? els.mingBackgroundType.value : 'none',
      els.mingBackground.value, style ? els.mingStyle.value : '', values.omni_seed, els.mingBalance.value);
    if (!balance) delete selected.params.omni_snr_db;
    return { ...selected, params: { ...values, ...selected.params, ...prompts.collect() } };
  }

  function sync(model) {
    const fields = modelParameterSchema(model);
    const mode = fields.find(field => field.key === 'omni_mode');
    const choices = mode?.choices || [];
    const supports = key => !model.modes?.length || model.modes.includes(key);
    const has = key => fields.some(field => field.key === key);
    const options = {
      read: choices.includes('speech') && supports('voice_design'),
      clone: choices.includes('speech') && modelSupportsVoiceClone(model),
      music: choices.includes('music') && supports('music_generation'),
      sound: choices.includes('sound') && supports('sound_generation'),
    };
    const buttons = [...els.mingControls.querySelectorAll('input')];
    const first = buttons.find(button => options[button.value]);
    task = (buttons.find(button => button.checked && options[button.value]) || first)?.value;
    els.mingControls.hidden = els.mingOptions.hidden = !task;
    prompts.render(task, fields);
    if (task !== "sound") conversion.invalidate();
    const genericFields = fields.filter(x => !prompts.owns(x.key) && (!task || !taskFields.has(x.key)));
    engineParameters.render({ ...model, parameter_schema: genericFields });
    if (!task) return null;
    for (const button of buttons) {
      button.disabled = button.parentElement.hidden = !options[button.value];
      button.checked = button.value === task;
    }
    style = has('omni_style');
    balance = has('omni_snr_db');
    mixing = supports('background_mix') && has('omni_background') &&
      (choices.includes('speech_sound') || choices.includes('speech_music'));
    for (const option of els.mingBackgroundType.options) {
      const enabled = option.value === 'none' || (mixing && choices.includes('speech_' + option.value));
      option.disabled = option.hidden = !enabled;
      if (!enabled && option.selected) els.mingBackgroundType.value = 'none';
    }
    const selected = selection();
    els.mingScene.hidden = !selected.narration || !mixing;
    els.mingBackgroundField.hidden = !selected.mixed;
    els.mingBalanceField.hidden = !selected.mixed || !balance;
    const summary = els.mingScene.querySelector('summary');
    summary.dataset.i18n = selected.mixed ? 'ming.with_' + els.mingBackgroundType.value : 'ming.scene';
    summary.textContent = !selected.mixed ? t('ming.scene')
      : els.mingBackgroundType.value === 'music' ? t('ming.with_music') : t('ming.with_sound');
    els.mingOfflineHint.hidden = selected.transport !== 'offline';
    return selected;
  }

  function render(model) {
    const selected = sync(model);
    const type = selected?.task;
    els.form.dataset.task = type || '';
    els.mingStyleField.hidden = type !== 'read' || !style;
    els.previewBtn.hidden = Boolean(selected && (!selected.narration || selected.mixed));
    els.composeTitle.dataset.i18n = type === 'music' || type === 'sound' ? 'ming.generate_' + type : 'compose.title';
    els.composeTitle.textContent = type === 'music' ? t('ming.generate_music')
      : type === 'sound' ? t('ming.generate_sound') : t('compose.title');
    const promptKey = type === 'music' ? 'ming.music_prompt' : type === 'sound' ? 'ming.sound_prompt' : 'compose.placeholder';
    els.text.placeholder = type === 'music' ? t('ming.music_prompt')
      : type === 'sound' ? t('ming.sound_prompt') : t('compose.placeholder');
    els.text.dataset.i18nPlaceholder = promptKey;
    els.text.setAttribute('aria-label', els.text.placeholder);
    els.text.dataset.i18nAriaLabel = promptKey;
    return selected;
  }
  return { selection, render, validate: prompts.validate, sourceChanged: conversion.sourceChanged, converting: conversion.pending };
}
