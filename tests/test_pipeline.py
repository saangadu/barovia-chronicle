import pytest
from sqlmodel import Session, select

from barovia_chronicle.db import Diary, Entity, GameSession, Note, Relation, Segment, SpeakerMap
from barovia_chronicle.pipeline.runner import STAGES

SECRET = "SECRETO: el culto de Strahd espera en el sótano."


def _status(engine, sid):
    with Session(engine) as db:
        return db.get(GameSession, sid)


def _confirm_speakers(engine, sid, mapping):
    with Session(engine) as db:
        for label, name in mapping.items():
            db.add(SpeakerMap(session_id=sid, label=label, name=name))
        gs = db.get(GameSession, sid)
        gs.speakers_confirmed = True
        db.add(gs)
        db.commit()


MAPPING = {"SPEAKER_00": "DM", "SPEAKER_01": "Ana", "SPEAKER_02": "Beto", "SPEAKER_03": "Caro",
           "SPEAKER_04": "Dani", "SPEAKER_05": "Eva", "SPEAKER_06": "Rick"}


def test_full_pipeline_pauses_for_speakers_then_completes(runner, engine, backends, session_id):
    runner.run(session_id)
    gs = _status(engine, session_id)
    assert gs.status == "waiting_speakers"
    assert gs.done_list() == STAGES[:4]

    with Session(engine) as db:
        segs = db.exec(select(Segment).where(Segment.session_id == session_id)).all()
        assert len(segs) == 27  # 28 demo lines; two consecutive DM lines merge
        assert len({s.speaker for s in segs}) == 7

    _confirm_speakers(engine, session_id, MAPPING)
    runner.run(session_id)
    gs = _status(engine, session_id)
    assert gs.status == "done", gs.error

    with Session(engine) as db:
        kinds = {n.kind for n in db.exec(select(Note).where(Note.session_id == session_id))}
        assert {"summary", "moment", "decision", "question", "quote", "quest", "loot"} <= kinds
        names = {e.name for e in db.exec(select(Entity))}
        assert {"Rose", "Thorn", "Casa Durst"} <= names
        assert db.exec(select(Relation)).all()
        diaries = {d.kind: d for d in db.exec(select(Diary).where(Diary.session_id == session_id))}
        assert SECRET in diaries["dm"].text
        assert SECRET not in diaries["player"].text

    # Extraction prompt uses mapped names, not diarization labels
    extract_prompt = next(p for p in backends.llm.prompts if "FRAGMENTO" in p)
    assert "Caro:" in extract_prompt and "SPEAKER_03" not in extract_prompt


def test_player_diary_prompt_never_contains_dm_private_notes(runner, engine, backends, session_id):
    _confirm_speakers(engine, session_id, MAPPING)
    runner.run(session_id)
    diary_prompts = [p for p in backends.llm.prompts if "diario de viaje" in p]
    assert diary_prompts
    assert all("SECRETO" not in p and "culto" not in p for p in diary_prompts)


def test_merge_is_idempotent_on_rerun(runner, engine, session_id):
    _confirm_speakers(engine, session_id, MAPPING)
    runner.run(session_id)
    with Session(engine) as db:
        before = (len(db.exec(select(Note)).all()), len(db.exec(select(Entity)).all()),
                  len(db.exec(select(Relation)).all()))
    runner.rerun_from(session_id, "extract")
    runner.run(session_id)
    with Session(engine) as db:
        after = (len(db.exec(select(Note)).all()), len(db.exec(select(Entity)).all()),
                 len(db.exec(select(Relation)).all()))
    assert before == after


def test_approved_player_diary_is_not_overwritten(runner, engine, session_id):
    _confirm_speakers(engine, session_id, MAPPING)
    runner.run(session_id)
    with Session(engine) as db:
        d = db.exec(select(Diary).where(Diary.kind == "player")).one()
        d.text, d.status = "Mi versión editada", "approved"
        db.add(d)
        db.commit()
    runner.rerun_from(session_id, "diaries")
    runner.run(session_id)
    with Session(engine) as db:
        assert db.exec(select(Diary).where(Diary.kind == "player")).one().text == "Mi versión editada"


def test_resume_after_crash_skips_finished_chunks(runner, engine, backends, settings, session_id):
    settings.chunk_chars = 800  # force several chunks
    _confirm_speakers(engine, session_id, MAPPING)
    real = backends.llm.generate_json
    calls = {"n": 0}

    def flaky(prompt, schema):
        calls["n"] += 1
        if calls["n"] == 3:
            raise RuntimeError("Ollama se cayó")
        return real(prompt, schema)

    backends.llm.generate_json = flaky
    runner.run(session_id)
    gs = _status(engine, session_id)
    assert gs.status == "error" and "Ollama se cayó" in gs.error
    assert "extract" not in gs.done_list() and "align" in gs.done_list()
    done_chunks = len(list((settings.session_dir(session_id) / "extract").glob("*.json")))
    assert done_chunks == 2

    runner.run(session_id)
    assert _status(engine, session_id).status == "done"
    total_chunks = len(list((settings.session_dir(session_id) / "extract").glob("*.json")))
    assert calls["n"] == 3 + (total_chunks - 2)  # finished chunks were not re-sent to the LLM


def test_no_wait_for_speakers_runs_straight_through(runner, engine, session_id):
    with Session(engine) as db:
        gs = db.get(GameSession, session_id)
        gs.wait_for_speakers = False
        db.add(gs)
        db.commit()
    runner.run(session_id)
    assert _status(engine, session_id).status == "done"


@pytest.mark.parametrize("stage", ["transcribe", "diarize"])
def test_stage_error_is_reported(runner, engine, backends, session_id, stage):
    target = backends.transcriber if stage == "transcribe" else backends.diarizer

    def boom(*a, **k):
        raise RuntimeError("modelo no encontrado")

    setattr(target, stage, boom)
    runner.run(session_id)
    gs = _status(engine, session_id)
    assert gs.status == "error" and gs.error.startswith(f"{stage}: modelo no encontrado")
