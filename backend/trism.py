"""Calls the published TRiSM agent. The API key stays here, on the server, and never reaches the browser."""

from __future__ import annotations

from dataclasses import dataclass

import httpx


class TrismError(Exception):
    """TRiSM could not be reached or refused the call. The message is safe to show to users."""


class TrismTimeout(TrismError):
    pass


@dataclass
class TrismReply:
    conversation_id: str
    content: str


class TrismClient:
    def __init__(self, base_url: str, api_key: str, model: str, timeout_seconds: float = 45):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout_seconds
        self._headers = {"Authorization": f"Bearer {api_key}"}

    def chat(self, message: str, conversation_id: str | None = None, end_user_id: str | None = None) -> TrismReply:
        """One turn. Without conversation_id TRiSM starts a new conversation and returns its id."""
        body = {"model": self.model, "message": message}
        if conversation_id:
            body["conversation_id"] = conversation_id
        if end_user_id:
            body["end_user_id"] = end_user_id
        try:
            response = httpx.post(f"{self.base_url}/v1/chat", json=body, headers=self._headers, timeout=self.timeout)
        except httpx.TimeoutException:
            raise TrismTimeout(f"No answer from TRiSM within {self.timeout:.0f} seconds.") from None
        except httpx.HTTPError as e:
            raise TrismError(f"Could not reach TRiSM ({type(e).__name__}).") from None
        if response.status_code in (401, 403):
            raise TrismError("TRiSM refused the cockpit's API key.")
        if response.status_code >= 400:
            raise TrismError(f"TRiSM answered with an error (HTTP {response.status_code}).")
        data = response.json()
        return TrismReply(conversation_id=data["conversation_id"], content=data["message"]["content"])

    def delete_conversation(self, conversation_id: str) -> None:
        """Best effort: a conversation that is already gone is not an error."""
        try:
            httpx.delete(f"{self.base_url}/v1/chat/{conversation_id}", headers=self._headers, timeout=10)
        except httpx.HTTPError:
            pass
