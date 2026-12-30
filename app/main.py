"""The interface: one case from image to final verdict (Streamlit).

    uv run streamlit run app/main.py

(Not app/app.py: Streamlit puts the script's folder first on the import path, and a file
app.py there would hide the `app` package.)

Layout of a case:

    case and status (top left)
    what the models predict (screen-wide; GLOBE's reasoning scrolls)
    image                       | map
    clue and evidence entry     | AI reviewer (latest review + conversation)
    most likely areas to check (candidates)
    finish (stop, exit summary, final verdict; then the true location if switched on)
    audit trail (every step, chain check, downloads; app/audit_view.py)

The start page also lists the cases in the database; a stored case opens read-only
(app/case_list.py).

Streamlit runs this file from top to bottom on every click; what must survive between
clicks (the open case) lives in st.session_state, and slow things that never change
(the world data) are loaded once with st.cache_resource.

Everything the journalist does goes through CaseSession (cases/session.py), the same
code the command line and the RQ4 simulation use, so every step is in the audit trail.
"""

import sys
import tempfile
from pathlib import Path

# Streamlit runs this file as a script, so the repo root is not on the import path.
REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import streamlit as st  # noqa: E402
import streamlit.components.v1 as components  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
from streamlit_image_coordinates import streamlit_image_coordinates  # noqa: E402

from app.audit_view import audit_panel  # noqa: E402
from app.case_list import case_list_panel, stored_case_page  # noqa: E402
from app.case_map import case_map, legend_html  # noqa: E402
from cases.config import case_dir  # noqa: E402
from cases.database import CaseDatabase  # noqa: E402
from cases.report import (describe_evidence, entry_text, exit_summary,  # noqa: E402
                          format_exit)
from cases.session import CaseSession, World  # noqa: E402
from cases.remote_stream import StreamError  # noqa: E402
from cases.streams import load_stream_config, stream_results  # noqa: E402
from cases.truth import distance_to_km, find_truth, truth_settings  # noqa: E402
from clues.evidence import KINDS, STRENGTHS, geometry_from_drawing  # noqa: E402
from lookups.clues import CLUE_TYPES  # noqa: E402
from reviewer.client import load_reviewer_config  # noqa: E402
from reviewer.parse import strip_thought  # noqa: E402
from reviewer.review import run_review  # noqa: E402
# The same words as in the reviewer's summary: it must read what the journalist reads.
from reviewer.summary import SHARE_WORDS  # noqa: E402
from sdss.candidates import candidate_kml  # noqa: E402
from sdss.claim import (claim_from_country, claim_from_place, claim_from_point,  # noqa: E402
                        claim_from_region)
from sdss.decision_tree import TARGETS  # noqa: E402
from sdss.grid import cell_of, distance_km  # noqa: E402

TARGET_LABELS = {"country": "Country", "region": "Region (within ~200 km)",
                 "city": "City (within ~25 km)", "exact_spot": "Exact spot (within ~1 km)"}
CLAIM_KINDS = {"none": "No claim", "place": "A place", "region": "A region (province, state)",
               "point": "A point (coordinates)", "country": "A country"}
# Proposed fixed list (CLAUDE.md, Open decisions); any code is accepted until it is settled.
OVERRIDE_REASONS = ["other_evidence", "tool_evidence_wrong", "precision_insufficient",
                    "source_context", "other"]
REASON_WORDS = {"insufficient": "nothing confirmed yet",
                "imprecise": "something is confirmed, but not yet as precisely as needed",
                "consistent": "the confirmed area overlaps the claim, but is not precise enough",
                "conflicting": "the confirmed evidence conflicts: dismiss or correct one piece"}
MAP_HEIGHT = 520


# --- data loaded once --------------------------------------------------------------

@st.cache_resource(show_spinner="Loading grid, countries and places (about 10 s)...")
def get_world() -> World:
    return World.load()


@st.cache_resource(show_spinner="Loading regions...")
def get_regions():
    return get_world().regions  # loaded once, shared with the reviewer's area names


@st.cache_resource
def get_database() -> CaseDatabase:
    return CaseDatabase(case_dir())


def country_options(world: World) -> list[str]:
    """ISO-2 codes sorted by country name."""
    return sorted(world.tables.countries, key=world.country_name)


def parse_lat_lon(text: str) -> tuple[float, float]:
    """ "50.45, 30.52" (as Google Maps copies it) -> (50.45, 30.52)."""
    lat, lon = (float(part) for part in text.replace(";", ",").split(","))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("latitude must be -90..90 and longitude -180..180")
    return lat, lon


