"""Toolkit-independent preparation of aggregate and network scene layers."""
def show_sites(preview, sites, preserve=False, weights=None):
    import numpy as np
    from matplotlib.colors import to_hex
    from matplotlib import colormaps
    from .docking import Molecule, find_bonds
    elements = []
    xyz = []
    bonds = []
    groups = {}
    colors = []
    offset = 0
    for i, s in enumerate(sites):
        e = s['elements']
        x = np.asarray(s['xyz_a'])
        bonds.extend((find_bonds(e, x) + offset).tolist())
        groups[f'Молекула {i + 1}'] = list(range(offset, offset + len(e)))
        offset += len(e)
        elements += e
        xyz.extend(x)
        if weights is not None:
            colors.extend([to_hex(colormaps['viridis'](float(weights[i]) / max(float(max(weights)), 1e-12)))] * len(e))
    preview.atom_colors = colors or None
    preview.molecule_style = 'ball_stick'
    preview.show(Molecule(elements, np.asarray(xyz), 'Кристалл', ''), preserve_view=preserve, bonds=np.asarray(bonds, int).reshape(-1, 2), groups=groups)

def lines(preview, segments, colors, widths, labels=None):
    import numpy as np
    from matplotlib.colors import to_rgba
    from .view_layers import sync_layers
    preview.extra_world_lines = (np.asarray(segments, float).reshape(-1, 2, 3), np.array([to_rgba(c) for c in colors]).reshape(-1, 4), np.asarray(widths, float))
    preview.extra_world_labels = labels or []
    sync_layers(preview)
