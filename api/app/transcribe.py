"""Groq Whisper client (OpenAI-compatible /audio/transcriptions, verbose_json segments)."""

from pathlib import Path

import httpx

from app.extract import PermanentError

GROQ_URL = "https://api.groq.com/openai/v1/audio/transcriptions"


class TranscriptionError(Exception):
    """Temporary failure (rate limit, network, server error): the job is retried later."""


class GroqTranscriber:
    def __init__(self, api_key: str, model: str, client: httpx.Client | None = None) -> None:
        self.api_key = api_key
        self.model = model
        self.client = client or httpx.Client(timeout=httpx.Timeout(300, connect=15))

    def __call__(self, audio: Path) -> list[dict]:
        if not self.api_key:
            raise PermanentError("Transcription isn't set up yet (missing Groq API key).")
        with open(audio, "rb") as f:
            try:
                res = self.client.post(
                    GROQ_URL,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    data={
                        "model": self.model,
                        "response_format": "verbose_json",
                        "timestamp_granularities[]": "segment",
                        "temperature": "0",
                    },
                    files={"file": (audio.name, f, "audio/mpeg")},
                )
            except httpx.HTTPError as exc:
                raise TranscriptionError(f"Network error: {exc}") from exc

        if res.status_code == 429 or res.status_code >= 500:
            raise TranscriptionError(f"Groq answered {res.status_code}")
        if res.status_code in (401, 403):
            raise TranscriptionError("Groq rejected the API key")  # fixable by ops: retry later
        if res.status_code >= 400:
            raise PermanentError("The transcription service could not read this recording.")
        return [
            {k: seg.get(k) for k in ("start", "end", "text", "no_speech_prob", "avg_logprob")}
            for seg in res.json().get("segments", [])
        ]