def act(session: CaseSession, action) -> None:
    """Do one journalist step, then fuse again and run the decision tree (as in the loop)."""
    try:
        action()
    except ValueError as error:
        st.error(str(error))
        return
    session.evaluate()
    st.rerun()


# --- new case ------------------------------------------------------------------------

def claim_inputs(world: World, kind: str):
    """The widgets for one kind of claim; returns (claim or None, how it was chosen)."""
    if kind == "none":
        return None, {}
    if kind == "country":
        iso = st.selectbox("Claimed country", country_options(world), format_func=world.country_name)
        return claim_from_country(iso, world.country_shapes), {"kind": "country"}
    if kind == "point":
        text = st.text_input("Claimed point (lat, lon)", placeholder="50.4501, 30.5234")
        if not text:
            return None, {}
        try:
            lat, lon = parse_lat_lon(text)
        except ValueError as error:
            st.error(f"Cannot read the point: {error}")
            return None, {}
        return claim_from_point(lat, lon, world.country_shapes), {"kind": "point"}

    name = st.text_input(f"Claimed {kind} name",
                         placeholder="Kyiv" if kind == "place" else "Kharkiv Oblast")
    country = st.selectbox("In country (optional)", [""] + country_options(world),
                           format_func=lambda iso: world.country_name(iso) if iso else "any country")
    if not name:
        return None, {}
    if kind == "place":
        matches = world.gazetteer.find_all(name, country or None)
        label = lambda pl: f"{pl.name}, {world.country_name(pl.country)} ({pl.population:,} inhabitants)"  # noqa: E731
    else:
        matches = get_regions().find_all(name, country or None)
        label = lambda r: f"{r.name} ({r.type_en}), {world.country_name(r.country)}"  # noqa: E731
    if not matches:
        st.warning(f"No {kind} called {name!r} found.")
        return None, {}
    pick = st.selectbox(f"{len(matches)} match(es): which one is claimed?", range(len(matches)),
                        format_func=lambda i: label(matches[i]))
    choice = {"matches": len(matches), "picked": pick}
    if kind == "place":
        return claim_from_place(matches[pick]), choice
    return claim_from_region(matches[pick], world.country_shapes), choice


def new_case_page(world: World) -> None:
    st.title("New case")
    upload = st.file_uploader("Image", type=["jpg", "jpeg", "png"])
    target = st.selectbox("How precisely do you need the location?", TARGETS, index=2,
                          format_func=TARGET_LABELS.get)
    kind = st.radio("Claimed location", list(CLAIM_KINDS), format_func=CLAIM_KINDS.get,
                    horizontal=True)
    claim, choice = claim_inputs(world, kind)
    context = st.text_area("Context (source, story): stored for the audit trail; the AI "
                           "reviewer only sees it if you share it later")
    ready = upload is not None and (kind == "none" or claim is not None)
    if st.button("Start case", type="primary", disabled=not ready):
        start_case(world, upload, target, claim, choice, context)
    st.divider()
    case_list_panel(get_database())


def start_case(world: World, upload, target, claim, choice, context) -> None:
    db = get_database()
    # The upload is written to a temporary folder inside the case folder (never the repo)
    # and removed afterwards: CaseSession.start keeps its own copy in the case.
    with tempfile.TemporaryDirectory(dir=db.case_dir) as folder:
        image = Path(folder) / upload.name
        image.write_bytes(upload.getvalue())
        try:
            with st.spinner("Getting the PLONK and GLOBE results (a new image first runs on "
                            "the server)..."):
                results = stream_results(image, load_stream_config())
        except StreamError as error:
            st.error(f"PLONK and GLOBE could not run on this image: {error}")
            return
        except (LookupError, ValueError) as error:
            st.error(str(error))
            return
        session = CaseSession.start(world, db, image, results["plonk"], results["globe"],
                                    target, claim, choice, context)
    session.evaluate()
    # The reviewer's first summary comes right away, so the case opens with it; without
    # a configured reviewer the case simply opens. The context is never shared here: the
    # journalist can only choose that later, in the reviewer panel.
    config = load_reviewer_config()
    if config is not None:
        ask_reviewer(session, config)
    st.session_state["case"] = session
    # The cache names results after the benchmark image id: used to find its truth.
    st.session_state["image_id"] = results["plonk"].stem
    st.rerun()


# --- row 1: image and map -------------------------------------------------------------

