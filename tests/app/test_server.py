"""Framing and datastore of the Modbus server (no serial port needed)."""

import asyncio
import struct

import pytest
from pymodbus.constants import ExcCodes
from pymodbus.exceptions import NoSuchIdException
from pymodbus.pdu import DecodePDU

from semp import registers as R
from semp.server import MeterSlave, _SharedBusFramerRTU, _Store


def crc(frame: bytes) -> bytes:
    c = 0xFFFF
    for b in frame:
        c ^= b
        for _ in range(8):
            c = (c >> 1) ^ 0xA001 if c & 1 else c >> 1
    return struct.pack("<H", c)


def request(dev: int, addr: int, count: int) -> bytes:
    pdu = struct.pack(">BBHH", dev, 3, addr, count)
    return pdu + crc(pdu)


def response(dev: int, n_regs: int) -> bytes:
    pdu = bytes([dev, 3, n_regs * 2]) + bytes(range(n_regs * 2))
    return pdu + crc(pdu)


@pytest.fixture
def framer():
    return _SharedBusFramerRTU(DecodePDU(True))


def test_request_after_foreign_response_is_found(framer):
    data = response(2, 34) + request(3, 1000, 34)
    used, pdu = framer.handleFrame(data, 0, 0)
    assert used == len(data)
    assert (pdu.dev_id, pdu.address, pdu.count) == (3, 1000, 34)


def test_split_request_waits_for_rest(framer):
    req = request(3, 1000, 34)
    used, pdu = framer.handleFrame(response(1, 5) + req[:5], 0, 0)
    assert pdu is None
    rest = (response(1, 5) + req[:5])[used:] + req[5:]
    used, pdu = framer.handleFrame(rest, 0, 0)
    assert pdu is not None and pdu.dev_id == 3 and used == len(rest)


def test_garbage_is_not_kept_forever(framer):
    junk = bytes(range(256)) * 3
    used, pdu = framer.handleFrame(junk, 0, 0)
    assert pdu is None and len(junk) - used < framer.MAX_SIZE


def test_store_reads_image_and_counts_polls():
    slave = MeterSlave(address=3, serial_number=41613858, ct_current=50)
    store = _Store({3: slave})
    regs = asyncio.run(store.async_getValues(3, 3, R.BLOCK_INFO, 2))
    assert regs == R.info_block(41613858)[:2]
    assert slave.stats.count == 1
    assert asyncio.run(store.async_getValues(3, 4, 0, 2)) == [0, 0]  # input registers: not counted
    assert slave.stats.count == 1
    assert asyncio.run(store.async_getValues(3, 3, 65535, 2)) is ExcCodes.ILLEGAL_ADDRESS
    with pytest.raises(NoSuchIdException):
        asyncio.run(store.async_getValues(2, 3, 1000, 1))
