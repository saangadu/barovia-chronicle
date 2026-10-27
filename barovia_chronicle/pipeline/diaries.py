"""DM diary (deterministic, includes secrets) and player diary (LLM, transcript-derived notes only)."""
from sqlmodel import Session, select

from ..db import Campaign, Diary, GameSession, Note

DM_SECTIONS = [
    ("summary", "Resumen"),
    ("moment", "Momentos clave"),
    ("decision", "Decisiones"),
    ("quest", "Misiones"),
    ("loot", "Botín"),
    ("question", "Preguntas abiertas"),
    ("reminder", "Recordatorios para la próxima sesión"),
    ("next_step", "Próximos pasos del grupo"),
    ("quote", "Quién dijo qué"),
]

# Kinds the players may see. Reminders often hold DM mechanics, so they stay out.
PLAYER_KINDS = ["summary", "moment", "decision", "quest", "loot", "question", "next_step", "quote"]

PLAYER_PROMPT = """Escribe en español la entrada del diario de viaje de la sesión {number} de una campaña de
Dungeons & Dragons ambientada en Barovia (La Maldición de Strahd).
Voz del narrador: {voice}
Usa SOLO los hechos de abajo. No inventes sucesos, nombres ni secretos. Integra 1-3 citas textuales si encajan.
Extensión: 3 a 6 párrafos. Empieza con un título.

HECHOS DE LA SESIÓN:
{facts}
"""


def build_dm_diary(gs: GameSession, notes: list[Note]) -> str:
    out = [f"# Sesión {gs.number}" + (f" — {gs.title}" if gs.title else ""), ""]
    for kind, title in DM_SECTIONS:
        items = [n for n in notes if n.kind == kind]
        if not items:
            continue
        out.append(f"## {title}")
        if kind == "summary":
            out.extend(n.text for n in items)
        else:
            out.extend(f"- {n.text}" for n in items)
        out.append("")
    if gs.dm_private_notes.strip():
        out += ["## Notas privadas del DM", gs.dm_private_notes.strip(), ""]
    return "\n".join(out)


def player_facts(notes: list[Note]) -> str:
    """Facts for the player diary. Built from notes only — never from GameSession.dm_private_notes."""
    return "\n".join(f"[{n.kind}] {n.text}" for n in notes if n.kind in PLAYER_KINDS)


def write_diaries(db: Session, gs: GameSession, llm) -> None:
    notes = list(db.exec(select(Note).where(Note.session_id == gs.id)))
    campaign = db.get(Campaign, gs.campaign_id)
    texts = {
        "dm": lambda: build_dm_diary(gs, notes),
        "player": lambda: llm.generate_text(
            PLAYER_PROMPT.format(number=gs.number, voice=campaign.diary_voice, facts=player_facts(notes))),
    }
    for kind, make in texts.items():
        diary = db.exec(select(Diary).where(Diary.session_id == gs.id, Diary.kind == kind)).first()
        if diary and diary.status == "approved":
            continue
        diary = diary or Diary(session_id=gs.id, kind=kind, text="")
        diary.text = make()
        db.add(diary)
    db.commit()
