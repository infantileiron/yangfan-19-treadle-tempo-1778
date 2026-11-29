from collections import defaultdict
from dataclasses import dataclass


@dataclass(frozen=True)
class Samples:
    press: str
    stock: str
    baseline: tuple[float, ...]
    retest: tuple[float, ...]
    pending: tuple[dict, ...]


def partition(rows):
    groups = defaultdict(lambda: {"基准": [], "复验": [], "待查": []})
    for row in rows:
        groups[(row["press"], row["stock"])][row["split"]].append(row)
    if not groups or len(groups) > 30:
        raise ValueError("本次须提供 1 至 30 个压机纸厚工况。")

    batches = []
    for (press, stock), parts in sorted(groups.items()):
        reference = tuple(row["interval_s"] for row in parts["基准"])
        retest = tuple(row["interval_s"] for row in parts["复验"])
        pending = tuple(parts["待查"])
        if len(reference) < 30 or len(retest) < 12 or not pending:
            raise ValueError(f"{press} {stock} 至少需要 30 条基准、12 条复验及 1 条待查。")
        if max(reference) - min(reference) < 0.01:
            raise ValueError(f"{press} {stock} 的基准间隔变化太小，无法稳定拟合 Gamma 密度。")
        batches.append(Samples(press, stock, reference, retest, pending))
    return batches
