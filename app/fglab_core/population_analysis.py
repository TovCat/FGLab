"""Geometry-bound client analysis, retaining the existing postprocessing format."""
from pathlib import Path
import json,numpy as np
from .models import InputError
from .population_matrix import Matrices,REFERENCES,CHARGES,BONDS,AROMATIC

def run(data,log=print):
    from .project_store import atomic_json
    from .aromaticity import ring_indices,homa,electronic
    domain=data['domain'];settings=data['settings'];method=settings.get('analysis_method','mulliken');geometry_only=domain=='aromaticity' and method=='homa';m=None
    if not geometry_only:m=Matrices(data['folder'],log);elements=m.result['elements'];xyz=np.asarray(m.result['geometry_a']);warnings=list(m.warnings)
    else:elements=data['molecule']['elements'];xyz=np.asarray(data['molecule']['xyz_a'],float);warnings=[]
    result={'elements':elements,'geometry_a':xyz.tolist(),'analysis':domain,'method':method,'warnings':warnings,'references':REFERENCES,'diagnostics':m.diagnostics if m else {'wavefunction_required':False}}
    if domain=='charges':
        charges={}
        if method in ('hirshfeld','becke'):
            if not m.all_electron:raise InputError('Hirshfeld/Becke заряды ECP без effective nuclear charges не определены.')
            from .population_space import integrate
            q=integrate(m,method,settings,log,False);charges[method]=q
            if not q['quadrature']['converged']:warnings.append('Квадратура не достигла заданного допуска: проверьте сетку и сумму зарядов. Значения не нормировались.')
        elif method=='native':
            source=Path(data['folder'])/'native-summary.json';native=json.loads(source.read_text(encoding='utf-8-sig')) if source.is_file() else m.result
            for key,value in native.get('electronic_properties',{}).items():
                if isinstance(value,dict) and np.asarray(value.get('charges_e')).shape==(len(elements),):charges['ORCA · '+key]=value
            if np.asarray(native.get('charges_e')).shape==(len(elements),):charges['ORCA · '+native.get('charge_method','charges')]={'charges_e':native['charges_e']}
            if not charges:raise InputError('В этом результате нет сохранённых native ORCA зарядов.')
        else:
            for key in (('mulliken','lowdin','scpa','bickelhaupt','stout') if method=='ao_all' else (method,)):charges[key]=m.charges(key)
            if method in ('stout','ao_all'):warnings.append('Stout–Politzer зависит от вращения AO-базиса; SCPA/Bickelhaupt — альтернативные схемы разбиения, не универсальная замена Hirshfeld.')
        result['charges']=charges
    elif domain=='bond-orders':
        if method=='fuzzy':
            from .population_space import integrate
            space=integrate(m,settings.get('atomic_partition','becke'),settings,log,True);result['bond_orders']={'fuzzy':space}
            if not space['quadrature']['converged']:warnings.append('Атомные overlap-интегралы не сошлись: сгущение сетки необходимо для сравнения DI.')
        else:
            result['bond_orders']={key:m.bond_orders(key) for key in (('mayer','wiberg','mulliken') if method=='ao_all' else (method,))}
            local=m.blocks(m.T*m.T.T);totalvalence=2*m.aggregate(np.diag(m.T))-np.diag(local);free=np.diag(m.blocks((m.Ta-m.Tb)*(m.Ta-m.Tb).T));result['mayer_valences']={'total':totalvalence.tolist(),'free':free.tolist()}
    elif domain=='aromaticity':
        bonds=data['molecule'].get('bonds')
        rings=ring_indices(settings.get('rings',''),len(elements),bonds);space=None
        if method in ('pdi','flu'):
            if not m.wave.restricted or np.any(abs(m.qa-m.qb)>1e-8):raise InputError('PDI / FLU доступны для замкнутой оболочки.')
            if method=='flu' and settings.get('atomic_partition','becke')!='becke':raise InputError('Встроенные эталоны FLU требуют Becke modified CSD.')
            from .population_space import integrate
            space=integrate(m,settings.get('atomic_partition','becke'),settings,log,True);result['quadrature']=space['quadrature']
            if not space['quadrature']['converged']:warnings.append('PDI/FLU требуют сходящейся квадратуры; текущая оценка допуска не достигнута.')
        values=[]
        for ring in rings:
            geometry=homa(elements,xyz,ring,settings.get('homa_parameters')) if method=='homa' else None
            value=geometry if method=='homa' else electronic(m,ring,method,settings,space)
            values.append({'atoms':[i+1 for i in ring],'method':method,**value})
        result['rings']=values
        warnings.append('Ароматичность многомерна: один геометрический или электронный индекс не является окончательной классификацией.')
        if method=='flu':warnings.append('Эталоны FLU зависят от уровня теории и разбиения; встроенные HF/6-31G* — параметры Multiwfn, не универсальные константы.')
    else:raise InputError('Неизвестный атомный анализ.')
    if method in ('fuzzy','pdi','flu'):
        warnings.append('Fuzzy DI / PDI используют выбранное мягкое атомное разбиение, не QTAIM-бассейны. Сравнивайте только совместимые разбиения и уровни теории.')
    output=Path(settings['output'])/'population-analysis';output.mkdir(parents=True,exist_ok=True);atomic_json(output/'population.json',result)
    summary={'format':'FGLab-density-postprocessing','schema':1,'mode':domain,'field':domain,'overlay':None,'elements':elements,'geometry_a':xyz.tolist(),'source_wavefunction':data.get('source_wavefunction'),'source_sha256':data.get('source_sha256',{}),'geometry_reference':data.get('geometry_reference',{}),'execution_location':'client','settings':{k:v for k,v in settings.items() if k!='output'},'warnings':warnings,'references':REFERENCES,'algorithm_version':'FGLab-population-1','request':{k:v for k,v in data.items() if k not in ('folder','settings')}}
    atomic_json(output/'summary.json',summary);(output/'STATUS.txt').write_text('COMPLETE\n');return output

def csv_rows(packet):
    yield ['analysis','scheme','atom_1','atom_2','value','unit']
    for key,values in packet.get('fukui',{}).items():
        for i,value in enumerate(values):yield ['Fukui',key,i+1,'',value,'1']
    for key,scheme in packet.get('charges',{}).items():
        for i,q in enumerate(scheme['charges_e']):yield ['charge',key,i+1,'',q,'e']
    for key,scheme in packet.get('bond_orders',{}).items():
        a=np.asarray(scheme['matrix'])
        for i in range(len(a)):
            for j in range(i+1,len(a)):yield ['bond order',key,i+1,j,a[i,j],'1']
    for key,values in packet.get('mayer_valences',{}).items():
        for i,v in enumerate(values):yield ['atomic valence','Mayer '+key,i+1,'',v,'1']
    for key,scheme in packet.get('bond_orders',{}).items():
        for i,v in enumerate(scheme.get('localization_e',[])):yield ['localization',key,i+1,'',v,'e']
    for ring in packet.get('rings',[]):
        for key in ('value','normalized','AVmin','planarity_rms_a'):
            if key in ring:yield ['aromaticity',ring['method']+' · '+key,' '.join(map(str,ring['atoms'])),'',ring[key],'Å' if key=='planarity_rms_a' else '1']
