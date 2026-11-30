"""Analytic sample energy map with the real saved surface-result schema."""
from dataclasses import asdict

import numpy as np
from fglab_core.project_store import atomic_json
from .interface_demo import save_result


def energy(folder, state):
    n = 14
    u, v = np.meshgrid(np.arange(n)/n, np.arange(n)/n)
    uv = np.column_stack((u.ravel(), v.ravel()))
    lattice = state.surface.lattice
    xy = uv @ lattice
    points = np.column_stack((uv, xy))
    wave = np.cos(2*np.pi*u).ravel() + .6*np.sin(2*np.pi*v).ravel()
    components = np.column_stack((-6+wave, -3+.2*wave, -10+wave, 7+.5*wave))
    save_result(folder, {'format':'FGLab-interaction-result', 'schema_version':1, 'engine_type':'occ',
                         'points':len(points), 'pose':asdict(state.pose), 'lattice_a':lattice.tolist(),
                         'settings':{'mode':'scan', 'nx':n, 'ny':n, 'periodic':True}})
    np.savez(folder/'interaction.npz', points=points, lattice_a=lattice,
             scaled_kjmol=components, total_kjmol=components.sum(axis=1))
    atomic_json(folder/'input.json', {'docking':state.to_dict(), 'ui_demo':True})
    return folder
