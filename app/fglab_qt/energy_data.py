"""Detached native energy-map loading, validation and 3D mesh preparation."""
from pathlib import Path
import copy,json
import numpy as np
from .surface_compute import check,import_result_directory

def read_energy(store,folder,cancel):
    from fglab_core.interaction_display import InteractionField
    from fglab_core.orca_policy import reject_removed_backend
    folder=Path(folder);summary=json.loads((folder/'summary.json').read_text(encoding='utf8'))
    if summary.get('format')!='FGLab-interaction-result':raise ValueError('В папке нет результата взаимодействия.')
    reject_removed_backend(summary)
    with np.load(folder/'interaction.npz',allow_pickle=False) as archive:data={k:archive[k].copy() for k in archive.files}
    if data['points'].shape!=(summary['points'],4) or data['scaled_kjmol'].shape!=(summary['points'],4):raise ValueError('Повреждённая карта энергии.')
    check(cancel)
    try:
        request=json.loads((folder/'input.json').read_text(encoding='utf8'));snapshot=request.get('docking',{})
        input_settings=request.get('settings') or {};merged=dict(input_settings);merged.update(summary.get('settings') or {});summary['settings']=merged
        mode=input_settings.get('mode')
        if summary.get('settings',{}).get('mode') is None and mode in ('point','scan'):
            summary['settings']={**summary.get('settings',{}),'mode':mode}
    except (OSError,ValueError):snapshot={}
    from .surface_studio import energy_kind
    inferred=energy_kind(summary)
    if inferred and summary.get('settings',{}).get('mode') not in ('point','scan'):
        summary['settings']={**summary.get('settings',{}),'mode':inferred}
    field=InteractionField(summary,data)
    folder=import_result_directory(store,folder,cancel);check(cancel);return folder,summary,data,field,snapshot

def energy_scene(summary,data,field,snapshot,values,repeats,relief,alpha,cells,cancel):
    from fglab_core.docking import SurfaceGeometry
    from fglab_core.scene import MolecularScene
    from fglab_core.scene_snapshot import capture
    from fglab_core.camera import Camera
    from fglab_core.interaction_display import cell_segments
    from fglab_core.scene_snapshot import prepare
    from fglab_core.interaction_display import InteractionField
    field=InteractionField(summary,data) # Separate geometry cache from the GUI plot.
    saved=snapshot.get('surface')
    if not saved:raise ValueError('В результате нет сохранённой геометрии подложки.')
    from .surface_studio import energy_kind
    if energy_kind(summary)=='point':
        from fglab_core.docking import DockingState,Pose,find_bonds
        from .surface_compute import docking_scene,cell_outlines
        state=DockingState.from_dict(snapshot);state.pose=Pose(**(summary.get('pose') or snapshot.get('pose',{}))).validate()
        state.pose.x_a,state.pose.y_a=map(float,data['points'][0,2:4])
        bonds=find_bonds(state.molecule.elements,state.molecule.xyz) if state.molecule is not None else np.empty((0,2),int)
        spans=state.repeats_1,state.repeats_2
        document=docking_scene(state.surface,state.surface.tiled(*spans),state.molecule,state.pose,bonds)
        document['outlines']=cell_outlines(state.surface,spans);check(cancel)
        return document,0
    surface=SurfaceGeometry.from_dict(saved);ratios=field.lattice@np.linalg.inv(surface.lattice);central=np.rint(np.diag(ratios)).astype(int)
    if min(central)<1 or not np.allclose(ratios,np.diag(central),atol=1e-7):raise ValueError('Сетка и сохранённая подложка используют разные ячейки.')
    m,n=repeats;elements,xyz,bonds=surface.tiled(int(central[0])*m,int(central[1])*n);check(cancel);scene=MolecularScene();scene.camera=Camera();scene.set_guest(elements,xyz,bonds,[]);scene.selection_labels=False;scene.seamless_surface=True;height=float((summary.get('pose') or snapshot.get('pose') or {})['gap_a']);gain=float(relief)
    if not np.isfinite(gain) or gain<0:raise ValueError('Множитель рельефа должен быть конечным и неотрицательным.')
    from .surface_colors import energy_palette
    triangles,colors,normals,samples=field.mesh(values,m,n,height,gain,float(alpha),cmap=energy_palette(),with_samples=True)
    if len(triangles):scene.set_colored_surface(triangles,colors,normals)
    lines=cell_segments(field.lattice,m,n,height) if cells else np.empty((0,2,3));scene.world_lines=(lines,np.tile([0,0,0,1.],(len(lines),1)),np.full(len(lines),1.15));scene.world_labels=[];check(cancel)
    document=capture(scene);document['probe']={'values':samples,'units':'кДж/моль'}
    return prepare(document,detached=True),len(triangles)

def request_data(settings,state):
    from fglab_core.interaction import prepare_geometry
    settings=copy.deepcopy(settings).validate();state=copy.deepcopy(state);prepare_geometry(state,settings)
    return {'format':'FGLab-interaction','schema_version':1,'settings':settings.to_dict(),'docking':state.to_dict()}
