"""Original EPUBs, read maps, requests, streams and storage. Both AI services are stand-ins."""
import json
import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).parent / "api"))
from test_book_turns import mark, read_fresh  # noqa: E402
from test_chapter_notes import models  # noqa: E402
from test_home_conversation import ask as ask_home, book, cart, lamp, shelf as shelf  # noqa: E402,F401
from test_read_map import ask, line, map_env as map_env, read_page  # noqa: E402,F401

from app import answer_passages
from app.answer_passages import Evidence, _shortlist, candidates  # noqa: E402
from app.read_map import GAP  # noqa: E402


def verdict(state, kind=None, score=.98):
    """The judge's answer: the line that is the claim word for word, or ``kind``; then whether it states it."""
    if "excerpt" in state:
        return {"states": {"noul": score}}
    line = next((n for n, item in state["lines"].items() if item["text"] == state["claim"]), "none")
    return {"excerpt_support": {"choice": kind or line, "probabilities": {kind or line: score}}}


def checks(app, monkeypatch, reply, *, verdicts=None, unsupported=()):
    seen = models(app, monkeypatch, reply=reply, unsupported=unsupported)
    base = app.state.client.jev.evaluate
    seen["offered"] = []

    def evaluate(state, questions):
        if "excerpt_support" in questions or "states" in questions:
            seen["offered"].append(state)
            return verdict(state, (verdicts or {}).get(state["claim"])), {"in": 1, "out": 1}
        return base(state, questions)
    monkeypatch.setattr(app.state.client.jev, "evaluate", evaluate)
    return seen


def found(items, claim, **answer):
    """What the one judgment makes of ``claim`` against ``items``, and what it was shown."""
    asked = []
    evidence = Evidence(items, run=lambda state, _: ("lines" in state and asked.append(state)) or verdict(
        state, **answer))
    evidence.told(claim, {"book_assertion": {"noul": .99}})
    evidence.show(claim)
    return evidence.anchors(), asked


def preview(api, ref, home=False, **changes):
    return api.post(f"/api/books/{ref['book_id']}/answer-passage",
                    json={"id": ref["id"], "home": home, **changes})


def test_only_visible_claims_have_sources_and_gaps_never_enter_scene(map_env, monkeypatch, caplog):
    api, bid, app, _ = map_env
    read_page(api, bid, 1, 2, 6)
    read_page(api, bid, 1, 34, 39)
    first, rejected, next_one = line(1, 3), line(1, 4), line(1, 36)
    seen = checks(app, monkeypatch, f"{first} {rejected} {next_one}", unsupported=["lamp 4 "])
    before = api.get(f"/api/books/{bid}/read-frontier").json()
    events = ask(api, bid, "What did Mara do with lamps 3 and 36?")
    answer = events[-1]["answer"]
    assert all("passages" not in event for event in events[:-1])
    assert [c["text"] for c in answer["claims"]] == [first, next_one]
    a, b = answer["passages"]
    assert [a["claim"], b["claim"]] == [first, next_one]
    assert a["id"] != b["id"] and a["chapter_label"] == "Chapter 1"
    assert not {"epoch", "start", "stop", "digest", "quote", "href"} & set(a)
    assert {s["claim"] for s in seen["offered"]} == {first, next_one}     # never a rejected one
    assert GAP not in json.dumps(seen["offered"], ensure_ascii=False)
    assert "Corvus" not in json.dumps(seen["offered"])                     # nothing unread beside it
    shown = api.get(f"/api/books/{bid}/conversation").json()["turns"]
    assert "passages" not in shown[0] and shown[-1]["passages"] == [a, b]
    for ref, begin, end in ((a, 2, 6), (b, 34, 39)):
        result = preview(api, ref)
        assert "no-store" in result.headers["cache-control"]
        scene = result.json()["scene"]
        assert scene["name"] == ref["claim"] and not scene["full_page"]
        assert scene["quote"].startswith(scene["prefix"] + scene["name"])
        assert scene["before"] + scene["name"] + scene["after"] == " ".join(
            line(1, i) for i in range(begin, end + 1))
        assert GAP not in result.text and "Corvus" not in result.text
    assert api.get(f"/api/books/{bid}/read-frontier").json() == before
    assert first not in caplog.text
    assert preview(api, a, home=True).status_code == 404
    assert preview(api, {**a, "id": "0" * 32}).status_code == 404
    assert preview(api, a, start=2).status_code == 422
    assert preview(api, a, home=1).status_code == 422
    assert api.delete(f"/api/books/{bid}/conversation").status_code == 204
    assert preview(api, a).status_code == 404


