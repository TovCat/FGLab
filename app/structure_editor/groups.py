"""Explicit rooted graphs for standard monovalent substituent abbreviations.

The dummy '*' is the attachment point, never a retained chemical atom.
Aliases are explicit. Normal alkyl formulas use CnH(2n+1), with a terminal attachment.
"""
import re
from functools import lru_cache
import numpy as np
from . import chemistry

GROUPS={
 'Me':('[*]C','Метил',()),'Et':('[*]CC','Этил',()),
 'nPr':('[*]CCC','н-Пропил',('Pr','n-Pr')),'iPr':('[*]C(C)C','Изопропил',('i-Pr',)),
 'nBu':('[*]CCCC','н-Бутил',('Bu','n-Bu')),'iBu':('[*]CC(C)C','Изобутил',('i-Bu',)),
 'sBu':('[*]C(C)CC','втор-Бутил',('s-Bu',)),'tBu':('[*]C(C)(C)C','трет-Бутил',('t-Bu',)),
 'Ph':('[*]c1ccccc1','Фенил',()),'Bn':('[*]Cc1ccccc1','Бензил',()),
 'OH':('[*]O','Гидроксил',()),'OMe':('[*]OC','Метокси',()),'OEt':('[*]OCC','Этокси',()),
 'OtBu':('[*]OC(C)(C)C','трет-Бутокси',('O-tBu',)),'OPh':('[*]Oc1ccccc1','Фенокси',()),'OBn':('[*]OCc1ccccc1','Бензилокси',()),
 'SH':('[*]S','Тиол',()),'SMe':('[*]SC','Метилтио',()),'SPh':('[*]Sc1ccccc1','Фенилтио',()),
 'NH2':('[*]N','Амино',()),'NHMe':('[*]NC','Метиламино',()),'NMe2':('[*]N(C)C','Диметиламино',()),'NEt2':('[*]N(CC)CC','Диэтиламино',()),
 'CF3':('[*]C(F)(F)F','Трифторметил',()),'OCF3':('[*]OC(F)(F)F','Трифторметокси',()),'CCl3':('[*]C(Cl)(Cl)Cl','Трихлорметил',()),
 'CN':('[*]C#N','Циано',()),'NC':('[*][N+]#[C-]','Изоциано',()),
 'NO2':('[*][N+](=O)[O-]','Нитро',()),'NO':('[*]N=O','Нитрозо',()),
 'COOH':('[*]C(=O)O','Карбоксил',('CO2H',)), 'COO-':('[*]C(=O)[O-]','Карбоксилат',('CO2-',)),
 'COOMe':('[*]C(=O)OC','Метоксикарбонил',('CO2Me',)), 'COOEt':('[*]C(=O)OCC','Этоксикарбонил',('CO2Et',)),
 'CHO':('[*]C=O','Формил',()),'Ac':('[*]C(=O)C','Ацетил',('COMe',)), 'COPh':('[*]C(=O)c1ccccc1','Бензоил',()),
 'CONH2':('[*]C(=O)N','Карбамоил',()),'CONMe2':('[*]C(=O)N(C)C','Диметилкарбамоил',()),
 'Boc':('[*]C(=O)OC(C)(C)C','трет-Бутоксикарбонил',()),'Cbz':('[*]C(=O)OCc1ccccc1','Бензилоксикарбонил',('Z',)),
 'NHAc':('[*]NC(=O)C','Ацетиламино',()),'NHBoc':('[*]NC(=O)OC(C)(C)C','Boc-амино',()),
 'SO2Me':('[*]S(=O)(=O)C','Метилсульфонил',('Ms',)), 'SO2NH2':('[*]S(=O)(=O)N','Сульфамоил',()),
 'SO3H':('[*]S(=O)(=O)O','Сульфо',()),'SiMe3':('[*][Si](C)(C)C','Триметилсилил',('TMS',)),
 'B(OH)2':('[*]B(O)O','Бороновая группа',('B(OH)₂',)),
 'Bpin':('[*]B1OC(C)(C)C(C)(C)O1','Пинаколборонат',()),
}
# Rooted connectivity is explicit: positional isomers have separate entries.
# Common abbreviations were cross-checked against RDKit Abbreviations and
# Deprotect dictionaries; definitions here are concrete SMILES, not SMARTS.
GROUPS.update({
 'nPent':('[*]CCCCC','н-Пентил',('nPen','Pent')),'iPent':('[*]CCC(C)C','Изопентил (изоамил)',('iAm',)),
 'neoPent':('[*]CC(C)(C)C','Неопентил',('Np',)),
 'nHex':('[*]CCCCCC','н-Гексил',('Hex',)),'nHept':('[*]CCCCCCC','н-Гептил',('Hept',)),
 'nOct':('[*]CCCCCCCC','н-Октил',('Oct',)),'nNon':('[*]CCCCCCCCC','н-Нонил',('Non',)),
 'nDec':('[*]CCCCCCCCCC','н-Децил',('Dec',)),'nDodec':('[*]CCCCCCCCCCCC','н-Додецил',('Lauryl',)),
 '2-EH':('[*]CC(CC)CCCC','2-Этилгексил',('2EH',)),
 'cPr':('[*]C1CC1','Циклопропил',('cyclopropyl',)),'cBu':('[*]C1CCC1','Циклобутил',()),
 'cPent':('[*]C1CCCC1','Циклопентил',()),'Cy':('[*]C1CCCCC1','Циклогексил',('cHex',)),
 'Ad':('[*]C12CC3CC(CC(C3)C1)C2','Адамантан-1-ил',('1-Ad',)),
 'Vinyl':('[*]C=C','Винил',('Vi',)),'Allyl':('[*]CC=C','Аллил',('All',)),
 'Ethynyl':('[*]C#C','Этинил',()),'Propargyl':('[*]CC#C','Пропаргил',()),
 'oTol':('[*]c1ccccc1C','о-Толил',('o-Tol',)),'mTol':('[*]c1cccc(C)c1','м-Толил',('m-Tol',)),
 'pTol':('[*]c1ccc(C)cc1','п-Толил',('p-Tol',)),
 'Mes':('[*]c1c(C)cc(C)cc1C','Мезитил (2,4,6-триметилфенил)',()),
 '1-Naph':('[*]c1cccc2ccccc12','Нафталин-1-ил',('1-Np',)),
 '2-Naph':('[*]c1ccc2ccccc2c1','Нафталин-2-ил',('2-Np',)),
 '2-Py':('[*]c1ccccn1','Пиридин-2-ил',('2-pyridyl',)),
 '3-Py':('[*]c1cccnc1','Пиридин-3-ил',('3-pyridyl',)),
 '4-Py':('[*]c1ccncc1','Пиридин-4-ил',('4-pyridyl',)),
 '2-Th':('[*]c1cccs1','Тиофен-2-ил',('2-thienyl',)),
 '3-Th':('[*]c1ccsc1','Тиофен-3-ил',('3-thienyl',)),
 '2-Fur':('[*]c1ccco1','Фуран-2-ил',('2-furyl',)),
 '3-Fur':('[*]c1ccoc1','Фуран-3-ил',('3-furyl',)),
 'N-Pyrrol':('[*]n1cccc1','Пиррол-1-ил (через N)',()),
 'Morph':('[*]N1CCOCC1','Морфолин-4-ил (через N)',()),
 'Pip':('[*]N1CCCCC1','Пиперидин-1-ил',()),'Pyrrol':('[*]N1CCCC1','Пирролидин-1-ил',()),
 'Pz':('[*]N1CCNCC1','Пиперазин-1-ил',()),
 'OiPr':('[*]OC(C)C','Изопропокси',()),'OnBu':('[*]OCCCC','н-Бутокси',('OBu',)),
 'OiBu':('[*]OCC(C)C','Изобутокси',()),'OAc':('[*]OC(=O)C','Ацетокси',()),
 'OBz':('[*]OC(=O)c1ccccc1','Бензоилокси',()),
 'PMP':('[*]c1ccc(OC)cc1','п-Метоксифенил',()),
 'PMB':('[*]Cc1ccc(OC)cc1','п-Метоксибензил',()),
 'Tr':('[*]C(c1ccccc1)(c1ccccc1)c1ccccc1','Трифенилметил (тритил)',('Trt',)),
 'MOM':('[*]COC','Метоксиметил',()),'MEM':('[*]COCCOC','2-Метоксиэтоксиметил',()),
 'SEM':('[*]COCC[Si](C)(C)C','2-(Триметилсилил)этоксиметил',()),
 'THP':('[*]C1CCCCO1','Тетрагидропиран-2-ил',()),
 'Bz':('[*]C(=O)c1ccccc1','Бензоил',()),'Piv':('[*]C(=O)C(C)(C)C','Пивалоил',()),
 'TFA':('[*]C(=O)C(F)(F)F','Трифторацетил',()),
 'Fmoc':('[*]C(=O)OCC1c2ccccc2-c2ccccc21','9-Флуоренилметоксикарбонил',()),
 'Alloc':('[*]C(=O)OCC=C','Аллилоксикарбонил',()),
 'NHFmoc':('[*]NC(=O)OCC1c2ccccc2-c2ccccc21','Fmoc-амино',()),
 'NHCbz':('[*]NC(=O)OCc1ccccc1','Cbz-амино',()),'NHAlloc':('[*]NC(=O)OCC=C','Alloc-амино',()),
 'Phth':('[*]N1C(=O)c2ccccc2C1=O','Фталимидо (через N)',()),
 'TBS':('[*][Si](C)(C)C(C)(C)C','трет-Бутилдиметилсилил',('TBDMS',)),
 'TES':('[*][Si](CC)(CC)CC','Триэтилсилил',()),
 'TIPS':('[*][Si](C(C)C)(C(C)C)C(C)C','Триизопропилсилил',()),
 'TBDPS':('[*][Si](c1ccccc1)(c1ccccc1)C(C)(C)C','трет-Бутилдифенилсилил',()),
 'SEt':('[*]SCC','Этилтио',()),'StBu':('[*]SC(C)(C)C','трет-Бутилтио',()),
 'SAc':('[*]SC(=O)C','Ацетилтио',()),'SCN':('[*]SC#N','Тиоцианато',()),
 'NCS':('[*]N=C=S','Изотиоцианато',()),'NCO':('[*]N=C=O','Изоцианато',()),
 'N3':('[*]N=[N+]=[N-]','Азидо',()),'NHNH2':('[*]NN','Гидразино',()),
 'NHPh':('[*]Nc1ccccc1','Фениламино',()),'NPh2':('[*]N(c1ccccc1)c1ccccc1','Дифениламино',()),
 'NMe3+':('[*][N+](C)(C)C','Триметиламмонио',()),
 'NH3+':('[*][NH3+]','Аммонио',()),'O-':('[*][O-]','Оксидо',()),'S-':('[*][S-]','Сульфидо',()),
 'CHF2':('[*]C(F)F','Дифторометил',()),'CH2F':('[*]CF','Фторметил',()),
 'C2F5':('[*]C(F)(F)C(F)(F)F','Пентафторэтил',()),'SF5':('[*]S(F)(F)(F)(F)F','Пентафторсульфанил',()),
 'COOtBu':('[*]C(=O)OC(C)(C)C','трет-Бутоксикарбонил',('CO2tBu',)),
 'CONHEt':('[*]C(=O)NCC','Этилкарбамоил',()),
 'CONHMe':('[*]C(=O)NC','Метилкарбамоил',()),
 'COCH2CH3':('[*]C(=O)CC','Пропионил',()),
 'SO2Ph':('[*]S(=O)(=O)c1ccccc1','Фенилсульфонил',()),
 'Ts':('[*]S(=O)(=O)c1ccc(C)cc1','п-Толуолсульфонил (тозил)',('Tos',)),
 'Tf':('[*]S(=O)(=O)C(F)(F)F','Трифторметансульфонил (трифлил)',()),
 'OTs':('[*]OS(=O)(=O)c1ccc(C)cc1','Тозилокси',()),
 'OMs':('[*]OS(=O)(=O)C','Мезилокси',()),'OTf':('[*]OS(=O)(=O)C(F)(F)F','Трифлато',()),
 'PPh2':('[*]P(c1ccccc1)c1ccccc1','Дифенилфосфино',()),
 'P(O)Ph2':('[*]P(=O)(c1ccccc1)c1ccccc1','Дифенилфосфорил',()),
 'P(O)(OH)2':('[*]P(=O)(O)O','Фосфоно',()),
 'OP(O)(OH)2':('[*]OP(=O)(O)O','Фосфато',()),
})

