"""Tests for the AI reviewer's call, parsing, area names and review rounds (reviewer/).

The model itself is never called: a fake `ask` returns a written answer in the reviewer's
format, so these tests check our code around it, not the model.
"""

import json

import pytest

from reviewer import client
from reviewer.parse import parse_review, parse_suggestion

ANSWER = """<|channel>thought
<channel|>## Known so far
GLOBE predicts Athens, Greece. PLONK agrees.

## Possibly overlooked
- A blue street sign with white letters on the left.

## Suggested evidence
- type: supporting region | place: Thessaloniki, Greece | strength: weak | feature: blue street sign | check: compare street signs in Street View
- type: area ruled out | place: Maghreb region, Morocco/Algeria | strength: moderate | feature: green vegetation | check: compare vegetation
- type: location match | place: Athens, Greece | strength: strong | feature: sign | check: look

## Next check
Area to check: Athens, Greece
Tool: Google Street View
Why: The sign style fits Greek cities.

## Best guess
Athens, Greece, because of the sign.
"""


# --- parsing ------------------------------------------------------------------------

def test_the_five_sections_are_split_and_the_thought_block_removed():
    review = parse_review(ANSWER)
    assert review.sections_ok and review.missing_sections == []
    assert review.known.startswith("GLOBE predicts Athens")
    assert review.overlooked == ["A blue street sign with white letters on the left."]
    assert review.next_check.area == "Athens, Greece"
    assert review.next_check.tool == "Google Street View"
    assert review.best_guess.startswith("Athens, Greece")


def test_items_are_parsed_and_a_strong_one_is_never_passed_on():
    review = parse_review(ANSWER)
    assert [(s.kind, s.place, s.strength) for s in review.suggestions] == [
        ("supporting_region", "Thessaloniki, Greece", "weak"),
        ("area_ruled_out", "Maghreb region, Morocco/Algeria", "moderate")]
    assert review.unreadable == ["type: location match | place: Athens, Greece | strength: "
                                 "strong | feature: sign | check: look"]


def test_none_means_no_lines_and_a_missing_section_is_reported():
    text = "## Known so far\nNothing.\n## Possibly overlooked\n- None\n## Best guess\nX, Y"
    review = parse_review(text)
    assert review.overlooked == [] and review.suggestions == []
    assert not review.sections_ok
    assert review.missing_sections == ["Suggested evidence", "Next check"]
    assert review.next_check.area == ""


def test_the_v2_answer_section_is_read_and_v1_answers_still_parse():
    v2 = ANSWER.replace("## Known so far", "## Answer to the journalist\n"
                        "The sign reads ΟΔΟΣ (Greek: street); fairly sure.\n\n## Known so far")
    review = parse_review(v2)
    assert review.sections_ok
    assert review.answer_to_journalist.startswith("The sign reads ΟΔΟΣ")
    assert parse_review(ANSWER).answer_to_journalist == ""  # v1: no such section
    no_message = ANSWER.replace("## Known so far",
                                "## Answer to the journalist\n- No message.\n\n## Known so far")
    assert parse_review(no_message).answer_to_journalist == ""


def test_the_answer_section_must_come_first():
    late = ANSWER + "\n## Answer to the journalist\nToo late.\n"
    assert not parse_review(late).sections_ok


@pytest.mark.parametrize("line", [
    "type: guess | place: Rome, Italy | strength: weak | feature: x | check: y",  # unknown type
    "type: location match | place: Rome, Italy | strength: weak | feature: x",    # no check
    "Rome looks likely",
])
def test_lines_that_do_not_follow_the_format_are_not_items(line):
    assert parse_suggestion(line) is None


# --- the call -------------------------------------------------------------------------

def config(tmp_path, base_url="http://127.0.0.1:8000/v1", prompt_text="Prompt v1"):
    prompt = tmp_path / "prompt.txt"
    prompt.write_text(prompt_text, encoding="utf-8")
    return client.ReviewerConfig(base_url, "reviewer", "google/gemma-4-12B-it", "abc", prompt)


