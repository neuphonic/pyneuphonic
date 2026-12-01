"""Unit tests for timestamps, phoneme markup, stream control and error handling."""

import asyncio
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


@pytest.mark.parametrize(
    "kwargs",
    [
        {"temperature": 5.1},
        {"temperature": -1},
        {"top_k": 0},
        {"top_k": 65},
        {"ipa_key": "fr"},
    ],
)
def test_config_rejects_values_the_server_refuses(kwargs):
    with pytest.raises(ValueError):
        TTSConfig(**kwargs)


def test_config_accepts_server_ranges():
    config = TTSConfig(temperature=5, top_k=64, ipa_key="es-castilian")
    params = config.to_query_params()

    assert "temperature=5" in params and "top_k=64" in params
    assert "ipa_key=es-castilian" in params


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
    with pytest.raises(ValueError):
        pause(-1)
    with pytest.raises(ValueError):
        pause(1, "min")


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


def test_sse_parses_data_lines_without_space(client: Neuphonic, mocker: MockerFixture):
    _mock_stream(mocker, ['data:{"status_code": 200, "data": {"audio": "AAA="}}', ""])

    messages = list(client.tts.SSEClient().send("Hello."))

    assert len(messages) == 1 and messages[0].data.audio == b"\x00\x00"


def test_sse_timestamps_warns_and_is_not_sent(client: Neuphonic, mocker: MockerFixture):
    mock_stream = _mock_stream(mocker, [])

    with pytest.warns(UserWarning, match="websocket"):
        list(client.tts.SSEClient().send("Hello.", TTSConfig(timestamps=True)))

    assert "timestamps" not in mock_stream.call_args.kwargs["json"]


def test_sse_jwt_auth_uses_bearer_token(client: Neuphonic, mocker: MockerFixture):
    response = mocker.Mock(is_success=True)
    response.json.return_value = {"data": {"jwt_token": "abc.def", "expiration": 1}}
    mocker.patch("httpx.post", return_value=response)

    sse = client.tts.SSEClient()
    sse.jwt_auth()

    # The server reads the JWT only when no x-api-key header is sent.
    assert sse.headers == {"Authorization": "Bearer abc.def"}


@pytest.mark.asyncio
async def test_async_sse_jwt_auth_uses_bearer_token(
    client: Neuphonic, mocker: MockerFixture
):
    response = mocker.Mock(is_success=True)
    response.json.return_value = {"data": {"jwt_token": "abc.def", "expiration": 1}}
    mocker.patch(
        "httpx.AsyncClient.post", new_callable=mocker.AsyncMock, return_value=response
    )

    sse = client.tts.AsyncSSEClient()
    await sse.jwt_auth()

    assert sse.headers == {"Authorization": "Bearer abc.def"}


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
        return self.incoming.pop(0)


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
    ws, socket = await _open(client, mocker)
    socket.incoming = []
    await ws.open()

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


# --- pronunciation ------------------------------------------------------------------------


def test_pronunciation_validate_and_suggest(client: Neuphonic, mocker: MockerFixture):
    response = mocker.Mock(is_success=True)
    response.json.return_value = {"ok": True}
    post = mocker.patch("httpx.post", return_value=response)

    assert client.pronunciation.validate("ˈdeɪtə").data == {"ok": True}
    assert post.call_args.kwargs["json"] == {"key": "en", "ipa": "ˈdeɪtə"}
    assert post.call_args.args[0] == f"{client.pronunciation.http_url}/ipa/validate"

    client.pronunciation.suggest("data", text="Please welcome data.", limit=3)
    assert post.call_args.args[0].endswith("/ipa/suggest")
    assert post.call_args.kwargs["json"] == {
        "word": "data",
        "text": "Please welcome data.",
        "key": "en",
        "limit": 3,
    }

    with pytest.raises(ValueError):
        client.pronunciation.validate()


def test_pronunciation_errors_raise(client: Neuphonic, mocker: MockerFixture):
    request = httpx.Request("POST", "https://api.neuphonic.com/ipa/suggest")
    mocker.patch(
        "httpx.post",
        return_value=httpx.Response(503, text="unavailable", request=request),
    )

    with pytest.raises(httpx.HTTPStatusError):
        client.pronunciation.suggest("data")
