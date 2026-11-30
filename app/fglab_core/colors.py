"""Shared element palette used by CPU and OpenGL renderers."""
DEFAULT_COLORS={'H':'#e9edf0','C':'#465a64','N':'#345de4','O':'#e34848','F':'#59bf50',
 'P':'#f39a38','S':'#e2c93d','Cl':'#42ba65','Br':'#a95538','I':'#9262c7',
 'B':'#dcac84','Si':'#d1a36f','Na':'#9d73db','Mg':'#72c992','K':'#9063cd',
 'Ca':'#75bd73','Fe':'#d18b57','Cu':'#c57e49','Zn':'#8da4ad'}
SYMBOLS=('H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og').split()
DEFAULT_COLORS={**dict.fromkeys(SYMBOLS,'#b0bec5'),**DEFAULT_COLORS}
PALETTE=dict(DEFAULT_COLORS)
def set_colors(colors):PALETTE.clear();PALETTE.update(DEFAULT_COLORS);PALETTE.update(colors)
