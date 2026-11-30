# Generated native crystal contracts. See migration/qt/crystal-stage/extract_contract.py.
import copy, json, math, hashlib, numpy as np
from pathlib import Path
from fglab_core.crystal_cache import available as available_surfaces
AE_DEFAULTS = {'morphology_model': 'bfdh', 'ae_functional': 'r2scan-3c', 'ae_basis': 'def2-tzvp', 'ae_radius_a': 14, 'ae_min_radius_a': 8, 'ae_radius_step_a': 2, 'ae_tolerance_kjmol': 0.5, 'ae_layer_periods': 1, 'ae_termination_mode': 'selected', 'ae_offset': 0, 'ae_offset_samples': 8, 'ae_termination_policy': 'slowest', 'ae_selected_offsets': '{}', 'ae_counterpoise': 'нет'}
DEFAULTS = {'mode': 'Морфология', 'max_index': 2, 'max_families': 32, 'min_spacing_a': 0, 'symmetry': 'spacegroup', 'volume': 1, 'hkl': '0 0 1', 'probe_radius_a': 1.2, 'grid_step_a': 0.3, 'offset_samples': 8, 'offset': 0, 'termination_mode': 'scan', 'particle_mode': 'smoothest', 'include_hkl': '', 'exclude_hkl': '', 'view': 'Совмещённый'} | AE_DEFAULTS
MORPH_KEYS = ('max_index', 'max_families', 'min_spacing_a', 'symmetry', 'volume', 'include_hkl', 'exclude_hkl')
RUG_KEYS = ('probe_radius_a', 'grid_step_a', 'termination_mode', 'offset_samples', 'offset')
AE_KEYS = ('ae_functional', 'ae_basis', 'ae_radius_a', 'ae_min_radius_a', 'ae_radius_step_a', 'ae_tolerance_kjmol', 'ae_layer_periods', 'ae_termination_mode', 'ae_offset', 'ae_offset_samples', 'ae_termination_policy', 'ae_selected_offsets', 'ae_counterpoise', 'orca_grid', 'orca_acceleration', 'scf_convergence', 'scf_solver', 'scf_convergence_aid', 'scf_maxiter', 'ae_molecular_states', 'dimer_multiplicity')
STATUS = {'queued': 'ожидает запуска', 'starting': 'ожидает запуска', 'running': 'выполняется', 'completed': 'завершено', 'failed': 'ошибка', 'cancelled': 'завершено частично / отменено', 'cancelling': 'отмена', 'error': 'ошибка'}

def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))

def context(store, path):
    p = Path(path)
    rows = store.geometries(include_missing=True)
    row = next((r for r in rows if Path(r['path']).resolve() == p.resolve()), None)
    return {'source': str(p), 'geometry_id': row['id'] if row else None, 'source_sha256': hashlib.sha256(p.read_bytes()).hexdigest()}

def source_status(store, binding):
    if not binding:
        return ('unbound', 'Источник старого результата не привязан к файлу проекта; отображается сохранённая копия.')
    rows = store.geometries(include_missing=True)
    row = next((r for r in rows if r['id'] == binding.get('geometry_id')), None)
    if binding.get('geometry_id') and row is None:
        return ('stale', 'Исходная структура удалена из проекта.')
    p = Path(row['path'] if row else binding.get('source', ''))
    if not p.is_file():
        return ('stale', 'Исходный CIF недоступен.')
    if hashlib.sha256(p.read_bytes()).hexdigest() != binding.get('source_sha256'):
        return ('stale', 'Исходный CIF изменён; результат требует пересчёта.')
    return ('current', 'Источник и вариант структуры совпадают.')

def read_result(folder):
    folder = Path(folder)
    summary = None
    for name in ('summary.json', 'summary.partial.json'):
        try:
            summary = json.loads((folder / name).read_text(encoding='utf8'))
            break
        except (OSError, ValueError):
            continue
    if not isinstance(summary, dict) or summary.get('format') != 'FGLab-crystal-analysis':
        raise ValueError('В папке нет читаемого результата «Кристалл».')
    try:
        state = (folder / 'STATUS.txt').read_text().strip()
    except OSError:
        state = 'UNKNOWN'
    try:
        request = json.loads((folder / 'input.json').read_text(encoding='utf8'))
    except (OSError, ValueError):
        request = {}
    return (summary, state, request.get('crystal_context'))

