"""Reduce per-chunk extracts into session notes, campaign entities and relations."""
import difflib
import json
import unicodedata

from sqlmodel import Session, delete, select

from ..db import ENTITY_TYPES, Entity, GameSession, Mention, Note, Relation
from .extract import ChunkExtract, ExtractedEntity

_ARTICLES = {"el", "la", "los", "las", "un", "una", "the", "a", "an"}

SUMMARY_PROMPT = """Eres el cronista de una campaña de Dungeons & Dragons (La Maldición de Strahd).
Estos son los resúmenes, en orden, de los fragmentos de la sesión {number}:

{parts}

Escribe un único resumen de la sesión en español, de 1 a 3 párrafos, en orden cronológico,
sin repetir información y sin inventar nada que no esté arriba."""


def normalize(name: str) -> str:
    s = unicodedata.normalize("NFKD", name.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = "".join(c if c.isalnum() else " " for c in s)
    tokens = s.split()
    while len(tokens) > 1 and tokens[0] in _ARTICLES:
        tokens = tokens[1:]
    return " ".join(tokens)


def matches(name: str, entity: Entity) -> bool:
    n = normalize(name)
    if not n:
        return False
    for candidate in [entity.name, *entity.alias_list()]:
        c = normalize(candidate)
        if n == c or difflib.SequenceMatcher(None, n, c).ratio() >= 0.9:
            return True
        short, long_ = sorted([n.split(), c.split()], key=len)
        if short and len(short) < len(long_) and all(len(t) >= 4 for t in short) and set(short) <= set(long_):
            return True
    return False


def resolve_entity(db: Session, entities: list[Entity], ext: ExtractedEntity, campaign_id: int, session_id: int) -> Entity:
    for e in entities:
        if matches(ext.name, e):
            if normalize(ext.name) != normalize(e.name) and ext.name not in e.alias_list():
                e.aliases = json.dumps([*e.alias_list(), ext.name], ensure_ascii=False)
            if not e.description and ext.description:
                e.description = ext.description
            db.add(e)
            return e
    etype = ext.type if ext.type in ENTITY_TYPES else "lore"
    e = Entity(campaign_id=campaign_id, type=etype, name=ext.name.strip(), description=ext.description,
               first_session_id=session_id)
    db.add(e)
    db.flush()
    entities.append(e)
    return e


def _dedupe(texts: list[tuple[str, list[int]]]) -> list[tuple[str, list[int]]]:
    seen, out = set(), []
    for text, lines in texts:
        key = normalize(text)
        if key and key not in seen:
            seen.add(key)
            out.append((text.strip(), lines))
    return out


def merge_session(db: Session, gs: GameSession, extracts: list[ChunkExtract], llm) -> None:
    for model in (Note, Mention, Relation):
        db.exec(delete(model).where(model.session_id == gs.id))

    def add_note(kind: str, text: str, lines: list[int] | None = None):
        db.add(Note(session_id=gs.id, kind=kind, text=text, lines=json.dumps(sorted(set(lines or [])))))

    summaries = [x.summary for x in extracts if x.summary.strip()]
    if len(summaries) > 1:
        parts = "\n\n".join(f"{i + 1}. {s}" for i, s in enumerate(summaries))
        add_note("summary", llm.generate_text(SUMMARY_PROMPT.format(number=gs.number, parts=parts)))
    elif summaries:
        add_note("summary", summaries[0])

    for kind, attr in [("moment", "moments"), ("decision", "decisions"), ("question", "questions"),
                       ("reminder", "reminders"), ("next_step", "next_steps")]:
        for text, lines in _dedupe([(i.text, i.lines) for x in extracts for i in getattr(x, attr)]):
            add_note(kind, text, lines)

    for text, lines in _dedupe([(f"{q.speaker}: «{q.text}»", q.lines) for x in extracts for q in x.quotes]):
        add_note("quote", text, lines)

    quests: dict[str, object] = {}
    for x in extracts:
        for q in x.quests:
            quests[normalize(q.name)] = q  # later chunks win (latest status)
    for q in quests.values():
        add_note("quest", f"{q.name} — {q.status}" + (f": {q.detail}" if q.detail else ""))

    for text, _ in _dedupe([(f"{l.item}" + (f" ({l.holder})" if l.holder else "") + (f": {l.detail}" if l.detail else ""), [])
                            for x in extracts for l in x.loot]):
        add_note("loot", text)

    entities = list(db.exec(select(Entity).where(Entity.campaign_id == gs.campaign_id)))
    mentioned: set[int] = set()
    for x in extracts:
        for ext in x.entities:
            if ext.name.strip():
                mentioned.add(resolve_entity(db, entities, ext, gs.campaign_id, gs.id).id)
    for eid in mentioned:
        db.add(Mention(entity_id=eid, session_id=gs.id))

    def find(name: str) -> Entity | None:
        return next((e for e in entities if matches(name, e)), None)

    existing = {(r.src_id, r.dst_id, normalize(r.label))
                for r in db.exec(select(Relation).where(Relation.campaign_id == gs.campaign_id))}
    for x in extracts:
        for rel in x.relations:
            src, dst = find(rel.source), find(rel.target)
            if not src or not dst or src.id == dst.id:
                continue
            key = (src.id, dst.id, normalize(rel.label))
            if key not in existing:
                existing.add(key)
                db.add(Relation(campaign_id=gs.campaign_id, src_id=src.id, dst_id=dst.id,
                                label=rel.label.strip(), session_id=gs.id))
    db.commit()
