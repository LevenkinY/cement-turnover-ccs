"""Export the ordered national S1 from its inputs, with no MIP start."""
import argparse
import gzip
from hashlib import file_digest
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch


def export_binding(metadata, fleet, case):
    """Bind the MPS and effective settings to the actual validated batch inputs."""
    from src_v5.provenance import fingerprint, sha256
    keys = ("scenario", "fleet", "grid", "objective_units", "mps_sha256",
            "model_input_sha256", "model_code_sha256", "scenario_settings_sha256",
            "review_base_sha256", "review_settings", "turnover_anchor_sha256",
            "af_cells_sha256", "af_eoy_allocation_sha256", "af_release_group_sha256",
            "central_export")
    return fingerprint(({k: metadata.get(k) for k in keys}, case.options,
                        sha256(fleet / "validation/final_input_manifest.csv")))


def validate_central_bundle(metadata):
    """Use the same checks for custom and standard paths to the ordered S1."""
    from run_rcr_revision import WORKING, matrix, validate_fleet_manifest
    from src_v5.provincial_market_inputs import verify_paper_bundle
    from src_v5.fleet_inputs import future_geometry
    from src_v5.provenance import sha256

    validate_fleet_manifest(WORKING)
    case = matrix()["s1_ordered"]
    verify_paper_bundle(metadata)
    if not (metadata.get("central_export") is True and metadata.get("scenario") == "s1_ordered"
            and metadata.get("fleet") == WORKING.name and metadata.get("grid") == "5km"
            and metadata.get("objective_units") == "kCNY" and metadata.get("review_base_sha256")
            and metadata.get("review_settings") and metadata.get("turnover_anchor_sha256")
            and metadata.get("scenario_settings_sha256") and metadata.get("model_input_sha256")
            and metadata.get("export_binding_sha256") == export_binding(metadata, WORKING, case)):
        raise ValueError("Not a current validated ordered S1 export. Re-export to a new directory")
    suffix = future_geometry(WORKING)
    for field, filename in (("af_eoy_allocation_sha256", f"af_access_eoy_{suffix}.csv"),
                            ("af_release_group_sha256", f"af_release_groups_{suffix}.json"),
                            ("af_cells_sha256", "af_cells.npz")):
        if metadata.get(field) != sha256(WORKING / filename):
            raise ValueError(f"Changed ordered S1 input: {filename}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--native-grid", action="store_true", help="Export the original unpooled 1 km reference")
    parser.add_argument("--retained-mass-fraction", type=float,
                        help="Override multi-receiver retirement-release mass retention")
    parser.add_argument("--readback", action="store_true", help="Read MPS back with HiGHS and register its actual dimensions")
    args = parser.parse_args()
    out = args.directory.resolve()

    grid = "native_approx_1km" if args.native_grid else "5km"
    out.mkdir(parents=True, exist_ok=True)
    if any((out / name).exists() for name in ("bundle.json", "s1.mps.gz")):
        parser.error("Choose a directory without an existing exported model")

    from run_rcr_revision import WORKING, matrix, validate_fleet_manifest
    os.environ["CEMENT_FLEET_REVISION_DIR"] = str(WORKING)
    from src_v5 import data_loader_v5, main as app
    from src_v5.config_v5 import DATA_RAW
    from src_v5.fleet_inputs import biomass_raster
    from src_v5.provenance import sha256
    pool_policy = None if args.native_grid else "individual_cells_5km"

    from src_v5.fleet_inputs import CELL_MATCH, future_geometry
    suffix = "150_50" if args.native_grid else future_geometry(WORKING)
    validate_fleet_manifest(WORKING)
    case = matrix()["s1_ordered"]
    if case.source or case.near_reference or case.redistribute:
        raise ValueError("Expected an independent ordered S1")
    group = WORKING / f"af_release_groups_{suffix}.json"
    shares = WORKING / f"af_access_eoy_{suffix}.csv"
    bio_map = biomass_raster(WORKING, DATA_RAW)

    class MatrixExport(app.V4Model):
        def build(self):
            m = super().build()
            if (self.data["af_release_group_file"] != group.name
                    or self.data["af_release_group_sha256"] != sha256(group)
                    or self.data["af_eoy_allocation_sha256"] != sha256(shares)
                    or self.data.get("af_source_pool") != pool_policy
                    or self.data["af_release_policy"] != ("limited_v1" if args.native_grid else CELL_MATCH)):
                raise ValueError("Unexpected AF geometry or allocation")
            with tempfile.TemporaryDirectory(dir=out) as tmp:
                path = Path(tmp) / "s1.mps"
                m.write(str(path), io_options={"symbolic_solver_labels": True})
                with path.open("rb") as stream:
                    matrix_hash = file_digest(stream, "sha256").hexdigest()
                with path.open("rb") as source, gzip.open(path.with_suffix(".mps.gz"), "wb", compresslevel=3) as dest:
                    shutil.copyfileobj(source, dest)
                metadata = dict(scenario="s1_ordered", start="cold", grid=grid, af_source_pool=pool_policy,
                                mps_sha256=matrix_hash, fleet=WORKING.name,
                                central_export=not args.native_grid and args.retained_mass_fraction is None,
                                biomass_raster_file=bio_map.name, biomass_raster_sha256=sha256(bio_map),
                                ccs_min_operating_years=self.config.CCS_MIN_OPERATING_YEARS,
                                terminal_value_mode=self.config.TERMINAL_VALUE_MODE,
                                capture_cost_parameters=self.capture_cost_parameters,
                                terminal_value_asset_lives=self.config.TERMINAL_VALUE_ASSET_LIVES,
                                annual_lines=len(self.I), year_end_lines=len(self.data["af_eoy_eligible_ids"]),
                                years=self.years, groups_file=group.name, transfer_variables=len(getattr(m, "af_transfer", ())),
                                share_file=shares.name, objective_units="kCNY")
                if self.data.get("af_delivery_settings"):
                    metadata["af_delivery_settings"] = self.data["af_delivery_settings"]
                    metadata["af_freight_accounting"] = self.fuel_freight.metadata
                metadata["market_input_provenance"] = self.data["market_input_provenance"]
                metadata["af_release_policy"] = self.data["af_release_policy"]
                metadata["af_release_retained_mass_fraction"] = self.data.get("af_release_retained_mass_fraction")
                if hasattr(self, "shipment_counts"):
                    metadata["af_cells_sha256"] = self.data["af_cells_sha256"]
                    metadata["shipment_variables"] = sum(self.shipment_counts.values())
                    metadata["shipment_variables_by_year"] = {
                        str(self.years[t]): n for t,n in self.shipment_counts.items()}
                channels = getattr(self, "_af_release_channels", {}).values()
                metadata["transfer_variables_by_year"] = {
                    str(year): sum(c.arcs_by_period[t] for c in channels)
                    for t, year in enumerate(self.years) if t > 0
                }
                if sum(metadata["transfer_variables_by_year"].values()) != metadata["transfer_variables"]:
                    raise ValueError("Per-period transfer counts disagree with the exported model")
                if args.readback:
                    from src_v5.model.af_projection import _read_highs
                    reader = _read_highs(path, {"output_flag": False})
                    metadata.update(full_columns=reader.getNumCol(), full_rows=reader.getNumRow(),
                                    nonzeros=reader.getNumNz())
                    del reader
                for key in ("model_code_sha256", "model_input_sha256", "scenario_settings_sha256",
                            "af_eoy_allocation_sha256", "af_release_group_sha256"):
                    metadata[key] = self.data[key]
                for key in ("review_base_sha256", "review_settings", "turnover_anchor_sha256"):
                    metadata[key] = self.data.get(key)
                metadata["export_binding_sha256"] = export_binding(metadata, WORKING, case)
                if metadata["central_export"]:
                    validate_central_bundle(metadata)
                manifest = Path(tmp) / "bundle.json"
                manifest.write_text(json.dumps(metadata, indent=2) + "\n")
                path.with_suffix(".mps.gz").replace(out / "s1.mps.gz")
                manifest.replace(out / "bundle.json")
            return m

    argv = ["src_v5.main", "-s", "S1_baseline", "--build-only", *case.options]
    if args.retained_mass_fraction is not None:
        argv += ["--af-release-retained-mass-fraction", str(args.retained_mass_fraction)]
    with patch.object(app, "load_all", lambda **kw: data_loader_v5.load_all(native_grid=args.native_grid, **kw)), patch.object(app, "V4Model", MatrixExport), patch.object(sys, "argv", argv):
        app.main()


if __name__ == "__main__":
    main()
