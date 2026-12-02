"""Generated toolkit-free declarations from the original molecular forms.
Regenerate with migration/qt/extract_form_builders.py. UI actions are adapters;
all field order/options and enable predicates retain their original meanings.
"""
from fglab_core.pes import KINDS
from fglab_core.spectroscopy_parameters import METHODS
class OriginalPropertyBuilders:

    def cp(self, parent):
        g = self.group(parent, 'CP-SCF')
        self.field(g, 'Свои параметры CP-SCF', 'cp_custom', tip='ORCA %method Z_*; по умолчанию точность response выбирает ORCA.')
        active = lambda: self.vars['cp_custom'].get()
        for title, key, options in [('Решатель', 'cp_solver', ['Pople', 'DIIS', 'CG']), ('Норма невязки Z_Tol', 'cp_tolerance', None), ('Максимум итераций', 'cp_maxiter', None), ('Векторов DIIS', 'cp_maxdiis', None), ('Сдвиг DIIS, Eh', 'cp_shift', None), ('Сетка COSX, угловая', 'cp_grid_x', None), ('Сетка XC, угловая', 'cp_grid_xc', None), ('Точность COSX, радиальная', 'cp_intacc_x', None), ('Точность XC, радиальная', 'cp_intacc_xc', None), ('Алгоритм COSX (0 — авто)', 'cp_cosx_alg', ['0', '1', '2'])]:
            self.field(g, title, key, options, active)

    def frequency(self, parent, thermo=False):
        g = self.group(parent, 'Численный гессиан')
        numerical = lambda: self.vars['frequency_method'].get() == 'numerical'
        self.field(g, 'Шаг смещения, bohr', 'freq_increment_bohr', when=numerical, tip='ORCA %freq Increment; 0.005 bohr по умолчанию.')
        self.field(g, 'Центральные разности', 'freq_central_diff', when=numerical, tip='CentralDiff: две точки на координату; без флага — односторонние разности.')
        self.field(g, 'NumHessTransInvar', 'freq_num_trans_invar', when=numerical, tip='Сокращение числа численных градиентов за счёт трансляционной инвариантности.')
        g = self.group(parent, 'Анализ гессиана')
        self.field(g, 'Удалять трансляции и вращения', 'freq_project_tr', when=lambda: not self.vars['ir_thermochemistry'].get() and self.key not in ('reorganization', 'vibronic'), tip='ORCA %freq ProjectTR. Для ΔG° и Huang–Rhys обязателен true.')
        self.field(g, 'Трансляционная инвариантность', 'freq_trans_invar', tip='ORCA %freq TransInvar: acoustic sum rule для гессиана.')
        if thermo:
            g = self.group(parent, 'Термохимия ORCA')
            enabled = lambda: not self.vars['ir_thermochemistry'].get()
            self.field(g, 'Температура, K', 'freq_temperature_k', when=enabled, tip='Native RRHO output. Для цикла образования JANAF фиксируется 298.15 K.')
            self.field(g, 'Давление, атм', 'freq_pressure_atm', when=enabled, tip='ORCA Pressure; 1 бар = 0.986923266716 атм для ΔG° образования.')
            self.field(g, 'Quasi-RRHO для энтропии', 'freq_quasirrho', tip='Включает поправку ORCA к энтропии мягких мод; частоты остаются гармоническими.')
            self.field(g, 'Частота Quasi-RRHO, см⁻¹', 'freq_qrrho_ref_cm1', when=lambda: self.vars['freq_quasirrho'].get(), tip='ORCA %freq QRRHORefFreq.')
            self.field(g, 'Отсечка частот ORCA, см⁻¹', 'freq_cutoff_cm1', tip='ORCA %freq CutOffFreq для вывода/термохимии; не заменяет проверку мнимых мод.')

    def build_charges(self):
        self.field(self.basic, 'Схема зарядов', 'charge_method', {'chelpg': 'CHELPG', 'mbis': 'MBIS'})
        chelpg = lambda: self.vars['charge_method'].get() == 'chelpg'
        mbis = lambda: self.vars['charge_method'].get() == 'mbis'
        g = self.group(self.basic, 'CHELPG')
        self.charge_groups = {'chelpg': g}
        for title, key, options in [('Шаг сетки, Å', 'chelpg_step_a', None), ('Запас сетки RMax, Å', 'chelpg_overage_a', None), ('Радиусы исключения', 'chelpg_radii', ['BW', 'COSMO']), ('Воспроизводить диполь', 'chelpg_dipole', None)]:
            self.field(g, title, key, options, chelpg)
        g = self.group(self.basic, 'MBIS')
        self.charge_groups['mbis'] = g
        self.field(g, 'Допуск зарядов', 'mbis_d_convergence', when=mbis, tip='ORCA MBIS_CHARGETHRESH.')
        self.field(g, 'Атомные мультиполи в output', 'mbis_largeprint', when=mbis, tip='MBIS_LARGEPRINT: диполи, квадруполи, октуполи и радиальный момент сохраняются в orca.out.')
        self.field(g, 'Начало координат мультиполей', 'mbis_origin', ['CenterOfEachAtom', 'CenterOfCoords', 'CenterOfMass', 'CenterOfNucCharge', 'CenterXYZ'], when=lambda: mbis() and self.vars['mbis_largeprint'].get())
        self.field(g, 'X Y Z начала, Å', 'mbis_origin_xyz', when=lambda: mbis() and self.vars['mbis_largeprint'].get() and (self.vars['mbis_origin'].get() == 'CenterXYZ'))

    def build_uv(self):
        for title, key in [('Синглетов', 'singlets'), ('Триплетов', 'triplets'), ('TDA (HF: CIS)', 'tda'), ('FWHM, eV', 'broadening_ev')]:
            self.field(self.basic, title, key)
        self.field(self.basic, 'Спин-орбитальное взаимодействие (SOC)', 'td_soc', changed=self.enable_soc)
        self.field(self.advanced, 'Подробность SOC', 'soc_printlevel', ['3', '4'], when=lambda: self.vars['td_soc'].get())
        self.td_advanced()

    def td_advanced(self):
        g = self.group(self.basic if self.key=='uv' and self.book is not None else self.advanced, 'Davidson / TDDFT')
        if self.key in ('excited_opt', 'photo_opt'):
            self.excited_solver_controls(g)
        for title, key in [('Допуск энергии, Eh', 'td_energy_tolerance'), ('Допуск невязки', 'td_tolerance'), ('Максимум итераций', 'td_maxiter'), ('Размер подпространства / корень', 'td_maxdim'), ('Размер матрицы начального приближения', 'td_nguessmat'), ('Порог печати переходов', 'td_print_threshold')]:
            self.field(g, title, key)
        g = self.group(self.advanced, 'Орбитальное окно')
        self.field(g, 'Своё энергетическое окно', 'td_ewin_custom', tip='EWin задаёт активное окно занятых и виртуальных орбиталей ORCA, Eh.')
        for title, key in [('Нижняя граница, Eh', 'td_ewin_min'), ('Верхняя граница, Eh', 'td_ewin_max')]:
            self.field(g, title, key, when=lambda: self.vars['td_ewin_custom'].get())
        g = self.group(self.advanced, 'NTO')
        self.field(g, 'Сохранить NTO средствами ORCA', 'td_nto', tip='DoNTO; файлы *.nto и анализ заселённостей сохраняются в native папке расчёта.')
        self.field(g, 'Номера состояний (пусто — все)', 'td_nto_states', when=lambda: self.vars['td_nto'].get())
        self.field(g, 'Порог заселённости NTO', 'td_nto_threshold', when=lambda: self.vars['td_nto'].get())
        g = self.group(self.advanced, 'Отклик растворителя')
        for title, key in [('Линейный отклик LRCPCM', 'td_lrcpcm'), ('Равновесный отклик CPCMEQ', 'td_cpcmeq')]:
            fixed = self.key == 'vibronic' and key == 'td_cpcmeq'
            if fixed:
                self.vars[key].set(True)
            self.field(g, title + (' (ESD)' if fixed else ''), key, when=(lambda: False) if fixed else lambda: self.vars['solvent'].get() != 'gas', tip='ORCA_ESD использует равновесный отклик CPCMEQ=true.' if fixed else 'Параметр TDDFT ORCA; для газа не записывается.')

    def excited_solver_controls(self, parent):
        from fglab_core.excited_solver import prepare
        self._solver_updating = False

        def apply():
            if not self.vars['excited_solver_defaults'].get():
                return
            self._solver_updating = True
            try:
                data = prepare({k: self.vars[k].get() for k in ('td_maxdim', 'td_maxiter', 'excited_solver_defaults')})
                for key in ('td_maxdim', 'td_maxiter'):
                    self.vars[key].set(data[key])
            finally:
                self._solver_updating = False

        def custom(*args):
            if not self._solver_updating:
                self.vars['excited_solver_defaults'].set(False)
        self.field(parent, 'Рекомендуемый старт ES · MaxDim ≥10, MaxIter ≥200', 'excited_solver_defaults', changed=apply, tip='Расширяет подпространство Davidson и число итераций. ETol/RTol, SCF, геометрия, TDA и число корней не меняются. Ручное изменение MaxDim/MaxIter отключает этот режим.')
        apply()
        for key in ('td_maxdim', 'td_maxiter'):
            var = self.vars[key]
            self.traces.append((var, var.changed.connect( custom)))

    def build_excited_opt(self):
        self.field(self.basic, 'Состояние', 'excited_spin', {'singlet': 'Синглет · Sₙ', 'triplet': 'Триплет · Tₙ'})
        self.field(self.basic, 'Номер состояния n', 'excited_root')
        self.field(self.basic, 'Количество корней', 'excited_roots')
        self.field(self.basic, 'TDA (без флага — TDDFT)', 'tda')
        self.field(self.basic, 'Отслеживать состояние', 'excited_follow')
        g = self.group(self.advanced, 'Root following')
        for title, key in [('Сохранять первую эталонную плотность', 'excited_keep_first'), ('Минимальное перекрывание', 'excited_min_overlap'), ('Энергетическое окно, eV', 'excited_energy_window_ev')]:
            self.field(g, title, key, when=lambda: self.vars['excited_follow'].get())
        self.td_advanced()

    def fix_formation_state(self):
        if self.vars['ir_thermochemistry'].get():
            self.vars['freq_temperature_k'].set('298.15')
            self.vars['freq_pressure_atm'].set('.986923266716')
            self.vars['freq_project_tr'].set(True)

    def carriers(self, parent):
        self.field(parent, 'Рассчитать', 'cycle_carriers', ({'both':'IP/EA','hole':'IP','electron':'EA'} if self.key=='ip_ea' else {'both':'Дырки и электроны','hole':'Дырки','electron':'Электроны'}))
        self.field(parent, 'Мультиплетность катиона', 'cation_multiplicity', when=lambda: self.vars['cycle_carriers'].get() != 'electron')
        self.field(parent, 'Мультиплетность аниона', 'anion_multiplicity', when=lambda: self.vars['cycle_carriers'].get() != 'hole')

    def build_ip_ea(self):
        self.field(self.basic, 'Адиабатические IP / EA', 'adiabatic')
        g = self.basic if self.book is not None else self.group(self.advanced, 'Заряженные состояния')
        self.carriers(g)

    def fill_start(self):
        if not self.vars['pes_custom_start'].get():
            return
        from fglab_core.pes import parse_atoms, coordinate
        try:
            mol = self.owner.molecule
            kind = self.vars['pes_coordinate'].get()
            ids = parse_atoms(self.vars['pes_atoms'].get(), len(mol.elements), kind)
            self.vars['pes_start_value'].set(str(coordinate(mol.xyz, ids, kind)))
        except ValueError:
            pass

    def build_vibronic(self):
        vibronic(self)

    def build_epr(self):
        epr(self)

    def build_polarizability(self):
        self.readonly(self.basic, 'Отклик', 'Статический · CPHF/CPKS')
        self.cp(self.advanced)

    def build_reorganization(self):
        self.field(self.basic, 'Метод', 'reorganization_method', {'four_point': 'Four-Point · газ', 'four_point_crystal': 'Four-Point · поле кристалла', 'huang_rhys': 'Huang–Rhys · газ'}, changed=self.rebuild)
        embedded = lambda: self.vars['reorganization_method'].get() == 'four_point_crystal'
        hr = lambda: self.vars['reorganization_method'].get() == 'huang_rhys'
        g = self.basic if self.book is not None else self.group(self.advanced, 'Заряженные состояния')
        self.carriers(g)
        if embedded():
            g = self.group(self.basic, 'Фиксированное окружение')
            if self.book is not None:
                from .wizard_embedding import setup
                setup(self,g)
            else:
                self.file_choice(g, 'CIF окружения', 'embedding_cif', 'CIF (*.cif)')
                self.field(g, 'Молекула (индекс от 0)', 'embedding_central')
            self.field(g, 'Радиус окружения, Å', 'embedding_cutoff_a')
            self.field(g, 'Заряды окружения', 'embedding_charge_method', ['chelpg', 'mbis', 'mulliken', 'lowdin'])
        if hr():
            g = self.group(self.advanced, 'Huang–Rhys')
            self.field(g, 'Гессиан', 'frequency_method', {'analytic': 'Аналитический', 'numerical': 'Численный'})
            self.field(g, 'Нижняя частота λ, см⁻¹', 'hr_soft_mode_cm1', tip='Постобработка FGLab: мягкие моды ниже отсечки исключаются из λ и S; не ORCA keyword.')
            self.frequency(self.advanced)
            self.cp(self.advanced)

    def build_ir(self):
        self.field(self.basic, 'Гессиан', 'frequency_method', {'analytic': 'Аналитический · Freq', 'numerical': 'Численный · NumFreq'})
        if not self.vars['frequency_scale_mode'].get():self.vars['frequency_scale_mode'].set('auto' if self.vars['frequency_scale_auto'].get() else 'manual')
        self.field(self.basic, 'Масштабирование частот', 'frequency_scale_mode', {'auto':'Авто','manual':'Вручную','off':'Без масштабирования'},
                   changed=lambda:self.vars['frequency_scale_auto'].set(self.vars['frequency_scale_mode'].get()=='auto'))
        self.field(self.basic, 'ИК · коэффициент', 'frequency_scale', when=lambda: self.vars['frequency_scale_mode'].get()=='manual')
        self.field(self.basic, 'Термохимия · коэффициент', 'thermochemistry_scale', when=lambda: self.vars['frequency_scale_mode'].get()=='manual')
        self.scaling_caption(self.basic)
        self.field(self.basic, 'Рассчитать ΔG° образования', 'ir_thermochemistry', changed=self.fix_formation_state)
        self.frequency(self.advanced, thermo=True)
        g = self.group(self.advanced, 'Дополнительный отклик')
        self.field(g, 'Рамановские активности', 'ir_raman', tip='Freq + Polar: аналитические активности Raman в ORCA 6.1; NumFreq + Polar — численные. CSV и orca.out, без нового графика спектра.')
        g = self.group(self.advanced, 'Цикл образования')
        for title, key in [('Вращательная симметрия σ (0 — авто)', 'symmetry_number'), ('Электронное вырождение (0 — авто)', 'electronic_degeneracy')]:
            self.field(g, title, key, when=lambda: self.vars['ir_thermochemistry'].get())
        self.cp(self.advanced)

    def build_pes(self):

        def changed():
            coordinate = self.vars['pes_coordinate'].get()
            self.vars['pes_step'].set('.05' if coordinate == 'bond' else '10')
            self.vars['pes_atoms'].set('')
            self.rebuild()
        self.vars['pes_use_end'].set(False);self.data['pes_use_end']=False
        picker_row=self.basic
        if self.book is not None:
            from PySide6.QtWidgets import QWidget
            from .wizard_studio import FieldGrid
            picker_row=QWidget();self.add_control(self.basic,picker_row,wide=True);self.grids[picker_row]=FieldGrid(picker_row,min_column_width=85)
        self.field(picker_row, 'Координата', 'pes_coordinate', {k: v[0] for k, v in KINDS.items()}, changed=changed)
        n = KINDS[self.vars['pes_coordinate'].get()][1]
        unit = KINDS[self.vars['pes_coordinate'].get()][2]
        self.field(picker_row, f'Атомы (1…N), всего {n}', 'pes_atoms')
        self.action(picker_row, 'Выбор атомов', self.owner.begin_picking)
        self.field(self.basic, 'Шагов (+ исходная точка)', 'pes_steps')
        self.field(self.basic, f'Шаг, {unit}', 'pes_step', when=lambda: not self.vars['pes_use_end'].get())
        self.field(self.basic, 'Оптимизировать остальные координаты', 'pes_relaxed')
        g = self.basic
        self.field(g, 'Своя начальная координата', 'pes_custom_start', changed=self.fill_start)
        self.field(g, 'Начало, ' + unit, 'pes_start_value', when=lambda: self.vars['pes_custom_start'].get())
        self.scan_preview(self.basic)

    def build_nmr(self):
        self.field(self.basic, 'Ядра', 'nmr_nuclei', {'H': '¹H', 'C': '¹³C', 'HC': '¹H + ¹³C'})
        self.field(self.basic, 'Химические сдвиги', 'nmr_shifts')
        self.field(self.basic, 'J-константы', 'nmr_j')
        self.field(self.basic, 'Частота ¹H спектрометра, МГц', 'nmr_frequency_mhz')
        self.field(self.basic, 'FWHM отображения, Гц', 'nmr_linewidth_hz')
        self.field(self.basic, 'Эквивалентность', 'nmr_equivalence', {'auto': 'Осторожное авто · CH₃', 'manual': 'Свои группы', 'none': 'Не объединять'})
        self.hydrogen_groups_button = self.action(self.basic, 'Выбрать эквивалентные атомы', self.owner.hydrogen_groups)
        self.field(self.basic, '¹³C: протонная развязка', 'nmr_carbon_decoupled')
        g = self.group(self.advanced, 'Референс TMS')
        self.field(g, 'Источник', 'nmr_reference', {'auto': 'Рассчитать / совместимый кэш', 'manual': 'Ввести σ TMS', 'saved': 'Сохранённый референс'})
        self.field(g, 'σ TMS (¹H), ppm', 'nmr_ref_h', when=lambda: self.vars['nmr_reference'].get() == 'manual')
        self.field(g, 'σ TMS (¹³C), ppm', 'nmr_ref_c', when=lambda: self.vars['nmr_reference'].get() == 'manual')
        self.field(g, 'tms-reference.json', 'nmr_reference_file', when=lambda: self.vars['nmr_reference'].get() == 'saved')
        self.action(g, 'Выбрать референс', lambda: self.browse('nmr_reference_file', 'Референс JSON (*.json)', reference=True))
        g = self.group(self.advanced, 'J-константы · ORCA SSALL')
        self.field(g, 'Свой уровень теории J', 'nmr_j_own_theory', when=lambda: self.vars['nmr_j'].get())
        active = lambda: self.vars['nmr_j'].get() and self.vars['nmr_j_own_theory'].get()
        self.field(g, 'Функционал J', 'nmr_j_functional', when=active)
        self.field(g, 'Базис J (рекомендуется pcJ-n)', 'nmr_j_basis', when=active)
        self.field(g, 'Пары ядер', 'nmr_j_pairs', ['auto', 'HH', 'CH', 'CC', 'HH,CH', 'HH,CH,CC'], when=lambda: self.vars['nmr_j'].get())
        self.field(g, 'SpinSpinRThresh, Å', 'nmr_j_radius_a', when=lambda: self.vars['nmr_j'].get())
        g = self.group(self.advanced, 'GIAO / спектральная модель')
        self.field(g, 'Tau для meta-GGA', 'nmr_tau', ['Dobson', 'GI', 'MS', '0'])
        self.field(g, 'Подробность eprnmr', 'nmr_printlevel')
        self.field(g, 'Слияние линий, Гц', 'nmr_coalescence_hz')
        self.field(g, 'Допуск автоэквивалентности, ppm', 'nmr_equiv_tolerance_ppm')
        g = self.group(self.advanced, 'Магнитный CP-SCF · eprnmr')
        self.field(g, 'Свои параметры решателя', 'cp_custom')
        for title, key, options in [('Решатель', 'cp_solver', ['Pople', 'DIIS', 'CG']), ('Допуск', 'cp_tolerance', None), ('Максимум итераций', 'cp_maxiter', None), ('Векторов DIIS', 'cp_maxdiis', None), ('LevelShift, Eh', 'cp_shift', None)]:
            self.field(g, title, key, options, when=lambda: self.vars['cp_custom'].get())

