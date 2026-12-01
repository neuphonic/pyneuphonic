from pydantic import BaseModel as BaseModel, field_validator, ConfigDict, Field
from typing import List, Optional, Callable, Awaitable, Union, Literal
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
        """Generate a URL-encoded query string from the object, excluding None values.

        Booleans are written as ``true``/``false`` and every value is percent-encoded, so
        values containing ``&``, ``=`` or spaces can't corrupt the query string.
        """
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
        description=(
            "Accepted for compatibility and ignored by the server: speech is always generated "
            "at its natural pace. It must be a number if sent."
        ),
        examples=[1.0],
    )

    temperature: Optional[float] = Field(
        default=None,
        ge=0,
        le=5,
        description=(
            "Sampling temperature of the text-to-speech model. Range: 0 to 5, where 0 is "
            "greedy. Leave unset to use the model's default."
        ),
        examples=[0.5, 0.9],
    )

    top_k: Optional[int] = Field(
        default=None,
        ge=1,
        le=64,
        description=(
            "Sample from the `top_k` most likely tokens. Range: 1 to 64. Leave unset to use "
            "the model's default."
        ),
        examples=[20, 50],
    )

    lang_code: str = Field(
        default="en",
        description=(
            "Language code for the desired language. With a `voice_id`, speech is in that "
            "voice's own language."
        ),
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
        description=(
            "WebSocket only. Return word timings (`alignment`) alongside the audio, for "
            "highlighting text as it is spoken. SSE responses never carry word timings."
        ),
        examples=[True],
    )

    ipa_key: Optional[Literal["es-castilian", "pt-br"]] = Field(
        default=None,
        description=(
            "Use a regional variant's sounds for `<phoneme:...>` tags: Castilian Spanish or "
            "Brazilian Portuguese."
        ),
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

    """
    The following fields are only set on websocket messages that carry no audio.
    """
    message: Optional[str] = Field(
        default=None,
        description=(
            "Set when the server refuses a websocket request instead of speaking it, e.g. "
            "unsupported `<phoneme:...>` markup or an exhausted usage allowance."
        ),
    )

    context_id: Optional[str] = Field(
        default=None,
        description="The `context_id` of the refused request, if it had one.",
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
    """One word of an `Alignment`, with its timing and its position in the text you sent."""

    text: str = Field(description="The word, as you sent it.")
    start_ms: float = Field(
        description="When it starts, in ms from the start of the stream."
    )
    duration_ms: float = Field(description="How long it lasts, in ms.")
    char_start: int = Field(description="Where the word starts in your text.")
    char_end: int = Field(description="Where the word ends in your text (exclusive).")

    @property
    def end_ms(self) -> float:
        return self.start_ms + self.duration_ms


class Alignment(BaseModel):
    """
    Word timings returned on websocket messages when `TTSConfig(timestamps=True)`.

    The five lists line up: index `i` of each describes the same word. Times are measured from
    the start of the stream (they restart at zero after `<RESET>` or `<CANCEL>`), and character
    offsets point into the text you sent, never the normalised text.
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
        """The alignment as a list of `WordTiming` objects."""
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
        description=(
            "Websocket only. True on the last message of text you ended with `<STOP>`."
        ),
    )

    context_id: Optional[str] = Field(
        default=None,
        description="Websocket only. The `context_id` sent with the text this audio is for.",
    )

    alignment: Optional[Alignment] = Field(
        default=None,
        description=(
            "Websocket only, with `timestamps=True`. Word timings for this message; `None` "
            "when the message carries none or the voice has no timing data."
        ),
    )

    alignment_unavailable: Optional[str] = Field(
        default=None,
        description=(
            "Set (with `alignment` None) when the voice has no timing data, so you can tell "
            '"none coming" from "not yet".'
        ),
    )

    @field_validator("sampling_rate", mode="before")
    def parse_sampling_rate(cls, v):
        """The server echoes `sampling_rate` back as sent, which may be a string."""
        return int(v) if isinstance(v, str) and v.isdigit() else v

    @field_validator("context_id", mode="before")
    def parse_context_id(cls, v):
        """`context_id` may be sent as any JSON value; expose it as a string."""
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
    """
    Raised (or passed to the websocket `error` handler) when the server refuses a request.

    Attributes
    ----------
    message
        What the server said, e.g. why `<phoneme:...>` markup was refused.
    status_code
        HTTP status of an SSE refusal or a refused websocket upgrade, if there was one.
    errors
        The SSE `errors` list, if any.
    context_id
        The `context_id` of the refused websocket request, if it had one.
    """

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
