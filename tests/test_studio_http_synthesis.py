from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess


ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = ROOT / "src" / "kokoro_tts"
APP = PACKAGE_ROOT / "static" / "app.js"
MODULE = PACKAGE_ROOT / "static" / "studio" / "http-synthesis.js"
DEBT = ROOT / "tests" / "quality" / "studio_copy_debt.json"


def _node(script: str) -> dict[str, object]:
    completed = subprocess.run(
        ["node", "--input-type=module", "--eval", script],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


NODE_FIXTURE = "import { encodeRecordedWav } from " + json.dumps(MODULE.with_name("recording.js").as_uri()) + ";\n" + """
class FakeFormData {
  constructor() { this.items = []; }
  append(key, value, filename) {
    const stored = value && typeof value === 'object' && 'name' in value ? `file:${value.name}` : String(value);
    this.items.push([key, stored, filename ?? null]);
  }
}
function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((accept, decline) => { resolve = accept; reject = decline; });
  return { promise, resolve, reject };
}
function response(bytes, { status = 200, requestId = '' } = {}) {
  return new Response(encodeRecordedWav([new Float32Array(bytes)], 24000), {
    status,
    headers: requestId ? { 'X-Request-ID': requestId } : {},
  });
}
function snapshot(overrides = {}) {
  return {
    model: 'zipvoice', text: 'hello', voice: '', speed: 1.25,
    textNormalization: 'wetext', engineParams: { steps: 8 },
    promptAudioFile: null, promptText: '', supportsVoiceClone: false,
    supportsProfiles: false, requiresPromptText: false, requiresPromptAudio: false,
    autoplay: true, ...overrides,
  };
}
"""


def test_http_controller_preserves_request_snapshot_payload_and_handoff_contract() -> None:
    result = _node(
        f"""
        import {{ createHttpSynthesisController }} from {json.dumps(MODULE.as_uri())};
        {NODE_FIXTURE}
        const calls = [];
        const busy = [];
        const progress = [];
        const ids = [];
        const blobs = [];
        let refreshes = 0;
        const pending = deferred();
        const original = snapshot({{
          engineParams: {{ steps: 8, guidance: 1.5, empty: '' }},
          promptAudioFile: {{ name: 'reference.wav' }}, promptText: 'spoken reference',
          supportsVoiceClone: true, supportsProfiles: true, requiresPromptText: true,
        }});
        const controller = createHttpSynthesisController({{
          request: (url, options) => {{ calls.push([url, options]); return pending.promise; }},
          cancelRequest: async () => null,
          readError: async () => 'unused',
          createRequestId: () => 'client-1',
          callbacks: {{
            onBusyChange: value => busy.push(value),
            onProgress: copy => progress.push(copy),
            onRequestId: value => ids.push(value),
            onBlob: (blob, metadata) => blobs.push([blob.size, metadata]),
            onRefresh: () => {{ refreshes += 1; }},
          }},
          environment: {{ FormData: FakeFormData, AbortController }},
        }});
        const started = controller.start(original);
        original.model = 'changed-after-start';
        original.promptText = 'changed-after-start';
        original.engineParams.steps = 99;
        const [url, options] = calls[0];
        pending.resolve(response([1, 2, 3], {{ requestId: 'server-1' }}));
        const outcome = await started;
        console.log(JSON.stringify({{
          url, method: options.method, header: options.headers['X-Client-Request-ID'],
          signalLiveAtDispatch: !options.signal.aborted, form: options.body.items,
          outcome: {{ status: outcome.status, requestId: outcome.requestId, blobSize: outcome.blob.size }},
          busy, progress, ids, blobs, refreshes, active: controller.active, requestId: controller.requestId,
        }}));
        """
    )
    assert result == {
        "url": "/api/tts",
        "method": "POST",
        "header": "client-1",
        "signalLiveAtDispatch": True,
        "form": [
            ["model", "zipvoice", None],
            ["text", "hello", None],
            ["voice", "", None],
            ["speed", "1.25", None],
            ["response_format", "wav", None],
            ["text_normalization", "wetext", None],
            ["steps", "8", None],
            ["guidance", "1.5", None],
            ["prompt_audio", "file:reference.wav", "reference.wav"],
            ["prompt_text", "spoken reference", None],
        ],
        "outcome": {"status": "completed", "requestId": "server-1", "blobSize": 50},
        "busy": [True, False],
        "progress": [
            {"key": "studio.synthesis.http.generating_conditioned", "params": None},
            {"key": "studio.synthesis.http.completed", "params": None},
        ],
        "ids": ["client-1", "server-1"],
        "blobs": [[50, {"autoplay": True, "requestId": "server-1"}]],
        "refreshes": 1,
        "active": False,
        "requestId": "",
    }


def test_http_controller_preserves_saved_profile_and_temporary_reference_conditions() -> None:
    result = _node(
        f"""
        import {{ createHttpSynthesisController }} from {json.dumps(MODULE.as_uri())};
        {NODE_FIXTURE}
        const forms = [];
        let id = 0;
        const controller = createHttpSynthesisController({{
          request: async (_url, options) => {{ forms.push(options.body.items); return response([1]); }},
          cancelRequest: async () => null,
          readError: async () => 'unused',
          createRequestId: () => `client-${{++id}}`,
          environment: {{ FormData: FakeFormData, AbortController }},
        }});
        const saved = await controller.start(snapshot({{
          voice: 'saved-voice', promptAudioFile: {{ name: 'ignored.wav' }}, promptText: 'ignored',
          supportsVoiceClone: true, supportsProfiles: true, requiresPromptText: true, requiresPromptAudio: true,
        }}));
        const temporary = await controller.start(snapshot({{
          voice: '', promptAudioFile: {{ name: 'temporary.wav' }}, promptText: 'reference words',
          supportsVoiceClone: true, supportsProfiles: true, requiresPromptText: true, requiresPromptAudio: true,
        }}));
        console.log(JSON.stringify({{ statuses: [saved.status, temporary.status], forms }}));
        """
    )
    assert result["statuses"] == ["completed", "completed"]
    saved = result["forms"][0]
    temporary = result["forms"][1]
    assert [item for item in saved if item[0] in {"prompt_audio", "prompt_text"}] == []
    assert [item for item in temporary if item[0] in {"prompt_audio", "prompt_text"}] == [
        ["prompt_audio", "file:temporary.wav", "temporary.wav"],
        ["prompt_text", "reference words", None],
    ]


def test_http_controller_local_validation_returns_translation_descriptors_without_requesting() -> None:
    result = _node(
        f"""
        import {{ createHttpSynthesisController }} from {json.dumps(MODULE.as_uri())};
        {NODE_FIXTURE}
        let requests = 0;
        const progress = [];
        const controller = createHttpSynthesisController({{
          request: async () => {{ requests += 1; return response([1]); }},
          cancelRequest: async () => null,
          readError: async () => 'unused',
          createRequestId: () => 'unused',
          callbacks: {{ onProgress: (copy, error) => progress.push([copy, error]) }},
          environment: {{ FormData: FakeFormData, AbortController }},
        }});
        const empty = await controller.start(snapshot({{ text: '   ' }}));
        const promptText = await controller.start(snapshot({{
          promptAudioFile: {{ name: 'ref.wav' }}, supportsVoiceClone: true,
          supportsProfiles: true, requiresPromptText: true, promptText: '',
        }}));
        const promptAudio = await controller.start(snapshot({{
          supportsVoiceClone: true, supportsProfiles: true, requiresPromptAudio: true,
        }}));
        console.log(JSON.stringify({{
          requests, statuses: [empty.status, promptText.status, promptAudio.status], progress,
        }}));
        """
    )
    assert result == {
        "requests": 0,
        "statuses": ["validation_error", "validation_error", "validation_error"],
        "progress": [
            [{"key": "studio.compose.text_required", "params": None}, True],
            [{"key": "studio.synthesis.http.prompt_text_required", "params": None}, True],
            [{"key": "studio.synthesis.http.reference_required", "params": None}, True],
        ],
    }


def test_http_controller_routes_401_and_non_2xx_without_changing_error_policy() -> None:
    result = _node(
        f"""
        import {{ createHttpSynthesisController }} from {json.dumps(MODULE.as_uri())};
        {NODE_FIXTURE}
        let mode = '401';
        let readErrors = 0;
        let auth = 0;
        const errors = [];
        const blobs = [];
        const progress = [];
        let id = 0;
        const controller = createHttpSynthesisController({{
          request: async () => mode === '401' ? response([], {{ status: 401 }}) : response([], {{ status: 422 }}),
          cancelRequest: async () => null,
          readError: async response => {{ readErrors += 1; return `decoded-${{response.status}}`; }},
          createRequestId: () => `client-${{++id}}`,
          callbacks: {{
            onAuthRequired: () => {{ auth += 1; }},
            onRequestError: error => errors.push(error.message),
            onBlob: blob => blobs.push(blob.size),
            onProgress: copy => progress.push(copy.key),
          }},
          environment: {{ FormData: FakeFormData, AbortController }},
        }});
        const unauthorized = await controller.start(snapshot());
        mode = '422';
        const rejected = await controller.start(snapshot());
        console.log(JSON.stringify({{
          statuses: [unauthorized.status, rejected.status], auth, readErrors, errors, blobs, progress,
        }}));
        """
    )
    assert result == {
        "statuses": ["auth_required", "error"],
        "auth": 1,
        "readErrors": 1,
        "errors": ["decoded-422"],
        "blobs": [],
        "progress": ["studio.synthesis.http.generating", "studio.synthesis.http.generating"],
    }


def test_http_controller_preserves_structured_presentations_and_native_errors() -> None:
    result = _node(
        f"""
        import {{ createHttpSynthesisController }} from {json.dumps(MODULE.as_uri())};
        {NODE_FIXTURE}
        const copy = {{ key: 'studio.error.request_failed', params: null }};
        const presentation = Object.freeze({{
          value: copy, source: 'fallback', code: 'UNKNOWN',
          backendMessage: '', rawBackend: false,
        }});
        let mode = 'structured';
        let id = 0;
        const errors = [];
        const controller = createHttpSynthesisController({{
          request: async () => {{
            if (mode === 'native') throw new Error('native network failure');
            return response([], {{ status: 422 }});
          }},
          cancelRequest: async () => null,
          readError: async () => presentation,
          createRequestId: () => `client-${{++id}}`,
          callbacks: {{
            onRequestError: error => errors.push({{
              message: error.message,
              hasPresentation: Boolean(error.presentation),
              presentationIdentity: error.presentation === presentation,
              valueIdentity: error.presentation?.value === copy,
              renderedObject: String(error.message).includes('[object Object]'),
            }}),
          }},
          environment: {{ FormData: FakeFormData, AbortController }},
        }});
        const structured = await controller.start(snapshot());
        mode = 'native';
        const native = await controller.start(snapshot());
        await new Promise(resolve => setImmediate(resolve));
        console.log(JSON.stringify({{
          statuses: [structured.status, native.status], errors,
        }}));
        """
    )
    assert result == {
        "statuses": ["error", "error"],
        "errors": [
            {
                "message": "",
                "hasPresentation": True,
                "presentationIdentity": True,
                "valueIdentity": True,
                "renderedObject": False,
            },
            {
                "message": "native network failure",
                "hasPresentation": False,
                "presentationIdentity": False,
                "valueIdentity": False,
                "renderedObject": False,
            },
        ],
    }


def test_http_controller_latest_start_wins_without_stale_busy_blob_progress_or_refresh() -> None:
    result = _node(
        f"""
        import {{ createHttpSynthesisController }} from {json.dumps(MODULE.as_uri())};
        {NODE_FIXTURE}
        const pending = [deferred(), deferred()];
        const signals = [];
        const cancelled = [];
        const busy = [];
        const progress = [];
        const blobs = [];
        const ids = [];
        let requests = 0;
        let refreshes = 0;
        const controller = createHttpSynthesisController({{
          request: (_url, options) => {{ signals.push(options.signal); return pending[requests++].promise; }},
          cancelRequest: async id => {{ cancelled.push(id); }},
          readError: async () => 'unused',
          createRequestId: () => `client-${{requests + 1}}`,
          callbacks: {{
            onBusyChange: value => busy.push(value), onProgress: copy => progress.push(copy.key),
            onBlob: (_blob, metadata) => blobs.push(metadata.requestId), onRequestId: id => ids.push(id),
            onRefresh: () => {{ refreshes += 1; }},
          }},
          environment: {{ FormData: FakeFormData, AbortController }},
        }});
        const first = controller.start(snapshot({{ text: 'A' }}));
        const second = controller.start(snapshot({{ text: 'B' }}));
        pending[1].resolve(response([2], {{ requestId: 'server-B' }}));
        const secondResult = await second;
        pending[0].resolve(response([1], {{ requestId: 'server-A' }}));
        const firstResult = await first;
        await Promise.resolve();
        console.log(JSON.stringify({{
          statuses: [firstResult.status, secondResult.status], aborted: signals.map(signal => signal.aborted),
          cancelled, busy, progress, blobs, ids, refreshes, active: controller.active,
        }}));
        """
    )
    assert result == {
        "statuses": ["superseded", "completed"],
        "aborted": [True, False],
        "cancelled": ["client-1"],
        "busy": [True, True, False],
        "progress": [
            "studio.synthesis.http.generating",
            "studio.synthesis.http.generating",
            "studio.synthesis.http.completed",
        ],
        "blobs": ["server-B"],
        "ids": ["client-1", "client-2", "server-B"],
        "refreshes": 1,
        "active": False,
    }


def test_http_controller_stop_then_immediate_restart_isolates_abort_and_cancel_continuations() -> None:
    result = _node(
        f"""
        import {{ createHttpSynthesisController }} from {json.dumps(MODULE.as_uri())};
        {NODE_FIXTURE}
        const pending = [deferred(), deferred()];
        const signals = [];
        const cancelled = [];
        const busy = [];
        const progress = [];
        const blobs = [];
        let requests = 0;
        let refreshes = 0;
        const controller = createHttpSynthesisController({{
          request: (_url, options) => {{ signals.push(options.signal); return pending[requests++].promise; }},
          cancelRequest: async id => {{ cancelled.push(id); }},
          readError: async () => 'unused',
          createRequestId: () => `client-${{requests + 1}}`,
          callbacks: {{
            onBusyChange: value => busy.push(value), onProgress: copy => progress.push(copy.key),
            onBlob: (_blob, metadata) => blobs.push(metadata.requestId), onRefresh: () => {{ refreshes += 1; }},
          }},
          environment: {{ FormData: FakeFormData, AbortController }},
        }});
        const first = controller.start(snapshot({{ text: 'A' }}));
        const stopped = controller.stop();
        const second = controller.start(snapshot({{ text: 'B' }}));
        controller.observeQueue([{{id: 'client-1', status: 'queued'}}]);
        const queued = [{{id: 'client-2', status: 'queued'}}];
        controller.observeQueue(queued);
        controller.observeQueue(queued);
        controller.observeQueue([{{id: 'client-1', status: 'running'}}]);
        controller.observeQueue([{{id: 'client-2', status: 'running'}}]);
        pending[1].resolve(response([2], {{ requestId: 'server-B' }}));
        const secondResult = await second;
        controller.observeQueue(queued);
        pending[0].resolve(response([1], {{ requestId: 'server-A' }}));
        const firstResult = await first;
        await stopped.completion;
        console.log(JSON.stringify({{
          stopped: {{ stopped: stopped.stopped, requestId: stopped.requestId }},
          statuses: [firstResult.status, secondResult.status], aborted: signals.map(signal => signal.aborted),
          cancelled, busy, progress, blobs, refreshes, active: controller.active,
        }}));
        """
    )
    assert result == {
        "stopped": {"stopped": True, "requestId": "client-1"},
        "statuses": ["superseded", "completed"],
        "aborted": [True, False],
        "cancelled": ["client-1"],
        "busy": [True, False, True, False],
        "progress": [
            "studio.synthesis.http.generating",
            "studio.synthesis.http.generating",
            "studio.synthesis.queued",
            "studio.synthesis.http.generating",
            "studio.synthesis.http.completed",
        ],
        "blobs": ["server-B"],
        "refreshes": 1,
        "active": False,
    }


def test_http_controller_dispose_silences_every_late_ui_continuation() -> None:
    result = _node(
        f"""
        import {{ createHttpSynthesisController }} from {json.dumps(MODULE.as_uri())};
        {NODE_FIXTURE}
        const pending = deferred();
        const events = [];
        let signal;
        const controller = createHttpSynthesisController({{
          request: (_url, options) => {{ signal = options.signal; return pending.promise; }},
          cancelRequest: async id => {{ events.push(['cancel', id]); }},
          readError: async () => 'unused',
          createRequestId: () => 'client-1',
          callbacks: {{
            onBusyChange: value => events.push(['busy', value]), onProgress: copy => events.push(['progress', copy.key]),
            onBlob: () => events.push(['blob']), onAuthRequired: () => events.push(['auth']),
            onRequestError: () => events.push(['error']), onRefresh: () => events.push(['refresh']),
          }},
          environment: {{ FormData: FakeFormData, AbortController }},
        }});
        const started = controller.start(snapshot());
        controller.dispose();
        pending.resolve(response([1], {{ requestId: 'late-server' }}));
        const outcome = await started;
        await Promise.resolve();
        console.log(JSON.stringify({{
          status: outcome.status, aborted: signal.aborted, active: controller.active,
          requestId: controller.requestId, events,
        }}));
        """
    )
    assert result == {
        "status": "superseded",
        "aborted": True,
        "active": False,
        "requestId": "",
        "events": [
            ["busy", True],
            ["progress", "studio.synthesis.http.generating"],
            ["cancel", "client-1"],
        ],
    }


def test_http_module_is_pure_esm_and_app_is_only_the_composition_player_and_error_owner() -> None:
    module = MODULE.read_text(encoding="utf-8")
    app = APP.read_text(encoding="utf-8")
    assert re.findall(r"\bexport\s+function\s+(\w+)", module) == ["createHttpSynthesisController"]
    assert "document" not in module
    assert "window" not in module
    assert "import { translate" not in module
    assert "fetch(" not in module
    assert "state." not in module
    assert "from './studio/http-synthesis.js';" in app
    assert "state.currentAbort" not in app
    assert app.count("synthesizeHttp(") == 3  # definition, submit, preview
    body = re.search(r"function synthesizeHttp\([^)]*\) \{(?P<body>.*?)\n\}", app, re.DOTALL)
    assert body
    assert "createHttpSynthesisController" in body.group("body")
    assert "new FormData" not in body.group("body")
    assert "fetch(" not in body.group("body")
    assert "onAuthRequired" in body.group("body")
    assert "state.hasCookieSession = false" in body.group("body")
    assert "state.authRejected = true" in body.group("body")
    assert "els.settingsDialog.showModal()" in body.group("body")
    assert "showPresentationError(" in body.group("body")
    assert "descriptor('studio.error.generation_failed')" in body.group("body")
    assert "httpSynthesisController?.stop()" in app
    assert "httpSynthesisController?.dispose()" in app


def test_app_refresh_authority_is_claimed_before_each_controller_start() -> None:
    app = APP.read_text(encoding="utf-8")
    authority = re.search(
        r"let latestSynthesisRefreshOwner = '';(?P<body>.*?)\n\}\n\nfunction readList",
        app,
        re.DOTALL,
    )
    assert authority
    assert authority.group("body").count("latestSynthesisRefreshOwner") == 2
    assert "refreshServiceState()" in authority.group("body")
    assert "if (httpSynthesisController?.active) return;" not in app

    http_body = re.search(
        r"function synthesizeHttp\([^)]*\) \{(?P<body>.*?)\n\}", app, re.DOTALL
    )
    stream_body = re.search(
        r"function synthesizeStream\([^)]*\) \{(?P<body>.*?)\n\}", app, re.DOTALL
    )
    assert http_body and stream_body
    http_source = http_body.group("body")
    stream_source = stream_body.group("body")
    assert "onRefresh: () => refreshForSynthesisOwner('http')" in http_source
    assert http_source.index("claimSynthesisRefresh('http')") < http_source.index(
        "httpSynthesisController.start("
    )
    assert stream_source.index("claimSynthesisRefresh('stream')") < stream_source.index(
        "streamSynthesisController.start("
    )
    assert app.count("claimSynthesisRefresh('http')") == 1
    assert app.count("claimSynthesisRefresh('stream')") == 1
    stop_body = re.search(
        r"async function stopCurrent\(\) \{(?P<body>.*?)\n\}", app, re.DOTALL
    )
    assert stop_body
    assert "claimSynthesisRefresh" not in stop_body.group("body")
    assert "latestSynthesisRefreshOwner" not in stop_body.group("body")


def test_error_copy_debt_ratchet_is_empty_after_descriptor_migration() -> None:
    registered = json.loads(DEBT.read_text(encoding="utf-8"))
    assert registered == []
    app = APP.read_text(encoding="utf-8")
    for legacy in (
        "会话保存失败，请检查 API Key。",
        "API Key 无效或已失效",
        "请求失败",
        "API Key 无效或已轮换",
        "模型切换失败",
        "生成失败",
        "访问会话已失效",
        "WebSocket 连接失败",
        "参考音频读取失败",
        "流式合成失败",
        "流式播放处理失败",
        "模型唤醒失败",
        "合成失败，请检查输入内容后重试",
    ):
        assert legacy not in app


def test_success_status_is_not_enough_for_a_complete_studio_wav():
    result = _node(
        f"""
        import {{ createHttpSynthesisController }} from {json.dumps(MODULE.as_uri())};
        {NODE_FIXTURE}
        const valid = encodeRecordedWav([new Float32Array(8)], 24000);
        const queue = [Response.json({{ok: true}}), new Response(valid.slice(0, 46)),
          new Response(valid, {{ status: 206 }}), new Response(''), new Response(valid)];
        const published = [], statuses = [];
        const controller = createHttpSynthesisController({{
          request: async () => queue.shift(), readError: async () => '', cancelRequest() {{}},
          createRequestId: () => 'id', callbacks: {{onBlob: blob => published.push(blob.size)}},
        }});
        while (queue.length) statuses.push((await controller.start(snapshot())).status);
        console.log(JSON.stringify({{statuses, published}}));
        """
    )
    assert result == {"statuses": ["error", "error", "error", "error", "completed"], "published": [60]}