def vibronic(f):
    v = f.vars
    main,method,advanced,shape=f.pages(f.basic,['Спектр','PES / моды','PES / энергия','Контур'])
    g = f.group(main, 'ORCA ESD')

    def preset(method):
        for key, value in {'esd_method': method, 'esd_usej': method == 'AH', 'esd_samefreq': method != 'AH', 'esd_doht': False}.items():
            v[key].set(value)
        f.refresh();f.changed.emit()
    from .wizard_widgets import SegmentedChoice
    f.preset_segments=SegmentedChoice([('VG','Быстрый · VG'),('AHAS','Баланс · AHAS'),('AH','Подробный · AH')],equal=True,compact=True)
    f.preset_segments.changed.connect(preset);f.add_control(g,f.preset_segments,wide=True)
    for title, key, options in [('Тип спектра', 'esd_spectrum', {'abs': 'Поглощение S₀ → Sₙ', 'fluor': 'Флуоресценция Sₙ → S₀', 'both': 'Поглощение и флуоресценция'}), ('TDA (без флага — TDDFT)', 'tda', None), ('Singlet NRoots', 'esd_roots', None), ('Корни поглощения', 'esd_states', None), ('Корень флуоресценции', 'esd_fluor_root', None), ('Минимизировать S₀ на этом уровне', 'esd_gs_optimize', None), ('Herzberg–Teller (FC+HT)', 'esd_doht', None), ('Температура, K (0 разрешён)', 'esd_temp_k', None), ('Совместимые нативные стадии из кэша', 'esd_reuse', None)]:
        f.field(g, title, key, options)
    g = f.group(method, 'Поверхность и координаты')
    for title, key, options in [('Приближение PES', 'esd_method', METHODS), ('Координаты', 'esd_coordsys', ['INT', 'CART', 'WINT', 'FCWL', 'FCWS']), ('Вращения Душинского USEJ', 'esd_usej', None), ('Равные частоты SAMEFREQ', 'esd_samefreq', None), ('Масштаб частот ESD', 'esd_scaling', None), ('Отсечка мягких мод, см⁻¹', 'esd_tcut_cm1', None), ('Мнимые частоты', 'esd_ifreq', {'LEAVE': 'Сохранить (LEAVE)', 'REMOVE': 'Исключить (REMOVE)', 'POSITIVE': 'Заменить модулем (POSITIVE)'}), ('Атомы Hybrid Hessian, от 1', 'esd_hybrid_atoms', None)]:
        f.field(g, title, key, options, tip='\n'.join(METHODS.values()) if key == 'esd_method' else None, when=(lambda: v['esd_method'].get() in ('HHBS', 'HHAS')) if key == 'esd_hybrid_atoms' else None)
    f.action(g, 'Выбрать атомы HH в 3D…', f.pick_callback('esd_hybrid_atoms'))
    g = f.group(method, 'Выбор мод для повторного расчёта')
    for title, key, options in [('Список мод, от 1', 'esd_modes', None), ('Действие со списком', 'esd_mode_action', {'LEAVE': 'Только выбранные', 'REMOVE': 'Исключить выбранные'}), ('SINGLEMODE, отдельные спектры', 'esd_single_modes', None)]:
        f.field(g, title, key, options)
    g = f.group(shape, 'Ширина и диапазон · см⁻¹')
    for title, key, options in [('Форма линии', 'esd_lines', ['DELTA', 'LORENTZ', 'GAUSS', 'VOIGT']), ('Лоренц FWHM', 'esd_lorentz_fwhm_cm1', None), ('Гаусс FWHM', 'esd_gauss_fwhm_cm1', None), ('Нижняя граница', 'esd_min_cm1', None), ('Верхняя граница', 'esd_max_cm1', None), ('Спектральный шаг SPECRES', 'esd_resolution_cm1', None), ('Ось при открытии', 'esd_unit', ['WN', 'EV', 'NM'])]:
        f.field(g, title, key, options)
    derivatives,grid=f.pages(f.advanced,['Производные','Сетка / контроль'])
    g = f.group(derivatives, 'HT / response')
    for title, key, options in [('Быстрые производные FASTDER', 'esd_fastder', None), ('Центральные разности', 'esd_centraldiff', None), ('sTDA для производных', 'esd_stda', None), ('Смещение DELQ', 'esd_delq', None), ('Проверять сходимость производных', 'esd_convder', None), ('Печатать HT-производные PRINTVIB', 'esd_printvib', None)]:
        f.field(g, title, key, options)
    original = f.advanced
    f.advanced = derivatives
    f.td_advanced()
    f.advanced = original
    g = f.group(grid, 'Корреляционная функция / FFT')
    f.field(g, 'Автоматическая сетка ORCA', 'esd_auto_grid')
    for title, key in [('NPOINTS (степень 2)', 'esd_npoints'), ('MAXTIME, a.u. времени', 'esd_maxtime_au')]:
        f.field(g, title, key, when=lambda: not v['esd_auto_grid'].get())
    for title, key in [('Только подготовить гессианы', 'esd_writehess'), ('PRINTLEVEL', 'esd_printlevel'), ('Разрешить неустойчивый GS (эксперт)', 'esd_allow_gs_imaginary'), ('Допуск мнимой частоты, см⁻¹', 'esd_imaginary_tol_cm1')]:
        f.field(g, title, key)
    f.field(g, 'Метод исходных частот', 'frequency_method', {'analytic': 'Freq', 'numerical': 'NumFreq'})
    f.frequency(grid)
    f.cp(grid)
    g = f.group(grid, 'ES · численный гессиан (независимо от GS)')
    for title, key in [('Смещение, bohr', 'esd_es_increment_bohr'), ('Центральные разности ES', 'esd_es_central_diff'), ('NumHessTransInvar ES', 'esd_es_trans_invar')]:
        f.field(g, title, key)
    g = f.group(advanced, 'Геометрический шаг / обновление частот')
    for title, key, options in [('Шаг', 'esd_geomstep', ['AUGHESS', 'QN']), ('Масштаб шага', 'esd_stepscaling', None), ('APPROXADEN', 'esd_approxaden', None), ('UPDATEFREQERR', 'esd_uffreqerr', None), ('UF_DELE', 'esd_uf_dele', None), ('USEB', 'esd_useb', None), ('Фиксировать атомы шага, от 1', 'esd_stepconstr', None)]:
        f.field(g, title, key, options)
    f.action(g, 'Выбрать фиксированные атомы…', f.pick_callback('esd_stepconstr'))
    g = f.group(advanced, 'AH · отслеживание состояния')
    f.field(g, 'Расширенный TD-решатель на этапе оптимизации ES', 'excited_solver_defaults', tip='Для оптимизации ES: MaxDim не менее 10, MaxIter не менее 200. Пороги и модель не меняются.')
    for title, key in [('FIRKeepFirstRef', 'excited_keep_first'), ('Минимальное перекрытие', 'excited_min_overlap'), ('Энергетическое окно, eV', 'excited_energy_window_ev')]:
        f.field(g, title, key, when=lambda: v['esd_method'].get() == 'AH')
    g = f.group(advanced, 'Явные переопределения перехода')
    f.field(g, 'Свой DELE', 'esd_custom_dele')
    f.field(g, 'DELE, см⁻¹', 'esd_dele_cm1', when=lambda: v['esd_custom_dele'].get())
    f.field(g, 'Свой TDIP (только FC)', 'esd_custom_tdip')
    f.field(g, 'TDIP x y z [Re/Im], a.u.', 'esd_tdip_au', when=lambda: v['esd_custom_tdip'].get())
    f.field(g, 'Масштаб TDIP', 'esd_tdip_scaling')

