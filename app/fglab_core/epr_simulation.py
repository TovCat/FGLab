"""CW isotropic S=1/2 high-field first-order simulation, no quantum engine.

Equivalent-spin/isotope distributions are convolved, not enumerated as spin
microstates. Probabilities sum to one before finite field-window truncation.
"""
import json,math,re
from collections import defaultdict
import numpy as np
from .models import InputError
from .epr_isotopes import isotope,NATURAL,MAJOR
from .spectroscopy_parameters import DEFAULTS,object_json,numbers
MU_B_OVER_H_MHZ_MT=13.99624555

def check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        from concurrent.futures import CancelledError
        raise CancelledError()

def isotope_distribution(row,p):
    e=row['element'];mode=p['epr_sample'];custom=object_json(p['epr_enrichment'],'Изотопный состав')
    fractions={MAJOR[e]:1.} if mode=='major' else NATURAL[e] if mode=='natural' else custom.get(str(row['atom_index']+1),custom.get(e))
    if fractions is None:fractions={MAJOR[e]:1.}
    if not isinstance(fractions,dict):raise InputError('Состав образца: {"C":{"12":0.99,"13":0.01}} или номер атома от 1.')
    fractions={int(k):float(v) for k,v in fractions.items()}
    if not fractions or any(not math.isfinite(v) or v<0 for v in fractions.values()) or not math.isclose(sum(fractions.values()),1.,abs_tol=1e-6):raise InputError('Доли изотопов каждого ядра должны быть ≥0 и суммироваться в 1.')
    nominal=isotope(e,row['isotope']);A=float(row['isotropic']);distribution=[]
    for mass,weight in fractions.items():
        info=isotope(e,mass);I=info['spin']
        if not weight:continue
        if I==0:distribution.append((0.,weight));continue
        if not nominal['gamma_mhz_t']:raise InputError('Невозможно масштабировать HFC от немагнитного изотопа.')
        scaled=A*info['gamma_mhz_t']/nominal['gamma_mhz_t']
        distribution.extend((scaled*m,weight/(2*I+1)) for m in np.arange(-I,I+.5,1.))
    return distribution

def distribution(data,parameters,cancel=None):
    p={k:v for k,v in DEFAULTS.items() if k.startswith('epr_')};p.update(parameters)
    if data['multiplicity']!=2:raise InputError('Изотропный CW-симулятор рассчитан только на S=1/2; высокоспиновые тензоры доступны отдельно.')
    rows=[dict(r) for r in data.get('hfc',[]) if r['atom_index'] not in p.get('disabled_atoms',[])]
    overrides=p.get('hfc_overrides',{})
    for r in rows:
        if str(r['atom_index']+1) in overrides:r['isotropic']=float(overrides[str(r['atom_index']+1)])
    if p['epr_equivalence']=='manual':
        used=set();by_index={r['atom_index']:r for r in rows}
        for text in p['epr_equiv_groups'].split(';'):
            if not text.strip():continue
            ids=[i-1 for i in numbers(text,'Эквивалентные атомы',1,len(data['elements']))]
            if len(ids)<2 or used.intersection(ids) or any(i not in by_index for i in ids):raise InputError('Ручные группы: не менее 2 разных активных HFC-ядер, без пересечений.')
            if len({(by_index[i]['element'],by_index[i]['isotope']) for i in ids})!=1:raise InputError('Эквивалентные ядра должны иметь одинаковые элемент и QC-изотоп.')
            mean=float(np.mean([by_index[i]['isotropic'] for i in ids]))
            for i in ids:by_index[i]['isotropic']=mean
            used.update(ids)
    tol=float(p['epr_line_merge_mhz']);limit=int(p['epr_max_lines'])
    if not math.isfinite(tol) or tol<=0 or limit<1:raise InputError('Допуск линий >0 и предел сложности ≥1.')
    if not all(math.isfinite(r['isotropic']) for r in rows):raise InputError('HFC должны быть конечными числами, MHz.')
    # Integer bins guarantee stable merges and avoid long floating point keys.
    result={0:1.};groups=defaultdict(int)
    for row in rows:
        single=defaultdict(float)
        for offset,weight in isotope_distribution(row,p):single[int(round(offset/tol))]+=weight
        groups[tuple(sorted(single.items()))]+=1
    for single,count in groups.items():
        for repeat in range(count):
            check_cancel(cancel);new=defaultdict(float)
            if len(result)*len(single)>max(limit*32,1000000):raise InputError('Слишком сложное изотопное расщепление. Упростите состав/выбор ядер или увеличьте допуск слияния; физическая модель не подменяется.')
            from .geometry_memory import require_memory
            require_memory(min(len(result)*len(single),limit+1)*160,'Свёртка изотопных расщеплений ЭПР')
            for k,(shift,weight) in enumerate(result.items()):
                if k%512==0:check_cancel(cancel)
                for delta,prob in single:new[shift+delta]+=weight*prob
            if len(new)>limit:raise InputError(f'Получено {len(new)} линий, предел симулятора {limit}. Ограничение относится к комбинаторике CW-модели, а не CUBE/поверхностям.')
            result=new
    shifts=np.fromiter(result.keys(),float)*tol;weights=np.fromiter(result.values(),float)
    order=np.argsort(shifts);return shifts[order],weights[order],p

