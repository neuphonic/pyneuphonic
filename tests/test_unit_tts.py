"""Unit tests for timestamps, phoneme markup, stream control and error handling."""

import asyncio
import contextlib
import json
import os
import tempfile
import wave

import httpx
import pytest
from pytest_mock import MockerFixture

from pyneuphonic import Neuphonic, NeuphonicError, TTSConfig, WebsocketEvents
from pyneuphonic import pause, phoneme, save_audio
from pyneuphonic._endpoint import Endpoint
from pyneuphonic.models import APIResponse, TTSResponse

ALIGNMENT = {
    "units": ["The", "lens", "costs", "$42", "today."],
    "unitStartTimesMs": [100, 240, 560, 900, 1780],
    "unitDurationsMs": [140, 300, 340, 880, 380],
    "charStartOffsets": [0, 4, 9, 15, 19],
    "charEndOffsets": [3, 8, 14, 18, 25],
}


# --- config -------------------------------------------------------------------------------


def test_query_params_are_encoded_and_booleans_lowercase():
    params = TTSConfig(timestamps=True, voice_id="a b&c=d").to_query_params()

    assert "timestamps=true" in params
    assert "voice_id=a+b%26c%3Dd" in params
    assert "ipa_key" not in params


def test_timestamps_off_by_default():
    assert "timestamps" not in TTSConfig().to_query_params()


def test_ipa_key_and_undeclared_params_are_sent():
    # Undeclared keyword arguments are still sent, so callers passing extra server params
    # keep working.
    params = TTSConfig(ipa_key="es-castilian", extra_param=5).to_query_params()

    assert "ipa_key=es-castilian" in params and "extra_param=5" in params


# --- responses ----------------------------------------------------------------------------


def test_response_parses_alignment_stop_and_context_id():
    message = APIResponse[TTSResponse](
        data={
            "audio": "AAA=",
            "text": "The lens costs $42 today.",
            "sampling_rate": "24000",
            "stop": True,
            "context_id": 7,
            "alignment": ALIGNMENT,
        }
    )

    assert message.data.sampling_rate == 24000
    assert message.data.stop is True
    assert message.data.context_id == "7"

    words = message.data.alignment.words
    assert [w.text for w in words] == ALIGNMENT["units"]
    assert words[3].start_ms == 900 and words[3].end_ms == 1780
    assert "The lens costs $42 today."[words[3].char_start : words[3].char_end] == "$42"


def test_response_with_alignment_unavailable():
    message = APIResponse[TTSResponse](
        data={"audio": "", "alignment": None, "alignment_unavailable": "no timing data"}
    )

    assert message.data.alignment is None
    assert message.data.alignment_unavailable == "no timing data"


# --- markup -------------------------------------------------------------------------------


def test_phoneme_and_pause_tags():
    assert phoneme(" ˈdeɪtə ") == "<phoneme:ˈdeɪtə>"
    assert pause(500) == "<pause:500ms>"
    assert pause(2, "s") == "<pause:2s>"
    assert pause(1.5, "s") == "<pause:1.5s>"


@pytest.mark.parametrize("bad", ["", "  ", "a>b"])
def test_phoneme_rejects_bad_input(bad):
    with pytest.raises(ValueError):
        phoneme(bad)


def test_pause_rejects_bad_input():
    for bad in [(-1,), (1, "min"), (float("inf"),), (float("nan"),)]:
        with pytest.raises(ValueError):
            pause(*bad)


def test_pause_never_uses_exponent_notation():
    # The server only parses plain decimals: <pause:\d+(\.\d+)?(ms|s)>
    assert pause(1e-5, "s") == "<pause:0.00001s>"
    assert pause(250.0) == "<pause:250ms>"


# --- urls ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "base_url, http_url, ws_url",
    [
        ("api.neuphonic.com", "https://api.neuphonic.com", "wss://api.neuphonic.com"),
        ("localhost:8080", "http://localhost:8080", "ws://localhost:8080"),
        ("127.0.0.1:4000", "http://127.0.0.1:4000", "ws://127.0.0.1:4000"),
        ("http://my-host:4000/", "http://my-host:4000", "ws://my-host:4000"),
        (
            "https://qa.api.neuphonic.com",
            "https://qa.api.neuphonic.com",
            "wss://qa.api.neuphonic.com",
        ),
    ],
)
def test_endpoint_urls(base_url, http_url, ws_url):
    endpoint = Endpoint(api_key="k", base_url=base_url)

    assert endpoint.http_url == http_url
    assert endpoint.ws_url == ws_url


