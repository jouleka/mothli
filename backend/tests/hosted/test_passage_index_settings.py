"""The passage index's settings (ADR 0060 section 12). No database and no model is needed."""

from __future__ import annotations

import pytest

from app.config import Settings
from tests.hosted.test_companion_stream_settings import CHAT, hosted_settings, without

SWITCHES = ("hosted_passage_index", "hosted_passage_search", "hosted_passage_shelf")


def test_every_passage_switch_starts_off_and_the_defaults_are_the_records(tmp_path) -> None:
    """The break it catches: a deployment that never asked for the index building it, loading
    a model or changing a reply; or defaults that differ from ADR 0060's."""
    settings = hosted_settings(tmp_path, **CHAT)
    assert not any(getattr(settings, name) for name in SWITCHES)
    assert settings.passage_model == "Snowflake/snowflake-arctic-embed-m-v2.0"
    assert settings.passage_model_dir == ""
    assert (settings.passage_index_threads, settings.passage_question_threads) == (1, 2)
    assert settings.hosted_passage_new_files_per_day == 10
    local = Settings(_env_file=None, data_dir=str(tmp_path / "local"))
    assert not any(getattr(local, name) for name in SWITCHES)


def test_the_passage_switches_refuse_what_cannot_work(tmp_path) -> None:
    """The break it catches: the hosted index switched on in local mode, a later switch on
    without the one it needs, no model folder, a model the registry does not name, or the
    index built for a server with no chat to use it."""
    on = dict(CHAT, hosted_passage_index=True, passage_model_dir="/opt/mothli/passage-models")
    built = hosted_settings(tmp_path, **on, hosted_passage_search=True, hosted_passage_shelf=True)
    assert all(getattr(built, name) for name in SWITCHES)
    for name in SWITCHES:
        with pytest.raises(ValueError, match=f"{name.upper()} is a hosted-mode setting"):
            Settings(_env_file=None, data_dir=str(tmp_path / "local"), **{name: True})
    with pytest.raises(ValueError, match="HOSTED_PASSAGE_SHELF requires HOSTED_PASSAGE_SEARCH"):
        hosted_settings(tmp_path, **on, hosted_passage_shelf=True)
    with pytest.raises(ValueError, match="HOSTED_PASSAGE_SEARCH requires HOSTED_PASSAGE_INDEX"):
        hosted_settings(tmp_path, **CHAT, passage_model_dir="/m", hosted_passage_search=True)
    with pytest.raises(ValueError, match="requires PASSAGE_MODEL_DIR"):
        hosted_settings(tmp_path, **CHAT, hosted_passage_index=True)
    with pytest.raises(ValueError, match="PASSAGE_MODEL must be one of"):
        hosted_settings(tmp_path, **on, passage_model="BAAI/bge-m3")
    with pytest.raises(ValueError, match="the passage index requires READER_CONVERSATION_JEV"):
        hosted_settings(tmp_path, **without("reader_conversation_jev"),
                        hosted_passage_index=True, passage_model_dir="/m")
    # With no AI keys at all the server starts without a chat, and the index is off with it.
    quiet = hosted_settings(tmp_path, hosted_passage_index=True, hosted_passage_search=True,
                            passage_model_dir="/m")
    assert not any(getattr(quiet, name) for name in SWITCHES)
    alternative = hosted_settings(tmp_path, **on, passage_model="intfloat/multilingual-e5-small")
    assert alternative.passage_model == "intfloat/multilingual-e5-small"
    with pytest.raises(ValueError):
        hosted_settings(tmp_path, **on, passage_index_threads=0)
