"""Human-readable physical request metadata, using immutable result snapshots.

No numerical/engine imports: project inventory must remain available before an
engine is installed. Missing historical parameters are never guessed from UI.
"""
from collections import Counter
from pathlib import Path
import hashlib,json

LABELS={
 'scf_convergence':'Точность SCF ORCA','scf_solver':'Решатель SCF','scf_convergence_aid':'Помощь сходимости SCF','scf_maxiter':'Лимит SCF','frequency_method':'Гессиан','ir_thermochemistry':'ΔG° образования вместе с ИК','memory_per_core_mb':'МБ на ядро (%MaxCore)',
 'functional':'Метод / функционал','basis':'Базис','charge':'Заряд, e','multiplicity':'Мультиплетность','solvent':'Среда / растворитель','density_grid':'DFT-сетка',
 'opt_convergence':'Критерий оптимизации','opt_maxiter':'Максимум шагов оптимизации','optimize_uv':'Оптимизация перед УФ','optimize_geometry':'Оптимизация геометрии',
 'singlets':'Синглетных состояний','triplets':'Триплетных состояний','tda':'Приближение TDA','td_maxiter':'Максимум итераций TD','td_tolerance':'Допуск TD','broadening_ev':'Уширение, eV',
 'charge_method':'Атомные заряды','chelpg_step_a':'CHELPG: шаг ESP, Å','chelpg_overage_a':'CHELPG: запас, Å','mbis_radial_points':'MBIS: радиальных точек','mbis_spherical_points':'MBIS: угловых точек','mbis_maxiter':'MBIS: максимум итераций','mbis_d_convergence':'MBIS: допуск плотности',
 'frequency_scale_auto':'Автомасштаб частот','thermochemistry_scale':'Масштаб ZPE / термохимии','frequency_scale':'Масштаб ИК полос','symmetry_number':'Число вращательной симметрии σ (0: авто)','electronic_degeneracy':'Электронное вырождение (0: авто)',
 'adiabatic':'Адиабатические IP/EA','cation_multiplicity':'Мультиплетность катиона','anion_multiplicity':'Мультиплетность аниона','field_step_au':'Шаг электрического поля, а.е.',
 'pes_atoms':'Атомы координаты PES','pes_steps':'Число шагов PES','pes_step':'Шаг PES (Å / °)','pes_coordinate':'Координата PES','pes_relaxed':'Релаксированный PES',
 'surface':'Поверхность','h':'Индекс h','k':'Индекс k','l':'Индекс l','side':'Сторона / нормаль','layers':'Толщина, слоёв','termination_mode':'Выбор среза','termination':'Сдвиг среза','distance_a':'Высота карты, Å','nx':'Точек по t₁','ny':'Точек по t₂','repeats_x':'Повторов t₁','repeats_y':'Повторов t₂',
 'fft_size':'Начальная FFT','max_fft':'Максимальная FFT','density_dz_a':'Шаг плотности по нормали, Å','accuracy_v':'Допуск карты, В','bond_scale':'Множитель радиусов связей','molecular_states':'Заряды и спины независимых молекул',
 'hirshfeld_step_a':'Шаг сетки Хиршфельда, Å','hirshfeld_density':'Атомная плотность','hirshfeld_normalize_h':'Нормализация связей с H','hirshfeld_esp':'Расчёт ESP на поверхности','esp_functional':'ESP: функционал','esp_basis':'ESP: базис','esp_charge':'ESP: заряд','esp_multiplicity':'ESP: мультиплетность',
 'engine':'Движок / метод взаимодействия','model':'Модель CE','counterpoise':'Counterpoise-коррекция BSSE','cutoff_a':'Радиус контактов, Å',
 'temperature_k':'Температура, K','plane':'Плоскость проекции','lambda_hole_ev':'λ дырки, eV (0: авто)','lambda_electron_ev':'λ электрона, eV (0: авто)','site_energies':'Учёт site energies','site_charge_method':'Метод зарядов site energies','ewald_real_cut_a':'Реальная сфера Эвальда, Å','ewald_kmax':'Предел k Эвальда','site_tolerance_ev':'Допуск site energies, eV','selected_contact_keys':'Выбранные димеры',
 'mode':'Режим','boundary_mode':'Симуляция границы','boundary_cells':'Дополнительных ячеек с каждой стороны','periodic':'Периодичность','tolerance_kjmol':'Допуск PBC, кДж/моль','max_shell':'Максимальный радиус PBC, ячеек','guest_charge':'Заряд гостя, e','guest_multiplicity':'Мультиплетность гостя','surface_states':'Заряды и спины подложки','reuse_scf':'Повторное использование SCF','components':'Компоненты энергии',
 'cube_step_a':'Шаг Cube, Å','cube_overage_a':'Запас Cube, Å','cores':'Ядра CPU','memory_gb':'Память, ГБ','block':'Блок CIF','central':'Центральная молекула ячейки (индекс с 0)'}
