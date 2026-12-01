from pydantic import BaseModel as BaseModel, field_validator, ConfigDict, Field
from typing import List, Optional, Callable, Awaitable, Union
from urllib.parse import urlencode
import base64
from enum import Enum
from typing import Generic, TypeVar


def to_dict(model: BaseModel):
    """Returns a pydantic model as a dictionary, excluding items with None values."""
    return {k: v for k, v in model.model_dump().items() if v is not None}


T = TypeVar("T")


class BaseConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    def to_query_params(self) -> str:
        """URL-encoded query string of the non-None values; booleans as `true`/`false`."""
        params = {
            key: str(value).lower() if isinstance(value, bool) else value
            for key, value in to_dict(self).items()
        }
        return urlencode(params)


class AgentConfig(BaseConfig):
    """
    API parameters for the /agent endpoint.
    """

    agent_id: Optional[str] = Field(
        default=None,
        description="ID of the selected agent. If None, a default agent will be used.",
        examples=["da78ea32-9225-436e-b10d-d5b101bb01a6"],  # example agent_id
    )

    voice_id: Optional[str] = Field(
        default=None,
        description=("The voice ID for the desired voice."),
        examples=["8e9c4bc8-3979-48ab-8626-df53befc2090"],
    )

    lang_code: str = Field(
        default="en",
        description="Language code for the desired language.",
        examples=["en", "es", "fr"],
    )

    endpointing: Optional[float] = Field(
        default=None,
        description=(
            "Duration (in milliseconds) the speech recognition program will listen for "
            "silence in the received audio before concluding the user has finished speaking."
        ),
        examples=[50, 100, 1000],
    )

    mode: Optional[str] = Field(
        default="asr-llm-tts",
        description=(
            "Mode of agent usage. `asr-llm-tts` indicates audio input and output. "
            "`llm-tts` indicates text input and audio output."
        ),
        examples=["asr-llm-tts", "llm-tts"],
    )

    incoming_sampling_rate: Optional[int] = Field(
        default=16000,
        description=(
            "Sampling rate of the audio sent to the server. Lower rates generally "
            "yield faster transcription."
        ),
        examples=[8000, 16000, 22050],
    )

    return_sampling_rate: Optional[int] = Field(
        default=24000,
        description="Sampling rate of the audio returned from the server.",
        examples=[8000, 16000, 22050, 24000],
    )

    incoming_encoding: Optional[str] = Field(
        default="pcm_linear",
        description="Encoding of the audio sent to the server.",
        examples=["pcm_linear", "pcm_mulaw"],
    )

    return_encoding: Optional[str] = Field(
        default="pcm_linear",
        description="Encoding of the audio returned from the server.",
        examples=["pcm_linear", "pcm_mulaw"],
    )

    mcp_servers: Optional[Union[str, List[str]]] = Field(
        default=None,
        description="A list of MCP servers",
    )

    @field_validator("mcp_servers", mode="before")
    def mcp_servers_check(cls, v):
        return ",".join(v) if isinstance(v, list) else v


class TTSConfig(BaseConfig):
    """
    Model parameters for the text-to-speech endpoints.

    See https://docs.neuphonic.com/build-group/text-to-speech#text-to-speech-configuration
    """

    speed: Optional[float] = Field(
        default=1.0,
        description="Accepted for compatibility; the server ignores it.",
        examples=[1.0],
    )

    temperature: Optional[float] = Field(
        default=None,
        description="Sampling temperature. Unset uses the model's default.",
        examples=[0.5, 0.9],
    )

    top_k: Optional[int] = Field(
        default=None,
        description="Sample from the `top_k` most likely tokens. Unset uses the default.",
        examples=[20, 50],
    )

    lang_code: str = Field(
        default="en",
        description="Language code for the desired language.",
        examples=["en", "es", "fr"],
    )

    voice_id: Optional[str] = Field(
        default=None,
        description=(
            "The voice ID for the desired voice. Ensure this voice ID is available for the "
            "selected model."
        ),
        examples=["8e9c4bc8-3979-48ab-8626-df53befc2090"],
    )

    sampling_rate: Optional[int] = Field(
        default=24000,
        description="Sampling rate of the audio returned from the server.",
        examples=[8000, 16000, 22050, 24000],
    )

    encoding: Optional[str] = Field(
        default="pcm_linear",
        description="Encoding of the audio returned from the server.",
        examples=["pcm_linear", "pcm_mulaw"],
    )

    output_format: Optional[str] = Field(
        default=None,
        description="An output format for the audio.",
        examples=["wav", "mp3"],
    )

    timestamps: Optional[bool] = Field(
        default=None,
        description="Websocket only. Return word timings (`alignment`) with the audio.",
        examples=[True],
    )

    ipa_key: Optional[str] = Field(
        default=None,
        description="Regional variant for `<phoneme:...>` tags.",
        examples=["es-castilian", "pt-br"],
    )


