import numpy as np
DEFAULT = {'kind': 'Карта', 'xscale': 'linear', 'yscale': 'linear', 'color_scale': 'linear', 'xmin': '', 'xmax': '', 'ymin': '', 'ymax': '', 'vmin': '', 'vmax': '', 'levels': '16', 'auto_peaks': True, 'atoms': True, 'gradient': 'Нет', 'vector_step': '7'}

def limits(values, packet, summary):
    a = np.asarray(values, float)
    finite = np.isfinite(a)
    mask = finite.copy()
    x = np.asarray(packet['axis_a'])
    if summary['field'] in ('density', 'kinetic_g', 'kinetic_k', 'laplacian', 'lagrangian', 'esp', 'promolecule', 'deformation') or summary.get('overlay') in ('density', 'kinetic_g', 'kinetic_k', 'laplacian', 'lagrangian', 'esp', 'promolecule', 'deformation'):
        atoms = np.asarray(summary['geometry_a']) - packet['origin_a']
        uv = np.column_stack((atoms @ packet['u'], atoms @ packet['v']))
        normal = np.cross(packet['u'], packet['v'])
        height = abs(atoms @ normal)
        for (u, v), h in zip(uv, height):
            if h < 0.35:
                mask &= (x[:, None] - u) ** 2 + (x[None, :] - v) ** 2 + h * h > 0.35 ** 2
    sample = a[mask]
    if sample.size < max(8, int(finite.sum() * 0.05)):
        sample = a[finite]
    if not sample.size:
        return (0.0, 1.0)
    low = float(np.percentile(sample, 0.5))
    high = float(np.percentile(sample, 99.5))
    if np.min(sample) >= 0:
        low = 0.0
    if high <= low:
        high = low + max(abs(low) * 0.01, 1e-12)
    return (low, high)

def number(options, key, default):
    try:
        value = float(str(options.get(key, '')).replace(',', '.'))
    except ValueError:
        return default
    return value if np.isfinite(value) else default
