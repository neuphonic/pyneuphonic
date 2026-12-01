"""
Helpers for the inline markup the text-to-speech API understands.

>>> f"Please welcome {phoneme('ˈdeɪtə')}, our guest. {pause(500)} Thank you."
'Please welcome <phoneme:ˈdeɪtə>, our guest. <pause:500ms> Thank you.'
"""

from typing import Union

STOP = "<STOP>"
RESET = "<RESET>"
CANCEL = "<CANCEL>"


def phoneme(ipa: str) -> str:
    """
    Wrap IPA in a `<phoneme:...>` tag so one word is said exactly as written, e.g.
    ``phoneme("ˈdeɪtə")``. Use the phonemes of the language being spoken: the server rejects
    symbols that language doesn't have.
    """
    ipa = ipa.strip()

    if not ipa or "<" in ipa or ">" in ipa:
        raise ValueError("`ipa` must be non-empty and must not contain '<' or '>'.")

    return f"<phoneme:{ipa}>"


def pause(duration: Union[int, float], unit: str = "ms") -> str:
    """An inline pause, e.g. ``pause(500)`` -> ``"<pause:500ms>"``, ``pause(2, "s")``."""
    if unit not in ("ms", "s") or duration < 0:
        raise ValueError("`duration` must be >= 0 and `unit` must be 'ms' or 's'.")

    value = int(duration) if float(duration).is_integer() else duration
    return f"<pause:{value}{unit}>"
