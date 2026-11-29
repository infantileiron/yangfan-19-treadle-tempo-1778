"""走时校正与单侧尾部判定的纯业务测试。"""
import math

import pytest

from src.business.algorithm import analyze
from src.business.bench import LONG, PENDING, ROUTINE, SHORT, make_worklist
from src.business.calibration import fit_calibrations
from src.business.editions import (
    all_conditions,
    assemble,
    calibration_summary,
    compute_condition,
    conditions_for_cycles,
)
from src.business.demo import demo_rows
from src.utils.csv_data import parse_csv, render_csv
from src.business.profile import PROFILE

ALPHA = 0.05
COLUMNS = PROFILE["columns"]
KEYS = [field["key"] for field in COLUMNS]


def parsed_demo():
    return parse_csv(render_csv(demo_rows(), KEYS), COLUMNS)


def test_calibration_recovers_injected_rate():
    rows = parsed_demo()
    calibrations = fit_calibrations(rows)
    # MQ-A 周期 1 注入比例约 1.04，周期 2 仅 1 对对照，不产出校正。
    c1 = calibrations[("MQ-A", "C1")]
    assert c1.pair_count == 3
    assert c1.rate == pytest.approx(1.04, abs=0.01)
    assert c1.rate_se > 0
    assert ("MQ-A", "C2") not in calibrations
    point, low, high = c1.correct(2.08)
    assert point == pytest.approx(2.0, abs=0.03)
    assert low < point < high


def test_analyze_flags_only_whole_range_on_one_tail():
    result = analyze(parsed_demo(), ALPHA)
    by_id = {row["sample_id"]: row for row in result["rows"]}

    a1 = by_id["MQ-A-P01"]
    assert a1["decision"] == SHORT
    assert a1["tail_probability"] <= ALPHA
    assert a1["range_high_s"] < a1["low_s"]
    assert a1["corrected_s"] == pytest.approx(0.48, abs=0.05)

    a3 = by_id["MQ-A-P03"]
    assert a3["decision"].startswith(PENDING)  # C2 缺对照
    assert a3["corrected_s"] is None and a3["density_per_s"] is None

    assert by_id["MQ-A-P02"]["decision"] == ROUTINE

    b3 = by_id["MQ-B-P03"]
    assert b3["decision"] == LONG
    assert b3["range_low_s"] > b3["high_s"]
    assert b3["corrected_s"] == pytest.approx(8.9, abs=0.2)

    worklist = make_worklist(result)
    queued = {row["sample_id"] for press in worklist["presses"] for row in press["queue"]}
    assert queued == {"MQ-A-P01", "MQ-B-P03"}
    pending_ids = {row["sample_id"] for row in worklist["pending_calibration"]}
    assert {"MQ-A-P03", "MQ-A-P04"} <= pending_ids


def test_calibration_range_crossing_tail_is_held():
    """构造比例误差极大的周期：点值出界但区间跨尾界，必须待校而非直接复核。"""
    rows = parsed_demo()
    # 给 MQ-A C2 再补一对噪声极大的对照，凑成 2 对但比例极不稳定。
    rows.append({
        "sample_id": "MQ-A-C2-R02", "press": "MQ-A", "battery_cycle": "C2",
        "stock": None, "split": "对照", "interval_s": 4.0, "stopwatch_s": 2.0,
    })
    result = analyze(rows, ALPHA)
    by_id = {row["sample_id"]: row for row in result["rows"]}
    held = by_id["MQ-A-P03"]
    assert held["decision"].startswith(PENDING)
    assert held["corrected_s"] is not None  # 有校正但证据不足
    assert held["range_low_s"] <= held["high_s"]


def test_baseline_requires_calibration():
    rows = [row for row in parsed_demo() if not (
        row["press"] == "MQ-A" and row["battery_cycle"] == "C1" and row["split"] == "对照"
    )]
    with pytest.raises(ValueError, match="对照"):
        analyze(rows, ALPHA)


def test_edition_affected_conditions_and_recompute():
    rows = parsed_demo()
    assert conditions_for_cycles(rows, ["C2"]) == [("MQ-A", "120g"), ("MQ-B", "260g")]
    assert all_conditions(rows) == [("MQ-A", "120g"), ("MQ-B", "260g")]

    # 初次全量：MQ-A 工况因 C2 缺对照，其待查节拍待校但拟合仍可建立。
    fragments = {}
    for condition in all_conditions(rows):
        fragment = compute_condition(rows, condition, ALPHA)
        fragments[f"{condition[0]}|{condition[1]}"] = fragment
    first = assemble(rows, ALPHA, list(fragments.values()))
    first_rows = {row["sample_id"]: row for row in first["rows"]}
    assert first_rows["MQ-A-P03"]["decision"].startswith(PENDING)
    assert first_rows["MQ-B-P03"]["decision"] == LONG
    untouched_fit = next(fit for fit in first["fits"] if fit["press"] == "MQ-B")

    # 晚到 MQ-A C2 对照：只重算 MQ-A 工况，MQ-B 片段原样沿用。
    backfilled = rows + [{
        "sample_id": "MQ-A-C2-R02", "press": "MQ-A", "battery_cycle": "C2",
        "stock": None, "split": "对照", "interval_s": 4.05, "stopwatch_s": 4.18,
    }, {
        "sample_id": "MQ-A-C2-R03", "press": "MQ-A", "battery_cycle": "C2",
        "stock": None, "split": "对照", "interval_s": 2.95, "stopwatch_s": 3.05,
    }]
    affected = conditions_for_cycles(backfilled, ["C2"])
    new_fragment = compute_condition(backfilled, ("MQ-A", "120g"), ALPHA)
    second = assemble(
        backfilled, ALPHA,
        [fragments["MQ-B|260g"], new_fragment], previous=first,
    )
    second_rows = {row["sample_id"]: row for row in second["rows"]}
    assert not second_rows["MQ-A-P03"]["decision"].startswith(PENDING)
    assert second_rows["MQ-A-P03"]["decision"] in {LONG, PENDING} or math.isfinite(second_rows["MQ-A-P03"]["density_per_s"])
    reused_fit = next(fit for fit in second["fits"] if fit["press"] == "MQ-B")
    assert reused_fit == untouched_fit
    assert ("MQ-A", "120g") in [tuple(item) for item in affected]


def test_calibration_summary_status():
    summary = calibration_summary(parsed_demo())
    status = {(item["press"], item["battery_cycle"]): item["status"] for item in summary}
    assert status[("MQ-A", "C1")] == "已校正"
    assert status[("MQ-A", "C2")] == "缺对照待校"