def test_rewind_unread_and_reread_never_resurrect_an_old_pass_anchor(map_env, monkeypatch):
    api, bid, app, _ = map_env
    read_page(api, bid, 2, 12, 17)
    checks(app, monkeypatch, line(2, 16))
    ref, = ask(api, bid)[-1]["answer"]["passages"]
    assert preview(api, ref).status_code == 200
    read_page(api, bid, 2, 12, 13)
    assert preview(api, ref).status_code == 404
    assert api.get(f"/api/books/{bid}/conversation").json()["turns"] == []
    read_page(api, bid, 2, 12, 17)
    assert preview(api, ref).status_code == 200
    mark(api, bid, [2], read=False)
    assert preview(api, ref).status_code == 404
    assert api.get(f"/api/books/{bid}/conversation").json()["turns"] == []
    read_fresh(api, bid)
    read_page(api, bid, 2, 12, 17, epoch=1)
    # An exchange with linked evidence is scoped to the original reading pass.
    assert api.get(f"/api/books/{bid}/conversation").json()["turns"] == []
    assert preview(api, ref).status_code == 404


def test_home_volume_isolation_and_removed_book(shelf, monkeypatch):
    api, app, _ = shelf
    checks(app, monkeypatch, f"{lamp(2, 21)} {cart(1, 8)}")
    a, b = ask_home(api, "What did Corvus and Jonas do?")[-1]["answer"]["passages"]
    assert [a["book_title"], b["book_title"]] == ["The Lamp Book", "The Cart Book"]
    assert api.get("/api/reader/conversation").json()["turns"][-1]["passages"] == [a, b]
    for ref in (a, b):
        assert preview(api, ref, home=True).json()["scene"]["name"] == ref["claim"]
    assert preview(api, {**a, "id": b["id"]}, home=True).status_code == 404
    read_page(api, a["book_id"], 2, 20, 20)
    assert api.get("/api/reader/conversation").json()["turns"] == []
    assert preview(api, a, home=True).status_code == preview(api, b, home=True).status_code == 404
    read_page(api, a["book_id"], 2, 20, 24)
    assert api.get("/api/reader/conversation").json()["turns"][-1]["passages"] == [a, b]
    assert api.delete(f"/api/books/{b['book_id']}").status_code in (200, 204)
    assert preview(api, a, home=True).status_code == preview(api, b, home=True).status_code == 404


def test_deduplicate_and_separate_inference_from_a_partly_related_claim(map_env, monkeypatch):
    api, bid, app, _ = map_env
    read_page(api, bid, 1, 1, 9)
    read_page(api, bid, 2, 10, 19)
    thought = "I read Mara moving lamp 3 in part 1 as a sign of care."
    weak = "Corvus moved lamp 11 in part 2 because he felt lonely."
    checks(app, monkeypatch, f"{thought} {line(1, 4)} {weak}",
           verdicts={thought: "1", weak: "none"})
    answer = ask(api, bid, "How did Mara and Corvus move lamps?")[-1]["answer"]
    assert len(answer["claims"]) == 3
    ref, = answer["passages"]
    assert ref["claim"] == thought and ref["kind"] == "interpretation"
    assert preview(api, ref).json()["scene"]["name"] == line(1, 3)


def test_no_excerpt_without_independent_judgment_even_if_the_sentence_is_accepted(map_env, monkeypatch):
    api, bid, app, _ = map_env
    read_page(api, bid, 2, 10, 19)
    models(app, monkeypatch, reply=line(2, 12))
    answer = ask(api, bid)[-1]["answer"]
    assert answer["claims"] and "passages" not in answer


