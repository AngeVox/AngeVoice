// Use the native form's submit path for both Enter and the Save button.
// Keep session persistence and catalog refresh in the application.
export function bindAccessDialog(els, { save, remove }) {
  const {
    settingsDialog: dialog, settingsForm: form, tokenInput: input,
    saveTokenBtn: saveButton, clearTokenBtn: removeButton,
  } = els;

  async function perform(action) {
    if (saveButton.disabled) return;
    saveButton.disabled = removeButton.disabled = input.readOnly = true;
    form.setAttribute('aria-busy', 'true');
    try {
      await action();
    } finally {
      saveButton.disabled = removeButton.disabled = input.readOnly = false;
      form.setAttribute('aria-busy', 'false');
      if (dialog.open) input.focus();
    }
  }

  function open() {
    input.value = '';
    dialog.showModal();
  }

  els.settingsBtn.addEventListener('click', open);
  els.accessBtn.addEventListener('click', open);
  els.settingsClose.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => {
    els.settingsFeedback.hidden = true;
    input.value = '';
  });
  form.addEventListener('submit', event => {
    event.preventDefault();
    void perform(() => save(input.value.trim()));
  });
  removeButton.addEventListener('click', () => { void perform(remove); });
}
