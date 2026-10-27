"""Settings read from environment variables (prefix BC_)."""
import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str) -> str:
    return os.environ.get(f"BC_{name}", default)


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(_env("DATA_DIR", "data")))
    # "real" uses ffmpeg + faster-whisper + pyannote + Ollama; "fake" uses demo fixtures (no models).
    backend: str = field(default_factory=lambda: _env("BACKEND", "real"))
    whisper_model: str = field(default_factory=lambda: _env("WHISPER_MODEL", "large-v3-turbo"))
    whisper_compute: str = field(default_factory=lambda: _env("WHISPER_COMPUTE", "int8"))
    language: str = field(default_factory=lambda: _env("LANGUAGE", "es"))
    hf_token: str = field(default_factory=lambda: os.environ.get("HF_TOKEN", ""))
    min_speakers: int = field(default_factory=lambda: int(_env("MIN_SPEAKERS", "2")))
    max_speakers: int = field(default_factory=lambda: int(_env("MAX_SPEAKERS", "8")))
    ollama_url: str = field(default_factory=lambda: _env("OLLAMA_URL", "http://localhost:11434"))
    ollama_model: str = field(default_factory=lambda: _env("OLLAMA_MODEL", "qwen3:8b"))
    num_ctx: int = field(default_factory=lambda: int(_env("NUM_CTX", "8192")))
    chunk_chars: int = field(default_factory=lambda: int(_env("CHUNK_CHARS", "16000")))

    @property
    def db_path(self) -> Path:
        return self.data_dir / "chronicle.db"

    def session_dir(self, session_id: int) -> Path:
        d = self.data_dir / "sessions" / str(session_id)
        d.mkdir(parents=True, exist_ok=True)
        return d
