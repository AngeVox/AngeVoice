export function requestStatuses(t) {
  return {
    queued: t('presentation.request_queued'),
    running: t('presentation.request_running'),
    streaming: t('presentation.request_streaming'),
    loading: t('presentation.request_loading'),
    processing: t('presentation.request_processing'),
    cancelling: t('presentation.request_cancelling'),
    cancelled: t('presentation.request_cancelled'),
    done: t('presentation.request_done'),
    error: t('presentation.request_error'),
    timeout: t('presentation.request_timeout'),
  };
}
