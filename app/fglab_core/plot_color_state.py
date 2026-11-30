"""One transactional color state for a mappable and its color scales."""
from copy import deepcopy
import numpy as np

COLOR_KEYS = {'cmap', 'vmin', 'vmax', 'normalization', 'color_auto'}
RANGE_KEYS = COLOR_KEYS - {'cmap'}


def make_norm(properties, original):
    from matplotlib.colors import Normalize, LogNorm, SymLogNorm, TwoSlopeNorm
    from .plot_codec import restore_norm
    lo, hi = properties['vmin'], properties['vmax']
    if not np.isfinite([lo, hi]).all() or lo >= hi:
        raise ValueError('Цветовая шкала: минимум < максимума.')
    mode = properties['normalization']
    if mode == 'Исходное':
        record = deepcopy(original)
        if record.get('kind') == 'BoundaryNorm':
            boundaries = np.asarray(record['boundaries'], dtype=float)
            start, end = boundaries[0], boundaries[-1]
            if start != lo or end != hi:
                record['boundaries'] = (lo+(boundaries-start)/(end-start)*(hi-lo)).tolist()
        record.update(vmin=lo, vmax=hi)
        norm = restore_norm(record)
    elif mode == 'log':
        if lo <= 0:
            raise ValueError('Для log-нормирования минимум >0.')
        norm = LogNorm(lo, hi)
    elif mode == 'symlog':
        norm = SymLogNorm(original.get('linthresh', max(abs(lo), abs(hi))*1e-3),
                          linscale=original.get('linscale', 1),
                          base=original.get('base', 10), vmin=lo, vmax=hi)
    elif mode == 'centered':
        center = original.get('center', 0.)
        if not lo < center < hi:
            raise ValueError('Двухсторонняя шкала должна включать центр нормирования.')
        norm = TwoSlopeNorm(center, lo, hi)
    else:
        norm = Normalize(lo, hi)
    # Evaluate endpoints to validate the original norm as well (e.g. LogNorm).
    norm(np.asarray([lo, hi]))
    return norm


def synchronize(document, patches):
    """Expand a command before history capture; do not mutate artists or arrays."""
    inputs = deepcopy(patches)

    def properties(key):
        result = dict(document.objects[key].properties)
        result.update(patches.get(key, {}).get('properties', {}))
        return result

    def put(key, values):
        if key not in patches or patches[key] is not None:
            patches.setdefault(key, {}).setdefault('properties', {}).update(values)

    for key, patch in inputs.items():
        obj = document.objects.get(key)
        if obj is None or patch is None:
            continue
        changed = {k: v for k, v in patch.get('properties', {}).items() if k in COLOR_KEYS}
        if not changed:
            continue
        owner = document.objects.get(obj.data.get('mappable')) if obj.kind == 'colorbar' else obj
        if owner is None or 'cmap' not in owner.properties:
            continue
        state = properties(owner.id)
        state.update(changed)
        if {'vmin', 'vmax'} & changed.keys() and 'color_auto' not in changed:
            state['color_auto'] = False
        mode = state['normalization']
        original = owner.data.get('norm', {})
        log = mode == 'log' or mode == 'Исходное' and original.get('kind') == 'LogNorm'
        centered = mode == 'centered' or mode == 'Исходное' and original.get('kind') == 'TwoSlopeNorm'
        group = owner.data.get('norm_group', owner.id)
        peers = [o for o in document.objects.values() if o.kind != 'colorbar'
                 and 'cmap' in o.properties and o.data.get('norm_group', o.id) == group]
        # Switching to log can require a positive range. An explicitly invalid
        # manual limit is rejected instead of silently changing user input.
        derive = state.get('color_auto') or (log and state['vmin'] <= 0 and 'normalization' in changed
                                             and not {'vmin', 'vmax'} & changed.keys())
        if derive:
            bounds = []
            for peer in peers:
                if 'values' not in peer.data:
                    continue
                values = np.ma.asarray(document.values(peer.data['values'])).compressed()
                values = values[np.isfinite(values)]
                if log:
                    values = values[values > 0]
                if len(values):
                    bounds.append((float(values.min()), float(values.max())))
            if not bounds:
                raise ValueError('Нет конечных положительных значений для log-шкалы.' if log else 'Нет конечных значений для цветовой шкалы.')
            lo, hi = min(v[0] for v in bounds), max(v[1] for v in bounds)
            if centered:
                center = original.get('center', 0.)
                radius = max(abs(lo-center), abs(hi-center), 1e-12)
                lo, hi = center-radius, center+radius
            elif lo == hi:
                padding = max(abs(lo)*.05, 1e-12)
                lo, hi = (lo/1.05, hi*1.05) if log else (lo-padding, hi+padding)
            state.update(vmin=lo, vmax=hi)
        elif centered and 'normalization' in changed and not {'vmin', 'vmax'} & changed.keys():
            center = original.get('center', 0.)
            radius = max(abs(state['vmin']-center), abs(state['vmax']-center), 1e-12)
            state.update(vmin=center-radius, vmax=center+radius)
        make_norm(state, original)  # Validate before the atomic command is applied.
        # Palette belongs to each mappable. Norm/range belong to the shared norm.
        for peer in peers:
            values = {k: state[k] for k in RANGE_KEYS}
            if peer.id == owner.id:
                values['cmap'] = state['cmap']
            put(peer.id, values)
            for scale in document.objects.values():
                if scale.kind == 'colorbar' and scale.data.get('mappable') == peer.id:
                    put(scale.id, dict(values, cmap=state['cmap'] if peer.id == owner.id else properties(peer.id)['cmap']))
