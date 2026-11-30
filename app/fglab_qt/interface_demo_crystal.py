"""Illustrative AE numbers; common real morphology geometry, no energy job."""
from fglab_core.crystal import read_crystal
from fglab_core.crystal_analysis import facets,build_morphology
from .interface_demo import NOTICE

def add_illustrative_ae(summary,cif):
    catalog=facets(read_crystal(cif),summary['settings']);rates=[10.+3.*abs(f.hkl[0])+abs(f.hkl[1]) for f in catalog]
    shape=build_morphology(catalog,rates,summary['settings'],'DEMO · illustrative AE, no ORCA');records={}
    for face,rate in zip(catalog,rates):
        selected={'offset':0.,'e_latt_kjmol':-45.,'e_slice_kjmol':-45.+rate,'e_att_kjmol':-rate,'layer_thickness_a':face.d_spacing_a,'converged':False,'last_shell_change_kjmol':.2,'convergence':[{'radius_a':r,'e_latt_kjmol':-45.+d,'e_slice_kjmol':-45.+rate+.8*d,'e_att_kjmol':-rate+.2*d} for r,d in [(4.,2.),(6.,1.),(8.,0.)]],'ui_demo':True}
        records[' '.join(map(str,face.hkl))]={'hkl':face.hkl,'selected':selected,'terminations':[selected]}
    for face in shape['facets']:
        r=records[' '.join(map(str,face['hkl']))]['selected'];face.update(attachment_energy_kjmol=r['e_att_kjmol'],relative_growth_rate=abs(r['e_att_kjmol'])/max(rates),converged=False,layer_offset=0.)
    summary['bfdh_morphology']=summary['morphology'];summary['attachment_energy']={'morphology':shape,'facets':records,'all_converged':False,'radii_a':[4.,6.,8.],'normalization':'kJ/mol · DEMO','limitations':[NOTICE],'ui_demo':True}
