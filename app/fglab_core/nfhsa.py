"""NF-HSA prototype: crystal HS, geometric screening, independent dimer NCI.

Only this server workflow imports a quantum engine. Display/reprojection can
operate on saved fields. All descriptors are spatial areas, not energies.
"""
from pathlib import Path
from .file_hash import sha256_file
from dataclasses import replace
import json,math,hashlib,shutil,traceback,csv
import numpy as np
from scipy.spatial import cKDTree
from .models import InputError
from .project_store import atomic_json
from .task_messages import event,WRITE_LOCK
from . import nci_fields as density
from .memory_budget import copy_array,full as managed_full
from .nfhsa_settings import validate
from .nfhsa_surface import Surface,build,sphere,screen,symmetry_copy
from . import nfhsa_nvi as nvi


def derived_surface(base,level):
    from .cube import Cube,isosurface
    from .surface_mesh import prepare_mesh
    from .hirshfeld_refine import refine
    spacing=float(base.axes[0,0]);axes=[base.origin[i]+np.arange(n)*spacing for i,n in enumerate(base.weight.shape)]
    triangles=isosurface(Cube([],np.empty((0,3)),base.origin,base.axes,base.weight),level,max_grid=None,max_triangles=None)
    vertices,faces,normals,metrics=prepare_mesh(triangles)
    if not metrics['closed']:raise InputError('Внутренняя HS не замкнута; уменьшите шаг поверхности.')
    vertices,normals,info=refine(vertices,faces,axes,base.weight,spacing,normals,level=level);metrics.update(level=level,refinement=info)
    return Surface(base.origin,base.axes,base.weight,vertices,faces,normals,metrics)


def states(crystal,species,settings):
    from .interaction import checked_state
    given=settings.get('nf_states',{}).get(str(species),{})
    return checked_state(crystal.species[species].elements,given.get('charge',0),given.get('multiplicity',1),'NF-HSA молекула '+str(species+1))


