"""Dependency DAG on the existing server queue; no alternative scheduler."""
import copy
from pathlib import Path
from .models import InputError
from .molecule_settings import MoleculeSettings
from .molecule_workflow import THEORY_KEYS
from .molecule_advanced import FREQ_KEYS,CP_KEYS,OPT_KEYS
from .photophysics_model import check,ensure_model,signature
SCENARIOS={'electronic':'Electronic States','spectroscopy':'Spectroscopy','fluorescence':'Fluorescence Analysis','plqy':'Photophysics / PLQY','tadf':'TADF Analysis','pathways':'Nonradiative Pathways'}
COST={'gs_opt':2,'vertical':1,'opt':4,'freq':8,'spectrum':4,'soc':2,'isc':3,'risc':3,'ic':5,'phosp':7,'ci':10,'mecp':10}
TITLES={'gs_opt':'S₀ · оптимизация','vertical':'Вертикальные S/T состояния','opt':'Оптимизация состояния','freq':'Частоты / Hessian','spectrum':'Спектр ORCA_ESD','soc':'SOCME / QDPT','isc':'ISC','risc':'RISC','ic':'IC → S₀','phosp':'Фосфоресценция · 3 подуровня','ci':'Коническое пересечение','mecp':'MECP низших спиновых поверхностей'}

def settings_for(data,molecule):
    data=dict(data)
    if 'excited_solver_defaults' not in data:
        from .excited_solver import BASE
        data['excited_solver_defaults']=all(int(data.get(k,v))==v for k,v in BASE.items())
    s=MoleculeSettings(**{k:v for k,v in data.items() if k in MoleculeSettings.__dataclass_fields__});s.calculation='photophysics';s.optimize_geometry=True;s.esd_roots=max(int(s.singlets),int(s.triplets),int(s.esd_roots));s.validate(molecule)
    if s.multiplicity!=1:raise InputError('Этот Photo workflow использует закрытый S₀ и спин-адаптированные TD синглеты/триплеты. Открытооболочечный референс требует другого state adapter.')
    return s

def reusable(node):
    if node.get('status')!='completed':return False
    return bool(node.get('artifacts')) and all(Path(v['path']).is_file() for v in node['artifacts'])

