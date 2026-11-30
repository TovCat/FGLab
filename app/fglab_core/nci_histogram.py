"""NCI/IRI/DORI histogram over bounded input chunks."""
import numpy as np

def histogram(x, y, limits, bins=220, mask=None):
    x = np.asarray(x).reshape(-1)
    y = np.asarray(y).reshape(-1)
    mask = np.asarray(mask).reshape(-1) if mask is not None else None
    counts = np.zeros((bins, bins), np.int64)
    if x.shape != y.shape:
        raise ValueError('Поля для диаграммы должны иметь одинаковую сетку.')
    for start in range(0, len(x), 65536):
        a = x[start:start + 65536]
        b = y[start:start + 65536]
        valid = np.isfinite(a) & np.isfinite(b)
        if mask is not None:
            valid &= mask[start:start + 65536]
        h, xe, ye = np.histogram2d(a[valid], b[valid], bins=bins, range=limits)
        counts += h.astype(np.int64)
    return (counts, np.linspace(*limits[0], bins + 1), np.linspace(*limits[1], bins + 1))
