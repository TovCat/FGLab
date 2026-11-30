"""Clearly labelled illustrative spectroscopy, PES and saved mesh examples."""
import copy
import numpy as np
from .interface_demo import save_result,NOTICE

def prepare(demo):
    from fglab_core.spectroscopy_parameters import DEFAULTS
    from fglab_core.orca_epr import tensor
    from .molecule_data import read_result
    s=demo.summary;m=demo.water;folder=demo.molecule_folder
    s['orbitals']['restricted']=True
    for state in s['excited_states']:state['spin']='singlet'
    s['charge_cycles']={'ip_vertical_ev':7.2,'ea_vertical_ev':.5,'lambda_hole_ev':.2}
    s['nmr']={'elements':m.elements,'geometry_a':m.xyz.tolist(),'settings':{'nmr_linewidth_hz':1.,'nmr_frequency_mhz':400.},'signals':[{'atom_index':i,'element':'H','shielding_ppm':31.-shift,'shift_ppm':shift} for i,shift in [(1,2.),(2,4.2)]],'lines':[{'atom_index':i,'atom_indices':[i],'element':'H','shift_ppm':shift+delta,'intensity':1.} for i,shift in [(1,2.),(2,4.2)] for delta in [-.012,.012]],'equivalent_groups':[[1],[2]],'couplings':[{'atom_i':1,'atom_j':2,'j_hz':9.6}],'ui_demo':True}
    q=np.linspace(.85,1.35,9);energies=-76.+.2*(q-1.05)**2;xyz=np.tile(m.xyz,(len(q),1,1));xyz[:,1,:]=m.xyz[0]+q[:,None]*(m.xyz[1]-m.xyz[0])
    s['pes']={'coordinate':'bond','coordinate_kind':'bond','coordinate_label':'Расстояние 1–2','coordinate_unit':'Å','atoms_1based':[1,2],'minimum_point':int(energies.argmin()),'units':'Å','relaxed':True,'points':len(q),'sampled_range_kjmol':float(np.ptp(energies)*2625.5)};np.savez(folder/'pes.npz',coordinate_values=q,energies_hartree=energies,geometry_a=xyz)
    from fglab_core.nci_fields import write_cube
    fields=folder/'fields/DEMO';fields.mkdir(parents=True,exist_ok=True);origin=np.array([-3.,-3.,-3.]);axes=np.eye(3)*.3;points=origin+np.moveaxis(np.indices((21,21,21)),0,-1)@axes
    write_cube(fields/'Dt.cube',m.elements,m.xyz,origin,axes,.2*np.exp(-np.sum(points**2,axis=-1)),NOTICE)
    from scipy.linalg import null_space
    masses=np.array([16.,1.,1.]);center=np.average(m.xyz,axis=0,weights=masses);external=[]
    for direction in np.eye(3):external.extend([(np.tile(direction,(3,1))*np.sqrt(masses)[:,None]).ravel(),(np.cross(m.xyz-center,direction)*np.sqrt(masses)[:,None]).ravel()])
    normal=null_space(np.asarray(external));cart=(normal/np.repeat(np.sqrt(masses),3)[:,None]).T.reshape(3,3,3);cart/=np.linalg.norm(cart,axis=2).max(1)[:,None,None]
    np.savez(folder/'normal_modes.npz',schema=np.array(1),elements=np.asarray(m.elements),geometry_a=m.xyz,masses_u=masses,frequencies_cm1=s['ir']['frequencies_cm1'],q_mass_weighted=normal,display_vectors=cart)
    save_result(folder,s)
    vib=folder.parent/'DEMO_vibronic';vib.mkdir(exist_ok=True);x=np.linspace(12000,35000,700)
    records=[]
    for kind,center in [('abs',25000),('fluor',20000)]:
        y=sum(np.exp(-.5*((x-center-i*1100)/450)**2)*np.exp(-i*.5) for i in range(5));np.savetxt(vib/(kind+'.dat'),np.column_stack([x,y]));records.append({'kind':kind,'file':kind+'.dat','label':'ДЕМО · S1','total':True,'columns':['energy','total']})
    import shutil
    shutil.copy2(folder/'normal_modes.npz',vib/'normal_modes.npz')
    v=copy.deepcopy(s);v.pop('ir',None);v['vibronic']={'method':'VG','settings':dict(DEFAULTS),'spectra':records,'modes':[{'label':'GS','folder':'.','kind':'DEMO analytic'}],'states':{'1':{'gs_normal_displacements_sqrt_u_a':[.1,.2,.1],'abs_native':{'native_huang_rhys':[{'mode':1,'huang_rhys':.1},{'mode':2,'huang_rhys':.2},{'mode':3,'huang_rhys':.1}]}}},'method_description':NOTICE};save_result(vib,v)
    ion=copy.deepcopy(s);ion.pop('nmr',None);ion.pop('ir',None);ion['settings'].update(charge=1,multiplicity=2);ion['optimized']=False;ion['calculation']='epr';experiment={k:v for k,v in DEFAULTS.items() if k.startswith('epr_')};experiment['epr_points']=512
    ion['orbitals']['restricted']=False;ion['orbitals']['beta']=copy.deepcopy(ion['orbitals']['alpha']);ion['orbitals']['beta']['occupied']=4
    ion['epr']={'elements':m.elements,'geometry_a':m.xyz.tolist(),'charge':1,'multiplicity':2,'spin':.5,'spin_s2':.75,'simulation_domain':'DEMO · isotropic CW','g':tensor(np.diag([2.002,2.003,2.004]),'dimensionless'),'hfc':[{**tensor(np.eye(3)*a,'MHz'),'atom_index':i,'element':'H','isotope':1,'spin':.5} for i,a in [(1,8.),(2,12.)]],'experiment':experiment,'ui_demo':True}
    epr=folder.parent/'DEMO_epr';save_result(epr,ion)
    from fglab_core.molecule_summary import format_summary
    for document in (s,v,ion):format_summary(document)
    return {'vibronic':read_result(vib,m.data()),'epr':read_result(epr,m.data())}

def surfaces(demo,panel):
    from fglab_core.isosurface_store import save
    from fglab_core.gl_scene import unit_sphere
    owner=panel.surface_owner();unit=unit_sphere(16).reshape(-1,3,3);center=demo.water.xyz.mean(0);pos=unit*1.5+center;neg=pos[:0];normals=unit
    for label,phase in [('ДЕМО · плотность',0),('ДЕМО · орбиталь HOMO',1)]:
        p=pos if not phase else unit*.7+center+[0,0,.6];n=neg if not phase else unit*.7+center-[0,0,.6];norm=normals if not phase else np.concatenate([normals,normals])
        request={'folder':str(demo.molecule_folder),'label':label,'kind':'orbital' if phase else 'density','level':.02,'spacing_a':.25,'overlay':None,'ui_demo':True}
        save(demo.store.root,owner,request,(demo.water.elements,demo.water.xyz,p,n,norm,None,None),{'positive':'#c84149','negative':'#356cd0'})
    panel.refresh_saved_surfaces()