def simulate(data,parameters,cancel=None,prepared=None):
    if prepared is None:shifts,weights,p=distribution(data,parameters,cancel)
    else:
        shifts,weights=prepared;p={k:v for k,v in DEFAULTS.items() if k.startswith('epr_')};p.update(parameters)
    g=float(p.get('g_override',data.get('g',{}).get('isotropic',float('nan'))));frequency=float(p['epr_frequency_ghz']);width=float(p['epr_linewidth_mt']);span=float(p['epr_field_width_mt']);count=int(p['epr_points'])
    if not all(math.isfinite(x) and x>0 for x in (g,frequency,width,span)) or count<64:raise InputError('Положительные g, частота, ширины; не менее 64 точек.')
    from .geometry_memory import require_memory
    require_memory(count*8*12+len(shifts)*48,'Изотропный ЭПР-спектр')
    fields=(frequency*1000-shifts)/(g*MU_B_OVER_H_MHZ_MT);center=float(p['epr_field_center_mt']) or frequency*1000/(g*MU_B_OVER_H_MHZ_MT)
    if np.any(fields<=0):raise InputError('Гипертонкое расщепление выходит за высокополевое приближение / положительные резонансные поля.')
    axis=np.linspace(center-span/2,center+span/2,count);profile=np.zeros(count);gamma=width/2;sigma=width/(2*math.sqrt(2*math.log(2)))
    # Analytic derivative, bounded blocks; no 100k x 100k temporary array.
    block=max(1,min(128,262144//count))
    for start in range(0,len(fields),block):
        check_cancel(cancel);x=axis[:,None]-fields[None,start:start+block]
        if p['epr_line_shape']=='lorentzian':
            values=gamma/(math.pi*(x*x+gamma*gamma))
            if p['epr_derivative']:values*=-2*x/(x*x+gamma*gamma)
        elif p['epr_line_shape']=='gaussian':
            values=np.exp(-.5*(x/sigma)**2)/(sigma*math.sqrt(2*math.pi))
            if p['epr_derivative']:values*=-x/(sigma*sigma)
        else:raise InputError('Форма линии: lorentzian / gaussian.')
        profile+=np.sum(values*weights[None,start:start+block],axis=1)
    raw_peak=float(np.max(abs(profile)))
    if p['epr_normalize'] and raw_peak:profile/=raw_peak
    profile*=float(p['epr_vertical_scale']);warnings=[]
    if len(fields) and np.max(abs(shifts))/(frequency*1000)>.05:warnings.append('A/ν > 0.05: высокополевое первое приближение может быть неточным.')
    principal=data.get('g',{}).get('principal_values',[])
    if principal and np.ptp(principal)>.02:warnings.append('Заметная g-анизотропия: изотропный спектр применим только при быстром молекулярном вращении.')
    if data.get('spin_s2_deviation') is not None and abs(data['spin_s2_deviation'])>.1:warnings.append('Заметная спиновая контаминация исходного QC-референса.')
    outside=float(weights[(fields<axis[0])|(fields>axis[-1])].sum())
    if outside>1e-5:warnings.append(f'{outside:.2%} веса центров линий вне выбранного поля; нормировка не восстанавливает обрезанный спектр.')
    return {'field_mt':axis,'intensity':profile,'line_field_mt':fields,'line_weight':weights,'warnings':warnings,'parameters':p,'model':'S=1/2 isotropic CW, fast tumbling, high-field first order; statistical weights, arbitrary intensity','weight_sum':float(weights.sum()),'outside_line_weight':outside}

class IsotropicSimulator:
    """Per-view bounded line cache; profile/frequency changes reuse splitting."""
    def __init__(self,data):
        from collections import OrderedDict
        self.data=data;self.cache=OrderedDict()
    def __call__(self,parameters,cancel=None):
        keys=('epr_sample','epr_enrichment','epr_equivalence','epr_equiv_groups','epr_line_merge_mhz','epr_max_lines','disabled_atoms','hfc_overrides')
        key=json.dumps({k:parameters.get(k,DEFAULTS.get(k)) for k in keys},sort_keys=True)
        if key not in self.cache:
            shifts,weights,p=distribution(self.data,parameters,cancel);check_cancel(cancel)
            shifts.setflags(write=False);weights.setflags(write=False);prepared=(shifts,weights)
            if shifts.nbytes+weights.nbytes<=16*1024**2:
                self.cache[key]=prepared
                while len(self.cache)>4 or sum(a.nbytes+b.nbytes for a,b in self.cache.values())>16*1024**2:self.cache.popitem(last=False)
        else:prepared=self.cache[key];self.cache.move_to_end(key)
        return simulate(self.data,parameters,cancel,prepared)