def test_source_change_and_stored_digest_mismatch_fail_closed(map_env, monkeypatch):
    api, bid, app, settings = map_env
    read_page(api, bid, 2, 10, 19)
    checks(app, monkeypatch, line(2, 12))
    ref, = ask(api, bid)[-1]["answer"]["passages"]
    catalog = app.state.catalog
    original = catalog.get_turns

    def stale(*args, **kwargs):
        rows = original(*args, **kwargs)
        rows[-1]["passage_refs"][0]["digest"] = "bad"
        return rows

    monkeypatch.setattr(catalog, "get_turns", stale)
    assert preview(api, ref).status_code == 404
    monkeypatch.setattr(catalog, "get_turns", original)
    source = Path(settings.data_dir) / "books" / bid / "source.epub"
    source.write_bytes(source.read_bytes() + b"replacement")
    assert preview(api, ref).status_code == 404


def pool(text, book="b", source=None):
    return list(candidates({"book_id": book, "title": "A book"},
                           {"atom": 1, "offset": len(text), "position_epoch": 0},
                           [{"ordinal": 1, "text": text}], {1: [(0, len(text))]},
                           {"atoms": [{"ordinal": 1, "title": "A future title"}]},
                           [{"ordinal": 1, "text": source or text}]))


def test_unique_location_and_budget_and_ambiguity():
    text = "Darcy and Elizabeth stood by the window."
    assert pool(f"{text} {text}") == []
    assert pool(text, source="Darcy and Elizabeth married.") == []
    assert found(pool(text), "Darcy and Elizabeth married.", kind="1") == ([], [])
    assert found(pool(text) + pool(text, "other"), text) == ([], [])
    [link], [state] = found(pool(text), text)
    assert link["claim"] == text and "future title" not in json.dumps(state)
    tight = Evidence(pool(text), run=lambda *_: 1 / 0, limit=512)
    assert tight.find(text, text) is None       # too large to ask: no link, the reply stands


def test_one_half_of_a_sentence_and_the_names_printed_beside_a_line():
    text = "“Lydia, my love,” cried Mrs. Bennet. “You are the youngest.” Mary sighed at the music."
    claim = "Lydia is the youngest girl, though Mary sighed at the music."
    half = "Mary sighed at the music"
    asked = []

    def judge(state, _):
        asked.append(state["claim"])
        return verdict(state, None if state["claim"] != half else "1")
    line, part, kind = Evidence(pool(text), run=judge).find(claim, claim)
    assert (line.text, part, kind) == ("Mary sighed at the music.", half, "direct")
    assert asked[0] == claim and part in claim
    [link], [state] = found(pool(text), "Lydia is the youngest.", kind="1")
    assert link["claim"] == "Lydia is the youngest." and "Lydia" in state["lines"]["1"]["around"]
    assert found(pool(text), "In chapter 1, Mary sighed at the music.", kind="1")[0]
    assert found(pool(text), "In chapter 2, Mary sighed at the music.", kind="1") == ([], [])
    # One chapter named in words, or another one for this very clause, is not this line's.
    for said in ("In chapter eighteen, Mary sighed at the music.", "In Chapter XVIII, Mary sighed at the music.",
                 "In chapter 1 the party began, and in chapter 18 Mary sighed at the music."):
        assert found(pool(text), said, kind="1")[0] == []
    # A question asks; it states nothing, however near the answer is printed.
    assert found(pool("Jane said, “What of the living?”"), "Jane spoke of the living.", kind="1") == ([], [])
    assert "He is an old" not in answer_passages._parts("He is an old, intimate friend of the family.")


def test_a_line_is_confirmed_on_its_own_and_two_printed_together_can_say_one_thing():
    text = "Darcy wrote the letter. He gave it to Elizabeth. The rain stopped."
    claim = "Darcy wrote Elizabeth a letter."

    def judge(confirmed):
        def run(state, _):
            if "excerpt" in state:
                return {"states": {"noul": .97 if state["excerpt"] == confirmed else .4}}
            # Lines that could all do share the vote: none reaches .9 and none needs to.
            return {"excerpt_support": {"probabilities": {n: .9 / len(state["lines"]) for n in state["lines"]}}}
        return run
    both = "Darcy wrote the letter. He gave it to Elizabeth."
    line, *_ = Evidence(pool(text), run=judge(both)).find(claim, claim)
    assert line.text == both == text[line.start:line.start + len(line.text)]
    assert Evidence(pool(text), run=judge("another line")).find(claim, claim) is None
    asked = []
    over = Evidence(pool(text), run=lambda state, _: asked.append(state) or judge(both)(state, _))
    over.close()                        # the reply is over: nothing more is asked or paid for
    assert over.find(claim, claim) is None and not asked


