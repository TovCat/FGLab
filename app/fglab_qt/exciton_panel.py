"""Explicit native Qt exciton controller with the unchanged scientific contracts."""
from .file_dialogs import get_open_file_name
from pathlib import Path
import json
import numpy as np
from PySide6.QtWidgets import QFileDialog
from shiboken6 import isValid
from .research_panel import ResearchPanel
from .message_boxes import MessageBox
from fglab_core.research_scene import show_sites,lines

class ExcitonPanel(ResearchPanel):
    kind='exciton';title='Экситоны';result_format='FGLab-exciton'
    defaults = {'mode': 'Модель', 'functional': 'B3LYP/G', 'basis': 'def2-svp', 'tda': 'TDA', 'nroots': 8, 'root': 1, 'central': 1, 'cluster_radius_a': 15, 'neighbor_radius_a': 15, 'coupling': 'point', 'epsilon_opt': 1, 'dipole_length_a': 3, 'extended_cutoff_a': 12, 'line_shape': 'gaussian', 'linewidth_ev': 0.1, 'polarization': 'isotropic', 'spectral_unit': 'eV', 'disorder_mev': 0, 'disorder_samples': 1, 'disorder_equivalent': 'independent', 'seed': 2026, 'rate_model': 'marcus', 'temperature_k': 300, 'lambda_exciton_ev': 0.2, 'overlap_sigma_ev': 0.1, 'stokes_shift_ev': 0.2, 'trajectories': 128, 'time_ps': 100, 'max_events': 1000000, 'start_site': 1, 'initial': 'site', 'kr_s1': 0, 'knr_s1': 0, 'kq_s1': 0, 'transport_disorder_mev': 0, 'transport_supercell': '2 2 2'}
    def __init__(self,parent,services):
        super().__init__(parent,services);self.type_states={};self.selected_roots={};self.site_shifts={};self.transition_data={};self._states=self._spectrum=self._transport=None;self.selected_state=0;self._animation=None
        from .exciton_studio import ExcitonStudio
        self.studio=ExcitonStudio(self);self.ready=True;self.table.recordSelected.connect(self.table_pick);self.table.recordActivated.connect(self.state_pick);self.preview.set_picking(True)
        from fglab_core.client_routes import schedule_exciton
        for key in ('root','central','cluster_radius_a','neighbor_radius_a','coupling','epsilon_opt','dipole_length_a','extended_cutoff_a','line_shape','linewidth_ev','polarization','disorder_mev','disorder_samples','disorder_equivalent','seed','rate_model','temperature_k','lambda_exciton_ev','overlap_sigma_ev','stokes_shift_ev','transport_disorder_mev','transport_supercell'):self.values[key].changed.connect(lambda *unused:schedule_exciton(self))
    def types_dialog(self):return self.studio.states()
    def import_transition(self):
        file=get_open_file_name(self,'Проверенные переходные данные JSON','','Переходные заряды / TrESP JSON (*.json)')[0]
        if not file:return
        def load():
            data=json.loads(Path(file).read_text(encoding='utf8'))
            if data.get('format')!='FGLab-transition-charges':raise ValueError('Нужен FGLab-transition-charges: molecules по индексам с 0, kind=transition_charges/tresp (charges_e) или transition_esp (points_a, potential_au); root, provenance, elements, geometry_a. Данные основного состояния не подходят.')
            self.transition_data=data['molecules'];self.note('Переходные данные загружены. Перед использованием будут проверены корень, геометрия, нейтральность и восстановленный диполь.')
        self.guarded('Переходные заряды',load)

    def inspect_result(self, c):
        import gemmi
        self.type_states = {str(i): self.type_states.get(str(i), {'charge': 0, 'multiplicity': 2 if sum((gemmi.Element(e).atomic_number for e in s.elements)) % 2 else 1}) for i, s in enumerate(c.species)}
        self.note(f'{c.spacegroup}\n{len(c.species)} независимых молекул / {len(c.instances)} сайтов ячейки.\nУточните заряды, мультиплетность и корни до запуска.\n' + '\n'.join(c.warnings))
        sites = [{'elements': c.species[m.species].elements, 'xyz_a': m.xyz.tolist()} for m in c.instances]
        show_sites(self.preview, sites)
        self.studio.changed()

    def settings(self):
        s = {k: v.get() for k, v in self.values.items()}
        for k in ('nroots', 'root', 'central', 'disorder_samples', 'seed', 'trajectories', 'max_events', 'start_site'):
            s[k] = int(s[k])
        for k in ('cluster_radius_a', 'neighbor_radius_a', 'epsilon_opt', 'dipole_length_a', 'extended_cutoff_a', 'linewidth_ev', 'disorder_mev', 'temperature_k', 'lambda_exciton_ev', 'overlap_sigma_ev', 'stokes_shift_ev', 'time_ps', 'kr_s1', 'knr_s1', 'kq_s1'):
            s[k] = float(s[k].replace(',', '.'))
        s['central'] -= 1
        s['start_site'] -= 1
        s['tda'] = s['tda'] == 'TDA'
        s['disorder_equivalent'] = s['disorder_equivalent'] == 'same_type'
        s['transport_disorder_mev'] = float(s['transport_disorder_mev'])
        s['transport_supercell'] = list(map(int, s['transport_supercell'].split()))
        s.update(molecular_states=self.type_states, selected_roots=self.selected_roots, site_shifts_ev=self.site_shifts, transition_data=self.transition_data)
        return s

    def start(self, stage):
        from fglab_core.client_routes import start_exciton
        return start_exciton(self, stage)

    def apply_result(self, data):
        folder = self.folder

        def read():
            states = json.loads((folder / 'states.json').read_text(encoding='utf8'))

            def arrays(name):
                if not (folder / name).is_file():
                    return None
                from fglab_core.geometry_memory import require_memory
                from zipfile import ZipFile
                with ZipFile(folder / name) as archive:
                    entries = [e for e in archive.infolist() if e.filename != 'hamiltonian_ev.npy' and (not e.filename.startswith('trajectory_') or e.filename in ('trajectory_0.npy', 'trajectory_sites_0.npy'))]
                    require_memory(sum((e.file_size for e in entries)) * 2, 'Загрузка экситонного результата')
                with np.load(folder / name, allow_pickle=False) as f:
                    return {k: f[k] for k in f.files if k != 'hamiltonian_ev' and (not k.startswith('trajectory_') or k in ('trajectory_0', 'trajectory_sites_0'))}
            return (states, arrays('spectrum.npz'), arrays('transport.npz'))

        def apply(packet):
            self._states, self._spectrum, self._transport = packet
            s = data['settings']
            self.type_states = s.get('molecular_states', {})
            self.selected_roots = s.get('selected_roots', {})
            self.site_shifts = s.get('site_shifts_ev', {})
            self.transition_data = s.get('transition_data', {})
            if not self.cif.get():
                self.cif.set(str(folder / 'source.cif'))
            self.render()
            self.restore_saved_view()
        self.background('Загрузка экситонных массивов', read, apply)

    def inspect(self):
        self.studio.before_inspect()
        return super().inspect()

    def load(self,folder):
        return self.studio.load_result(folder)

    def load_validated(self,folder,data):
        return super().load(folder,validated=data)

    def refresh_catalog(self):
        super().refresh_catalog()
        self.studio.changed()

    def render(self):
        return self.studio.render_all()

    def show_spectrum(self):
        return self.studio.show_spectrum()

    def show_transport(self):
        return self.studio.show_transport()

    def show_collective(self,index):
        return self.studio.show_collective(index)

    def plot(self):
        return self.studio.plot()

    def show_states(self):
        if not self._states:
            return
        self._table_mode = 'states'
        self._state_rows = []
        rows = []
        for key, m in self._states['molecules'].items():
            for s in m['states']:
                self._state_rows.append((key, s))
                rows.append([int(key) + 1, s['label'], f"{s['energy_ev']:.5f}", f"{s['wavelength_nm']:.2f}", f"{s['oscillator_strength']:.6g}", f"{np.linalg.norm(s['transition_dipole_au']):.5f}"])
        self.set_table(['Тип', 'Переход', 'eV', 'nm', 'f', '|μ|, a.u.'], rows)
        self.note('Двойной щелчок выбирает локальный корень для следующего анализа.\n' + self.summary.get('engine', '') + '\n' + '\n'.join(self.summary.get('warnings', [])))

    def show_model(self, *, update_details=True):
        if not self.summary.get('sites'):
            if update_details:
                self.show_states()
            return
        sites = self.summary['sites']
        show_sites(self.preview, sites, preserve=self.preview.molecule is not None)
        pairs = self.summary.get('pairs', [])
        if update_details:
            self._table_mode = 'pairs'
            rows = [[e['i'] + 1, e['j'] + 1, str(e['shift']), f"{e['distance_a']:.3f}", e['method'], f"{1000 * e['coupling_ev']:.5f}"] for e in pairs]
            self.set_table(['A', 'B', 'Сдвиг', 'R, Å', 'Метод', 'J, meV'], rows)
        maximum = max([abs(e['coupling_ev']) for e in pairs] + [1e-15])
        segments = [[sites[e['i']]['center_a'], sites[e['j']]['center_a']] for e in pairs]
        lines(self.preview, segments, ['#427bbc' if e['coupling_ev'] < 0 else '#c85851' for e in pairs], [max(0.5, 5 * np.sqrt(abs(e['coupling_ev']) / maximum)) for e in pairs])
        if update_details:
            self.note(f"{len(sites)} сайтов; {len(pairs)} пар.\n{self.summary.get('engine', '')}\nДипольное приближение неточно для близких молекул. Кулоновские модели исключают обмен и CT.\n" + '\n'.join(self.summary.get('warnings', [])))

    def draw_spectrum(self):
        if self._spectrum is None:
            self.note('Сначала рассчитайте спектр.')
            return
        from fglab_core.exciton_model import spectral_axis
        s = self._spectrum
        unit = self.values['spectral_unit'].get()
        ax = self.plot()
        n = len(self.summary['sites'])
        x, y = spectral_axis(s['grid_ev'], s['absorption'] / n, unit)
        _, mon = spectral_axis(s['grid_ev'], s['monomer_absorption'], unit)
        ax.plot(x, y, label='Агрегат / молекула')
        ax.plot(x, mon, '--', label='Мономер')
        _, std = spectral_axis(s['grid_ev'], s['absorption_std'] / n, unit)
        ax.fill_between(x, y - std, y + std, alpha=0.15)
        energy = s['energies_ev']
        xx = 1239.841984332 / energy if unit == 'nm' else energy * 8065.543937 if unit == 'cm-1' else energy
        sticks = ax.twinx()
        sticks.vlines(xx, 0, s['oscillator_strengths'] / n, alpha=0.3, color='#b86d2d')
        sticks.set_ylabel('Stick f / молекула')
        ax.set_xlabel(unit)
        ax.set_ylabel('Спектральная плотность f / ' + unit + ' / молекула')
        ax.legend()
        self.figure.tight_layout()
        self.plot_canvas.draw_idle()
        self._table_mode = 'collective'
        self.set_table(['№', 'Энергия, eV', 'f', 'PR'], [[i + 1, f'{e:.6f}', f'{f:.6g}', f'{pr:.3f}'] for i, (e, f, pr) in enumerate(zip(energy, s['oscillator_strengths'], s['participation_ratio']))])
        self.note('Поглощение, не фотолюминесценция. Sticks и веса |C|² относятся к гамильтониану без беспорядка; сплошная кривая — ансамбль. Нажмите пик или строку: пространственные веса |C|² на общем 3D-холсте.\nИзменение оси не запускает расчёт. Ширина/беспорядок пересчитываются по сохранённым переходным свойствам.')

    def draw_collective(self, index):
        if self._spectrum is None:
            return
        self.selected_state = max(0, min(index, len(self._spectrum['energies_ev']) - 1))
        weights = abs(self._spectrum['eigenvectors'][:, self.selected_state]) ** 2
        show_sites(self.preview, self.summary['sites'], preserve=self.preview.molecule is not None, weights=weights)
        centers = [s['center_a'] for s in self.summary['sites']]
        segments = [[p, np.asarray(p) + np.asarray(s['dipole_au'])] for p, s in zip(centers, self.summary['sites'])]
        lines(self.preview, segments, ['#d47929'] * len(segments), [1.5] * len(segments))

    def draw_transport(self):
        if self._transport is None:
            edges = self.summary.get('periodic_edges', []) if self.summary else []
            if edges:
                self._table_mode = 'rates'
                self.set_table(['A', 'B', 'Сдвиг', 'R, Å', 'J, meV', 'k, s⁻¹'], [[e['i'] + 1, e['j'] + 1, str(e['shift']), f"{e['distance_a']:.3f}", f"{1000 * e['coupling_ev']:.4f}", f"{e['rate']:.5g}"] for e in edges])
                self.note('J и скорости рассчитаны на клиенте. Для D и траекторий запустите серверный KMC.')
            else:
                self.note('Сначала рассчитайте сеть скоростей.')
            return
        t = self._transport
        d = self.summary['transport']
        ax = self.plot()
        time = t['times_s'] * 1000000000000.0
        ax.plot(time, t['msd_a2'], 'o-', label='Центральный MSD')
        start = d['fit_start_s']
        indices = t['times_s'] >= start
        fit = np.polyfit(time[indices], t['msd_a2'][indices], 1)
        ax.plot(time[indices], np.polyval(fit, time[indices]), '--', label='Позднее время')
        ax.set_xlabel('t, ps')
        ax.set_ylabel('MSD, Å²')
        ax.legend()
        self.figure.tight_layout()
        self.plot_canvas.draw_idle()
        self._table_mode = 'rates'
        edges = self.summary.get('periodic_edges', [])
        self.set_table(['A', 'B', 'Сдвиг', 'R, Å', 'J, meV', 'k, s⁻¹'], [[e['i'] + 1, e['j'] + 1, str(e['shift']), f"{e['distance_a']:.3f}", f"{1000 * e['coupling_ev']:.4f}", f"{e['rate']:.5g}"] for e in edges])
        self.note('Тензор D, cm²/s (XYZ):\n' + np.array2string(t['tensor_cm2_s'], precision=5) + '\nСтандартная ошибка (пакеты траекторий):\n' + np.array2string(t['stderr_cm2_s'], precision=4) + '\nГлавные D: ' + str(d['principal_cm2_s']) + '\nАнизотропия: ' + str(d['anisotropy']) + '\n' + ('Отрицательное собственное значение: недостаточная статистика/время.\n' if d['negative_eigenvalue_warning'] else '') + '\nКаналы потерь: ' + str(d['loss_channels']) + '\nτ, s: ' + str(d['lifetime_s']) + '; L, nm: ' + str(d['diffusion_length_nm']) + '\nD получен без распада. L=√(2 Tr(D) τ). Не электрическая подвижность.\nПроверьте сходимость по времени, радиусу и ансамблю.')

    def table_pick(self, event=None):
        row = self.table.selected_keys()
        if not row:
            return
        index = int(row[0])
        mode = getattr(self, '_table_mode', '')
        if mode == 'collective':
            self.show_collective(index)
        elif mode in ('pairs', 'rates'):
            edges = self.summary.get('periodic_edges', []) if mode == 'rates' else self.summary.get('pairs',[])
            edge = edges[index]
            if mode == 'rates':
                a = self.summary['periodic_sites'][edge['i']]
                b = dict(self.summary['periodic_sites'][edge['j']])
                translation = np.array(edge['shift']) @ np.array(self.summary.get('transport_cell_a', self.summary['cell_a']))
                b['xyz_a'] = (np.array(b['xyz_a']) + translation).tolist()
                b['center_a'] = (np.array(b['center_a']) + translation).tolist()
                sites = [a, b]
            else:
                sites = [self.summary['sites'][edge['i']], self.summary['sites'][edge['j']]]
            show_sites(self.preview, sites)
            lines(self.preview, [[s['center_a'] for s in sites]], ['#c25a42'], [3.0])

    def state_pick(self, event=None):
        if getattr(self, '_table_mode', '') != 'states':
            return
        row = self.table.selected_keys()
        if row:
            key, state = self._state_rows[int(row[0])]
            self.selected_roots[key] = state['index']
            self.app.autosave_project()
            self.studio.changed()
            self.note(f"Выбран тип {int(key) + 1}, {state['label']} ({state['energy_ev']:.6f} eV). Для обновления спектра нажмите «Рассчитать спектр».")

    def atom_pick(self, index):
        for name, indices in self.preview.groups.items():
            if index in indices:
                self.preview.set_selection(indices)
                self.status.set(name)
                break

    def plot_pick(self, event):
        if self._spectrum is None or event.xdata is None:
            return
        x = event.xdata
        unit = self.values['spectral_unit'].get()
        e = 1239.841984332 / max(x, 1e-12) if unit == 'nm' else x / 8065.543937 if unit == 'cm-1' else x
        self.show_collective(int(np.argmin(abs(self._spectrum['energies_ev'] - e))))

    def show_diffusion_axes(self):
        if self._transport is None:
            return
        show_sites(self.preview, self.summary['periodic_sites'])
        d = self.summary['transport']
        axes = np.array(d['axes_columns'])
        values = np.maximum(0, np.array(d['principal_cm2_s']))
        center = np.mean([s['center_a'] for s in self.summary['periodic_sites']], axis=0)
        scale = max(np.linalg.norm(self.summary['cell_a'], axis=1)) * 1.5
        segments = [[center - axis * scale * np.sqrt(v / max(values.max(), 1e-300)), center + axis * scale * np.sqrt(v / max(values.max(), 1e-300))] for v, axis in zip(values, axes.T)]
        colors = ['#cb5147', '#3d9b66', '#447fc4']
        labels = [(s[1], f'D{i + 1}={values[i]:.4g} cm²/s', colors[i]) for i, s in enumerate(segments)]
        lines(self.preview, segments, colors, [3.0] * 3, labels)
        self.preview.fit_view()

    def animate(self):
        if self._animation is not None:
            self.scheduler.cancel(self._animation)
            self._animation = None
            return
        if self._transport is None or 'trajectory_0' not in self._transport:
            return
        path = self._transport['trajectory_0']
        sites = self._transport['trajectory_sites_0']
        stride = max(1, len(path) // 300)
        ids = list(range(0, len(path), stride))
        position = 0
        self.show_diffusion_axes()
        base = list(getattr(self.preview, 'extra_world_lines')[0] + self.preview.origin)
        center = np.array(self.summary['periodic_sites'][int(sites[0])]['center_a'])

        def frame():
            nonlocal position
            if not isValid(self) or self._transport is None:
                return
            i = ids[position]
            points = center + path[:i + 1, 1:]
            segments = base + [[a, b] for a, b in zip(points[:-1], points[1:])]
            lines(self.preview, segments, ['#7b8a9a'] * len(base) + ['#df6d27'] * max(0, len(points) - 1), [2.0] * len(segments))
            self.status.set(f'Траектория 1: {path[i, 0] * 1000000000000.0:.4g} ps, сайт {int(sites[i]) + 1}')
            position += 1
            self._animation = self.scheduler.call_later(45, frame) if position < len(ids) else None
        frame()

    def document(self):
        return super().document() | {'molecular_states': self.type_states, 'selected_roots': self.selected_roots, 'site_shifts': self.site_shifts, 'transition_data': self.transition_data, 'qt_mobility':self.studio.document()}

    def apply_document(self, data):
        super().apply_document(data)
        data = data or {}
        self.type_states = data.get('molecular_states', {})
        self.selected_roots = data.get('selected_roots', {})
        self.site_shifts = data.get('site_shifts', {})
        self.transition_data = data.get('transition_data', {})
        self.studio.apply_document(data.get('qt_mobility',{}))

    def clear(self):
        if getattr(self, '_local_timer', None):
            self.scheduler.cancel(self._local_timer)
            self._local_timer = None
        if self._animation is not None:
            self.scheduler.cancel(self._animation)
            self._animation = None
        super().clear()
        self._states = None
        self._spectrum = None
        self._transport = None
        self.type_states = {}
        self.selected_roots = {}
        self.site_shifts = {}
        self.transition_data = {}
        self.studio.cleared()
