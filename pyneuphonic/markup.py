"""
Helpers for the inline markup the text-to-speech API understands.

See https://docs.neuphonic.com/build-group/text-to-speech#pronunciation and
https://docs.neuphonic.com/build-group/text-to-speech#inline-pauses

Example
-------
>>> from pyneuphonic.markup import phoneme, pause
>>> f"Please welcome {phoneme('ˈdeɪtə')}, our guest. {pause(500)} Thank you."
'Please welcome <phoneme:ˈdeɪtə>, our guest. <pause:500ms> Thank you.'
"""

from typing import Union

STOP = "<STOP>"
"""Flush: speak everything sent so far. May end any text."""

RESET = "<RESET>"
"""Sent on its own: speak what is queued, then start a fresh utterance timed from zero."""

CANCEL = "<CANCEL>"
"""Sent on its own: drop queued text and stop generating, then start a fresh utterance."""

PHONEME_LANGUAGES = ("en", "de", "nl", "fr", "it", "es", "pt", "ru", "hi", "ko")
"""Languages that accept `<phoneme:...>` tags. Other languages reject the request."""


def phoneme(ipa: str) -> str:
    """
    Wrap an IPA transcription in a `<phoneme:...>` tag, to say one word exactly as written.

    Bare, `/slashed/` or `[bracketed]` IPA all work, and `ˈ` marks the stressed syllable. Use
    the phonemes of the language you are synthesising, or the request is rejected. The
    pronunciation tool on the dashboard, or `client.pronunciation.suggest(...)`, will find the
    IPA for a word.

    Parameters
    ----------
    ipa
        The IPA transcription, e.g. ``"ˈdeɪtə"``.

    Returns
    -------
    str
        The tag, e.g. ``"<phoneme:ˈdeɪtə>"``.
    """
    ipa = ipa.strip()

    if not ipa:
        raise ValueError("`ipa` must not be empty.")
    if any(c in ipa for c in "<>"):
        raise ValueError("`ipa` must not contain '<' or '>'.")

    return f"<phoneme:{ipa}>"


def pause(duration: Union[int, float], unit: str = "ms") -> str:
    """
    An inline pause of silence. Billed at 1 character per started second of silence.

    Parameters
    ----------
    duration
        Length of the pause, in `unit`.
    unit
        ``"ms"`` (default) or ``"s"``.

    Returns
    -------
    str
        The tag, e.g. ``"<pause:500ms>"`` or ``"<pause:2s>"``.
    """
    if unit not in ("ms", "s"):
        raise ValueError("`unit` must be 'ms' or 's'.")
    if duration < 0:
        raise ValueError("`duration` must not be negative.")

    value = int(duration) if float(duration).is_integer() else duration
    return f"<pause:{value}{unit}>"
