"""Linear/graph descriptors, without SCF, conformer search or state claims."""
import hashlib,json,time
import numpy as np
SCHEMA='molecule-profile-2'
MOTIFS={
 'carbonyl':'[CX3]=[OX1]','aldehyde':'[CX3H1](=O)[#6]','ketone':'[#6][CX3](=O)[#6]',
 'nitrile':'[C]#[N]','nitro':'[$([N+](=O)[O-]),$([N](=O)=O)]','amide':'[NX3][CX3](=[OX1])',
 'amine':'[N;X3;+0;!$(N-C=O);!$(N-S(=O)=O)]','arylamine':'[N;X3;+0;!$(N-C=O)]-[c]',
 'hydroxyl':'[O;H1;+0]','carboxyl':'[CX3](=O)[OX2H1,O-]','sulfone':'S(=O)(=O)',
 'quinone':'O=C1C=CC(=O)C=C1','imide':'[NX3]([CX3]=O)[CX3]=O','triazine':'n1cncnc1',
 'pyrrole_n':'[$([nH]),$([n;X3;+0])]','pyridine_n':'[nH0;X2;+0]','thiophene':'s1cccc1',
 'bodipy_candidate':'[B;X4]([F])([F])([N,n])[N,n]',
 'boron_acceptor':'[B;X3;+0]','nitroxide':'[N;X2,X3]~[O]',
 'peroxide':'[O]-[O]','halogen':'[F,Cl,Br,I]','chalcogen':'[S,Se,Te]',
}
DONORS=('amine','arylamine','pyrrole_n','thiophene');ACCEPTORS=('carbonyl','nitrile','nitro','sulfone','imide','triazine','boron_acceptor')


def basic(elements,charge,mult):
    import gemmi
    numbers=[gemmi.Element(e).atomic_number for e in elements];n=sum(numbers)-int(charge);m=int(mult)
    return {'composition':{e:elements.count(e) for e in set(elements)},'schema_version':SCHEMA,'elements':sorted(set(elements)),'atoms':len(elements),'heavy_atoms':sum(e!='H' for e in elements),'charge':int(charge),'multiplicity':m,'electron_count':n,'parity_valid':bool(n>=0 and m>=1 and n>=m-1 and (n-m+1)%2==0),'open_shell':m>1,'anion':charge<0,'cation':charge>0,'transition_metal':any(21<=z<=30 or 39<=z<=48 or 57<=z<=80 or z>=89 for z in numbers),'heavy_element':any(z>36 for z in numbers),'z_max':max(numbers,default=0),'graph_status':'not_attempted','graph_source':None,'groups':None,'aromatic_rings':None,'conjugated_bonds':None,'ct_risk':None,'ct_status':'unknown','diagnostics':[],'unknowns':['electronic_state_character','spin_contamination','orbital_localization'],'profile_version':SCHEMA}


def components(nodes,adj):
    unseen=set(nodes);out=[]
    while unseen:
        seed=unseen.pop();part={seed};todo=[seed]
        while todo:
            for j in adj[todo.pop()] & unseen:unseen.remove(j);part.add(j);todo.append(j)
        out.append(sorted(part))
    return out

def distances(seed,adj,allowed=None):
    seen={seed:0};queue=[seed]
    for i in queue:
        for j in adj[i]:
            if j not in seen and (allowed is None or j in allowed):seen[j]=seen[i]+1;queue.append(j)
    return seen


