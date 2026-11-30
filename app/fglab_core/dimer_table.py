"""Compact dimer energies and historical component tables."""
from pathlib import Path
import math

def energy_text(summary):
    value = (summary or {}).get('result', {}).get('total_kjmol')
    if value is None:
        return '—'
    value = float(value)
    if not math.isfinite(value):
        return '—'
    text = f'{value:.2f}'
    return text if len(text) <= 9 else f'{value:.2e}'