def test_a_line_denying_it_of_the_person_named_is_no_source():
    assert found(pool("Darcy danced at the ball, but not with Elizabeth."),
                 "Darcy danced with Elizabeth at the ball.", kind="1") == ([], [])


def test_a_clause_is_not_sourced_to_a_line_about_somebody_its_sentence_does_not_name():
    items = pool("Lydia laughed. “Oh,” said Lydia, “I am not afraid; I am the youngest, and the tallest.”")
    line = next(item for item in items if "tallest" in item.text)
    assert _shortlist([line], "she is the tallest", "Lydia is brave, and she is the tallest.") == [line]
    assert _shortlist([line], "she is the tallest", "Mary is the youngest, and she is the tallest.") == []


def test_qualifiers_cut_by_retrieval_and_reversed_event_roles_are_ineligible():
    event = "Darcy betrayed Elizabeth."
    assert pool("It was a lie that " + event, source=event) == []
    assert pool("It was a lie that Mr. " + event, source=event) == []
    assert pool("Darcy spoke to Mrs. Hurst.", source="Darcy spoke to Mrs.") == []
    assert pool(event, source=event[:-1]) == []
    assert found(pool(event), "Elizabeth betrayed Darcy.", kind="1") == ([], [])
    assert found(pool(event), "Darcy betrayed Elizabeth “in the rain”.", kind="1") == ([], [])


def test_storage_failure_preserves_the_answer_without_a_dead_link(map_env, monkeypatch):
    api, bid, app, _ = map_env
    read_page(api, bid, 2, 10, 19)
    checks(app, monkeypatch, line(2, 12))

    def fail(*args, **kwargs):
        raise RuntimeError("failed write")

    monkeypatch.setattr(app.state.catalog, "add_turn", fail)
    answer = ask(api, bid)[-1]["answer"]
    assert answer["claims"] and "passages" not in answer


def test_invalid_auxiliary_scores_never_supply_an_anchor():
    text = "Darcy danced only once with Mrs. Hurst."
    assert found(pool(text), text)[0]
    for value in (1.1, float("nan"), None, True, "direct", .89):
        assert found(pool(text), text, score=value)[0] == []
    assert found(pool(text), text, kind="9")[0] == []           # a line it was never shown
    unsaid = Evidence(pool(text), run=lambda state, _: verdict(state))
    unsaid.show(text)                       # the sentence check found no story in it
    assert unsaid.anchors() == []


def test_notebook_revalidates_old_turns_beyond_the_history_limit_without_cached_text(map_env, monkeypatch):
    api, bid, app, _ = map_env
    root = f"/api/books/{bid}"
    read_page(api, bid, 1, 1, 8)
    read_page(api, bid, 2, 1, 8)
    checks(app, monkeypatch, f"{line(1, 3)} {line(2, 6)}")
    first, second = ask(api, bid, "What did Mara and Corvus do?")[-1]["answer"]["passages"]
    catalog = app.state.catalog
    incarnation = catalog.get_book(bid)["incarnation"]
    assistant = catalog.get_turns(bid, incarnation=incarnation)[-1]
    for i in range(81):
        catalog.add_turn(bid, incarnation=incarnation, position_epoch=0, atom=2, offset=0, role="user",
                         content=f"Other turn {i}", drew_on=assistant["drew_on"])
    assert "passages" not in api.get(root + "/conversation").text
    path = root + "/answer-passage"
    body = {"ids": [first["id"], "0" * 32]}
    result, = api.post(path, json=body).json()["turns"]
    assert result["content"] == assistant["content"] and result["passages"] == [first, second]
    assert set(result) == {"role", "content", "atom", "passages", "created_at"}
    for invalid in ({"ids": []}, {"ids": [first["id"]] * 101}, {**body, "home": False},
                    {**body, "content": "cached answer"}, {"ids": ["not an id"]}):
        assert api.post(path, json=invalid).status_code == 422
    read_page(api, bid, 1, 1, 8)  # first passage still legal, second one past this page
    assert api.post(path, json=body).json() == {"turns": []}
    assert preview(api, first).status_code == 404
    read_page(api, bid, 2, 1, 8)
    mark(api, bid, [1], read=False)
    assert api.post(path, json=body).json() == {"turns": []}