def test_a_non_local_endpoint_is_refused(tmp_path):
    image = tmp_path / "image.jpg"
    image.write_bytes(b"x")
    with pytest.raises(ValueError, match="non-local"):
        client.ask(config(tmp_path, base_url="https://api.example.com/v1"), image, "text")


def test_the_image_comes_before_the_text_and_settings_are_fixed(tmp_path):
    image = tmp_path / "image.jpg"
    image.write_bytes(b"x")
    body = client.request_body(config(tmp_path), "system", image, "summary")
    content = body["messages"][1]["content"]
    assert [part["type"] for part in content] == ["image_url", "text"]
    assert body["temperature"] == 0.0 and body["seed"] == 0


def test_messages_follow_the_summary_in_order():
    text = client.user_text("SUMMARY", ["first", "second"])
    assert text.startswith("SUMMARY") and text.index("- first") < text.index("- second")


def test_the_last_line_says_whether_to_reply():
    assert client.user_text("SUMMARY", ["first"]).splitlines()[-1] == client.REPLY
    without = client.user_text("SUMMARY", [])
    assert without.splitlines()[-1] == client.NO_REPLY
    assert without.startswith("SUMMARY") and "Messages from the journalist" not in without


def test_a_changed_prompt_is_a_new_plan(tmp_path):
    first = client.plan(config(tmp_path, prompt_text="Prompt v1"))
    second = client.plan(config(tmp_path, prompt_text="Prompt v2"))
    assert first["id"] != second["id"] and first["id"].startswith("plan:reviewer@")


def test_the_reviewer_section_of_the_config_file(tmp_path):
    file = tmp_path / "config.local.toml"
    file.write_text('case_dir = "x"\n', encoding="utf-8")
    assert client.load_reviewer_config(file) is None
    file.write_text('[reviewer]\nbase_url = "http://127.0.0.1:8000/v1"\nmodel_name = "reviewer"\n'
                    'model = "google/gemma-4-12B-it"\n', encoding="utf-8")
    loaded = client.load_reviewer_config(file)
    assert loaded.prompt.name == "reviewer_v1.txt" and loaded.model_commit is None


# --- with the world data: area names and review rounds ---------------------------------

World = pytest.importorskip("cases.session").World
from cases.database import CaseDatabase  # noqa: E402
from cases.session import CaseSession  # noqa: E402
from reviewer.areas import resolve_area  # noqa: E402
from reviewer.review import run_review  # noqa: E402
from sdss.claim import claim_from_country  # noqa: E402
from test_session import fake_runs  # noqa: E402


@pytest.fixture(scope="module")
def world():
    try:
        return World.load()
    except FileNotFoundError as error:
        pytest.skip(f"world data missing: {error}")


@pytest.mark.parametrize("text, kind, label", [
    ("Fujairah, United Arab Emirates", "place", "Fujairah, AE"),
    ("Accra region, Ghana", "place", "Accra, GH"),            # "region" dropped once
    ("Ivory Coast", "country", "CI"),
    ("Eastern Province, Saudi Arabia", "region", "Ash Sharqiyah (Region), SA"),
    # Names from the reviewer_v2 test run on the loop-validation images:
    ("Sicily, Italy", "region", "Sicily (group of regions), IT"),          # provinces merged
    ("West Midlands, United Kingdom", "region", "West Midlands (group of regions), GB"),
    ("Kwale County, Kenya", "place", "Kwale, KE"),                         # "County" dropped
    ("St. Thomas, United States Virgin Islands", "place", "Charlotte Amalie, VI"),  # St. = Saint
])
def test_names_resolve_with_the_claim_resolver(world, text, kind, label):
    area = resolve_area(text, world.gazetteer, world.regions, world.country_shapes)
    assert (area.kind, area.label) == (kind, label)


@pytest.mark.parametrize("text", ["Maghreb region, Morocco/Algeria", "Central Europe",
                                  "Northern Italy / Swiss Alps border region, Italy/Switzerland"])
def test_names_no_map_has_give_no_area(world, text):
    assert resolve_area(text, world.gazetteer, world.regions, world.country_shapes) is None


