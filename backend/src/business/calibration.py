"""电池周期走时校正。

换电池后每台计时器在一个电池周期内保持相对稳定的走时比例。用同一段计时
读数与秒表读数的配对，按周期估计走时比例 r = 计时器/秒表 及其标准误差，再把
该周期内的计时间隔还原到秒表口径，并给出由比例误差传播得到的校正区间。
"""
from dataclasses import dataclass
from statistics import fmean, stdev

CALIBRATION_SPLIT = "对照"
MIN_PAIRS = 2
CALIBRATED = "已校正"
UNCALIBRATED = "缺对照待校"


@dataclass(frozen=True)
class Calibration:
    press: str
    cycle: str
    pair_count: int
    rate: float          # 计时器秒数 / 秒表秒数
    rate_se: float       # 比例均值的标准误差

    @property
    def key(self):
        return self.press, self.cycle

    def correct(self, timer_interval):
        """返回（校正点值, 校正区间下限, 校正区间上限）。"""
        point = timer_interval / self.rate
        low = timer_interval / (self.rate + self.rate_se)
        high = timer_interval / max(self.rate - self.rate_se, 1e-9)
        return point, low, high

    def as_dict(self):
        return {
            "press": self.press, "battery_cycle": self.cycle,
            "pair_count": self.pair_count, "rate": round(self.rate, 6),
            "rate_se": round(self.rate_se, 6),
        }


def fit_calibrations(rows, min_pairs=MIN_PAIRS):
    """从对照记录按（压机, 电池周期）拟合走时比例。

    对照行必须同时带计时器读数 interval_s 与秒表读数 stopwatch_s。
    每个周期至少 min_pairs 对才能给出误差估计；不足的周期不产出校正，
    其节拍在后续判定中标为待校。
    """
    pairs = {}
    for row in rows:
        if row["split"] != CALIBRATION_SPLIT:
            continue
        if row.get("stopwatch_s") is None:
            raise ValueError(f"对照记录 {row['sample_id']} 缺少同段秒表读数 stopwatch_s。")
        if row["stopwatch_s"] <= 0:
            raise ValueError(f"对照记录 {row['sample_id']} 的秒表读数必须为正数。")
        pairs.setdefault((row["press"], row["battery_cycle"]), []).append(
            (row["interval_s"], row["stopwatch_s"])
        )

    calibrations = {}
    for (press, cycle), readings in sorted(pairs.items()):
        if len(readings) < min_pairs:
            # 样本不足以估计误差：不提供校正，由待校流程暴露缺对照。
            continue
        ratios = [timer / stopwatch for timer, stopwatch in readings]
        rate = fmean(ratios)
        if rate <= 0:
            raise ValueError(f"{press} 电池周期 {cycle} 的走时比例异常，无法校正。")
        rate_se = stdev(ratios) / (len(ratios) ** 0.5)
        calibrations[(press, cycle)] = Calibration(press, cycle, len(readings), rate, rate_se)
    return calibrations


def calibrate_row(row, calibrations):
    """校正单条记录，返回点值、区间与校正状态。"""
    calibration = calibrations.get((row["press"], row["battery_cycle"]))
    if calibration is None:
        return None
    point, low, high = calibration.correct(row["interval_s"])
    return point, low, high, calibration
