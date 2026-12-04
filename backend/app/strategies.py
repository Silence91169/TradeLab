"""A strategy returns four boolean series: long entry/exit and short entry/exit."""
"""A strategy returns four boolean series: long entry/exit and short entry/exit.

The ideas themselves live in library.py as data. This module checks settings, runs ideas and
custom rules, and returns the lines to draw on the chart.
"""
import numpy as np
import pandas as pd

from . import indicators as ind
from .indicators import crossed_above, crossed_below  # noqa: F401  (kept for older imports)
from .library import FILTERS, IDEAS

IDEA = {i.id: i for i in IDEAS}
# id -> (label, function, defaults): the shape older code and tests use
REGISTRY = {i.id: (i.label or i.name, i.fn, i.defaults) for i in IDEAS}


def check(strategy: str, p: dict) -> None:
    """Reject settings that cannot mean anything, with a message saying what to change."""
    idea = IDEA[strategy]
    for k, v in p.items():
        if k in idea.params and v > idea.params[k].hi:
            raise ValueError(f"{k} must be {idea.params[k].hi:g} or less")
    for a, b, message, *_ in idea.order:
        if p[a] >= p[b]:
            raise ValueError(message)
    for k, v in p.items():
        info = idea.params.get(k)
        if info and ((info.under is not None and v >= info.under) or (info.over is not None and v <= info.over)):
            raise ValueError(idea.levels_message or f"{info.label} must be "
                             + (f"below {info.under:g}" if info.under is not None else f"above {info.over:g}"))
    idea.rule(p)


OPERANDS = ["close", "open", "high", "low", "volume", "vwap", "ema", "sma", "rsi", "atr", "value"]
OPERATORS = [">", "<", "crosses_above", "crosses_below"]


def _num(value, name: str, kind=float):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    try:
        f = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number") from None
    if not np.isfinite(f):
        raise ValueError(f"{name} must be a normal number")
    if kind is int and not f.is_integer():
        raise ValueError(f"{name} must be a whole number")
    return kind(f)


def operand(df, spec: dict) -> pd.Series:
    if not isinstance(spec, dict):
        raise ValueError("Each side of a condition must be an object with a type")
    kind = spec.get("type")
    n = 14
    if kind in ("ema", "sma", "rsi", "atr"):
        n = _num(spec["period"] if "period" in spec else 14, "Period", int)  # missing = 14, empty = error
        if n < 1:
            raise ValueError("Period must be at least 1")
        if n > 500:
            raise ValueError("Period must be 500 or less")
    if kind in ("close", "open", "high", "low", "volume"):
        return df[kind]
    if kind == "value":
        return pd.Series(_num(spec.get("value", 0), "Value"), index=df.index)
    if kind == "vwap":
        return ind.vwap(df)
    if kind == "atr":
        return ind.atr(df, n)
    if kind in ("ema", "sma", "rsi"):
        return getattr(ind, kind)(df.close, n)
    raise ValueError(f"Unknown operand: {kind}")


def rules(df, conditions: list[dict]) -> pd.Series:
    """All conditions must be true. An empty list never fires. No eval() anywhere."""
    if not conditions:
        return pd.Series(False, index=df.index)
    if not isinstance(conditions, list):
        raise ValueError("Conditions must be a list")
    out = pd.Series(True, index=df.index)
    for c in conditions:
        if not isinstance(c, dict) or not {"left", "op", "right"} <= set(c):
            raise ValueError("Each condition needs a left side, a comparison and a right side")
        a, b, op = operand(df, c["left"]), operand(df, c["right"]), c["op"]
        if op == ">":
            out &= a > b
        elif op == "<":
            out &= a < b
        elif op == "crosses_above":
            out &= crossed_above(a, b)
        elif op == "crosses_below":
            out &= crossed_below(a, b)
        else:
            raise ValueError(f"Unknown operator: {op}")
    return out