def test_ambiguous_home_volumes_and_identical_chapter_labels_are_not_citable(shelf, monkeypatch):
    from app.home_conversation import _labelled

    api, app, _ = shelf
    book(api, "the lamp book", "Another edition", lamp)
    checks(app, monkeypatch, lamp(2, 21))
    answer = ask_home(api, "What did Corvus do with the lamp?")[-1]["answer"]
    assert answer["claims"] and not answer.get("passages")
    item = {"book": {"title": "A book"}}
    label, duplicate = _labelled(item, [(1, "A heading", "The same paragraph."),
                                       (2, "A heading", "The same paragraph.")])
    assert label == duplicate and item["originals"][label] is None


def test_a_first_tap_at_done_finds_the_turn_before_the_stream_is_closed(map_env, monkeypatch):
    import app.stream_conversation as stream

    api, bid, app, _ = map_env
    read_page(api, bid, 2, 10, 19)
    checks(app, monkeypatch, line(2, 12))
    original = stream.stream_read_prefix
    catalog = app.state.catalog
    edition = catalog.get_book(bid)["incarnation"]
    observed = []

    def observe(*args, **kwargs):
        for event in original(*args, **kwargs):
            if event["type"] == "done":
                observed.extend(catalog.get_turns(bid, incarnation=edition))
            yield event

    monkeypatch.setattr(stream, "stream_read_prefix", observe)
    ref, = ask(api, bid)[-1]["answer"]["passages"]
    assert [turn["role"] for turn in observed] == ["user", "assistant"]
    assert observed[-1]["passage_refs"][0]["id"] == ref["id"]


def test_a_slow_intent_check_cannot_delay_the_stream_or_lose_a_reaction(map_env, monkeypatch):
    import threading

    import app.stream_conversation as stream

    api, bid, app, _ = map_env
    read_page(api, bid, 2, 10, 19)
    original = stream.stream_read_prefix
    joins = []
    done = threading.Event()

    class IntentProbe(threading.Thread):
        def join(self, timeout=None):
            if self.name == "stream-intent" and not done.is_set():
                joins.append(timeout)
            return super().join(timeout)

    def classify(*args, **kwargs):
        done.wait(3)
        return "reaction"

    def observe(*args, **kwargs):
        for event in original(*args, **kwargs):
            if event["type"] == "done":
                done.set()
            yield event

    monkeypatch.setattr(stream, "Thread", IntentProbe)
    monkeypatch.setattr(stream, "classify_turn", classify)
    monkeypatch.setattr(stream, "stream_read_prefix", observe)
    for kind in ("none", "direct"):
        done.clear()
        text = line(2, 12)
        checks(app, monkeypatch, text, verdicts={text: "none"} if kind == "none" else None)
        answer = ask(api, bid)[-1]["answer"]
        assert answer["claims"] and "passages" not in answer
        assert joins == ([] if kind == "none" else [.05])
        turns = api.get(f"/api/books/{bid}/conversation").json()["turns"]
        assert turns[-2]["reaction"] and "passages" not in turns[-1]


def test_qualifiers_quantity_named_recipient_and_quoted_words_cannot_be_swapped():
    for text, claim in (
        ("Darcy never gave Elizabeth the letter.", "Darcy gave Elizabeth the letter."),
        ("Darcy gave Elizabeth the letter.", "Darcy never gave Elizabeth the letter."),
        ("Darcy might have given Elizabeth the letter.", "Darcy has given Elizabeth the letter."),
        ("Darcy danced once with Miss Bingley.", "Darcy danced once with Elizabeth."),
        ("Wickham danced once with Miss Bingley.", "Darcy danced once with Miss Bingley."),
        ("Darcy danced twice with Elizabeth.", "Darcy danced once with Elizabeth."),
        ("Darcy called Elizabeth tolerable.", "Darcy called Elizabeth ‘quite tolerable’."),
    ):
        assert found(pool(text), claim, kind="1") == ([], []), claim
    # "Not" about something else in the same line denies nothing.
    text = "“I am not afraid; for though I am the youngest, I am the tallest,” said Lydia."
    assert found(pool(text), "Lydia is the youngest.", kind="1")[0]
    assert found(pool("The right cuff was shiny."), "The right cuff was shiny for five inches.", kind="1") == ([], [])
    text = "Mr. Knightley was not only an old friend, but connected with the family."
    assert found(pool(text), "Mr. Knightley was an old friend.", kind="1")[0]


