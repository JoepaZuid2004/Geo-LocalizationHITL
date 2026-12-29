"""The case list (from the case database) and a read-only view of one stored case.

A stored case is shown from what is on disk: its database row, its image and its audit
trail. Continuing an open case from an earlier browser session would need the session
to be rebuilt from its log, which is not built yet; until then such a case can be viewed
but not continued.
"""

import streamlit as st

from app.audit_view import audit_panel
from audit.events import read_events
from cases.database import CaseDatabase, CaseRow
from cases.streams import find_in_caches, load_stream_config
from cases.truth import find_truth, truth_settings

STATUS_WORDS = {"open": "open", "outcome": "outcome reached", "closed": "closed"}


def case_rows(rows: list[CaseRow]) -> list[dict]:
    """The case table, newest first, in the words of the interface."""
    return [{"case": row.case_id,
             "created (UTC)": row.created_utc[:16].replace("T", " "),
             "status": STATUS_WORDS.get(row.status, row.status),
             "precision": row.target,
             "claim": row.claim_label or "",
             "tool's outcome": " / ".join(p for p in (row.tool_location, row.tool_claim) if p),
             "your verdict": " / ".join(p for p in (row.final_location, row.final_claim) if p),
             "entry": row.entry_text or ""}
            for row in rows]


def case_list_panel(db: CaseDatabase) -> None:
    """All cases in the database; pick one to view it."""
    st.subheader("Cases")
    rows = db.list_cases()
    if not rows:
        st.write("No cases yet.")
        return
    st.dataframe(case_rows(rows), hide_index=True, width="stretch")
    pick = st.selectbox("Case to view", [row.case_id for row in rows], key="view_pick")
    if st.button("View case", key="view_case"):
        st.session_state["viewing"] = pick
        st.rerun()


def image_sha256(events: list[dict]) -> str | None:
    """The case image's hash, from the create_case step."""
    for entity in events[0]["generated"] if events else []:
        if entity.get("type") == "image":
            return entity["sha256"]
    return None


def stored_truth(events: list[dict]):
    """The true location of a benchmark image, found via its cached PLONK result (whose
    file is named after the image id); None if switched off or unknown."""
    show, files = truth_settings()
    sha = image_sha256(events)
    if not show or sha is None:
        return None
    cached = find_in_caches(load_stream_config().caches["plonk"], sha)
    return find_truth(cached.stem, files) if cached else None


def stored_case_page(db: CaseDatabase, case_id: str) -> None:
    """One stored case, read-only: what the database holds, the image and the audit trail."""
    row = db.get(case_id)
    st.title(f"Case {case_id}")
    if st.button("Back to the case list", key="back_to_list"):
        del st.session_state["viewing"]
        st.rerun()
    if row.status != "closed":
        st.info("This case is not closed. It can be viewed here, but continuing it in a new "
                "browser session is not possible yet.")
    left, right = st.columns(2)
    with left:
        image = next((db.case_dir / case_id).glob("image.*"), None)
        if image:
            st.image(str(image))
    with right:
        claim = row.claim_label or "no claim"
        lines = [f"**Created**: {row.created_utc} UTC", f"**Needed precision**: {row.target}",
                 f"**Claim**: {claim}",
                 f"**Tool's outcome**: {row.tool_location or '-'}"
                 + (f", claim {row.tool_claim}" if row.tool_claim else "")
                 + (f" ({row.tool_reason})" if row.tool_reason else "")]
        if row.status == "closed":
            lines.append(f"**Your verdict**: {row.final_location}"
                         + (f", claim {row.final_claim}" if row.final_claim else ""))
            if row.override_reason:
                lines.append(f"**Override**: {row.override_reason}"
                             + (f" ({row.override_note})" if row.override_note else ""))
            lines.append(f"**Database entry**: {row.entry_text}")
            # The truth only after the verdict, as on the live case page.
            try:
                truth = stored_truth(read_events(db.case_dir / row.events_path))
            except ValueError:
                truth = None  # a damaged log: the audit trail below says what is wrong
            if truth:
                lines.append(f"**True location**: {truth.lat:.5f}, {truth.lon:.5f}")
        st.markdown("  \n".join(lines))
    audit_panel(db, case_id)
