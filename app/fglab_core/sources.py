"""Potential sources and applicable controls; no numerical imports at startup."""
SOURCE_LABELS = {'chelpg':'CHELPG', 'mulliken':'Mulliken', 'lowdin':'Löwdin',
                 'mbis':'MBIS', 'density':'Электронная плотность'}
NATIVE_PROPERTIES = {'mulliken':'MULLIKEN_CHARGES', 'lowdin':'LOWDIN_CHARGES', 'mbis':'MBIS_CHARGES'}
CHELPG_PARAMETERS = ('chelpg_step_a','chelpg_overage_a')
MBIS_PARAMETERS = ('mbis_d_convergence',)

def normalize_source(value):
    key=str(value).strip().casefold()
    key={'charges':'chelpg','löwdin':'lowdin','электронная плотность':'density'}.get(key,key)
    if key not in SOURCE_LABELS:raise ValueError('Выберите CHELPG, Mulliken, Löwdin, MBIS или электронную плотность.')
    return key

def source_label(value):return SOURCE_LABELS[normalize_source(value)]

def ascii_source_label(value):
    key=normalize_source(value)
    return {'lowdin':'Loewdin','density':'Electron density'}.get(key,SOURCE_LABELS[key])

def inactive_parameters(source):
    source=normalize_source(source)
    return set(() if source=='chelpg' else CHELPG_PARAMETERS) | set(() if source=='mbis' else MBIS_PARAMETERS) | set(() if source=='density' else ('density_dz_a',))

def precision_sections(source):
    source=normalize_source(source)
    sections=[('Сходимость карты',[
        ('Допуск изменения карты, В','accuracy_v',None),('Начальная FFT','fft_size',['64','128','256']),
        ('Максимальная FFT','max_fft',['128','256','512','1024'])])]
    if source=='density':sections[0][1].append(('Шаг плотности по Z, Å','density_dz_a',None))
    sections.append(('SCF и электронная плотность',[('DFT-сетка','density_grid',['fine','ultrafine']),('Интегралы ORCA','orca_acceleration',['none','rij','rijcosx','rijk']),('ORCA DEFGRID','orca_grid',['1','2','3'])]))
    if source=='chelpg':sections.append(('Аппроксимация зарядов CHELPG',[
        ('Шаг ESP-сетки, Å','chelpg_step_a',None),('Запас рамки, Å','chelpg_overage_a',None)]))
    if source=='mbis':sections.append(('Разбиение плотности MBIS',[
        ('Допуск зарядов ORCA','mbis_d_convergence',None)]))
    sections.extend([
        ('Экспорт плотности · Gaussian Cube',[('Шаг Cube, Å','cube_step_a',None),('Запас рамки, Å','cube_overage_a',None)]),
        ('Чтение структуры',[('Множитель радиусов связей','bond_scale',None)])])
    return sections
