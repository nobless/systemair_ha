"""WebAPI chunking keeps 32-bit pairs together and drops half-read pairs."""

# ruff: noqa: PT009

from __future__ import annotations

import unittest

from custom_components.systemair.api import _build_register_chunks, _extract_chunk_data
from custom_components.systemair.modbus import ModbusParameter, parameter_map


def _params_with_pair() -> tuple[list[ModbusParameter], ModbusParameter]:
    low = next(param for param in parameter_map.values() if param.combine_with_32_bit)
    high = next(param for param in parameter_map.values() if param.register == low.combine_with_32_bit)
    singles = [param for param in parameter_map.values() if not param.combine_with_32_bit and param not in (low, high)][:5]
    return [*singles, low, high, singles[0]], low


class WebApiChunkingTest(unittest.TestCase):
    """Verify /mread chunk construction."""

    def test_pairs_share_a_chunk_and_addresses_are_unique(self) -> None:
        """A 32-bit pair never straddles a chunk boundary; duplicates are removed."""
        params, low = _params_with_pair()
        for size in range(2, 9):
            chunks, partners = _build_register_chunks(params, size)
            flat = [address for chunk in chunks for address in chunk]
            self.assertEqual(len(flat), len(set(flat)))
            self.assertTrue(all(len(chunk) <= size for chunk in chunks))
            owner = next(chunk for chunk in chunks if low.register in chunk)
            self.assertIn(partners[low.register], owner)

    def test_half_read_pair_is_dropped(self) -> None:
        """If only one half of a pair comes back, neither half is used."""
        params, low = _params_with_pair()
        chunks, partners = _build_register_chunks(params, 100)
        result = {str(low.register - 1): 5}
        self.assertEqual(_extract_chunk_data(result, chunks[0], partners), {})
