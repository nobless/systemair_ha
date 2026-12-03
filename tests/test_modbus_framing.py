"""Tests for the Modbus TCP framing option (standard Modbus TCP or RTU over TCP)."""

# ruff: noqa: PT009

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from modbus_connection import ModbusSerialParams, ModbusTcpParams

from custom_components.systemair.api import SystemairModbusClient, SystemairSerialClient
from custom_components.systemair.const import FRAMING_RTU_OVER_TCP, FRAMING_TCP


class ModbusFramingTest(unittest.TestCase):
    """Verify the shared connection is asked for with the framer matching the configured framing."""

    def test_default_framing_is_modbus_tcp(self) -> None:
        """Entries without a framing setting keep standard Modbus TCP."""
        client = SystemairModbusClient(MagicMock(), host="127.0.0.1", port=502, slave_id=1)
        self.assertEqual(client.params, ModbusTcpParams(host="127.0.0.1", port=502))

    def test_tcp_framing(self) -> None:
        """Modbus TCP uses MBAP framing."""
        client = SystemairModbusClient(MagicMock(), host="127.0.0.1", port=502, slave_id=1, framing=FRAMING_TCP)
        self.assertEqual(client.params.framer, "socket")

    def test_rtu_over_tcp_framing(self) -> None:
        """RTU over TCP sends raw RTU frames over the socket."""
        client = SystemairModbusClient(MagicMock(), host="127.0.0.1", port=8888, slave_id=1, framing=FRAMING_RTU_OVER_TCP)
        self.assertEqual(client.params, ModbusTcpParams(host="127.0.0.1", port=8888, framer="rtu"))

    def test_serial_line_settings(self) -> None:
        """RS485 entries pass their line settings through."""
        client = SystemairSerialClient(MagicMock(), port="/dev/ttyUSB0", baudrate=19200, bytesize=8, parity="E", stopbits=2, slave_id=3)
        self.assertEqual(client.params, ModbusSerialParams(device="/dev/ttyUSB0", baudrate=19200, bytesize=8, parity="E", stopbits=2))
        self.assertEqual(client.slave_id, 3)
