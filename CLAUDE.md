# Barovia Chronicle — context for Claude

Local clone of loreify.ai for the user's Curse of Strahd campaign (D&D 2024 rules, Spanish, 6 players + DM, 3–5 h sessions recorded with a Yeti Nano in omni mode).

## Decisions already made (don't re-litigate)
- Fully local/offline AI: faster-whisper (`large-v3-turbo`, int8, CPU) + pyannote 3.1 + Ollama (`qwen3:8b`). Target PC has **no NVIDIA GPU** → processing runs overnight; pipeline must stay resumable per stage/chunk.
- Python FastAPI + SQLite (SQLModel) + Jinja2 server-rendered UI, UI and prompts in Spanish. Cytoscape.js vendored for the lore map.
- Two diaries: DM diary (deterministic, includes `dm_private_notes`) and player diary (LLM, built only from transcript-derived notes — never from private notes; covered by tests). DM approves before sharing.
- Audio never goes into git.

## Status (2026-11-02)
- v1 done: upload → transcribe → diarize → align → (pause for speaker naming) → extract → merge → diaries; transcript edit, campaign find&replace + glossary, notes with evidence links, lore map with edit/merge/delete. 29 tests pass with fake backends.
- Real adapters (`pipeline/audio.py`, `llm.py`) NOT yet run on real hardware. Next: setup on the other PC (see SETUP_OTHER_PC.md), benchmark 10 min of "Death House.mp3", then full 3 h run.
- Pending from user: other PC RAM/CPU, player + character names, player-diary voice preference.

## Backlog (v2+)
Campaign chat with citations, wiki pages per entity, Tarokka tracker, Barovia calendar, fun metrics, cross-session voice matching. Later modules from the overall plan: rules Q&A (NotebookLM/SRD 5.2), scene images on TV, music/SFX.

## Dev
`pytest -q` · demo without models: `BC_DATA_DIR=data-demo`, `python scripts/seed_demo.py`, `BC_BACKEND=fake python -m barovia_chronicle`.
