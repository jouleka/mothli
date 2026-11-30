"""The who's who of plays and dialogues on the free library's book pages (app/play_cast.py): from the
play's own speaker labels, cast list and act and scene headings, with nothing under a scene that
comes from a later one."""
from app.play_cast import cast_list, dialogue_cast, play_cast

FRONT = """THE TEST

ARGUMENT

Long ago the King was poisoned by his brother, who now rules.

Dramatis Personæ
CLAUDIO, King of Ruritania
ROSA, his niece
BRUNO, a servant, afterwards revealed as the true heir
A MESSENGER

ACT I
"""
SCENES = [
    "SCENE I. A hall.\nEnter Claudio and Rosa.\n\nCLAUDIO.\nGood morrow, niece. The day is fair.\nROSA.\n[curtsying] "
    "Good morrow, uncle.\nCLAUDIO.\nWhere is the boy?\nROSA.\nI know not.\n",
    "SCENE II. A garden.\n\nBRUNO.\nI am but a servant here. Yet I dream of crowns.\nROSA.\nYou dream too much.\n"
    "BRUNO.\nPerhaps.\n\nACT II\n",
    "SCENE I. The hall again.\n\nA MESSENGER.\nMy lord, the boy is the true heir!\nCLAUDIO.\nThen he must die.\n"
    "A MESSENGER.\nIt is so.\nROSA.\nNo!\n",
]


def chapters():
    return [{"ordinal": 1, "title": "THE TEST", "text": FRONT}] + [
        {"ordinal": index, "title": text.split("\n")[0], "text": text} for index, text in enumerate(SCENES, start=2)]


def test_the_cast_list_is_read_and_a_giveaway_description_is_not_shown():
    listed = dict(cast_list(FRONT))
    assert listed["CLAUDIO"] == "King of Ruritania"
    sections, units = play_cast(chapters())
    assert units == "scene"
    people = {person["name"]: person for section in sections for person in section["people"]}
    assert people["Claudio"]["role"] == "King of Ruritania"
    assert people["Bruno"]["role"] == ""  # "afterwards revealed as the true heir" gives it away


def test_each_person_is_listed_at_the_scene_they_first_speak_in_with_their_first_words():
    sections, _units = play_cast(chapters())
    listed = {section["label"]: [person["name"] for person in section["people"]] for section in sections}
    assert listed == {"Act I, Scene I": ["Claudio", "Rosa"], "Act I, Scene II": ["Bruno"],
                      "Act II, Scene I": ["A Messenger"]}
    rosa = sections[0]["people"][1]
    assert rosa["line"] == "Good morrow, uncle" and rosa["spoken"]  # the stage direction left out


def test_nothing_under_a_scene_comes_from_a_later_one():
    """The break it catches: the play's argument (who poisoned whom), or a later scene's words (the
    messenger's news), shown under an earlier scene."""
    sections, _units = play_cast(chapters())
    for section in sections:
        for person in section["people"]:
            assert person["from"] == section["chapter"]
            assert "poison" not in person["line"] and "poison" not in person["role"]
    # The messenger's news (Act II) is under Act II, nowhere earlier.
    assert all("heir" not in person["line"] for section in sections[:-1] for person in section["people"])


def test_a_play_with_no_acts_or_scenes_is_one_list_in_order_of_speaking():
    text = ("Oedipus.\n\nMy children, why sit ye here?\n\nPriest.\n\nO Oedipus, our king.\n\nCreon.\n\nI bring news.\n\n"
            "Oedipus.\n\nSpeak.\n\nTiresias.\n\nLet me go back.\n\nCreon.\n\nAs you will.\n\nPriest.\n\nWe wait.\n\n"
            "Tiresias.\n\nAlas.\n\nOedipus.\n\nGo.\n\nPriest.\n\nWe go.\n\nCreon.\n\nFarewell.\n\n"
            "Tiresias.\n\nI am gone.\n")
    sections, units = play_cast([{"ordinal": 1, "title": "", "text": text}])
    assert units == "play" and [section["label"] for section in sections] == ["the play"]
    assert [person["name"] for person in sections[0]["people"]] == ["Oedipus", "Priest", "Creon", "Tiresias"]


def test_a_dialogue_lists_its_own_persons_where_the_text_first_names_them():
    opening = ("INTRODUCTION.\n\nThe translator's account of everything Socrates and Glaucon conclude.\n\n")
    persons = ("PERSONS OF THE DIALOGUE.\n\nSocrates, who is the narrator.\n\nGlaucon.\n\nAdeimantus.\n\nCephalus.\n\n"
               "The scene is laid in the house of Cephalus.\n\n")
    book_one = ("I went down yesterday to the Piraeus with Glaucon the son of Ariston. "
                "Cephalus greeted me, and I said to him, Socrates is glad to see you.")
    book_two = "Adeimantus then spoke, and asked what justice is."
    sections, units = dialogue_cast([
        {"ordinal": 1, "title": "INTRODUCTION", "text": opening},
        {"ordinal": 2, "title": "THE REPUBLIC.", "text": persons},
        {"ordinal": 3, "title": "BOOK I.", "text": book_one},
        {"ordinal": 4, "title": "BOOK II.", "text": book_two},
    ])
    assert units == "book"
    listed = {section["label"]: [person["name"] for person in section["people"]] for section in sections}
    assert listed == {"Book I": ["Socrates", "Glaucon", "Cephalus"], "Book II": ["Adeimantus"]}
    assert sections[0]["people"][0]["role"] == "Who is the narrator"
    # Nothing from the translator's introduction, which comes before the persons list.
    assert all("conclude" not in person["line"] for section in sections for person in section["people"])


def test_a_book_without_speakers_or_persons_is_left_out():
    prose = [{"ordinal": 1, "title": "I", "text": "It was a dark night. Nobody spoke."},
             {"ordinal": 2, "title": "II", "text": "PROOF. Nothing follows.\n\nCOROLLARY. Nothing again."}]
    assert dialogue_cast(prose) is None


def test_a_joint_speech_is_each_speakers_first_words():
    """The break it catches: "CORNELIUS and VOLTEMAND." crediting no one, so both are listed scenes
    later than they first speak (Hamlet, Act I, Scene II)."""
    scene_one = ("SCENE I. A hall.\n\nCLAUDIO.\nGo, both of you.\nCORNELIUS and VOLTEMAND.\nIn that we show our duty.\n"
                 "CLAUDIO.\nFarewell.\nROSA.\nAnd I?\nCLAUDIO.\nStay.\nROSA.\nI stay.\nROSA.\nStill.\n\nACT II\n")
    scene_two = ("SCENE I. The road.\n\nVOLTEMAND.\nWe are back.\nCORNELIUS.\nWith news.\nVOLTEMAND.\nGood news.\n"
                 "CORNELIUS.\nIndeed.\n")
    sections, _units = play_cast([{"ordinal": 1, "title": "THE TEST", "text": FRONT.replace("A MESSENGER", "CORNELIUS, a courtier\nVOLTEMAND, a courtier")},
                                  {"ordinal": 2, "title": "SCENE I", "text": scene_one},
                                  {"ordinal": 3, "title": "SCENE I", "text": scene_two}])
    first = {person["name"]: section["label"] for section in sections for person in section["people"]}
    assert first["Cornelius"] == first["Voltemand"] == "Act I, Scene I"
