"""复核清单版本的纯业务计算。

晚到对照只重算含该电池周期节拍的工况；未受影响工况沿用上一版的拟合与
待查判定。所有受影响工况算齐后才合成完整结果交回服务层换版。
"""
from .algorithm import analyze
from .bench import PENDING, ROUTINE
from .calibration import fit_calibrations


def conditions_for_cycles(rows, cycles, press_cycle_pairs=None):
    """返回节拍记录落在给定电池周期内的工况键。

    对照记录本身不归属工况。press_cycle_pairs 给出新到记录的（压机, 周期）
    范围，避免不同压机使用同名周期号时被一并计入。
    """
    cycles = set(cycles)
    pairs = set(press_cycle_pairs) if press_cycle_pairs else None
    touched = set()
    for row in rows:
        if row["split"] == "对照" or not row.get("stock"):
            continue
        if row["battery_cycle"] not in cycles:
            continue
        if pairs is not None and (row["press"], row["battery_cycle"]) not in pairs:
            continue
        touched.add((row["press"], row["stock"]))
    return sorted(touched)


def all_conditions(rows):
    return conditions_for_cycles(rows, {row["battery_cycle"] for row in rows})


def compute_condition(rows, condition, parameter):
    """计算单个工况的拟合、待查判定与该工况涉及的周期校正片段。"""
    press, stock = condition
    scoped = [
        row for row in rows
        if row["split"] == "对照"
        or (row.get("stock") and row["press"] == press and row["stock"] == stock)
    ]
    result = analyze(scoped, parameter)
    fit = next(item for item in result["fits"] if item["press"] == press and item["stock"] == stock)
    condition_rows = [row for row in result["rows"] if row["press"] == press and row["stock"] == stock]
    return {
        "key": [press, stock],
        "rows": condition_rows,
        "fit": fit,
        "calibrations": fit["calibrations"],
    }


def assemble(rows, parameter, fragments, previous=None):
    """把本版各工况片段与上一版未受影响部分合成为完整结果。

    fragments 为 compute_condition 产出的片段列表。
    """
    recomputed_keys = {tuple(item["key"]) for item in fragments}
    new_rows, new_fits, new_calibrations = [], [], []
    for fragment in fragments:
        new_rows.extend(fragment["rows"])
        new_fits.append(fragment["fit"])
        new_calibrations.extend(fragment["calibrations"])

    if previous:
        prev_rows = [row for row in previous["rows"] if (row["press"], row["stock"]) not in recomputed_keys]
        prev_fits = [fit for fit in previous["fits"] if (fit["press"], fit["stock"]) not in recomputed_keys]
        prev_calibrations = [
            item for item in previous.get("calibrations", [])
            if (item["press"], item["battery_cycle"]) not in {
                (cal["press"], cal["battery_cycle"]) for cal in new_calibrations
            }
        ]
    else:
        prev_rows, prev_fits, prev_calibrations = [], [], []

    all_rows = prev_rows + new_rows
    all_fits = prev_fits + new_fits
    all_calibrations = prev_calibrations + new_calibrations
    all_rows.sort(key=lambda row: (
        row["decision"] == ROUTINE, row["decision"].startswith(PENDING),
        row["tail_probability"] is None, row["tail_probability"], row["sample_id"],
    ))
    all_fits.sort(key=lambda fit: (fit["press"], fit["stock"]))
    flagged = sum(
        row["decision"] != ROUTINE and not row["decision"].startswith(PENDING) for row in all_rows
    )
    pending = sum(row["decision"].startswith(PENDING) for row in all_rows)
    ks_values = [fit["ks_distance"] for fit in all_fits]
    metrics = [
        {"label": "工况数", "value": len(all_fits)},
        {"label": "电池周期校正数", "value": len(all_calibrations)},
        {"label": "独立复验平均 KS 距离", "value": round(sum(ks_values) / len(ks_values), 4) if ks_values else 0},
        {"label": "台架复核条数", "value": flagged},
        {"label": "待校条数", "value": pending},
    ]
    return {
        "summary": f"{len(all_fits)} 个工况、{len(all_rows)} 条待查节拍，{flagged} 条送台架复核，{pending} 条待校。",
        "rows": all_rows,
        "fits": all_fits,
        "calibrations": all_calibrations,
        "metrics": metrics,
        "notes": [
            "走时比例按电池周期由同段计时器与秒表读数估计，校正值=计时值/比例，区间由比例标准误差传播。",
            "待查节拍的校正区间整体越过尾界才送复核；跨尾界或缺少对照的节拍标记待校，补齐对照后随版本重算。",
            "晚到对照只重算含该周期节拍的工况，其余工况沿用上一版结果；全部算齐后整体换版。",
        ],
    }


def calibration_summary(rows):
    """供接口展示每个电池周期的对照对数与校正状态。"""
    calibrations = fit_calibrations(rows)
    cycles = sorted({(row["press"], row["battery_cycle"]) for row in rows})
    summary = []
    for press, cycle in cycles:
        calibration = calibrations.get((press, cycle))
        pair_count = sum(
            1 for row in rows
            if row["split"] == "对照" and row["press"] == press and row["battery_cycle"] == cycle
        )
        summary.append({
            "press": press, "battery_cycle": cycle, "pair_count": pair_count,
            "status": "已校正" if calibration else "缺对照待校",
            "rate": round(calibration.rate, 6) if calibration else None,
            "rate_se": round(calibration.rate_se, 6) if calibration else None,
        })
    return summary
