import asyncio
import logging
import websockets
from websockets.exceptions import ConnectionClosed, ConnectionClosedOK, InvalidStatus
from typing import Callable, Optional, Union
import json
import ssl
import certifi
from abc import ABC, abstractmethod

from pyneuphonic._endpoint import Endpoint
from pyneuphonic.models import (
    WebsocketEventHandlers,
    TTSConfig,
    APIResponse,
    TTSResponse,
    WebsocketEvents,
    BaseConfig,
    AgentConfig,
    AgentResponse,
    NeuphonicError,
)
from pyneuphonic.markup import STOP, RESET, CANCEL
from pydantic import BaseModel

logger = logging.getLogger("pyneuphonic")

_CLOSED = object()
"""Queued when the connection ends, so `receive()` raises instead of waiting forever."""


class AsyncWebsocketBase(Endpoint, ABC):
    """
    Abstract base class for asynchronous websocket clients.

    Parameters
    ----------
    api_key : str
        The API key for authentication.
    base_url : str
        The base URL for the websocket connection.
    response_type : BaseModel
        The type of response expected from the websocket. This will be one of TTSResponse and
        AgentResponse.
    """

    def __init__(
        self,
        api_key: str,
        base_url: str,
        response_type: BaseModel,
    ):
        super().__init__(api_key=api_key, base_url=base_url)

        self.event_handlers = WebsocketEventHandlers()
        self.message_queue = asyncio.Queue()

        self._ws = None
        self._tasks = []
        self._closed = True

        self.response_type = response_type

    @property
    def ssl_context(self):
        ssl_context = (
            None
            if self._is_localhost()
            else ssl.create_default_context(cafile=certifi.where())
        )

        return ssl_context

    @abstractmethod
    def url(self, config: Union[BaseConfig, dict]) -> str:
        """
        Construct the URL for the websocket connection.

        Parameters
        ----------
        config : Union[BaseConfig, dict]
            Configuration for the websocket connection. This is required to extract the query
            parameters.

        Returns
        -------
        str
            The constructed URL. E.g.: wss://api.neuphonic.com/speak/en
        """
        pass

    def on(self, event: WebsocketEvents, handler: Callable):
        """
        Register an event handler for a specific websocket event.

        Parameters
        ----------
        event : WebsocketEvents
            The event to handle.
        handler : Callable
            The function to call when the event occurs.

        Raises
        ------
        ValueError
            If the event is not a valid WebsocketEvents.
        """
        if event not in WebsocketEvents:
            raise ValueError(f'Event "{event}" is not a valid event.')

        setattr(self.event_handlers, event.value, handler)

    @abstractmethod
    async def open(self, config: Union[BaseConfig, dict]):
        """
        Open the websocket connection. After this function is called, the websocket will start
        listening and sending requests.

        Parameters
        ----------
        config : Union[BaseConfig, dict]
            Configuration for the websocket connection.
        """
        if not self._closed:
            await self.close()

        self.message_queue = asyncio.Queue()

        try:
            self._ws = await websockets.connect(
                self.url(config),
                ssl=self.ssl_context,
                additional_headers=self.headers,
            )
        except InvalidStatus as exce:
            status = exce.response.status_code
            reason = (exce.response.body or b"").decode(errors="replace").strip()
            raise NeuphonicError(
                f"Connection to Neuphonic server refused with status {status}"
                + (f": {reason}" if reason else "."),
                status_code=status,
                errors=[reason] if reason else [],
            ) from exce
        except Exception as exce:
            raise ConnectionError(
                "Connection to Neuphonic server failed, please check your configuration."
            ) from exce

        self._closed = False

        if self.event_handlers.open is not None:
            await self.event_handlers.open()

        receive_task = asyncio.create_task(self._receive())
        self._tasks.append(receive_task)

    async def _receive(self):
        """Run as a task from `open`: dispatch each message until the connection ends."""
        ws = self._ws  # a handler may reopen the client: this task only ever owns `ws`
        refused = False

        try:
            async for message in ws:
                if isinstance(message, str):
                    refused = await self._dispatch(json.loads(message)) or refused
        except ConnectionClosed as e:
            # The server closes the socket right after a refusal, which was already reported.
            # Behind a proxy that close can arrive as abnormal (1006) rather than OK (1000).
            if not (refused or isinstance(e, ConnectionClosedOK)):
                await self._handle_error(e)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            await self._handle_error(e)
        finally:
            try:
                if self.event_handlers.close:
                    await self.event_handlers.close()
            finally:
                if self._ws is ws:
                    await self.close()

    async def _dispatch(self, payload: dict) -> bool:
        """
        Send a message to the `message` handler or the `receive` queue. A refusal (`message`
        and no `data`) becomes a NeuphonicError for the `error` handler or `receive` instead;
        returns True for a refusal.
        """
        if "data" not in payload and "message" in payload:
            context_id = payload.get("context_id")
            await self._handle_error(
                NeuphonicError(
                    payload["message"],
                    context_id=None if context_id is None else str(context_id),
                )
            )
            return True

        message = APIResponse[self.response_type](**payload)

        if self.event_handlers.message is not None:
            await self.event_handlers.message(message)
        else:
            await self.message_queue.put(message)

        return False

    async def _handle_error(self, error: Exception):
        if self.event_handlers.error is not None:
            await self.event_handlers.error(error)
        elif self.event_handlers.message is not None:
            logger.error(f"Websocket error with no error handler set: {error}")
        else:
            await self.message_queue.put(error)

    async def send(self, message: Union[str, dict], *args, **kwargs):
        """
        Send a message through the websocket.

        Parameters
        ----------
        message : Union[str, dict]
            The message to send. Must be a string or a dictionary.

        Raises
        ------
        AssertionError
            If the message is not a string or dictionary.
        ConnectionError
            If the connection is not open, e.g. the server closed it after refusing a request.
        """
        assert isinstance(
            message, (str, dict)
        ), "Message must be an instance of str or dict"

        message = message if isinstance(message, str) else json.dumps(message)

        if self._closed:
            raise ConnectionError("The websocket connection is closed.")

        try:
            await self._ws.send(message)
        except ConnectionClosed as e:
            # e.g. the server closes the socket right after refusing a request.
            raise ConnectionError("The websocket connection is closed.") from e

    async def receive(self):
        """
        Receive a message from the message queue. This is where messages are placed if no message
        handler has been set.

        Returns
        -------
        APIResponse
            The next message in the queue.

        Raises
        ------
        NeuphonicError
            If the server refused a request and no `error` handler is set.
        ConnectionError
            If the connection has closed and every message has been received.
        """
        message = await self.message_queue.get()

        if message is _CLOSED:
            self.message_queue.put_nowait(_CLOSED)
            raise ConnectionError("The websocket connection is closed.")

        if isinstance(message, Exception):
            raise message

        return message

    async def close(self):
        """Close the connection and cancel its tasks. Safe to call more than once."""
        if self._closed:
            return

        self._closed = True
        # Queued here, not in `_receive`: that task may be cancelled before it ever starts.
        self.message_queue.put_nowait(_CLOSED)
        current = asyncio.current_task()

        for task in self._tasks:
            if task is current or task.done():
                continue

            task.cancel()

            try:
                await task
            except asyncio.CancelledError:
                pass

        self._tasks = [task for task in self._tasks if task is current]

        if self._ws is not None:
            await self._ws.close()


