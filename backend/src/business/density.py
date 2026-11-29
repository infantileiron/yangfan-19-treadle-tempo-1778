from dataclasses import dataclass

import numpy as np
from scipy.stats import gamma


@dataclass(frozen=True)
class Density:
    shape: float
    scale: float

    @classmethod
    def fit(cls, readings):
        try:
            shape, _, scale = gamma.fit(readings, floc=0)
        except (RuntimeError, ValueError) as exc:
            raise ValueError("压印节拍参数估计失败，请核对输入分布。") from exc
        if not np.isfinite([shape, scale]).all() or min(shape, scale) <= 0:
            raise ValueError("压印节拍拟合得到无效参数，请补充具有波动的基准记录。")
        return cls(float(shape), float(scale))

    def bounds(self, alpha):
        lower, upper = gamma.ppf([alpha, 1 - alpha], self.shape, scale=self.scale)
        return float(lower), float(upper)

    def score(self, reading):
        low = gamma.cdf(reading, self.shape, scale=self.scale)
        high = gamma.sf(reading, self.shape, scale=self.scale)
        density = gamma.pdf(reading, self.shape, scale=self.scale)
        return float(low), float(high), float(density)
