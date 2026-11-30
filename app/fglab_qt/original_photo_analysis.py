# Generated native scientific bodies. Rebuild with extract_photo_analysis.py.
import numpy as np
from fglab_core.models import InputError
from fglab_core.orca_esd import transform

class OriginalPhotoAnalysis:

    def draw_vibronic(self):
        if self.closed:
            return
        kinds = self.available_kinds if self.kind.get() == 'both' else [self.kind.get()]
        self.figure.clear()
        self.visible = []
        for j, kind in enumerate(kinds):
            ax = self.figure.add_subplot(len(kinds), 1, j + 1)
            unit = self.unit.get()
            component = self.component.get()
            has_total = any((r.get('total') for r, a in self.curves if r['kind'] == kind))
            chosen = [(r, a) for r, a in self.curves if r['kind'] == kind and (r.get('total') or self.roots.get() or (not has_total))]
            aggregate = any((r.get('sum') for r, a in chosen))
            for r, a in chosen:
                if aggregate and r.get('total') and (not r.get('sum')) and (not self.roots.get()):
                    continue
                if component not in r['columns']:
                    continue
                x, y = transform(a[:, 0], a[:, r['columns'].index(component)], unit, density=kind in ('fluor', 'phosp'))
                if self.normalize.get() and np.max(abs(y)):
                    y = y / np.max(abs(y))
                ax.plot(x, y, label=r['label'] + ' ' + component, linewidth=1.3)
                self.visible.append((kind, r['label'], x, y))
            for o in self.overlays:
                if o.get('kind', kind) != kind:
                    continue
                if not self.normalize.get() and o.get('normalized'):
                    continue
                x, y = transform(o['x'], o['y'], unit, density=o.get('density', False))
                if self.normalize.get() and np.max(abs(y)):
                    y = y / np.max(abs(y))
                ax.plot(x, y, label=o['label'], alpha=0.65)
            if self.vertical.get() and kind == 'abs':
                states = self.data.get('vertical_states', [])
                if states:
                    from fglab_core.uv_spectrum import curve
                    x, y = curve(states, float(self.data['settings'].get('broadening_ev', 0.15)), unit={'WN': 'cm⁻¹', 'EV': 'eV', 'NM': 'nm'}[unit])
                    if self.normalize.get() and np.max(abs(y)):
                        y = y / np.max(abs(y))
                    ax.plot(x, y, '--', label='Вертикальный TD · Gaussian', alpha=0.7)
            # Short vertical labels fit even when absorption and emission
            # share a short window. Keep the full intensity units above each pane.
            from matplotlib.ticker import MaxNLocator
            ax.yaxis.set_major_locator(MaxNLocator(nbins=3))
            title={'abs': 'Поглощение', 'fluor': 'Флуоресценция', 'phosp': 'Фосфоресценция'}.get(kind,kind)
            normalized=self.normalize.get()
            quantity='I / Imax' if normalized else 'ε, L mol⁻¹ cm⁻¹' if kind=='abs' else 'отн. плотность'
            ax.set_title(title+' · '+quantity,fontsize=10,loc='left')
            ax.set(xlabel={'WN': 'Волновое число / см⁻¹', 'EV': 'Энергия / эВ', 'NM': 'Длина волны / нм'}[unit])
            if ax.lines:
                ax.legend(fontsize=7, loc='best')
        if len(kinds)>1:
            # Common abscissa; leave each pane its own ticks and use one label.
            for ax in self.figure.axes[:-1]:ax.set_xlabel('')
        self.figure.set_layout_engine('constrained')
        self.canvas.draw_idle()

def compare_geometries(study, g1, g2, cancel):
    from fglab_core.normal_modes import align, huang_rhys
    from fglab_core.orca_output import read_hessian
    from fglab_core.excited_state_optimization import coordinate_changes
    import gemmi
    masses = np.array([gemmi.Element(e).weight for e in g1['elements']])
    r1, r2 = (np.array(g1['xyz_a']), np.array(g2['xyz_a']))
    aligned = align(r2, r1, masses)
    out = {'rmsd_a': float(np.sqrt(np.average(np.sum((aligned - r1) ** 2, axis=1), weights=masses))), 'coordinate_changes': coordinate_changes(g1['elements'], r1, aligned)}
    f = []
    for g in (g1, g2):
        row = next((st['frequencies'][g['id']] for st in study['states'].values() if g['id'] in st['frequencies']), None)
        f.append(read_hessian(row['path']) if row else None)
    if all((v is not None for v in f)):
        h1, h2 = f
        if not np.allclose(h1['masses_u'], h2['masses_u']):
            raise InputError('Различные изотопные массы: сравнение мод не определено.')
        from fglab_core.geometry_memory import require_memory
        require_memory(h1['q'].shape[1] * h2['q'].shape[1] * 24, 'Сравнение нормальных мод')
        ca = np.average(r2, axis=0, weights=masses)
        cb = np.average(r1, axis=0, weights=masses)
        u, _, v = np.linalg.svd((r2 - ca).T @ (masses[:, None] * (r1 - cb)))
        rot = u @ np.diag([1, 1, np.linalg.det(u @ v)]) @ v
        q2 = np.einsum('aim,ij->ajm', h2['q'].reshape(-1, 3, h2['q'].shape[1]), rot).reshape(3 * len(masses), -1)
        out['overlap'] = q2.T @ h1['q']
        out['frequencies_1_cm1'] = h1['frequencies_cm1'].tolist()
        out['frequencies_2_cm1'] = h2['frequencies_cm1'].tolist()
        if np.all(h1['frequencies_cm1'] >= 0):
            out['huang_rhys_1'] = huang_rhys(h1, aligned)
    return out
