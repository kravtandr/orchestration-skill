"""Rates in percentage points per day. Never fit a line through a reset."""

import math


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def forecast(samples, now, reset, remaining, reserve):
    points = {t: u for t, u in samples if number(t) and 0 <= t <= now and number(u) and 0 <= u <= 100}
    series = []
    for t, used in sorted(points.items()):
        if series and used < series[-1][1]:
            series.clear()
        series.append((t, used))
    out = dict(
        n=len(series),
        usable=None,
        budget_per_day=None,
        burn_per_day=None,
        days_to_reserve=None,
        risk="unknown",
    )
    if not number(remaining) or not 0 <= remaining <= 100:
        return out
    usable = max(0, remaining - reserve)
    out.update(usable=round(usable, 3))
    if not number(reset) or reset <= now:
        return out
    days = (reset - now) / 86400
    out.update(budget_per_day=round(usable / days, 3))
    if usable == 0:
        out.update(risk="reserve", days_to_reserve=0)
    if len(series) >= 2 and series[-1][0] - series[0][0] >= 3600:
        burn = (series[-1][1] - series[0][1]) * 86400 / (series[-1][0] - series[0][0])
        out["burn_per_day"] = round(burn, 3)
        if usable:
            out["risk"] = "fast" if burn * days > usable else "safe"
            out["days_to_reserve"] = round(usable / burn, 3) if burn else None
    return out
