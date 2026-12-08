"""Decision 65: the Q_MEDS rule (regular, current, not a supplement) must give exactly the lines it gave
before it moved from specs.py to normalise.py. The snapshot was written once, before the move."""

import json
from pathlib import Path

import pytest

from evident.knowledge import load_knowledge
from evident.specs import load_all_specs, regular_current_medication

SNAPSHOT = Path(__file__).parent / "snapshots" / "q_meds_lines.json"


@pytest.fixture(scope="module")
def specs():
    """dev/test only: the snapshot predates the oot set and guards the Decision-65 move, nothing newer."""
    return [s for s in load_all_specs() if s.split != "oot"]


def test_snapshot_covers_every_spec(specs):
    assert set(json.loads(SNAPSHOT.read_text())) == {s.case_id for s in specs}


def test_regular_current_medication_matches_snapshot(specs):
    snap = json.loads(SNAPSHOT.read_text())
    k = load_knowledge()
    for s in specs:
        assert regular_current_medication(s, k) == snap[s.case_id], s.case_id