def test_only_a_clipped_identity_window_can_trade_its_leading_fragment_for_a_read_ending():
    from app.stream_conversation import complete_introduction

    head = "A much longer story "
    fragment = "about the family that had lived here for years. "
    body = "They were close. Mr. Knightley was an old friend of the"
    ending = " family."
    text = head + fragment + body + ending + " He came to visit."
    source = {"id": 3, "ordinal": 1, "text": fragment + body, "source_offset": len(head)}
    chapters = [{"ordinal": 1, "text": text}]
    point = {"atom": 1, "offset": len(text)}
    held = {1: [(0, len(text))]}

    def finish(item=source, names=("knightley",), point=point, held=held):
        return complete_introduction(item, set(names), chapters, held, point)

    revised = finish()
    assert revised == {**source, "text": body + ending, "source_offset": len(head + fragment)}
    assert len(revised["text"].encode()) <= len(source["text"].encode())
    assert finish(names=["emma"]) == source
    assert finish(point={"atom": 1, "offset": len(head + fragment + body)}) == source
    assert finish(held={1: [(0, len(head + fragment + body)), (len(text) - 2, len(text))]}) == source
    stale = {**source, "source_offset": len(head) - 1}
    assert finish(stale) == stale
    full_start = {**source, "source_offset": 0, "text": head + fragment + body}
    assert finish(full_start) == full_start
    too_short = {**source, "source_offset": len(head + fragment) - 4, "text": "rs. " + body}
    assert finish(too_short) == too_short


def test_marked_chapters_before_opening_the_book_keep_the_zero_frontier_reply(map_env, monkeypatch):
    api, bid, app, _ = map_env
    mark(api, bid, [1], read=True)
    checks(app, monkeypatch, line(1, 3))
    answer = ask(api, bid)[-1]["answer"]
    assert answer["as_of_chapter"] == 0 and answer["claims"][0]["text"] == line(1, 3)
    assert "passages" not in answer
    read_page(api, bid, 1, 1, 8)
    assert ask(api, bid)[-1]["answer"]["passages"][0]["atom"] == 1


def test_evidence_starts_with_the_stronger_window_and_never_truncates_a_long_sentence():
    lines = "There were flowers on the table. Mara had gathered them for her mother."
    claim = "Mara gathered flowers for her mother."
    anchors, offered = found(pool(lines), claim, kind="1")
    assert len(anchors) == len(offered) == 1
    assert offered[0]["lines"]["1"]["text"] == lines
    long = "Mara saw " + "the old clocks, " * 35 + "and ran down the stairs."
    anchor, = found(pool(long), long)[0]
    assert (anchor["start"], anchor["stop"]) == (0, len(long))
    assert not found(pool(long), long, score=.89)[0]
    assert not pool(long, source=long[9:])
    leading = "The first month Mara led by three marks. The second Corvus beat her by five."
    assert found(pool(leading), "One month Mara led by three marks, and the next Corvus won by five.", kind="1")[0]


def test_even_confident_checks_cannot_turn_a_rumour_or_a_persons_words_into_a_fact():
    for source, claim in (
        ("Mara warned Corvus.", "Corvus warned Mara."),
        ("Mara sent two letters.", "Mara sent one letter."),
        ("Mara arrived on 24 May.", "Mara arrived on 25 May."),
        ("Maria thanked Corvus.", "Marie thanked Corvus."),
        ("Rumour had it that Mara warned Corvus.", "Mara warned Corvus."),
        ("“I love waiting,” Mara said sarcastically.", "Mara loved waiting."),
        ("“I warned Corvus,” said Mara. Mary waited.", "Mary said “I warned Corvus.”"),
        ("“Let us hope Corvus will be released,” replied Mara.", "Mara hoped Corvus would be released."),
        ("Mara and Corvus waited. “That gentleman will gladly dance with you.”",
         "Mara asked Corvus to dance."),
        ("Mara warned Corvus.", "Mara warned Corvus and gave him money."),
    ):
        assert not found(pool(source), claim, kind="1")[0], claim
    for claim in ("According to Mara, Corvus took the money.", "If Mara leaves, Corvus will be alone.",
                  "Mara called Corvus “polite, but hardly honest.”"):
        assert answer_passages._parts(claim) == [claim]


