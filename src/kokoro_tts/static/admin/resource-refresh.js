// A resource owns its in-flight request and last successful timestamp.
export function createResourceRefresh({ load, apply, onStateChange }) {
  let state = { phase: 'loading', updatedAt: null };
  let controller;

  function setState(phase, updatedAt = state.updatedAt) {
    state = { phase, updatedAt };
    onStateChange(state);
  }

  async function refresh() {
    controller?.abort();
    const current = new AbortController();
    controller = current;
    setState('loading');
    try {
      const payload = await load(current.signal);
      if (controller !== current) return false;
      apply(payload);
      setState('ready', Date.now());
      return true;
    } catch {
      if (controller === current) setState('failed');
      return false;
    }
  }

  return { refresh, get state() { return state; } };
}
