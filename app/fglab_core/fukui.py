"""Finite-difference Fukui functions at fixed nuclei, including orbital relaxation.

f+ = rho(N+1)-rho(N), f- = rho(N)-rho(N-1), f0=(f++f-)/2.
The dual descriptor is f+-f-. Signed values are never clipped/renormalized.
"""
from pathlib import Path
import copy,json,uuid
import numpy as np
from .models import InputError
from .project_store import atomic_json

REFERENCES=[{'doi':'10.1021/ja00326a036','title':'Density functional approach to the frontier-electron theory of chemical reactivity'},{'doi':'10.1021/jp046577a','title':'New dual descriptor for chemical reactivity'}]


def differences(neutral,added,removed):
    plus=np.asarray(added)-neutral;minus=np.asarray(neutral)-removed
    return {'fukui_plus':plus,'fukui_minus':minus,'fukui_zero':(plus+minus)/2,'fukui_dual':plus-minus}


def alignment(reference,moving):
    a=np.asarray(reference,float);b=np.asarray(moving,float)
    if a.shape!=b.shape:raise InputError('Состав зарядовых состояний не совпадает.')
    ac=a.mean(0);bc=b.mean(0);u,s,vh=np.linalg.svd((a-ac).T@(b-bc));d=np.eye(3);d[-1,-1]=np.linalg.det(u@vh);r=u@d@vh
    if np.max(np.linalg.norm((a-ac)@r+bc-b,axis=1))>1e-4:raise InputError('Для Fukui нужны одинаковые фиксированные ядра и порядок атомов. Оптимизированный ион использовать нельзя.')
    return r,ac,bc