ALIASES={alias.casefold():name for name,(_,_,aliases) in GROUPS.items() for alias in (name,*aliases)}

def normalize(text):
    return str(text).strip().translate(str.maketrans('₀₁₂₃₄₅₆₇₈₉','0123456789'))


def alkyl_size(text):
    match=re.fullmatch(r'C(\d*)H(\d+)',text,re.IGNORECASE)
    if not match:return None
    n=int(match[1] or 1);h=int(match[2])
    if not 1<=n<=400:raise ValueError('Линейная алкильная группа: от 1 до 400 атомов C (общий предел холста — 400 атомов).')
    if h!=2*n+1:raise ValueError(f'Для одновалентного алкила C{n} ожидается H{2*n+1}, а не H{h}. Например: C2H5, C3H7. Формула не была исправлена автоматически.')
    return n


def definition(name):
    key=normalize(name);canonical=ALIASES.get(key.casefold())
    if canonical:return GROUPS[canonical]
    n=alkyl_size(key)
    if n is not None:return '[*]'+'C'*n,f'Линейный первичный алкил C{n}H{2*n+1}',()
    raise ValueError('Неизвестная группа: '+key)


def resolve(text):
    key=normalize(text)
    if key.casefold() in ALIASES:return 'group',ALIASES[key.casefold()]
    n=alkyl_size(key)
    if n is not None:return 'group',('CH3' if n==1 else f'C{n}H{2*n+1}')
    from geometry_editor.model import element
    try:
        e=element(key)
        if key==e:return 'atom',e
    except ValueError:pass
    raise ValueError('Неизвестный элемент или сокращённая группа: '+key+'. Выберите обозначение из библиотеки. Для линейного алкила используйте CnH(2n+1), например C12H25.')

