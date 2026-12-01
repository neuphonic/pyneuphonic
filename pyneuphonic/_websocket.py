import asyncio
import logging
import websockets
from websockets.exceptions import ConnectionClosedOK, InvalidStatus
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
        try:
            self._ws = await websockets.connect(
                self.url(config),
                ssl=self.ssl_context,
                additional_headers=self.headers,
            )
        except InvalidStatus as exce:
            # The server refused the upgrade: bad key, connection limit, unknown voice...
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
        """
        Receive messages from the websocket and handle them. This is created and launched as an
        async task when when self.open is called.

        Messages with audio go to the `message` handler, or the queue read by `receive`. A message
        refusing a request (it carries `message` and no `data`) is turned into a `NeuphonicError`
        and passed to the `error` handler, or raised by `receive`.
        """
        try:
            async for message in self._ws:
                if not isinstance(message, str):
                    continue

                payload = json.loads(message)

                if "data" not in payload and "message" in payload:
                    await self._handle_error(
                        NeuphonicError(
                            payload["message"],
                            context_id=(
                                None
                                if payload.get("context_id") is None
                                else str(payload["context_id"])
                            ),
                        )
                    )
                    continue

                message = APIResponse[self.response_type](**payload)

                if self.event_handlers.message is not None:
                    await self.event_handlers.message(message)
                else:
                    await self.message_queue.put(message)
        except ConnectionClosedOK:
            pass
        except asyncio.CancelledError:
            raise
        except Exception as e:
            await self._handle_error(e)
        finally:
            if self.event_handlers.close:
                await self.event_handlers.close()

            await self.close()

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
        """
        assert isinstance(
            message, (str, dict)
        ), "Message must be an instance of str or dict"

        message = message if isinstance(message, str) else json.dumps(message)

        await self._ws.send(message)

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
            If the server refused a request (e.g. unsupported markup) and no `error` handler is
            set.
        """
        message = await self.message_queue.get()

        if isinstance(message, Exception):
            raise message

        return message

    async def close(self):
        """
        Close the websocket connection and cancel all tasks. Safe to call more than once, and from
        inside an event handler.
        """
        if self._closed:
            return

        self._closed = True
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
        See AsyncWebsocketClientBase.open

        Raises
        ------
        NeuphonicError
            If the server refuses the connection, e.g. an invalid API key (403), the
            organisation's connection limit, or an unknown `voice_id`.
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
            Whether to follow the text with a `<STOP>`, so everything sent so far is spoken. By
            default False.
        context_id : Optional[str], optional
            An ID returned on every audio message for this text, so you can match audio to the
            request it came from (or skip audio of a request you cancelled).
        """
        if context_id is not None:
            if isinstance(message, str):
                message = {"text": message}
            message = {**message, "context_id": context_id}

        await super().send(message=message)

        if autocomplete:
            await self.complete(context_id=context_id)

    async def complete(self, context_id: Optional[str] = None):
        """
        Send a completion signal '<STOP>' through the TTS websocket, so the server speaks
        everything sent so far.
        """
        message = {"text": f" {STOP}"}

        if context_id is not None:
            message["context_id"] = context_id

        await super().send(message)

    async def reset(self, context_id: Optional[str] = None):
        """
        Send `<RESET>`: speak everything sent so far, then start a fresh utterance. The next
        text carries no prosody over, and its word timings start again from zero.

        Parameters
        ----------
        context_id : Optional[str], optional
            The `context_id` for the held-back end of the text sent before the reset.
        """
        await super().send(
            RESET if context_id is None else {"text": RESET, "context_id": context_id}
        )

    async def cancel(self):
        """
        Send `<CANCEL>`: drop text not yet spoken and stop audio still being generated. The next
        text starts a fresh utterance.

        Audio sent before the server handled the cancel can still arrive, and a cancelled
        utterance gets no final message with `stop=True`, so skip audio whose `context_id` is
        not the current one and stop your own playback (e.g. `AsyncAudioPlayer.stop_playback`).
        Text that is cancelled is still billed.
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
