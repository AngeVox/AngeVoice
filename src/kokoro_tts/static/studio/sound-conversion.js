// Only translate complete descriptions. Partial substitutions can lose negation or timing.
const scenes = [
  ['Thunder', '雷声', '打雷声', '打雷'],
  ['Thunderstorm', '雷暴', '雷雨', '雷雨声'],
  ['Thunder and a gentle rain', '雷声和轻柔的雨声', '雷声和小雨', '小雨伴随雷声'],
  ['Rainfall', '雨声', '下雨声', '下雨'],
  ['Light rain', '小雨', '小雨声'],
  ['Heavy rain', '大雨', '大雨声', '暴雨声'],
  ['People chatting in a busy bar', '酒吧嘈杂人声', '酒吧嘈杂声', '酒吧里的人声'],
  ['Cafe ambience', '咖啡馆环境声', '咖啡厅环境声'],
  ['Restaurant chatter', '餐厅人声', '餐厅嘈杂声'],
  ['Birds chirping', '鸟叫', '鸟鸣', '鸟叫声'],
  ['Ocean waves', '海浪声', '海浪'],
  ['Wind blowing', '风声', '刮风声'],
  ['Footsteps', '脚步声'],
  ['Knocking on a door', '敲门声'],
];
const phrases = new Map(scenes.flatMap(([en, ...names]) => names.map(name => [name, en])));

export async function englishSound(text, api) {
  const match = phrases.get(text.trim().replace(/[。！!，,.]+$/u, '').trim());
  if (match) return match;
  const pair = { sourceLanguage: 'zh', targetLanguage: 'en' };
  // Never trigger a language pack download or send prompts to a remote service.
  if (!api || await api.availability(pair) !== 'available') return '';
  const translator = await api.create(pair);
  try {
    const result = (await translator.translate(text)).trim();
    return /[a-z]/i.test(result) && !/[\p{Script=Han}<>\u0000-\u001f]/u.test(result) ? result : '';
  } finally {
    translator.destroy?.();
  }
}

export function bindSoundConversion(form, text, t) {
  const button = form.querySelector('#ming-convert');
  const field = form.querySelector('[data-prompt-key="omni_sound_english"]');
  const status = form.querySelector('#ming-convert-status');
  if (!field || !button || !status) {
    return { sourceChanged() {}, invalidate() {}, pending: () => false };
  }
  let revision = 0;
  let suggested = false;

  function invalidate() {
    revision++;
    status.textContent = '';
    button.disabled = false;
  }
  function sourceChanged() {
    if (field.disabled) return;
    if (suggested) field.value = '';
    suggested = false;
    invalidate();
  }
  text.addEventListener('input', sourceChanged);
  field.addEventListener('input', () => {
    suggested = false;
    invalidate();
  });
  button.addEventListener('click', async () => {
    const source = text.value.trim();
    if (!/\p{Script=Han}/u.test(source)) {
      status.textContent = t('ming.sound_input');
      return;
    }
    if (field.value.trim()) {
      status.textContent = t('ming.sound_keep');
      field.focus();
      return;
    }
    const current = ++revision;
    button.disabled = true;
    status.textContent = t('ming.sound_busy');
    let result = '';
    try {
      result = await englishSound(source, globalThis.Translator);
    } catch {
      // Unavailable on some browsers and insecure LAN origins.
    }
    if (current !== revision) return;
    invalidate();
    if (field.disabled || field.value.trim() || text.value.trim() !== source) return;
    if (!result || Array.from(result).length > Number(field.dataset.promptLimit)) {
      status.textContent = t('ming.sound_manual');
      return;
    }
    suggested = true;
    field.value = result;
    status.textContent = t('ming.sound_check');
    field.focus();
  });
  return { sourceChanged, invalidate, pending: () => button.disabled };
}
