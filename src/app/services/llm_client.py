"""Thin LLM client. The advisor depends on the LLMClient protocol only, so the
provider can be swapped in one place (see get_llm_client)."""
import logging
import os
from typing import List, Mapping, Optional, Protocol
from urllib.parse import quote

import httpx

logger = logging.getLogger(__name__)
GEMINI_API_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


class LLMError(Exception):
    """The LLM provider failed or returned something unusable."""


class LLMNotConfigured(LLMError):
    """No API key / unsupported provider: the advisor cannot run."""


class LLMClient(Protocol):
    model: str
    embedding_model: str

    async def complete_json(self, system: str, user: str) -> str:
        """Return the model answer as a JSON string."""

    async def embed(self, texts: List[str], task_type: Optional[str] = None) -> List[List[float]]:
        """Return one embedding vector per input text, in order."""

    async def aclose(self) -> None:
        """Release network resources."""


class OpenAICompatibleClient:
    """Chat completions + embeddings over the OpenAI REST API (and compatible servers)."""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        embedding_model: str,
        timeout: float = 60.0,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ):
        self.model = model
        self.embedding_model = embedding_model
        self._api_key = api_key
        self._is_gemini = httpx.URL(base_url).host == "generativelanguage.googleapis.com"
        self._gemini_client = (
            httpx.AsyncClient(timeout=timeout, transport=transport) if self._is_gemini else None
        )
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
            transport=transport,
        )

    async def _post(self, path: str, payload: dict) -> dict:
        try:
            response = await self._client.post(path, json=payload)
        except httpx.HTTPError as e:
            logger.exception("LLM request to %s failed", path)
            raise LLMError(f"LLM provider unreachable: {type(e).__name__}") from e
        if response.status_code >= 400:
            # The body may echo the prompt, so only the status is logged/raised.
            logger.error("LLM provider returned HTTP %s for %s", response.status_code, path)
            raise LLMError(f"LLM provider returned HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError as e:
            raise LLMError("LLM provider returned invalid JSON") from e

    async def complete_json(self, system: str, user: str) -> str:
        data = await self._post("/chat/completions", {
            "model": self.model,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        })
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError("Unexpected chat completion response") from e

    async def embed(self, texts: List[str], task_type: Optional[str] = None) -> List[List[float]]:
        if not texts:
            return []

        if self._is_gemini:
            model = quote(self.embedding_model.removeprefix("models/"), safe="-")
            requests = [
                {
                    "model": f"models/{self.embedding_model.removeprefix('models/')}",
                    "content": {"parts": [{"text": text}]},
                    "taskType": task_type or "RETRIEVAL_QUERY",
                }
                for text in texts
            ]
            try:
                response = await self._gemini_client.post(
                    f"{GEMINI_API_BASE_URL}/models/{model}:batchEmbedContents",
                    json={"requests": requests},
                    headers={"x-goog-api-key": self._api_key},
                )
            except httpx.HTTPError as e:
                logger.exception("Gemini embedding request failed")
                raise LLMError(f"LLM provider unreachable: {type(e).__name__}") from e
            if response.status_code >= 400:
                logger.error("Gemini embedding endpoint returned HTTP %s", response.status_code)
                raise LLMError(f"LLM provider returned HTTP {response.status_code}")
            try:
                data = response.json()
            except ValueError as e:
                raise LLMError("LLM provider returned invalid JSON") from e
            try:
                vectors = [item["values"] for item in data["embeddings"]]
            except (KeyError, TypeError) as e:
                raise LLMError("Unexpected embeddings response") from e
        else:
            data = await self._post("/embeddings", {"model": self.embedding_model, "input": texts})
            try:
                items = sorted(data["data"], key=lambda item: item["index"])
                vectors = [item["embedding"] for item in items]
            except (KeyError, TypeError) as e:
                raise LLMError("Unexpected embeddings response") from e

        try:
            if any(not isinstance(vector, list) or not vector for vector in vectors):
                raise TypeError("Embedding vectors must be non-empty lists")
        except TypeError as e:
            raise LLMError("Unexpected embeddings response") from e
        if len(vectors) != len(texts):
            raise LLMError("Embeddings count does not match the input")
        return vectors

    async def aclose(self) -> None:
        await self._client.aclose()
        if self._gemini_client is not None:
            await self._gemini_client.aclose()


def get_llm_client() -> LLMClient:
    from app.core.config import settings

    if not settings.LLM_API_KEY:
        raise LLMNotConfigured("LLM_API_KEY is not set")
    if settings.LLM_PROVIDER != "openai":
        raise LLMNotConfigured(f"Unsupported LLM provider: {settings.LLM_PROVIDER}")
    return OpenAICompatibleClient(
        api_key=settings.LLM_API_KEY,
        base_url=settings.LLM_BASE_URL,
        model=settings.LLM_MODEL,
        embedding_model=settings.EMBEDDING_MODEL,
        timeout=settings.LLM_TIMEOUT_SECONDS,
    )


def client_from_env(env: Mapping[str, str] = os.environ) -> Optional[LLMClient]:
    """A client configured from LLM_API_KEY, LLM_MODEL and LLM_BASE_URL, or None without a key.

    For scripts and jobs that run outside the application (no database, no other settings)."""
    if not env.get("LLM_API_KEY"):
        return None
    return OpenAICompatibleClient(
        api_key=env["LLM_API_KEY"],
        base_url=env.get("LLM_BASE_URL") or "https://api.openai.com/v1",
        model=env.get("LLM_MODEL") or "gpt-4o",
        embedding_model=env.get("EMBEDDING_MODEL") or "text-embedding-3-small",
    )
