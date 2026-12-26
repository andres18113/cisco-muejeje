"""Catalog snapshots must be reproducible across hash seeds and input orders."""

from itertools import permutations
from string import ascii_lowercase

from packet_tracer_mcp.domain.enterprise.services.capability_resolver import (
    CapabilityResolver,
    CatalogDeviceFacts,
)


def test_case_equivalent_aliases_keep_their_spelling_and_have_a_total_order():
    """Cover ties independently of whichever order this process gives the set."""
    resolver = CapabilityResolver()
    for letter in ascii_lowercase:
        upper = letter.upper()
        for values in permutations((letter, upper, "0")):
            facts = CatalogDeviceFacts(
                model="PC-PT", category="endpoint", aliases=(*values, letter)
            )
            assert resolver.resolve(facts).aliases == ["0", upper, letter]
