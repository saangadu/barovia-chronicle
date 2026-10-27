import re

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from barovia_chronicle.app import create_app, md_to_html
from barovia_chronicle.db import Diary, Entity, GameSession, Relation, Segment
from conftest import PLAYERS


@pytest.fixture
def client(settings, backends):
    app = create_app(settings, backends, start_worker=False)
    with TestClient(app) as c:
        c.app_runner = app.state.runner
        yield c


def _setup_session(client) -> tuple[int, int]:
    r = client.post("/campaigns", data={"name": "La Maldición de Strahd"})
    cid = int(re.search(r"/campaigns/(\d+)", str(r.url))[1])
    for name, character in PLAYERS:
        client.post(f"/campaigns/{cid}/players", data={"name": name, "character": character})
    r = client.post(f"/campaigns/{cid}/sessions",
                    data={"number": "1", "title": "Casa de la Muerte", "dm_private_notes": "SECRETO",
                          "wait_for_speakers": "true"},
                    files={"audio": ("s1.mp3", b"fake", "audio/mpeg")})
    sid = int(re.search(r"/sessions/(\d+)", str(r.url))[1])
    return cid, sid


def test_end_to_end_through_the_web(client):
    cid, sid = _setup_session(client)
    assert "En cola" in client.get(f"/sessions/{sid}").text

    client.app_runner.run(sid)
    assert client.get(f"/sessions/{sid}/status").json()["status"] == "waiting_speakers"
    page = client.get(f"/sessions/{sid}/speakers").text
    assert "SPEAKER_06" in page and 'list="names"' in page

    form = {"label:SPEAKER_00": "DM", "label:SPEAKER_03": "Caro"}
    client.post(f"/sessions/{sid}/speakers", data=form)
    client.app_runner.run(sid)
    assert client.get(f"/sessions/{sid}/status").json()["status"] == "done"

    transcript = client.get(f"/sessions/{sid}/transcript").text
    assert "Caro:" in transcript and "DM:" in transcript and "SPEAKER_01:" in transcript
    notes = client.get(f"/sessions/{sid}/notes").text
    assert "Rescatar a Walter" in notes and f"/sessions/{sid}/transcript#seg-" in notes
    diaries = client.get(f"/sessions/{sid}/diaries").text
    assert "Diario del DM" in diaries and "La casa al final del camino" in diaries
    assert client.get(f"/campaigns/{cid}").status_code == 200
    assert client.get(f"/campaigns/{cid}/lore").status_code == 200


def test_lore_json_and_entity_merge(client, engine):
    cid, sid = _setup_session(client)
    client.app_runner.run(sid)
    client.post(f"/sessions/{sid}/speakers", data={})
    client.app_runner.run(sid)

    data = client.get(f"/campaigns/{cid}/lore.json").json()
    labels = {n["data"]["label"] for n in data["nodes"]}
    assert {"Rose", "Thorn", "Lyra"} <= labels  # PCs are seeded as entities
    assert data["edges"]
    rose = next(n["data"] for n in data["nodes"] if n["data"]["label"] == "Rose")
    assert rose["sessions"] == [1]

    with Session(engine) as db:
        thorn = db.exec(select(Entity).where(Entity.name == "Thorn")).one()
        rose_e = db.exec(select(Entity).where(Entity.name == "Rose")).one()
        thorn_id, rose_id = thorn.id, rose_e.id
    client.post(f"/entities/{thorn_id}/merge", data={"into_id": str(rose_id)})
    with Session(engine) as db:
        assert db.get(Entity, thorn_id) is None
        assert "Thorn" in db.get(Entity, rose_id).alias_list()
        assert all(r.src_id != r.dst_id for r in db.exec(select(Relation)))


def test_corrections_preview_and_apply(client, engine):
    cid, sid = _setup_session(client)
    client.app_runner.run(sid)
    r = client.post(f"/campaigns/{cid}/corrections/preview", data={"find": "Thorn", "replace": "Thornboldt"})
    assert "Transcripción" in r.text and "coincidencias" in r.text
    client.post(f"/campaigns/{cid}/corrections/apply",
                data={"find": "Thorn", "replace": "Thornboldt", "save_rule": "true", "add_glossary": "true"})
    with Session(engine) as db:
        texts = " ".join(s.text for s in db.exec(select(Segment)))
        assert "Thornboldt" in texts and not re.search(r"\bThorn\b", texts)
    page = client.get(f"/campaigns/{cid}").text
    assert "Thorn → Thornboldt" in page


def test_diary_approve_and_export(client, engine):
    cid, sid = _setup_session(client)
    with Session(engine) as db:
        gs = db.get(GameSession, sid)
        gs.wait_for_speakers = False
        db.add(gs)
        db.commit()
    client.app_runner.run(sid)
    with Session(engine) as db:
        did = db.exec(select(Diary).where(Diary.kind == "player")).one().id
    client.post(f"/diaries/{did}", data={"text": "# Título\n\n- uno\n\nTexto **fuerte**", "action": "approve"})
    with Session(engine) as db:
        assert db.get(Diary, did).status == "approved"
    md = client.get(f"/diaries/{did}/export.md")
    assert md.headers["content-disposition"].endswith('sesion-1-player.md"')
    html = client.get(f"/diaries/{did}/export.html").text
    assert "<h1>Título</h1>" in html and "<li>uno</li>" in html and "<strong>fuerte</strong>" in html


def test_delete_session(client, engine, settings):
    cid, sid = _setup_session(client)
    client.app_runner.run(sid)
    client.post(f"/sessions/{sid}/delete")
    with Session(engine) as db:
        assert db.get(GameSession, sid) is None
        assert not db.exec(select(Segment)).all()


def test_md_to_html_escapes():
    assert md_to_html("<script>x</script>") == "<p>&lt;script&gt;x&lt;/script&gt;</p>"


def test_missing_session_404(client):
    assert client.get("/sessions/999").status_code == 404
