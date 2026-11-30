"""Small demo crystal, genuine promolecular HS, explicitly synthetic NCI fields."""
from pathlib import Path
import numpy as np
from .interface_demo import save_result,NOTICE
from fglab_core.project_store import atomic_json

def prepare(cif,root,nf_settings,cancel):
    from fglab_core.crystal import read_crystal
    from fglab_core.hirshfeld import run
    from fglab_core.nci_fields import write_cube
    c=read_crystal(cif);a=c.instances[0];elements=c.species[a.species].elements
    hs=root/'results/DEMO_hirshfeld';hs.mkdir(exist_ok=True);settings={'basis':'def2-svp','cores':1,'memory_gb':1,'hirshfeld_step_a':.6,'hirshfeld_density':'thakkar','hirshfeld_normalize_h':True}
    h=run(c,0,settings,hs,log=lambda line:None);save_result(hs,{'format':'FGLab-intermolecular','mode':'hirshfeld','source_cif':str(cif),'central':0,'settings':settings,'hirshfeld':h})
    dimer=root/'results/DEMO_dimer';shift=np.array([4.,0,0]);b=a.xyz+shift
    save_result(dimer,{'format':'FGLab-intermolecular','mode':'dimer','settings':{'counterpoise':False},'dimer_mode':'crystal','a':{'elements':elements,'xyz_a':a.xyz.tolist(),'source':str(cif),'charge':0,'multiplicity':1},'b':{'elements':elements,'xyz_a':b.tolist(),'source':str(cif),'charge':0,'multiplicity':1},'result':{'total_kjmol':-12.,'electrostatic':-5.,'polarization':-2.,'dispersion':-11.,'exchange_repulsion':6.}})
    nf=root/'results/DEMO_nfhsa';nf.mkdir(exist_ok=True)
    with np.load(hs/'hirshfeld.npz') as z:vertices=z['vertices_a'].copy();faces=z['faces'].copy();normals=z['vertex_normals'].copy()
    areas=np.linalg.norm(np.cross(vertices[faces[:,1]]-vertices[faces[:,0]],vertices[faces[:,2]]-vertices[faces[:,0]]),axis=1)/2
    def comparison(fraction):
        total=float(areas.sum());active=float(areas@fraction);percent=100*active/total
        return {'coverage_percent':percent,'active_area_a2':active,'total_area_a2':total,'weighted_units':'Å²·e/bohr³','contacts':[{'contact':'H···H','classical_percent':100.,'nci_percent_active':100.,'difference_pp':0.,'nci_percent_total':percent,'nci_area_a2':active,'weighted_integral':-.01*active,'weighted_percent':100.}],'ui_demo':True}
    center=a.xyz.mean(0);inner=center+.8*(vertices-center)
    np.savez(nf/'central_hs.npz',vertices_a=vertices,faces=faces,vertex_normals=normals);np.savez(nf/'inner_hs.npz',vertices_a=inner,faces=faces,vertex_normals=normals)
    xyz_ext=np.vstack([a.xyz+v for v in (shift,-shift,[0,4,0],[0,-4,0],[0,0,4],[0,0,-4])]);np.savez(nf/'environment.npz',xyz_a=xyz_ext,elements=np.asarray(elements*6,dtype='U2'))
    sphere=[];pairs=[]
    for i,delta in enumerate((shift,-shift,np.array([0,4,0]))):
        ident=f'demo-{i+1}';row={'id':ident,'instance':0,'translation_a':delta.tolist(),'center_a':(center+delta).tolist(),'distance_a':4.,'retained':i<2};sphere.append(row)
        if cancel.is_set():raise InterruptedError('Подготовка демо отменена.')
        if i==2:continue
        folder=nf/'pairs'/ident;folder.mkdir(parents=True,exist_ok=True);origin=np.array([-3.,-2.,-2.])+center;axes=np.eye(3)*.25;shape=(40,32,32);points=origin+np.moveaxis(np.indices(shape),0,-1)@axes;mid=center+delta/2;dist=((points-mid)**2).sum(-1);rdg=1.8-1.7*np.exp(-dist/1.4);rho=.01*np.exp(-dist/3);signed=-rho
        for name,field in [('rdg_nci.cube',rdg),('rdg_filtered.cube',np.where(dist<6,rdg,100.))]:write_cube(folder/name,elements*2,np.vstack([a.xyz,a.xyz+delta]),origin,axes,field,NOTICE)
        np.savez(folder/'fields.npz',rho=rho,rdg=rdg,signed=signed,origin=origin,axes=axes,valid=np.ones(shape,dtype=bool));atomic_json(folder/'density.json',{'ui_demo':True,'description':NOTICE,'density_kind':'synthetic_analytic'})
        retained=rdg<=.5;np.savez(folder/'volumes.npz',labels=retained.astype(np.int32),retained=retained)
        direction=delta/4;fraction=np.clip(((vertices[faces].mean(1)-center)@direction-.5)/1.5,0,1);np.savez(folder/'projection_main.npz',face_fraction=fraction,face_q=-.01*fraction,active=fraction>0)
        atomic_json(folder/'components.json',{'components':[{'id':1,'ui_demo':True}]})
        pairs.append({**row,'folder':'pairs/'+ident,'density':{'ui_demo':True},'active_area_a2':float(areas@fraction),'projections':{'main':comparison(fraction)}})
    fraction=np.clip(abs(vertices[faces].mean(1)[:,0]-center[0])/2-.2,0,1);np.savez(nf/'projection_union.npz',face_fraction=fraction,face_q=-.01*fraction,active=fraction>0)
    s=dict(nf_settings)
    from fglab_core.nfhsa_settings import DEFAULTS
    for k,v in DEFAULTS.items():
        if isinstance(v,(float,int)) and not isinstance(v,bool):
            try:s[k]=float(s[k])
            except (ValueError,TypeError):pass
    s.update(nf_radius_a=6.,nf_rdg_level=.5,nf_signed_min=-.03,nf_signed_max=.03,nf_inner_weight=.6,nf_delta_a=.3)
    save_result(nf,{'format':'FGLab-intermolecular','mode':'nfhsa','stage':'complete','source_cif':str(cif),'central':0,'central_elements':elements,'central_xyz_a':a.xyz.tolist(),'sphere_center_a':center.tolist(),'settings':s,'sphere':sphere,'pairs':pairs,'screening':{'initial':3,'retained':2,'excluded':1},'surface_records':{'0':{'elements':elements,'xyz_a':a.xyz.tolist(),'file':'central_hs.npz','inner_file':'inner_hs.npz'}},'hirshfeld':h,'comparison':comparison(fraction),'convergence':{key:{'delta_a':delta,'subdivisions':sub,'requested_normal_step_a':.05,'coverage_percent':comparison(fraction)['coverage_percent'],'coverage_difference_pp':0.,'weighted_integral':comparison(fraction)['contacts'][0]['weighted_integral'],'ui_demo':True} for key,delta,sub in [('main',.3,2),('delta',.4,2),('quadrature',.3,3)]}})
    return {'dimer':dimer,'hirshfeld':hs,'nfhsa':nf}
