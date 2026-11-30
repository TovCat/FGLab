from pathlib import Path
import json,shutil
import numpy as np
from .models import BOHR,HARTREE_V
from .projects import create_result_folder
from .crystal import read_crystal,apply_states
from .qc import run_scf
from .electrostatics import make_slab,solve
from .sources import source_label,ascii_source_label
from .task_messages import event,WRITE_LOCK

def run(s,log=print):
    s.validate();root=Path(s.output).resolve();root.mkdir(parents=True,exist_ok=True)
    work=create_result_folder(root,s.project_name)
    (work/'STATUS.txt').write_text('RUNNING\n')
    journal=(work/'run.log').open('w',encoding='utf8',buffering=1)
    def emit(message):
        with WRITE_LOCK:journal.write(str(message)+'\n');log(str(message))
    try:
        emit(f'Результаты: {work}')
        (work/'settings.json').write_text(json.dumps(s.to_dict(),indent=2,ensure_ascii=False),encoding='utf8')
        shutil.copy2(s.cif,work/'input.cif')
        from .potential_cache import identity
        (work/'potential-request.json').write_text(json.dumps(identity(s.to_dict(),work/'input.cif'),ensure_ascii=False,indent=2),encoding='utf8')
        c=read_crystal(s.cif,s.block,s.bond_scale);apply_states(c,s.molecular_states)
        event(emit,'plan',counts={'scf_total':len(c.species),'scf_done':0,'point_total':s.nx*s.ny,'point_done':0})
        event(emit,'phase',phase='scf',completed=0,total=len(c.species),unit='молекул',message='SCF и свойства всех независимых молекул')
        emit(f'CIF: {c.block}; {c.spacegroup}; независимых молекул {len(c.species)}, в ячейке {len(c.instances)}.')
        for warning in c.warnings:emit('ВНИМАНИЕ: '+warning)
        results=[]
        for i,species in enumerate(c.species,1):
            p=work/f'molecule_{i:03d}';p.mkdir()
            with (p/'geometry.xyz').open('w',encoding='utf8') as f:
                f.write(f'{len(species.elements)}\nCIF geometry; charge={species.charge}; multiplicity={species.multiplicity}\n')
                for e,r in zip(species.elements,species.xyz):f.write(f'{e} {r[0]:.10f} {r[1]:.10f} {r[2]:.10f}\n')
            results.append(run_scf(species,s,p,root/'_scf_cache',emit))
            event(emit,phase='scf',completed=i,total=len(c.species),unit='молекул',counts={'scf_done':i},message=f'Молекула {i}: SCF, заряды и плотность готовы')
        slab=make_slab(c,results,s)
        if 'automatic_cut' in slab.surface_info:emit('Автоматический срез: '+json.dumps(slab.surface_info['automatic_cut'],ensure_ascii=False))
        emit(f'Пластинка: {s.layers} ячеек по нормали, {len(slab.atoms)} атомов; 2D PBC, вакуум по нормали.')
        values,conv,coeff=solve(slab,s,emit,return_coefficients=True);xx,yy=np.meshgrid(slab.x,slab.y);table=np.column_stack([xx.ravel(),yy.ravel(),values.ravel()])
        event(emit,'phase',phase='export',completed=0,total=1,unit='экспорт',counts={'point_done':s.nx*s.ny},message=f'Карта рассчитана: {s.nx*s.ny} точек. Сохранение таблиц и изображений')
        np.savetxt(work/'potential.dat',table,fmt='%.12e',header='X_angstrom Y_angstrom ESP_volt\n'+ascii_source_label(s.mode)+'; 2D periodic slab; observed-side vacuum = 0; Cartesian X,Y')
        table[:,2]/=HARTREE_V;np.savetxt(work/'potential_au.dat',table,fmt='%.12e',header='X_angstrom Y_angstrom ESP_Eh_per_e')
        np.savez_compressed(work/'potential.npz',x=slab.x,y=slab.y,potential_v=values,
                            lattice_a=slab.lattice*BOHR,periodic_field_v=np.fft.ifft2(coeff).real*len(coeff)**2*HARTREE_V,
                            map_format_version=np.array(2))
        with (work/'slab.xyz').open('w',encoding='utf8') as f:
            f.write(f'{len(slab.atoms)}\nWhole molecules; laboratory Cartesian angstrom\n')
            for si,xyz in slab.molecules:
                for e,r in zip(c.species[si].elements,xyz):f.write(f'{e} {r[0]:.10f} {r[1]:.10f} {r[2]:.10f}\n')
        import matplotlib
        matplotlib.use('Agg')
        from matplotlib.figure import Figure
        fig=Figure(figsize=(8,6),dpi=140);ax=fig.subplots();lim=max(float(np.max(abs(values))),1e-8)
        im=ax.pcolormesh(slab.x,slab.y,values,shading='auto',cmap='RdBu_r',vmin=-lim,vmax=lim)
        ax.set(xlabel='X (Å)',ylabel='Y (Å)',title=f'{s.surface} · {s.distance_a:g} Å · {source_label(s.mode)}');ax.set_aspect('equal')
        fig.colorbar(im,ax=ax,label='ESP (V)');fig.tight_layout();fig.savefig(work/'potential.png')
        warnings=c.warnings[:]
        if not conv['converged']:warnings.append('Целевая численная сходимость не достигнута: предварительная карта.')
        for i,r in enumerate(results,1):
            if r['info'].get('chelpg',{}).get('condition',0)>1e5:warnings.append(f'Молекула {i}: CHELPG fit плохо обусловлен.')
        from . import __version__
        info={'software':'FGLab '+__version__,'mode':s.mode,'source_label':source_label(s.mode),'boundary_conditions':'2D-periodic/open-normal; neutral slab',
              'model':'superposition of isolated molecular SCF densities; no crystal polarization or surface relaxation',
              'potential_reference':'observed-side vacuum at infinity = 0',
              'distance_reference':'max(cut plane, outermost nucleus)' if s.surface=='hkl' else 'outermost nucleus',
              'surface_cut':slab.surface_info,
              'cell_vectors_a':c.cell.tolist(),'surface_frame_columns':slab.frame.tolist(),
              'planar_lattice_a':(slab.lattice*BOHR).tolist(),'probe_z_a':slab.probe_z*BOHR,
              'species':len(c.species),'molecules_per_cell':len(c.instances),'slab_atoms':len(slab.atoms),
              'convergence':conv,'warnings':warnings,'min_v':float(values.min()),'max_v':float(values.max()),
              'settings':s.to_dict(),'cif_disorder':c.disorder_info}
        (work/'summary.json').write_text(json.dumps(info,indent=2,ensure_ascii=False),encoding='utf8')
        (work/'STATUS.txt').write_text(('CONVERGED' if conv['converged'] else 'PRELIMINARY_NOT_CONVERGED')+'\n')
        event(emit,phase='export',completed=1,total=1,unit='экспорт',message='Таблицы, карта и метаданные сохранены')
        event(emit,'finish',status='completed' if conv['converged'] else 'preliminary',message='Потенциал рассчитан' if conv['converged'] else 'Карта предварительная: допуск сходимости не достигнут')
        emit(f'Экспорт: potential.dat (В), potential_au.dat (а.е.), potential.png. Диапазон {values.min():.6g}…{values.max():.6g} В.')
        emit('DONE '+str(work));return work
    except Exception as err:
        (work/'STATUS.txt').write_text('FAILED\n');emit('ОШИБКА: '+str(err));raise
    finally:journal.close()