@lru_cache(maxsize=160)
def template(name):
    """One immutable, canonically oriented layout for insertion and preview."""
    Chem,_=chemistry.rdkit()
    from rdkit.Chem import rdDepictor
    from .model import BOND_LENGTH
    mol=Chem.MolFromSmiles(definition(name)[0])
    dummy=next(a.GetIdx() for a in mol.GetAtoms() if a.GetAtomicNum()==0)
    root=mol.GetAtomWithIdx(dummy).GetNeighbors()[0].GetIdx()
    rdDepictor.Compute2DCoords(mol,canonOrient=True,bondLength=BOND_LENGTH)
    conf=mol.GetConformer()
    xy=np.asarray(conf.GetPositions())[:,:2];xy=xy-xy[root]
    v=-xy[dummy];v/=np.linalg.norm(v)
    xy=xy@np.array([[v[0],-v[1]],[v[1],v[0]]])
    hs=[a.GetTotalNumHs() for a in mol.GetAtoms()]
    Chem.Kekulize(mol,clearAromaticFlags=True)
    atoms=tuple((a.GetIdx(),a.GetSymbol(),a.GetFormalCharge(),a.GetNumExplicitHs(),tuple(xy[a.GetIdx()]),hs[a.GetIdx()]) for a in mol.GetAtoms() if a.GetIdx()!=dummy)
    bonds=tuple((b.GetBeginAtomIdx(),b.GetEndAtomIdx(),b.GetBondTypeAsDouble()) for b in mol.GetBonds() if dummy not in (b.GetBeginAtomIdx(),b.GetEndAtomIdx()))
    return root,atoms,bonds


