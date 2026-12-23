"""Studio prompt controls keep per-task drafts without sending hidden fields."""

from pathlib import Path
import subprocess


def test_ming_prompt_fields_follow_task_and_catalog_schema():
    module = Path(__file__).resolve().parents[1] / "src/kokoro_tts/static/studio/ming-prompt-fields.js"
    script = """
        import assert from 'node:assert/strict';
        const { createMingPromptFields } = await import(process.argv[1]);
        function group(task, ...keys) {
          const panel = { dataset: { promptTask: task }, open: false, querySelectorAll: () => fields };
          const fields = keys.map(key => {
            const label = { querySelector: () => ({ textContent: key }) };
            return { dataset: { promptKey: key }, type: key.endsWith('seconds') ? 'number' : 'text',
              value: '', setCustomValidity(error) { this.error = error; }, get valueAsNumber() { return Number(this.value); },
              closest(selector) { return selector === 'label' ? label : panel; },
              checkValidity() { return !this.error && (this.type !== 'number' || this.value === '' ||
                (Number.isInteger(+this.value) && +this.value >= this.min && +this.value <= this.max)); },
              focus() { this.focused = true; }, reportValidity() {} };
          });
          return panel;
        }
        const en = 'omni_sound_english', mood = 'omni_music_mood', duration = 'omni_music_duration_seconds';
        const sound = group('sound', en), music = group('music', mood, duration);
        const form = createMingPromptFields({ querySelectorAll: () => [sound, music] }, key => key);
        const fields = [{key: en, max_length: 240}, {key: mood, max_length: 120},
                        {key: duration, minimum: 1, maximum: 30}];
        const [english] = sound.querySelectorAll(), [style, seconds] = music.querySelectorAll();
        form.render('sound', fields);
        assert.ok(!sound.hidden && music.hidden && form.owns(en));
        assert.deepEqual(form.collect(), {});
        english.value = '  Bird calls  ';
        assert.deepEqual(form.collect(), {[en]: 'Bird calls'});
        english.value = 'bird<storm>';
        assert.equal(form.validate(name => assert.equal(name, en)), false);
        english.value = '💡'.repeat(240);
        assert.ok(form.validate(assert.fail));  // Same code-point limit as the API, not UTF-16 units.
        english.value += '!';
        assert.equal(form.validate(name => assert.equal(name, en)), false);
        english.value = 'Bird calls';
        form.render('music', fields);
        style.value = '   ';
        assert.deepEqual(form.collect(), {});
        style.value = '  浪漫  '; seconds.value = '12';
        assert.deepEqual(form.collect(), {[mood]: '浪漫', [duration]: 12});
        seconds.value = '31';
        assert.equal(form.validate(name => assert.equal(name, duration)), false);
        assert.ok(seconds.focused && music.open);
        form.render('read', fields);
        assert.ok(sound.hidden && music.hidden && form.validate(assert.fail));
        assert.deepEqual(form.collect(), {});
        form.render('sound', fields);
        assert.deepEqual(form.collect(), {[en]: 'Bird calls'});
        form.render('music', fields.slice(0,2));
        assert.ok(seconds.disabled && form.validate(assert.fail));
        assert.deepEqual(form.collect(), {[mood]: '浪漫'});
        form.render('sound', []);
        assert.ok(sound.hidden);
        assert.deepEqual(form.collect(), {});
    """
    subprocess.run(["node", "--input-type=module", "-e", script, module.as_uri()], check=True)


def test_ming_scene_reference_only_needs_recording_not_transcript():
    module = Path(__file__).resolve().parents[1] / "src/kokoro_tts/static/studio/ming-omni.js"
    script = """
        import assert from 'node:assert/strict';
        const { mingOmniSelection } = await import(process.argv[1]);
        const pick = (task, background) => mingOmniSelection(task, background, 'birds', '', 42);
        assert.equal(pick('clone', 'none').requiresTranscript, true);
        for (const kind of ['music', 'sound']) {
          const selected = pick('clone', kind);
          assert.equal(selected.clone, true);
          assert.equal(selected.requiresTranscript, false);
          assert.equal(selected.transport, 'offline');
          assert.equal(selected.params.omni_mode, 'speech_' + kind);
        }
        assert.equal(pick('sound', 'none').requiresTranscript, false);
    """
    subprocess.run(["node", "--input-type=module", "-e", script, module.as_uri()], check=True)


def test_local_sound_suggestions_and_stale_results():
    module = Path(__file__).resolve().parents[1] / "src/kokoro_tts/static/studio/sound-conversion.js"
    script = """
        import assert from 'node:assert/strict';
        const { englishSound, bindSoundConversion } = await import(process.argv[1]);
        assert.equal(await englishSound('酒吧嘈杂人声。'), 'People chatting in a busy bar');
        assert.equal(await englishSound('雷声和轻柔的雨声'), 'Thunder and a gentle rain');
        assert.equal(await englishSound('只有雨声，没有雷声'), '');
        let downloaded = false;
        const api = {availability: async () => 'downloadable', create() { downloaded = true; }};
        assert.equal(await englishSound('近处有溪流', api), '');
        assert.equal(downloaded, false);

        const element = () => ({ value: '', addEventListener(e, f) { this[e] = f; }, focus() {} });
        const button = element(), field = element(), text = element(), status = element();
        field.dataset = {promptLimit: '240'};
        const form = {querySelector: key => key.startsWith('[') ? field :
            key.endsWith('status') ? status : button};
        const conversion = bindSoundConversion(form, text, key => key);
        text.value = '雨声。';
        await button.click();
        assert.equal(field.value, 'Rainfall');
        text.value = '雷声'; text.input();
        assert.equal(field.value, '');
        field.value = 'My edit'; field.input();
        await button.click();
        assert.equal(field.value, 'My edit');
        field.value = ''; field.input();
        text.value = '近处有溪流';
        let cleaned = 0;
        globalThis.Translator = {availability: async () => 'available',
            create: async () => ({translate: async () => 'Running water', destroy() { cleaned++; }})};
        const pending = button.click();
        assert.equal(conversion.pending(), true);
        text.value = '树叶声'; text.input();
        await pending;
        assert.equal(conversion.pending(), false);
        assert.equal(field.value, '');
        text.value = '近处有溪流';
        await button.click();
        assert.equal(field.value, 'Running water');
        assert.equal(cleaned, 2);
    """
    subprocess.run(["node", "--input-type=module", "-e", script, module.as_uri()], check=True)
