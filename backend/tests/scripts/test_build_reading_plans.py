import json

from scripts.build_reading_plans import MOTIFS, analyse


def test_does_not_cross_a_reading_stop_or_match_inside_a_compound():
    paragraph = (
        "They took a look. "
        "The second-story housekeeper nevermore thought about the doorknob. "
        "The door stood open on the landing while they waited for the bell. "
        "They took a look again. "
    )
    bank = {"story": "?", "door": "?", "never": "?"}
    text = paragraph * 160
    total, stops = analyse(text, bank)
    assert total == len(text.split())
    assert len(stops) == 5
    assert stops[0][2:] == ["door", 160]
    start = 0
    for end, passage, key, _frequency in stops:
        assert key != "story"
        assert passage.strip("…") in " ".join(text.split()[start:end])
        start = end
    assert start == total


def test_short_verse_uses_one_excerpt_with_a_general_question():
    text = "The gulls soar above the changing tide " * 10
    count, stops = analyse(text, json.loads(MOTIFS.read_text()))
    assert len(stops) == 1
    end, passage, key, frequency = stops[0]
    assert count == end == 70
    assert passage.startswith("…") and passage.endswith("…")
    assert key == "notice" and frequency == 0
