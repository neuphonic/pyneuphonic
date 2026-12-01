"""
Helpers for the inline markup the text-to-speech API understands.

>>> f"Please welcome {phoneme('ˈdeɪtə')}, our guest. {pause(500)} Thank you."
'Please welcome <phoneme:ˈdeɪtə>, our guest. <pause:500ms> Thank you.'
"""

import math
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
    if unit not in ("ms", "s") or not math.isfinite(duration) or duration < 0:
        raise ValueError("`duration` must be finite and >= 0, and `unit` 'ms' or 's'.")

    # Plain decimals only (no "1e-05"): the server reads `<pause:\d+(\.\d+)?(ms|s)>`.
    value = f"{duration:f}".rstrip("0").rstrip(".")
    return f"<pause:{value}{unit}>"