@pytest.fixture
def session(world, tmp_path):
    image, plonk, globe = fake_runs(tmp_path)
    case = CaseSession.start(world, CaseDatabase(tmp_path / "cases"), image, plonk, globe,
                             "city", claim_from_country("TR", world.country_shapes),
                             context="A source says Istanbul.")
    case.evaluate()
    return case


def fake_ask(sent: list):
    def ask(config, image, text):
        sent.append(text)
        return {"answer": ANSWER, "finish_reason": "stop", "usage": {}, "duration_s": 1.0}
    return ask


def test_a_round_is_logged_with_its_input_answer_and_areas(session, tmp_path):
    sent = []
    session.message_reviewer("Is that sign Greek?")
    entity = run_review(session, config(tmp_path), ask=fake_ask(sent))
    assert entity == "review:1"
    event = session.log.path.read_text(encoding="utf-8").splitlines()[-1]
    event = json.loads(event)
    assert event["activity"] == "ai_review" and event["agent"] == "ai_reviewer"
    assert event["plan"]["id"].startswith("plan:reviewer@")
    assert set(event["used"]) == {"image", session.surface_id, "message:1"}
    record = event["generated"][0]
    assert record["input_text"] == sent[0] and "Is that sign Greek?" in sent[0]
    assert record["next_check"]["area"]["label"] == "Athens, GR"
    assert [s["area"]["kind"] for s in record["suggestions"]] == ["place", "no area"]
    assert event["data"]["context_provided"] is False
    assert session.messages[-1]["role"] == "reviewer"


def test_the_claim_and_unshared_context_never_reach_the_reviewer(session, world, tmp_path):
    sent = []
    run_review(session, config(tmp_path), ask=fake_ask(sent))
    # The same case without a claim or context gives the same text, word for word. (The
    # claimed country's name may appear: the search map can point there by itself.)
    (tmp_path / "no_claim").mkdir()
    image, plonk, globe = fake_runs(tmp_path / "no_claim")
    without = CaseSession.start(world, CaseDatabase(tmp_path / "no_claim" / "cases"), image,
                                plonk, globe, "city")
    without.evaluate()
    unclaimed = []
    run_review(without, config(tmp_path), ask=fake_ask(unclaimed))
    assert sent == unclaimed and "Istanbul" not in sent[0]
    run_review(session, config(tmp_path), context="A source says Istanbul.", ask=fake_ask(sent))
    assert "Istanbul" in sent[1]
    assert "context@v1" in json.loads(
        session.log.path.read_text(encoding="utf-8").splitlines()[-1])["used"]


def test_an_accepted_suggestion_becomes_evidence_attributed_to_the_reviewer(session, tmp_path):
    run_review(session, config(tmp_path), ask=fake_ask([]))
    item = session.accept_suggestion(1, 0, strength="moderate")
    event = json.loads(session.log.path.read_text(encoding="utf-8").splitlines()[-1])
    assert event["activity"] == "accept_suggestion"
    assert event["attributed_to"] == ["ai_reviewer"] and event["used"] == ["review:1"]
    evidence = item.content["evidence"]
    assert (evidence.kind, evidence.strength, evidence.from_reviewer) == \
        ("supporting_region", "moderate", True)


def test_a_suggestion_without_an_area_cannot_be_accepted(session, tmp_path):
    run_review(session, config(tmp_path), ask=fake_ask([]))
    with pytest.raises(ValueError, match="could not be found"):
        session.accept_suggestion(1, 1)


def test_the_area_to_check_can_become_a_supporting_region(session, tmp_path):
    run_review(session, config(tmp_path), ask=fake_ask([]))
    item = session.accept_area(1)
    assert item.content["evidence"].kind == "supporting_region"
    session.evaluate()  # the new layer fuses without trouble


def test_the_audit_trail_stays_valid_prov(session, tmp_path):
    from audit.events import read_events
    from audit.prov import check_constraints, to_prov_json
    session.message_reviewer("Look at the sign.")
    run_review(session, config(tmp_path), ask=fake_ask([]))
    session.accept_suggestion(1, 0)
    session.evaluate()
    assert check_constraints(to_prov_json(read_events(session.log.path))) == []