CHARGES=['charge_method','chelpg_step_a','chelpg_overage_a','mbis_d_convergence']
OPTS=['optimize_geometry','opt_convergence','opt_maxiter']
SURFACE=['surface','h','k','l','side','layers','termination_mode','termination']
IGNORED={'output','project_root','project_name','cif','calculation','optimize_uv'}

def read_object(path):
 try:
  d=json.loads(Path(path).read_text(encoding='utf-8-sig'));return d if isinstance(d,dict) else {}
 except (OSError,ValueError,UnicodeError):return {}

def value(v):
 if v is None:return 'не задано'
 if isinstance(v,bool):return 'да' if v else 'нет'
 if isinstance(v,(dict,list,tuple)):
  text=json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'))
  return text if len(text)<=1600 else text[:250]+' …; SHA256 '+hashlib.sha256(text.encode()).hexdigest()
 return str(v)

def geometry_line(molecule):
 if not isinstance(molecule,dict):return ''
 elements=molecule.get('elements',[]);xyz=molecule.get('xyz_a',molecule.get('geometry_a'))
 lines=[]
 if elements:
  counts=Counter(elements);formula=''.join(e+(str(counts[e]) if counts[e]>1 else '') for e in sorted(counts,key=lambda e:(e!='C',e!='H',e)))
  lines.append(f'{formula}, атомов: {len(elements)}')
 if xyz is not None:lines.append('SHA256 координат: '+hashlib.sha256(json.dumps([elements,xyz],sort_keys=True,separators=(',',':')).encode()).hexdigest())
 for k in ('charge','multiplicity'):
  if k in molecule:lines.append(LABELS[k]+': '+value(molecule[k]))
 return '; '.join(lines)