def analyze(packet):
    from rdkit import Chem,rdBase
    from rdkit.Chem import rdDetermineBonds,rdMolDescriptors
    started=time.perf_counter();elements=packet['elements'];xyz=np.asarray(packet['xyz_a'],float);q=int(packet['charge']);mult=int(packet['multiplicity']);out=basic(elements,q,mult);out['rdkit_version']=rdBase.rdkitVersion;out['composition']={e:elements.count(e) for e in set(elements)}
    if not out['parity_valid']:out['graph_status']='failed';out['diagnostics'].append('Нечётность электронов несовместима с мультиплетностью.');return out
    if out['transition_metal']:out['graph_status']='ambiguous';out['diagnostics'].append('Координационная/спиновая модель металла требует проверки; связность не угадывалась.');return out
    supplied=packet.get('chemical_graph') or {};out['graph_source']=supplied.get('source','coordinate_perception')
    try:
        with rdBase.BlockLogs():
            if supplied:
                from .molecule_graph import to_rdkit
                mol=to_rdkit(supplied,elements,xyz);status='trusted'
            else:
                mol=Chem.MolFromXYZBlock(str(len(elements))+'\nFGLab advisor\n'+'\n'.join(e+' '+' '.join(map(str,p)) for e,p in zip(elements,xyz)))
                if mol is None:raise ValueError('XYZ не распознан')
                try:rdDetermineBonds.DetermineBonds(mol,charge=q,allowChargedFragments=mult==1,embedChiral=False,maxIterations=2000)
                except TypeError:raise ValueError('Эта версия RDKit не предоставляет ограниченный DetermineBonds; бесконечный поиск не запускается.')
                status='perceived'
            Chem.SanitizeMol(mol)
        if any(a.GetSymbol()!=e for a,e in zip(mol.GetAtoms(),elements)):raise ValueError('Порядок атомов изменён')
        formal=sum(a.GetFormalCharge() for a in mol.GetAtoms());out['formal_charge_sum']=formal
        if formal!=q:status='ambiguous';out['diagnostics'].append('Formal charges графа и полный заряд задания расходятся; граф не исправлялся.')
        implicit=sum(a.GetNumImplicitHs() for a in mol.GetAtoms());out['implicit_hydrogens']=implicit;out['hydrogen_completeness']='incomplete' if implicit else 'explicit_or_valence_complete'
        if implicit:status='ambiguous';out['diagnostics'].append('Таблица допускает отсутствующие H; программа не добавляет атомы к расчёту.')
        out['graph_status']=status
        atoms=list(mol.GetAtoms());bonds=list(mol.GetBonds());adj={i:set() for i in range(len(atoms))}
        for b in bonds:i,j=b.GetBeginAtomIdx(),b.GetEndAtomIdx();adj[i].add(j);adj[j].add(i)
        # Geometry diagnostics do not rewrite a trusted bond table or coordinates.
        radii=np.array([Chem.GetPeriodicTable().GetRcovalent(a.GetAtomicNum()) for a in atoms])
        geometry_flags=[]
        for b in bonds:
            i,j=b.GetBeginAtomIdx(),b.GetEndAtomIdx();r=float(np.linalg.norm(xyz[i]-xyz[j]));scale=float(radii[i]+radii[j])
            if scale and (r<.45*scale or r>2.2*scale):geometry_flags.append({'kind':'extreme_bond_length','atoms':[i,j],'distance_a':r})
        # Local spatial hash avoids a dense distance matrix and a cold SciPy import.
        from itertools import product
        cell=max(float(1.1*max(radii,default=0)),.1);bins={}
        for i,point in enumerate(xyz):
            key=tuple(np.floor(point/cell).astype(int))
            for shift in product((-1,0,1),repeat=3):
                neighbor=tuple(key[k]+shift[k] for k in range(3))
                for j in bins.get(neighbor,()):
                    if j in adj[i]:continue
                    r=float(np.linalg.norm(point-xyz[j]))
                    if r<.55*(radii[i]+radii[j]):geometry_flags.append({'kind':'atom_clash','atoms':[j,i],'distance_a':r})
            bins.setdefault(key,[]).append(i)
        out['geometry_flags']=geometry_flags
        fragments=components(range(len(atoms)),adj);out['fragments']=[{'atoms':part,'charge':sum(atoms[i].GetFormalCharge() for i in part)} for part in fragments];out['fragment_count']=len(fragments)
        out['formal_charge_abs_sum']=sum(abs(a.GetFormalCharge()) for a in atoms);out['zwitterion']=formal==0 and out['formal_charge_abs_sum']>0;out['radical_atoms']=[a.GetIdx() for a in atoms if a.GetNumRadicalElectrons()];out['graph_radical_electrons']=sum(a.GetNumRadicalElectrons() for a in atoms)
        matches={name:[list(ids) for ids in mol.GetSubstructMatches(Chem.MolFromSmarts(pattern),maxMatches=0)] for name,pattern in MOTIFS.items()}
        matches['nitroxide']=[p for p in matches['nitroxide'] if any(atoms[i].GetNumRadicalElectrons() for i in p)]
        out['motifs']={k:v for k,v in matches.items() if v};out['groups']=list(out['motifs']);out['rotatable_bonds']=int(rdMolDescriptors.CalcNumRotatableBonds(mol,rdMolDescriptors.NumRotatableBondsOptions.Strict));out['amide_cistrans_sites']=matches['amide'];out['fraction_csp3']=float(rdMolDescriptors.CalcFractionCSP3(mol));out['tpsa_a2']=float(rdMolDescriptors.CalcTPSA(mol));out['stereocentres']=Chem.FindMolChiralCenters(mol,includeUnassigned=True,useLegacyImplementation=False);out['isotopes']=[{'atom':a.GetIdx(),'isotope':a.GetIsotope()} for a in atoms if a.GetIsotope()]
        rings=[list(r) for r in mol.GetRingInfo().AtomRings()];out['ring_count']=len(rings);out['spiro_all_ring_pairs']=[[i,j] for i,r in enumerate(rings) for j in range(i) if len(set(r)&set(rings[j]))==1];aromatic=[r for r in rings if all(atoms[i].GetIsAromatic() for i in r)];out['aromatic_rings']=len(aromatic);out['macrocycle']=any(len(r)>=9 for r in rings)
        ra={i:set() for i in range(len(aromatic))};spiro=[]
        for i in ra:
            for j in range(i):
                common=set(aromatic[i])&set(aromatic[j])
                if len(common)>=2:ra[i].add(j);ra[j].add(i)
                elif len(common)==1:spiro.append([i,j])
        fused=components(ra,ra);out['largest_fused_aromatic_rings']=max(map(len,fused),default=0);out['spiro_ring_pairs']=spiro
        pi_adj={i:set() for i in adj};pi_nodes=set()
        for b in bonds:
            if b.GetIsAromatic() or b.GetIsConjugated() or b.GetBondTypeAsDouble()>1:
                i,j=b.GetBeginAtomIdx(),b.GetEndAtomIdx();pi_nodes.update((i,j));pi_adj[i].add(j);pi_adj[j].add(i)
        pi_parts=components(pi_nodes,pi_adj);out['conjugated_bonds']=sum(b.GetIsConjugated() for b in bonds);out['pi_components']=[{'atoms':p,'size':len(p),'heteroatoms':sum(elements[i] not in ('C','H') for i in p)} for p in pi_parts];largest=max(pi_parts,key=len,default=[]);out['largest_pi_atoms']=len(largest)
        # Exact diameters for small pi components; bounded two-sweep lower bound for large graphs.
        diameter=0
        for p in pi_parts:
            allowed=set(p);seeds=p if len(p)<=192 else [p[0],max(distances(p[0],pi_adj,allowed),key=distances(p[0],pi_adj,allowed).get)]
            diameter=max(diameter,max((max(distances(i,pi_adj,allowed).values()) for i in seeds),default=0))
        out['pi_diameter']=diameter;out['pi_diameter_exact']=all(len(p)<=192 for p in pi_parts)
        donors=sorted({i for name in DONORS for match in matches[name] for i in match if elements[i] not in ('H','C') or atoms[i].GetIsAromatic()});acceptors=sorted({i for name in ACCEPTORS for match in matches[name] for i in match});pairs=[]
        for d in donors:
            pd=distances(d,pi_adj);gd=distances(d,adj)
            for a in acceptors:
                if a==d or a in gd and gd[a]<3:continue
                distance=float(np.linalg.norm(xyz[d]-xyz[a]));pairs.append({'donor_atom':d,'acceptor_atom':a,'pi_path_bonds':pd.get(a),'graph_distance':gd.get(a),'distance_a':distance,'sp3_breaks':None if a not in gd else sum(atoms[i].GetHybridization()==Chem.HybridizationType.SP3 for i in Chem.GetShortestPath(mol,d,a))})
        # Retain continuous geometry; threshold is a screening policy, never a CT diagnosis.
        through=any(p['pi_path_bonds'] is not None for p in pairs);space=any(p['pi_path_bonds'] is None and 1.8<p['distance_a']<5. for p in pairs)
        out['donor_acceptor_pairs']=pairs;out['ct_status']='through_bond_CT_candidate' if through else 'through_space_CT_candidate' if space else 'large_pi_delocalization' if len(largest)>=18 else 'no_structural_CT_evidence';out['ct_risk']=through or space
        out['planarity_rms_a']=None
        if len(largest)>=3:
            centered=xyz[largest]-xyz[largest].mean(0);normal=np.linalg.svd(centered,full_matrices=False)[2][-1];out['planarity_rms_a']=float(np.sqrt(np.mean((centered@normal)**2)))
        out['amino_pyramidalization_a']=[{'atom':i,'height_a':float(abs(np.dot(xyz[i]-xyz[list(adj[i])].mean(0),np.linalg.svd(xyz[list(adj[i])]-xyz[list(adj[i])].mean(0),full_matrices=False)[2][-1])))} for i in range(len(atoms)) if elements[i]=='N' and len(adj[i])==3]
        torsions=[]
        from rdkit.Chem import rdMolTransforms
        for b in bonds:
            i,j=b.GetBeginAtomIdx(),b.GetEndAtomIdx()
            if b.GetBondTypeAsDouble()==1 and not b.IsInRing() and len(adj[i])>1 and len(adj[j])>1 and elements[i]!='H' and elements[j]!='H':
                a=next(iter(sorted(adj[i]-{j})));d=next(iter(sorted(adj[j]-{i})));torsions.append({'atoms':[a,i,j,d],'degrees':float(rdMolTransforms.GetDihedralDeg(mol.GetConformer(),a,i,j,d)),'conjugated_hinge':bool(b.GetIsConjugated())})
        out['torsions']=torsions;out['redox_site_candidates']=sorted({i for match in matches['amine']+matches['quinone']+matches['nitroxide'] for i in match});out['element_local_environments']=[{'atom':i,'element':elements[i],'neighbors':sorted(elements[j] for j in adj[i])} for i in out['radical_atoms']]
        hb=[];hba_query=Chem.MolFromSmarts('[$([O,S;v2;+0]),$([O,S;-1]),$([nH0;X2;+0]),$([N;X3;+0;!$(N-C=O);!$(N-S(=O)=O)]),$([N;X1;v3])]');hba={ids[0] for ids in mol.GetSubstructMatches(hba_query,maxMatches=0)}
        for h in range(len(atoms)):
            if elements[h]!='H' or len(adj[h])!=1:continue
            donor=next(iter(adj[h]))
            if elements[donor] not in ('N','O','S'):continue
            for a in range(len(atoms)):
                if a==donor or a in adj[donor] or a not in hba:continue
                r=float(np.linalg.norm(xyz[a]-xyz[h]))
                if r<2.6:hb.append({'donor':donor,'hydrogen':h,'acceptor':a,'h_acceptor_a':r})
        out['hbond_acceptor_atoms']=sorted(hba);out['hbond_candidates']=hb;out['proton_transfer_candidates']=hb;out['topology_key']=hashlib.sha256(Chem.MolToSmiles(mol,isomericSmiles=True).encode()).hexdigest();out['atom_mapping']=list(range(len(atoms)))
    except (ValueError,RuntimeError,ImportError,AttributeError) as error:
        out['graph_status']='ambiguous' if supplied else 'failed';out['diagnostics'].append(str(error));out['groups']=None;out['ct_risk']=None;out['ct_status']='unknown'
    out['elapsed_ms']=(time.perf_counter()-started)*1000;return out