class AsyncTTSWebsocketClient(AsyncWebsocketBase):
    """
    Asynchronous websocket client for Text-to-Speech (TTS) operations.

    Parameters
    ----------
    api_key : str
        The API key for authentication.
    base_url : str
        The base URL for the websocket connection.
    """

    def __init__(self, api_key: str, base_url: str):
        super().__init__(
            api_key=api_key,
            base_url=base_url,
            response_type=TTSResponse,
        )

    def url(self, config: Union[TTSConfig, dict]) -> str:
        """
        See AsyncWebsocketClientBase.url
        """
        if not isinstance(config, TTSConfig):
            config = TTSConfig(**config)

        return f"{self.ws_url}/speak/{config.lang_code}?{config.to_query_params()}"

    async def open(self, tts_config: Union[TTSConfig, dict] = TTSConfig()):
        """
        See AsyncWebsocketClientBase.open. Raises NeuphonicError if the server refuses the
        connection (e.g. invalid API key, connection limit, unknown `voice_id`).
        """
        await super().open(tts_config)

    async def send(
        self,
        message: Union[str, dict],
        autocomplete: bool = False,
        context_id: Optional[str] = None,
    ):
        """
        Send text through the TTS websocket.

        Parameters
        ----------
        message : Union[str, dict]
            The text to send, or a dict such as ``{"text": "...", "context_id": "1"}``.
        autocomplete : bool, optional
            Follow the text with `<STOP>`, so everything sent so far is spoken.
        context_id : Optional[str], optional
            Returned on every audio message for this text, to match audio to its request.
        """
        if context_id is not None:
            if isinstance(message, str):
                message = {"text": message}
            message = {**message, "context_id": context_id}

        await super().send(message=message)

        if autocomplete:
            await self.complete(context_id=context_id)

    async def complete(self, context_id: Optional[str] = None):
        """Send `<STOP>`, so the server speaks everything sent so far."""
        message = {"text": f" {STOP}"}

        if context_id is not None:
            message["context_id"] = context_id

        await super().send(message)

    async def reset(self, context_id: Optional[str] = None):
        """Send `<RESET>`: speak what was sent so far, then start a fresh utterance whose word
        timings start again from zero."""
        await super().send(
            RESET if context_id is None else {"text": RESET, "context_id": context_id}
        )

    async def cancel(self):
        """
        Send `<CANCEL>`: drop unspoken text and stop generating. Audio already in flight can
        still arrive and a cancelled utterance gets no `stop=True` message, so skip audio whose
        `context_id` isn't the current one. Cancelled text is still billed.
        """
        await super().send(CANCEL)


class AsyncAgentWebsocketClient(AsyncWebsocketBase):
    """
    Asynchronous websocket client for /agents operations.

    Parameters
    ----------
    api_key : str
        The API key for authentication.
    base_url : str
        The base URL for the websocket connection.
    """

    def __init__(self, api_key: str, base_url: str):
        super().__init__(
            api_key=api_key,
            base_url=base_url,
            response_type=AgentResponse,
        )

    def url(self, config: Union[AgentConfig, dict]) -> str:
        """
        See AsyncWebsocketClientBase.url
        """
        if not isinstance(config, AgentConfig):
            config = AgentConfig(**config)

        return f"{self.ws_url}/agents?{config.to_query_params()}"

    async def open(self, agent_config: Union[TTSConfig, dict] = AgentConfig()):
        """
        See AsyncWebsocketClientBase.open
        """
        await super().open(agent_config)
