"""Pack the reviewed 314-device CP-SCALE design inside the logical canvas."""

from collections import defaultdict

# The first and second access switches in each zone serve distinct wired
# cohorts. The open aisle between B and C carries the small branch uplink.
_LARGE = (
    ("1-ZONE-A", "Switch4", "Switch5", 68),
    ("2-ZONE-B", "Switch6", "Switch7", 56),
    ("3-ZONE-C", "Switch8", "Switch9", 51),
    ("3-ZONE-D", "Switch0", "Switch1", 45),
)
# Access centers face their own endpoint columns. Two staggered tiers
# preserve space for the longer multilayer labels without crossing sites.
_MULTILAYER = (
    ("MLS3", 3370, 420, 3205, 18),
    ("MLS4", 3390, 1960, 3205, 11),
    ("MLS5", 3510, 420, 3665, 8),
    ("MLS6", 3520, 1205, 3665, 16),
)
_SMALL = "SMALL-BRANCH-BRANCH-ACCESS-BRANCH-ZONE"


def _lanes(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Keep PCs with AP 01 and phones with printers and the two other APs."""
    left: list[dict] = []
    right: list[dict] = []
    radio: list[dict] = []
    for row in rows:
        if row["type"] == 27:
            radio.append(row)
        elif row["model"] == "PC-PT" or row["name"].endswith("-AP-01"):
            left.append(row)
        else:
            right.append(row)
    # Place wireless devices below the wired fan, filling the shorter lane.
    for row in radio:
        (left if len(left) <= len(right) else right).append(row)
    return left, right


def project_layout(devices: list[dict]) -> list[dict]:
    """Copy the full profile in order, replacing only logical centers.

    Raise ValueError for a partial profile or changed zone inventory. The
    compiler owns exact model and source pins. Keep its source coordinates
    intact for provenance and use this projection only in the full workload.
    """
    if len(devices) != 314 or len({d["name"] for d in devices}) != 314:
        raise ValueError("Expected 314 distinct CP-SCALE devices")
    zones: dict[str, list[dict]] = defaultdict(list)
    for d in sorted(devices, key=lambda row: (row["type"] == 27, row["name"])):
        if "-" in d["name"]:
            zones[d["name"].rsplit("-", 2)[0]].append(d)

    centers = {
        "Router4": (1610, 110),
        "Router0": (3435, 110),
        "Router3": (1490, 215),
        "Switch10": (1610, 310),
        "MLS7": (3435, 310),
        "Switch3": (1490, 2740),
    }

    def group(zone: str, size: int) -> list[dict]:
        rows = zones.pop(zone, [])
        if len(rows) != size:
            raise ValueError("Unexpected CP-SCALE zone inventory")
        return rows

    for i, (suffix, primary, secondary, size) in enumerate(_LARGE):
        rows = group("LARGE-BRANCH-CAMPUS-FLOOR-" + suffix, size)
        x = 195 + i * 740
        centers[primary] = (x + 320, 420)
        centers[secondary] = (x + 680, 420)
        for lane, column in enumerate(_lanes(rows)):
            for j, d in enumerate(column):
                centers[d["name"]] = (x + lane * 370, 515 + 78 * j)

    for switch, x, y, column_x, size in _MULTILAYER:
        centers[switch] = (x, y)
        rows = group("MULTILAYER-BRANCH-MULTILAYER-CAMPUS-ACCESS-" + switch, size)
        for j, d in enumerate(rows):
            # Things report a corner instead of a centered anchor.
            x_center = column_x - (27 if column_x > 3500 and d["type"] == 27 else 0)
            centers[d["name"]] = (x_center, y + 95 + j * 78)

    for j, d in enumerate(group(_SMALL, 23)):
        centers[d["name"]] = (985 + 398 * (j % 6), 2895 + 80 * (j // 6))

    if zones or centers.keys() != {d["name"] for d in devices}:
        raise ValueError("Unexpected CP-SCALE infrastructure")
    return [dict(d, x=centers[d["name"]][0], y=centers[d["name"]][1]) for d in devices]