def result_status(summary, state):
    if state in ('RUNNING', 'QUEUED'):
        return STATUS.get(state.lower(), 'выполняется')
    if 'morphology' not in summary:
        return 'ошибка' if state not in ('RUNNING', 'QUEUED') else 'выполняется'
    if state not in ('COMPLETE', 'COMPLETED'):
        return 'завершено частично'
    if summary.get('attachment_energy') and (not summary['attachment_energy'].get('all_converged', False)):
        return 'завершено частично · AE не сошлась'
    if summary.get('settings', {}).get('calculate_rugosity') and summary.get('particle', {}).get('covered_fraction', 0) < 1 - 1e-08:
        return 'завершено · поверхности рассчитаны частично'
    return 'завершено'

def same_settings(a, b, kind):
    from fglab_qt.original_crystal import AE_DEFAULTS
    defaults = {'max_index': 2, 'max_families': 32, 'min_spacing_a': 0, 'symmetry': 'spacegroup', 'volume': 1, 'include_hkl': [], 'exclude_hkl': [], 'probe_radius_a': 1.2, 'grid_step_a': 0.3, 'termination_mode': 'scan', 'offset_samples': 8, 'offset': 0, 'orca_grid': 2, 'orca_acceleration': 'rijcosx', 'scf_convergence': 'verytight', 'scf_solver': 'auto', 'scf_convergence_aid': 'normal', 'scf_maxiter': 300, 'ae_molecular_states': {}, 'dimer_multiplicity': 1, **AE_DEFAULTS}
    defaults['ae_counterpoise'] = False
    defaults['ae_selected_offsets'] = {}
    keys = list(MORPH_KEYS) + (list(AE_KEYS) if kind == 'ae' else list(RUG_KEYS) if kind == 'rugosity' else [])
    if kind == 'rugosity' and b.get('termination_mode', 'scan') == 'scan':
        keys.remove('offset')
    return all((a.get(k, defaults.get(k)) == b.get(k, defaults.get(k)) for k in keys))

def morphology(summary, model):
    if not summary:
        return None
    if model == 'ae':
        return summary.get('attachment_energy', {}).get('morphology')
    return summary.get('bfdh_morphology') or (summary.get('morphology') if not summary.get('attachment_energy') else None)

def hkl_key(hkl):
    return ' '.join(map(str, hkl))
TITLES = {'bfdh': 'BFDH', 'ae': 'Attachment Energy', 'rugosity': 'Crystal Surface Rugosity', 'terminations': 'Завершения грани'}
NATIVE_KEYS = ('scf_convergence', 'scf_solver', 'scf_convergence_aid', 'scf_maxiter', 'orca_acceleration', 'orca_grid')

def parse_settings(values):
    from fglab_qt.original_crystal import AE_DEFAULTS
    s = dict(values)
    for key in ('max_index', 'max_families', 'offset_samples', 'ae_layer_periods', 'ae_offset_samples'):
        s[key] = int(s[key])
    for key in ('min_spacing_a', 'volume', 'probe_radius_a', 'grid_step_a', 'offset', 'ae_radius_a', 'ae_min_radius_a', 'ae_radius_step_a', 'ae_tolerance_kjmol', 'ae_offset'):
        s[key] = float(str(s[key]).replace(',', '.'))
        if not math.isfinite(s[key]):
            raise ValueError('Неконечное значение ' + key)
    for key in ('include_hkl', 'exclude_hkl'):
        if isinstance(s[key], str):
            s[key] = [list(map(int, v.split())) for v in s[key].split(';') if v.strip()]
        if any((len(h) != 3 for h in s[key])):
            raise ValueError('Нужны тройки индексов h k l.')
    value = s.get('ae_selected_offsets', {})
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict):
        raise ValueError('Повреждён выбор завершений AE.')
    s['ae_selected_offsets'] = {str(k): float(v) for k, v in value.items()}
    s['ae_counterpoise'] = s['ae_counterpoise'] in (True, 'да', 'True', 'true')
    return s

