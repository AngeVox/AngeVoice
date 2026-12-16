// The ordinary model-owned profile form remains separate. This dialog only
// writes to the shared store; an imported profile is never an edit target.
function newVoiceId() {
  // randomUUID is unavailable on plain HTTP LAN origins.
  const bytes = crypto.getRandomValues(new Uint8Array(12));
  return 'ref_' + Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
}

export function createSharedVoiceEditor({
  root, requests, translate, authorize, onProgress, getRecording, recordingActive, onSaved,
}) {
  const byId = id => root.getElementById(id);
  const dialog = byId('shared-editor');
  const form = byId('shared-form');
  const name = byId('shared-name');
  const transcript = byId('shared-transcript');
  const sourceText = byId('prompt-text');
  const feedback = byId('shared-feedback');
  const remove = byId('shared-delete');
  const save = byId('shared-save');
  const close = byId('shared-close');
  let draft;
  let confirming = false;

  function busy(pending) {
    form.setAttribute('aria-busy', String(pending));
    name.disabled = transcript.disabled = save.disabled = remove.disabled = close.disabled = pending;
  }

  function message(text = '') {
    feedback.textContent = text;
    feedback.hidden = !text;
  }

  function resetConfirmation() {
    confirming = false;
    remove.textContent = translate('profile.delete');
    message();
  }

  function reset() {
    draft = null;
    if (dialog.open) dialog.close();
    form.reset();
    busy(false);
    resetConfirmation();
  }

  function open(profile = null) {
    if (!authorize()) return;
    const file = getRecording();
    const needsTranscript = !profile && byId('reference-transcript').hidden;
    if (!profile) {
      if (recordingActive()) {
        onProgress('profile.shared_stop', null, true);
        byId('stop-record-reference-btn').focus();
        return;
      }
      if (!file || !/\.wav$/i.test(file.name)) {
        onProgress('profile.shared_wav', null, true);
        byId('prompt-audio-picker').focus();
        return;
      }
      if (!needsTranscript && !sourceText.value.trim()) {
        onProgress('studio.synthesis.http.prompt_text_required', null, true);
        sourceText.focus();
        return;
      }
    }
    reset();
    draft = { file, profile, promptText: needsTranscript ? '' : sourceText.value.trim() };
    byId('shared-help').hidden = Boolean(profile);
    byId('shared-transcript-field').hidden = !needsTranscript;
    transcript.required = needsTranscript;
    remove.hidden = !profile;
    name.value = profile?.name || profile?.voice_id || '';
    dialog.showModal();
    name.focus();
  }

  async function write(action, args, failure) {
    if (!draft || save.disabled) return;
    const current = draft;
    busy(true);
    message(translate('profile.shared_pending'));
    try {
      const response = await requests[action]({ engineId: 'shared', ...args });
      if (!response.ok) throw new Error(await requests.readError(response));
      const data = await response.json();
      if (current !== draft) return;
      if (action === 'delete' ? !data.deleted : !data.profile?.voice_id) throw new Error();
      reset();
      onSaved(action, data.profile || current.profile);
    } catch (error) {
      if (current !== draft) return;
      busy(false);
      resetConfirmation();
      message(error?.message || translate(failure));
    }
  }

  form.addEventListener('submit', event => {
    event.preventDefault();
    if (!draft || save.disabled) return;
    const label = name.value.trim();
    if (!label) {
      message(translate('profile.name_required'));
      name.focus();
      return;
    }
    if (draft.profile) {
      void write('update', { voiceId: draft.profile.voice_id, name: label }, 'profile.update_failed');
      return;
    }
    const promptText = draft.promptText || transcript.value.trim();
    if (!promptText) {
      message(translate('studio.synthesis.http.prompt_text_required'));
      transcript.focus();
      return;
    }
    void write('save', { voiceId: newVoiceId(), file: draft.file, name: label, promptText }, 'profile.save_failed');
  });
  remove.addEventListener('click', () => {
    if (!draft?.profile || remove.disabled) return;
    if (!confirming) {
      confirming = true;
      message(translate('profile.confirm_delete', { name: draft.profile.name || draft.profile.voice_id }));
      remove.textContent = translate('profile.confirm_delete_button');
      return;
    }
    void write('delete', { voiceId: draft.profile.voice_id }, 'profile.delete_failed');
  });
  form.addEventListener('input', resetConfirmation);
  close.addEventListener('click', reset);
  dialog.addEventListener('cancel', event => {
    event.preventDefault();
    if (!save.disabled) reset();
  });
  byId('shared-save-open').addEventListener('click', () => open());
  return { open, reset };
}
