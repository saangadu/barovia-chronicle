"""Split a transcript into LLM-sized chunks of numbered lines."""
from dataclasses import dataclass


@dataclass
class Chunk:
    index: int
    first_idx: int
    last_idx: int
    text: str


def fmt_time(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def format_line(idx: int, start: float, speaker: str, text: str) -> str:
    return f"#{idx} [{fmt_time(start)}] {speaker}: {text}"


def make_chunks(lines: list[tuple[int, str]], max_chars: int, overlap: int = 5) -> list[Chunk]:
    """lines = [(segment idx, formatted line)]. Consecutive chunks share `overlap` lines."""
    chunks: list[Chunk] = []
    i = 0
    while i < len(lines):
        size, j = 0, i
        while j < len(lines) and (j == i or size + len(lines[j][1]) + 1 <= max_chars):
            size += len(lines[j][1]) + 1
            j += 1
        part = lines[i:j]
        chunks.append(Chunk(len(chunks), part[0][0], part[-1][0], "\n".join(t for _, t in part)))
        if j >= len(lines):
            break
        i = max(j - overlap, i + 1)
    return chunks
