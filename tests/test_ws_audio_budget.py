"""Replay real wire ordering on a monotonic clock without waiting minutes."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from kokoro_tts.ws import streaming
from kokoro_tts.ws.session import TtsWebSocketSession


@pytest.mark.parametrize("admitted,events,expected", [
    (0, [(1, "started"), (121, None), (186, "audio"), (187, "done")], ["started", "audio", "done"]),
    (90, [(95, "started"), (200, "progress"), (301, "audio")], ["started", "error"]),
    (0, [(1, "started"), (20, "audio"), (141, None)], ["started", "audio", "error"]),
    (90, [(95, "started"), (285, "audio"), (375, "audio"), (430, "done")],
     ["started", "audio", "audio", "done"]),
    (0, [(1, "started"), (3, "cancelled")], ["started", "cancelled"]),
])
def test_only_audio_switches_to_the_inter_chunk_idle_window(monkeypatch, admitted, events, expected):
    state = MagicMock()
    state.cfg = SimpleNamespace(request_timeout_seconds=300, websocket_stream_idle_timeout_seconds=120)
    state.is_cancelled.return_value = False
    session = TtsWebSocketSession(websocket=SimpleNamespace(send_json=AsyncMock()), state=state)
    session._first_audio_deadline = 300  # Includes time spent waiting for admission.
    clock = admitted
    monkeypatch.setattr(streaming, "time", SimpleNamespace(monotonic=lambda: clock))
    timeline = iter(events)

    async def receive():
        nonlocal clock
        clock, kind = next(timeline, (clock, "end"))
        if kind is None:
            raise asyncio.TimeoutError
        return session.done_marker if kind == "end" else {"type": kind}

    session.queue.get = receive
    asyncio.run(session._send_loop(binary=False))
    sent = [call.args[0]["type"] for call in session.websocket.send_json.await_args_list]
    assert [kind for kind in sent if kind != "progress"] == expected
