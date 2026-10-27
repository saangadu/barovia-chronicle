"""Resumable stage pipeline. Each stage checkpoints to the DB (stages_done) and to files in the session dir."""
import json
import queue
import shutil
import threading
import traceback
from dataclasses import dataclass
from pathlib import Path

from sqlmodel import Session, delete, select

from ..config import Settings
from ..db import Correction, GameSession, GlossaryTerm, Player, Segment, SpeakerMap
from . import align, chunk, corrections, diaries, extract, merge

STAGES = ["ingest", "transcribe", "diarize", "align", "extract", "merge", "diaries"]
SEED_GLOSSARY = Path(__file__).parent.parent / "seed" / "glossary_cos.txt"
PROMPT_MAX_CHARS = 600


@dataclass
class Backends:
    to_wav: object
    transcriber: object
    diarizer: object
    llm: object


def speaker_names(db: Session, session_id: int) -> dict[str, str]:
    return {m.label: m.name for m in db.exec(select(SpeakerMap).where(SpeakerMap.session_id == session_id))}


def player_line(db: Session, campaign_id: int) -> str:
    players = db.exec(select(Player).where(Player.campaign_id == campaign_id))
    return ", ".join(f"{p.name} ({p.character})" if p.character else p.name for p in players)


def initial_prompt(db: Session, campaign_id: int) -> str:
    terms = [p.character for p in db.exec(select(Player).where(Player.campaign_id == campaign_id)) if p.character]
    terms += [g.term for g in db.exec(select(GlossaryTerm).where(GlossaryTerm.campaign_id == campaign_id))]
    terms += [t.strip() for t in SEED_GLOSSARY.read_text(encoding="utf-8").splitlines() if t.strip() and not t.startswith("#")]
    text = "Sesión de Dungeons & Dragons, La Maldición de Strahd. Nombres: "
    for t in dict.fromkeys(terms):
        if len(text) + len(t) + 2 > PROMPT_MAX_CHARS:
            break
        text += t + ", "
    return text.rstrip(", ") + "."


def transcript_lines(db: Session, gs: GameSession) -> list[tuple[int, str]]:
    names = speaker_names(db, gs.id)
    segs = db.exec(select(Segment).where(Segment.session_id == gs.id).order_by(Segment.idx))
    return [(s.idx, chunk.format_line(s.idx, s.start, names.get(s.speaker, s.speaker), s.text)) for s in segs]


