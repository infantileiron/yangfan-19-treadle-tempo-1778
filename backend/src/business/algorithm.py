from statistics import fmean

from .bench import PENDING, ROUTINE, score_rows
from .density import Density
from .holdout import check
from .samples import partition


def analyze(rows, parameter):
    output = []
    fits = []
    calibrations = []
    for group in partition(rows):
        model = Density.fit(group.baseline)
        lower, upper = model.bounds(parameter)
        output.extend(score_rows(group, model, lower, upper))
        fits.append({
            "press": group.press, "stock": group.stock,
            "baseline_count": len(group.baseline), "shape": round(model.shape, 6),
            "scale_s": round(model.scale, 6), "low_s": round(lower, 4), "high_s": round(upper, 4),
            "battery_cycles": list(group.cycles),
            "calibrations": list(group.calibrations.values()),
            **check(group.retest, model, lower, upper),
        })
        calibrations.extend(group.calibrations.values())
    output.sort(key=lambda row: (
        row["decision"] == ROUTINE, row["decision"].startswith(PENDING),
        row["tail_probability"] is None, row["tail_probability"], row["sample_id"],
    ))
    flagged = sum(row["decision"] != ROUTINE and not row["decision"].startswith(PENDING) for row in output)
    pending = sum(row["decision"].startswith(PENDING) for row in output)
    return {
        "summary": (
            f"{len(fits)} 个工况、{len(output)} 条待查节拍，{flagged} 条送台架复核"
            + (f"，{pending} 条缺有效校对待校。" if pending else "。")
        ),
        "rows": output,
        "fits": fits,
        "calibrations": calibrations,
        "metrics": [
            {"label": "工况数", "value": len(fits)},
            {"label": "电池周期校正数", "value": len(calibrations)},
            {"label": "独立复验平均 KS 距离", "value": round(fmean(fit["ks_distance"] for fit in fits), 4)},
            {"label": "台架复核条数", "value": flagged},
            {"label": "待校条数", "value": pending},
        ],
        "notes": [
            "走时比例按电池周期由同段计时器与秒表读数估计，校正值=计时值/比例，区间由比例标准误差传播。",
            "KS 距离用于描述拟合与复验分布的最大累计差，越小越接近。",
            "待查节拍的校正区间整体越过尾界才送复核；跨尾界或缺少对照的节拍标记待校，补齐对照后随版本重算。",
            "同一节拍可能受试工步变化影响，最终以人工台架重测结果定性。",
        ],
    }
