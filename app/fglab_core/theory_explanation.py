"""Readable advisory summaries; full machine records stay in workflow JSON."""
GROUPS = {
    'carbonyl':'карбонил', 'aldehyde':'альдегид', 'ketone':'кетон',
    'nitrile':'нитрил', 'nitro':'нитрогруппа', 'amide':'амид', 'amine':'амин',
    'arylamine':'ариламин', 'hydroxyl':'OH', 'carboxyl':'карбоксил/карбоксилат',
    'sulfone':'сульфон', 'quinone':'хиноидный фрагмент', 'imide':'имид',
    'triazine':'триазин', 'pyrrole_n':'пиррольный N', 'pyridine_n':'пиридиновый N',
    'thiophene':'тиофен', 'bodipy_candidate':'BODIPY-подобное ядро',
    'boron_acceptor':'трёхкоординационный B', 'nitroxide':'нитроксидный центр',
    'peroxide':'пероксид', 'halogen':'галоген', 'chalcogen':'S/Se/Te',
}

def structure(profile):
    p=profile
    status={'trusted':'таблица связей из исходного файла', 'perceived':'связи восприняты по координатам',
            'ambiguous':'неоднозначная структура', 'failed':'структура не распознана',
            'pending':'анализ выполняется'}.get(p.get('graph_status'),'анализ не выполнен')
    def value(key):return str(p[key]) if p.get(key) is not None else 'не установлено'
    lines=[status, '', f"Атомов: {p.get('atoms',0)}; тяжёлых: {p.get('heavy_atoms',0)}",
           f"Заряд: {p.get('charge',0):+d}; мультиплетность: {p.get('multiplicity',1)}; электронов: {p.get('electron_count',0)}",
           'Компонент: '+value('fragment_count'),
           'Радикальных электронов в графе: '+value('graph_radical_electrons'),
           'Ароматических циклов: '+value('aromatic_rings'),
           'Наибольший конденсированный ароматический фрагмент, циклов: '+value('largest_fused_aromatic_rings'),
           'Наибольший π-фрагмент, атомов: '+value('largest_pi_atoms'),
           'Диаметр π-графа, связей: '+value('pi_diameter'),
           'Вращаемых связей: '+value('rotatable_bonds'),
           'Амидных участков: '+str(len(p.get('amide_cistrans_sites',[]))),
           'Макроцикл: '+('да' if p.get('macrocycle') else 'нет' if 'macrocycle' in p else 'не установлено')]
    if p.get('planarity_rms_a') is not None:lines.append(f"Отклонение главного π-фрагмента от плоскости, RMS: {p['planarity_rms_a']:.3f} Å")
    for flag in p.get('geometry_flags',[])[:10]:lines.append('Проверить геометрию: '+('–'.join(str(i+1) for i in flag['atoms']))+f"; {flag['distance_a']:.3f} Å")
    lines+=['', 'Распознанные фрагменты (номера атомов от 1):']
    for name,matches in p.get('motifs',{}).items():
        examples=['–'.join(str(i+1) for i in match) for match in matches[:8]]
        lines.append(GROUPS.get(name,name)+': '+', '.join(examples)+(' …' if len(matches)>8 else ''))
    if not p.get('motifs'):lines.append('Не установлены.' if p.get('groups') is None else 'Специальные фрагменты из текущей библиотеки не найдены.')
    pairs=p.get('donor_acceptor_pairs',[])
    lines+=['', 'Донорно-акцепторные пути:']
    if not pairs:lines.append('Структурных признаков не найдено.' if p.get('ct_status')!='unknown' else 'Не установлены.')
    for pair in pairs[:12]:
        path=pair.get('pi_path_bonds');route=f'непрерывный π-путь: {path} связей' if path is not None else 'непрерывного π-пути нет'
        lines.append(f"{pair['donor_atom']+1} → {pair['acceptor_atom']+1}: {route}; расстояние {pair['distance_a']:.2f} Å")
    lines+=['Это структурные признаки для выбора предварительного протокола. Характер электронного состояния и реальный CT требуют анализа расчёта.', '',
            f"Геометрических кандидатов H-связей/переноса протона: {len(p.get('hbond_candidates',[]))}",
            'Изотопно меченных атомов: '+str(len(p.get('isotopes',[]))), '',
            'Ограничения: '+('; '.join(p.get('diagnostics',[])) or 'электронное состояние, S² и локализация орбиталей не определяются по графу.')]
    return '\n'.join(lines)

def cost_summary(cost):
    lines=['Относительная трудоёмкость: '+cost.get('class','не определена')]
    n=cost.get('basis_functions');interval=cost.get('basis_functions_interval')
    if n:lines.append(f'Оценка числа базисных функций: {n} (сферические AO).')
    elif interval:lines.append(f'Оценка числа базисных функций: {interval[0]}–{interval[1]}.')
    else:lines.append('Число базисных функций для этого случая не установлено.')
    lower=cost.get('dense_8_matrix_lower_bound_mb')
    if lower is not None:lines.append(f'Восемь плотных матриц AO: {lower:.1f} МБ. Это нижний ориентир, а не пик памяти ORCA.')
    labels={'gas_minimum':'Газовый минимум', 'atomic_references':'Атомные референсы', 'solvation_single_point':'Растворная поправка SP', 'ground_minimum':'Минимум S₀', 'ground_hessian':'Гессиан S₀', 'vertical_td':'Вертикальные возбуждения', 'excited_minima':'Минимумы возбуждённых состояний', 'excited_hessians':'Гессианы возбуждённых состояний', 'uv':'УФ-спектр', 'charges':'Заряды', 'polarizability':'Поляризуемость', 'epr':'ЭПР', 'pes':'Точки скана PES', 'excited_opt':'Оптимизация возбуждённого состояния', 'optimization':'Оптимизация', 'compatible_minimum':'Совместимый минимум (переиспользуется при полном совпадении)',
            'hessian':'Гессиан', 'hessians':'Гессианы', 'ground_and_excited_minima':'Минимумы основного и возбуждённого состояний',
            'reference_and_ionic_minima':'Минимумы исходного и ионных состояний', 'unique_state_geometry_energies':'Уникальные энергии зарядового цикла',
            'delta_scf_states':'Состояния ΔSCF', 'ionic_minima':'Ионные минимумы', 'shielding_and_reference':'Экранирование и референс',
            'J':'Спин-спиновые константы', 'esd':'Вибронный спектр'}
    for row in cost.get('workflow',[]):
        title=labels.get(row['operation'],row['operation']);count=row.get('count');line=title+(f': {count}' if count is not None else '')
        evaluations=row.get('gradient_evaluations_approx') or row.get('excited_gradient_evaluations_approx')
        if evaluations:line+=f'; около {evaluations} вычислений градиента'
        lines.append('• '+line)
    lines.append('Число SCF-шагов, время и реальный пик памяти заранее не калиброваны. Профиль «Проверка» не запускает дополнительные расчёты автоматически.')
    return '\n'.join(lines)
