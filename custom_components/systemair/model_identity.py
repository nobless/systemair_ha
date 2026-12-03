"""Read the model name a SAVE unit reports over Modbus."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .const import LOGGER, MODEL_SPECS, normalise_model_name

if TYPE_CHECKING:
    from collections.abc import Iterable

# Holding registers 8021-8030 hold the model name, one ASCII character per
# register, e.g. [0, 86, 84, 82, 32, 53, 48, 48, 0, 0] -> "VTR 500". This is not
# in the SAVE Modbus variable list; it was confirmed on a SAVE VTR 500 by
# Howard0000/home-assistant-systemair-modbus, so it is read best-effort only.
SAVE_MODEL_TEXT_REGISTER = 8021
SAVE_MODEL_TEXT_LENGTH = 10
_MAX_ASCII = 127


def decode_model_text(values: Iterable[Any]) -> str | None:
    """Decode one-character-per-register ASCII, or None when it isn't text."""
    chars: list[str] = []
    for value in values:
        try:
            code = int(value)
        except (TypeError, ValueError):
            return None
        if code < 0 or code > _MAX_ASCII:
            return None
        if code:
            chars.append(chr(code))
    text = " ".join("".join(chars).split())
    if not text or not text.isprintable():
        return None
    return text


async def async_read_model_text(client: Any) -> str | None:
    """Return the model name the unit reports, or None if it can't be read."""
    read = getattr(client, "read_registers", None)
    if read is None:
        return None
    try:
        values = await read(SAVE_MODEL_TEXT_REGISTER, SAVE_MODEL_TEXT_LENGTH)
    except Exception as exc:  # noqa: BLE001 - identification is optional and must never break setup
        LOGGER.debug("Could not read the SAVE model name: %s", exc)
        return None
    if not isinstance(values, list | tuple) or len(values) != SAVE_MODEL_TEXT_LENGTH:
        return None
    return decode_model_text(values)


def match_known_model(text: str | None, options: Iterable[str] = MODEL_SPECS) -> str | None:
    """Return the model option whose name matches the reported text exactly."""
    if not text:
        return None
    wanted = normalise_model_name(text)
    matches = [option for option in options if normalise_model_name(option) == wanted]
    return matches[0] if len(matches) == 1 else None


def model_matches(configured: str | None, detected: str | None) -> bool:
    """Return whether the configured model is a variant of the detected one."""
    if not configured or not detected:
        return True
    configured_norm = normalise_model_name(configured)
    detected_norm = normalise_model_name(detected)
    return configured_norm == detected_norm or configured_norm.startswith(f"{detected_norm} ")
