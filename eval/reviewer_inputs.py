"""Build the AI reviewer's inputs for the loop validation set, to compare prompt versions.

For every accepted image of the loop validation set (sampling_protocol.md §3) a case runs
as the RQ4 simulated journalist starts one: the cached PLONK and GLOBE results, then the
annotated lookup clues entered, then the search map evaluated. The reviewer's input is
the real summary (reviewer/summary.py) plus, as the journalist's message, the image's
free-text observations from the annotation. That message is what the "Answer to the
journalist" section of prompt v2 is tested on.

No claim and no context: the reviewer never sees a claim, and the context condition
belongs to the RQ4 runs. The cases live in a temporary folder and are thrown away; only
the input texts are kept, one <id>.txt per image, plus link_images.sh, which makes the
HPC image folder for the test job (pilot/reviewer_smoke.py reads <id>.jpg from one folder).

    uv run python -m eval.reviewer_inputs --folder C:\\Users\\joepb\\thesis_data\\loop_validation \\
        --out C:\\Users\\joepb\\thesis_data\\reviewer_test\\inputs
"""

import argparse
import csv
import tempfile
from pathlib import Path

from cases.database import CaseDatabase
from cases.session import CaseSession, World
from cases.streams import load_stream_config, stream_results
from eval.annotation import Annotation, read_accepted
from lookups.tables import load_tables
from reviewer.client import user_text
from reviewer.summary import build_summary

TARGET = "city"
# Where each kind of image lies on the HPC (pool.csv "source" of the loop validation set).
HPC_IMAGE_DIRS = {"pilot": "~/globe_runs/images/osv5m_pilot50",
                  "random": "~/globe_runs/images/benchmark_validation",
                  "pool": "~/globe_runs/images/benchmark_screening"}
HPC_TEST_DIR = "~/globe_runs/images/reviewer_test"


def lookup_clues(annotation: Annotation, image_id: str) -> list[dict]:
    """The annotated clues that go to the lookups (route "lookup", with a value): what the
    simulated journalist enters. External clues have no lookup table (§6)."""
    return [c for c in annotation.active_clues(image_id)
            if c["route"] == "lookup" and c["value"]]


def input_text(world: World, db: CaseDatabase, image: Path, clues: list[dict],
               observations: str) -> str:
    """The reviewer's input for one image: summary after the clues + the observations."""
    results = stream_results(image, load_stream_config(), live=False)
    session = CaseSession.start(world, db, image, results["plonk"], results["globe"], TARGET)
    for clue in clues:
        session.add_clue(clue["type"], clue["value"], clue["object_id"] or None, clue["text"])
    session.evaluate()
    return user_text(build_summary(session, 1), [observations] if observations else [])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--folder", type=Path, required=True, help="the loop validation folder")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    ids = read_accepted(args.folder / "screening_log.csv")
    annotation = Annotation(ids, args.folder / "annotations.csv",
                            args.folder / "annotation_images.csv", load_tables(), "reader")
    with (args.folder / "pool.csv").open(newline="", encoding="utf-8") as f:
        sources = {row["id"]: row["source"] for row in csv.DictReader(f)}

    print("Loading grid, countries and places (about 10 s)...")
    world = World.load()
    args.out.mkdir(parents=True, exist_ok=True)
    links = [f"mkdir -p {HPC_TEST_DIR}"]
    with tempfile.TemporaryDirectory() as folder:  # throwaway cases, never the real database
        db = CaseDatabase(Path(folder))
        for image_id in ids:
            image = args.folder / "screening_images" / f"{image_id}.jpg"
            try:
                text = input_text(world, db, image, lookup_clues(annotation, image_id),
                                  annotation.observations.get(image_id, ""))
            except LookupError as error:  # no cached stream result (yet)
                print(f"{image_id}: SKIPPED, {error}")
                continue
            (args.out / f"{image_id}.txt").write_text(text + "\n", encoding="utf-8")
            links.append(f"ln -sf {HPC_IMAGE_DIRS[sources[image_id]]}/{image_id}.jpg "
                         f"{HPC_TEST_DIR}/{image_id}.jpg")
            print(f"{image_id}: written")
    (args.out / "link_images.sh").write_text("\n".join(links) + "\n", encoding="utf-8",
                                             newline="\n")
    print(f"{len(links) - 1} of {len(ids)} inputs written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
