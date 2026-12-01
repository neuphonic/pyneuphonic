from typing import List, Optional

import httpx

from pyneuphonic._endpoint import Endpoint
from pyneuphonic.models import APIResponse


class Pronunciation(Endpoint):
    """
    Tools for writing `<phoneme:...>` tags: the IPA inventory the model has tokens for, a
    validator, and suggestions for how to say a word in context.

    See https://docs.neuphonic.com/build-group/text-to-speech#pronunciation
    """

    def inventory(self) -> APIResponse[dict]:
        """
        The IPA symbols the model can say, per language key.

        Returns
        -------
        APIResponse[dict]
            response.data['languages'] maps each language key (e.g. 'en', 'es-castilian') to its
            phone tables; response.data['all_tokens'] lists every symbol.
        """
        response = httpx.get(
            f"{self.http_url}/ipa/inventory", headers=self.headers, timeout=self.timeout
        )
        self.raise_for_status(response, message="Failed to fetch the IPA inventory.")

        return APIResponse(data=response.json())

    def validate(
        self,
        ipa: Optional[str] = None,
        key: str = "en",
        items: Optional[List[dict]] = None,
    ) -> APIResponse[dict]:
        """
        Check IPA against the model's inventory before putting it in a `<phoneme:...>` tag.

        Parameters
        ----------
        ipa
            The IPA to check, e.g. ``"ˈdeɪtə"``.
        key
            Language key: a language code such as ``"en"``, or ``"es-castilian"``/``"pt-br"``.
        items
            Check several at once: a list of ``{"ipa": ..., "key": ...}`` (``key`` optional).

        Returns
        -------
        APIResponse[dict]
            response.data is the validation result, or ``{"results": [...]}`` for `items`.
        """
        if (ipa is None) == (items is None):
            raise ValueError("Pass exactly one of `ipa` or `items`.")

        body = {"key": key}
        if items is not None:
            body["items"] = items
        else:
            body["ipa"] = ipa

        response = httpx.post(
            f"{self.http_url}/ipa/validate",
            json=body,
            headers=self.headers,
            timeout=self.timeout,
        )
        self.raise_for_status(response, message="Failed to validate IPA.")

        return APIResponse(data=response.json())

    def suggest(
        self,
        word: str,
        text: str = "",
        offset: Optional[int] = None,
        key: str = "en",
        limit: Optional[int] = None,
        timeout: float = 30,
    ) -> APIResponse[dict]:
        """
        Suggest IPA for a word, in the sentence it appears in. Every suggestion is already
        validated, so it can go straight into `pyneuphonic.markup.phoneme(...)`.

        Parameters
        ----------
        word
            The word to pronounce.
        text
            The sentence or script containing the word, for context. Without it this is a plain
            dictionary lookup.
        offset
            Character offset of the occurrence of `word` in `text`, when it appears more than once.
        key
            Language key, e.g. ``"en"``.
        limit
            Maximum number of suggestions (1 to 8).
        timeout
            Request timeout in seconds. Suggestions can take several seconds.

        Returns
        -------
        APIResponse[dict]
            response.data holds the suggestions, and anything dropped as out of domain.
        """
        body = {"word": word, "text": text, "key": key}
        if offset is not None:
            body["offset"] = offset
        if limit is not None:
            body["limit"] = limit

        response = httpx.post(
            f"{self.http_url}/ipa/suggest",
            json=body,
            headers=self.headers,
            timeout=timeout,
        )
        self.raise_for_status(response, message="Failed to suggest IPA.")

        return APIResponse(data=response.json())
