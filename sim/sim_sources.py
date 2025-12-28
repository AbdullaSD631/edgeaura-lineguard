from __future__ import annotations
import math
import random
from dataclasses import dataclass
from typing import Dict, Any


@dataclass
class SimSnapshot:
    # power
    v_in: float
    i_in: float

    # temps
    board_temp: float
    ambient_temp: float

    # bus
    frames_per_sec: float
    crc_error_rate: float
    timeout_rate: float

    # modbus regs
    slave_id: int
    regs: Dict[str, float]


class Scenario:
    """
    Generates repeatable "lab demo" scenarios:
      - power sag (t=20..35)
      - bus idle (t=40..55)
      - noisy bus (t=60..80)
      - modbus out-of-range (t=90..110)
      - fast temp rise / over-temp (t=120..)
    """

    def __init__(self, seed: int = 7):
        random.seed(seed)

    def step(self, t: int) -> SimSnapshot:
        # base signals
        v_in = 24.0 + 0.2 * math.sin(t / 10.0)
        i_in = 0.18 + 0.02 * math.sin(t / 7.0)
        ambient = 32.0 + 0.5 * math.sin(t / 15.0)

        board = 40.0 + 2.0 * math.sin(t / 8.0) + 0.2 * random.random()

        fps = 12.0
        crc = 0.01
        tout = 0.01

        slave_id = 3
        regs = {
            "V_RMS": 229.0 + 1.0 * math.sin(t / 12.0),
            "I_RMS": 4.2 + 0.2 * math.sin(t / 9.0),
            "P_ACTIVE": 900.0 + 50.0 * math.sin(t / 11.0),
        }

        # Scenario A: power sag
        if 20 <= t <= 35:
            v_in = 18.5 + 0.2 * math.sin(t)
            i_in = 0.22

        # Scenario B: bus idle
        if 40 <= t <= 55:
            fps = 0.0

        # Scenario C: noisy bus
        if 60 <= t <= 80:
            crc = 0.12 + 0.02 * random.random()
            tout = 0.06 + 0.01 * random.random()

        # Scenario D: Modbus out-of-range
        if 90 <= t <= 110:
            regs["V_RMS"] = 270.0  # > max 260
            regs["I_RMS"] = 11.0   # > max 10

        # Scenario E: temperature runaway
        if t >= 120:
            # ramp board temperature upwards
            board = min(90.0, board + (t - 120) * 0.8)

        # Add one spike event
        if t == 75:
            regs["P_ACTIVE"] += 1200.0  # spike

        return SimSnapshot(
            v_in=v_in,
            i_in=i_in,
            board_temp=board,
            ambient_temp=ambient,
            frames_per_sec=fps,
            crc_error_rate=crc,
            timeout_rate=tout,
            slave_id=slave_id,
            regs=regs,
        )