def parameters(folder,summary,kind,mode):
 folder=Path(folder);request=read_object(folder/'input.json');stored=read_object(folder/'settings.json')
 settings={**stored,**(request.get('settings') if isinstance(request.get('settings'),dict) else {}),**(summary.get('settings') if isinstance(summary.get('settings'),dict) else {})}
 lines=[];used=set()
 def add(label,v):lines.append(label+': '+value(v))
 def group(title,keys):
  entries=[key for key in keys if key in settings and key not in used]
  if not entries:return
  lines.extend(['',title+':'])
  for key in entries:add(LABELS.get(key,key),settings[key]);used.add(key)
 def charges(method):
  keys=['charge_method']
  if method=='chelpg':keys+=CHARGES[1:3]
  elif method=='mbis':keys+=CHARGES[3:]
  group('Параметры атомных зарядов',keys)
 for key in ('version','engine','software'):
  if key in summary:add({'version':'Версия FGLab','engine':'Расчётный движок','software':'Программа'}[key],summary[key])
 tabulated=mode=='hirshfeld' and (settings.get('hirshfeld_density')=='thakkar' or str(summary.get('hirshfeld',{}).get('atomic_density','')).startswith('OCC Thakkar'))
 if tabulated:add('Источник поверхности','Табличная атомная плотность Thakkar; функционал и базис SCF для самой поверхности не применяются')
 else:group('Электронная структура',['functional','basis','charge','multiplicity','solvent','density_grid'])
 for name,label in (('a','Молекула A'),('b','Молекула B'),('molecule','Исходная молекула')):
  obj=request.get(name,summary.get(name))
  if isinstance(obj,dict) and geometry_line(obj):add(label,geometry_line(obj))
 if 'elements' in summary:add('Итоговая структура',geometry_line({'elements':summary['elements'],'geometry_a':summary.get('geometry_a')}))
 central=summary.get('central',request.get('central',settings.get('central')))
 if central is not None:
  try:add('Выбранная молекула ячейки',int(central)+1);used.add('central')
  except (TypeError,ValueError):add('Индекс молекулы',central)
 if 'block' in request:add('Блок CIF',request['block'])
 group('Структура / импорт',['block','bond_scale','molecular_states'])
 if kind=='molecule':
  if 'optimized' in summary:add('Геометрия оптимизирована',summary['optimized'])
  group('Оптимизация',OPTS)
  opt=summary.get('optimization',{});opt=opt if isinstance(opt,dict) else {}
  for key in ('kind','source','seed_source','convergence','conditions','attempts'):
   if key in opt:add('Оптимизация · '+{'kind':'результат','source':'источник минимума','seed_source':'источник начальной геометрии','convergence':'критерий','conditions':'условия','attempts':'попыток'}[key],opt[key])
  if mode=='uv':group('Возбуждённые состояния',['singlets','triplets','tda','td_tolerance','td_maxiter','broadening_ev'])
  if mode in ('ir','gibbs','frequencies'):group('Частоты и термохимия',['frequency_method','frequency_scale_auto','frequency_scale','thermochemistry_scale','ir_thermochemistry','symmetry_number','electronic_degeneracy'])
  if mode in ('ip_ea','reorganization'):group('Зарядовые состояния',['adiabatic','cation_multiplicity','anion_multiplicity'])
  if mode=='polarizability':group('Отклик на поле',['field_step_au'])
  if mode=='pes':group('Скан геометрии',['pes_coordinate','pes_atoms','pes_steps','pes_step','pes_relaxed'])
  if mode=='charges':charges(settings.get('charge_method'))
  if 'excited_states' in summary:add('Получено возбуждённых состояний',len(summary['excited_states']))
  if isinstance(summary.get('ir'),dict):
   for key,label in [('imaginary_modes','Мнимых мод'),('frequency_scale','Фактический масштаб частот')]:
    if key in summary['ir']:add(label,summary['ir'][key])
  if isinstance(summary.get('thermochemistry'),dict):
   thermo=summary['thermochemistry']
   for key,label in [('temperature_k','Температура термохимии, K'),('pressure_pa','Давление, Па'),('standard_state','Стандартное состояние'),('reference_dataset','Атомные термохимические данные')]:
    if key in thermo:add(label,thermo[key])
  if isinstance(summary.get('charge_cycles'),dict):add('Результаты зарядового цикла',{k:v for k,v in summary['charge_cycles'].items() if k!='states'})
  if 'analysis_without_scf' in summary:add('Анализ по сохранённому SCF',summary['analysis_without_scf'])
  if 'energy_hartree' in summary:add('Общая энергия, Eh',summary['energy_hartree'])
 elif kind=='potential':
  group('Поверхность и карта',[k for k in SURFACE if k not in ('h','k','l') or settings.get('surface')=='hkl']+['distance_a','nx','ny','repeats_x','repeats_y'])
  add('Источник потенциала',summary.get('source_label',settings.get('mode','не зафиксирован')));used.add('mode')
  charges(settings.get('mode'));group('Численная точность',['fft_size','max_fft','accuracy_v','density_dz_a','cube_step_a','cube_overage_a'])
  for key,label in [('surface_cut','Фактический срез'),('probe_z_a','Координата карты по нормали, Å'),('convergence','Достигнутая сходимость')]:
   if key in summary:add(label,summary[key])
 elif kind=='transport':
  group('Транспорт',['temperature_k','plane','cutoff_a','lambda_hole_ev','lambda_electron_ev','site_energies'])
  if settings.get('site_energies'):group('Site energies',['site_charge_method','ewald_real_cut_a','ewald_kmax','site_tolerance_ev'])
  if 'selected_contact_keys' in settings:
   selected=settings['selected_contact_keys'];add('Отобрано представителей димеров',len(selected));add('Ключи димеров',selected);used.add('selected_contact_keys')
  if 'pairs' in summary:add('Рассчитано периодических димеров',len(summary['pairs']))
  if isinstance(summary.get('site_model'),dict):add('Модель site energies',summary['site_model'].get('model','не зафиксирована'))
  if 'lambda_ev' in summary:add('Полученные λ по независимым молекулам, eV',summary['lambda_ev'])
  if summary.get('resumed_from'):add('Повторно использован расчёт',summary['resumed_from'])
  for carrier,data in summary.get('carriers',{}).items():
   if 'network' in data:add(carrier+' · число подсетей',data['network'].get('component_count','не зафиксировано'))
 elif kind=='interaction':
  charge_engine=settings.get('engine')=='charges';periodic=settings.get('boundary_mode')=='pbc' or settings.get('boundary_mode') is None and settings.get('periodic',True)
  keys=['engine']+([] if charge_engine else ['model'])+['mode','boundary_mode','periodic','guest_charge','guest_multiplicity','surface_states','components','reuse_scf']
  if settings.get('mode')=='scan':keys+=['nx','ny']
  keys+=(['tolerance_kjmol']+(['fft_size','max_fft'] if charge_engine else ['max_shell'])) if periodic else ['boundary_cells']
  group('Докинг',keys)
  charges(settings.get('charge_method'))
  dock=request.get('docking',{})
  if isinstance(dock,dict):
   if 'surface' in dock and isinstance(dock['surface'],dict):add('Подложка · параметры построения',{k:v for k,v in dock['surface'].items() if k in ('face','hkl','side','layers','termination','surface_info')})
   for key in ('repeats_1','repeats_2','pose'):
    if key in dock:add({'pose':'Поза гостя (Å, °)','repeats_1':'Центральных ячеек t₁','repeats_2':'Центральных ячеек t₂'}[key],dock[key])
  if 'boundary' in summary:add('Фактическая граница',summary['boundary'])
  if 'points' in summary:add('Точек расчёта',summary['points'])
 elif kind=='intermolecular':
  if mode in ('dimer','framework'):group('Взаимодействие',['engine','model','counterpoise','cutoff_a'])
  if mode=='dimer':
   centers=[]
   for role in ('a','b'):
    obj=request.get(role,summary.get(role,{}));xyz=obj.get('xyz_a',[]) if isinstance(obj,dict) else []
    if xyz:centers.append([sum(float(r[k]) for r in xyz)/len(xyz) for k in range(3)])
   if len(centers)==2:add('Вектор между геометрическими центрами A → B, Å',[b-a for a,b in zip(*centers)])
   for key in ('dimer_kind','dimer_entry_id'):
    if key in summary:add('Димер · '+key,summary[key])
   if 'result' in summary:add('Энергия димера, кДж/моль',summary['result'].get('total_kjmol',summary['result'].get('interaction_kjmol','не зафиксирована')))
  elif mode=='framework':
   if 'symmetry_reduction' in summary:add('Редукция пар по симметрии',{k:v for k,v in summary['symmetry_reduction'].items() if k in ('method','tolerance_a','pairs_total','pairs_unique')})
  elif mode=='hirshfeld':
   group('Поверхность Хиршфельда',['hirshfeld_step_a','hirshfeld_density','hirshfeld_normalize_h','hirshfeld_esp','esp_functional','esp_basis','esp_charge','esp_multiplicity'])
   h=summary.get('hirshfeld',{})
   for key,label in [('atomic_density','Использованная атомная плотность'),('area_a2','Площадь, Å²'),('volume_a3','Объём, Å³'),('step_a','Шаг сетки, Å'),('hydrogen_normalization','Нормализация H')]:
    if key in h:add(label,h[key])
  elif mode=='hirshfeld_esp':
   group('ESP',['esp_functional','esp_basis','esp_charge','esp_multiplicity'])
   if 'source_surface' in summary:add('Исходная поверхность',summary['source_surface'])
   if 'hirshfeld_esp' in summary:add('Параметры ESP',summary['hirshfeld_esp'])
 group('Ресурсы',['cores','memory_gb'])
 unknown=[k for k in sorted(settings) if k not in used and k not in LABELS and k not in IGNORED]
 group('Дополнительные параметры',unknown)
 if not settings:lines.append('Параметры расчёта в старом результате не сохранены.')
 # Fingerprint distinguishes full historical snapshots without dumping geometry
 # arrays into the text. It is an identifier, not a cache-compatibility test.
 snapshot={k:v for k,v in settings.items() if k not in ('output','project_root','project_name','cores','memory_gb')}
 if snapshot:add('SHA256 параметров',hashlib.sha256(json.dumps(snapshot,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest())
 return '\n'.join(lines)+'\n'
