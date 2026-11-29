from random import Random


def demo_rows():
    rng = Random(119250)
    rows = []
    for suffix, press, stock, scale, pending in (
        ("A", "MQ-T1", "120g", 0.32, (0.48, 2.50, 6.4, 3.01)),
        ("B", "MQ-T2", "260g", 0.54, (2.0, 4.12, 8.9, 5.24)),
    ):
        for prefix, split, count in (("B", "基准", 64), ("V", "复验", 24)):
            for index in range(count):
                rows.append(sample(suffix, prefix, index + 1, press, stock, split, rng.gammavariate(8.0, scale)))
        for index, interval in enumerate(pending, 1):
            rows.append(sample(suffix, "P", index, press, stock, "待查", interval))
    return rows


def sample(suffix, prefix, index, press, stock, split, interval):
    return {
        "sample_id": f"MQ-{suffix}-{prefix}{index:02}",
        "press": press, "stock": stock, "split": split, "interval_s": round(interval, 3),
    }
