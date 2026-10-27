"""Per-chunk extraction: transcript fragment -> structured JSON."""
from pydantic import BaseModel, Field


class Item(BaseModel):
    text: str
    lines: list[int] = Field(default_factory=list)


class Quote(BaseModel):
    speaker: str
    text: str
    lines: list[int] = Field(default_factory=list)


class Quest(BaseModel):
    name: str
    status: str = "activa"  # activa | completada | fallida
    detail: str = ""


class Loot(BaseModel):
    item: str
    holder: str = ""
    detail: str = ""


class ExtractedEntity(BaseModel):
    name: str
    type: str = "lore"  # character | location | item | faction | event | lore
    description: str = ""


class ExtractedRelation(BaseModel):
    source: str
    target: str
    label: str


class ChunkExtract(BaseModel):
    summary: str = ""
    moments: list[Item] = Field(default_factory=list)
    decisions: list[Item] = Field(default_factory=list)
    questions: list[Item] = Field(default_factory=list)
    reminders: list[Item] = Field(default_factory=list)
    next_steps: list[Item] = Field(default_factory=list)
    quotes: list[Quote] = Field(default_factory=list)
    quests: list[Quest] = Field(default_factory=list)
    loot: list[Loot] = Field(default_factory=list)
    entities: list[ExtractedEntity] = Field(default_factory=list)
    relations: list[ExtractedRelation] = Field(default_factory=list)


PROMPT = """Eres el asistente de un Dungeon Master de Dungeons & Dragons (campaña: La Maldición de Strahd).
Abajo hay un fragmento de la transcripción de una sesión en español. Cada línea tiene el formato
"#número [hora] Hablante: texto". El hablante "{dm}" es el Dungeon Master (narra y da voz a los PNJ).
Jugadores y sus personajes: {players}.

Extrae SOLO lo que ocurre en este fragmento, sin inventar nada:
- summary: 2-4 frases sobre lo que pasó en la historia (no la charla fuera del juego).
- moments: momentos clave de la historia. decisions: decisiones importantes del grupo.
- questions: misterios o preguntas sin resolver. reminders: cosas a recordar para la próxima sesión
  (efectos activos, tiradas pendientes, promesas). next_steps: lo que el grupo planea hacer.
- quotes: frases memorables dichas en personaje o muy graciosas, palabra por palabra.
- quests: misiones mencionadas, con su estado (activa, completada, fallida).
- loot: objetos o tesoros obtenidos y quién los tiene.
- entities: personajes (PNJ y personajes jugadores), lugares, objetos, facciones y eventos importantes.
  type debe ser uno de: character, location, item, faction, event, lore.
- relations: relaciones entre entidades (source, target, label corto en español, ej. "hermana de", "vive en").
En "lines" pon los números (#) de las líneas que sirven de evidencia.
Usa los nombres de los personajes, no los de los jugadores, cuando se hable dentro del juego.

FRAGMENTO:
{text}
"""


def build_prompt(text: str, dm: str, players: str) -> str:
    return PROMPT.format(text=text, dm=dm, players=players or "(desconocidos)")