# --- SSE ----------------------------------------------------------------------------------


def _mock_stream(mocker, lines):
    mock_stream = mocker.patch("httpx.stream")
    response = mocker.Mock()
    response.iter_lines.return_value = iter(lines)
    mock_stream.return_value.__enter__.return_value = response
    return mock_stream


def test_sse_error_event_raises_neuphonic_error(
    client: Neuphonic, mocker: MockerFixture
):
    _mock_stream(
        mocker,
        [
            "event: error",
            'data: {"status_code": 429, "errors": ["Connection limit exceeded."]}',
        ],
    )

    with pytest.raises(NeuphonicError) as error:
        list(client.tts.SSEClient().send("Hello."))

    assert error.value.status_code == 429
    assert error.value.errors == ["Connection limit exceeded."]


def _patch_stream(mocker, response):
    """Make the sync and async SSE clients receive `response` (a real httpx.Response)."""
    request = httpx.Request("POST", "https://api.neuphonic.com/sse/speak/en")
    response.request = request
    mocker.patch("httpx.stream", return_value=contextlib.nullcontext(response))
    transport = httpx.MockTransport(lambda r: response)
    async_client = httpx.AsyncClient
    mocker.patch("httpx.AsyncClient", lambda: async_client(transport=transport))


@pytest.mark.asyncio
async def test_sse_gateway_error_page_raises_instead_of_yielding_nothing(
    client: Neuphonic, mocker: MockerFixture
):
    page = "<!DOCTYPE html><title>502: Bad gateway</title>"
    _patch_stream(
        mocker, httpx.Response(502, headers={"content-type": "text/html"}, text=page)
    )

    with pytest.raises(NeuphonicError) as error:
        list(client.tts.SSEClient().send("Hello."))
    assert error.value.status_code == 502
    assert error.value.errors == ["502: Bad gateway"]

    with pytest.raises(NeuphonicError) as error:
        async for _ in client.tts.AsyncSSEClient().send("Hello."):
            pass
    assert error.value.status_code == 502


def test_sse_refusal_event_stream_with_error_status_is_parsed(
    client: Neuphonic, mocker: MockerFixture
):
    # The api-server refuses with a non-200 *event stream*: its message must not be lost.
    body = 'event: error\ndata: {"status_code": 429, "errors": ["Connection limit exceeded."]}\n\n'
    _patch_stream(
        mocker,
        httpx.Response(
            429, headers={"content-type": "text/event-stream; charset=utf-8"}, text=body
        ),
    )

    with pytest.raises(NeuphonicError) as error:
        list(client.tts.SSEClient().send("Hello."))

    assert error.value.errors == ["Connection limit exceeded."]


def test_sse_parses_data_lines_without_space(client: Neuphonic, mocker: MockerFixture):
    _mock_stream(mocker, ['data:{"status_code": 200, "data": {"audio": "AAA="}}', ""])

    messages = list(client.tts.SSEClient().send("Hello."))

    assert len(messages) == 1 and messages[0].data.audio == b"\x00\x00"


def test_sse_timestamps_warns_and_is_not_sent(client: Neuphonic, mocker: MockerFixture):
    mock_stream = _mock_stream(mocker, [])

    with pytest.warns(UserWarning, match="websocket"):
        list(client.tts.SSEClient().send("Hello.", TTSConfig(timestamps=True)))

    assert "timestamps" not in mock_stream.call_args.kwargs["json"]


def _jwt_response(mocker, token):
    response = mocker.Mock(is_success=True)
    response.json.return_value = {"data": {"jwt_token": token, "expiration": 1}}
    return response


