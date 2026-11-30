"""Analytic sample plots/meshes and illustrative tables for native UI capture."""
import numpy as np
from .interface_demo import save_result,NOTICE
from fglab_core.project_store import atomic_json

def prepare(demo):
    out={};m=demo.water
    base={'format':'FGLab-density-postprocessing','schema':1,'field':'density','overlay':None,'elements':m.elements,'geometry_a':m.xyz.tolist(),'geometry_reference':demo.summary['geometry_reference'],'execution_location':'client','isovalue':.02,'settings':{'analysis_method':'mulliken','spacing_a':.2,'isovalue':.02},'request':{'spacing_a':.2,'points_a':[[-3,0,0],[3,0,0],[0,3,0]]}}
    for mode in ('line','plane','isosurface','topology','charges'):
        folder=demo.store.root/('results/DEMO_post_'+mode);save_result(folder,{**base,'mode':mode,'field':'charges' if mode=='charges' else 'density'})
        if mode=='line':
            d=np.linspace(0,6,180);values=.02+.3*np.exp(-(d-3)**2/.4)+.1*np.exp(-(d-4.2)**2/.3);np.savez(folder/'sampling.npz',distance_a=d,values=values)
        elif mode=='plane':
            x=np.linspace(-3,3,56);xx,yy=np.meshgrid(x,x,indexing='ij');v=.002+.2*np.exp(-((xx+.5)**2+yy**2)/.9)+.1*np.exp(-((xx-.9)**2+(yy-.5)**2)/.7);np.savez(folder/'sampling.npz',axis_a=x,values=v,origin_a=np.zeros(3),u=np.array([1.,0,0]),v=np.array([0.,1,0]))
        elif mode=='isosurface':
            from fglab_core.gl_scene import unit_sphere
            unit=unit_sphere(16).reshape(-1,3,3);t=unit*1.5+m.xyz.mean(0);np.savez(folder/'mesh.npz',triangles=t,normals=unit,phase=np.ones(len(t)))
        elif mode=='topology':
            cp=[{'id':i+1,'kind':'NCP','xyz_a':point.tolist(),'rho':.3,'laplacian':-.2,'gradient_norm':0.} for i,point in enumerate(m.xyz)]
            paths=[]
            for i in (1,2):
                point=(m.xyz[0]+m.xyz[i])/2;cp.append({'id':len(cp)+1,'kind':'BCP','xyz_a':point.tolist(),'rho':.1,'laplacian':-.05,'gradient_norm':0.});paths.append({'points_a':np.linspace(m.xyz[0],m.xyz[i],20).tolist(),'complete':True})
            atomic_json(folder/'topology.json',{'critical_points':cp,'paths':paths,'counts':{'NCP':3,'BCP':2,'RCP':0,'CCP':0},'poincare_hopf':1,'ui_demo':True})
        else:atomic_json(folder/'population.json',{'method':'mulliken','elements':m.elements,'geometry_a':m.xyz.tolist(),'charges':{'mulliken':{'charges_e':[-.7,.35,.35],'populations_e':[8.7,.65,.65]},'lowdin':{'charges_e':[-.5,.25,.25],'populations_e':[8.5,.75,.75]}},'diagnostics':{},'references':{'mulliken':NOTICE},'ui_demo':True})
        out['post-'+mode]=folder
    return out
