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


class WebApiPartialChunkTest(unittest.IsolatedAsyncioTestCase):
    """A failing chunk doesn't discard the chunks that answered."""

    async def test_partial_failure_keeps_good_chunks_and_reports_error(self) -> None:
        """Good chunks are returned and last_read_error is set; all failing raises."""
        from unittest.mock import AsyncMock, patch  # noqa: PLC0415

        from custom_components.systemair.api import (  # noqa: PLC0415
            ModbusConnectionError,
            SystemairApiClientCommunicationError,
            SystemairWebApiClient,
        )

        params = [param for param in parameter_map.values() if not param.combine_with_32_bit][:4]
        client = SystemairWebApiClient("192.0.2.1", AsyncMock(), max_registers_per_request=2)
        calls = 0

        async def api_wrapper(**_kwargs: object) -> dict[str, int]:
            nonlocal calls
            calls += 1
            if calls == 2:  # noqa: PLR2004
                msg = "MB DISCONNECTED"
                raise SystemairApiClientCommunicationError(msg)
            return {str(params[0].register - 1): 1}

        client._api_wrapper = api_wrapper  # type: ignore[method-assign]  # noqa: SLF001
        with patch("custom_components.systemair.api.asyncio.sleep", AsyncMock()):
            data = await client.async_get_data(params)
            self.assertIn(str(params[0].register - 1), data)
            self.assertIsNotNone(client.last_read_error)

            calls = 1  # every following call fails

            async def always_fail(**_kwargs: object) -> dict[str, int]:
                msg = "MB DISCONNECTED"
                raise SystemairApiClientCommunicationError(msg)

            client._api_wrapper = always_fail  # type: ignore[method-assign]  # noqa: SLF001
            with self.assertRaises(ModbusConnectionError):  # noqa: PT027
                await client.async_get_data(params)
