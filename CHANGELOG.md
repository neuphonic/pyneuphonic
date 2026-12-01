# Changelog

## 3.2.0

### Added
- `TTSConfig(timestamps=True)`: word timings on websocket messages (`message.data.alignment`).
- `phoneme()` and `pause()` helpers for `<phoneme:...>` and `<pause:...>` markup, and
  `TTSConfig(ipa_key=...)`, `temperature` and `top_k`.
- Websocket `context_id`, `reset()` (`<RESET>`) and `cancel()` (`<CANCEL>`); `stop` and
  `context_id` on responses.
- `NeuphonicError`, raised whenever the server refuses a request.

### Fixed
- `SSEClient.jwt_auth()` raised `TypeError`; the JWT is now actually used, and calling
  `jwt_auth()` again after it expires works.
- A refused websocket request (e.g. unsupported phoneme) crashed the message handler.
- A refused websocket connection now reports the server's reason and status.
- `close()` before `open()` raised `AttributeError`; `open()` twice leaked the first socket.
- `receive()` waited forever after the server closed the connection.
- Query parameters are URL-encoded.
- `save_audio` and the players skip messages without audio instead of crashing.
- The async SSE client no longer leaves a pending task behind after an error event.
- The SSE clients raise `NeuphonicError` for a non-stream error response (e.g. a gateway's 502
  page) instead of silently yielding nothing.
- A refused websocket request is reported once, not again as a connection error when the
  server then closes the socket; reconnecting from the `error` handler keeps the new connection.

### Behaviour changes
- Server refusals raise `NeuphonicError` instead of a bare `Exception` (SSE errors and refused
  websocket connections); other websocket connection failures raise `ConnectionError`. Both
  are `Exception` subclasses, so existing `except Exception` code still catches them.
- `receive()` raises `ConnectionError` once the connection is closed and drained, and `send()`
  raises `ConnectionError` on a closed connection (it raised `websockets` errors).

### Tests
- Unit tests no longer need QA credentials. e2e tests only run with `NEUPHONIC_E2E=1`.