def electronic_fields(a,b,settings,folder,log=print,field_check=None):
    from . import nfhsa_region as region
    elements=a['elements']+b['elements'];xyz=np.vstack([a['xyz_a'],b['xyz_a']]);charge=a['charge']+b['charge'];low=abs(a['multiplicity']-b['multiplicity'])+1;high=a['multiplicity']+b['multiplicity']-1
    mult=settings['nf_dimer_multiplicity'] or low
    if mult<low or mult>high or (mult-low)%2:raise InputError('Мультиплетность димера несовместима со спинами двух молекул.')
    from .interaction import checked_state
    checked_state(elements,charge,mult,'Димер NCI')
    digest=density.geometry_digest(elements,xyz,charge,mult);mode=settings['nf_density_mode'];info={'geometry_sha256':digest,'charge':charge,'multiplicity':mult,'functional':settings['functional'],'basis':settings['basis'],'elements':elements,'xyz_a':xyz.tolist(),'density_kind':'total_electron_density','density_units':'e/bohr^3','derivative_coordinates':'bohr'}
    check=field_check if settings.get('nf_rdg_optimization','full')=='box' else None
    request={key:settings[key] for key in ('nf_grid_step_a','nf_grid_padding_a')}
    if mode=='reuse':
        source=Path(settings['source_folder'])/'pairs'/folder.name
        metadata=json.loads((source/'density.json').read_text(encoding='utf8'))
        if any(metadata.get(k)!=info[k] for k in ('geometry_sha256','functional','basis')):raise InputError('Сохранённая плотность не соответствует геометрии/состоянию/теории димера '+folder.name)
        if metadata.get('fields_sha256') and sha256_file(source/'fields.npz')!=metadata['fields_sha256']:raise InputError('Контрольная сумма сохранённых полей не совпала: '+folder.name)
        if metadata.get('grid_request') and metadata['grid_request']!=request:raise InputError('Для другого шага/отступа плотности нужны новые поля. Весовую функцию и параметры NVI можно менять без SCF.')
        from .memory_budget import load_npz_array
        with np.load(source/'fields.npz',allow_pickle=False) as f:origin=f['origin'];axes=f['axes']
        fields={key:load_npz_array(source/'fields.npz',key) for key in ('rho','rdg','signed','valid')}
        density.validate_fields(fields,fields['rho'].shape)
        saved=metadata.get('rdg_region')
        if saved:
            full_origin=np.asarray(saved['full_origin_a']);full_axes=np.asarray(saved['full_axes_a']);full_shape=tuple(saved['full_shape'])
        else:
            full_origin,full_axes,full_shape=density.grid(xyz,settings['nf_grid_step_a'],settings['nf_grid_padding_a'],check_memory=False)
            if metadata.get('engine')=='imported total-density CUBE':full_origin,full_axes,full_shape=origin,axes,fields['rho'].shape
        if not np.allclose(axes,full_axes,atol=1e-8):raise InputError('Сохранённая система координат плотности несовместима.')
        if not saved and metadata.get('engine')!='imported total-density CUBE' and (fields['rho'].shape!=full_shape or not np.allclose(origin,full_origin,atol=1e-8)):raise InputError('Для другой сетки плотности нужны новые поля.')
        def reused(current_origin,current_axes,current_shape,selection):
            selection=region.crop(origin,axes,np.array(fields['rho'].shape),current_origin,np.array(current_shape))
            if tuple(current_shape)==fields['rho'].shape and np.allclose(current_origin,origin,atol=1e-8):return fields
            return {k:copy_array(v[selection]) for k,v in fields.items()}
        out_origin,out_axes,out_fields,definition=region.evaluate(reused,full_origin,full_axes,full_shape,a['xyz_a'],b['xyz_a'],settings,log,check)
        info.update(metadata,reused=True,reused_from=str(source),rdg_region=definition,grid_request=request)
        return out_origin,out_axes,out_fields,info
    if mode=='cube':
        manifest=settings.get('density_cubes',{})
        if manifest.get('density_kind')!='total_electron_density' or manifest.get('units')!='e/bohr^3':raise InputError('Манифест должен явно указывать total_electron_density и e/bohr^3.')
        source=manifest.get('pairs',{}).get(folder.name)
        if not source:raise InputError('В манифесте нет CUBE для '+folder.name)
        cube=density.read_cube(source)
        if cube.elements!=elements or np.shape(cube.xyz)!=xyz.shape or not np.allclose(cube.xyz,xyz,atol=1e-5):raise InputError('CUBE должен содержать атомы димера в том же порядке и системе координат (без переориентации).')
        def finite(current_origin,current_axes,current_shape,selection):
            from .cube import Cube
            cropped=Cube(cube.elements,cube.xyz,current_origin,current_axes,copy_array(cube.values[selection]))
            return density.finite_fields(cropped,cores=settings['cores'],memory_gb=settings['memory_gb'])
        out_origin,out_axes,fields,definition=region.evaluate(finite,cube.origin,cube.axes,cube.values.shape,a['xyz_a'],b['xyz_a'],settings,log,check,halo=2)
        info.update(theory_source='user-declared; not inferred from imported CUBE',engine='imported total-density CUBE',source_sha256=sha256_file(source),derivatives='fourth-order central finite differences; invalid two-node halo',rdg_region=definition,grid_request=request)
        return out_origin,out_axes,fields,info
    origin,axes,shape=density.grid(xyz,settings['nf_grid_step_a'],settings['nf_grid_padding_a'],check_memory=False)
    # Check the first requested domain before spending time on SCF.
    next(region.plans(origin,axes,shape,a['xyz_a'],b['xyz_a'],settings))
    from .orca_backend import calculate
    from .wfx_density import fields as wfx_fields
    result=calculate(elements,xyz,charge,mult,settings,folder/'scf',log,export=True)
    def analytic(current_origin,current_axes,current_shape,selection):
        return wfx_fields(Path(result['folder'])/'job.wfx',current_origin,current_axes,current_shape,log)
    out_origin,out_axes,fields,definition=region.evaluate(analytic,origin,axes,shape,a['xyz_a'],b['xyz_a'],settings,log,check)
    info.update(engine='ORCA',version=result.get('version'),derivatives='ORCA WFX analytic primitive first/second derivatives; total spin density sum; all-electron',scf_energy_hartree=result['energy_hartree'],optimization=False,rdg_region=definition,grid_request=request,method_identity=result['method_identity'])

    return out_origin,out_axes,fields,info


