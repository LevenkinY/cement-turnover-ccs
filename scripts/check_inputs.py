"""Read-only check of separately supplied inputs for the central spatial model."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "v5/scenarios"))
from run_rcr_revision import WORKING, validate_fleet_manifest
from src_v5.provincial_market_inputs import DIRECTORY, FILES


def main():
    files = [WORKING / "validation" / name for name in
             ("final_input_manifest.csv", "final_input_validation_summary.json")]
    files += [WORKING / f for f in ("af_cells.npz", "af_delivery_settings.json",
                                    "model_input/plants/plant_data.xlsx")]
    files += [DIRECTORY / name for name in FILES.values()]
    files.append(ROOT / "v5/parameters/parameter_sources.xlsx")
    missing = [p for p in files if not p.is_file()]
    if missing:
        print("The national run needs separate inputs. Missing prerequisites:")
        for p in missing:
            print(" ", p.relative_to(ROOT))
        return 2
    validate_fleet_manifest(WORKING)
    print("The central fleet passed the native manifest check. Solver access is separate.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
