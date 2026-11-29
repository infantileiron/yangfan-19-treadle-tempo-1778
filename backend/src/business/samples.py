from collections import defaultdict
from dataclasses import dataclass, field

from .calibration import calibrate_row, fit_calibrations


@dataclass(frozen=True)
class Samples:
    press: str
    stock: str
    baseline: tuple[float, ...]
    retest: tuple[float, ...]
    pending: tuple[dict, ...]
    cycles: tuple[str, ...]
    uncalibrated_cycles: tuple[str, ...]
    calibrations: dict = field(default_factory=dict)


def _corrected_values(rows, calibrations):
    """返回（校正点值列表, 缺对照无法校正的行）。"""
    values, skipped = [], []
    for row in rows:
        corrected = calibrate_row(row, calibrations)
        if corrected is None:
            skipped.append(row)
        else:
            values.append(corrected[0])
    return tuple(values), tuple(skipped)


def partition(rows):
    calibrations = fit_calibrations(rows)
    groups = defaultdict(lambda: {"对照": [], "基准": [], "复验": [], "待查": []})
    for row in rows:
        groups[(row["press"], row["stock"])][row["split"]].append(row)
    if not groups or len(groups) > 30:
        raise ValueError("本次须提供 1 至 30 个压机纸厚工况。")

    batches = []
    for (press, stock), parts in sorted(groups.items(), key=lambda item: (item[0][0], item[0][1] or "")):
        if not parts["基准"] and not parts["待查"] and not parts["复验"]:
            # 仅含对照的（压机, 空纸厚档）分组不构成工况。
            continue
        if not parts["基准"] or not parts["复验"] or not parts["待查"]:
            raise ValueError(f"{press} {stock} 至少需要 30 条基准、12 条复验及 1 条待查。")
        cycles = tuple(sorted({row["battery_cycle"] for row in (
            parts["基准"] + parts["复验"] + parts["待查"]
        )}))
        uncalibrated = tuple(sorted(
            cycle for cycle in cycles if (press, cycle) not in calibrations
        ))
        group_calibrations = {
            cycle: calibrations[(press, cycle)].as_dict()
            for cycle in cycles if (press, cycle) in calibrations
        }
        # 缺对照周期的基准/复验无法校正，不参与拟合；样本量按校正后口径核验。
        reference, skipped_baseline = _corrected_values(parts["基准"], calibrations)
        retest, _skipped_retest = _corrected_values(parts["复验"], calibrations)
        if len(reference) < 30 or len(retest) < 12:
            raise ValueError(
                f"{press} {stock} 校正后的基准不足 30 条或复验不足 12 条"
                f"（基准 {len(reference)} 条、复验 {len(retest)} 条），请补齐电池周期对照记录。"
            )
        if max(reference) - min(reference) < 0.01:
            raise ValueError(f"{press} {stock} 的基准间隔变化太小，无法稳定拟合 Gamma 密度。")
        pending = []
        for row in parts["待查"]:
            pending.append({**row, "correction": calibrate_row(row, calibrations)})
        batches.append(Samples(
            press, stock, reference, retest, tuple(pending),
            cycles, uncalibrated, group_calibrations,
        ))
    if not batches:
        raise ValueError("本次须提供 1 至 30 个压机纸厚工况。")
    return batches
