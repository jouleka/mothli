"""Original EPUBs, read maps, requests, streams and storage. Both AI services are stand-ins."""
import json
import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).parent / "api"))
from test_book_turns import mark, read_fresh  # noqa: E402
from test_chapter_notes import models  # noqa: E402
from test_home_conversation import ask as ask_home, book, cart, lamp, shelf as shelf  # noqa: E402,F401
from test_read_map import ask, line, map_env as map_env, read_page  # noqa: E402,F401

from app.answer_passages import Evidence, candidates  # noqa: E402
from app.read_map import GAP  # noqa: E402


def checks(app, monkeypatch, reply, *, verdicts=None, unsupported=()):
    seen = models(app, monkeypatch, reply=reply, unsupported=unsupported)
    base = app.state.client.jev.evaluate

    def evaluate(state, questions):
        answers, usage = base(state, questions)
        if "excerpt_support" in questions:
            kind = (verdicts or {}).get(state["sentence"],
                                         "direct" if state["sentence"] == state["excerpt"] else "none")
            answers["excerpt_support"] = {"choice": kind, "probabilities": {kind: .98}}
        return answers, usage
    monkeypatch.setattr(app.state.client.jev, "evaluate", evaluate)
    return seen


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
    assert set(s["excerpt"] for s in seen["checked"]) == {first, rejected, next_one}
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
           verdicts={thought: "interpretation", weak: "none"})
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
    evidence = Evidence(pool(text))
    questions = {}
    state = {"sentence": "Darcy and Elizabeth married."}
    assert evidence.nominate(state, questions, 30000) is None
    state = {"sentence": text}
    assert evidence.nominate(state, questions, 512) is None
    assert set(state) == {"sentence"} and not questions
    both = Evidence(pool(text) + pool(text, "other"))
    assert both.nominate(state, questions, 30000) is None
    item = evidence.nominate(state, questions, 30000)
    assert item and "future title" not in json.dumps(state)
    evidence.remember(item, text, ("Rejected.",), {"book_assertion": {"noul": .99},
                        "excerpt_support": {"choice": "direct", "probabilities": {"direct": .99}}})
    assert evidence.anchors([text]) == []   # a verdict for a different sentence prefix


def test_qualifiers_cut_by_retrieval_and_reversed_event_roles_are_ineligible():
    event = "Darcy betrayed Elizabeth."
    assert pool("It was a lie that " + event, source=event) == []
    assert pool("It was a lie that Mr. " + event, source=event) == []
    assert pool("Darcy spoke to Mrs. Hurst.", source="Darcy spoke to Mrs.") == []
    assert pool(event, source=event[:-1]) == []
    evidence = Evidence(pool(event))
    assert evidence.nominate({"sentence": "Elizabeth betrayed Darcy."}, {}, 30000) is None
    assert evidence.nominate({"sentence": "Darcy betrayed Elizabeth “in the rain”."}, {}, 30000) is None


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
    evidence = Evidence(pool(text))
    item = evidence.nominate({"sentence": text}, {}, 30000)
    assert item
    for value in (1.1, float("nan"), None, True, "direct", .89):
        evidence.remember(item, text, (), {"book_assertion": {"noul": .99},
                          "excerpt_support": {"choice": "direct", "probabilities": {"direct": value}}})
        assert not evidence.anchors([text])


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
        checks(app, monkeypatch, text, verdicts={text: kind})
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
        assert Evidence(pool(text)).nominate({"sentence": claim}, {}, 30000) is None
    text = "Mr. Knightley was not only an old friend, but connected with the family."
    assert Evidence(pool(text)).nominate({"sentence": "Mr. Knightley was an old friend."}, {}, 30000)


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
