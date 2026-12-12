"""Modbus RTU slave that emulates the WattNode meter on the inverter's RS485 bus."""

from __future__ import annotations

import logging
import time

from pymodbus import ModbusDeviceIdentification
from pymodbus.constants import ExcCodes
from pymodbus.exceptions import NoSuchIdException
from pymodbus.framer import FramerRTU
from pymodbus.server import ModbusSerialServer
from pymodbus.server.requesthandler import ServerRequestHandler
from pymodbus.simulator import SimData, SimDevice

from . import registers as R

_LOG = logging.getLogger("semp.server")


class PollStats:
    """Counts read requests addressed to our slave id."""

    def __init__(self) -> None:
        self.last_poll: float | None = None   # wall time
        self.count = 0

    def hit(self) -> None:
        self.last_poll = time.time()
        self.count += 1


def _crc16(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


class BusStats:
    """Read requests (CRC-checked) seen on the bus, per slave id.

    Tells "no traffic at all" (wiring, baud rate, parity) apart from "traffic,
    but not for our address" (device ID / meter not set up on the inverter).

    Strictly passive: it works on its own copy of the received bytes and never
    touches the framing pymodbus uses to answer the inverter. (An earlier
    version changed how pymodbus looks for frame starts; that made it miss
    requests for our own ID now and then, which the inverter treats as a meter
    communication fault.)
    """

    MAX_BUFFER = 512

    def __init__(self) -> None:
        self.frames: dict[int, int] = {}
        self.last_frame: float | None = None
        self._buf = b""

    def seen(self, uid: int) -> None:
        self.frames[uid] = self.frames.get(uid, 0) + 1
        self.last_frame = time.time()

    def feed(self, data: bytes) -> None:
        """Find 8-byte read requests (function 3/4) with a valid CRC."""
        buf = (self._buf + data)[-self.MAX_BUFFER:]
        i = 0
        while i + 8 <= len(buf):
            frame = buf[i:i + 8]
            if frame[1] in (3, 4) and 0 < frame[0] < 248 and \
                    _crc16(frame[:6]) == frame[6] | (frame[7] << 8):
                self.seen(frame[0])
                i += 8
            else:
                i += 1
        self._buf = buf[i:]


class _SharedBusFramerRTU(FramerRTU):
    """RTU request framing for a bus shared with other devices.

    pymodbus' own ``FramerRTU`` drops the whole receive buffer at the first
    CRC mismatch. On a shared bus that mismatch is usually another device's
    response (e.g. the grid meter answering the inverter), and our request that
    follows in the same buffer would be dropped with it - the inverter then
    reports a meter communication fault. This framer instead moves on byte by
    byte to the next position that holds a complete frame with a valid CRC.
    """

    def decode(self, data: bytes) -> tuple[int, int, int, bytes]:
        data_len = len(data)
        for start in range(data_len - self.MIN_SIZE + 1):
            try:
                size = self.decoder.calculateRtuFrameSize(data[start:])
            except IndexError:  # length byte not received yet
                continue
            if not size or start + size > data_len:
                continue  # no request here, or not complete (yet)
            crc_start = start + size - 2
            crc = (data[crc_start] << 8) | data[crc_start + 1]
            if self.check_CRC(data[start:crc_start], crc):
                return start + size, data[start], 0, data[start + 1:crc_start]
        # Nothing complete: keep the tail, which may still become a request.
        return max(0, data_len - (self.MAX_SIZE - 1)), 0, 0, self.EMPTY


class _SniffingHandler(ServerRequestHandler):
    """Request handler that shows every received chunk to ``BusStats`` first.

    ``datagram_received`` gets each chunk exactly once, as read from the port,
    before pymodbus buffers and frames it; the bytes are passed on unchanged.
    """

    bus: BusStats

    def datagram_received(self, data: bytes, addr) -> None:
        try:
            self.bus.feed(bytes(data))
        except Exception:  # noqa: BLE001 - diagnostics must never break the server
            pass
        super().datagram_received(data, addr)


class MeterSlave:
    """Register image of one emulated meter (one Modbus device ID).

    Holding registers 0..65535, addressed as the inverter sends them (register
    ``R.BLOCK_BASIC`` = request address 1000). Input registers, coils and
    discrete inputs read as zero, like the original WattNode emulation.
    """

    SIZE = 65536
    _HOLDING_READ = (3, 23)
    _HOLDING_WRITE = (6, 16, 22, 23)

    def __init__(self, *, address: int, serial_number: int, ct_current: int,
                 ct_inverted: int = 0, phase_offset: int = 0):
        self.address = address
        self.stats = PollStats()
        self.registers = [0] * self.SIZE
        self.configure(serial_number=serial_number, ct_current=ct_current,
                       ct_inverted=ct_inverted, phase_offset=phase_offset)

    def _set(self, address: int, values: list[int]) -> None:
        self.registers[address:address + len(values)] = values

    def configure(self, *, serial_number: int, ct_current: int, ct_inverted: int = 0,
                  phase_offset: int = 0) -> None:
        # static blocks (our own writes don't count as polls)
        self._set(R.BLOCK_CONFIG, R.config_block(ct_current, ct_inverted, phase_offset))
        self._set(R.BLOCK_COMM, R.comm_block(self.address))
        self._set(R.BLOCK_INFO, R.info_block(serial_number))

    def publish(self, values: R.MeterValues) -> None:
        d = values.as_dict()
        self._set(R.BLOCK_BASIC, R.basic_block(d))
        self._set(R.BLOCK_EXTENDED, R.extended_block(d))

    # ------------------------------------------------ requests of the inverter
    def read(self, func_code: int, address: int, count: int) -> list[int] | list[bool] | ExcCodes:
        if address < 0 or address + count > self.SIZE:
            return ExcCodes.ILLEGAL_ADDRESS
        if func_code in self._HOLDING_READ:
            self.stats.hit()
            return self.registers[address:address + count]
        if func_code in self._HOLDING_WRITE:  # echo of a write
            return self.registers[address:address + count]
        if func_code == 4:
            return [0] * count
        if func_code in (1, 2):
            return [False] * count
        return ExcCodes.ILLEGAL_FUNCTION

    def write(self, func_code: int, address: int, values) -> ExcCodes | None:
        if func_code not in self._HOLDING_WRITE:
            return None  # coils: accepted and dropped
        values = [int(v) for v in values]
        if address < 0 or address + len(values) > self.SIZE:
            return ExcCodes.ILLEGAL_ADDRESS
        self._set(address, values)
        return None


class _Store:
    """Live datastore for pymodbus: the meters currently on this port.

    pymodbus asks it per request (``async_getValues``/``async_setValues``), so
    meters can be added and removed while the server runs. An unknown device
    id raises ``NoSuchIdException``; with ``ignore_missing_devices`` the server
    then stays silent, as other devices share the bus.
    """

    def __init__(self, slaves: dict[int, MeterSlave]):
        self.slaves = slaves

    def device_ids(self) -> list[int]:
        return list(self.slaves)

    def _slave(self, device_id: int) -> MeterSlave:
        slave = self.slaves.get(device_id)
        if slave is None:
            raise NoSuchIdException(f"device_id {device_id} is not emulated here")
        return slave

    async def async_getValues(self, device_id, func_code, address, count=1):  # noqa: N802 - pymodbus API
        return self._slave(device_id).read(func_code, address, count)

    async def async_setValues(self, device_id, func_code, address, values):  # noqa: N802 - pymodbus API
        return self._slave(device_id).write(func_code, address, values)


class _SerialServer(ModbusSerialServer):
    def __init__(self, *, store: _Store, bus: BusStats, **kwargs):
        # pymodbus insists on a SimDevice here; it is replaced by the live
        # store right away and never answers a request.
        super().__init__(SimDevice(id=247, simdata=SimData(0)), **kwargs)
        self.context = store
        self.framer = _SharedBusFramerRTU
        self._bus = bus

    def callback_new_connection(self):
        handler = _SniffingHandler(self, self.trace_packet, self.trace_pdu, self.trace_connect)
        handler.bus = self._bus
        return handler


class PortServer:
    """Modbus RTU slave on one serial port, answering for one or more meters."""

    def __init__(self, *, port: str, baudrate: int, parity: str):
        self.port = port
        self.baudrate = baudrate
        self.parity = parity
        self.bus = BusStats()
        self.slaves: dict[int, MeterSlave] = {}
        self.started = time.time()
        self._server: _SerialServer | None = None

    def add(self, slave: MeterSlave) -> None:
        self.slaves[slave.address] = slave  # live: the store looks the id up per request

    def remove(self, address: int) -> None:
        self.slaves.pop(address, None)

    @property
    def last_poll(self) -> float | None:
        return max((s.stats.last_poll for s in self.slaves.values() if s.stats.last_poll), default=None)

    async def serve(self) -> None:
        identity = ModbusDeviceIdentification()
        identity.VendorName = "ha-solaredge-meterproxy"
        identity.ProductName = "WattNode emulator"
        self._server = _SerialServer(
            store=_Store(self.slaves),
            bus=self.bus,
            identity=identity,
            port=self.port,
            baudrate=self.baudrate,
            parity=self.parity,
            bytesize=8,
            stopbits=1,
            timeout=0.1,
            # Shared bus (grid meter, battery, backup interface): never answer
            # for slave ids that are not ours and never react to broadcasts.
            ignore_missing_devices=True,
            broadcast_enable=False,
        )
        _LOG.info("Serving WattNode emulation on %s @ %d 8%s1, device id(s) %s", self.port, self.baudrate,
                  self.parity, ", ".join(str(a) for a in sorted(self.slaves)) or "-")
        await self._server.serve_forever()

    async def shutdown(self) -> None:
        if self._server:
            await self._server.shutdown()
