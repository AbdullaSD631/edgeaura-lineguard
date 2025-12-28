from __future__ import annotations

import argparse
import json
import time
from typing import Any, Dict

from core.config_loader import load_yaml, resolve_at_refs
from core.metrics_model import Metrics, PowerMetrics, TempMetrics, BusMetrics, ModbusMetrics, FWStatus, SecurityStatus
from core.rule_engine import RuleEngine
from sim.sim_sources import Scenario

# MQTT optional
from comm.mqtt_client import MqttPublisher


def iso_ts(unix_ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(unix_ts))


def build_telemetry(m: Metrics, health_state: str, health_reason: str) -> Dict[str, Any]:
    return {
        "device_id": m.device_id,
        "ts": iso_ts(m.ts),
        "power": {"v_in": m.power.v_in, "i_in": m.power.i_in, "p_in": m.power.p_in},
        "temps": {"board": m.temps.board, "ambient": m.temps.ambient},
        "bus": {
            "frames_per_sec": m.bus.frames_per_sec,
            "crc_error_rate": m.bus.crc_error_rate,
            "timeout_rate": m.bus.timeout_rate,
            "idle_duration_s": m.bus.idle_duration_s,
            "last_slave_id": m.bus.last_slave_id,
        },
        "modbus": {
            "slave_id": m.modbus.slave_id,
            "regs": m.modbus.regs,
        },
        "fw": {"version": m.fw.version, "build": m.fw.build},
        "health": {"state": health_state, "reason": health_reason},
    }


def event_to_json(e) -> Dict[str, Any]:
    return {
        "device_id": e.device_id,
        "ts": iso_ts(e.ts),
        "severity": e.severity.value,
        "code": e.code,
        "message": e.message,
        "context": e.context,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config/rules_config.yaml")
    ap.add_argument("--mqtt", action="store_true", help="Publish telemetry/events to MQTT")
    ap.add_argument("--broker", default="localhost")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--device-id", default=None)
    args = ap.parse_args()

    raw = load_yaml(args.config)
    cfg = resolve_at_refs(raw)

    device_id = args.device_id or cfg.get("device_id", "L1-DEVKIT-SIM-01")
    loop_hz = float(cfg.get("engine", {}).get("loop_hz", 1.0))
    loop_dt = 1.0 / max(loop_hz, 0.1)

    engine = RuleEngine(cfg)
    scenario = Scenario(seed=7)

    mqtt_pub = None
    if args.mqtt:
        mqtt_pub = MqttPublisher(broker=args.broker, port=args.port, client_id=f"lineguard-sim-{device_id}")
        mqtt_pub.connect()

    idle_counter = 0.0
    t = 0

    print("=== LineGuard L1 Simulation Started ===")
    print(f"device_id={device_id} loop_hz={loop_hz} mqtt={'ON' if mqtt_pub else 'OFF'}")

    while True:
        snap = scenario.step(t)

        # compute bus idle duration
        if snap.frames_per_sec == 0.0:
            idle_counter += loop_dt
        else:
            idle_counter = 0.0

        now = time.time()

        # Minimal simulated fw/security counters (you can expand later)
        fw = FWStatus(version="sim-0.1.0", build="2025-12-27", reboot_count_last_hour=0, last_ota_status=None)
        sec = SecurityStatus(auth_failures_10min=0, mqtt_reconnects_30min=0)

        metrics = Metrics(
            device_id=device_id,
            ts=now,
            power=PowerMetrics(v_in=float(snap.v_in), i_in=float(snap.i_in), p_in=float(snap.v_in * snap.i_in)),
            temps=TempMetrics(board=float(snap.board_temp), ambient=float(snap.ambient_temp)),
            bus=BusMetrics(
                frames_per_sec=float(snap.frames_per_sec),
                crc_error_rate=float(snap.crc_error_rate),
                timeout_rate=float(snap.timeout_rate),
                idle_duration_s=float(idle_counter),
                last_slave_id=int(snap.slave_id),
            ),
            modbus=ModbusMetrics(slave_id=int(snap.slave_id), regs=dict(snap.regs)),
            fw=fw,
            security=sec,
        )

        health, events = engine.evaluate(metrics)

        # Console output
        print(
            f"[t={t:03d}] health={health.state:<5} reason={health.reason:<16} "
            f"v_in={metrics.power.v_in:5.2f}V  board={metrics.temps.board:5.1f}C  "
            f"fps={metrics.bus.frames_per_sec:4.1f}  crc={metrics.bus.crc_error_rate:0.3f}  "
            f"idle={metrics.bus.idle_duration_s:4.1f}s"
        )
        for e in events:
            print(f"   -> {e.severity.value:<5} {e.code:<18} {e.message}")

        # MQTT publish
        if mqtt_pub:
            telem = build_telemetry(metrics, health.state, health.reason)
            topic_t = f"edgeaura/lineguard/{device_id}/telemetry"
            mqtt_pub.publish_json(topic_t, telem, qos=0, retain=False)

            topic_e = f"edgeaura/lineguard/{device_id}/events"
            for e in events:
                mqtt_pub.publish_json(topic_e, event_to_json(e), qos=0, retain=False)

        t += 1
        time.sleep(loop_dt)


if __name__ == "__main__":
    main()
