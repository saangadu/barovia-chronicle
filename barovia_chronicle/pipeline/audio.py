"""Real audio backends: ffmpeg, faster-whisper, pyannote. Heavy imports are lazy."""
import subprocess
from pathlib import Path
from typing import Callable

ProgressFn = Callable[[float], None]


def to_wav(src: Path, dst: Path) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-ac", "1", "-ar", "16000", str(dst)],
                   check=True)


class WhisperTranscriber:
    def __init__(self, model: str, compute_type: str, language: str):
        self.model_name, self.compute_type, self.language = model, compute_type, language
        self._model = None

    def transcribe(self, wav: Path, initial_prompt: str, progress: ProgressFn) -> list[dict]:
        from faster_whisper import WhisperModel

        if self._model is None:
            self._model = WhisperModel(self.model_name, device="cpu", compute_type=self.compute_type)
        segments, info = self._model.transcribe(
            str(wav), language=self.language, initial_prompt=initial_prompt or None,
            vad_filter=True, word_timestamps=True, condition_on_previous_text=False,
        )
        out = []
        for s in segments:
            out.append({
                "start": s.start, "end": s.end, "text": s.text,
                "words": [{"start": w.start, "end": w.end, "word": w.word} for w in (s.words or [])],
            })
            progress(min(s.end / info.duration, 1.0) if info.duration else 0.0)
        return out


class PyannoteDiarizer:
    def __init__(self, hf_token: str, min_speakers: int, max_speakers: int):
        self.hf_token, self.min_speakers, self.max_speakers = hf_token, min_speakers, max_speakers
        self._pipeline = None

    def diarize(self, wav: Path, progress: ProgressFn) -> list[dict]:
        import soundfile as sf
        import torch
        from pyannote.audio import Pipeline

        if self._pipeline is None:
            self._pipeline = Pipeline.from_pretrained("pyannote/speaker-diarization-3.1",
                                                      use_auth_token=self.hf_token or None)
        data, sr = sf.read(str(wav), dtype="float32", always_2d=True)
        audio = {"waveform": torch.from_numpy(data.T), "sample_rate": sr}
        result = self._pipeline(audio, min_speakers=self.min_speakers, max_speakers=self.max_speakers)
        progress(1.0)
        return [{"start": t.start, "end": t.end, "speaker": spk}
                for t, _, spk in result.itertracks(yield_label=True)]