class APIResponse(BaseModel, Generic[T]):
    """All API responses will be typed with this pydantic model."""

    model_config = ConfigDict(extra="allow")

    data: Optional[T] = Field(
        default=None,
        description="API response data. Contains data on a successful response.",
    )

    metadata: Optional[dict] = Field(
        default=None,
        description=(
            "Additional metadata from the API. Includes pagination metadata for paginated "
            "endpoints."
        ),
    )

    """
    The following fields are only for responses from SSE endpoints.
    """
    status_code: Optional[int] = Field(
        default=None,
        description=(
            "Status code of the API response. Only set for responses on SSE endpoints."
        ),
        examples=[200, 400],
    )

    errors: Optional[List[str]] = Field(
        default=None,
        description=(
            "All errors associated with the SSE response, if the status_code is non-2XX."
        ),
    )


class AudioBaseModel(BaseModel):
    """
    Base model for any models containing audio.
    """

    model_config = ConfigDict(extra="allow")

    audio: Optional[bytes] = Field(
        default=None,
        description=(
            "Audio received from the server. The server returns audio as a base64 encoded string, "
            "which will be parsed into bytes by the field_validator."
        ),
    )

    @field_validator("audio", mode="before")
    def validate(cls, v: Optional[Union[str, bytes]]) -> Optional[bytes]:
        """Convert the received audio from the server from base64 into bytes."""
        if isinstance(v, str):
            return base64.b64decode(v)
        elif isinstance(v, bytes):
            return v
        elif v is None:
            return None

        raise ValueError("`audio` must be a base64 encoded string or bytes.")


class WordTiming(BaseModel):
    """One word: its timing in ms, and `text[char_start:char_end]` in the text you sent."""

    text: str
    start_ms: float
    duration_ms: float
    char_start: int
    char_end: int

    @property
    def end_ms(self) -> float:
        return self.start_ms + self.duration_ms


class Alignment(BaseModel):
    """
    Word timings sent with `TTSConfig(timestamps=True)`. The lists line up by index. Times and
    character offsets count from the start of the stream, i.e. offsets index everything sent
    since the connection opened, joined; both restart at zero after `<RESET>`/`<CANCEL>`.
    """

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    units: List[str] = Field(default_factory=list)
    unit_start_times_ms: List[float] = Field(
        default_factory=list, alias="unitStartTimesMs"
    )
    unit_durations_ms: List[float] = Field(
        default_factory=list, alias="unitDurationsMs"
    )
    char_start_offsets: List[int] = Field(
        default_factory=list, alias="charStartOffsets"
    )
    char_end_offsets: List[int] = Field(default_factory=list, alias="charEndOffsets")

    @property
    def words(self) -> List[WordTiming]:
        return [
            WordTiming(
                text=text,
                start_ms=start,
                duration_ms=duration,
                char_start=char_start,
                char_end=char_end,
            )
            for text, start, duration, char_start, char_end in zip(
                self.units,
                self.unit_start_times_ms,
                self.unit_durations_ms,
                self.char_start_offsets,
                self.char_end_offsets,
            )
        ]


class TTSResponse(AudioBaseModel):
    """Structure of data received from TTS endpoints, when using any client in `Neuphonic.tts`."""

    text: Optional[str] = Field(
        default=None, description="Text corresponding to the audio snippet."
    )

    sampling_rate: Optional[int] = Field(
        default=None,
        description="Sampling rate of the audio snippet.",
        examples=[8000, 16000, 22050, 24000],
    )

    stop: Optional[bool] = Field(
        default=None,
        description="Websocket only. True on the last message after a `<STOP>`.",
    )

    context_id: Optional[str] = Field(
        default=None,
        description="Websocket only. The `context_id` sent with this audio's text.",
    )

    alignment: Optional[Alignment] = Field(
        default=None,
        description="Websocket only, with `timestamps=True`: this message's word timings.",
    )

    alignment_unavailable: Optional[str] = Field(
        default=None,
        description="Why no timings will come (e.g. the voice has no timing data).",
    )

    @field_validator("context_id", mode="before")
    def parse_context_id(cls, v):
        """The server echoes `context_id` as sent, which may be a number."""
        return None if v is None else str(v)


class AgentResponse(AudioBaseModel):
    """Structure of data received from Agent endpoints, when using any client in `Neuphonic.agent`."""

    type: str = Field(
        description="Type of message being sent by the server",
        examples=["llm_response", "audio_response", "user_transcript"],
    )

    text: Optional[str] = Field(
        default=None,
        description=(
            "Corresponding text if the `type` is `llm_response` or `user_transcript`."
        ),
    )


class WebsocketEvents(Enum):
    """Enum describing all valid websocket events that callbacks can be bound to."""

    OPEN: str = "open"
    MESSAGE: str = "message"
    CLOSE: str = "close"
    ERROR: str = "error"


class WebsocketEventHandlers(BaseModel):
    """Pydantic model to hold all websocket callbacks."""

    open: Optional[Callable[[], Awaitable[None]]] = None
    message: Optional[Callable[[APIResponse[T]], Awaitable[None]]] = None
    close: Optional[Callable[[], Awaitable[None]]] = None
    error: Optional[Callable[[Exception], Awaitable[None]]] = None


class NeuphonicError(Exception):
    """The server refused a request: `message` says why. Raised, or passed to the websocket
    `error` handler."""

    def __init__(
        self,
        message: str,
        status_code: Optional[int] = None,
        errors: Optional[List[str]] = None,
        context_id: Optional[str] = None,
    ):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.errors = errors
        self.context_id = context_id
