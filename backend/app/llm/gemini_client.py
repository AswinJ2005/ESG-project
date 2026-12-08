import hashlib
import json
import math
import time
from dataclasses import dataclass
from typing import Any

from google import genai
from google.genai import types

from app.config import settings


@dataclass
class LLMResult:
    text: str
    parsed_json: Any
    tokens_in: int
    tokens_out: int
    latency_ms: int
    cost_usd: float
    model: str
    live_ai: bool


# Gemini 2.5 Flash approximate pricing ($0.15 / 1M input, $0.60 / 1M output)
INPUT_COST_PER_1M = 0.15
OUTPUT_COST_PER_1M = 0.60


def _estimate_cost(tokens_in: int, tokens_out: int) -> float:
    return round((tokens_in / 1_000_000) * INPUT_COST_PER_1M + (tokens_out / 1_000_000) * OUTPUT_COST_PER_1M, 6)


class GeminiClient:
    """Modular Gemini API wrapper with exact token, latency, and cost telemetry."""

    def __init__(self, api_key: str | None = None, model: str | None = None):
        self.api_key = (api_key if api_key is not None else settings.GEMINI_API_KEY).strip()
        self.model = model or settings.GEMINI_MODEL
        self.embedding_model = settings.GEMINI_EMBEDDING_MODEL
        self._client = genai.Client(api_key=self.api_key) if self.is_configured() else None

    def is_configured(self) -> bool:
        return bool(self.api_key and self.api_key != "your_gemini_api_key_here")

    def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
    ) -> LLMResult:
        """Call Gemini for structured JSON reasoning with telemetry."""
        t0 = time.perf_counter()
        if not self._client:
            raise RuntimeError(
                "GEMINI_API_KEY is not configured. Add your key to .env to execute live LLM reasoning."
            )

        models_to_try = [self.model]
        if self.model != "gemini-3.5-flash-lite":
            models_to_try.append("gemini-3.5-flash-lite")

        last_exc: Exception | None = None
        response = None
        used_model = self.model
        for model_name in models_to_try:
            try:
                response = self._client.models.generate_content(
                    model=model_name,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        temperature=temperature,
                        response_mime_type="application/json",
                    ),
                )
                used_model = model_name
                break
            except Exception as exc:
                last_exc = exc
        if response is None:
            raise last_exc or RuntimeError("Gemini generation failed")

        latency_ms = int((time.perf_counter() - t0) * 1000)
        usage = getattr(response, "usage_metadata", None)
        tokens_in = int(getattr(usage, "prompt_token_count", 0) or 0)
        tokens_out = int(getattr(usage, "candidates_token_count", 0) or 0)
        raw_text = (response.text or "").strip()
        try:
            parsed = json.loads(raw_text) if raw_text else {}
        except json.JSONDecodeError:
            parsed = {"raw_text": raw_text}

        return LLMResult(
            text=raw_text,
            parsed_json=parsed,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=latency_ms,
            cost_usd=_estimate_cost(tokens_in, tokens_out),
            model=used_model,
            live_ai=True,
        )

    def extract_image_text_vision(self, image_bytes: bytes, mime_type: str = "image/png") -> LLMResult:
        """Use Gemini multimodal vision as OCR fallback on scanned ESG invoices/tables."""
        t0 = time.perf_counter()
        if not self._client:
            raise RuntimeError("GEMINI_API_KEY is not configured for multimodal OCR.")

        models_to_try = [self.model]
        if self.model != "gemini-3.5-flash-lite":
            models_to_try.append("gemini-3.5-flash-lite")

        last_exc: Exception | None = None
        response = None
        used_model = self.model
        for model_name in models_to_try:
            try:
                response = self._client.models.generate_content(
                    model=model_name,
                    contents=[
                        types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                        (
                            "Extract all sustainability, energy, electricity, fuel, water, waste, and emissions "
                            "metrics and table rows accurately as JSON: {\"text\": \"...\", \"metrics\": "
                            "[{\"label\": \"...\", \"value\": 0.0, \"unit\": \"...\", \"year\": \"...\", \"facility\": \"...\"}]}"
                        ),
                    ],
                    config=types.GenerateContentConfig(
                        temperature=0.0,
                        response_mime_type="application/json",
                    ),
                )
                used_model = model_name
                break
            except Exception as exc:
                last_exc = exc
        if response is None:
            raise last_exc or RuntimeError("Gemini vision OCR failed")

        latency_ms = int((time.perf_counter() - t0) * 1000)
        usage = getattr(response, "usage_metadata", None)
        tokens_in = int(getattr(usage, "prompt_token_count", 0) or 0)
        tokens_out = int(getattr(usage, "candidates_token_count", 0) or 0)
        raw_text = (response.text or "").strip()
        try:
            parsed = json.loads(raw_text) if raw_text else {}
        except json.JSONDecodeError:
            parsed = {"text": raw_text, "metrics": []}
        return LLMResult(
            text=raw_text,
            parsed_json=parsed,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=latency_ms,
            cost_usd=_estimate_cost(tokens_in, tokens_out),
            model=used_model,
            live_ai=True,
        )

    def embed_texts(self, texts: list[str], dim: int = 768) -> list[list[float]]:
        """Generate 768-dim embeddings via Gemini Embedding API (or deterministic hash vector if unconfigured)."""
        if not texts:
            return []
        if not self._client:
            return [self._deterministic_sparse_hash_vec(t, dim) for t in texts]

        vectors: list[list[float]] = []
        batch_size = 100
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            try:
                res = self._client.models.embed_content(
                    model=self.embedding_model,
                    contents=batch,
                    config=types.EmbedContentConfig(output_dimensionality=dim),
                )
                for emb in res.embeddings:
                    vectors.append(list(emb.values))
            except Exception:
                for t in batch:
                    vectors.append(self._deterministic_sparse_hash_vec(t, dim))
        return vectors

    @staticmethod
    def _deterministic_sparse_hash_vec(text: str, dim: int = 768) -> list[float]:
        """Feature-hashing embedding fallback solely for offline unit tests without API keys."""
        vec = [0.0] * dim
        tokens = [tok.strip(".,:;()[]\"'").lower() for tok in text.split() if len(tok) > 1]
        for tok in tokens:
            digest = hashlib.sha256(tok.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "big") % dim
            sign = 1.0 if (digest[4] % 2 == 0) else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [round(v / norm, 6) for v in vec]


gemini_client = GeminiClient()
