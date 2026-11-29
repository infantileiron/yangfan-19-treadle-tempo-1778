from collections import defaultdict

SHORT = "复核回程过短"
LONG = "复核阻力过大"
ROUTINE = "常规留档"


def score_rows(group, model, lower, upper):
    decisions = []
    for row in group.pending:
        reading = row["interval_s"]
        low_tail, high_tail, density = model.score(reading)
        if reading < lower:
            decision = SHORT
        elif reading > upper:
            decision = LONG
        else:
            decision = ROUTINE
        decisions.append({
            "sample_id": row["sample_id"],
            "press": group.press,
            "stock": group.stock,
            "interval_s": reading,
            "low_s": round(lower, 4),
            "high_s": round(upper, 4),
            "density_per_s": density,
            "tail_probability": min(low_tail, high_tail),
            "decision": decision,
        })
    return decisions


def make_worklist(result):
    grouped = defaultdict(list)
    for row in result["rows"]:
        if row["decision"] != ROUTINE:
            grouped[row["press"]].append(row)
    return [
        {"press": press, "queue": sorted(queue, key=lambda row: (row["tail_probability"], row["sample_id"]))}
        for press, queue in sorted(grouped.items())
    ]