def epr(f):
    v = f.vars
    main, nuclear, sample = f.pages(f.basic, ['Магнитные свойства', 'Ядра', 'Образец / CW'])
    g = f.group(main, 'ORCA · открытая оболочка')
    for title, key in [('g-тензор', 'epr_gtensor'), ('HFC-тензоры', 'epr_hfc'), ('Спиновая плотность CUBE', 'epr_spin_density'), ('ZFS (только S ≥ 1)', 'epr_zfs')]:
        f.field(g, title, key)
    g = f.group(main, 'Уровень HFC')
    f.field(g, 'Отдельный уровень теории', 'epr_hfc_own')
    for title, key in [('Метод', 'epr_hfc_functional'), ('Базис', 'epr_hfc_basis')]:
        f.field(g, title, key, when=lambda: v['epr_hfc_own'].get())
    g = f.group(nuclear, 'Расчёт HFC')
    for title, key, options in [('Выбор ядер', 'epr_nuclei_mode', {'all': 'Все поддерживаемые магнитные', 'elements': 'По элементам', 'atoms': 'Атомы из геометрии'}), ('Элементы через пробел', 'epr_elements', None), ('Атомы, номера от 1', 'epr_atoms', None), ('Изотопы элементов, JSON', 'epr_isotopes', None), ('Изотопы отдельных атомов, JSON', 'epr_atom_isotopes', None), ('Ферми-контакт AISO', 'epr_aiso', None), ('Спин-диполь ADIP', 'epr_adip', None), ('Орбитальный AORB', 'epr_aorb', None)]:
        f.field(g, title, key, options)
    f.action(g, 'Выбрать HFC-атомы в 3D…', f.pick_callback('epr_atoms'))
    g = f.group(sample, 'Экспериментальная модель · S=1/2, быстрое вращение')
    for title, key, options in [('Частота, GHz', 'epr_frequency_ghz', None), ('FWHM, mT', 'epr_linewidth_mt', None), ('Центр поля, mT (0 — авто)', 'epr_field_center_mt', None), ('Диапазон, mT', 'epr_field_width_mt', None), ('Точек', 'epr_points', None), ('Форма', 'epr_line_shape', ['lorentzian', 'gaussian']), ('Первая производная', 'epr_derivative', None), ('Нормировать', 'epr_normalize', None), ('Изотопный состав', 'epr_sample', {'major': 'Основные изотопы', 'natural': 'Природный состав', 'custom': 'Своё обогащение'}), ('Доли изотопов, JSON', 'epr_enrichment', None)]:
        f.field(g, title, key, options)
    response, zfs, simulation = f.pages(f.advanced, ['Отклик / g', 'ZFS', 'CW / ресурсы'])
    g = f.group(response, 'g / SOC')
    for title, key, options in [('Начало координат', 'epr_origin', ['GIAO', 'CenterOfMass', 'CenterOfElCharge', 'CenterOfNucCharge', 'CenterOfSpinDens']), ('SOC-оператор', 'epr_soc_operator', ['SOMF(1X)', 'RI-SOMF(1X)', 'SOMF(4X)']), ('Скалярная релятивистика', 'epr_relativistic', ['none', 'ZORA', 'DKH2', 'X2C']), ('Вклады g, 1e/2e', 'epr_print_contributions', None), ('Двухэлектронный GIAO SOC', 'epr_soc2el', None), ('PRINTLEVEL', 'epr_printlevel', None), ('Допуск отклонения <S²>', 'epr_spin_contamination_tol', None)]:
        f.field(g, title, key, options)
    g = f.group(response, 'Магнитный CP-SCF · %eprnmr')
    f.field(g, 'Свои настройки CP-SCF', 'cp_custom')
    for title, key, options in [('Решатель', 'cp_solver', ['Pople', 'CG', 'DIIS']), ('Допуск', 'cp_tolerance', None), ('Итераций', 'cp_maxiter', None), ('Векторов DIIS', 'cp_maxdiis', None), ('LevelShift', 'cp_shift', None)]:
        f.field(g, title, key, options, when=lambda: v['cp_custom'].get())
    g = f.group(zfs, 'Расщепление в нулевом поле')
    for title, key, options in [('D tensor', 'epr_dtensor', ['ss', 'so', 'ssandso']), ('DSS', 'epr_dss', ['uno', 'direct']), ('DSOC', 'epr_dsoc', ['cp', 'qro', 'pk', 'cvw'])]:
        f.field(g, title, key, options, when=lambda: v['epr_zfs'].get())
    g = f.group(simulation, 'Постобработка / ограничения комбинаторики')
    for title, key, options in [('Эквивалентность', 'epr_equivalence', ['auto', 'manual', 'none']), ('Ручные группы: 2 3 4; 7 8', 'epr_equiv_groups', None), ('Слияние линий, MHz', 'epr_line_merge_mhz', None), ('Предел числа линий CW', 'epr_max_lines', None), ('Масштаб интенсивности', 'epr_vertical_scale', None), ('Шаг спиновой CUBE, Å', 'epr_spin_spacing_a', None)]:
        f.field(g, title, key, options)
