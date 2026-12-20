"""Select synthetic tests on code-only checkouts and full checks when the fleet is mounted."""
import os
from pathlib import Path

import pytest

FLEETS = Path(__file__).resolve().parents[2] / "data" / "fleet_revisions"
REQUIRES_FLEET = {
    "test_local50_and_prior_rosters_use_their_own_geometry",
    "test_compiled_radius_changes_leave_source_price_and_annual_geometry_intact",
}

if not FLEETS.exists():
    # This legacy selector permits importing constants without empirical input files.
    # It is restricted to the test process. It must not be used for a study run.
    os.environ.setdefault("CEMENT_FLEET_REVISION_DIR", "submitted")


def pytest_collection_modifyitems(items):
    if not FLEETS.exists():
        for item in items:
            if getattr(item, "originalname", None) in REQUIRES_FLEET:
                item.add_marker(pytest.mark.skip(reason="requires separately supplied compiled fleet data"))
