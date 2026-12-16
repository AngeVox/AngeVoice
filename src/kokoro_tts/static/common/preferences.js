// Non-sensitive display preferences only. A full or blocked browser store
// must not prevent Studio from starting or submitting a synthesis request.
const temporary = new Map();

export function readPreference(key) {
  if (temporary.has(key)) return temporary.get(key);
  try { return localStorage.getItem(key); } catch { return null; }
}

export function savePreference(key, value) {
  try {
    localStorage.setItem(key, value);
    temporary.delete(key);
  } catch {
    temporary.set(key, String(value));
  }
}
