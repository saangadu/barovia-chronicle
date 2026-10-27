import pytest
from sqlmodel import Session

from barovia_chronicle.config import Settings
from barovia_chronicle.db import Campaign, GameSession, Player, make_engine
from barovia_chronicle.fakes import fake_backends
from barovia_chronicle.pipeline.runner import Runner


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path / "data", backend="fake")


@pytest.fixture
def engine(settings):
    return make_engine(settings.db_path)


@pytest.fixture
def backends():
    return fake_backends()


@pytest.fixture
def runner(engine, settings, backends):
    return Runner(engine, settings, backends)


PLAYERS = [("Ana", "Lyra"), ("Beto", "Bram"), ("Caro", "Mira"), ("Dani", "Dorian"), ("Eva", "Kaelen"), ("Rick", "Rick")]


@pytest.fixture
def session_id(engine, settings, tmp_path):
    """Campaign with 6 players and one uploaded (fake) session, not yet processed."""
    audio = tmp_path / "sesion1.mp3"
    audio.write_bytes(b"fake audio")
    with Session(engine) as db:
        c = Campaign(name="Strahd")
        db.add(c)
        db.commit()
        for name, character in PLAYERS:
            db.add(Player(campaign_id=c.id, name=name, character=character))
        gs = GameSession(campaign_id=c.id, number=1, title="Casa de la Muerte", audio_path=str(audio),
                         dm_private_notes="SECRETO: el culto de Strahd espera en el sótano.")
        db.add(gs)
        db.commit()
        return gs.id