def sampling(surface,elements,xyz,external_elements,external_xyz,n):
    p,normal,weight,face=nvi.quadrature(surface.vertices,surface.faces,surface.normals,n)
    _,inside=cKDTree(xyz).query(p);_,outside=cKDTree(external_xyz).query(p)
    names=['···'.join(sorted((elements[i],external_elements[j]))) for i,j in zip(inside,outside)];types=sorted(set(names));mapping={name:i for i,name in enumerate(types)};codes=np.array([mapping[name] for name in names],np.int32)
    return {'points':p,'normals':normal,'weights':weight,'face':face,'types':types,'codes':codes,'inside_atom':inside,'outside_atom':outside,'hit':managed_full(len(p),False,bool)}


def save_sampling(folder,name,data):
    np.savez_compressed(folder/name,points_a=data['points'],normals=data['normals'],weights_a2=data['weights'],face=data['face'],contact_types=np.array(data['types'],dtype='U32'),contact_codes=data['codes'],inside_atom=data['inside_atom'],outside_atom=data['outside_atom'],active=data['hit'],**({'q_sum':data['q_sum']} if 'q_sum' in data else {}))


def process_pair(a,b,s,pair_folder,log,surfaces,index,row,variants,face_count):
    """One dimer owns all large volumes; release them before the next SCF."""
    weights=[lambda p:surfaces[index].values(p),lambda p,j=row['instance'],shift=row['translation_a']:surfaces[j].values(p,shift)]
    guard=lambda origin,axes,fields:nvi.components(origin,axes,fields,s,weights)
    grid_origin,grid_axes,fields,info=electronic_fields(a,b,s,pair_folder,log,field_check=guard)
    estimate=fields['rho'].size*140
    if shutil.disk_usage(pair_folder).free<estimate:raise InputError(f'Для полей димера нужно примерно {estimate/1024**2:.0f} МБ свободного места.')
    np.savez_compressed(pair_folder/'fields.npz',origin=grid_origin,axes=grid_axes,**fields);info['fields_sha256']=sha256_file(pair_folder/'fields.npz');atomic_json(pair_folder/'density.json',info)
    for name,values in [('density',fields['rho']),('rdg',fields['rdg']),('signed_density',fields['signed'])]:density.write_cube(pair_folder/(name+'.cube'),info['elements'],info['xyz_a'],grid_origin,grid_axes,values,name+'; scalar atomic units (RDG dimensionless), no x100 scale')
    display=density.nci_cube_filter(fields,s)
    density.write_cube(pair_folder/'rdg_nci.cube',info['elements'],info['xyz_a'],grid_origin,grid_axes,fields['rdg'],'NCI RDG with density/sign cutoffs, before intra filtering',transform=display)
    labels,retained,records=nvi.components(grid_origin,grid_axes,fields,s,weights)
    density.write_cube(pair_folder/'rdg_filtered.cube',info['elements'],info['xyz_a'],grid_origin,grid_axes,fields['rdg'],'NCI RDG after whole-component HS filtering',transform=density.nci_cube_filter(fields,s,labels,retained))
    np.savez_compressed(pair_folder/'volumes.npz',labels=labels,retained=retained)
    atomic_json(pair_folder/'components.json',{'connectivity':6,'inside_filter':'whole component plus one-grid-cell support inside one crystal HS','components':records})
    projections={}
    for name,(q,delta,normal_step) in variants.items():
        hit,encounters,accuracy=nvi.project(grid_origin,grid_axes,fields,labels,retained,q['points'],q['normals'],s,delta,normal_step);q['hit']|=hit
        local=None
        if s.get('nf_weight_function','none')=='local_projection':
            from .nfhsa_weight import local_projection
            local=local_projection(grid_origin,grid_axes,fields,labels,retained,q['points'],q['normals'],s,hit,delta,normal_step)
            q['q_sum']+=local['q']
        projections[name]=nvi.compare(q['weights'],q['codes'],q['types'],hit,None if local is None else local['q'])
        extra={} if local is None else {'local_q':local['q'],'signed_distance_a':local['signed_distance_a'],'local_component':local['component']}
        np.savez_compressed(pair_folder/('projection_'+name+'.npz'),active=hit,sample_component_pairs=encounters,face_fraction=np.bincount(q['face'],weights=hit,minlength=face_count)/np.bincount(q['face'],minlength=face_count),**extra)
        if local is not None:projections[name]['weighting']={k:v for k,v in local.items() if k not in ('q','signed_distance_a','component')}
        projections[name]['accuracy']=accuracy
    return {**row,'folder':'pairs/'+row['id'],'components_total':len(records),'components_retained':sum(r['retained'] for r in records),'density':info,'projections':projections}


