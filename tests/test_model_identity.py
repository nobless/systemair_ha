"""SAVE model name read from the unit's ASCII holding registers."""

# ruff: noqa: S101

from __future__ import annotations

import unittest
from unittest.mock import AsyncMock

from custom_components.systemair.model_identity import (
    SAVE_MODEL_TEXT_LENGTH,
    SAVE_MODEL_TEXT_REGISTER,
    async_read_model_text,
    decode_model_text,
    match_known_model,
    model_matches,
)

VTR_500 = [0, 86, 84, 82, 32, 53, 48, 48, 0, 0]


class ModelIdentityTest(unittest.IsolatedAsyncioTestCase):
    """Decoding is strict and reading never raises."""

    def test_decode(self) -> None:
        """One ASCII code per register, zeros skipped."""
        assert decode_model_text(VTR_500) == "VTR 500"
        assert decode_model_text([0] * SAVE_MODEL_TEXT_LENGTH) is None
        assert decode_model_text([86, 300, 82]) is None
        assert decode_model_text([86, 7, 82]) is None

    async def test_read_uses_documented_range(self) -> None:
        """Reads ten holding registers from 8021."""
        client = AsyncMock()
        client.read_registers.return_value = VTR_500
        assert await async_read_model_text(client) == "VTR 500"
        client.read_registers.assert_awaited_once_with(SAVE_MODEL_TEXT_REGISTER, SAVE_MODEL_TEXT_LENGTH)

    async def test_read_failure_returns_none(self) -> None:
        """A failed or short read is not fatal."""
        client = AsyncMock()
        client.read_registers.side_effect = OSError("boom")
        assert await async_read_model_text(client) is None
        client.read_registers.side_effect = None
        client.read_registers.return_value = [86, 84]
        assert await async_read_model_text(client) is None
        assert await async_read_model_text(object()) is None

    def test_matching(self) -> None:
        """Configured variants of the reported model count as a match."""
        assert match_known_model("VSR 500") == "VSR 500"
        assert match_known_model("Nonexistent 1") is None
        assert model_matches("VTR 150/B L 500W", "VTR 150")
        assert model_matches("VSR 500", "VSR 500")
        assert not model_matches("VSR 300", "VSR 500")
        assert not model_matches("VSR 500", "VSR 50")
        assert model_matches("VSR 300", None)


if __name__ == "__main__":
    unittest.main()
