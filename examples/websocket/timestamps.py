"""
Print each word as it is spoken, using word timings, with a <phoneme:...> tag and a pause.

    NEUPHONIC_API_KEY=... python examples/websocket/timestamps.py
"""

import asyncio

from pyneuphonic import Neuphonic, NeuphonicError, TTSConfig, pause, phoneme


async def main():
    client = Neuphonic()
    ws = client.tts.AsyncWebsocketClient()

    text = (
        f"Please welcome {phoneme('ˈdeɪtə')}, our guest. {pause(500)} "
        "The lens costs $42 today."
    )

    await ws.open(TTSConfig(lang_code="en", timestamps=True))
    await ws.send(text, autocomplete=True, context_id="intro")

    try:
        while True:
            message = await ws.receive()

            if message.data.alignment:
                for word in message.data.alignment.words:
                    spoken = text[word.char_start : word.char_end]
                    print(
                        f"{word.start_ms:>7.0f} ms  +{word.duration_ms:>4.0f} ms  {spoken}"
                    )
            elif message.data.alignment_unavailable:
                print(
                    f"No timings for this voice: {message.data.alignment_unavailable}"
                )

            if message.data.stop:
                break
    except NeuphonicError as error:
        print(f"Refused: {error.message}")
    finally:
        await ws.close()


if __name__ == "__main__":
    asyncio.run(main())
