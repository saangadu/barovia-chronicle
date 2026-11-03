# Setup on the other PC — step by step

Readable before cloning at https://github.com/saangadu/barovia-chronicle/blob/main/SETUP_OTHER_PC.md

## 0. Before you start
- Copy `Death House.mp3` (3 h, ~164 MB) to this PC by USB or Google Drive. Audio is **not** in the repo on purpose.
- Have your Hugging Face token ready (see step 5).

## 1. Install tools (PowerShell)
```powershell
winget install Python.Python.3.11 Git.Git Gyan.FFmpeg Ollama.Ollama GitHub.cli
```
Close and reopen PowerShell afterwards.

## 2. Download the AI model (~5 GB)
```powershell
ollama pull qwen3:8b
```
With only 8 GB RAM use `ollama pull gemma3:4b` and later `$env:BC_OLLAMA_MODEL = "gemma3:4b"`.

## 3. Get the code
```powershell
gh auth login
```
```powershell
gh repo clone saangadu/barovia-chronicle; cd barovia-chronicle; py -3.11 -m venv .venv; .venv\Scripts\activate; pip install -e ".[ml,dev]"
```

## 4. Check the install (expect `29 passed`)
```powershell
pytest -q
```

## 5. Hugging Face token (one-time, free)
1. Account: https://huggingface.co/join
2. Accept terms on both pages ("Agree and access repository"):
   - https://huggingface.co/pyannote/speaker-diarization-3.1
   - https://huggingface.co/pyannote/segmentation-3.0
3. https://huggingface.co/settings/tokens → Create new token → **Read** → copy.
4. In PowerShell (every new terminal, or use `setx HF_TOKEN ...` once to make it permanent):
```powershell
$env:HF_TOKEN = "hf_..."
```

## 6. Benchmark with the first 10 minutes of Death House
```powershell
python scripts\benchmark.py "C:\path\to\Death House.mp3" --minutes 10 --session-hours 3
```
First run also downloads Whisper + pyannote models (~2 GB). Save the output — it says how long the full session will take.
If too slow: `$env:BC_WHISPER_MODEL = "medium"` and run again.

## 7. Process the full session (overnight)
```powershell
python -m barovia_chronicle
```
Open http://127.0.0.1:8000 →
1. Create campaign "La Maldición de Strahd", add the 6 players + character names.
2. Upload `Death House.mp3` as session 1 (optional: private DM notes).
3. Leave the PC on (disable sleep). If it restarts, start the app again — it resumes.
4. When it pauses: **Hablantes** → listen to clips → type names (`DM` for you) → continue.
5. Review Notas, Diarios (approve player diary → export), Mapa del lore.

## Updating the code later
```powershell
git pull; pip install -e ".[ml,dev]"
```

## If something fails
Copy the full error and paste it to Claude (see CLAUDE.md in this repo for project context).
