"""One review round: summary -> AI reviewer -> parsed answer -> resolved areas -> audit trail.

Used by the interface and, later, the RQ4 simulated journalist, so both run the same code.
The reviewer never decides: its answer is logged and shown as unverified hints, and a
suggestion becomes evidence only when the journalist accepts it
(CaseSession.accept_suggestion / accept_area).
"""

from cases.session import CaseSession
from reviewer import client
from reviewer.areas import resolve_area
from reviewer.parse import parse_review
from reviewer.summary import build_summary


def run_review(session: CaseSession, config: client.ReviewerConfig,
               context: str | None = None, ask=client.ask) -> str:
    """Ask the reviewer about the case as it stands; returns the review's entity id.

    context: the journalist's context, only if they chose to share it (logged).
    ask: the call, replaceable in tests (same signature as client.ask).
    Call session.evaluate() first, so the summary describes the current search map.
    """
    summary = build_summary(session, len(session.reviews) + 1, context)
    journalist_messages = [m["text"] for m in session.messages if m["role"] == "journalist"]
    text = client.user_text(summary, journalist_messages)
    image = next((session.db.case_dir / session.case_id).glob("image.*"))
    answer = ask(config, image, text)
    review = parse_review(answer["answer"])

    world = session.world

    def resolve(name: str):
        return resolve_area(name, world.gazetteer, world.regions, world.country_shapes) \
            if name else None

    area = resolve(review.next_check.area)
    suggestion_areas = [resolve(s.place) for s in review.suggestions]
    return session.record_review(text, answer, review, area, suggestion_areas,
                                 client.plan(config), context_shared=bool(context))