class Planner:
    def __init__(self,study,settings):
        from .docking import Molecule
        self.study=copy.deepcopy(check(study));self.study.pop('source_folder',None);self.s=settings_for(settings,Molecule.from_dict(study['molecule']));self.model=ensure_model(self.study,self.s.to_dict());self.requested=[]
    def node(self,kind,params,deps=()):
        data=self.s.to_dict()
        if kind=='opt':
            from .excited_solver import prepare
            data=prepare(data)
        keys=set(THEORY_KEYS)|set(CP_KEYS)
        if kind in ('vertical','opt','freq','soc','ci','spectrum','isc','risc','ic','phosp'):keys|={k for k in data if k.startswith(('td_','excited_'))}|{'tda','singlets','triplets','td_maxiter','td_tolerance'}
        if kind in ('gs_opt','opt','ci','mecp'):keys|=set(OPT_KEYS)
        if kind in ('freq','spectrum','isc','risc','ic','phosp'):keys|=set(FREQ_KEYS)|{'frequency_method','frequency_scale','esd_es_increment_bohr','esd_es_central_diff','esd_es_trans_invar'}
        if kind in ('spectrum','isc','risc','ic','phosp'):keys|={k for k in data if k.startswith('esd_')}
        identities={};geometries={}
        def collect(value):
            if isinstance(value,dict):
                if value.get('state_id') in self.study['states']:
                    st=self.study['states'][value['state_id']];identities[st['id']]={'revision':st.get('identity_revision',0),'reference_geometry':st['reference_geometry'],'root_mappings':{g:m for g,m in st['root_mappings'].items() if g==(params.get('geometry') if isinstance(params.get('geometry'),str) else st['reference_geometry'])}}
                for child in value.values():collect(child)
            elif isinstance(value,list):
                for child in value:collect(child)
            elif isinstance(value,str) and value in self.study['geometries']:
                g=self.study['geometries'][value];geometries[value]=signature({'elements':g['elements'],'xyz_a':g['xyz_a']})
        collect(params)
        contract={'kind':kind,'model':self.model,'identities':identities,'geometries':geometries,'parameters':params,'dependencies':list(dict.fromkeys(deps)),'settings':{k:data[k] for k in sorted(keys)}};key=signature(contract)[:32]
        if key not in self.study['nodes'] and kind in ('vertical','gs_opt'):
            # Additive cache migration for old geometry-only contracts. Keep
            # their original key/contract so server integrity checks stay valid.
            for prior in self.study['nodes'].values():
                old=prior.get('contract',{})
                if prior.get('status')=='completed' and old and 'geometries' not in old and {**old,'geometries':geometries}==contract:
                    key=prior['id'];break
        if key not in self.study['nodes']:self.study['nodes'][key]={'id':key,'kind':kind,'title':TITLES[kind],'model':self.model,'contract':contract,'parameters':copy.deepcopy(params),'dependencies':contract['dependencies'],'status':'pending','relative_cost':COST[kind],'outputs':{},'artifacts':[]}
        self.requested.append(key);return key
    def foundation(self,optimize=True):
        model=self.study['models'][self.model];reference=model.get('reference_geometry')
        if reference:
            candidates=[n for n in self.study['nodes'].values() if n['model']==self.model and n.get('outputs',{}).get('states') and n['outputs'].get('geometry')==reference and n.get('status')=='completed']
            enough=next((n for n in candidates if all('S'+str(i) in n['outputs']['states'] for i in range(1,self.s.singlets+1)) and all('T'+str(i) in n['outputs']['states'] for i in range(1,self.s.triplets+1))),None)
            if enough:self.requested.append(enough['id']);return reference,enough['id']
        if reference and model.get('ground_state'):
            gs=self.study['states'][model['ground_state']]
            if not optimize or reference in gs['minima']:
                source=gs['energies'].get(reference,{}).get('source_node');deps=[source] if source in self.study['nodes'] else [];td=self.node('vertical',{'geometry':reference},deps);return reference,td
        seed=self.study['initial_geometry'];g=self.node('gs_opt',{'geometry':seed}) if optimize else None;ref={'node':g} if g else seed
        td=self.node('vertical',{'geometry':ref},[g] if g else [])
        return ref,td
    def state(self,label,td):return {'node':td,'label':label}
    def minimum(self,state,geometry,deps=()):return self.node('opt',{'state':state,'geometry':geometry},deps)
    def freq(self,state,opt):return self.node('freq',{'state':state,'geometry':{'node':opt}},[opt])
    def plan(self,request):
        req=copy.deepcopy(request);scenario=req.get('scenario');actions=req.get('actions',[]);sroots=list(dict.fromkeys(int(i) for i in req.get('singlets',[1])));troots=list(dict.fromkeys(int(i) for i in req.get('triplets',[1])))
        if any(i<1 or i>self.s.singlets for i in sroots) or any(i<1 or i>self.s.triplets for i in troots):raise InputError('Выбранные корни должны входить в NRoots выбранной модели.')
        needs_foundation=bool(scenario and scenario!='pathways') or any(a['kind'] in ('spectrum','isc','risc','ic','phosp') for a in actions)
        geometry,td=self.foundation(bool(req.get('optimize_ground',True))) if needs_foundation else (None,None);gs={'node':td,'label':'S0'}
        ground_opt=geometry.get('node') if isinstance(geometry,dict) else None
        gs_freq=None;minima={};freqs={}
        def gf():
            nonlocal gs_freq
            if gs_freq is None:gs_freq=self.node('freq',{'state':gs,'geometry':geometry},[td]+([ground_opt] if ground_opt else []))
            return gs_freq
        def sf(label):
            if label not in minima:
                state=self.state(label,td);minima[label]=self.minimum(state,geometry,[td]);freqs[label]=self.freq(state,minima[label])
            return self.state(label,td),minima[label],freqs[label]
        def spectrum(label,kind):
            if self.s.esd_method=='AH':state,opt,freq=sf(label);deps=[gf(),freq,td]
            else:state=self.state(label,td);opt=freq=None;deps=[gf(),td]
            return self.node('spectrum',{'state':state,'mode':kind,'gs_frequency':gf(),'es_frequency':freq,'minimum':opt},deps)
        rate_options={'soc_geometry':req.get('soc_geometry','reference'),'mapping_confirmed':bool(req.get('mapping_confirmed',False)),'sroot_override':req.get('sroot_override'),'troot_override':req.get('troot_override'),'etf':bool(req.get('etf',True)),'sublevel_mode':req.get('sublevel_mode','equal'),'soc_roots':req.get('soc_roots',[]),'soc_roots_confirmed':bool(req.get('soc_roots_confirmed',False))}
        def channel(kind,a,b):
            if self.s.esd_method!='AH':raise InputError('Для согласованной сети скоростей выберите AH; VG/AHAS доступны для спектрального скрининга.')
            ar,ao,af=sf(a) if a!='S0' else (gs,ground_opt,gf());br,bo,bf=sf(b) if b!='S0' else (gs,ground_opt,gf())
            deps=[gf(),af,bf,td];soc=None
            if kind in ('isc','risc','phosp'):
                geom=geometry if rate_options['soc_geometry']=='reference' or kind=='phosp' else {'node':bo}
                soc=self.node('soc',{'geometry':geom,'states':[ar,br],'options':rate_options},list(dict.fromkeys(deps)));deps.append(soc)
            options={**rate_options,'doht':bool(self.s.esd_doht and not (kind in ('isc','risc') and 'S0' in (a,b)))}
            return self.node(kind,{'source':ar,'target':br,'gs_frequency':gf(),'initial_frequency':af,'final_frequency':bf,'soc_node':soc,'options':options},deps)
        if scenario:
            if scenario not in SCENARIOS:raise InputError('Неизвестный автоматический сценарий.')
            if scenario=='pathways':
                actions+=req.get('crossing_actions',[])
                if not actions:raise InputError('Для Nonradiative Pathways выберите пару уже рассчитанных состояний и метод CI / MECP.')
            if scenario not in ('electronic','pathways'):
                if not sroots:raise InputError('Выберите хотя бы один синглет.')
                for root in sroots:
                    label='S'+str(root);spectrum(label,'abs');spectrum(label,'fluor')
                if scenario in ('fluorescence','plqy','tadf'):
                    for root in sroots:
                        a='S'+str(root);channel('ic',a,'S0')
                        for t in troots:channel('isc',a,'T'+str(t))
                if scenario in ('plqy','tadf'):
                    for t in troots:
                        a='T'+str(t);channel('phosp',a,'S0');channel('isc',a,'S0')
                        for root in sroots:channel('risc',a,'S'+str(root))
                if scenario=='spectroscopy' and req.get('phosphorescence',False):
                    for root in troots:channel('phosp','T'+str(root),'S0')
        for action in actions:
            kind=action['kind'];state=action.get('state');target=action.get('target');active=self.study['states'].get(state)
            if active and active['model']!=self.model:raise InputError('Выбранное состояние относится к другой модели. Выберите её настройки или создайте новую ветвь.')
            if kind in ('opt','freq','spectrum','soc','isc','risc','ic','phosp') and not active:raise InputError('Выберите состояние диаграммы.')
            ref={'state_id':state};seed=action.get('geometry') or (active.get('active_geometry') if active else None)
            if kind=='opt':self.minimum(ref,seed,[])
            elif kind=='freq':self.node('freq',{'state':ref,'geometry':seed},[])
            elif kind=='spectrum':
                # Use the same DAG by binding explicit state identities; roots
                # from an unrelated vertical calculation are never substituted.
                label=active['label'];opt=self.minimum(ref,active['reference_geometry'],[]);f=self.freq(ref,opt) if self.s.esd_method=='AH' else None
                self.node('spectrum',{'state':ref,'mode':action.get('mode','fluor'),'gs_frequency':gf(),'es_frequency':f,'minimum':opt},[gf(),td]+([f] if f else []))
            elif kind=='soc':self.node('soc',{'geometry':seed,'states':[ref,{'state_id':target}],'options':{**rate_options,**action.get('options',{})}},[])
            elif kind in ('isc','risc','ic','phosp'):
                other=self.study['states'].get(target)
                if not other or other['model']!=self.model:raise InputError('Выберите совместимое конечное состояние.')
                if kind=='ic' and not (active['spin']=='singlet' and active['label']!='S0' and other['label']=='S0'):raise InputError('Native ESD(IC) поддерживает только Sn→S0.')
                if kind=='phosp' and not (active['spin']=='triplet' and other['label']=='S0'):raise InputError('PHOSP поддерживает Tn→S0.')
                if kind in ('isc','risc') and active['spin']==other['spin']:raise InputError('ISC / RISC требуют S↔T.')
                ao=self.minimum(ref,active['reference_geometry'],[]) if active['label']!='S0' else ground_opt
                bo=self.minimum({'state_id':target},other['reference_geometry'],[]) if other['label']!='S0' else ground_opt
                af=self.freq(ref,ao) if ao else gf();bf=self.freq({'state_id':target},bo) if bo else gf();opts={**rate_options,'doht':bool(self.s.esd_doht and not (kind in ('isc','risc') and 'S0' in (active['label'],other['label']))),**action.get('options',{})};deps=[gf(),af,bf,td];soc=None
                if kind in ('isc','risc','phosp'):
                    geom=geometry if opts['soc_geometry']=='reference' or kind=='phosp' else {'node':bo} if bo else geometry
                    soc=self.node('soc',{'geometry':geom,'states':[ref,{'state_id':target}],'options':opts},deps);deps.append(soc)
                self.node(kind,{'source':ref,'target':{'state_id':target},'gs_frequency':gf(),'initial_frequency':af,'final_frequency':bf,'soc_node':soc,'options':opts},deps)
            elif kind in ('ci','mecp'):
                if state not in self.study['states'] or target not in self.study['states']:raise InputError('Выберите два состояния для пересечения.')
                other=self.study['states'][target]
                if other['model']!=self.model or state==target:raise InputError('Пересечение требует двух различных состояний одной электронной модели.')
                if kind=='ci' and active['spin']!=other['spin']:raise InputError('CI — только две поверхности одной мультиплетности.')
                if kind=='mecp' and {active['label'],other['label']}!={'S0','T1'}:raise InputError('Подтверждённый MECP adapter использует низшие RKS/UKS S0/T1 поверхности.')
                options=action.get('options',{})
                if kind=='ci' and 'S0' in (active['label'],other['label']) and not options.get('sf_roots_confirmed'):raise InputError('S0/Sn CI требует двух идентифицированных singlet-like SF-TDA roots; укажите их и подтвердите сопоставление.')
                self.node(kind,{'source':ref,'target':{'state_id':target},'geometry':seed,'options':action.get('options',{})},[])
            else:raise InputError('Неизвестное действие диаграммы.')
        return self.finish(req)
    def finish(self,req):
        roots=list(dict.fromkeys(self.requested));order=[];visiting=set();seen=set()
        def visit(k):
            if k in visiting:raise InputError('Цикл в графе зависимостей.')
            if k in seen:return
            visiting.add(k)
            for d in self.study['nodes'][k]['dependencies']:visit(d)
            visiting.remove(k);seen.add(k);order.append(k)
        for k in roots:visit(k)
        if req.get('disabled_nodes'):
            disabled=set(req['disabled_nodes']);selected=[k for k in roots if k not in disabled];needed=set()
            def mark(k):
                if k in needed:return
                needed.add(k)
                for d in self.study['nodes'][k]['dependencies']:mark(d)
            for k in selected:mark(k)
            order=[k for k in order if k in needed]
        if self.s.solvent!='gas' and not self.s.td_cpcmeq and any(self.study['nodes'][k]['kind'] in ('spectrum','isc','risc','ic','phosp') for k in order):raise InputError('ORCA_ESD требует равновесного отклика CPCMEQ=true. Включите его в параметрах модели; неравновесные UV-энергии останутся в отдельной ветви.')
        if any(self.study['nodes'][k]['kind'] in ('soc','isc','risc','phosp') for k in order):
            from .docking import Molecule
            from dataclasses import replace
            replace(self.s,calculation='uv',td_soc=True,singlets=max(1,self.s.singlets),triplets=max(1,self.s.triplets)).validate(Molecule.from_dict(self.study['molecule']))
        return {'format':'FGLab-photophysics-request','geometry_sources':[{'role':'Молекула','file':self.study['molecule'].get('source',''),'detail':'frozen photophysics input geometry'}],'schema':1,'study':self.study,'settings':self.s.to_dict(),'model':self.model,'plan':order,'targets':roots,'request':req}

def build(study,settings,request):return Planner(study,settings).plan(request)

def describe(data):
    rows=[]
    for key in data['plan']:
        n=data['study']['nodes'][key];rows.append({'id':key,'title':n['title'],'parameters':n['parameters'],'dependencies':n['dependencies'],'status':'reuse' if reusable(n) else n['status'],'relative_cost':n['relative_cost']})
    return rows
