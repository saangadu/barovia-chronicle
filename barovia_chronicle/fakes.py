"""Model-free backends for tests and demo mode (BC_BACKEND=fake). Ignore the audio; return demo fixtures."""
import json
from pathlib import Path

from .pipeline.extract import ChunkExtract
from .pipeline.runner import Backends

DEMO = Path(__file__).parent / "demo"


def demo_lines() -> list[dict]:
    return json.loads((DEMO / "transcript.json").read_text(encoding="utf-8"))


def fake_to_wav(src: Path, dst: Path) -> None:
    dst.write_bytes(Path(src).read_bytes())


class FakeTranscriber:
    def transcribe(self, wav, initial_prompt, progress) -> list[dict]:
        out = []
        for line in demo_lines():
            words = line["text"].split()
            step = (line["end"] - line["start"]) / len(words)
            out.append({
                "start": line["start"], "end": line["end"], "text": " " + line["text"],
                "words": [{"start": line["start"] + i * step, "end": line["start"] + (i + 1) * step, "word": " " + w}
                          for i, w in enumerate(words)],
            })
        progress(1.0)
        return out


class FakeDiarizer:
    def diarize(self, wav, progress) -> list[dict]:
        progress(1.0)
        return [{"start": l["start"], "end": l["end"], "speaker": l["speaker"]} for l in demo_lines()]


class FakeLLM:
    def __init__(self):
        self.prompts: list[str] = []

    def generate_json(self, prompt, schema):
        self.prompts.append(prompt)
        return ChunkExtract.model_validate_json((DEMO / "extract.json").read_text(encoding="utf-8"))

    def generate_text(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return ("# La casa al final del camino\n\nLa niebla los condujo hasta una casa de piedra, donde dos niños "
                "pedían ayuda. Nadie imaginaba que aquellas pequeñas voces llevaban mucho tiempo muertas.")


def fake_backends() -> Backends:
    return Backends(to_wav=fake_to_wav, transcriber=FakeTranscriber(), diarizer=FakeDiarizer(), llm=FakeLLM())
