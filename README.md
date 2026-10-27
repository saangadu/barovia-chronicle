# Barovia Chronicle

Local, offline session chronicler for a Curse of Strahd campaign (inspired by loreify.ai).
Upload a recorded session → transcript with speakers → session notes → DM diary + spoiler-free player diary → interactive lore map.
Everything runs on your laptop: **faster-whisper** (transcription), **pyannote** (who spoke), **Ollama** (notes/diaries).

## Pipeline

| Stage | What | Checkpoint |
|---|---|---|
| ingest | ffmpeg → 16 kHz mono WAV | `data/sessions/<id>/audio.wav` |
| transcribe | faster-whisper (`large-v3-turbo`, int8, Spanish, glossary prompt) | `transcribe.json` |
| diarize | pyannote `speaker-diarization-3.1` | `diarize.json` |
| align | word-level speaker assignment + saved name corrections | DB segments |
| *(pause)* | you name the speakers (listen to sample clips) | |
| extract | Ollama, one JSON per chunk of transcript | `extract/chunk_NNN.json` |
| merge | notes, entities (with alias matching), relations | DB |
| diaries | DM diary (deterministic, includes your private notes) + player diary (LLM, never sees private notes) | DB |

Every stage is resumable: if the laptop restarts or Ollama crashes, start the app again and it continues from the last finished stage (or chunk).

## Setup on the target laptop (Windows, CPU only)

1. **Python 3.11+** and **Git**.
2. **ffmpeg**: `winget install Gyan.FFmpeg` (restart the terminal so it's on PATH).
3. **Ollama**: install from ollama.com, then:
   ```bash
   ollama pull qwen3:8b
   ```
   (8 GB RAM laptop → use `gemma3:4b` and set `BC_OLLAMA_MODEL=gemma3:4b`.)
4. **Hugging Face** (one-time, free): create an account, accept the terms of
   `pyannote/speaker-diarization-3.1` and `pyannote/segmentation-3.0`, create a read token.
   After the first download the models are cached and everything works offline.
5. Install:
   ```bash
   git clone https://github.com/saangadu/barovia-chronicle.git
   cd barovia-chronicle
   python -m venv .venv
   .venv\Scripts\activate
   pip install -e ".[ml,dev]"
   ```
6. Run:
   ```bash
   set HF_TOKEN=hf_xxx
   python -m barovia_chronicle
   ```
   Open http://127.0.0.1:8000

## First use

1. Create the campaign, add the 6 players with their character names (characters become lore entities).
2. Add extra names to the glossary (improves Whisper spelling).
3. Upload the session audio (+ optional private DM notes). Leave it processing overnight.
4. When it pauses, open **Hablantes**, listen to the clips and type who is who (`DM` for you).
5. Review **Notas**, **Diarios** (edit → approve the player diary → export .md/HTML) and the **Mapa del lore** (fix entities: rename, merge duplicates, delete).
6. Misspelled names: campaign page → *Corrección de nombres* → preview → apply (optionally saved as a rule for future sessions). Then reprocess the session from `extract`.

## Benchmark (do this before Death House)

Record 10 minutes of conversation with the Yeti Nano, then:
```bash
python scripts/benchmark.py clip.mp3 --minutes 10 --session-hours 5
```
It prints the time per stage and an estimate for a full session. If too slow: `set BC_WHISPER_MODEL=medium` or a smaller Ollama model.

## Settings (environment variables)

| Variable | Default |
|---|---|
| `BC_DATA_DIR` | `data` |
| `BC_WHISPER_MODEL` / `BC_WHISPER_COMPUTE` | `large-v3-turbo` / `int8` |
| `BC_LANGUAGE` | `es` |
| `BC_MIN_SPEAKERS` / `BC_MAX_SPEAKERS` | `2` / `8` |
| `BC_OLLAMA_URL` / `BC_OLLAMA_MODEL` | `http://localhost:11434` / `qwen3:8b` |
| `BC_NUM_CTX` / `BC_CHUNK_CHARS` | `8192` / `16000` |
| `BC_BACKEND` | `real` (`fake` = demo data, no models) |
| `HF_TOKEN` | — |

## Development

```bash
pytest
```
Demo without any model: `set BC_DATA_DIR=data-demo` → `python scripts/seed_demo.py` → `set BC_BACKEND=fake` → `python -m barovia_chronicle`.
