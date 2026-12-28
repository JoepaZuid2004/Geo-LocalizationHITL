"""Smoke tests for the interface (app/main.py) with Streamlit's AppTest, which runs the
page without a browser. A synthetic case (fake streams around Athens) is put into the
app's session state, as if it had just been started. Skipped without the world data."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from cases.database import CaseDatabase
from sdss.claim import claim_from_country

World = pytest.importorskip("cases.session").World
from cases.session import CaseSession  # noqa: E402
from test_session import fake_runs  # noqa: E402

APP = str(Path(__file__).resolve().parent.parent / "app" / "main.py")


@pytest.fixture(scope="module")
def world():
    try:
        return World.load()
    except FileNotFoundError as error:
        pytest.skip(f"world data missing: {error}")


def tiny_png() -> bytes:
    """A real 8x8 image: st.image refuses bytes that are not one."""
    import io
    from PIL import Image  # comes with streamlit
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "grey").save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture
def case(world, tmp_path):
    image, plonk, globe = fake_runs(tmp_path, image_bytes=tiny_png())
    session = CaseSession.start(world, CaseDatabase(tmp_path / "cases"), image, plonk, globe,
                                "city", claim_from_country("TR", world.country_shapes))
    session.evaluate()
    return session


def run_with(case) -> AppTest:
    app = AppTest.from_file(APP, default_timeout=120)
    app.session_state["case"] = case
    return app.run()


def test_new_case_page_shows_the_form(world):  # world: skipped without the world data
    app = AppTest.from_file(APP, default_timeout=120).run()
    assert not app.exception
    assert app.title[0].value == "New case"
    assert app.button[0].label == "Start case" and app.button[0].disabled


def test_case_page_shows_status_candidates_and_forms(case):
    app = run_with(case)
    assert not app.exception
    assert app.subheader[0].value == f"Case {case.case_id}"
    assert any(md.value == ":blue-badge[Open] nothing confirmed yet" for md in app.markdown)
    assert any("1. Athens, Greece" in md.value for md in app.markdown)
    # The model outputs are in view without opening a tab or expander.
    assert any(md.value == "**GLOBE** predicts: Athens, Greece" for md in app.markdown)
    assert any(md.value == "**PLONK** samples:\n- most in Greece" for md in app.markdown)
    assert any(b.label == "Add clue" for b in app.button)


def test_adding_a_clue_updates_the_case(case):
    app = run_with(case)
    app.selectbox(key="clue_type").set_value("script")
    app.selectbox(key="clue_script").set_value("GREEK")
    app.button(key="add_clue").click().run()
    assert not app.exception
    assert "clue:1" in case.items
    assert any("Greek script" in md.value for md in app.markdown)


def test_a_message_to_the_reviewer_is_shown_and_logged(case):
    app = run_with(case)
    app.text_area[0].input("Is that a Greek sign on the left?")
    next(b for b in app.button if b.label == "Send").click().run()
    assert not app.exception
    assert case.messages == [{"role": "journalist", "text": "Is that a Greek sign on the left?"}]
    assert case.log.entities["message:1"]["text"] == "Is that a Greek sign on the left?"


def test_a_pending_box_is_saved_with_the_clue(case):
    app = AppTest.from_file(APP, default_timeout=120)
    app.session_state["case"] = case
    app.session_state["pending_box"] = [1, 1, 5, 6]
    app.run()
    app.selectbox(key="clue_type").set_value("driving_side")
    app.button(key="add_clue").click().run()
    assert not app.exception
    assert case.items["clue:1"].content["box"] == [1, 1, 5, 6]
    assert "pending_box" not in app.session_state


def test_a_review_shows_its_suggestions_and_accept_makes_evidence(case, tmp_path):
    from reviewer.review import run_review
    from test_reviewer import config, fake_ask
    run_review(case, config(tmp_path), ask=fake_ask([]))
    app = run_with(case)
    assert not app.exception
    assert any(md.value == "**Suggestions from review 1**" for md in app.markdown)
    # Only the suggestion whose place is on the map gets a button; the other is explained.
    assert [b.key for b in app.button if (b.key or "").startswith("accept_")] == ["accept_1:0"]
    assert any(c.value.startswith("Not found on the map") for c in app.caption)
    app.button(key="accept_1:0").click().run()
    assert not app.exception
    assert case.items["evidence:1"].content["evidence"].from_reviewer


def test_stop_shows_the_exit_summary_and_the_verdict_form(case):
    app = run_with(case)
    next(b for b in app.button if b.label.startswith("Nothing left")).click().run()
    assert not app.exception
    assert case.stopped
    assert any(b.label == "Save final verdict" for b in app.button)


def test_saving_the_verdict_closes_the_case_and_shows_the_entry(case):
    case.stop()
    app = run_with(case)
    next(b for b in app.button if b.label == "Save final verdict").click().run()
    assert not app.exception
    assert app.success[0].value.startswith("Case closed")
    assert case.db.get(case.case_id).entry_text.startswith("Inconclusive (insufficient)")
