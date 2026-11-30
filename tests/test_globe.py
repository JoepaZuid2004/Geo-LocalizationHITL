"""Tests for parsing GLOBE's output and converting country names to ISO-2.

They use made-up example texts in GLOBE's format; no model or server is needed.
"""

from pathlib import Path

import pytest

from streams.globe import ask_globe, country_to_iso, load_country_names, parse_globe_output


@pytest.fixture(scope="module")
def names() -> dict[str, str]:
    return load_country_names()


NORMAL_OUTPUT = """<think>

The signs are in Greek script, suggesting Greece.

1. **Architecture**: white apartment blocks with balconies.

</think>
<answer>
country: Greece
city: Athens

</answer>"""


def test_normal_output(names):
    result = parse_globe_output(NORMAL_OUTPUT, names)
    assert result.parse_ok
    assert result.country_name == "Greece"
    assert result.country == "GR"
    assert result.city == "Athens"
    assert result.reasoning.startswith("The signs are in Greek script")
    assert "<think>" not in result.reasoning


@pytest.mark.parametrize("name, iso", [
    ("Netherlands", "NL"),          # GeoNames says "The Netherlands"
    ("The Netherlands", "NL"),
    ("netherlands", "NL"),          # case does not matter
    ("The Bahamas", "BS"),          # GeoNames says "Bahamas"
    ("  Netherlands. ", "NL"),      # surrounding spaces and a full stop
    ("USA", "US"),                  # alias
    ("United States", "US"),        # GeoNames name
    ("United Kingdom", "GB"),
    ("Czech Republic", "CZ"),       # old name, alias
    ("Faroe Islands", "FO"),
])
def test_country_to_iso(names, name, iso):
    assert country_to_iso(name, names) == iso


def test_unknown_country_is_none_and_not_ok(names):
    text = "<think>Hmm.</think><answer>country: Atlantis\ncity: Poseidonia</answer>"
    result = parse_globe_output(text, names)
    assert result.country is None
    assert result.country_name == "Atlantis"  # kept, so the journalist can still read it
    assert not result.parse_ok
    assert "unknown country name: Atlantis" in result.problems


def test_answer_lines_without_answer_tags_are_found(names):
    text = "<think>Dutch signs.</think>\ncountry: Netherlands\ncity: Zwolle"
    result = parse_globe_output(text, names)
    assert result.country == "NL"
    assert result.city == "Zwolle"
    assert "no <answer> tags" in result.problems


def test_cut_off_output_keeps_reasoning(names):
    text = "<think>The road signs are green and the vegetation is"
    result = parse_globe_output(text, names)
    assert result.reasoning == "The road signs are green and the vegetation is"
    assert result.country is None
    assert not result.parse_ok


def test_placeholder_is_not_a_value(names):
    text = "<think>Unclear.</think><answer>country: [country name]\ncity: [city name]</answer>"
    result = parse_globe_output(text, names)
    assert result.country_name is None
    assert result.city is None


def test_last_country_line_wins(names):
    # Without <answer> tags the whole text is searched, so the reasoning's "country:" counts too.
    text = ("<think>At first I thought country: Belgium, but the plates say otherwise."
            "</think>\ncountry: Netherlands\ncity: Utrecht")
    result = parse_globe_output(text, names)
    assert result.country == "NL"


def test_ask_globe_refuses_external_endpoint(tmp_path: Path):
    image = tmp_path / "x.jpg"
    image.write_bytes(b"not really an image")
    with pytest.raises(ValueError, match="non-local"):
        ask_globe(image, "prompt", "https://api.example.com/v1", "globe")
