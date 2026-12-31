"""Derive six remote VoIP routes for the sealed CP-SCALE workload only."""

# CME address, first directory number, number of handsets.
_SITES = {
    "Router0": ("172.18.20.1", 4001, 20),
    "Router3": ("172.17.20.1", 5001, 7),
    "Router4": ("172.16.20.1", 3001, 42),
}


def remote_peers(plan: dict) -> list[dict]:
    """Bind one remote prefix per destination to its measured voice SVI plan."""
    actions = plan["actions"]
    if plan["profile"] != "full" or any(
        a["kind"] == "remote_dial_peer" for a in actions
    ):
        raise ValueError("Expected the original full voice plan")
    verification = plan["verification"]
    for name, (gateway, first, count) in _SITES.items():
        devices = [
            (d["model"], d["type"]) for d in plan["devices"] if d["name"] == name
        ]
        sources = [
            a["commands"]
            for a in actions
            if a["kind"] == "configure_call_control_source" and a["name"] == name
        ]
        addresses = [
            (row["address"], row["mask"])
            for row in verification["l3"]
            if row["port"] == "FastEthernet0/0.20" and row["name"] == name
        ]
        numbers = [
            row["extension"]
            for row in verification["extensions"]
            if row["name"] == name
        ]
        expected = [str(first + index) for index in range(count)]
        if (
            devices != [("2811", 0)]
            or addresses != [(gateway, "255.255.255.0")]
            or sources
            != [["telephony-service", f"ip source-address {gateway} port 2000", "exit"]]
            or numbers != expected
            or len(verification["extensions"]) != 69
        ):
            raise ValueError("Unexpected closed voice topology")

    routes = []
    for source in _SITES:
        for target, (address, first, count) in _SITES.items():
            if source == target:
                continue
            pattern = str(first)[:2] + ".." if count > 9 else str(first)[:3] + "."
            routes.append(
                dict(
                    id=f"peer/{source}/{target}",
                    name=source,
                    phase="control",
                    kind="remote_dial_peer",
                    commands=[
                        f"dial-peer voice {first // 10} voip",
                        f"destination-pattern {pattern}",
                        f"session target ipv4:{address}",
                        "exit",
                    ],
                )
            )
    return routes
