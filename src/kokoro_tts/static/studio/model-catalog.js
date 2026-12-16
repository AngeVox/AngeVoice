// Selection policy belongs to the catalog, not to any model family.
export function selectCatalogModel(models, previousId = '', preferredId = '') {
  const available = models.filter(model => model.available !== false);
  return models.find(model => model.id === previousId)?.id
    || available.find(model => model.id === preferredId)?.id
    || available.find(model => model.current)?.id
    || available[0]?.id
    || models.find(model => model.id === preferredId)?.id
    || models[0]?.id
    || '';
}
