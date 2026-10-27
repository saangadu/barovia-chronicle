"""Assign diarization speakers to transcript segments (word-level when available)."""

MERGE_GAP = 1.0  # seconds
MERGE_MAX_CHARS = 400


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def speaker_at(t0: float, t1: float, turns: list[dict]) -> str:
    if not turns:
        return "SPEAKER_00"
    best = max(turns, key=lambda t: _overlap(t0, t1, t["start"], t["end"]))
    if _overlap(t0, t1, best["start"], best["end"]) > 0:
        return best["speaker"]
    mid = (t0 + t1) / 2
    return min(turns, key=lambda t: min(abs(mid - t["start"]), abs(mid - t["end"])))["speaker"]


def _split_by_words(seg: dict, turns: list[dict]) -> list[dict]:
    pieces: list[dict] = []
    for w in seg["words"]:
        spk = speaker_at(w["start"], w["end"], turns)
        if pieces and pieces[-1]["speaker"] == spk:
            pieces[-1]["end"] = w["end"]
            pieces[-1]["text"] += w["word"]
        else:
            pieces.append({"start": w["start"], "end": w["end"], "speaker": spk, "text": w["word"]})
    return pieces


def assign_speakers(segments: list[dict], turns: list[dict]) -> list[dict]:
    pieces: list[dict] = []
    for seg in segments:
        if seg.get("words"):
            pieces.extend(_split_by_words(seg, turns))
        else:
            spk = speaker_at(seg["start"], seg["end"], turns)
            pieces.append({"start": seg["start"], "end": seg["end"], "speaker": spk, "text": seg["text"]})

    merged: list[dict] = []
    for p in pieces:
        p = {**p, "text": p["text"].strip()}
        if not p["text"]:
            continue
        last = merged[-1] if merged else None
        if (
            last
            and last["speaker"] == p["speaker"]
            and p["start"] - last["end"] <= MERGE_GAP
            and len(last["text"]) + len(p["text"]) <= MERGE_MAX_CHARS
        ):
            last["end"] = p["end"]
            last["text"] += " " + p["text"]
        else:
            merged.append(p)
    return merged