def insert(s,name,point,anchor=None,direction=None,expanded=False):
    name=ALIASES.get(normalize(name).casefold(),normalize(name))
    root,atoms,bonds=template(name)
    d=np.asarray(direction if direction is not None else [1.,0.],dtype=float)
    angle=np.arctan2(d[1],d[0]);c,t=np.cos(angle),np.sin(angle)
    rot=np.array([[c,-t],[t,c]])
    mapping={i:s.add_atom(symbol,np.asarray(point)+rot@xy,charge,h) for i,symbol,charge,h,xy,_ in atoms}
    rootid=mapping[root]
    for a,b,order in bonds:s.set_bond(mapping[a],mapping[b],order)
    for i in mapping.values():
        a=s.atom(i)
        if i==rootid:a.label=name
        else:a.parent=rootid
    if anchor is not None:s.set_bond(anchor,rootid)
    if expanded:expand(s,rootid)
    s.validate();return rootid

def expand(s,root):
    if s.atom(root).label:resolve(s.atom(root).label)
    for a in s.atoms:
        if a.id==root:a.label=''
        if a.parent==root:a.parent=0


@lru_cache(maxsize=160)
def preview_svg(name,width=320,height=230):
    """Expanded group and an attachment stub, only for the group picker."""
    from rdkit import Chem
    from rdkit.Chem.Draw import rdMolDraw2D
    from .model import BOND_LENGTH
    root,atoms,bonds=template(name)
    mol=Chem.MolFromSmiles(definition(name)[0])
    dummy=next(a.GetIdx() for a in mol.GetAtoms() if not a.GetAtomicNum())
    conf=Chem.Conformer(mol.GetNumAtoms());conf.Set3D(False)
    conf.SetAtomPosition(dummy,(-BOND_LENGTH,0.,0.))
    for i,_,_,_,(x,y),_ in atoms:conf.SetAtomPosition(i,(x,y,0.))
    mol.AddConformer(conf,assignId=True)
    drawer=rdMolDraw2D.MolDraw2DSVG(width,height)
    opts=drawer.drawOptions();opts.padding=.12;opts.fixedBondLength=32;opts.atomLabels[dummy]=' '
    drawer.DrawMolecule(mol)
    end=drawer.GetDrawCoords(dummy)
    drawer.FinishDrawing();svg=drawer.GetDrawingText()
    svg=re.sub(r"<path\b[^>]*?\bd=''[^>]*/>",'',svg)
    stub=mol.GetBondBetweenAtoms(dummy,root).GetIdx()
    svg=re.sub(r"(<path class='bond-"+str(stub)+r" [^']*'[^>]*?style=')",r"\1stroke-dasharray:4,3;",svg)
    mark=f'<circle cx="{end.x:.2f}" cy="{end.y:.2f}" r="2.4" fill="#16838b"/>'
    return svg.replace('</svg>',mark+'</svg>')


