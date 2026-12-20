"""Build the paired 50 km fleets from the registered 75 km rosters and raw rasters."""
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from src_v5.fleet_inputs import LOCAL75_FLEET_NAME, LOCAL50_FLEET_NAME, LOCAL_GEOMETRIES


def create(parent):
    # The configuration imports the active roster immediately. Bootstrap using its parent.
    os.environ.setdefault("CEMENT_FLEET_REVISION_DIR", str(parent / LOCAL75_FLEET_NAME))
    from preprocessing.build_af_grid5 import aggregate, build
    from preprocessing.build_af_freight import compile_freight

    name = LOCAL50_FLEET_NAME
    suffixes = ("", "_exclude_1606")
    for suffix in suffixes:
        if (parent / (name + suffix)).exists():
            raise FileExistsError(parent / (name + suffix))
    with TemporaryDirectory(dir=parent) as staging:
        for suffix in suffixes:
            src = parent / (LOCAL75_FLEET_NAME + suffix)
            dst = Path(staging) / (name + suffix)
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns(
                "validation", "*grid5km*", "af_provincial_coverage.json", ".DS_Store"))
            settings = dst / "af_delivery_settings.json"
            data = json.loads(settings.read_text())
            data["future_geometry"] = LOCAL_GEOMETRIES[name]
            settings.write_text(json.dumps(data, indent=2) + "\n")
            if suffix:
                variant = dst / "rcr_variant.json"
                data = json.loads(variant.read_text())
                data["shared_budget_reference"] = name
                variant.write_text(json.dumps(data, indent=2) + "\n")
            (dst / "README.md").write_text(
                f"# {dst.name}\n\n2030 年起生物质与 RDF 均采用省内 50 km 大圆半径。"
                "2025 年年度校准及参考价格采用历史图。\n\n"
                "见[参数推导](../../../parameters/parameter_af50_20261204.md)。"
                "重建时先处理主名录，再处理配对名录，各依次运行 build_af_grid5、build_af_freight 和 validate_final_inputs。\n")
            build(dst)
            compile_freight(dst, *aggregate(dst))
        for suffix in suffixes:
            (Path(staging) / (name + suffix)).rename(parent / (name + suffix))


if __name__ == "__main__":
    create(Path(__file__).resolve().parents[2] / "data/fleet_revisions")

