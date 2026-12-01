"""
End-to-end tests for timestamps, phoneme markup and stream control.

Run against QA, or a local stack:
    NEUPHONIC_API_URL=localhost:8080 NEUPHONIC_WS_URL=localhost:4000 pytest tests/test_e2e_tts.py
"""

import asyncio

import pytest

from pyneuphonic import NeuphonicError, TTSConfig, phoneme
from pyneuphonic.models import APIResponse, TTSResponse

TIMEOUT = 30


async def collect_until_stop(ws, context_id=None):
    """Messages from the queue until a `stop` message (of `context_id`, if given)."""
    messages = []

    while True:
        message = await asyncio.wait_for(ws.receive(), TIMEOUT)
        messages.append(message)

        if message.data.stop and (
            context_id is None or message.data.context_id == context_id
        ):
            return messages


def words(messages):
    return [w for m in messages if m.data.alignment for w in m.data.alignment.words]


@pytest.mark.asyncio
async def test_timestamps(ws_client):
    text = "The lens costs $42 today."
    ws = ws_client.tts.AsyncWebsocketClient()
    await ws.open(TTSConfig(timestamps=True))

    try:
        await ws.send(text, autocomplete=True)
        messages = await collect_until_stop(ws)
    finally:
        await ws.close()

    timings = words(messages)
    assert timings, "expected word timings with timestamps=True"
    assert all(
        isinstance(m, APIResponse) and m.data.audio is not None for m in messages
    )

    # Offsets index the text we sent: "$42" comes back whole, not as its read-out.
    spans = [text[w.char_start : w.char_end] for w in timings]
    assert "$42" in spans and "lens" in spans

    starts = [w.start_ms for w in timings]
    assert starts == sorted(starts)


@pytest.mark.asyncio
async def test_timestamps_off_by_default(ws_client):
    ws = ws_client.tts.AsyncWebsocketClient()
    await ws.open()

    try:
        await ws.send("Hello there.", autocomplete=True)
        messages = await collect_until_stop(ws)
    finally:
        await ws.close()

    assert not words(messages)
    assert all(m.data.alignment is None for m in messages)


@pytest.mark.asyncio
async def test_phoneme_tag(ws_client):
    ws = ws_client.tts.AsyncWebsocketClient()
    await ws.open()

    try:
        await ws.send(
            f"Please welcome {phoneme('ˈdeɪtə')}, our guest.", autocomplete=True
        )
        messages = await collect_until_stop(ws)
    finally:
        await ws.close()

    assert sum(len(m.data.audio or b"") for m in messages) > 0


@pytest.mark.asyncio
async def test_unsupported_phoneme_is_reported(ws_client):
    ws = ws_client.tts.AsyncWebsocketClient()
    await ws.open()

    try:
        # Click consonants are not in the English inventory.
        await ws.send(
            f"Say {phoneme('ʘʘʘ')} please.", autocomplete=True, context_id="bad"
        )

        with pytest.raises(NeuphonicError) as error:
            await collect_until_stop(ws)
    finally:
        await ws.close()

    assert error.value.message


@pytest.mark.asyncio
async def test_context_id_and_reset_restart_timings(ws_client):
    ws = ws_client.tts.AsyncWebsocketClient()
    await ws.open(TTSConfig(timestamps=True))

    try:
        await ws.send("This is the first sentence.", autocomplete=True, context_id="1")
        first = await collect_until_stop(ws, "1")
        await ws.reset()
        await ws.send("Second.", autocomplete=True, context_id="2")
        second = await collect_until_stop(ws, "2")
    finally:
        await ws.close()

    assert {m.data.context_id for m in first} == {"1"}
    assert {m.data.context_id for m in second} == {"2"}

    # After <RESET>, timings and character offsets start again from zero.
    first_words, second_words = words(first), words(second)
    assert first_words and second_words
    assert second_words[0].start_ms < first_words[-1].start_ms
    assert second_words[0].char_start == 0


@pytest.mark.asyncio
async def test_cancel(ws_client):
    ws = ws_client.tts.AsyncWebsocketClient()
    await ws.open()

    try:
        await ws.send(
            "This is a long answer that we are going to interrupt halfway through. "
            * 4,
            autocomplete=True,
            context_id="old",
        )
        await asyncio.sleep(0.5)
        await ws.cancel()
        await ws.send("Sure, go ahead.", autocomplete=True, context_id="new")
        messages = await collect_until_stop(ws, "new")
    finally:
        await ws.close()

    # The cancelled reply never gets its final stop message.
    assert not any(m.data.stop and m.data.context_id == "old" for m in messages)


def test_sse_with_jwt(client):
    sse = client.tts.SSEClient()
    sse.jwt_auth()

    assert "x-api-key" not in sse.headers
    messages = list(sse.send("Hello from a JWT."))

    assert messages and all(isinstance(m, APIResponse) for m in messages)
    assert all(isinstance(m.data, TTSResponse) for m in messages)


def test_pronunciation_validate(client):
    response = client.pronunciation.validate("ˈdeɪtə", key="en")

    assert isinstance(response.data, dict)
