"""Compile sparse origin-to-kiln arcs with individual cell prices, for both fuels."""
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import numpy as np
from scipy.spatial import cKDTree

from src_v5.fleet_inputs import CELL_MATCH, LOCAL50_FLEET_NAME, WORKING_FLEET_NAME
from src_v5.provenance import sha256


def compile_cells(fleet, sources=None):
    from preprocessing.build_af_grid5 import provincial_sources, xyz, _read_fleet
    from preprocessing.build_af_freight import ROAD_FACTOR
    fleet, plants, eligible = _read_fleet(fleet)
    provinces = sorted(set(plants.province))
    if sources is None:
        sources, _ = provincial_sources(fleet, provinces)
    arrays = {}
    for p in provinces:
        local = plants.loc[eligible & plants.province.eq(p)]
        points, bio, rdf = sources[p]
        trees = cKDTree(points), cKDTree(xyz(local.longitude, local.latitude))
        links = trees[0].sparse_distance_matrix(
            trees[1], 2 * np.sin(75 / (2 * 6371.)), output_type="coo_matrix")
        order = np.lexsort((links.col, links.row))
        cells = links.row[order]
        km = 2 * 6371. * np.arcsin(links.data[order] / 2)
        arrays[p + '_cell'] = cells.astype('int32')
        arrays[p + '_kiln'] = local.index.to_numpy(dtype='int32')[links.col[order]]
        arrays[p + '_km'] = km * ROAD_FACTOR
        # Cell index = position in the province's sorted Albers grid, including remote cells.
        arrays[p + '_xyz'] = points
        for fuel, weights in [('bio', bio), ('wst', rdf)]:
            arrays[p + '_' + fuel] = weights / weights.sum() if weights.sum() else weights
    for name in ('model_roster.csv', 'annual_and_year_end_cohorts.csv'):
        arrays[name] = sha256(fleet / name)
    arrays['road_factor'] = ROAD_FACTOR
    with TemporaryDirectory(dir=fleet) as temp:
        target = Path(temp) / 'af_cells.npz'
        np.savez_compressed(target, **arrays)
        target.replace(fleet / target.name)
    return sources


def create(parent):
    os.environ.setdefault("CEMENT_FLEET_REVISION_DIR", str(parent / LOCAL50_FLEET_NAME))
    variants = ("", "_exclude_1606")
    if any((parent / (WORKING_FLEET_NAME + suffix)).exists() for suffix in variants):
        raise FileExistsError("Use compile_cells for an existing fleet")
    with TemporaryDirectory(dir=parent) as temp:
        sources = None
        for suffix in variants:
            dst = Path(temp) / (WORKING_FLEET_NAME + suffix)
            shutil.copytree(parent / (LOCAL50_FLEET_NAME + suffix), dst,
                            ignore=shutil.ignore_patterns("validation", ".DS_Store"))
            marker = dst / 'af_delivery_settings.json'
            settings = json.loads(marker.read_text())
            for key in ('release_first_period_fraction', 'release_site_exception', 'own_distance_bands'):
                del settings[key]
            settings['allocation_policy'] = CELL_MATCH
            marker.write_text(json.dumps(settings, indent=2) + '\n')
            if suffix:
                path = dst / 'rcr_variant.json'
                variant = json.loads(path.read_text())
                variant['shared_budget_reference'] = WORKING_FLEET_NAME
                path.write_text(json.dumps(variant, indent=2) + '\n')
            sources = compile_cells(dst, sources)
            (dst / 'README.md').write_text(
                f'# {dst.name}\n\n2030 年起生物质和 RDF 逐格自由匹配，主半径 50 km。'
                '主 S4 按燃料分年全国共享。af_cells.npz 保存实际弧长和分省格点权重，'
                '另存至 75 km 的弧仅供旧半径对照。旧等分表用于空间覆盖校验与静态对照。'
                '见[推导与来源](../../../parameters/parameter_af_match_20261204.md)。\n')
        for suffix in variants:
            name = WORKING_FLEET_NAME + suffix
            (Path(temp) / name).rename(parent / name)


if __name__ == '__main__':
    create(Path(__file__).resolve().parents[2] / 'data/fleet_revisions')