def test_sse_jwt_auth_uses_bearer_token_and_can_refresh(
    client: Neuphonic, mocker: MockerFixture
):
    post = mocker.patch("httpx.post", return_value=_jwt_response(mocker, "jwt.1"))
    mock_stream = _mock_stream(mocker, [])
    sse = client.tts.SSEClient()

    sse.jwt_auth()
    list(sse.send("Hello."))

    # The server reads the JWT only when no x-api-key header is sent.
    assert mock_stream.call_args.kwargs["headers"] == {"Authorization": "Bearer jwt.1"}

    # Once it expires, jwt_auth() authenticates with the API key again.
    post.return_value = _jwt_response(mocker, "jwt.2")
    sse.jwt_auth()
    list(sse.send("Hello."))

    assert post.call_args.kwargs["headers"] == {"x-api-key": client._api_key}
    assert mock_stream.call_args.kwargs["headers"] == {"Authorization": "Bearer jwt.2"}


@pytest.mark.asyncio
async def test_async_sse_jwt_auth_uses_bearer_token(
    client: Neuphonic, mocker: MockerFixture
):
    post = mocker.patch(
        "httpx.AsyncClient.post",
        new_callable=mocker.AsyncMock,
        return_value=_jwt_response(mocker, "jwt.1"),
    )
    sse = client.tts.AsyncSSEClient()

    await sse.jwt_auth()
    await sse.jwt_auth()

    assert post.call_args.kwargs["headers"] == {"x-api-key": client._api_key}
    assert sse._send_headers == {"Authorization": "Bearer jwt.1"}


@pytest.mark.asyncio
async def test_async_sse_error_event_closes_the_stream(
    client: Neuphonic, mocker: MockerFixture
):
    closed = []

    async def lines(self):
        try:
            yield "event: error"
            yield 'data: {"status_code": 429, "errors": ["Connection limit exceeded."]}'
            yield 'data: {"status_code": 200, "data": {"audio": "AAA="}}'
        finally:
            closed.append(True)

    transport = httpx.MockTransport(lambda request: httpx.Response(200))
    async_client = httpx.AsyncClient
    mocker.patch("httpx.AsyncClient", lambda: async_client(transport=transport))
    mocker.patch("httpx.Response.aiter_lines", lines)

    with pytest.raises(NeuphonicError) as error:
        async for _ in client.tts.AsyncSSEClient().send("Hello."):
            pass

    assert error.value.status_code == 429
    # Closed now, not left for the garbage collector after the event loop has gone.
    assert closed == [True]


# --- websocket ----------------------------------------------------------------------------


class FakeSocket:
    """Stands in for a websockets connection: yields `incoming`, records what is sent."""

    def __init__(self, incoming):
        self.incoming = list(incoming)
        self.sent = []
        self.closed = 0

    async def send(self, message):
        self.sent.append(message)

    async def close(self):
        self.closed += 1

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self.incoming:
            raise StopAsyncIteration
        await asyncio.sleep(0)
        item = self.incoming.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class OpenSocket(FakeSocket):
    """A socket the server never closes."""

    async def __anext__(self):
        await asyncio.Event().wait()


async def _open(client, mocker, incoming=(), config=None):
    socket = FakeSocket(incoming)
    mocker.patch(
        "websockets.connect", new_callable=mocker.AsyncMock, return_value=socket
    )
    ws = client.tts.AsyncWebsocketClient()
    return ws, socket


@pytest.mark.asyncio
async def test_websocket_url_carries_timestamps(
    client: Neuphonic, mocker: MockerFixture
):
    connect = mocker.patch("websockets.connect", new_callable=mocker.AsyncMock)
    ws = client.tts.AsyncWebsocketClient()

    await ws.open(TTSConfig(timestamps=True, lang_code="es"))

    assert connect.call_args.args[0].startswith(f"{ws.ws_url}/speak/es?")
    assert "timestamps=true" in connect.call_args.args[0]
    await ws.close()


@pytest.mark.asyncio
async def test_websocket_send_helpers(client: Neuphonic, mocker: MockerFixture):
    socket = OpenSocket([])
    mocker.patch(
        "websockets.connect", new_callable=mocker.AsyncMock, return_value=socket
    )
    ws = client.tts.AsyncWebsocketClient()
    await ws.open()
    await asyncio.sleep(0)

    await ws.send("Hello", autocomplete=True, context_id="1")
    await ws.reset()
    await ws.reset(context_id="2")
    await ws.cancel()

    assert [json.loads(m) if m.startswith("{") else m for m in socket.sent] == [
        {"text": "Hello", "context_id": "1"},
        {"text": " <STOP>", "context_id": "1"},
        "<RESET>",
        {"text": "<RESET>", "context_id": "2"},
        "<CANCEL>",
    ]
    await ws.close()


