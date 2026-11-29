from random import Random

from src.business.calibration import CALIBRATION_SPLIT


def demo_rows():
    """构造带电池周期走时漂移的演示数据。

    两台压机各有两个电池周期：周期 1 走时偏快（比例 >1）、周期 2 偏慢，
    每个周期配 3 对同段计时/秒表对照。MQ-A-P04 所在的 MQ-A 周期 2 故意
    只给 1 对对照，使其进入待校列表，用于演示缺对照口径。
    """
    rng = Random(119250)
    rows = []
    specs = (
        ("A", "MQ-A", "120g", 0.32, (0.48, 2.50, 6.4, 3.01), (1.04, 0.97), (3, 1)),
        ("B", "MQ-B", "260g", 0.54, (2.6, 4.12, 8.9, 5.24), (1.03, 0.96), (3, 3)),
    )
    for suffix, press, stock, scale, pending_intervals, rates, pair_counts in specs:
        for cycle_index, (rate, pair_count) in enumerate(zip(rates, pair_counts), start=1):
            cycle = f"C{cycle_index}"
            rows.extend(_comparisons(suffix, press, cycle, rate, pair_count, rng))
            for prefix, split, count in (("B", "基准", 32), ("V", "复验", 12)):
                for index in range(count):
                    true_interval = rng.gammavariate(8.0, scale)
                    rows.append(_sample(
                        suffix, prefix, _seq(cycle_index, index, count), press, stock,
                        cycle, split, true_interval * rate, None,
                    ))
        for index, interval in enumerate(pending_intervals, start=1):
            # 前两条待查属于周期 1，后两条属于周期 2。
            cycle_index = 1 if index <= 2 else 2
            rate = rates[cycle_index - 1]
            rows.append(_sample(
                suffix, "P", index, press, stock, f"C{cycle_index}", "待查",
                round(interval * rate, 3), None,
            ))
    return rows


def _seq(cycle_index, index, count):
    return (cycle_index - 1) * count + index + 1


def _comparisons(suffix, press, cycle, rate, pair_count, rng):
    rows = []
    for index in range(1, pair_count + 1):
        stopwatch = round(2.0 + rng.random() * 3.0, 3)
        timer = round(stopwatch * rate * (1 + rng.uniform(-0.004, 0.004)), 3)
        rows.append({
            "sample_id": f"MQ-{suffix}-{cycle}-R{index:02}",
            "press": press, "battery_cycle": cycle, "stock": None,
            "split": CALIBRATION_SPLIT, "interval_s": timer, "stopwatch_s": stopwatch,
        })
    return rows


def _sample(suffix, prefix, index, press, stock, cycle, split, interval, stopwatch):
    return {
        "sample_id": f"MQ-{suffix}-{prefix}{index:02}",
        "press": press, "battery_cycle": cycle, "stock": stock,
        "split": split, "interval_s": round(interval, 3), "stopwatch_s": stopwatch,
    }
