# PyNeuphonic
The official Neuphonic Python library providing simple, convenient access to the Neuphonic text-to-speech websocket
API from any Python 3.10+ application.

For comprehensive guides and official documentation, check out [https://docs.neuphonic.com](https://docs.neuphonic.com).
If you need support or want to join the community, visit our [Discord](https://discord.gg/G258vva7gZ)!


- [Example Applications](#example-applications)
- [Documentation](#documentation)
- [Installation](#installation)
  - [API Key](#api-key)
- [Audio Generation](#audio-generation)
  - [Configure the Text-to-Speech Synthesis](#configure-the-text-to-speech-synthesis)
  - [SSE (Server Side Events)](#sse-server-side-events)
  - [Asynchronous SSE](#asynchronous-sse)
  - [Asynchronous Websocket](#asynchronous-websocket)
- [Voices](#voices)
  - [Get Voices](#get-voices)
  - [Get Voice](#get-voice)
  - [Clone Voice](#clone-voice)
  - [Update Voice](#update-voice)
  - [Delete Voice](#delete-voice)
- [Saving Audio](#saving-audio)
- [Agents](#agents)
  - [Connecting MCP Servers](#connecting-mcp-servers)
  - [List agents](#list-agents)
  - [Get agent](#get-agent)
  - [Multilingual Agents](#multilingual-agents)
  - [Interruption handling](#interruption-handling)

## Example Applications
Check out the [examples](./examples/) folder for some example applications.

## Documentation
See [https://docs.neuphonic.com](https://docs.neuphonic.com) for the complete API documentation.

## Installation
Install this package into your environment using your chosen package manager:

```bash
pip install pyneuphonic
```

In most cases, you will be playing the audio returned from our servers directly on your device.
We offer utilities to play audio through your device's speakers using `pyaudio`.
To use these utilities, please also `pip install pyaudio`.

> :warning: Mac users encountering a `'portaudio.h' file not found` error can resolve it by running
> `brew install portaudio`.

### API Key
Get your API key from the [Neuphonic website](https://app.neuphonic.com) and set it in your
environment, for example:
```bash
export NEUPHONIC_API_KEY=<YOUR API KEY HERE>
```

## Speech Generation

### Configure the Text-to-Speech Synthesis
To configure the TTS settings, modify the `TTSConfig` model. These match the
[Text-to-Speech Configuration](https://docs.neuphonic.com/build-group/text-to-speech#text-to-speech-configuration)
in the docs.

| Parameter | Type | Description |
|---|---|---|
| `lang_code` | `str` | Language code, e.g. `'en'`, `'es'`, `'zh'`. With a `voice_id`, speech is in that voice's own language. **Default**: `'en'` |
| `voice_id` | `str` | The voice to use. `client.voices.list()` lists them. **Default**: the language's default voice |
| `sampling_rate` | `int` | `8000`, `16000`, `22050` or `24000`. **Default**: `24000` |
| `encoding` | `str` | `'pcm_linear'` or `'pcm_mulaw'`. **Default**: `'pcm_linear'` |
| `timestamps` | `bool` | Websocket only: return word timings with the audio. See [Word Timings](#word-timings). **Default**: off |
| `ipa_key` | `str` | `'es-castilian'` or `'pt-br'`: use that variant's sounds for `<phoneme:...>` tags. See [Pronunciation](#pronunciation) |
| `temperature` | `float` | Sampling temperature, `0` to `5` (`0` is greedy). **Default**: the model's own |
| `top_k` | `int` | Sample from the `top_k` most likely tokens, `1` to `64`. **Default**: the model's own |
| `speed` | `float` | Accepted for compatibility and ignored: speech is generated at its natural pace |

### SSE (Server Side Events)
```python
from pyneuphonic import Neuphonic, TTSConfig
from pyneuphonic.player import AudioPlayer
import os

client = Neuphonic(api_key=os.environ.get('NEUPHONIC_API_KEY'))

sse = client.tts.SSEClient()

# View the TTSConfig object to see all valid options
tts_config = TTSConfig(
    lang_code='en',
    voice_id='e564ba7e-aa8d-46a2-96a8-8dffedade48f'  # use client.voices.list() to view all voice ids
)

# Create an audio player with `pyaudio`
with AudioPlayer() as player:
    response = sse.send('Hello, world!', tts_config=tts_config)
    player.play(response)

    player.save_audio('output.wav')  # save the audio to a .wav file from the player
```

### Asynchronous SSE
```python
from pyneuphonic import Neuphonic, TTSConfig
from pyneuphonic.player import AsyncAudioPlayer
import os
import asyncio

async def main():
    client = Neuphonic(api_key=os.environ.get('NEUPHONIC_API_KEY'))

    sse = client.tts.AsyncSSEClient()

    # Set the desired configuration: language and voice
    tts_config = TTSConfig(lang_code='en', voice_id=None)

    async with AsyncAudioPlayer() as player:
        response = sse.send('Hello, world!', tts_config=tts_config)
        await player.play(response)

        player.save_audio('output.wav')  # save the audio to a .wav file

asyncio.run(main())
```

### Asynchronous Websocket
```python
from pyneuphonic import Neuphonic, TTSConfig, WebsocketEvents
from pyneuphonic.models import APIResponse, TTSResponse
from pyneuphonic.player import AsyncAudioPlayer
import os
import asyncio

async def main():
    client = Neuphonic(api_key=os.environ.get('NEUPHONIC_API_KEY'))

    ws = client.tts.AsyncWebsocketClient()

    # Set the desired voice
    tts_config = TTSConfig(voice_id=None) # will default to the default voice_id, please refer to the Neuphonic Docs

    player = AsyncAudioPlayer()
    await player.open()

    # Attach event handlers. Check WebsocketEvents enum for all valid events.
    async def on_message(message: APIResponse[TTSResponse]):
        await player.play(message.data.audio)

    async def on_close():
        await player.close()

    ws.on(WebsocketEvents.MESSAGE, on_message)
    ws.on(WebsocketEvents.CLOSE, on_close)

    await ws.open(tts_config=tts_config)

    # A special symbol ' <STOP>' must be sent to the server, otherwise the server will wait for
    # more text to be sent before generating the last few snippets of audio
    await ws.send('Hello, world!', autocomplete=True)
    await ws.send('Hello, world! <STOP>')  # Both the above line, and this line, are equivalent

    await asyncio.sleep(3)  # let the audio play
    player.save_audio('output.wav')  # save the audio to a .wav file
    await ws.close()  # close the websocket and terminate the audio resources

asyncio.run(main())
```

### Word Timings
Set `timestamps=True` on the websocket to get the start time and length of every word with the
audio, e.g. to highlight text as it is spoken. SSE responses never carry word timings.

```python
from pyneuphonic import Neuphonic, TTSConfig
import asyncio

async def main():
    client = Neuphonic()
    ws = client.tts.AsyncWebsocketClient()
    await ws.open(TTSConfig(timestamps=True))

    text = 'The lens costs $42 today.'
    await ws.send(text, autocomplete=True)

    while True:
        message = await ws.receive()
        if message.data.alignment:
            for word in message.data.alignment.words:
                print(f'{word.start_ms:>6.0f}ms {text[word.char_start:word.char_end]!r}')
        if message.data.stop:
            break

    await ws.close()

asyncio.run(main())
```

Each `word` has `text`, `start_ms`, `duration_ms`, `end_ms`, `char_start` and `char_end`. Times
are measured from the start of the stream, and offsets point into the text you sent (all of it
joined, if you send in several pieces, e.g. streamed LLM tokens): `$42` comes back as one word
spanning its whole read-out. Both restart at zero after `reset()` or `cancel()`. Voices without timing data return
`alignment=None` with `alignment_unavailable` saying why. The raw arrays are on
`message.data.alignment` (`units`, `unit_start_times_ms`, `unit_durations_ms`,
`char_start_offsets`, `char_end_offsets`).

### Pronunciation
To say a word exactly as you want, wrap its IPA in a `<phoneme:...>` tag. `pyneuphonic.phoneme`
builds the tag for you:

```python
from pyneuphonic import phoneme

text = f'Please welcome {phoneme("ˈdeɪtə")}, our guest.'
# 'Please welcome <phoneme:ˈdeɪtə>, our guest.'
```

Tags work in English, German, Dutch, French, Italian, Spanish, Portuguese, Russian, Hindi and
Korean; use the phonemes of the language you are synthesising, or the request is refused (see
[Errors](#errors)). For Castilian Spanish or Brazilian Portuguese, set
`TTSConfig(ipa_key='es-castilian')` or `TTSConfig(ipa_key='pt-br')`.

### Inline Pauses
Insert silence with `<pause:500ms>`, `<pause:2s>` or `<break time="500ms"/>`, or build the tag
with `pyneuphonic.pause`. Pauses are billed at 1 character per started second of silence.

```python
from pyneuphonic import pause

text = f'Welcome to Neuphonic. {pause(1, "s")} Your audio is being generated.'
```

### Context IDs, Resetting and Cancelling
On the websocket, tag text with a `context_id` and every audio message for it carries the same
ID back on `message.data.context_id`. `message.data.stop` is `True` on the last message of text
ended with `<STOP>`.

```python
await ws.send('Here is a long answer about our opening hours.', autocomplete=True, context_id='reply-1')

# Barge-in: stop generating, stop playback, and speak the new reply.
await ws.cancel()            # sends <CANCEL>
await player.stop_playback()
await ws.send('Sure, go ahead.', autocomplete=True, context_id='reply-2')
```

- `await ws.reset()` sends `<RESET>`: what you have sent is spoken in full, then the next text
  starts a fresh utterance, with no prosody carried over and word timings restarting at zero.
- `await ws.cancel()` sends `<CANCEL>`: unspoken text is dropped and audio still being generated
  stops. Audio already in flight can still arrive and a cancelled reply gets no `stop` message, so
  play only messages whose `context_id` is the current one. Cancelled text is still billed.

### Errors
If the server refuses a request, the SDK raises (or passes to your error handler) a
`pyneuphonic.NeuphonicError` with the server's `message` and, where there is one, a
`status_code`:

- `ws.open()` raises it when the connection is refused, e.g. an invalid API key, your plan's
  connection limit, or an unknown `voice_id`.
- On an open websocket, a refused request (such as unsupported `<phoneme:...>` markup) goes to
  the `WebsocketEvents.ERROR` handler, or is raised by `ws.receive()` if no handler is set. The
  server then closes the connection, so open a new one to continue.
- The SSE clients raise it for an `error` event.

Once a websocket has closed, `ws.send()` raises `ConnectionError`, and so does `ws.receive()`
after the messages already received have been read (instead of waiting forever).

```python
from pyneuphonic import NeuphonicError, WebsocketEvents

async def on_error(error: Exception):
    if isinstance(error, NeuphonicError):
        print(f'Refused ({error.context_id}): {error.message}')

ws.on(WebsocketEvents.ERROR, on_error)
```

## Saving Audio
To save the audio to a file, you can use the `save_audio` function from the `pyneuphonic` package to save the audio from responses from the synchronous SSE client.

```python
from pyneuphonic import save_audio

...
response = sse.send('Hello, world!', tts_config=tts_config)

save_audio(response, 'output.wav')
```

The `save_audio` function takes in two arguments: the response from the TTS service (as well as audio bytes) and the file path to save the audio to.

For async responses, you can use the `async_save_audio` function.

```python
from pyneuphonic import async_save_audio

...

response = sse.send('Hello, world!', tts_config=tts_config)

await async_save_audio(response, 'output.wav')
```

## Voices
### Get Voices
To get all available voices you can run the following snippet.
```python
from pyneuphonic import Neuphonic
import os

client = Neuphonic(api_key=os.environ.get('NEUPHONIC_API_KEY'))
response = client.voices.list()  # get's all available voices
voices = response.data['voices']

voices
```

### Get Voice
To get information about an existing voice please call.
```python
response = client.voices.get(voice_id='<VOICE_ID>')  # gets information about the selected voice id
response.data  # response contains all information about this voice
```


### Clone Voice

To clone a voice based on a audio file, you can run the following snippet.

```python
from pyneuphonic import Neuphonic
import os

client = Neuphonic(api_key=os.environ.get('NEUPHONIC_API_KEY'))

response = client.voices.clone(
    voice_name='<VOICE_NAME>',
    voice_tags=['tag1', 'tag2'],  # optional, add descriptive tags of what your voice sounds like
    voice_file_path='<FILE_PATH>.wav'  # replace with file path to a sample of the voice to clone
)

response.data  # this will contain a success message with the voice_id of the cloned voice
```

If you have successfully cloned a voice, the following message will be displayed: "Voice has
successfully been cloned with ID `<VOICE_ID>`." Once cloned, you can use this voice just like any of
the standard voices when calling the TTS (Text-to-Speech) service.

To see a list of all available voices, including cloned ones, use `client.voices.list()`.

**Note:** Your voice reference clip must meet the following criteria: it should be at least 6
seconds long, in .mp3 or .wav format, and no larger than 10 MB in size.

### Update Voice

You can update any of the attributes of a voice: name, tags and the reference audio file the voice
was cloned on.
You can select which voice to update using either it's `voice_id` or it's name.

```python
# Updating using the original voice's name
response = client.voices.update(
    voice_name='<ORIGINAL_VOICE_NAME>',  # this is the name of voice we want to update

    # Provide any, or all of the following, to update the voice
    new_voice_name='<NEW_VOICE_NAME>',
    new_voice_tags=['new_tag_1', 'new_tag_2'],  # overwrite all previous tags
    new_voice_file_path='<NEW_FILE_PATH>.wav',
)

response.data
```

```python
# Updating using the original voice's `voice_id`
response = client.voices.update(
    voice_id ='<VOICE_ID>',  # this is the id of voice we want to update

    # Provide any, or all of the following, to update the voice
    new_voice_name='<NEW_VOICE_NAME>',
    new_voice_tags=['new_tag_1', 'new_tag_2'],  # overwrite all previous tags
    new_voice_file_path='<NEW_FILE_PATH>.wav',
)

response.data
```

**Note:** Your voice reference clip must meet the following criteria: it should be at least 6 seconds long, in .mp3 or .wav format, and no larger than 10 MB in size.

### Delete Voice
To delete a cloned voice:

```python
# Delete using the voice's name
response = client.voices.delete(voice_name='<VOICE_NAME>')
response.data
```
```python
# Delete using the voices `voice_id`
response = client.voices.delete(voice_id='<VOICE_ID>')
response.data
```


## Agents
With Agents, you can create, manage, and interact with intelligent AI assistants. You can create an
agent easily using the example here:
```python
import os
import asyncio

# View the AgentConfig object for a full list of parameters to configure the agent
from pyneuphonic import Neuphonic, Agent, AgentConfig


async def main():
    client = Neuphonic(api_key=os.environ.get('NEUPHONIC_API_KEY'))

    agent_id = client.agents.create(
        name='Agent 1',
        prompt='You are a helpful agent. Answer in 10 words or less.',
        greeting='Hi, how can I help you today?'
    ).data['agent_id']

    # All additional keyword arguments (such as `agent_id`) are passed as
    # parameters to the model. See AgentConfig model for full list of parameters.
    agent = Agent(client, agent_id=agent_id)

    try:
        await agent.start()

        while True:
            await asyncio.sleep(1)
    except KeyboardInterrupt:
        await agent.stop()

asyncio.run(main())
```

### Connecting MCP Servers
Connect your custom MCP servers to enhance your agent with unlimited capabilities.

You can connect MCP servers to your Agent to provide it with any functionality you need. The Agent will automatically utilize these tools throughout the conversation as appropriate. For an introduction to MCP, refer to the [official documentation](https://modelcontextprotocol.io/introduction).

```python
client = Neuphonic(api_key=os.environ.get('NEUPHONIC_API_KEY'))

agent = Agent(
    client,
    agent_id='<AGENT_ID>',
    mcp_servers=['https://1234-56-789-123-4.ngrok-free.app/sse']
)
```

### List agents
To list all your agents:
```python
response = client.agents.list()
response.data
```

### Get agent
To get information about a specific agent:
```python
response = client.agents.get(agent_id='<AGENT_ID>')
response.data
```

### Multilingual Agents
Neuphonic agents support multiple languages, allowing you to create conversational AI in your preferred language:

- **Available Languages**: For a comprehensive list of supported languages, visit our [Official Documentation - Languages](https://docs.neuphonic.com/build-group/languages)
- **Example Implementation**: Check out the [Spanish agent example](./examples/agents/multilingual_agent.py) to see multilingual capabilities in action

Creating a multilingual agent is as simple as specifying the `lang_code` and appropriate `voice_id` when instantiating your `Agent`.

## Running the Tests
```bash
poetry run pytest --ignore=tests/deprecated            # unit tests; e2e tests are skipped

# e2e tests open real connections, so they only run when asked for (QA or a local stack):
NEUPHONIC_E2E=1 NEUPHONIC_API_KEY=<qa key> NEUPHONIC_API_URL=qa.api.neuphonic.com \
  poetry run pytest --ignore=tests/deprecated
```