def image_path(session: CaseSession) -> Path:
    return next((session.db.case_dir / session.case_id).glob("image.*"))


def image_panel(session: CaseSession) -> None:
    """The image; drag a box on it to mark where a clue is (shown before it is saved)."""
    image = Image.open(image_path(session)).convert("RGB")
    drawn = image.copy()
    pen = ImageDraw.Draw(drawn)
    line = max(2, image.width // 300)
    for item in session.items.values():
        box = item.content.get("box") if item.name.startswith("clue:") else None
        if box and item.active:
            pen.rectangle(box, outline="#31a354", width=line)
            pen.text((box[0] + line, box[1] + line), item.name, fill="#31a354")
    pending = st.session_state.get("pending_box")
    if pending:
        pen.rectangle(pending, outline="#ffd400", width=line)

    value = streamlit_image_coordinates(drawn, key="image_box", click_and_drag=True,
                                        width="stretch", cursor="crosshair")
    # The component returns its last value on every rerun: only a new drag is a new box.
    if value and value != st.session_state.get("last_drag"):
        st.session_state["last_drag"] = value
        # Screen pixels -> the image's own pixels.
        scale = image.width / value["width"]
        x1, x2 = sorted((value["x1"] * scale, value["x2"] * scale))
        y1, y2 = sorted((value["y1"] * scale, value["y2"] * scale))
        box = [max(0, round(x1)), max(0, round(y1)), min(image.width, round(x2)),
               min(image.height, round(y2))]
        if box[2] - box[0] > 3 and box[3] - box[1] > 3:  # a click is not a box
            st.session_state["pending_box"] = box
            st.rerun()
    st.caption("Drag on the image to mark where you saw a clue (yellow); saved clues are green.")


def map_panel(session: CaseSession, truth=None) -> None:
    components.html(case_map(session, truth), height=MAP_HEIGHT)
    st.markdown(legend_html(), unsafe_allow_html=True)


# --- row 2: evidence entry and AI reviewer ----------------------------------------------

def clue_form(session: CaseSession) -> None:
    world = session.world
    clue_type = st.selectbox("Clue type", CLUE_TYPES, key="clue_type",
                             format_func=lambda t: t.replace("_", " "))
    if clue_type == "script":
        value = st.selectbox("Script", sorted(world.tables.scripts) + ["LATIN"], key="clue_script")
    elif clue_type == "driving_side":
        value = st.selectbox("Driving side", ["LEFT", "RIGHT"], key="clue_drive")
    elif clue_type == "country_name":
        value = st.selectbox("Country named on the sign", country_options(world),
                             format_func=world.country_name, key="clue_country")
    elif clue_type == "phone_code":
        value = st.text_input("Calling code, with +", placeholder="+30", key="clue_phone")
    else:
        value = st.text_input("Place name as written", key="clue_place")
    text = st.text_input("Text as read in the image (optional)", key="clue_text")
    object_id = st.text_input("Object (optional; clues on the same sign or shop share one id)",
                              key="clue_object")
    box = st.session_state.get("pending_box")
    if box:
        left, right = st.columns([3, 1])
        left.caption(f"Marked on the image: {box}")
        if right.button("Clear box", key="clear_box"):
            del st.session_state["pending_box"]
            st.rerun()
    if st.button("Add clue", disabled=not value, key="add_clue", type="primary"):
        st.session_state.pop("pending_box", None)
        act(session, lambda: session.add_clue(clue_type, value, object_id or None, text, box))


def evidence_form(session: CaseSession) -> None:
    kind = st.selectbox("Kind", KINDS, format_func=lambda k: k.replace("_", " "), key="ev_kind")
    where = st.text_input("Location (lat, lon), e.g. copied from Google Maps",
                          placeholder="37.97561, 23.73468", key="ev_where")
    radius = st.number_input("Radius (km)", min_value=0.01, value=1.0, step=0.5, key="ev_radius")
    sources = [t.name for t in session.world.tools] + ["the image itself", "other"]
    source = st.selectbox("Checked in", sources, key="ev_source")
    strength = st.selectbox("Strength", STRENGTHS, key="ev_strength")
    note = st.text_input("Note (what you saw)", key="ev_note")
    if st.button("Add evidence", disabled=not where, key="add_evidence", type="primary"):
        try:
            lat, lon = parse_lat_lon(where)
        except ValueError as error:
            st.error(f"Cannot read the location: {error}")
            return
        shape = geometry_from_drawing({"type": "Point", "coordinates": [lon, lat]}, radius)
        act(session, lambda: session.add_evidence(kind, shape, source, strength, note))


def evidence_list(session: CaseSession) -> None:
    if not session.items:
        st.write("No evidence yet.")
    for item in session.items.values():
        status = "" if item.active else \
            f" — dismissed: {session.dismissal_reasons.get(item.name, '')}"
        with st.container(border=True):
            st.markdown(f"`{item.name}` {describe_evidence(item, session)}{status}")
            if item.active:
                reason = st.text_input("Reason to dismiss", key=f"reason_{item.name}")
                if st.button("Dismiss", disabled=not reason, key=f"dismiss_{item.name}"):
                    act(session, lambda name=item.name: session.dismiss(name, reason))


def entry_panel(session: CaseSession) -> None:
    with st.container(border=True):
        st.subheader("What you found")
        clue_tab, evidence_tab, list_tab = st.tabs(
            ["Clue from the image", "Evidence from a tool", f"Your evidence ({len(session.items)})"])
        with clue_tab:
            clue_form(session)
        with evidence_tab:
            evidence_form(session)
        with list_tab:
            evidence_list(session)


def model_panel(session: CaseSession) -> None:
    """What PLONK and GLOBE predict, screen-wide above image and map (image only)."""
    with st.container(border=True):
        globe_col, plonk_col = st.columns([3, 1])
        globe = session.globe_result or {}
        with globe_col:
            if "globe" in session.dismissed_streams:
                st.markdown(f"**GLOBE** dismissed: {session.dismissal_reasons['globe']}")
            else:
                st.markdown(f"**GLOBE** predicts: {globe.get('city') or 'no city'}, "
                            f"{session.world.country_name(globe.get('country'))}")
                # A fixed height with its own scroll bar: the reasoning can be long.
                with st.container(height=150):
                    st.write(globe.get("reasoning") or "no reasoning")
        with plonk_col:
            model_side(session)


def model_side(session: CaseSession) -> None:
    """PLONK's samples per country, and dismissing a model."""
    if "plonk" in session.dismissed_streams:
        st.markdown(f"**PLONK** dismissed: {session.dismissal_reasons['plonk']}")
    else:
        total = sum(session.plonk_countries.values())
        lines = []
        for iso, n in session.plonk_countries.most_common():
            word = next((w for limit, w in SHARE_WORDS if n / total >= limit), None)
            if word is None:
                break
            where = "the sea" if iso == "sea" else session.world.country_name(iso)
            lines.append(f"- {word} in {where}")
        st.markdown("**PLONK** samples:\n" + "\n".join(lines))
    active = [s for s in ("globe", "plonk")
              if s in session.streams and s not in session.dismissed_streams]
    if active:
        with st.expander("Dismiss a model"):
            for stream in active:
                reason = st.text_input(f"Reason to dismiss {stream.upper()}",
                                       key=f"dismiss_{stream}")
                if st.button(f"Dismiss {stream.upper()}", disabled=not reason,
                             key=f"btn_{stream}"):
                    act(session, lambda stream=stream: session.dismiss(stream, reason))


def ask_reviewer(session: CaseSession, config) -> None:
    """One review round; the context goes along only if the journalist ticked the box."""
    context = None
    if st.session_state.get("share_context"):
        context = session.log.entities["context@v1"]["text"] or None
    try:
        with st.spinner("The AI reviewer is looking (10–20 s)..."):
            run_review(session, config, context)
    except (OSError, ValueError) as error:  # URLError is an OSError: tunnel not open
        st.session_state["reviewer_error"] = (f"The reviewer could not be reached at "
                                              f"{config.base_url}: {error}")
    else:
        st.session_state.pop("reviewer_error", None)


def reviewer_panel(session: CaseSession) -> None:
    config = load_reviewer_config()
    with st.container(border=True):
        st.subheader("AI reviewer")
        st.caption("Its answers are unverified hints: only what you accept counts.")
        if config is None:
            st.info("Not connected: no [reviewer] section in config.local.toml. Your "
                    "messages are still logged.")
        else:
            left, right = st.columns([1, 1])
            right.checkbox("Share the case context with it", key="share_context",
                           help="Logged with every review. Without it the reviewer sees "
                                "only the image and the case so far, never the claim.")
            label = "Ask the reviewer again" if session.reviews else "Ask the reviewer"
            if left.button(label, type="primary", key="ask_reviewer"):
                ask_reviewer(session, config)
                st.rerun()
        if st.session_state.get("reviewer_error"):
            st.error(st.session_state["reviewer_error"])
        chat = st.container(height=320)
        for message in session.messages:
            if message["role"] == "journalist":
                chat.chat_message("user").write(message["text"])
            else:
                chat.chat_message("assistant").markdown(strip_thought(message["text"]))
        with st.form("message_form", clear_on_submit=True):
            text = st.text_area("Message to the reviewer (a question, an observation, a "
                                "correction)", height=80)
            if st.form_submit_button("Send"):
                try:
                    session.message_reviewer(text)
                except ValueError as error:
                    st.error(str(error))
                    return
                if config is not None:
                    ask_reviewer(session, config)  # it answers the message right away
                st.rerun()
        if session.reviews:
            suggestion_panel(session)


SUGGESTION_WORDS = {"location_match": "Location match", "area_ruled_out": "Area ruled out",
                    "supporting_region": "Supporting region"}


def suggestion_panel(session: CaseSession) -> None:
    """The latest review's suggestions, each with an Accept button (UR1: the journalist
    decides, and may change the strength, also to strong)."""
    round_no = len(session.reviews)
    latest = session.reviews[-1]
    review = latest["review"]
    accepted = st.session_state.setdefault("accepted_suggestions", set())
    st.markdown(f"**Suggestions from review {round_no}**")
    if not review.suggestions:
        st.caption("No suggested evidence in this review.")
    for i, (item, area) in enumerate(zip(review.suggestions, latest["suggestion_areas"])):
        key = f"{round_no}:{i}"
        with st.container(border=True):
            st.markdown(f"**{SUGGESTION_WORDS[item.kind]}**: {item.place}  \n"
                        f"rests on: {item.feature}  \ncheck: {item.check}")
            if area is None:
                st.caption("Not found on the map: add it yourself as evidence if it holds.")
                continue
            st.caption(f"On the map as: {area.label}")
            if key in accepted:
                st.caption("Accepted.")
                continue
            strength_col, button_col = st.columns([1, 1])
            strength = strength_col.selectbox("Strength", STRENGTHS,
                                              index=STRENGTHS.index(item.strength),
                                              key=f"strength_{key}")
            if button_col.button("Accept", key=f"accept_{key}"):
                accepted.add(key)
                act(session, lambda: session.accept_suggestion(round_no, i, strength))
    for line in review.unreadable:
        st.caption(f"Not in the expected format, so not offered: {line}")
    next_check = review.next_check
    if next_check.area:
        where = latest["area"].label if latest["area"] else "not found on the map"
        st.markdown(f"**Next check**: {next_check.area} ({where}) with {next_check.tool or '?'}")
        key = f"{round_no}:area"
        if latest["area"] is not None and key not in accepted:
            if st.button("Use the area to check as a weak supporting region", key=f"area_{key}"):
                accepted.add(key)
                act(session, lambda: session.accept_area(round_no))
    if review.best_guess:
        st.caption(f"Its best guess (a hint, never put on the map): {review.best_guess}")


# --- below: candidates and finish --------------------------------------------------------

def status_line(session: CaseSession) -> None:
    """The decision tree's state as one compact line with a coloured label."""
    result = session.result
    if result.location == "located":
        label, words = ":green-badge[Located]", "at the precision you need"
    elif result.location == "inconclusive":
        label, words = ":orange-badge[Inconclusive]", REASON_WORDS.get(result.reason, result.reason)
    else:
        label, words = ":blue-badge[Open]", REASON_WORDS.get(result.reason, result.reason)
    st.markdown(f"{label} {words}")
    st.caption(f"Tool's outcome so far: {entry_text(session)}")


def candidate_panel(session: CaseSession) -> None:
    st.subheader("Most likely areas to check")
    names = {iso: session.world.country_name(iso) for iso in session.world.tables.countries}
    columns = st.columns(max(1, len(session.candidates)))
    for column, candidate, request in zip(columns, session.candidates, session.check_requests):
        streams = [s.upper() for s in ("plonk", "globe")
                   if candidate.layer_values.get(s, 0) >= 0.5]
        with column.container(border=True):
            st.markdown(f"**{candidate.rank}. {candidate.label_with(names)}**  \n"
                        f"streams pointing here: {' and '.join(streams) or 'neither'}")
            st.write(request.text)
            st.code(f"{candidate.point[0]:.5f}, {candidate.point[1]:.5f}", language=None)
            st.download_button("Save area as KML", candidate_kml(candidate),
                               file_name=f"{session.case_id}_candidate{candidate.rank}.kml",
                               mime="application/vnd.google-earth.kml+xml",
                               key=f"kml_{candidate.rank}")
    if not session.candidates:
        st.write("No candidate areas.")
    tools = " · ".join(f"[{t.name}]({t.url})" for t in session.world.tools)
    st.caption(f"Tools (open without any case data): {tools}")


def finish_panel(session: CaseSession) -> None:
    st.subheader("Finish")
    if not session.stopped and not session.result.finished:
        if st.button("Nothing left to check: stop"):
            session.stop()
            st.rerun()
        return
    st.text(format_exit(exit_summary(session)))
    tool_location, tool_claim = session.result.location, session.result.claim_verdict
    locations = ["located", "inconclusive"]
    location = st.selectbox("Your verdict on the location", locations,
                            index=locations.index(tool_location) if tool_location in locations else 1)
    claim = None
    if session.claim is not None:
        claims = ["supported", "contradicted", "possibly", None]
        claim = st.selectbox(f"Your verdict on the claim ({session.claim.label})", claims,
                             index=claims.index(tool_claim) if tool_claim in claims else 3,
                             format_func=lambda c: c or "not decided")
    differs = (location, claim) != (tool_location, tool_claim)
    reason = note = None
    if differs:
        st.write("Your verdict differs from the tool's outcome: give a reason.")
        reason = st.selectbox("Reason", OVERRIDE_REASONS, format_func=lambda r: r.replace("_", " "))
        note = st.text_input("Note")
    if st.button("Save final verdict", type="primary"):
        session.close(location, claim, reason, note or None)
        st.session_state["closed"] = True
        st.rerun()


def truth_panel(session: CaseSession):
    """The true location (benchmark images only, if switched on), after the verdict."""
    show, files = truth_settings()
    if not show:
        return None
    truth = find_truth(st.session_state.get("image_id", ""), files)
    if truth is None:
        st.caption("No true location known for this image.")
        return None
    country = session.world.country_shapes.country_at(truth.lat, truth.lon)
    lines = [f"**True location**: {truth.lat:.5f}, {truth.lon:.5f}"
             f" ({session.world.country_name(country.iso) if country else 'no country'})"]
    if session.confirmed is not None and session.confirmed.geometry is not None:
        km = distance_to_km(truth, session.confirmed.geometry)
        lines.append("inside the confirmed area" if km == 0 else
                     f"{km:,.0f} km outside the confirmed area")
    truth_cell = cell_of(truth.lat, truth.lon)
    hit = next((c.rank for c in session.candidates if truth_cell in c.cells), None)
    lines.append(f"in candidate area {hit}" if hit else "in none of the candidate areas shown")
    if session.candidates:
        first = session.candidates[0].point
        lines.append(f"{distance_km(truth.lat, truth.lon, *first):,.0f} km from candidate 1's point")
    st.markdown(" · ".join(lines))
    return truth


def closed_page(session: CaseSession) -> None:
    st.success("Case closed. Database entry:")
    st.write(session.db.get(session.case_id).entry_text)
    truth = truth_panel(session)
    left, right = st.columns(2)
    with left:
        st.image(str(image_path(session)))
    with right:
        map_panel(session, truth)
    audit_panel(session.db, session.case_id)
    if st.button("Start a new case"):
        st.session_state.clear()
        st.rerun()


def case_page(session: CaseSession) -> None:
    claim = f" · claim: {session.claim.label}" if session.claim else " · no claim"
    if st.session_state.get("closed"):
        st.title(f"Case {session.case_id}")
        closed_page(session)
        return

    # Top left: the case and where it stands.
    header, _ = st.columns([1, 1])
    with header:
        st.subheader(f"Case {session.case_id}")
        st.caption(f"Needed precision: {TARGET_LABELS[session.target]}{claim}")
        status_line(session)
    model_panel(session)
    top_left, top_right = st.columns(2)
    with top_left:
        image_panel(session)
    with top_right:
        map_panel(session)
    bottom_left, bottom_right = st.columns(2)
    with bottom_left:
        entry_panel(session)
    with bottom_right:
        reviewer_panel(session)
    candidate_panel(session)
    finish_panel(session)
    audit_panel(session.db, session.case_id)


def main() -> None:
    st.set_page_config(page_title="Geo-Localization HITL", layout="wide")
    world = get_world()
    if "viewing" in st.session_state:
        stored_case_page(get_database(), st.session_state["viewing"])
    elif "case" in st.session_state:
        case_page(st.session_state["case"])
    else:
        new_case_page(world)


main()
