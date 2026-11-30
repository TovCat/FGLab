"""Versioned property/state protocols with structural evidence and honest limits."""
from pathlib import Path
from functools import lru_cache
import copy,json
from .theory_features import basic
VERSION='2026-10-26-2'

@lru_cache(maxsize=1)
def evidence_registry():return json.loads(Path(__file__).with_name('theory_evidence.json').read_text())

def characterize(molecule,charge=0,multiplicity=1):
    if molecule is None:return basic([],int(charge),int(multiplicity))
    from .theory_profile import packet,compute
    return compute(packet(molecule,charge,multiplicity))

def recommend(kind,molecule=None,charge=0,multiplicity=1,geometry=None,*,profile=None,options=None,budget=None,preference='balanced',engine_version=None):
    from .theory_cost import estimate
    f=copy.deepcopy(profile) if profile is not None else characterize(molecule,charge,multiplicity);options=options or {};budget=budget or {};settings={};reasons=[];notes=[];rules=[];checks=[];evidence=[];status='recommended';inherit=False;candidates=[];deferred=[]
    def rule(key,text,refs=(),severity='preference'):
        rules.append({'id':key,'effect':severity,'explanation':text,'evidence':list(refs)});evidence.extend(refs)
        (notes if severity in ('requires_review','diagnostic','information','hard_gate') else reasons).append(text)
    def candidate(key,values,refs,goal):
        from .theory_capabilities import check
        row={'id':key,'settings':values,'evidence_ids':list(refs),'goal':goal,'capability':check(kind,values,f,options),'cost':estimate(kind,f,values,options)};candidates.append(row);evidence.extend(refs);return row
    valid_graph=f.get('graph_status') in ('trusted','perceived');groups=set(f.get('groups') or []) if valid_graph else set();ct=f.get('ct_status','unknown') if valid_graph else 'unknown';pi=(f.get('largest_pi_atoms') or 0) if valid_graph else 0;flex=valid_graph and ((f.get('rotatable_bonds') or 0)>=4 or bool(f.get('amide_cistrans_sites')) or f.get('macrocycle',False))
    if molecule is None or not f.get('atoms'):status='provisional';rule('no_molecule','Сначала выберите молекулу; структурный анализ ещё не выполнен.',severity='information')
    if not f.get('parity_valid',False):status='unsupported';rule('electron_parity','Число электронов несовместимо с заданной мультиплетностью.',severity='hard_gate')
    if not valid_graph:
        status='provisional' if status=='recommended' else status;rule('graph_unknown','Связность не подтверждена: рекомендации опираются на состав и заданное состояние; отсутствие CT не установлено.',severity='diagnostic');checks.append('Проверить таблицу связей и явные H.');notes.extend(f.get('diagnostics',[]))
    if f.get('geometry_flags'):
        status='requires_review';rule('geometry_consistency','Найдены экстремальные длины связей или наложения атомов. Проверьте исходную геометрию; координаты автоматически не исправлялись.',severity='requires_review')
    if f.get('fragment_count',1)>1:
        status='requires_review';rule('multiple_components','Найдены несколько несвязных компонент. Подтвердите частицу/ионную пару/димер и полный заряд; противоион не удалялся.',('S01',),'requires_review')
    if f.get('transition_metal') or f.get('z_max',0)>54:
        status='requires_review';rule('metal_spin_or_heavy_domain','Вне автоматического органического портфеля: нужны спиновая модель и согласованные ECP/релятивистский гамильтониан.',('S42',),'requires_review')
    if (f.get('largest_fused_aromatic_rings') or 0)>=4 or groups & {'quinone','bodipy_candidate'}:
        status='provisional' if status=='recommended' else status;rule('sensitive_chromophore','Конденсированное/хиноидное или BODIPY-подобное ядро: обычный DFT-профиль предварителен. Это не диагноз многоконфигурационности.',('S24','S27'),'diagnostic')
    if f.get('graph_radical_electrons',0)>0 and int(multiplicity)==1:
        status='diagnostic_first';rule('spin_coupled_graph','Радикальные центры при синглетной мультиплетности: проверить spin coupling / broken symmetry; граф не задаёт электронное решение.',('S01',),'diagnostic')
    if flex:
        rule('ensemble','Гибкость/амидная изомерия: несколько конкурирующих минимумов могут быть важнее более дорогой единичной точки.',('S35','S64'),'diagnostic');checks.append('Конформеры/торсионные минимумы: отдельный явный запрос; автоматически не запускаются.')
    polar=f.get('anion') or f.get('zwitterion') or ct in ('through_bond_CT_candidate','through_space_CT_candidate')
    ordinary=f.get('z_max',0)<=36 and not f.get('transition_metal')
    if kind=='geometry':
        delocal=(f.get('open_shell') or f.get('charge')!=0) and (pi>=12 or len(f.get('redox_site_candidates',[]))>2)
        if f.get('anion') or delocal:
            values={'functional':'PBE0-D3BJ','basis':'ma-def2-SVP' if f.get('anion') else 'def2-SVP','opt_convergence':'tight','scf_convergence':'verytight'}
            rule('geometry_tail_or_localization','Анион требует diffuse-функций; заряд/спин на протяжённом π-фрагменте требует контроля локализации. Гибрид — рабочий кандидат, не универсальный победитель.',('S01','S31'))
            candidate('geometry_balanced',values,('S01','S31'),'Геометрия и контроль ионной/делокализованной формы')
        else:
            values={'functional':'R2SCAN-3C','basis':'def2-mTZVPP','opt_convergence':'tight','scf_convergence':'verytight'};rule('geometry_composite','r²SCAN-3c: согласованные геометрия, специальный базис, D4 и gCP; хороший рабочий компромисс для основной органики.',('S04',));candidate('geometry_balanced',values,('S04',),'Рабочая геометрия')
        checks.append('Сходимость, правильная химическая форма и значимые торсионы; при необходимости stability/S².')
        deferred=['B97-3c / Native-GFN2-xTB / GOAT: отдельные неинтегрированные протоколы подготовки/поиска.','ωB97X-3c: нужна собственная фиксированная identity, не произвольный vDZP.']
    elif kind in ('ir','gibbs','pes'):
        inherit=geometry is not None
        if geometry:values={k:geometry[k] for k in __import__('fglab_core.molecule_workflow',fromlist=['THEORY_KEYS']).THEORY_KEYS if k in geometry}
        else:values=recommend('geometry',molecule,charge,multiplicity,profile=f)['settings']
        if kind=='ir':values['frequency_scale_auto']=True
        if kind=='pes':values['pes_relaxed']=True
        rule('same_surface','Метод, базис, среда и численные параметры согласуются с оптимизацией. Частоты требуют стационарности на поверхности Hessian.',('S12','S13'));candidate(kind+'_same_surface',values,('S12','S13'),'Согласованная потенциальная поверхность')
        if options.get('ir_thermochemistry'):
            rule('formation_thermochemistry','Термохимия образования использует отдельный газовый минимум, Hessian и атомные референсы; растворная поправка — отдельный SP. Растворный минимум не подменяет газовый.',('S12','S13'),'information')
        checks.append('Raw и scaled частоты отдельно; мнимые/мягкие моды не исправляются коэффициентом масштабирования.')
        if f.get('hbond_candidates'):rule('hydrogen_bond_modes','Водородные связи/перенос H: глобальное масштабирование особенно ограничено.',('S14',),'diagnostic')
        if f.get('isotopes') and kind in ('ir','gibbs'):status='requires_review';notes.append('Изотопы сохранены в графе; проверьте, что массы реально передаются частотному движку.')
    elif kind=='nmr':
        values={'functional':'PBE0','basis':'aug-pcSseg-1' if f.get('anion') else 'pcSseg-1','nmr_j_own_theory':True,'nmr_j_functional':'PBE0','nmr_j_basis':'pcJ-1'}
        rule('magnetic_observables','Экранирование и J используют разные специализированные базисы; TMS должен соответствовать уровню и среде.',('S16','S17','S19'));candidate('nmr_balanced',values,('S16','S17'),'Рутинные ¹H/¹³C экранирования и отдельные J')
        candidate('nmr_check',{**values,'basis':'aug-pcSseg-2' if f.get('anion') else 'pcSseg-2','nmr_j_basis':'pcJ-2'},('S16','S19'),'Выборочная проверка чувствительных сигналов')
        if f.get('open_shell'):status='unsupported';rule('paramagnetic_nmr','Парамагнитный ЯМР не интегрирован в текущий сценарий FGLab.',severity='hard_gate')
        if f.get('z_max',0)>18:status='requires_review';notes.append('Тяжёлые заместители: проверить HALA/SOC и применимость нерелятивистского маршрута экранирования.')
        if options.get('nmr_j',False) and not set(f['elements'])<=set('H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar'.split()):status='requires_review';notes.append('Покрытие pcJ и heavy-atom-on-light-atom эффекты требуют специального маршрута; глобальная подмена на def2 не выполнена.')
        checks.extend(['Подтвердить ядра/эквивалентность и конформерное усреднение.','pcJ-1 — предварительный baseline, не перенос численного рейтинга pcJ-2.'])
    elif kind=='epr':
        basis='EPR-III' if 'nitroxide' in groups else 'EPR-II';values={'functional':'B3LYP','basis':basis,'epr_hfc_functional':'B3LYP','epr_hfc_basis':basis,'epr_hfc_own':False}
        rule('local_hfc','HFC и g — разные наблюдаемые. Нитроксидный/другой радикальный центр учитывается отдельно от общего размера молекулы.',('S20','S21'));candidate('epr_balanced',values,('S20','S21'),'Простая органическая открытая оболочка')
        if int(multiplicity)<2:status='unsupported';rule('epr_spin','Для этого ЭПР-сценария требуется заданное открытооболочечное состояние.',severity='hard_gate')
        if not set(f['elements'])<=set('H B C N O F'.split()):status='requires_review';notes.append('EPR-II/III не покрывают все элементы этой структуры. Нужны проверенный базис/гамильтониан; этот кандидат не применяется автоматически.')
        notes.append('ORCA B3LYP использует VWN5; рейтинг Gaussian B3LYP/VWN3 не переносится автоматически.')
        checks.extend(['SCF stability, S² и локализация спиновой плотности.','Для дублета ZFS отсутствует; g/HFC/ZFS не имеют общего рейтинга точности.']);deferred=['pcH-2 и локально плотный magnetic basis: требуется интеграционная проверка.']
    elif kind in ('uv','excited_opt','vibronic','photophysics'):
        use_rsh=ct in ('through_bond_CT_candidate','through_space_CT_candidate') or pi>=18;method='CAM-B3LYP' if use_rsh else 'PBE0';basis='ma-def2-TZVP' if use_rsh or f.get('anion') or options.get('rydberg') else 'def2-TZVP';tda=options.get('excited_spin')=='triplet'
        values={'functional':method,'basis':basis,'tda':tda};rule('excited_topology','Непрерывный D–A π-путь / близкое расположение D–A или протяжённый π-фрагмент повышает приоритет RSH и diffuse.' if use_rsh else 'Обычный валентный TDDFT baseline: число ароматических колец само по себе не назначает CAM-B3LYP.',('S23','S24','S26'));candidate('excited_balanced',values,('S23','S24','S26'),'Энергии и идентичность возбуждённых состояний')
        candidate('excited_fast',{**values,'basis':'ma-def2-SVP' if use_rsh or f.get('anion') or options.get('rydberg') else 'def2-SVP'},('S01','S26'),'Предварительный расчёт; обязательная проверка базисной чувствительности')
        if f.get('open_shell'):status='unsupported';rule('excited_reference','Текущий S/T workflow FGLab требует замкнутого синглетного референса; радикальные возбуждения им не подменяются.',severity='hard_gate')
        if use_rsh:checks.append('Характер состояния: NTO/transition density. Структура не доказывает CT; near-degenerate и inter-CT требуют отдельной проверки.')
        if 'bodipy_candidate' in groups:notes.append('Сравнение BODIPY не переносится автоматически на эмиссию; double hybrids не запускаются скрыто.')
        if kind in ('excited_opt','vibronic','photophysics'):checks.append('Root following, соответствие минимумов/Hessians и полный бюджет многоэтапной ветви.')
    elif kind=='polarizability':
        values={'functional':'PBE0','basis':'def2-TZVPD'};rule('response_diffuse','Property-optimized diffuse базис для электрического отклика; augmentation сохраняется и у быстрого варианта.',('S08','S11'));candidate('alpha_balanced',values,('S08','S11'),'Статический тензор α');candidate('alpha_fast',{**values,'basis':'def2-SVPD'},('S08',),'Более дешёвый предварительный отклик с diffuse-функциями');checks.append('Анизотропия и чувствительность к базису; статическая α не равна dynamic/excited response.')
    elif kind in ('ip_ea','reorganization'):
        values={'functional':'PBE0-D3BJ','basis':'ma-def2-TZVP' if kind=='ip_ea' else 'ma-def2-SVP','opt_convergence':'tight','scf_convergence':'verytight'}
        for key,delta in [('cation_multiplicity',-1),('anion_multiplicity',1)]:values[key]=1+(f['electron_count']+delta)%2
        rule('consistent_charge_cycle','Один метод/базис/среда для всего ΔSCF/четырёхточечного цикла. Diffuse нужны будущему аниону, включая нейтральный старт.',('S01','S31'));candidate('cycle_balanced',values,('S01','S31'),'Согласованный зарядовый цикл')
        candidate('cycle_check',{**values,'basis':'ma-def2-TZVP'},('S31','S32'),'Проверка минимальной геометрии/локализации и базисной чувствительности')
        checks.extend(['Вертикальные, адиабатические и redox величины имеют разные определения.','Связанность аниона; конкурирующие спины/минимумы и локализация заряда.'])
        if f.get('open_shell'):status='requires_review' if status!='unsupported' else status;notes.append('Чётность ионных спинов соблюдена, но singlet/triplet либо doublet/quartet ordering нужно проверить отдельно.')
    elif kind in ('charges','dipole','density','dimer','attachment_energy','coupling','site_energy'):
        values={'functional':'PBE0-D3BJ' if kind in ('dimer','attachment_energy','coupling') else 'PBE0','basis':'ma-def2-TZVP' if polar else 'def2-TZVP'}
        rule('electronic_property','Умеренный hybrid single point; частичный заряд зависит от схемы, а добавочная дисперсия не улучшает SCF-плотность сама по себе.',('S09','S10','S40'));candidate('electronic_balanced',values,('S09','S10','S40'),'Электронное свойство на выбранной геометрии')
        candidate('electronic_fast',{**values,'basis':'ma-def2-SVP' if polar else 'def2-SVP'},('S01','S10'),'Предварительный single point')
        if kind in ('dimer','attachment_energy','coupling','site_energy'):checks.append('Фрагменты, BSSE/нормировка, симметрия, среда и конвенции transport; это не смена физической модели.')
        if f.get('charge'):notes.append('Диполь иона зависит от начала координат; сохраняйте origin.')
    else:
        status='unsupported';rule('scenario_not_integrated','Для этой наблюдаемой нет автоматического исполнимого протокола FGLab; похожее свойство не является заменой.',severity='hard_gate')
    # Conservative applicability gates precede cost/preference selection.
    eligible=[r for r in candidates if r['capability']['fglab_integrated']]
    if candidates and not eligible:
        status='unsupported';rule('operation_capability','; '.join(dict.fromkeys(issue for row in candidates for issue in row['capability']['issues'])),severity='hard_gate')
    if eligible:
        choice=next((row for row in eligible if row['id'].endswith('_fast')),eligible[0]) if preference=='fast' else next((row for row in eligible if row['id'].endswith('_check')),eligible[0]) if preference=='check' else eligible[0]
        if preference not in ('fast','balanced','check'):raise ValueError('Неизвестный профиль бюджета.')
        if f.get('transition_metal') or f.get('z_max',0)>54:choice=None
        if choice:
            settings=copy.deepcopy(choice['settings']);selected=choice['id'];cost=choice['cost']
            lower=cost.get('dense_8_matrix_lower_bound_mb');total=float(budget.get('cores',1))*float(budget.get('memory_per_core_mb',512))
            if lower is not None and lower>total:status='requires_review';rule('memory_lower_bound','Даже нижняя оценка плотных матриц больше запрошенного бюджета. Уменьшите объём задачи или задайте достаточную память; обязательные функции базиса не удалялись.',severity='requires_review')
        else:settings={};selected=None;cost={'calibration':'unknown','class':'не определена'}
    else:selected=None;cost={'calibration':'unknown','class':'не определена'}
    if any(row['effect']=='hard_gate' for row in rules):status='unsupported'
    if status=='unsupported':settings={};selected=None
    if kind=='epr' and not set(f['elements'])<=set('H B C N O F'.split()):settings={};selected=None
    if not ordinary and kind in ('nmr','epr'):settings={};selected=None
    if options.get('solvent','gas')!='gas':rule('environment','Растворитель задан пользователем; граф не выбирает среду. Континуум не описывает автоматически специфическую сольватацию и CT emission.',('S39','S48'),'diagnostic')
    refs=[]
    for key in dict.fromkeys(evidence):
        if key in evidence_registry():refs.append(copy.deepcopy(evidence_registry()[key]))
    return {'schema_version':'theory-recommendation-2','version':VERSION,'kind':kind,'status':status,'features':f,'inherit_optimization':inherit,'settings':settings,'recommended_settings':copy.deepcopy(settings),'selected_protocol':selected,'candidates':candidates,'reasons':reasons,'notes':list(dict.fromkeys(notes)),'required_checks':list(dict.fromkeys(checks)),'rules_fired':rules,'evidence':refs,'sources':{r['id']:r['url'] for r in refs if r['url']},'cost':cost,'preference':preference,'expected_error':None,'coverage':'partly_covered' if status in ('recommended','provisional') else 'requires_review','engine_version':engine_version,'deferred':deferred,'automatic_extra_calculations':False}