def test_an_unresolved_volume_cannot_shed_its_number_and_borrow_another_books_line():
    from app.series import volume_opening

    claim = "Mara carried a lantern."
    opening = volume_opening({"book_id": "b", "number": 2}, [
        {"number": 1, "book": {"book_id": "a", "title": "The beginning"}}])
    evidence = Evidence(pool(claim), opening=opening, run=lambda state, _: verdict(state, "1"))
    for number in (1, 3):
        sentence = f"In book {number}, {claim}"
        assert evidence.find(sentence, sentence) is None
    current = f"In book 2, {claim}"
    assert evidence.find(current, current)[1] == claim
    evidence.close()


def test_a_date_alone_cannot_stand_in_for_the_action_it_qualifies():
    sentence = "Mara imagined returning to the harbour, forty years in the future."
    assert "forty years in the future" not in answer_passages._parts(sentence)
    assert sentence in answer_passages._parts(sentence)


def test_repeated_exclamation_must_be_complete_and_have_the_right_speaker():
    text = 'Mara held the lantern and said in a whisper: “Run! Run!”'
    claim = 'Mara held the lantern and called “Run!”'
    [ref], [state] = found(pool(text), claim, kind="1")
    assert state["lines"]["1"]["text"] == text and ref["stop"] == len(text)
    assert not found(pool(text, source=text[:-6]), claim, kind="1")[0]
    assert not found(pool(text), claim, kind="1", score=.89)[0]
    for source in ('Mara held the lantern and Simon said “Run!”',
                   'Mara held the lantern. “Run!” said Simon to Mara.',
                   'Mara held the lantern. Simon said to Mara, “Run!”',
                   'Mara held the lantern and said that Simon shouted “Run!”'):
        assert not found(pool(source), claim, kind="1")[0]
    assert found(pool('Mara had called him “careless” before.'), 'Mara called him “careless.”', kind="1")[0]


def test_role_and_negative_checks_even_with_two_erroneous_judgments():
    for text, claim in (
        ("Mara quietly warned Simon.", "Simon warned Mara."),
        ("Mara gave a parcel to Simon.", "Simon gave Mara a parcel."),
        ("Mara was warned by Simon.", "Mara warned Simon."),
        ("Mara warned Simon.", "Mara was warned by Simon."),
        ("Mara denied warning Simon.", "Mara warned Simon."),
        ("Mara did not warn Tom, but she warned Simon.", "Mara did not warn Simon."),
        ("Without considering it, Mara jumped.", "Mara considered it before jumping."),
    ):
        assert not found(pool(text), claim, kind="1")[0]
    assert found(pool("Mara was warned by Simon."), "Simon warned Mara.", kind="1")[0]
    assert found(pool("Mara jumped, never considering the danger."),
                 "Mara jumped without considering the danger.", kind="1")[0]


def test_a_second_visible_sentence_gets_a_turn_before_more_checks_of_the_first():
    from threading import Event

    entered, resume = Event(), Event()
    asked = []
    first = "Mara picked the flowers, and she went home to her mother."
    second = "Corvus carried a lantern."

    def check(state, _):
        if "lines" in state:
            asked.append(state["claim"])
            entered.set()
            assert resume.wait(3)
        return verdict(state)

    ev = Evidence(pool("Mara picked the flowers. She went home. " + second), run=check)
    for sentence in (first, second):
        ev.told(sentence, {"book_assertion": {"noul": .99}})
        ev.show(sentence)
        assert entered.wait(3)
    resume.set()
    [ref] = ev.anchors()
    assert ref["claim"] == second
    assert asked[:2] == [first, second] and len(asked) > 2


def test_short_speech_keeps_the_printed_speaker_and_cannot_borrow_another():
    text = "“Fire!” cried Mara to Simon."
    assert [item.text for item in pool(text)] == [text]
    assert found(pool(text), "Mara cried “Fire!”", kind="1")[0]
    assert not found(pool(text), "Simon cried “Fire!”", kind="1")[0]


