"""SQLite schema (SQLModel)."""
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlmodel import Field, Session, SQLModel, create_engine

ENTITY_TYPES = ["character", "location", "item", "faction", "event", "lore"]
NOTE_KINDS = ["summary", "moment", "decision", "question", "reminder", "next_step", "quote", "quest", "loot"]
DEFAULT_VOICE = (
    "Un cronista anÃ³nimo de Barovia que escribe en un diario encuadernado en cuero, "
    "en tono gÃ³tico y sombrÃ­o, en tercera persona, sin revelar nada que los personajes no sepan."
)


class Campaign(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    diary_voice: str = DEFAULT_VOICE


class Player(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    campaign_id: int = Field(foreign_key="campaign.id", index=True)
    name: str
    character: str = ""


class GlossaryTerm(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    campaign_id: int = Field(foreign_key="campaign.id", index=True)
    term: str


class Correction(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    campaign_id: int = Field(foreign_key="campaign.id", index=True)
    find: str
    replace: str
    case_sensitive: bool = False


class GameSession(SQLModel, table=True):
    __tablename__ = "game_session"
    id: Optional[int] = Field(default=None, primary_key=True)
    campaign_id: int = Field(foreign_key="campaign.id", index=True)
    number: int
    title: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    audio_path: str = ""
    dm_private_notes: str = ""
    wait_for_speakers: bool = True
    speakers_confirmed: bool = False
    # queued | running | waiting_speakers | done | error
    status: str = "queued"
    stage: str = ""
    progress: float = 0.0
    stages_done: str = "[]"
    error: str = ""

    def done_list(self) -> list[str]:
        return json.loads(self.stages_done)

    def mark_done(self, stage: str) -> None:
        done = self.done_list()
        if stage not in done:
            done.append(stage)
        self.stages_done = json.dumps(done)


class Segment(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    session_id: int = Field(foreign_key="game_session.id", index=True)
    idx: int
    start: float
    end: float
    speaker: str
    text: str


class SpeakerMap(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    session_id: int = Field(foreign_key="game_session.id", index=True)
    label: str
    name: str


class Note(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    session_id: int = Field(foreign_key="game_session.id", index=True)
    kind: str
    text: str
    lines: str = "[]"  # segment idx list (evidence)

    def line_list(self) -> list[int]:
        return json.loads(self.lines)


class Entity(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    campaign_id: int = Field(foreign_key="campaign.id", index=True)
    type: str
    name: str
    aliases: str = "[]"
    description: str = ""
    first_session_id: Optional[int] = None

    def alias_list(self) -> list[str]:
        return json.loads(self.aliases)


class Mention(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    entity_id: int = Field(foreign_key="entity.id", index=True)
    session_id: int = Field(foreign_key="game_session.id", index=True)


class Relation(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    campaign_id: int = Field(foreign_key="campaign.id", index=True)
    src_id: int = Field(foreign_key="entity.id")
    dst_id: int = Field(foreign_key="entity.id")
    label: str
    session_id: int = Field(foreign_key="game_session.id", index=True)


class Diary(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    session_id: int = Field(foreign_key="game_session.id", index=True)
    kind: str  # dm | player
    text: str
    status: str = "draft"  # draft | approved


def make_engine(db_path: Path):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    return engine


def get_or_404(db: Session, model, obj_id: int):
    from fastapi import HTTPException

    obj = db.get(model, obj_id)
    if obj is None:
        raise HTTPException(404, f"{model.__name__} {obj_id} not found")
    return obj
