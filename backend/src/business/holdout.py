import numpy as np
from scipy.stats import gamma


def check(readings, model, lower, upper):
    ordered = np.sort(readings)
    expected = gamma.cdf(ordered, model.shape, scale=model.scale)
    empirical_after = np.arange(1, len(ordered) + 1) / len(ordered)
    empirical_before = empirical_after - 1 / len(ordered)
    distance = max((empirical_after - expected).max(), (expected - empirical_before).max())
    excluded = ((ordered < lower) | (ordered > upper)).sum()
    return {
        "retest_count": len(ordered),
        "ks_distance": round(float(distance), 4),
        "observed_tail_share": round(float(excluded / len(ordered)), 4),
    }