def reusable_reference(store, crystal, settings, kind, selected, reference):
    """Choose compatible project data, independent of the currently displayed result."""
    from fglab_core.crystal_analysis import signature
    from fglab_qt.original_crystal import read_result
    from fglab_core.attachment_energy import compatible_model, energy_settings
    from fglab_core.orca_input import scf_options
    signature_value = signature(crystal)
    paths = [str(reference)] if reference else []
    paths.extend((str(row['folder']) for row in store.calculations() if row['kind'] == 'crystal-analysis'))
    best = None
    best_score = -1
    for path in dict.fromkeys(paths):
        try:
            old, state, _ = read_result(path)
            if old.get('source_signature') != signature_value:
                continue
            same = same_settings(old.get('settings', {}), settings, kind)
            complete = state in ('COMPLETE', 'COMPLETED')
            if kind == 'bfdh':
                score = 4 if same and complete and (old.get('bfdh_morphology') or old.get('morphology')) else 0
            elif kind == 'rugosity':
                available = available_surfaces(path, old) if same else {}
                count = int(selected in available) if selected else len(available)
                score = 2 + min(count, 100) / 100 if count else 0
            else:
                old_s = old.get('settings', {})
                if scf_options(old_s) != scf_options(settings) or energy_settings(old_s) != energy_settings(settings):
                    continue
                model = compatible_model(path, crystal, settings, settings['ae_radius_a'])
                score = 4 if model and same and complete and old.get('attachment_energy') else 3 if model else 1
            if score > best_score:
                best = path
                best_score = score
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return best

def prepare_operation(store, source, settings, kind, scope, selected, reference=None, reuse=True):
    from fglab_core.crystal import read_crystal
    from fglab_core.crystal_analysis import morphology, signature, facets
    from fglab_core.attachment_energy import compatible_model, energy_settings
    from fglab_qt.original_crystal import read_result
    s = copy.deepcopy(settings)
    crystal = read_crystal(source, allow_p1=s['symmetry'] == 'bravais_friedel')
    binding = context(store, source)
    sha = signature(crystal)
    logical = 'rugosity' if kind == 'terminations' else kind
    s.update(morphology_model='ae' if kind == 'ae' else 'bfdh', calculate_rugosity=logical == 'rugosity', mode='Шероховатость' if logical == 'rugosity' else 'Морфология')
    if s['probe_radius_a'] < 0 or s['grid_step_a'] <= 0 or s['offset_samples'] < 1 or (not 0 <= s['offset'] < 1):
        raise ValueError('Проверьте сетку, радиус пробы и срезы.')
    catalog = facets(crystal, s)
    selected_facets = None
    cached = None
    old = None
    oldstate = None
    if reuse:
        reference = reusable_reference(store, crystal, s, logical, selected if scope == 'selected' else None, reference)
    if reference:
        try:
            old, oldstate, _ = read_result(reference)
        except ValueError:
            pass
        if old and old.get('source_signature') != sha:
            reference = None
            old = None
    if logical == 'rugosity':
        if crystal.disorder_info.get('selections'):
            raise ValueError('Rugosity требует явно упорядоченный CIF.')
        if scope == 'selected':
            if not selected:
                raise ValueError('Выберите грань или переключите область на все грани.')
            selected_facets = [list(map(int, selected.split()))]
        else:
            selected_facets = [f['hkl'] for f in morphology(crystal, s)['facets']]
        available = available_surfaces(reference, old) if old and same_settings(old.get('settings', {}), s, 'rugosity') else {}
        matching = [h for h in selected_facets if ' '.join(map(str, h)) in available]
        if len(matching) == len(selected_facets) and matching and (oldstate in ('COMPLETE', 'COMPLETED')):
            cached = str(reference)
        backend = 'client'
        operation = 'rugosity'
    elif kind == 'ae':
        from fglab_core.orca_input import scf_options
        scf_options(s)
        energy_settings(s)
        if not 0 < s['ae_min_radius_a'] <= s['ae_radius_a'] or s['ae_radius_step_a'] <= 0 or s['ae_tolerance_kjmol'] <= 0 or (s['ae_layer_periods'] < 1):
            raise ValueError('Проверьте радиусы, толщину слоя и допуск AE.')
        if s['ae_offset_samples'] < 1 or not 0 <= s['ae_offset'] < 1 or any((not 0 <= v < 1 for v in s['ae_selected_offsets'].values())):
            raise ValueError('Offset AE ∈ [0,1), число срезов ≥1.')
        if crystal.disorder_info.get('selections'):
            raise ValueError('Для AE нужна явно упорядоченная структура.')
        from fglab_core.orca_input import scf_options
        native_match = old is not None and scf_options(old.get('settings', {})) == scf_options(s)
        if not native_match:
            reference = None
        model = compatible_model(reference, crystal, s, s['ae_radius_a']) if reuse else None
        backend = 'client' if model else 'server'
        operation = 'ae-postprocess' if model else None
        if old and oldstate in ('COMPLETE', 'COMPLETED') and old.get('attachment_energy') and same_settings(old['settings'], s, 'ae') and model:
            cached = str(reference)
    else:
        backend = 'client'
        operation = 'bfdh'
        if old and oldstate in ('COMPLETE', 'COMPLETED') and (old.get('bfdh_morphology') or old.get('morphology')) and same_settings(old.get('settings', {}), s, 'bfdh'):
            cached = str(reference)
    return {'source': source, 'context': binding, 'settings': s, 'kind': logical, 'title': TITLES[kind], 'executor': backend, 'local_operation': operation, 'source_folder': str(reference) if reference and reuse else None, 'reuse_result': cached if reuse else None, 'facets': selected_facets, 'catalog': [list(f.hkl) for f in catalog], 'source_stamp': Path(source).stat().st_mtime_ns}
