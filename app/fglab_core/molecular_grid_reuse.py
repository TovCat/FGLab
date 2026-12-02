"""Find existing certified Cube inputs for a new contour of the same field."""
from pathlib import Path
from .field_cache import request,cached


def cached_cubes(options):
    """Return base and optional overlay paths, never a mesh interpolated from another level.

    The cache contracts include the volume generator, exact grid step, actual
    saved wavefunction, orbital number and spin, independent of the contour.
    Work on a detached request: large-file verification is not a GUI operation.
    """
    folder=Path(options['folder']);spacing=options['spacing'];mode=options['mode']
    spin,index=options.get('spin'),options.get('index')
    overlay=bool(options.get('overlay')) and mode!='esp'
    native=bool(options.get('native'))
    def check(kind,s=None,i=None):
        try:
            path,stamp=request(folder,spacing,kind,s,i)
            return path if cached(path,stamp) else None
        except (OSError,ValueError,TypeError):
            return None
    if native:
        # Alpha/beta densities are not a native fallback in this workflow.
        # Leave the existing mixed-provider path alone for those requests.
        if mode in ('alpha_density','beta_density'):return None
        both=check('density_esp') if overlay or mode=='esp' or mode in ('density','spin_density') else None
        if mode=='esp':return (both/'ESP.cube',None) if both else None
        if mode=='orbital':base=check('orbital',spin,index)
        else:
            density=both or (check('density-native') if not overlay else None)
            base=density/('Ds.cube' if mode=='spin_density' else 'Dt.cube') if density else None
        esp=both/'ESP.cube' if overlay and both else None
    else:
        if mode=='orbital':base=check('orbital-local',spin,index)
        elif mode in ('density','spin_density'):
            density=check('density-local')
            base=density/('Ds.cube' if mode=='spin_density' else 'Dt.cube') if density else None
        else:base=check(mode+'-local')
        esp=check('esp-local') if overlay and base is not None else None
    if base is None or overlay and esp is None:return None
    return base,esp
