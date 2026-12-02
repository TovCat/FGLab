"""Project-local reuse of proven minima and conservative optimizer restart."""
from pathlib import Path
import json
import numpy as np
from .models import BOHR
from .catalog import method_name,basis_name

from .orca_optimization import satisfies


def grid(settings):return [int(settings.orca_grid)]

def conditions(settings,points):
    from .orca_input import identity
    from .orca_runtime import discover
    from .orca_optimization import effective_thresholds
    from .molecule_workflow import THEORY_KEYS
    from .geometry_constraints import parse as parse_constraints
    controls={k:getattr(settings,k) for k in THEORY_KEYS if k not in ('functional','basis','solvent','solvation_model')}
    from .orca_defaults import omitted
    native=sorted(k for k in controls if omitted(settings,k))
    if native:controls['orca_defaults']=native
    controls['geometry_constraints']=json.loads(getattr(settings,'geometry_constraints','[]'))
    return {'controls':controls,'optimizer_thresholds':effective_thresholds(settings),'functional':method_name(settings.functional),'basis':basis_name(settings.basis),'charge':int(settings.charge),'multiplicity':int(settings.multiplicity),'solvent':'gas' if settings.calculation=='gibbs' else settings.solvent,'engine':'ORCA','version':discover().version,'method_identity':identity(settings),'grid':list(points),'scf_convergence':getattr(settings,'scf_convergence','verytight')}

def aligned(original,target,optimized):
    """Same atom order and same conformer, rigid rotations/translations allowed."""
    a=np.asarray(original,float);b=np.asarray(target,float);result=np.asarray(optimized,float)
    if a.shape!=b.shape or result.shape!=b.shape or not np.isfinite([a,b,result]).all():return None
    ac=a-a.mean(axis=0);bc=b-b.mean(axis=0);u,_,v=np.linalg.svd(ac.T@bc);rotation=u@np.diag([1,1,np.linalg.det(u@v)])@v
    if np.max(np.linalg.norm(ac@rotation-bc,axis=1))>1e-5:return None
    return (result-a.mean(axis=0))@rotation+b.mean(axis=0)


def candidate(molecule,settings,points,log):
    if getattr(settings,'reorganization_method','four_point')=='four_point_crystal':return None
    if not settings.optimize or not settings.project_root:return None
    root=Path(settings.project_root).resolve();results=root/'results';wanted=conditions(settings,points);seed=None
    if not results.is_dir():return None
    for directory in sorted(results.iterdir(),key=lambda p:p.stat().st_mtime,reverse=True):
        if not directory.is_dir() or directory.is_symlink():continue
        try:
            if (directory/'STATUS.txt').read_text().strip()!='COMPLETE':continue
            summary=json.loads((directory/'summary.json').read_text());source=json.loads((directory/'input.json').read_text())
            from .orca_policy import require_molecular_result
            require_molecular_result(summary)
            if summary.get('settings',{}).get('reorganization_method')=='four_point_crystal':continue
            if summary.get('electronic_state'):continue
            if summary.get('format')!='FGLab-molecule-result' or not summary.get('optimized'):continue
            original=source['molecule']
            if original['elements']!=molecule.elements or summary['elements']!=molecule.elements:continue
            xyz=aligned(original['xyz_a'],molecule.xyz,summary['geometry_a'])
            if xyz is None:continue
            previous=summary.get('optimization',{});old=previous.get('conditions')
            if old is None:continue
            if any(old.get(key)!=wanted[key] for key in ('charge','multiplicity','solvent')):continue
            tolerance=previous.get('convergence',summary['settings'].get('opt_convergence','normal'))
            exact=old==wanted and tolerance==settings.opt_convergence
            record={'kind':'reused' if exact else 'seed','source':directory.relative_to(root).as_posix(),'geometry_a':xyz,'conditions':wanted,'convergence':settings.opt_convergence}
            if exact:
                log('Оптимизация: использован готовый минимум из '+record['source']+'; молекула, условия, уровень теории, сетка и критерий совпадают. Повторная оптимизация пропущена; SCF будет выполнен заново.')
                return record
            if seed is None:seed=record
        except (OSError,ValueError,KeyError,TypeError,np.linalg.LinAlgError):continue
    if seed:log('Оптимизация: начальная геометрия взята из '+seed['source']+'; уровень теории, сетка или критерий отличаются — оптимизация будет выполнена заново.')
    else:log('Оптимизация: подходящего завершённого минимума в проекте нет; используется исходная геометрия.')
    return seed

