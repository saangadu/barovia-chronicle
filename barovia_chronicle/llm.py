"""Thin Ollama client. Any object with the same two methods can replace it (e.g. a cloud model)."""
import re
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)


class OllamaLLM:
    def __init__(self, url: str, model: str, num_ctx: int = 8192, timeout: float = 1800):
        self.url = url.rstrip("/")
        self.model = model
        self.num_ctx = num_ctx
        self.timeout = timeout

    def _chat(self, prompt: str, fmt=None, temperature: float = 0.2) -> str:
        body = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "think": False,
            "options": {"temperature": temperature, "num_ctx": self.num_ctx},
        }
        if fmt is not None:
            body["format"] = fmt
        r = httpx.post(f"{self.url}/api/chat", json=body, timeout=self.timeout)
        r.raise_for_status()
        return _THINK.sub("", r.json()["message"]["content"]).strip()

    def generate_text(self, prompt: str) -> str:
        return self._chat(prompt, temperature=0.7)

    def generate_json(self, prompt: str, schema: type[T]) -> T:
        raw = self._chat(prompt, fmt=schema.model_json_schema())
        try:
            return schema.model_validate_json(raw)
        except ValidationError as e:
            retry = f"{prompt}\n\nTu respuesta anterior no era JSON válido ({e.errors()[:3]}). Responde solo con JSON válido."
            return schema.model_validate_json(self._chat(retry, fmt=schema.model_json_schema()))
