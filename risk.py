"""Simulation-only risk controls. No order execution or account access."""
import math
import os
from datetime import datetime, timezone

DAILY_LOSS_LIMIT = 1.0
MAX_OPEN = 2
MAX_EXPOSURE = 10.0
MAX_POSITION = 5.0
TOTAL_CAPITAL = 20.0

def day_of(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).date().isoformat()

def rollover(s, timestamp):
    day = day_of(timestamp)
    if s.get("risk_day") != day:
        s["risk_day"] = day
        s["gross_daily_loss"] = 0.0

def record_exit(s, pnl, timestamp):
    rollover(s,timestamp)
    if not math.isfinite(pnl):
        raise ValueError("invalid P/L")
    s["gross_daily_loss"] += max(0.0,-pnl)

def allow_entry(s, pair, size, planned_loss, timestamp, stop_loss_estimate):
    rollover(s,timestamp)
    if os.getenv("PAUSE_ENTRIES","").strip().lower() in {"1","true","yes"}:
        return False, "entries paused"
    if not all(math.isfinite(v) for v in (size, planned_loss, s["cash"], s["gross_daily_loss"])):
        return False, "invalid numeric risk input"
    if not 0 < size <= MAX_POSITION or planned_loss <= 0:
        return False, "position size or risk invalid"
    if pair in s["positions"] or len(s["positions"]) >= MAX_OPEN:
        return False, "duplicate or maximum open positions"
    exposure = sum(p.get("cost",MAX_POSITION) for p in s["positions"].values())
    open_risk = sum(max(0.0,stop_loss_estimate(p)) for p in s["positions"].values())
    if not math.isfinite(exposure) or not math.isfinite(open_risk):
        return False, "invalid existing exposure"
    if s["cash"] < size or exposure+size > MAX_EXPOSURE or exposure+size > TOTAL_CAPITAL:
        return False, "insufficient cash or exposure limit"
    if s["gross_daily_loss"] + open_risk + planned_loss > DAILY_LOSS_LIMIT + 1e-9:
        return False, "daily loss budget"
    return True, "risk checks passed"