def run(data,log=print):
    from .projects import create_result_folder,project_name
    from .crystal import read_crystal,independent_instances
    from .atomic_reference import normalized_crystal,reference,table
    from .hirshfeld import atomic_density,environment
    s=validate(data.get('settings',{}));folder=create_result_folder(s['output'],project_name('',s.get('project_name',''))+'_nfhsa').resolve();status=folder/'STATUS.txt';status.write_text('RUNNING\n');source=Path(data['cif']).resolve()
    with (folder/'run.log').open('w',encoding='utf8',buffering=1) as journal:
        caller=log
        def log(message):
            with WRITE_LOCK:journal.write(str(message)+'\n');caller(str(message))
        log('Результаты: '+str(folder));atomic_json(folder/'input.json',{**data,'settings':s})
        summary={'format':'FGLab-intermolecular','schema_version':1,'mode':'nfhsa','prototype':True,'algorithm':'NF-HSA / NVI v1','settings':s,'source_cif':str(source),'source_cif_sha256':None,'source_snapshot':'source.cif','central':int(data.get('central',0)),'pairs':[],'stage':'preparing','warnings':[]}
        partial=lambda:atomic_json(folder/'nfhsa.partial.json',summary)
        try:
            summary['source_cif_sha256']=sha256_file(source);shutil.copyfile(source,folder/'source.cif')
            crystal=read_crystal(source,data.get('block',''));index=summary['central']
            if not 0<=index<len(crystal.instances):raise InputError('NF-HSA: выберите молекулу ячейки.')
            origin,rows=sphere(crystal,index,s['nf_radius_a'])
            normalized=0
            if s['hirshfeld_normalize_h']:crystal,normalized=normalized_crystal(crystal)
            central=crystal.instances[index];elements=crystal.species[central.species].elements
            summary.update(sphere_definition={'criterion':'COM distance <= radius','radius_a':s['nf_radius_a'],'geometry':'source CIF before optional X-H normalization','central_included':False},cell_a=crystal.cell.tolist(),spacegroup=crystal.spacegroup,normalization={'enabled':s['hirshfeld_normalize_h'],'atoms':normalized,'applied_to':'both HS and fixed dimer SCF geometries'},central_elements=elements,central_xyz_a=central.xyz.tolist(),sphere_center_a=origin.tolist(),sphere=rows,crystal_warnings=crystal.warnings)
            # Geometry is shared by HS and electronic density. No optimization.
            representatives=independent_instances(crystal);requested={index}|{r['instance'] for r in rows};sources={crystal.instances[j].species:representatives[crystal.instances[j].species] for j in requested}
            unique=sorted(requested|set(sources.values()));references={}
            all_elements=sorted({e for sp in crystal.species for e in sp.elements})
            for e in all_elements:
                references[e]=reference(e) if s['hirshfeld_density']=='thakkar' else atomic_density(e,s['basis'],folder/'free_atoms',s['cores'],s['memory_gb'])
            if s['hirshfeld_density']=='thakkar':summary['atomic_reference_sha256']=hashlib.sha256(json.dumps(table(),sort_keys=True).encode()).hexdigest()
            surfaces={};surface_records={};(folder/'surfaces').mkdir()
            for number,(species,j) in enumerate(sorted(sources.items())):
                event(log,'phase',phase='nf-hs',message=f'NF-HSA: HS независимой молекулы {species+1}; {number+1}/{len(sources)}')
                surfaces[j]=build(crystal,j,.5,s,references,log)
            for j in unique:
                source=sources[crystal.instances[j].species]
                surface=symmetry_copy(surfaces[source],crystal,source,j)
                surface.save(folder/'surfaces'/f'm{j+1:04d}_050.npz');surfaces[j]=surface
                surface_records[str(j)]={'file':f'surfaces/m{j+1:04d}_050.npz','metrics':surface.metrics,'elements':crystal.species[crystal.instances[j].species].elements,'xyz_a':crystal.instances[j].xyz.tolist(),'source_instance':source}
            rows=screen(origin,rows,surfaces);kept=[r for r in rows if r['retained']];summary.update(independent_molecules=len(crystal.species),hs_templates=len(sources),stage='screened',surface_records=surface_records,sphere=rows,screening={'initial':len(rows),'retained':len(kept),'excluded':len(rows)-len(kept),'method':'open COM segment intersects another initial-candidate closed HS w=0.5; simultaneous, non-iterative; independent HS templates with crystallographic symmetry copies'})
            for surface in surfaces.values():surface._triangles=None
            central_surface=surfaces[index];central_surface.save(folder/'central_hs.npz')
            outer,external_xyz=environment(crystal,index,tail_a=s['nf_environment_tail_a'],padding_a=central_surface.metrics['padding_a']);np.savez_compressed(folder/'environment.npz',elements=np.array(outer,dtype='U3'),xyz_a=external_xyz);primary=sampling(central_surface,elements,central.xyz,outer,external_xyz,s['nf_subdivisions'])
            weighted=s['nf_weight_function']=='local_projection'
            if weighted:primary['q_sum']=managed_full(len(primary['hit']),0.)
            def variant(q):return {**q,'hit':managed_full(len(q['hit']),False,bool),**({'q_sum':managed_full(len(q['hit']),0.)} if weighted else {})}
            variants={'main':(primary,s['nf_delta_a'],s['nf_normal_step_a'])}
            if s['nf_convergence']:
                for name,delta in [('delta_half',s['nf_delta_a']*.5),('delta_1_5',s['nf_delta_a']*1.5)]:variants[name]=(variant(primary),delta,s['nf_normal_step_a'])
                finer=sampling(central_surface,elements,central.xyz,outer,external_xyz,2*s['nf_subdivisions'])
                if weighted:finer['q_sum']=managed_full(len(finer['hit']),0.)
                variants['quadrature_double']=(finer,s['nf_delta_a'],s['nf_normal_step_a']);variants['normal_step_half']=(variant(primary),s['nf_delta_a'],s['nf_normal_step_a']*.5)
            summary['classical']=nvi.compare(primary['weights'],primary['codes'],primary['types'],primary['hit'],primary.get('q_sum'));summary['sphere_manifest']={'density_kind':'total_electron_density','units':'e/bohr^3','pairs':{r['id']:'' for r in kept}}
            atomic_json(folder/'density-cubes-template.json',summary['sphere_manifest']);save_sampling(folder,'surface_samples.npz',primary);partial()
            if s['nf_stage']=='full':
                inner={}
                needed={index}|{r['instance'] for r in kept};inner_sources={sources[crystal.instances[j].species] for j in needed}
                for j in inner_sources:inner[j]=derived_surface(surfaces[j],s['nf_inner_weight'])
                for j in sorted(needed):
                    source=sources[crystal.instances[j].species]
                    inner[j]=symmetry_copy(inner[source],crystal,source,j)
                    inner[j].save(folder/'surfaces'/f'm{j+1:04d}_inner.npz')
                    surface_records[str(j)]['inner_file']=f'surfaces/m{j+1:04d}_inner.npz';surface_records[str(j)]['inner_metrics']=inner[j].metrics
                del inner
                (folder/'pairs').mkdir()
                qa,ma=states(crystal,central.species,s)
                for pair_index,row in enumerate(kept):
                    pair_folder=folder/'pairs'/row['id'];pair_folder.mkdir();instance=crystal.instances[row['instance']];other_elements=crystal.species[instance.species].elements;other_xyz=instance.xyz+row['translation_a'];qb,mb=states(crystal,instance.species,s)
                    event(log,'phase',phase='nf-dimer',completed=pair_index,total=len(kept),unit='димеров',message=f'NF-HSA димер {pair_index+1}/{len(kept)} · {row["id"]}')
                    if np.linalg.norm(central.xyz[:,None]-other_xyz[None],axis=-1).min()<.35:raise InputError('Атомы димера ближе 0.35 Å.')
                    a={'elements':elements,'xyz_a':central.xyz.tolist(),'charge':qa,'multiplicity':ma};b={'elements':other_elements,'xyz_a':other_xyz.tolist(),'charge':qb,'multiplicity':mb}
                    result=process_pair(a,b,s,pair_folder,log,surfaces,index,row,variants,len(central_surface.faces))
                    if not result['components_total']:summary['warnings'].append(row['id']+': область RDG не обнаружена на этой сетке; проверьте более мелкую сетку плотности.')
                    summary['pairs'].append(result);summary['stage']='projecting';partial()
            # OR is applied to the common quadrature samples, never to face totals.
            summary['comparison']=nvi.compare(primary['weights'],primary['codes'],primary['types'],primary['hit'],primary.get('q_sum'));summary['convergence']={}
            for name,(q,delta,step) in variants.items():
                result=nvi.compare(q['weights'],q['codes'],q['types'],q['hit'],q.get('q_sum'));result.update(delta_a=delta,subdivisions=s['nf_subdivisions']*(2 if name=='quadrature_double' else 1),requested_normal_step_a=step,coverage_difference_pp=result['coverage_percent']-summary['comparison']['coverage_percent']);summary['convergence'][name]=result
                save_sampling(folder,'samples_'+name+'.npz',q)
            np.savez_compressed(folder/'projection_union.npz',active=primary['hit'],face_fraction=np.bincount(primary['face'],weights=primary['hit'],minlength=len(central_surface.faces))/np.bincount(primary['face'],minlength=len(central_surface.faces)),**({'q_sum':primary['q_sum'],'face_q':np.bincount(primary['face'],weights=primary['q_sum'],minlength=len(central_surface.faces))/np.bincount(primary['face'],minlength=len(central_surface.faces))} if weighted else {}))
            for name in ('quadrature_double','normal_step_half'):
                check=summary['convergence'].get(name)
                if check and abs(check['coverage_difference_pp'])>max(.1,.05*summary['comparison']['coverage_percent']):summary['warnings'].append('NVI: чувствительность к '+name+' выше 0.1 п.п. или 5% покрытия; уточните интегрирование.')
            summary['accuracy']={'sample_rule':'n² equal-area subtriangle centroids; interpolated continuous HS vertex normals','subdivisions':s['nf_subdivisions'],'samples_per_triangle':s['nf_subdivisions']**2,'sample_count':len(primary['points']),'component_filter':'whole component with one-cell conservative support','contact_assignment':'nearest internal/external nucleus in full crystal environment, reciprocal element pairs','union':'boolean OR at common quadrature sample, counted once','density_units':'e/bohr^3','signed_density_scale':1,'hs_units':'angstrom','delta_sensitivity':'different spatial search distances, not a proof of numerical convergence','projection_convergence':'double surface subdivisions and half normal step at same delta; fixed density and HS meshes'}
            if s['nf_rdg_optimization']=='box' and any(not p['density'].get('rdg_region',{}).get('is_full',True) for p in summary['pairs']):summary['warnings'].append('Box — геометрическая область с запасом; полностью изолированные NCI вне неё не обнаруживаются проверкой границы. Проверьте сходимость допуска и сравните с полным расчётом.')
            summary['weighting']={'function':s['nf_weight_function'],'q':'sign(lambda_2) * rho','q_units':'e/bohr^3','integral_units':'angstrom^2 * e/bohr^3','point_rule':'inside NCI: HS point; otherwise closest refined entry on either normal direction','dimer_union':'area uses OR; q sums once per activating dimer','signed_percent':'undefined under cancellation; may be negative or exceed 100%; not energy'}
            if s['nf_stage']=='screen':summary['stage']='screened_only'
            else:summary['stage']='complete'
            if not kept:summary['warnings'].append('Все молекулы экранированы; NCI-покрытие пусто.' if rows else 'В заданном радиусе нет соседей по центрам масс; NCI-покрытие пусто.')
            if summary['comparison']['empty_active_area'] and s['nf_stage']=='full':summary['warnings'].append('Активная площадь равна нулю; условные проценты NCI не определены, а не равны нулю.')
            summary['warnings'].append('NF-HSA — новый пространственный дескриптор в димерном приближении; его валидация на реальных кристаллах ещё требуется. Площади не являются энергиями.')
            rows_csv=summary['comparison']['contacts']
            with (folder/'comparison.csv').open('w',encoding='utf-8-sig',newline='') as stream:
                writer=csv.DictWriter(stream,fieldnames=list(rows_csv[0]) if rows_csv else ['contact']);writer.writeheader();writer.writerows(rows_csv)
            atomic_json(folder/'summary.json',summary);status.write_text('COMPLETE\n');event(log,'finish',status='completed',message='NF-HSA завершён: сравнение площадей и промежуточные поля сохранены.');return folder
        except BaseException:
            partial();status.write_text('FAILED\n');(folder/'error.txt').write_text(traceback.format_exc(),encoding='utf8');raise
