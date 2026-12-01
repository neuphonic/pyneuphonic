import httpx
import json
import re
import warnings
from contextlib import aclosing
from typing import Generator, AsyncGenerator, Optional, Union
from pyneuphonic._endpoint import Endpoint
from pyneuphonic.models import (
    TTSConfig,
    APIResponse,
    TTSResponse,
    NeuphonicError,
    to_dict,
)


class SSEClientBase(Endpoint):
    """Contains shared functions used by both the SSEClient and the AsyncSSE Client."""

    _jwt: Optional[str] = None

    def _parse_message(self, message: str) -> Optional[APIResponse[TTSResponse]]:
        """
        Parse one line of the event stream: `data: {...}` lines become an APIResponse, others
        (`event: ...`, blank) return None. Raises NeuphonicError on an error event.
        """
        message = message.strip()

        if not message.startswith("data:"):
            return None

        value = message[len("data:") :].strip()

        if not value:
            return None

        message = APIResponse[TTSResponse](**json.loads(value))

        if message.errors is not None or (
            message.status_code is not None and message.status_code >= 400
        ):
            errors = message.errors or []
            raise NeuphonicError(
                f"Status {message.status_code} error received: {errors}.",
                status_code=message.status_code,
                errors=errors,
            )

        return message

    def _prepare(self, text: str, tts_config: Union[TTSConfig, dict]) -> TTSConfig:
        if not isinstance(tts_config, TTSConfig):
            tts_config = TTSConfig(**tts_config)

        assert isinstance(text, str), "`text` should be an instance of type `str`."

        if tts_config.timestamps:
            warnings.warn(
                "`timestamps` only works on the websocket client; SSE ignores it.",
                stacklevel=3,
            )

        return tts_config

    def _body(self, text: str, tts_config: TTSConfig) -> dict:
        body = {"text": text, **to_dict(tts_config)}
        body.pop("timestamps", None)
        return body

    @staticmethod
    def _error_page(response: httpx.Response) -> Optional[NeuphonicError]:
        """
        A failed response that is not an event stream, e.g. a gateway's HTML 502 page. Its lines
        are not `data:` events, so without this check `send` would yield nothing and no error.
        (Server refusals are event streams too, and are raised by `_parse_message`.)
        """
        content_type = response.headers.get("content-type", "")

        if response.is_success or content_type.startswith("text/event-stream"):
            return None

        body = response.text.strip()
        title = re.search(r"<title>(.*?)</title>", body, re.IGNORECASE | re.DOTALL)
        body = (title.group(1).strip() if title else body)[:200]
        return NeuphonicError(
            f"Status {response.status_code} error received: {body}",
            status_code=response.status_code,
            errors=[body] if body else [],
        )

    @property
    def _send_headers(self) -> dict:
        """The JWT after `jwt_auth()`, else the API key. The server ignores `Authorization`
        whenever `x-api-key` is sent, so never both. `self.headers` keeps the API key, so
        `jwt_auth()` can be called again once the JWT expires."""
        if self._jwt is None:
            return self.headers

        return {"Authorization": f"Bearer {self._jwt}"}


class SSEClient(SSEClientBase):
    def jwt_auth(self) -> None:
        """
        Authenticate with the server to obtain a JWT token.

        This method sends a POST request to the server's authentication endpoint to exchange the
        API key for a JWT token.
        The token is then used for subsequent `send` calls. It expires (after an hour by
        default): call `jwt_auth()` again to get a new one.
        Using JWT auth for subsequent requests speeds up the time to first audio byte when using
        the SSEClient.send method.
        Using JWT auth is recommended for situations where latency is a priority.

        Raises
        ------
        httpx.HTTPStatusError
            If the authentication request fails, an HTTPStatusError is raised with
            details about the failure.
        """

        response = super().post(
            endpoint="/sse/auth",
            message="Failed to authenticate for a JWT.",
        )

        self._jwt = response.data["jwt_token"]

    def send(
        self,
        text: str,
        tts_config: Union[TTSConfig, dict] = TTSConfig(),
        timeout: float = 20,
    ) -> Generator[APIResponse[TTSResponse], None, None]:
        """
        Send a text to the TTS (text-to-speech) service and receive a stream of APIResponse messages.

        Parameters
        ----------
        text : str
            The text to be converted to speech.
        tts_config : Union[TTSConfig, dict], optional
            The TTS configuration settings. Can be an instance of TTSConfig or a dictionary which
            will be parsed into a TTSConfig.
        timeout : Optional[float]
            The timeout in seconds for the request.

        Yields
        ------
        Generator[APIResponse[TTSResponse], None, None]
            A generator yielding APIResponse messages.
        """
        tts_config = self._prepare(text, tts_config)

        with httpx.stream(
            method="POST",
            url=f"{self.http_url}/sse/speak/{tts_config.lang_code}",
            headers=self._send_headers,
            json=self._body(text, tts_config),
            timeout=timeout,
        ) as response:
            if not response.is_success:
                response.read()
                if error := self._error_page(response):
                    raise error

            for message in response.iter_lines():
                parsed_message = self._parse_message(message)

                if parsed_message is not None:
                    yield parsed_message


class AsyncSSEClient(SSEClientBase):
    async def jwt_auth(self) -> None:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{self.http_url}/sse/auth", headers=self.headers, timeout=self.timeout
            )

            self.raise_for_status(
                response=response,
                message="Failed to authenticate for a JWT.",
            )

            self._jwt = response.json()["data"]["jwt_token"]

    async def send(
        self,
        text: str,
        tts_config: Union[TTSConfig, dict] = TTSConfig(),
        timeout: float = 20,
    ) -> AsyncGenerator[APIResponse[TTSResponse], None]:
        tts_config = self._prepare(text, tts_config)

        async with httpx.AsyncClient() as client:
            async with client.stream(
                method="POST",
                url=f"{self.http_url}/sse/speak/{tts_config.lang_code}",
                headers=self._send_headers,
                json=self._body(text, tts_config),
                timeout=timeout,
            ) as response:
                if not response.is_success:
                    await response.aread()
                    if error := self._error_page(response):
                        raise error

                # Close httpx's line iterator even when an error event is raised mid-stream,
                # or it is finalised after the event loop has gone ("Task was destroyed").
                async with aclosing(response.aiter_lines()) as lines:
                    async for message in lines:
                        parsed_message = self._parse_message(message)

                        if parsed_message is not None:
                            yield parsed_message