@pytest.mark.asyncio
async def test_websocket_rejection_goes_to_error_handler(
    client: Neuphonic, mocker: MockerFixture
):
    audio = json.dumps(
        {"data": {"audio": "AAA=", "text": "Hi", "stop": False, "context_id": "1"}}
    )
    rejection = json.dumps({"message": "Unsupported phoneme", "context_id": "1"})
    ws, socket = await _open(client, mocker, incoming=[audio, rejection])

    messages, errors, closed = [], [], asyncio.Event()

    async def on_message(m):
        messages.append(m)

    async def on_error(e):
        errors.append(e)

    async def on_close():
        closed.set()

    ws.on(WebsocketEvents.MESSAGE, on_message)
    ws.on(WebsocketEvents.ERROR, on_error)
    ws.on(WebsocketEvents.CLOSE, on_close)
    await ws.open()
    await asyncio.wait_for(closed.wait(), 1)

    assert len(messages) == 1 and messages[0].data.context_id == "1"
    assert len(errors) == 1 and isinstance(errors[0], NeuphonicError)
    assert errors[0].message == "Unsupported phoneme" and errors[0].context_id == "1"

    # Closing again after the server closed is a no-op.
    await ws.close()
    assert socket.closed == 1


@pytest.mark.asyncio
async def test_websocket_rejection_raised_by_receive(
    client: Neuphonic, mocker: MockerFixture
):
    rejection = json.dumps({"message": "Unsupported phoneme", "context_id": None})
    ws, socket = await _open(client, mocker, incoming=[rejection])
    await ws.open()

    with pytest.raises(NeuphonicError, match="Unsupported phoneme"):
        await asyncio.wait_for(ws.receive(), 1)


@pytest.mark.parametrize("close_ok", [True, False])
@pytest.mark.asyncio
async def test_websocket_close_after_rejection_is_not_a_second_error(
    client: Neuphonic, mocker: MockerFixture, close_ok
):
    from websockets.exceptions import ConnectionClosedError, ConnectionClosedOK

    # The server closes right after refusing; via a proxy the close can arrive as abnormal.
    close = (ConnectionClosedOK if close_ok else ConnectionClosedError)(None, None)
    rejection = json.dumps({"message": "Unsupported phoneme", "context_id": "1"})
    ws, socket = await _open(client, mocker, incoming=[rejection, close])
    await ws.open()

    with pytest.raises(NeuphonicError):
        await asyncio.wait_for(ws.receive(), 1)
    with pytest.raises(ConnectionError):
        await asyncio.wait_for(ws.receive(), 1)


@pytest.mark.asyncio
async def test_websocket_abnormal_close_without_rejection_is_reported(
    client: Neuphonic, mocker: MockerFixture
):
    from websockets.exceptions import ConnectionClosedError

    ws, socket = await _open(
        client, mocker, incoming=[ConnectionClosedError(None, None)]
    )
    await ws.open()

    with pytest.raises(ConnectionClosedError):
        await asyncio.wait_for(ws.receive(), 1)


@pytest.mark.asyncio
async def test_websocket_open_refused_reports_reason(
    client: Neuphonic, mocker: MockerFixture
):
    from websockets.exceptions import InvalidStatus
    from websockets.http11 import Response
    from websockets.datastructures import Headers

    refused = InvalidStatus(
        Response(403, "Forbidden", Headers(), b"Connection limit exceeded.")
    )
    mocker.patch(
        "websockets.connect", new_callable=mocker.AsyncMock, side_effect=refused
    )

    with pytest.raises(NeuphonicError) as error:
        await client.tts.AsyncWebsocketClient().open()

    assert error.value.status_code == 403
    assert "Connection limit exceeded." in str(error.value)


@pytest.mark.asyncio
async def test_websocket_close_before_open_is_safe(client: Neuphonic):
    await client.tts.AsyncWebsocketClient().close()


