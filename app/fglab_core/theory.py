"""SCF presets and their calibrated CE coefficients; no numerical imports."""
MODELS={'CE-B3LYP':('b3lyp','6-31g**',(1.0573,.7399,.8708,.6177)),
        'CE-HF':('hf','3-21g',(1.019,.651,.901,.811)),
        'Custom':(None,None,(1.,1.,1.,1.))}

def calibrated_theory(model,functional,basis):
    if model=='Custom':return True
    if model not in MODELS:return False
    functional=str(functional).strip().lower();basis=str(basis).replace(' ','').lower()
    expected_functional,expected_basis,_=MODELS[model]
    if model=='CE-B3LYP' and basis in ('6-31g(d,p)','6-31gdp'):basis='6-31g**'
    return functional==expected_functional and basis==expected_basis

def occ_functional(functional):
    # OCC 0.9.5's method registry omits the short TPSSh name; LibXC and its
    # meta-GGA kernel include the exact functional under the full identifier.
    name=str(functional).strip().lower()
    return {'tpssh':'hyb_mgga_xc_tpssh','m06-2x':'m062x'}.get(name,name)

def occ_basis(basis):
    name=str(basis).strip().lower()
    aliases={'6-31g(d,p)':'6-31g**','6-31gdp':'6-31g**','6-31g(d)':'6-31g*',
             'def2svp':'def2-svp','def2tzvp':'def2-tzvp','def2tzvpp':'def2-tzvpp',
             'def2svpd':'def2-svpd','def2tzvpd':'def2-tzvpd','def2qzvp':'def2-qzvp'}
    return aliases.get(name.replace(' ',''),name)
