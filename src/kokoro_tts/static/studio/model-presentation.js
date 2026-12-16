function translated(translate, key, params = null) {
  if (typeof translate !== 'function') {
    throw new TypeError('A translation function is required for model presentation');
  }
  return translate(key, params);
}

export function modelLabel(model, translate) {
  if (!model) return translated(translate, 'studio.model.unknown');
  const name = model.name || model.id;
  if (model.available !== false) return name;
  const reason = model.availability_reason;
  if (reason === 'missing_weights') return translated(translate, 'studio.model.missing_weights', { name });
  if (reason === 'missing_library') return translated(translate, 'studio.model.missing_library', { name });
  if (reason === 'wrong_weight_size') return translated(translate, 'studio.model.invalid_weights', { name });
  if (reason === 'missing_model_spec') return translated(translate, 'studio.model.missing_spec', { name });
  return translated(translate, 'studio.model.disabled', { name });
}

export function runtimeProviderLabel(model, translate) {
  const provider = String(model?.actual_provider || model?.runtime_provider || model?.provider || '').toLowerCase();
  const display = provider === 'cuda_pytorch' || provider === 'cuda' ? 'CUDA'
    : provider === 'cpu_onnx_int8' ? 'CPU ONNX INT8'
      : provider === 'cpu' ? 'CPU' : (provider || translated(translate, 'studio.model.loaded'));
  return model?.fallback
    ? translated(translate, 'studio.model.fallback', { provider: display })
    : display;
}