@pytest.mark.asyncio
async def test_websocket_receive_raises_once_server_closes(
    client: Neuphonic, mocker: MockerFixture
):
    audio = json.dumps({"data": {"audio": "AAA=", "stop": True}})
    ws, socket = await _open(client, mocker, incoming=[audio])
    await ws.open()

    assert (await asyncio.wait_for(ws.receive(), 1)).data.stop is True

    # The server closed the connection: raise, rather than wait forever.
    for _ in range(2):
        with pytest.raises(ConnectionError):
            await asyncio.wait_for(ws.receive(), 1)


@pytest.mark.asyncio
async def test_websocket_receive_raises_when_closed_right_after_open(
    client: Neuphonic, mocker: MockerFixture
):
    ws, socket = await _open(client, mocker)
    await ws.open()
    await ws.close()  # the receive task is cancelled before it has started

    with pytest.raises(ConnectionError):
        await asyncio.wait_for(ws.receive(), 1)


@pytest.mark.asyncio
async def test_websocket_send_on_closed_connection_raises_connection_error(
    client: Neuphonic, mocker: MockerFixture
):
    from websockets.exceptions import ConnectionClosedOK

    ws, socket = await _open(client, mocker)

    with pytest.raises(ConnectionError):
        await ws.send("Before open.")

    await ws.open()
    socket.send = mocker.AsyncMock(side_effect=ConnectionClosedOK(None, None))

    with pytest.raises(ConnectionError):  # the server closed it, e.g. after a refusal
        await ws.send("Hello.")

    await ws.close()

    with pytest.raises(ConnectionError):
        await ws.send("After close.")


@pytest.mark.asyncio
async def test_websocket_reopen_from_error_handler_keeps_new_connection(
    client: Neuphonic, mocker: MockerFixture
):
    from websockets.exceptions import ConnectionClosedOK

    # The server refuses a request, then closes; the error handler reconnects (as documented).
    rejection = json.dumps({"message": "Unsupported phoneme", "context_id": None})
    first = FakeSocket([rejection, ConnectionClosedOK(None, None)])
    second = OpenSocket([])
    mocker.patch(
        "websockets.connect", new_callable=mocker.AsyncMock, side_effect=[first, second]
    )
    ws = client.tts.AsyncWebsocketClient()
    reopened = asyncio.Event()

    async def on_error(e):
        await ws.open()
        reopened.set()

    ws.on(WebsocketEvents.ERROR, on_error)
    await ws.open()
    await asyncio.wait_for(reopened.wait(), 1)
    for _ in range(5):
        await asyncio.sleep(0)  # let the first connection's task finish

    assert second.closed == 0
    await ws.send("Hello.")
    assert second.sent == ["Hello."]
    await ws.close()


@pytest.mark.asyncio
async def test_websocket_close_handler_raising_does_not_hang_receive(
    client: Neuphonic, mocker: MockerFixture
):
    audio = json.dumps({"data": {"audio": "AAA=", "stop": True}})
    ws, socket = await _open(client, mocker, incoming=[audio])

    async def on_close():
        raise RuntimeError("user bug")

    ws.on(WebsocketEvents.CLOSE, on_close)
    await ws.open()

    assert (await asyncio.wait_for(ws.receive(), 1)).data.stop is True
    with pytest.raises(ConnectionError):
        await asyncio.wait_for(ws.receive(), 1)
    assert socket.closed == 1


@pytest.mark.asyncio
async def test_websocket_open_twice_closes_the_first_socket(
    client: Neuphonic, mocker: MockerFixture
):
    first, second = OpenSocket([]), OpenSocket([])
    mocker.patch(
        "websockets.connect", new_callable=mocker.AsyncMock, side_effect=[first, second]
    )
    ws = client.tts.AsyncWebsocketClient()

    await ws.open()
    await ws.open()
    await asyncio.sleep(0)

    assert first.closed == 1 and second.closed == 0
    await ws.close()
    assert second.closed == 1


# --- audio --------------------------------------------------------------------------------


def test_save_audio_skips_frames_without_audio():
    messages = iter(
        [
            APIResponse[TTSResponse](data={"audio": "AAA="}),
            APIResponse[TTSResponse](data={"audio": None, "stop": True}),
            APIResponse[TTSResponse](data={"audio": "", "alignment": ALIGNMENT}),
        ]
    )

    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "out.wav")
        save_audio(messages, path)

        with wave.open(path) as wav_file:
            assert wav_file.getnframes() == 1