def resolve(strategy: str, params: dict | None) -> dict:
    """Defaults filled in, numbers checked, or a ValueError that says what to change."""
    if strategy not in IDEA:
        raise ValueError(f"Unknown strategy: {strategy}")
    idea = IDEA[strategy]
    label, defaults = REGISTRY[strategy][0], idea.defaults
    params = params or {}
    if not isinstance(params, dict):
        raise ValueError("Strategy settings must be an object")
    unknown = sorted(set(params) - set(defaults))
    if unknown:
        raise ValueError(f"{label} has no setting called {', '.join(unknown)}. Use: {', '.join(defaults)}")
    p = {k: _num(params[k] if params.get(k) is not None else v, k, type(v)) for k, v in defaults.items()}
    if any(v <= 0 for v in p.values()):
        raise ValueError(f"{label} settings must be more than 0")
    check(strategy, p)
    return p


def is_daily(df: pd.DataFrame) -> bool:
    return len(df) > 1 and df.ts.diff().median() >= pd.Timedelta(hours=20)


def check_filters(filters, daily: bool = False) -> list[dict]:
    """Filters with defaults filled in, or a ValueError that says what to change."""
    if filters is None:
        return []
    if not isinstance(filters, list):
        raise ValueError("Filters must be a list")
    if len(filters) > 5:
        raise ValueError("Use at most 5 filters")
    out, seen = [], set()
    for f in filters:
        if not isinstance(f, dict) or f.get("type") not in FILTERS:
            raise ValueError(f"Unknown filter. Use one of: {', '.join(FILTERS)}")
        spec = FILTERS[f["type"]]
        if spec.id in seen:
            raise ValueError(f"The filter '{spec.name}' is in the list twice")
        seen.add(spec.id)
        unknown = sorted(set(f) - {"type"} - set(spec.params))
        if unknown:
            raise ValueError(f"The filter '{spec.name}' has no setting called {', '.join(unknown)}")
        p = {}
        for k, info in spec.params.items():
            v = _num(f[k] if f.get(k) is not None else info.default, info.label, type(info.default))
            if spec.id == "time" and v == 0 and k == "start":
                p[k] = v  # 0 = right at the open
                continue
            if v <= 0 or v > info.hi:
                raise ValueError(f"{info.label} in '{spec.name}' must be more than 0 and at most {info.hi:g}")
            p[k] = v
        if spec.id == "time" and p["start"] >= p["end"]:
            raise ValueError("In the time window, the start must be before the end")
        if spec.intraday_only and daily:
            raise ValueError(f"The filter '{spec.name}' needs intraday candles, not daily ones")
        out.append({"type": spec.id, **p})
    return out


def apply_filters(df, out, filters):
    le, lx, se, sx = out
    for f in filters:
        long_ok, short_ok = FILTERS[f["type"]].fn(df, f)
        le, se = le & long_ok.fillna(False), se & short_ok.fillna(False)
    return le, lx, se, sx


def signals(df: pd.DataFrame, strategy: str, params: dict | None = None, custom: dict | None = None,
            filters: list | None = None):
    flt = check_filters(filters, is_daily(df))
    if strategy == "custom":
        custom = custom or {}
        if not isinstance(custom, dict):
            raise ValueError("Custom rules must be an object")
        out = [rules(df, custom.get(k) or []) for k in ("long_entry", "long_exit", "short_entry", "short_exit")]
    else:
        p = resolve(strategy, params)
        out = IDEA[strategy].fn(df, p)
    out = [pd.Series(s, index=df.index).astype("boolean").fillna(False).astype(bool) for s in out]
    if flt:
        out = apply_filters(df, out, flt)
    return [np.asarray(s, dtype=bool) for s in out]


def _custom_lines(df, custom: dict) -> list:
    seen, out = set(), []
    for group in (custom or {}).values():
        for c in group or []:
            for side in (c.get("left"), c.get("right")):
                if not isinstance(side, dict):
                    continue
                kind, n = side.get("type"), side.get("period", 14)
                key = (kind, n if kind in ("ema", "sma") else None)
                if key in seen or kind not in ("ema", "sma", "vwap"):
                    continue
                seen.add(key)
                label = "Day’s average price (VWAP)" if kind == "vwap" else \
                    f"{'Average' if kind == 'ema' else 'Simple average'} of {n} candles"
                out.append((label, operand(df, side)))
    return out


def lines(df: pd.DataFrame, strategy: str, params: dict | None = None, custom: dict | None = None) -> list:
    """The lines that belong to this strategy and its settings, to draw on the price chart."""
    if strategy == "custom":
        return _custom_lines(df, custom)
    return IDEA[strategy].lines(df, resolve(strategy, params))
