"""Group release rights by a common set of deliverable recipients, within one channel."""
from collections import defaultdict
from math import ceil, fsum

POLICY = "common_receivers_5km_v1"
DEFAULT_RETAINED_MASS_FRACTION = 0.99
MIN_RECEIVER_FRACTION = .75
EXACT_GROUP_SIZE = 4
EXACT_CHANNEL_GROUPS = 200


def common_receiver_rights(groups, raw_to_core=None):
    """Map recipients to original donors' shares; singleton rights remain stranded on exit."""
    rights = defaultdict(lambda: defaultdict(float))
    blocks = []
    assignments = {}
    for members, weight in sorted(groups, key=lambda item: (-item[1], item[0])):
        group = frozenset(members)
        if len(group) <= EXACT_GROUP_SIZE or len(groups) <= EXACT_CHANNEL_GROUPS:
            donors = rights[group]
        else:
            minimum = ceil(MIN_RECEIVER_FRACTION * len(group))
            best_score = None
            chosen = None
            for index, (core, required, _) in enumerate(blocks):
                common = core & group
                if len(common) < max(required, minimum):
                    continue
                score = (len(common)/len(core), len(common), -index)
                if best_score is None or score > best_score:
                    best_score, chosen = score, index
            if chosen is None:
                donors = defaultdict(float)
                blocks.append((group, minimum, donors))
            else:
                core, required, donors = blocks[chosen]
                blocks[chosen] = (core & group, max(required, minimum), donors)
        if raw_to_core is not None:
            assignments[group] = id(donors)
        for i in members:
            donors[i] += weight / len(members)
    if raw_to_core is not None:
        cores = {id(d): g for g, d in rights.items()}
        cores.update({id(d): g for g, _, d in blocks})
        raw_to_core.update({g: cores[key] for g, key in assignments.items()})
    for core, _, donors in blocks:
        pooled = rights[core]
        for i, amount in donors.items():
            pooled[i] += amount
    return rights


def retained_release_sources(rights, fraction):
    """Keep large multi-receiver groups until their combined share meets the target.

    The denominator is the original multi-receiver mass of this province/fuel.
    Omitted groups and original singleton groups retain their owners' rights.
    Stable ordering breaks equal masses by the deterministic input group order.
    """
    weighted = [(g, donors, fsum(donors.values())) for g, donors in rights.items() if len(g) > 1]
    if fraction == 1:
        return [(g, donors) for g, donors, _ in weighted]
    target = fraction * fsum(mass for _, _, mass in weighted)
    selected = []
    kept = 0.0
    for g, donors, mass in sorted(weighted, key=lambda item: -item[2]):
        if kept >= target:
            break
        selected.append((g, donors))
        kept += mass
    return selected