def test_none_can_win_over_multiple_partial_lines_and_context_is_separate():
    claim = "Mara found the golden key."
    items = pool("Mara went to the gate. Mara found the golden key. Simon arrived later.")
    calls = []

    def check(state, _):
        calls.append(state)
        if "excerpt" in state:
            return verdict(state)
        return {"excerpt_support": {"probabilities": {"1": .35, "2": .25, "none": .40}}}

    ev = Evidence(items, run=check)
    try:
        assert ev.find(claim, claim) is None
        assert calls and all("excerpt" not in state for state in calls)
        ev.run = lambda state, _: calls.append(state) or verdict(state)
        assert ev.find(claim, claim)[0].text == claim
        assert calls[-1]["excerpt"] == claim
        assert calls[-1]["context"]["before"] == "Mara went to the gate. "
        assert calls[-1]["context"]["after"] == " Simon arrived later."
    finally:
        ev.close()


def test_only_join_a_paragraph_when_each_end_contributes_and_the_whole_stretch_is_available():
    from dataclasses import replace

    lead = "Marian was a girl of seventeen."
    middle = "It was a sunny day. Her brother was already working."
    end = "Marian was a boarder at the academy."
    text = f"{lead} {middle} {end}"
    claim = "Marian is a seventeen-year-old boarder at the academy."
    items = pool(text)
    links, offered = found(items, claim, kind="1")
    assert links[0]["stop"] == len(text)
    assert offered[0]["lines"]["1"]["text"] == text
    for broken in (items[:1] + items[2:], [*items[:-1], replace(items[-1], stretch=500)],
                   [*items[:-1], replace(items[-1], book_id="other")]):
        assert all(text != line["text"] for request in found(broken, claim)[1] for line in request["lines"].values())
    assert found(items, end)[1][0]["lines"]["1"]["text"] == end


def test_dialogue_discussion_is_not_a_speech_to_the_person_discussed():
    text = ("“Well, Jonas, you look worried,” said Peter. “Nonsense!” said Mara, "
            "“a lad of his make was born to be lucky. You are laughing at him, Peter.”")
    assert not found(pool(text), "Mara tells Jonas that a lad of his make was born to be lucky.", kind="1")[0]
    assert found(pool(text), "Mara tells Peter that a lad of his make was born to be lucky.", kind="1")[0]
    addressed = "“Mara, this is your doing. You persuaded him to stay.”"
    assert found(pool(addressed), "Mara persuaded him to stay.", kind="1")[1][0]["lines"]["1"]["text"] == addressed


def test_a_passage_preserves_a_mid_sentence_source_and_the_noun_after_paired_adjectives():
    attributed = "Mara, according to Jonas, gives money freely and helps the poor."
    assert answer_passages._parts(attributed) == [attributed]
    subject = "Mara was moved by Jonas’s pleased, uncertain reaction"
    assert subject in answer_passages._parts(subject + ", while Simon was not.")


def test_home_checks_the_two_labeled_sides_separately_and_keeps_exact_claims():
    from dataclasses import replace

    first = 'Mara in “The Winter Garden” planted the roses'
    second = 'Juno in The Harbour planted the tulips.'
    sentence = first + ', while ' + second
    a = replace(pool('Mara planted the roses.', 'a')[0], book_title='The Winter Garden')
    b = replace(pool('Juno planted the tulips.', 'b')[0], book_title='The Harbour')

    def run(state, _):
        if "lines" in state:
            assert {row["book"] for row in state["lines"].values()} == {
                a.book_title if state["claim"] == first else b.book_title}
        return verdict(state, "1", .98 if state["claim"] == first else score)

    for score, expected in [(.98, [first, second]), (.89, [first])]:
        evidence = Evidence([a, b], compare=True, run=run)
        evidence.told(sentence, {"book_assertion": {"noul": .99}})
        evidence.show(sentence)
        assert [item["claim"] for item in evidence.anchors()] == expected
    for unsafe in ("Perhaps " + sentence, 'Mara said “' + sentence + '”',
                   sentence.replace('the tulips', '“the tulips”'), sentence.replace("Harbour", "Sea")):
        assert not answer_passages._book_clauses(unsafe, {a.book_title, b.book_title})
