"""Measure real stage speed on this machine and extrapolate to a full session.

Usage: python scripts/benchmark.py path/to/audio.mp3 [--minutes 10] [--session-hours 5]
Reads the same BC_* environment variables as the app (model names, HF_TOKEN, Ollama URL).
"""
import argparse
import subprocess
import tempfile
import time
from pathlib import Path

from barovia_chronicle.config import Settings
from barovia_chronicle.llm import OllamaLLM
from barovia_chronicle.pipeline import align, chunk, extract
from barovia_chronicle.pipeline.audio import PyannoteDiarizer, WhisperTranscriber


def timed(label, fn):
    t0 = time.perf_counter()
    result = fn()
    dt = time.perf_counter() - t0
    print(f"{label:<12} {dt:8.1f} s")
    return result, dt


def main():
    p = argparse.ArgumentParser()
    p.add_argument("audio")
    p.add_argument("--minutes", type=float, default=10)
    p.add_argument("--session-hours", type=float, default=5)
    a = p.parse_args()
    s = Settings()
    noop = lambda _: None  # noqa: E731

    wav = Path(tempfile.mkdtemp()) / "clip.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", a.audio, "-t", str(a.minutes * 60),
                    "-ac", "1", "-ar", "16000", str(wav)], check=True)
    print(f"Clip: {a.minutes} min | whisper={s.whisper_model}/{s.whisper_compute} | llm={s.ollama_model}\n")

    segs, t_tr = timed("transcribe", lambda: WhisperTranscriber(s.whisper_model, s.whisper_compute, s.language)
                       .transcribe(wav, "Sesión de Dungeons & Dragons, La Maldición de Strahd.", noop))
    turns, t_di = timed("diarize", lambda: PyannoteDiarizer(s.hf_token, s.min_speakers, s.max_speakers)
                        .diarize(wav, noop))
    lines = [(i, chunk.format_line(i, x["start"], x["speaker"], x["text"]))
             for i, x in enumerate(align.assign_speakers(segs, turns))]
    chunks = chunk.make_chunks(lines, s.chunk_chars)
    llm = OllamaLLM(s.ollama_url, s.ollama_model, s.num_ctx)
    first, t_llm = timed("llm chunk", lambda: llm.generate_json(extract.build_prompt(chunks[0].text, "SPEAKER_00", ""),
                                                                extract.ChunkExtract))

    factor = a.session_hours * 60 / a.minutes
    chars_per_min = sum(len(t) for _, t in lines) / a.minutes
    est_chunks = max(1, round(chars_per_min * a.session_hours * 60 / s.chunk_chars))
    total = (t_tr + t_di) * factor + t_llm * est_chunks
    print(f"\nSpeakers found: {len({t['speaker'] for t in turns})} | chunks in clip: {len(chunks)}")
    print(f"First chunk: {len(first.entities)} entities, {len(first.moments)} moments")
    print(f"Estimated {a.session_hours} h session: {total / 3600:.1f} h "
          f"(transcribe {t_tr * factor / 3600:.1f} h, diarize {t_di * factor / 3600:.1f} h, "
          f"llm ~{t_llm * est_chunks / 3600:.1f} h for ~{est_chunks} chunks)")


if __name__ == "__main__":
    main()
