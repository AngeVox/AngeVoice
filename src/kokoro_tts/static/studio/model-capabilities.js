export function modelNeedsWake(model) {
  return Boolean(
    model &&
    model.available !== false &&
    (model.loaded === false || model.idle_unloaded === true)
  );
}

export function modelParameterSchema(model) {
  return Array.isArray(model?.parameter_schema) ? model.parameter_schema : [];
}

export function modelRequiresPromptAudio(model) {
  return Boolean(model?.requires_prompt_audio);
}

export function modelRequiresPromptText(model) {
  return Boolean(model?.requires_prompt_text);
}

export function modelSupportsVoiceClone(model) {
  const declared = model?.voice_clone_supported ?? model?.supports_clone ?? model?.voice_clone_enabled;
  if (declared !== undefined) return Boolean(declared);
  if (Array.isArray(model?.modes)) return model.modes.includes('voice_clone');
  // Legacy catalogs did not publish explicit capabilities.
  return model?.backend === 'moss-tts-nano-onnx' || String(model?.id || '').startsWith('moss');
}
