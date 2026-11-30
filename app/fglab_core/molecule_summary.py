"""Readable overview of current native molecular results."""
from .molecule_settings import CALCULATIONS,SOLVENTS
from .models import HARTREE_V

def format_summary(summary):
    settings=summary.get('settings',{})
    text=['Молекула: '+summary.get('molecule','—'),'Расчёт: '+CALCULATIONS.get(summary.get('calculation'),summary.get('calculation','—')),
          'Движок: '+summary.get('engine','—'),'Уровень теории: '+settings.get('functional','—')+'/'+settings.get('basis','—'),
          'Среда: '+SOLVENTS.get(settings.get('solvent','gas'),settings.get('solvent','gas')),('Общая энергия: '+format(summary['energy_hartree'],'.12f')+' Eh' if 'energy_hartree' in summary else 'Энергия ещё не сохранена'),'Геометрия оптимизирована: '+('да' if summary.get('optimized') else 'нет'),
          '─'*34,'']
    if 'pes' in summary:
        p=summary['pes'];text.extend([f"PES: {p['points']} точек; атомы {p['atoms_1based']}; оптимизация остальных координат: {p.get('relaxed',False)}",f"Минимальная точка: {p['minimum_point']}; диапазон рассчитанных энергий: {p['sampled_range_kjmol']:.6f} кДж/моль",'Файлы: pes.csv, pes.npz, pes.xyz, pes.png, minimum.xyz. Диапазон сеточных энергий не является доказанным барьером переходного состояния.'])
    if 'charges_e' in summary:
        text.append('');text.append('Заряды '+summary['charge_method']+' (e):')
        text.extend(f'{i} {e} {q:+.10f}' for i,(e,q) in enumerate(zip(summary['elements'],summary['charges_e']),1))
    if 'orbitals' in summary:
        from .frontier import somo_orbitals
        text.extend(['','Орбитальные энергии'])
        for spin in ('alpha',) if summary['orbitals']['restricted'] and not somo_orbitals(summary['orbitals']) else ('alpha','beta'):
            if spin not in summary['orbitals']:continue
            o=dict(summary['orbitals'][spin]);energies=o.get('energies_hartree',[]);n=o.get('occupied',0)
            if 0<n<len(energies):
                o.setdefault('homo_ev',energies[n-1]*HARTREE_V);o.setdefault('lumo_ev',energies[n]*HARTREE_V);o.setdefault('gap_ev',(energies[n]-energies[n-1])*HARTREE_V)
            for label,key in [('HOMO','homo_ev'),('LUMO','lumo_ev'),('Gap','gap_ev')]:
                if key in o:text.append(f'{spin} · {label}: {o[key]:.4f} эВ')
            text.append('')
        for o in somo_orbitals(summary['orbitals']):text.append(f'SOMO · {o["spin"]} · №{o["index"]}: {o["energy_ev"]:.4f} эВ')
        if somo_orbitals(summary['orbitals']):text.extend(['HOMO/LUMO указаны по спинам; SOMO — по занятостям мажоритарного спина.',''])
    if 'dipole_debye' in summary:
        values=summary['dipole_debye'];text.extend(['','Дипольный момент',*[f'μ{axis}: {v:.5f} D' for axis,v in zip('xyz',values)],f'|μ|: {sum(v*v for v in values)**.5:.5f} D',''])
    if 'ir' in summary:text.extend(['','ИК-спектр',f"Колебательных мод: {len(summary['ir']['frequencies_cm1'])}",f"Мнимых мод: {summary['ir'].get('imaginary_modes',sum(f<0 for f in summary['ir']['frequencies_cm1']))}",''])
    if 'frequency_scaling' in summary.get('ir',{}):
        from .frequency_scaling import match_label
        scaling=summary['ir']['frequency_scaling']
        for key,label in [('spectrum','Масштаб ИК'),('thermochemistry','Масштаб ZPE / термохимии')]:
            value=scaling[key];citation=value.get('citation') or {};source=('https://doi.org/'+citation['doi']) if citation.get('doi') else citation.get('url','ручной / без калибровки');text.append(f"{label}: {value['value']:.6g} ({match_label(value['match'])}); референс {value.get('model') or '—'}; {source}")
    if 'charge_cycles' in summary:
        text.extend(['','Энергия реорганизации / электронные циклы',summary['charge_cycles'].get('model','')])
        for key,value in summary['charge_cycles'].items():
            if key.endswith('_ev'):text.append(f'{key}: {value:.4f} eV')
    if 'polarizability' in summary:
        text.extend(['','Тензор поляризуемости, а.е.:']);text.extend(f'α{a}{b}: {value:.5f}' for a,row in zip('xyz',summary['polarizability']['tensor_au']) for b,value in zip('xyz',row))
    if 'excited_states' in summary:
        text.extend(['','Возбуждённые состояния','Вертикальные переходы: '+('gas' if settings.get('solvent','gas')=='gas' else ('равновесный ' if settings.get('td_cpcmeq',False) else 'неравновесный ')+settings.get('solvation_model','cpcm').upper()),'Триплеты без SOC: запрещённые переходы, f=0.',''])
        for state in summary['excited_states']:
            text.extend([f"{'S' if state['spin']=='singlet' else 'T'}{int(state['index'])}",f"Энергия: {state['energy_ev']:.4f} эВ",f"Длина волны: {state['wavelength_nm']:.3f} нм",f"Сила осциллятора: {state['oscillator_strength']:.8f}",''])
    if 'soc' in summary:
        soc=summary['soc'];text.extend(['','SOC: нативные ORCA/QDPT переходы; '+str(len(soc['transitions']))+' состояний.','SOCME не является константой ISC.'])
    if 'vibronic' in summary:
        v=summary['vibronic'];text.extend(['','Вибронные спектры: native ORCA ESD · '+v['method'],v['method_description'],'Кривых: '+str(len(v.get('spectra',[]))),'ABS: ε / L mol⁻¹ cm⁻¹; FLUOR: относительная спектральная плотность.','Файлы: vibronic.json, vibronic-*.csv, spectroscopy-stages.json, native ESD и гессианы.'])
    if 'epr' in summary:
        v=summary['epr'];text.extend(['','ЭПР: native ORCA eprnmr','S='+str(v['spin'])+'; HFC-ядер: '+str(len(v['hfc'])),'giso = Tr(g)/3: '+str(v.get('g',{}).get('isotropic','не запрошен')),v['simulation_domain'],'Файлы: epr.json, hyperfine.csv, нативные тензоры и входные файлы.'])
    if 'nmr' in summary:
        nmr=summary['nmr'];text.extend(['','ЯМР: ORCA GIAO / SSALL / orca_nmrspectrum',f"Сигналов: {len(nmr['signals'])}; J-пар: {len(nmr['couplings'])}; линий: {len(nmr['lines'])}",'Референс TMS: '+str((nmr.get('reference') or {}).get('source','не использован')),'Файлы: nmr.json, nmr-signals.csv, nmr-couplings.csv, nmr-lines.csv.'])
    if 'excited_optimization' in summary:
        es=summary['excited_optimization'];text.extend(['',es.get('electronic_state','Возбуждённое состояние')+' · '+es.get('status','не завершено'),'Частотная проверка минимума не проводилась.','Сохранённые заряды, орбитали и диполь: '+summary.get('observables_state','смотрите native provenance')])
        text.extend(f'{key}: {v:.8f}' for key,v in es.get('energies',{}).items())
        text.extend(es.get('warnings',[]))
    if 'solvation' in summary:
        v=summary['solvation'];text.extend(['','Растворитель: '+v['solvent']+' · '+v['model']+' · ORCA'])
    if 'thermochemistry' in summary:
        t=summary['thermochemistry'];text.extend(['','Цикл Борна–Габера через атомизацию: стандартные элементы → атомы газа → молекула газа.',
            '298.15 K, 1 бар; нейтральная молекула, идеальный газ, '+('Quasi-RRHO.' if t.get('quasirrho') else 'RRHO.'),
            f'ΔG° образования (газ): {t["formation_g_kjmol"]:.8f} кДж/моль',
            f'ΔH° образования (газ): {t["formation_h_kjmol"]:.8f} кДж/моль',
            f'ΔS° образования (газ): {t["formation_s_jmolk"]:.8f} Дж/(моль·K)',
            f'ΔH° атомизации: {t["atomization_h_kjmol"]:.8f} кДж/моль',
            f'S° молекулы: {t["molecular_s_jmolk"]:.8f} Дж/(моль·K)',
            f'ZPE: {t["zpe_kjmol"]:.8f} кДж/моль',f'Число симметрии σ: {t["symmetry_number"]}',f'Вырождение g: {t["electronic_degeneracy"]}',f'Масштаб частот: {t["frequency_scale"]}',
            'Справочные данные: '+t['reference_dataset'],
            'Файлы: thermochemistry.json, atomic_references.tsv, frequencies.tsv.',
            'Приближения: выбранный HF/DFT и базис, один конформер, '+('Quasi-RRHO' if t.get('quasirrho') else 'RRHO')+' без заторможенных роторов; атомная SOC-поправка без молекулярной SOC и скалярной релятивистики.'])
        if 'solution_estimate' in t:
            s=t['solution_estimate'];text.extend([
                f'Приближение ΔG° образования в растворе ({s["solvent"]}, PCM, 1 М): {s["formation_g_kjmol"]:.8f} кДж/моль',
                f'PCM ΔE: {s["pcm_delta_e_kjmol"]:.8f} кДж/моль',f'Поправка 1 бар → 1 М: {s["standard_state_correction_kjmol"]:.8f} кДж/моль',
                'Газовый минимум и RRHO + электронная разность PCM; только электростатика, без кавитации, дисперсии растворителя и растворной RRHO-поправки.'])
    if summary.get('incomplete'):text.insert(0,'НЕПОЛНЫЙ РЕЗУЛЬТАТ · статус '+summary.get('run_status','UNKNOWN')+'; сходимость не подтверждена.')
    return '\n'.join(text)+'\n'