class Runner:
    def __init__(self, engine, settings: Settings, backends: Backends):
        self.engine, self.settings, self.backends = engine, settings, backends
        self._queue: queue.Queue[int] = queue.Queue()
        self._thread: threading.Thread | None = None

    # ---- worker ----
    def start(self) -> None:
        with Session(self.engine) as db:
            for gs in db.exec(select(GameSession).where(GameSession.status.in_(["queued", "running"]))):
                self._queue.put(gs.id)
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def enqueue(self, session_id: int) -> None:
        with Session(self.engine) as db:
            gs = db.get(GameSession, session_id)
            gs.status, gs.error = "queued", ""
            db.add(gs)
            db.commit()
        if self._thread:
            self._queue.put(session_id)

    def _loop(self) -> None:
        while True:
            self.run(self._queue.get())

    def rerun_from(self, session_id: int, stage: str) -> None:
        with Session(self.engine) as db:
            gs = db.get(GameSession, session_id)
            keep = STAGES[: STAGES.index(stage)]
            gs.stages_done = json.dumps([s for s in gs.done_list() if s in keep])
            db.add(gs)
            db.commit()
        if STAGES.index(stage) <= STAGES.index("extract"):
            shutil.rmtree(self.settings.session_dir(session_id) / "extract", ignore_errors=True)
        self.enqueue(session_id)

    # ---- pipeline ----
    def run(self, session_id: int) -> None:
        with Session(self.engine) as db:
            gs = db.get(GameSession, session_id)
            try:
                for stage in STAGES:
                    if stage in gs.done_list():
                        continue
                    gs.status, gs.stage, gs.progress = "running", stage, 0.0
                    db.add(gs)
                    db.commit()
                    getattr(self, f"_{stage}")(db, gs, self.settings.session_dir(gs.id))
                    gs.mark_done(stage)
                    db.add(gs)
                    db.commit()
                    if stage == "align" and gs.wait_for_speakers and not gs.speakers_confirmed:
                        gs.status = "waiting_speakers"
                        db.add(gs)
                        db.commit()
                        return
                gs.status, gs.stage, gs.progress = "done", "", 1.0
            except Exception as e:  # noqa: BLE001 — surface any stage failure in the UI
                db.rollback()
                gs = db.get(GameSession, session_id)
                gs.status, gs.error = "error", f"{gs.stage}: {e}\n{traceback.format_exc(limit=3)}"
            db.add(gs)
            db.commit()

    def _progress(self, db: Session, gs: GameSession):
        def update(p: float) -> None:
            if p - gs.progress >= 0.01 or p >= 1.0:
                gs.progress = p
                db.add(gs)
                db.commit()
        return update

    def _ingest(self, db, gs, d: Path):
        self.backends.to_wav(Path(gs.audio_path), d / "audio.wav")

    def _transcribe(self, db, gs, d: Path):
        segs = self.backends.transcriber.transcribe(d / "audio.wav", initial_prompt(db, gs.campaign_id),
                                                    self._progress(db, gs))
        (d / "transcribe.json").write_text(json.dumps(segs, ensure_ascii=False), encoding="utf-8")

    def _diarize(self, db, gs, d: Path):
        turns = self.backends.diarizer.diarize(d / "audio.wav", self._progress(db, gs))
        (d / "diarize.json").write_text(json.dumps(turns), encoding="utf-8")

    def _align(self, db, gs, d: Path):
        segs = json.loads((d / "transcribe.json").read_text(encoding="utf-8"))
        turns = json.loads((d / "diarize.json").read_text(encoding="utf-8"))
        rules = list(db.exec(select(Correction).where(Correction.campaign_id == gs.campaign_id)))
        db.exec(delete(Segment).where(Segment.session_id == gs.id))
        for i, s in enumerate(align.assign_speakers(segs, turns)):
            db.add(Segment(session_id=gs.id, idx=i, start=s["start"], end=s["end"], speaker=s["speaker"],
                           text=corrections.apply_all(s["text"], rules)))

    def _extract(self, db, gs, d: Path):
        out = d / "extract"
        out.mkdir(exist_ok=True)
        chunks = chunk.make_chunks(transcript_lines(db, gs), self.settings.chunk_chars)
        players = player_line(db, gs.campaign_id)
        for c in chunks:
            f = out / f"chunk_{c.index:03d}.json"
            if not f.exists():  # resume: finished chunks are skipped
                result = self.backends.llm.generate_json(extract.build_prompt(c.text, "DM", players),
                                                         extract.ChunkExtract)
                f.write_text(result.model_dump_json(), encoding="utf-8")
            self._progress(db, gs)((c.index + 1) / len(chunks))

    def _merge(self, db, gs, d: Path):
        files = sorted((d / "extract").glob("chunk_*.json"))
        extracts = [extract.ChunkExtract.model_validate_json(f.read_text(encoding="utf-8")) for f in files]
        merge.merge_session(db, gs, extracts, self.backends.llm)

    def _diaries(self, db, gs, d: Path):
        diaries.write_diaries(db, gs, self.backends.llm)


def real_backends(s: Settings) -> Backends:
    from ..llm import OllamaLLM
    from .audio import PyannoteDiarizer, WhisperTranscriber, to_wav

    return Backends(
        to_wav=to_wav,
        transcriber=WhisperTranscriber(s.whisper_model, s.whisper_compute, s.language),
        diarizer=PyannoteDiarizer(s.hf_token, s.min_speakers, s.max_speakers),
        llm=OllamaLLM(s.ollama_url, s.ollama_model, s.num_ctx),
    )
