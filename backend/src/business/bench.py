from collections import defaultdict

from .calibration import UNCALIBRATED

SHORT = "复核回程过短"
LONG = "复核阻力过大"
ROUTINE = "常规留档"
PENDING = "待校"
BORDERLINE = "待校：校正区间跨尾界"


def score_rows(group, model, lower, upper):
    decisions = []
    for row in group.pending:
        reading = row["interval_s"]
        correction = row["correction"]
        if correction is None:
            decisions.append(_unscored(row, group, lower, upper, UNCALIBRATED))
            continue
        point, range_low, range_high, _calibration = correction
        low_tail, high_tail, density = model.score(point)
        # 校正区间整体落在同一侧尾部才进入复核清单。
        if range_high < lower:
            decision = SHORT
        elif range_low > upper:
            decision = LONG
        elif point < lower or point > upper:
            # 点值出界但误差区间跨过尾界，证据不足，转人工补对照。
            decision = BORDERLINE
        else:
            decision = ROUTINE
        decisions.append({
            "sample_id": row["sample_id"],
            "press": group.press,
            "stock": group.stock,
            "battery_cycle": row["battery_cycle"],
            "interval_s": reading,
            "corrected_s": round(point, 4),
            "range_low_s": round(range_low, 4),
            "range_high_s": round(range_high, 4),
            "low_s": round(lower, 4),
            "high_s": round(upper, 4),
            "density_per_s": density,
            "tail_probability": min(low_tail, high_tail),
            "decision": decision,
        })
    return decisions


def _unscored(row, group, lower, upper, reason):
    return {
        "sample_id": row["sample_id"],
        "press": group.press,
        "stock": group.stock,
        "battery_cycle": row["battery_cycle"],
        "interval_s": row["interval_s"],
        "corrected_s": None,
        "range_low_s": None,
        "range_high_s": None,
        "low_s": round(lower, 4),
        "high_s": round(upper, 4),
        "density_per_s": None,
        "tail_probability": None,
        "decision": f"{PENDING}：{reason}",
    }


def make_worklist(result):
    grouped = defaultdict(list)
    pending = []
    for row in result["rows"]:
        if row["decision"].startswith(PENDING):
            pending.append(row)
        elif row["decision"] != ROUTINE:
            grouped[row["press"]].append(row)
    presses = [
        {"press": press, "queue": sorted(queue, key=lambda row: (row["tail_probability"], row["sample_id"]))}
        for press, queue in sorted(grouped.items())
    ]
    return {
        "presses": presses,
        "pending_calibration": sorted(pending, key=lambda row: (row["press"], row["sample_id"])),
    }
