"""Geometry-only ORCA GFN preparation through the common subprocess boundary."""
from pathlib import Path
import copy,uuid
import numpy as np
from .project_store import atomic_json

METHODS={'gfn-ff':'GFN-FF','native-gfn2-xtb':'Native-GFN2-xTB','native-spgfn2-xtb':'Native-spGFN2-xTB'}


def render(elements,xyz,charge,multiplicity,s,resources,optimize,**options):
    from .orca_input import get
    method=str(get(s,'functional')).lower()
    if get(s,'calculation')!='polymer-preparation':raise ValueError('GFN в FGLab доступен только как явная геометрическая подготовка полимера.')
    if not optimize or any(options.get(k) for k in ('frequency','charges','polarizability','uv','ghosts','plots','restart','nmr','epr','esd','photo')):raise ValueError('GFN в этом интерфейсе — только геометрическая подготовка. Свойства рассчитываются отдельным общим протоколом ORCA.')
    if get(s,'solvent','gas')!='gas':raise ValueError('GFN-подготовка пока поддерживает газовую фазу; растворитель не подменяется автоматически.')
    if multiplicity>1 and method=='native-gfn2-xtb':raise ValueError('Для открытой оболочки выберите явно Native-spGFN2-xTB.')
    lines=['! '+METHODS[method]+' Opt',f'%pal nprocs {resources["ranks_per_worker"]} end',f'%maxcore {resources["maxcore_mb_per_rank"]}','%geom',f' MaxIter {int(get(s,"opt_maxiter",200))}']
    constraints=get(s,'polymer_constraints',[])
    if constraints:
        lines.append(' Constraints')
        for row in constraints:
            ids=list(map(int,row['atoms']))
            if any(i<0 or i>=len(elements) for i in ids):raise ValueError('Индекс ограничения вне геометрии.')
            if row['type']=='C' and len(ids)==1:lines.append('  { C '+str(ids[0])+' C }')
            elif row['type']=='D' and len(ids)==4:
                angle=float(row['value'])
                if not np.isfinite(angle):raise ValueError('Неконечный торсион.')
                lines.append('  { D '+' '.join(map(str,ids))+f' {angle:.10f} C }}')
            else:raise ValueError('Неизвестное ограничение GFN-подготовки.')
        lines.append(' end')
    lines+=['end',f'* xyz {int(charge)} {int(multiplicity)}'];lines += [e+' '+' '.join(f'{v:.12f}' for v in p) for e,p in zip(elements,xyz)];return '\n'.join(lines+['*',''])


def optimize(m,meta,method,settings,folder,log):
    from .orca_backend import calculate
    from .orca_runtime import discover
    engine=discover()
    if method.startswith('native-') and tuple(map(int,engine.version.split('.')[:2]))<(6,1):raise ValueError('Нативный GFN2-xTB требует ORCA 6.1 или новее.')
    if method=='gfn-ff':engine.utility('otool_xtb') # Explicit availability check; no installer/fallback.
    s=copy.deepcopy(settings);s.update(calculation='polymer-preparation',functional=method,solvent='gas',opt_maxiter=int(settings.get('opt_maxiter',200)))
    from .geometry_constraints import polymer as make_constraints
    constraints=make_constraints(m,meta)
    s['polymer_constraints']=constraints;result=calculate(m.elements,m.xyz,m.charge,m.multiplicity,s,folder,log,optimize=True,export=False)
    out=m.copy()
    for a,xyz in zip(out.atoms,result['geometry_a']):a.xyz=xyz
    info=copy.deepcopy(meta);info.update(state=method,preparation={'engine':'ORCA','version':engine.version,'method':method,'constraints':constraints,'energy_hartree':result['energy_hartree']});return out,info


def run(data,log=print):
    from geometry_editor.model import Molecule
    from geometry_editor.io import save_project
    s=data['settings'];ident=uuid.uuid4().hex[:12];folder=Path(s['output'])/('polymer-preparation-'+ident);folder.mkdir(parents=True);m=Molecule.from_data(data['geometry']);meta=data['metadata'];out,info=optimize(m,meta,data['method'],s,folder/'native',log);dest=Path(s['output']).parent/'inputs'/('polymer-'+ident);dest.mkdir(parents=True);file=dest/('n-'+str(meta['n'])+'.fgeom');save_project(out,file);atomic_json(file.with_suffix('.polymer.json'),info);atomic_json(folder/'summary.json',{'format':'FGLab-polymer-preparation','geometry_file':str(file),'mode':'preparation','settings':s,'metadata':info});(folder/'STATUS.txt').write_text('COMPLETE\n');log('POLYMER_PREP_DONE '+str(file));return folder
