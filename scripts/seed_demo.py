"""Fill a demo database with a processed fake session (no models needed).

Usage:  set BC_DATA_DIR=data-demo  then  python scripts/seed_demo.py  and  set BC_BACKEND=fake & python -m barovia_chronicle
"""
from sqlmodel import Session

from barovia_chronicle.config import Settings
from barovia_chronicle.db import Campaign, Entity, GameSession, Player, SpeakerMap, make_engine
from barovia_chronicle.fakes import fake_backends
from barovia_chronicle.pipeline.runner import Runner

PLAYERS = [("Ana", "Lyra"), ("Beto", "Bram"), ("Caro", "Mira"), ("Dani", "Dorian"), ("Eva", "Kaelen"), ("Rick", "Rick")]
MAPPING = {"SPEAKER_00": "DM", "SPEAKER_01": "Ana", "SPEAKER_02": "Beto", "SPEAKER_03": "Caro",
           "SPEAKER_04": "Dani", "SPEAKER_05": "Eva", "SPEAKER_06": "Rick"}

settings = Settings(backend="fake")
engine = make_engine(settings.db_path)
with Session(engine) as db:
    c = Campaign(name="La Maldición de Strahd (demo)")
    db.add(c)
    db.commit()
    for name, character in PLAYERS:
        db.add(Player(campaign_id=c.id, name=name, character=character))
        db.add(Entity(campaign_id=c.id, type="character", name=character, description=f"Personaje jugador de {name}"))
    gs = GameSession(campaign_id=c.id, number=1, title="Casa de la Muerte (demo)", speakers_confirmed=True,
                     dm_private_notes="El culto de los Durst espera en el sótano. Strahd observa a través de sus espías.")
    db.add(gs)
    db.commit()
    audio = settings.session_dir(gs.id) / "source.wav"
    audio.write_bytes(b"")
    gs.audio_path = str(audio)
    db.add(gs)
    for label, name in MAPPING.items():
        db.add(SpeakerMap(session_id=gs.id, label=label, name=name))
    db.commit()
    sid = gs.id

Runner(engine, settings, fake_backends()).run(sid)
print(f"Demo ready: data in {settings.data_dir}, session {sid}")