def set_label(s,ident,text):
    """Replace the anchor, preserving its ID and external bonds.

    Unresolved text remains editable and serializable, but cannot enter 3D.
    Chemical invalidity is a drawing diagnostic, not lost user input.
    """
    text=normalize(text)
    if not text or len(text)>32:raise ValueError('Метка: от 1 до 32 символов.')
    atom=s.atom(ident)
    try:kind,value=resolve(text)
    except ValueError:
        atom.label=text;return
    s.delete([a.id for a in s.atoms if a.parent==ident])
    if kind=='atom':
        atom.element=value;atom.hydrogens=0;atom.label='';return
    point=s.pos(ident);near=s.neighbours(ident)
    direction=point-s.pos(near[0]) if near else np.array([1.,0.])
    fragment=type(s)();root=insert(fragment,value,point,direction=direction)
    source=fragment.atom(root);atom.element=source.element;atom.charge=source.charge;atom.hydrogens=source.hydrogens;atom.radicals=source.radicals;atom.label=source.label
    mapping={root:ident}
    for a in fragment.atoms:
        if a.id==root:continue
        mapping[a.id]=s.add_atom(a.element,[a.x,a.y],a.charge,a.hydrogens)
        child=s.atom(mapping[a.id]);child.parent=ident;child.radicals=a.radicals
    for b in fragment.bonds:s.set_bond(mapping[b.a],mapping[b.b],b.order,b.style,b.stereo)
    s.validate()


def check_labels(s):
    for a in s.atoms:
        if a.label:
            try:resolve(a.label)
            except ValueError as error:raise ValueError('Атом '+str(a.id)+': '+str(error)) from error
