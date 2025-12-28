from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple
from collections import deque

from core.metrics_model import Metrics


class Severity(str, Enum):
    INFO = "INFO"
    WARN = "WARN"
    ALERT = "ALERT"


@dataclass
class Event:
    device_id: str
    ts: float
    severity: Severity
    code: str
    message: str
    context: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Health:
    state: str = "OK"
    reason: str = "normal"


class RuleEngine:
    """
    Rules-as-data engine.

    Supported `kind`s:
      - threshold_under_duration
      - threshold_over_duration
      - threshold_over_instant
      - threshold_over_window
      - slope_over_window
      - simple_threshold
      - modbus_reg_range
      - modbus_reg_stuck
      - modbus_reg_spike
    """

    def __init__(self, cfg: Dict[str, Any]):
        self.cfg = cfg
        self.rules: List[Dict[str, Any]] = cfg.get("rules", [])
        self._state: Dict[str, Any] = {}

        # registry
        self._handlers = {
            "threshold_under_duration": self._handle_threshold_under_duration,
            "threshold_over_duration": self._handle_threshold_over_duration,
            "threshold_over_instant": self._handle_threshold_over_instant,
            "threshold_over_window": self._handle_threshold_over_window,
            "slope_over_window": self._handle_slope_over_window,
            "simple_threshold": self._handle_simple_threshold,
            "modbus_reg_range": self._handle_modbus_reg_range,
            "modbus_reg_stuck": self._handle_modbus_reg_stuck,
            "modbus_reg_spike": self._handle_modbus_reg_spike,
        }

    # ---------------- Public API ----------------

    def evaluate(self, metrics: Metrics) -> Tuple[Health, List[Event]]:
        events: List[Event] = []

        for rule in self.rules:
            if not rule.get("enabled", True):
                continue

            kind = rule.get("kind")
            handler = self._handlers.get(kind)
            if handler is None:
                continue

            evs = handler(rule, metrics)
            if evs:
                events.extend(evs)

        health = self._aggregate_health(events)
        return health, events

    # ---------------- Helpers ----------------

    def _aggregate_health(self, events: List[Event]) -> Health:
        if not events:
            return Health(state="OK", reason="normal")

        # highest severity wins
        sev_order = {Severity.INFO: 0, Severity.WARN: 1, Severity.ALERT: 2}
        top = max(events, key=lambda e: sev_order[e.severity])

        state = "OK"
        if top.severity == Severity.WARN:
            state = "WARN"
        elif top.severity == Severity.ALERT:
            state = "ALERT"

        return Health(state=state, reason=top.code)

    def _get_value(self, metrics: Metrics, source: str) -> Any:
        """
        Dot-path on Metrics object, e.g. "power.v_in", "temps.board"
        """
        cur: Any = metrics
        for part in source.split("."):
            cur = getattr(cur, part)
        return cur

    def _fmt_msg(self, template: str, **kwargs) -> str:
        try:
            return template.format(**kwargs)
        except Exception:
            return template

    def _sev(self, s: str) -> Severity:
        try:
            return Severity(s)
        except Exception:
            return Severity.WARN

    # ---------------- Generic Rule Kinds ----------------

    def _handle_threshold_under_duration(self, rule: Dict[str, Any], m: Metrics) -> List[Event]:
        code = rule["code"]
        params = rule.get("params", {})
        min_value = float(params["min_value"])
        duration_s = float(params["duration_s"])
        template = params.get("message", "{code} triggered")

        value = float(self._get_value(m, rule["source"]))
        st = self._state.setdefault(code, {"start_ts": None})

        if value < min_value:
            if st["start_ts"] is None:
                st["start_ts"] = m.ts
        else:
            st["start_ts"] = None

        if st["start_ts"] is None:
            return []

        elapsed = m.ts - st["start_ts"]
        if elapsed >= duration_s:
            msg = self._fmt_msg(template, code=code, value=value, min_value=min_value, duration_s=duration_s)
            return [Event(
                device_id=m.device_id,
                ts=m.ts,
                severity=self._sev(rule.get("severity", "ALERT")),
                code=code,
                message=msg,
                context={"value": value, "min_value": min_value, "duration_s": round(elapsed, 2)}
            )]
        return []

    def _handle_threshold_over_duration(self, rule: Dict[str, Any], m: Metrics) -> List[Event]:
        code = rule["code"]
        params = rule.get("params", {})
        max_value = float(params["max_value"])
        duration_s = float(params["duration_s"])
        template = params.get("message", "{code} triggered")

        value = float(self._get_value(m, rule["source"]))
        st = self._state.setdefault(code, {"start_ts": None})

        if value > max_value:
            if st["start_ts"] is None:
                st["start_ts"] = m.ts
        else:
            st["start_ts"] = None

        if st["start_ts"] is None:
            return []

        elapsed = m.ts - st["start_ts"]
        if elapsed >= duration_s:
            msg = self._fmt_msg(template, code=code, value=value, max_value=max_value, duration_s=duration_s)
            return [Event(
                device_id=m.device_id,
                ts=m.ts,
                severity=self._sev(rule.get("severity", "WARN")),
                code=code,
                message=msg,
                context={"value": value, "max_value": max_value, "duration_s": round(elapsed, 2)}
            )]
        return []

    def _handle_threshold_over_instant(self, rule: Dict[str, Any], m: Metrics) -> List[Event]:
        code = rule["code"]
        params = rule.get("params", {})
        max_value = float(params["max_value"])
        template = params.get("message", "{code} triggered")

        value = float(self._get_value(m, rule["source"]))
        if value > max_value:
            msg = self._fmt_msg(template, code=code, value=value, max_value=max_value)
            return [Event(
                device_id=m.device_id,
                ts=m.ts,
                severity=self._sev(rule.get("severity", "WARN")),
                code=code,
                message=msg,
                context={"value": value, "max_value": max_value}
            )]
        return []

    def _handle_threshold_over_window(self, rule: Dict[str, Any], m: Metrics) -> List[Event]:
        code = rule["code"]
        params = rule.get("params", {})
        max_value = float(params["max_value"])
        window_s = float(params.get("window_s", 60.0))
        alert_factor = float(params.get("alert_factor", 0.0))
        template = params.get("message", "{code} triggered")

        value = float(self._get_value(m, rule["source"]))

        st = self._state.setdefault(code, {"hist": deque(maxlen=1000)})
        hist: deque = st["hist"]
        hist.append((m.ts, value))

        # trim old
        while hist and (m.ts - hist[0][0]) > window_s:
            hist.popleft()

        # Use average over window for stability
        vals = [v for _, v in hist]
        if not vals:
            return []

        avg = sum(vals) / len(vals)
        if avg > max_value:
            sev = self._sev(rule.get("severity", "WARN"))
            if alert_factor > 0 and avg > (alert_factor * max_value):
                sev = Severity.ALERT

            msg = self._fmt_msg(template, code=code, value=round(avg, 4), max_value=max_value)
            return [Event(
                device_id=m.device_id,
                ts=m.ts,
                severity=sev,
                code=code,
                message=msg,
                context={"avg_value": avg, "max_value": max_value, "window_s": window_s, "samples": len(vals)}
            )]
        return []

    def _handle_slope_over_window(self, rule: Dict[str, Any], m: Metrics) -> List[Event]:
        code = rule["code"]
        params = rule.get("params", {})
        window_s = float(params["window_s"])
        max_delta = float(params["max_delta"])
        template = params.get("message", "{code} triggered")

        value = float(self._get_value(m, rule["source"]))

        st = self._state.setdefault(code, {"hist": deque(maxlen=2000)})
        hist: deque = st["hist"]
        hist.append((m.ts, value))

        # find oldest sample within window boundary
        # Ensure we have a sample at least window_s old
        oldest = None
        for ts, val in hist:
            if (m.ts - ts) >= window_s:
                oldest = (ts, val)
                break

        if oldest is None:
            return []

        dt = m.ts - oldest[0]
        delta = value - oldest[1]
        if delta > max_delta:
            msg = self._fmt_msg(template, code=code, delta=round(delta, 2), window_s=int(dt))
            return [Event(
                device_id=m.device_id,
                ts=m.ts,
                severity=self._sev(rule.get("severity", "WARN")),
                code=code,
                message=msg,
                context={"delta": delta, "window_s": dt, "old": oldest[1], "new": value}
            )]
        return []

    def _handle_simple_threshold(self, rule: Dict[str, Any], m: Metrics) -> List[Event]:
        code = rule["code"]
        params = rule.get("params", {})
        max_value = float(params["max_value"])
        template = params.get("message", "{code} triggered")

        value = float(self._get_value(m, rule["source"]))
        if value > max_value:
            msg = self._fmt_msg(template, code=code, value=value, max_value=max_value)
            return [Event(
                device_id=m.device_id,
                ts=m.ts,
                severity=self._sev(rule.get("severity", "WARN")),
                code=code,
                message=msg,
                context={"value": value, "max_value": max_value}
            )]
        return []

    # ---------------- Modbus Kinds ----------------

    def _handle_modbus_reg_range(self, rule: Dict[str, Any], m: Metrics) -> List[Event]:
        code = rule["code"]
        params = rule.get("params", {})
        regs_cfg = params["regs_config_path"]  # dict: reg -> {min,max}
        regs = m.modbus.regs or {}
        events: List[Event] = []

        for reg, bounds in regs_cfg.items():
            if reg not in regs:
                continue
            val = float(regs[reg])
            rmin = float(bounds.get("min", -1e99))
            rmax = float(bounds.get("max", 1e99))
            if val < rmin or val > rmax:
                msg = f"{reg} out of range: {val} not in [{rmin},{rmax}]"
                events.append(Event(
                    device_id=m.device_id,
                    ts=m.ts,
                    severity=self._sev(rule.get("severity", "ALERT")),
                    code=code,
                    message=msg,
                    context={"reg": reg, "value": val, "min": rmin, "max": rmax, "slave_id": m.modbus.slave_id}
                ))
        return events

    def _handle_modbus_reg_stuck(self, rule: Dict[str, Any], m: Metrics) -> List[Event]:
        """
        Detects registers not changing beyond epsilon for duration_s.
        """
        code = rule["code"]
        params = rule.get("params", {})
        epsilon = float(params["epsilon"])
        duration_s = float(params["duration_s"])
        regs = m.modbus.regs or {}

        st = self._state.setdefault(code, {"per_reg": {}})  # reg -> state
        per_reg: Dict[str, Any] = st["per_reg"]
        events: List[Event] = []

        for reg, val in regs.items():
            rstate = per_reg.setdefault(reg, {"last_val": val, "last_change_ts": m.ts})
            if abs(float(val) - float(rstate["last_val"])) > epsilon:
                rstate["last_val"] = float(val)
                rstate["last_change_ts"] = m.ts
                continue

            stuck_for = m.ts - rstate["last_change_ts"]
            if stuck_for >= duration_s:
                msg = f"{reg} stuck for {stuck_for:.0f}s (ε={epsilon})"
                events.append(Event(
                    device_id=m.device_id,
                    ts=m.ts,
                    severity=self._sev(rule.get("severity", "WARN")),
                    code=code,
                    message=msg,
                    context={"reg": reg, "value": float(val), "stuck_for_s": round(stuck_for, 2), "epsilon": epsilon}
                ))

        return events

    def _handle_modbus_reg_spike(self, rule: Dict[str, Any], m: Metrics) -> List[Event]:
        """
        Detects instant jumps above per-reg spike thresholds.
        """
        code = rule["code"]
        params = rule.get("params", {})
        thresholds: Dict[str, float] = params.get("spike_thresholds", {})
        regs = m.modbus.regs or {}

        st = self._state.setdefault(code, {"last": {}})
        last: Dict[str, float] = st["last"]
        events: List[Event] = []

        for reg, val in regs.items():
            if reg not in thresholds:
                # only track the ones we care about
                last[reg] = float(val)
                continue

            prev = last.get(reg, float(val))
            curr = float(val)
            last[reg] = curr

            th = float(thresholds[reg])
            if abs(curr - prev) > th:
                msg = f"{reg} spike: {prev:.2f} -> {curr:.2f} (th={th})"
                events.append(Event(
                    device_id=m.device_id,
                    ts=m.ts,
                    severity=self._sev(rule.get("severity", "WARN")),
                    code=code,
                    message=msg,
                    context={"reg": reg, "prev": prev, "current": curr, "threshold": th}
                ))

        return events
