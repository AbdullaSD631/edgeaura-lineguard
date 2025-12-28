from __future__ import annotations
import copy
from typing import Any, Dict
import yaml


def load_yaml(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def resolve_at_refs(raw_cfg: Dict[str, Any]) -> Dict[str, Any]:
    """
    Replace strings like "@power.v_in_min" with actual values from config.
    This is done for rule params, so runtime is fast and simple.
    """
    cfg = copy.deepcopy(raw_cfg)

    domain_cfg = {
        k: v for k, v in cfg.items()
        if k not in ("device_id", "engine", "rules")
    }

    def lookup(path: str):
        # path is like "power.v_in_min"
        cur: Any = domain_cfg
        for part in path.split("."):
            cur = cur[part]
        return cur

    def resolve(obj: Any):
        if isinstance(obj, str) and obj.startswith("@"):
            return lookup(obj[1:])
        if isinstance(obj, dict):
            return {k: resolve(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [resolve(x) for x in obj]
        return obj

    # resolve only inside rules[*].params
    resolved_rules = []
    for rule in cfg.get("rules", []):
        r = copy.deepcopy(rule)
        r["params"] = resolve(r.get("params", {}))
        resolved_rules.append(r)

    cfg["rules"] = resolved_rules
    return cfg
