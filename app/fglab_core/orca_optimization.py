"""Native ORCA optimizer presets only."""
# TolE, TolMaxG, TolRMSG, TolMaxD, TolRMSD (atomic units).
NATIVE={'normal':('Opt',(5e-6,3e-4,1e-4,4e-3,2e-3)),
        'tight':('TightOpt',(1e-6,1e-4,3e-5,1e-3,6e-4)),
        'verytight':('VeryTightOpt',(2e-7,3e-5,8e-6,2e-4,1e-4))}
def thresholds(name):return NATIVE[name][1]

def satisfies(previous,requested):
    try:return all(a<=b for a,b in zip(thresholds(previous),thresholds(requested)))
    except KeyError:return False


def effective_thresholds(settings):
    from .molecule_advanced import get
    if get(settings,'opt_custom_tolerances'):return [float(get(settings,k)) for k in ('opt_tol_e','opt_tol_maxg','opt_tol_rmsg','opt_tol_maxd','opt_tol_rmsd')]
    name=settings.get('opt_convergence','normal') if isinstance(settings,dict) else settings.opt_convergence
    return list(thresholds(name))