class FukuiEvaluator:
    def __init__(self,source,settings,log=print,base_wave=None,base_result=None):
        from .orca_local_fields import Wavefunction
        source=Path(source);self.settings=settings;self.log=log;self.folders={'neutral':source,**{k:Path(v) for k,v in settings.get('_fukui_states',{}).items()}};self.states={};self.transforms={};self.warnings=[]
        if not all(k in self.folders for k in ('neutral','added','removed')):raise InputError('Выберите плотности N+1 и N−1 в окне Fukui; нужны три фиксированные зарядовые состояния.')
        if (source/'orca_state/environment.pc').is_file():raise InputError('Fukui с внешним зарядовым окружением пока не поддерживается. Используйте состояние без внешних точечных зарядов.')
        base=base_result or json.loads((source/'wavefunction.json').read_text(encoding='utf8'))['result'];self.result=base
        if not base.get('method_identity'):raise InputError('Не сохранён точный уровень теории исходной плотности.')
        for key,folder in self.folders.items():
            if (folder/'orca_state/environment.pc').is_file():raise InputError('Состояния Fukui с внешним зарядовым окружением не поддерживаются.')
            doc=base if key=='neutral' else json.loads((folder/'wavefunction.json').read_text(encoding='utf-8-sig'))['result']
            if doc['elements']!=base['elements']:raise InputError('Порядок/элементы атомов в состояниях Fukui различаются.')
            expected=int(base['charge'])+{'neutral':0,'added':-1,'removed':1}[key]
            if int(doc['charge'])!=expected:raise InputError('Для N+1 нужен заряд Q−1, для N−1 — Q+1.')
            if doc.get('method_identity')!=base['method_identity']:raise InputError('Fukui: методы, базисы, сетки или среды зарядовых состояний не совпадают.')
            self.transforms[key]=alignment(base['geometry_a'],doc['geometry_a']);self.states[key]=base_wave if key=='neutral' and base_wave is not None else Wavefunction(folder/'orca_state/job.json',doc,density=True)
        number=self.states['neutral'].occ.sum()
        for key,change in [('added',1),('removed',-1)]:
            if abs(self.states[key].occ.sum()-number-change)>1e-5:raise InputError('Число явно представленных электронов состояний Fukui не отличается на единицу; проверьте ECP/заселённости.')
        self.block=max(1,min(w.block_size(float(settings.get('memory_gb',1))/3) for w in self.states.values())//4)
        self.warnings.append('Конечные разности плотностей, а не приближение HOMO/LUMO. Отрицательные локальные значения допустимы. Несвязанный анион и спиновое загрязнение требуют проверки ORCA; диффузный базис особенно важен для N+1.')
        if base['method_identity'].get('solvent','gas')!='gas':self.warnings.append('Континуальная среда одинаковая, но её реакционное поле может откликаться на заряд; это не строго фиксированный внешний потенциал изолированной молекулы.')
    def evaluate(self,points):
        rho={}
        for key,w in self.states.items():
            r,a,b=self.transforms[key];p=(np.asarray(points)-a)@r+b;rho[key]=w.values(p)**2@w.occ
        return differences(rho['neutral'],rho['added'],rho['removed'])
    def condensed(self,method='lowdin'):
        from .population_matrix import Matrices
        charge={}
        quadratures={}
        for key,folder in self.folders.items():
            matrices=Matrices(folder)
            if method in ('hirshfeld','becke'):
                if not matrices.all_electron:raise InputError('Для пространственных атомных индексов ECP нужны эффективные заряды ядер.')
                from .population_space import integrate
                packet=integrate(matrices,method,self.settings,self.log,False);quadratures[key]=packet.get('quadrature',{})
                if not packet.get('quadrature',{}).get('converged',False):self.warnings.append('Атомная квадратура состояния '+key+' не достигла допуска; уточните сетку, индексы не нормируются.')
            else:packet=matrices.charges(method)
            charge[key]=np.asarray(packet['charges_e']);del matrices
        # Atomic charges are Z-population, so the charge differences reverse.
        result=differences(-charge['neutral'],-charge['added'],-charge['removed'])
        return {'method':method,'quadratures':quadratures,'values':{k:v.tolist() for k,v in result.items()},'sums':{k:float(v.sum()) for k,v in result.items()},'normalization':'sum f+, f-, f0 = 1; sum dual = 0; charge = Z - population'}


def prepare(data,log=print):
    """Three ordinary SCFs on the server; all real-space work stays local."""
    from .molecule_calc import run
    from .molecule_settings import MoleculeSettings
    from .docking import Molecule
    from .orbital_export import prepare_saved
    from .client_fields import ready
    source=Path(data['source_folder'])
    if (source/'orca_state/environment.pc').is_file():raise InputError('Автоматическая подготовка Fukui с внешними точечными зарядами пока недоступна.')
    base=json.loads((source/'wavefunction.json').read_text(encoding='utf-8-sig'))['result'];settings=copy.deepcopy(data['settings']);folder=Path(settings['output'])/('fukui-'+uuid.uuid4().hex[:12]);folder.mkdir(parents=True)
    manifest={'format':'FGLab-fukui-states','schema':1,'mode':'fukui','settings':settings,'elements':base['elements'],'geometry_a':base['geometry_a'],'states':{'neutral':str(source)},'references':REFERENCES,'geometry_reference':data.get('geometry_reference',{}),'status':'running'}
    atomic_json(folder/'summary.json',manifest)
    for key,delta in [('added',-1),('removed',1)]:
        s=copy.deepcopy(settings);s.update(charge=int(base['charge'])+delta,multiplicity=int(data[key+'_multiplicity']),calculation='orbitals',optimize_geometry=False,output=str(folder/key),project_name='Fukui-'+key)
        m=Molecule(base['elements'],np.asarray(base['geometry_a']),'Fukui-'+key,str(data.get('source','')))
        target=run(m,MoleculeSettings(**s),log,geometry_reference=data.get('geometry_reference'));manifest['states'][key]=str(target)
        if not ready(target):prepare_saved(target)
        atomic_json(folder/'summary.json',manifest)
    if not ready(source):prepare_saved(source)
    # Validate the physical triplet before declaring the preparation complete.
    checker=FukuiEvaluator(source,{'_fukui_states':{k:v for k,v in manifest['states'].items() if k!='neutral'},'memory_gb':settings.get('memory_gb',1)})
    manifest.update(status='completed',warnings=checker.warnings);atomic_json(folder/'summary.json',manifest);(folder/'STATUS.txt').write_text('COMPLETE\n',encoding='ascii');log('FUKUI_DONE '+str(folder));return folder