NATIVE_DEFAULTS = {'scf_convergence': 'verytight', 'scf_solver': 'auto', 'scf_convergence_aid': 'normal', 'scf_maxiter': 300, 'orca_grid': 2, 'orca_acceleration': 'rijcosx'}

class OriginalCrystalPresentation:

    def active_morphology(self):
        from fglab_qt.original_crystal import morphology
        return morphology(self.summary, self.display_model.get()) or {'facets': []}

    def morphology_headers(self):
        return ['hkl', 'd, Å', 'AE, кДж/моль', 'R отн.', 'Площадь', 'Доля, %', 'Сходимость'] if self.display_model.get() == 'ae' and self.summary.get('attachment_energy') else ['hkl', 'Семейство', 'd, Å', 'd eff, Å', '1/d eff', 'Площадь', 'Доля, %', 'SAR min']

    def morphology_row(self, f, sar):
        if 'attachment_energy_kjmol' in f:
            return [' '.join(map(str, f['hkl'])), f"{f['d_spacing_a']:.4f}", f"{f['attachment_energy_kjmol']:.5f}", f"{f['relative_growth_rate']:.4f}", f"{f['morphology_area']:.4f}", f"{100 * f['morphology_area_fraction']:.2f}", 'да' if f['converged'] else 'предвар.']
        return [' '.join(map(str, f['hkl'])), f['family_id'], f"{f['d_spacing_a']:.4f}", f"{f['effective_d_spacing_a']:.4f}", f"{(f['growth_rate'] if 'growth_rate' in f else 1 / f['effective_d_spacing_a']):.4f}", f"{f['morphology_area']:.4f}", f"{100 * f['morphology_area_fraction']:.2f}", f'{sar:.4f}' if sar is not None else '—']

    def morphology_color(self, f, color):
        if 'attachment_energy_kjmol' not in f:
            return color
        from matplotlib import colormaps
        values = [r['attachment_energy_kjmol'] for r in self.active_morphology()['facets']]
        lo, hi = (min(values), max(values))
        return colormaps['viridis']((f['attachment_energy_kjmol'] - lo) / max(1e-12, hi - lo))

    def add_overlay(self, tri, colors, scale, center):
        if not self.overlay_bfdh.get() or self.display_model.get() != 'ae' or (not self.summary.get('bfdh_morphology')):
            return
        for f in self.summary['bfdh_morphology']['facets']:
            p = np.array(f['facet_vertices']) * scale + center
            for k in range(1, len(p) - 1):
                tri.append([p[0], p[k], p[k + 1]])
                colors.append([0.2, 0.55, 0.95, 0.18])

    def compare_areas(self):
        if not self.summary or 'attachment_energy' not in self.summary:
            return self.empty_comparison('Для этого представления нужен результат Attachment Energy.')
        ae = {tuple(f['hkl']): f['morphology_area_fraction'] for f in self.summary['attachment_energy']['morphology']['facets']}
        bf = {tuple(f['hkl']): f['morphology_area_fraction'] for f in self.summary['bfdh_morphology']['facets']}
        keys = sorted(set(ae) | set(bf))
        x = np.arange(len(keys))
        ax = self.plot()
        ax.bar(x - 0.2, [100 * bf.get(k, 0) for k in keys], 0.4, label='BFDH')
        ax.bar(x + 0.2, [100 * ae.get(k, 0) for k in keys], 0.4, label='AE')
        ax.set_xticks(x, [' '.join(map(str, k)) for k in keys], rotation=75, fontsize=8)
        ax.set_ylabel('Площадь, %')
        ax.legend()
        self.figure.tight_layout()
        self.plot_canvas.draw_idle()
        self.views.select(self.plot_page)

    def show_ae_convergence(self):
        if not self.summary or 'attachment_energy' not in self.summary:
            return self.empty_comparison('Для этого представления нужен результат Attachment Energy.')
        if self.face() is None:
            return self.empty_comparison('Выберите грань в таблице или на морфологии.')
        key = ' '.join(map(str, self.face()['hkl']))
        history = self.summary['attachment_energy']['facets'][key]['selected']['convergence']
        ax = self.plot()
        for name, label in [('e_latt_kjmol', 'E_latt'), ('e_slice_kjmol', 'E_slice'), ('e_att_kjmol', 'E_att')]:
            ax.plot([r['radius_a'] for r in history], [r[name] for r in history], 'o-', label=label)
        ax.set_xlabel('COM-радиус, Å')
        ax.set_ylabel('кДж/моль молекул')
        ax.legend()
        self.figure.tight_layout()
        self.plot_canvas.draw_idle()
        self.views.select(self.plot_page)

    def update_inspector(self):
        if not self.ready:
            return
        import numpy as np
        face = self.face() if self.summary else None
        crystal = self._result_crystal or self.crystal
        general = [Path(self.cif.get()).name if self.cif.get() else 'Выберите CIF проекта']
        selected = []
        self.inspector_title.set('Грань (' + hkl_key(face['hkl']) + ')' if face else 'Грань не выбрана')
        if crystal:
            a, b, c = np.linalg.norm(crystal.cell, axis=1)
            angles = [np.degrees(np.arccos(np.clip(np.dot(crystal.cell[i], crystal.cell[j]) / np.linalg.norm(crystal.cell[i]) / np.linalg.norm(crystal.cell[j]), -1, 1))) for i, j in ((1, 2), (0, 2), (0, 1))]
            general.extend([str(crystal.spacegroup), f'a, b, c: {a:.4f}, {b:.4f}, {c:.4f} Å', 'α, β, γ: ' + ', '.join((f'{v:.3f}°' for v in angles)), f'{len(crystal.species)} независимых; {len(crystal.instances)} молекул в ячейке'])
        if self.summary:
            general.extend(['', self.display_model.get().upper(), self.result_label()])
            if self._source_state != 'current':
                general.append(self._source_reason)
            if self._parameters_stale:
                general.append('Параметры изменены: выполните анализ заново.')
            if face:
                selected.extend(['Грань (' + hkl_key(face['hkl']) + ')', f"d = {face['d_spacing_a']:.5f} Å"])
                if 'morphology_area' in face:
                    selected.extend([f"Площадь = {face['morphology_area']:.5g} усл. ед.²", f"Доля = {100 * face['morphology_area_fraction']:.3f}%"])
                else:
                    selected.append('Грань отсутствует в текущей морфологии; доступны её расчёты поверхности.')
                if 'family_id' in face:
                    selected.append('Семейство: ' + str(face['family_id']))
                if 'normal_cartesian' in face:
                    selected.append('Нормаль: ' + ', '.join((f'{v:.5f}' for v in face['normal_cartesian'])))
                if 'attachment_energy_kjmol' in face:
                    selected.extend([f"AE = {face['attachment_energy_kjmol']:.5f} кДж/моль молекул", 'Сходимость: ' + ('да' if face.get('converged') else 'не подтверждена')])
                    ae = self.summary['attachment_energy']['facets'].get(self.selected_hkl, {}).get('selected', {})
                    if ae:
                        selected.extend([f"E_latt = {ae['e_latt_kjmol']:.5f} кДж/моль", f"E_slice = {ae['e_slice_kjmol']:.5f} кДж/моль", f"Слой {ae['layer_thickness_a']:.4f} Å · offset {ae['offset']:.5f}", f"Последняя оболочка: {ae.get('last_shell_change_kjmol')} кДж/моль"])
                surface = self.summary.get('rugosity', {}).get(self.selected_hkl)
                if surface and surface.get('samples'):
                    index = min(self.selected_offset, len(surface['samples']) - 1)
                    row = surface['samples'][index]
                    selected.extend(['', f"SAR = {row['sar']:.6f} · offset {row['offset']:.5f}", f"Rq = {row['rq_a']:.4f} Å; Ra = {row['ra_a']:.4f} Å", f"Rt = {row['rt_a']:.4f} Å", f"SAR min / mean / max:\n{surface['minimum']:.4f} / {surface['mean']:.4f} / {surface['maximum']:.4f}"])
                if self.contact_details:
                    selected.extend(['', self.contact_details])
            morph = self.active_morphology()
            if morph.get('facets'):
                general.extend(['', f"Грани: {len(morph['facets'])}; семейства: {morph['family_count']}", f"V={morph['volume']:.5g}; A={morph['total_area']:.5g} · условные единицы"])
                from fglab_core.crystal_analysis import particle
                p = particle(morph, self.summary.get('rugosity', {}), self.values['particle_mode'].get(), self.selected_terminations)
                general.append('Particle Rugosity: ' + (f"{p['value']:.5f}" if p['value'] is not None else f"частичная сумма {p['partial_sum']:.5f}; покрыто {100 * p['covered_fraction']:.1f}%"))
            general.extend(['', 'Источник: ' + (self.folder.name if self.folder else '—'), str(self.summary.get('created', '')), *self.summary.get('warnings', [])])
            if self.summary.get('attachment_energy'):
                general.append('AE: попарная кинетическая морфология роста; не форма Вульфа и не энергия спайности. Не учитывает растворитель, релаксацию поверхности и барьеры присоединения.')
            if self.summary.get('rugosity'):
                general.append('Probe-based SAR FGLab; не полная SASA и не верифицированная CSD SAR. Smoothest — оптимистическая оценка по исследованным срезам.')
        elif crystal:
            general.extend(['', 'Не рассчитано', *crystal.warnings])
        if self.binding and self._source_state != 'current' and (self._source_reason not in general):
            general.append(self._source_reason)
        self.replace_information('faces', '\n'.join(selected) if selected else 'Выберите грань в таблице или на 3D-холсте.')
        self.replace_information('crystal', '\n'.join(general))

    def result_label(self):
        from fglab_qt.original_crystal import result_status
        return result_status(self.summary, self._result_status) if self.summary else 'не рассчитано'
