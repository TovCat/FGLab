"""Content-based analysis availability; never dispatch computations on discovery."""
from pathlib import Path

STORED='сохранено';POST='без SCF';NEW='новый расчёт';UNAVAILABLE='недоступно'
LABELS={'epr':'ЭПР','vibronic':'Вибронные спектры','nmr':'ЯМР-спектр','summary':'Сводка и происхождение','optimization':'История оптимизации','orbitals':'Молекулярные орбитали','charges':'Заряды и мультиполи','fields':'Плотность / ESP / спин','ir':'Частоты и ИК','uv':'Возбуждённые состояния / УФ','pes':'Сканирование PES','polarizability':'Поляризуемость','charge_cycles':'IP / EA / реорганизация','thermochemistry':'Термохимия','solvation':'Сольватация','bond_indices':'Индексы связей'}

def capabilities(summary,folder):
 folder=Path(folder);snapshot=all((folder/n).is_file() for n in ('wavefunction.json','orca_state/job.gbw')) or all((folder/'quantum'/n).is_file() for n in ('result.json','job.gbw','request.json'));available={}
 checks={'epr':bool(summary.get('epr')),'vibronic':bool(summary.get('vibronic')),'nmr':bool(summary.get('nmr')) or (folder/'nmr.json').is_file(),'summary':True,'optimization':bool(summary.get('optimized') or summary.get('optimization_history',{}).get('points')),'orbitals':bool(summary.get('orbitals')),'charges':bool(summary.get('charges_e') or summary.get('electronic_properties') or summary.get('dipole_debye') is not None),'fields':any((folder/'fields').glob('*/Dt.cube')) or any((folder/'orbital_cubes').glob('*.cube')),'ir':bool(summary.get('ir')) or (folder/'ir.json').is_file(),'uv':bool(summary.get('excited_states') or summary.get('excited_optimization') or summary.get('vibronic')),'pes':bool(summary.get('pes')) or (folder/'pes.npz').is_file(),'polarizability':bool(summary.get('polarizability')),'charge_cycles':bool(summary.get('charge_cycles')) or (folder/'charge_cycles.partial.json').is_file(),'thermochemistry':bool(summary.get('thermochemistry')),'solvation':bool(summary.get('solvation')),'bond_indices':any(k in summary.get('electronic_properties',{}) for k in ('mayer','wiberg_lowdin'))}
 for key,title in LABELS.items():
  status=STORED if checks[key] else POST if snapshot and key in ('orbitals','charges','fields','bond_indices') else UNAVAILABLE if key=='optimization' else NEW
  reason='Данные сохранены в этом результате.' if status==STORED else 'Постобработка сохранённой волновой функции; отдельное явное задание сервера, без повторного SCF.' if status==POST else 'История не сохранялась этой версией; исходные и конечные структуры доступны в сводке.' if status==UNAVAILABLE else 'Требуется новый расчёт. Откройте параметры; автоматически расчёт не запускается.'
  settings=summary.get('settings',{})
  if status==NEW and ((key=='uv' and settings.get('multiplicity',1)!=1) or (key=='thermochemistry' and (settings.get('multiplicity',1)!=1 or settings.get('charge',0)!=0))):
   status=UNAVAILABLE;reason='Этот режим FGLab требует нейтрального синглета.' if key=='thermochemistry' else 'Реализованный TDHF/TDDFT/TDA анализ требует замкнутой оболочки.'
  available[key]={'title':title,'status':status,'reason':reason}
 return available
