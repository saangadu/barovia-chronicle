from barovia_chronicle.db import Entity
from barovia_chronicle.pipeline import align, chunk, corrections
from barovia_chronicle.pipeline.merge import matches, normalize


# ---- align ----
def test_speaker_at_uses_max_overlap():
    turns = [{"start": 0, "end": 5, "speaker": "A"}, {"start": 5, "end": 10, "speaker": "B"}]
    assert align.speaker_at(4, 9, turns) == "B"
    assert align.speaker_at(0, 3, turns) == "A"


def test_speaker_at_without_overlap_picks_nearest():
    turns = [{"start": 0, "end": 2, "speaker": "A"}, {"start": 20, "end": 25, "speaker": "B"}]
    assert align.speaker_at(18, 19, turns) == "B"
    assert align.speaker_at(1, 1, []) == "SPEAKER_00"


def test_segment_split_by_words_on_speaker_change():
    seg = {"start": 0, "end": 4, "text": " hola qué tal bien", "words": [
        {"start": 0, "end": 1, "word": " hola"}, {"start": 1, "end": 2, "word": " qué"},
        {"start": 2, "end": 3, "word": " tal"}, {"start": 3, "end": 4, "word": " bien"}]}
    turns = [{"start": 0, "end": 2, "speaker": "A"}, {"start": 2, "end": 4, "speaker": "B"}]
    out = align.assign_speakers([seg], turns)
    assert [(o["speaker"], o["text"]) for o in out] == [("A", "hola qué"), ("B", "tal bien")]


def test_consecutive_same_speaker_merged_but_not_across_long_gap():
    segs = [{"start": 0, "end": 1, "text": "uno"}, {"start": 1.5, "end": 2, "text": "dos"},
            {"start": 10, "end": 11, "text": "tres"}]
    out = align.assign_speakers(segs, [{"start": 0, "end": 11, "speaker": "A"}])
    assert [o["text"] for o in out] == ["uno dos", "tres"]


# ---- corrections ----
def test_corrections_whole_word_and_case():
    text = "Estrad llegó. estrad es Estradivarius."
    assert corrections.count(text, "Estrad") == 2
    assert corrections.apply(text, "Estrad", "Strahd") == "Strahd llegó. Strahd es Estradivarius."
    assert corrections.count(text, "Estrad", case_sensitive=True) == 1


# ---- chunk ----
def test_chunks_cover_all_lines_with_overlap_and_size_limit():
    lines = [(i, f"#{i} [0:00:00] DM: " + "x" * 50) for i in range(100)]
    chunks = chunk.make_chunks(lines, max_chars=700, overlap=2)
    assert chunks[0].first_idx == 0 and chunks[-1].last_idx == 99
    assert all(len(c.text) <= 700 for c in chunks)
    for a, b in zip(chunks, chunks[1:]):
        assert b.first_idx == a.last_idx - 1  # 2 shared lines


def test_single_oversized_line_still_chunked():
    chunks = chunk.make_chunks([(0, "x" * 5000), (1, "y")], max_chars=100)
    assert [c.first_idx for c in chunks] == [0, 1]


def test_fmt_time():
    assert chunk.fmt_time(3725.9) == "1:02:05"


# ---- entity matching ----
def test_normalize_strips_accents_and_articles():
    assert normalize("La Abadía de Santa Markovia") == "abadia de santa markovia"


def test_matches_alias_subset_and_fuzzy():
    strahd = Entity(campaign_id=1, type="character", name="Strahd von Zarovich", aliases='["El Conde"]')
    assert matches("Strahd", strahd)
    assert matches("el conde", strahd)
    assert matches("Strahd von Zarovitch", strahd)
    assert not matches("Ireena", strahd)
    assert not matches("von", Entity(campaign_id=1, type="character", name="Strahd von Zarovich"))
