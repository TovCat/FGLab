"""Magnetic isotope spins and gamma/2pi (MHz/T); independent of QC isotope choice.

Reference: IUPAC Recommendations 2001, PAC 73, 1795–1818
https://publications.iupac.org/pac/73/11/1795/index.html
Magnetogyric ratios here are gamma/2pi (MHz/T), not rad/s/T.
Natural fractions are conventional terrestrial representative compositions,
not sample-specific abundances. Values may be overridden in the sample model.
"""
# mass: (I, gamma/2pi MHz/T)
DATA={'H':{1:(.5,42.57747892),2:(1.,6.5359028)},'B':{10:(3.,4.57519),11:(1.5,13.66298)},'C':{12:(0.,0.),13:(.5,10.7084)},'N':{14:(1.,3.0770),15:(.5,-4.3160)},'O':{16:(0.,0.),17:(2.5,-5.772),18:(0.,0.)},'F':{19:(.5,40.052)},'P':{31:(.5,17.235)},'Si':{28:(0.,0.),29:(.5,-8.465),30:(0.,0.)},'S':{32:(0.,0.),33:(1.5,3.2716),34:(0.,0.),36:(0.,0.)},'Cl':{35:(1.5,4.1765),37:(1.5,3.4765)},'Br':{79:(1.5,10.667),81:(1.5,11.499)},'Al':{27:(2.5,11.103)},'Na':{23:(1.5,11.262)},'Mg':{24:(0.,0.),25:(2.5,-2.608),26:(0.,0.)},'Cu':{63:(1.5,11.285),65:(1.5,12.089)}}
NATURAL={'H':{1:.999885,2:.000115},'B':{10:.199,11:.801},'C':{12:.9893,13:.0107},'N':{14:.99636,15:.00364},'O':{16:.99757,17:.00038,18:.00205},'F':{19:1.},'P':{31:1.},'Si':{28:.92223,29:.04685,30:.03092},'S':{32:.9499,33:.0075,34:.0425,36:.0001},'Cl':{35:.7576,37:.2424},'Br':{79:.5069,81:.4931},'Al':{27:1.},'Na':{23:1.},'Mg':{24:.7899,25:.10,26:.1101},'Cu':{63:.6915,65:.3085}}
NOMINAL={e:max((i for i,v in values.items() if v[0]>0),key=lambda i:NATURAL[e].get(i,0.)) for e,values in DATA.items()}
MAJOR={e:max(values,key=values.get) for e,values in NATURAL.items()}

def isotope(element,mass):
    from .models import InputError
    try:
        spin,gamma=DATA[element][int(mass)];return {'spin':spin,'gamma_mhz_t':gamma}
    except (KeyError,ValueError):raise InputError(f'Нет проверенных ядерных параметров для {mass}{element}; этот изотоп не подменяется немагнитным.')
