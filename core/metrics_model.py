from __future__ import annotations
from dataclasses import dataclass, field
from typing import Dict, Optional


@dataclass
class PowerMetrics:
    v_in: float
    i_in: float
    p_in: float


@dataclass
class TempMetrics:
    board: float
    ambient: float


@dataclass
class BusMetrics:
    frames_per_sec: float
    crc_error_rate: float
    timeout_rate: float
    idle_duration_s: float = 0.0
    last_slave_id: Optional[int] = None


@dataclass
class ModbusMetrics:
    slave_id: Optional[int] = None
    regs: Dict[str, float] = field(default_factory=dict)


@dataclass
class FWStatus:
    version: str = "sim-0.1.0"
    build: str = ""
    reboot_count_last_hour: int = 0
    last_ota_status: Optional[str] = None


@dataclass
class SecurityStatus:
    auth_failures_10min: int = 0
    mqtt_reconnects_30min: int = 0


@dataclass
class Metrics:
    device_id: str
    ts: float  # unix timestamp
    power: PowerMetrics
    temps: TempMetrics
    bus: BusMetrics
    modbus: ModbusMetrics
    fw: FWStatus = field(default_factory=FWStatus)
    security: SecurityStatus = field(default_factory=SecurityStatus)
