"""Complete spin/orbital inventory from native GBW JSON, independent of print windows."""
import math,hashlib
import numpy as np
from .models import InputError

def inventory(path,result=None):
    from .orca_local_fields import first,items
    kind=str(first(path,'Molecule.HFTyp','')).upper();restricted=kind in ('RHF','RKS','ROHF','ROKS')
    if not restricted and kind not in ('UHF','UKS'):raise InputError('Неподдержанный HFTyp JSON: '+kind+'. Требуются пространственные RHF/ROHF/UHF MO.')
    rows=[];fingerprints=[];width=None
    for mo in items(path,'Molecule.MolecularOrbitals.MOs.item'):
        e=float(mo['OrbitalEnergy']);q=float(mo['Occupancy']);c=mo.get('MOCoefficients',[])
        if width is None:width=len(c)
        if not width or len(c)!=width or not math.isfinite(e) or not math.isfinite(q) or q<0 or q>(2 if restricted else 1)+1e-6:raise InputError('Некорректные размеры / энергии / заселённости MO JSON.')
        tag=next((mo[k] for k in ('Spin','SpinOperator','Operator') if k in mo),None)
        if tag is not None:
            tag={'0':'alpha','0.0':'alpha','1':'beta','1.0':'beta','alpha':'alpha','beta':'beta','up':'alpha','down':'beta','a':'alpha','b':'beta'}.get(str(tag).lower())
            if tag is None:raise InputError('Неизвестная метка spin/operator JSON.')
        try:column=np.asarray(c,float)
        except (ValueError,TypeError) as e:raise InputError('Неподдержанный тип коэффициентов MO JSON.') from e
        if column.ndim!=1 or not np.isfinite(column).all():raise InputError('Требуются вещественные пространственные коэффициенты MO.')
        if restricted:
            rounded=np.round(column,12);nz=np.flatnonzero(rounded)
            if len(nz) and rounded[nz[0]]<0:rounded=-rounded
            rounded[rounded==0]=0.;fingerprints.append(hashlib.sha256(rounded.tobytes()).digest())
        rows.append((e,q,tag))
    if not rows:raise InputError('JSON не содержит MO.')
    effective=[r[1] for r in rows]
    if restricted:
        if len(rows)>width:
            n=len(rows)//2
            if len(rows)%2 or n>width or fingerprints[:n]!=fingerprints[n:] or any(abs(rows[i][0]-rows[i+n][0])>3e-6 for i in range(n)):raise InputError('Несогласованные повторные пространственные операторы RHF/ROHF JSON.')
            # Identical spatial vectors may be exported twice. A pair of spin
            # occupations is summed; duplicated spatial occupations are kept once.
            for i in range(n):
                a,b=rows[i][1],rows[i+n][1]
                if max(a,b)<=1+1e-8:effective[i]=a+b
                elif abs(a-b)<1e-8:effective[i]=a
                else:raise InputError('Несогласованные повторные occupations RHF JSON.')
            entries=[('alpha',i) for i in range(n)]+[(None,i) for i in range(n)]
        else:entries=[('alpha',i) for i in range(len(rows))]
    elif any(r[2] is not None for r in rows):
        counts={'alpha':0,'beta':0};entries=[]
        for e,q,spin in rows:
            if spin is None:raise InputError('Частично размеченные spin-MO JSON.')
            entries.append((spin,counts[spin]));counts[spin]+=1
        if not all(0<n<=width for n in counts.values()):raise InputError('Неполные spin-блоки JSON.')
    else:
        if len(rows)%2 or not 0<len(rows)//2<=width:raise InputError('Невозможно разделить UHF JSON на два пространственных spin-блока.')
        n=len(rows)//2;entries=[('alpha' if i<n else 'beta',i%n) for i in range(len(rows))]
    channels={'alpha':{'energies_hartree':[],'occupancies':[]},'beta':{'energies_hartree':[],'occupancies':[]}}
    for ordinal,((e,q,tag),(spin,i)) in enumerate(zip(rows,entries)):
        if spin is None:continue
        q=effective[ordinal]
        if restricted:
            for channel,occ in [('alpha',min(q,1)),('beta',max(q-1,0))]:channels[channel]['energies_hartree'].append(e);channels[channel]['occupancies'].append(occ)
        else:channels[spin]['energies_hartree'].append(e);channels[spin]['occupancies'].append(q)
    for channel in channels.values():channel['occupied']=sum(q>1e-8 for q in channel['occupancies'])
    if result:
        for key in ('Charge','Multiplicity'):
            value=first(path,'Molecule.'+key)
            if value is not None and int(value)!=int(result.get(key.lower(),value)):raise InputError('Состояние JSON не соответствует сохранённому ORCA результату.')
        # Native output may print an orbital window. Match explicit indices or
        # the printed ordered subsequence; never use its row count as MO count.
        for spin in ('alpha','beta'):
            old=result.get('orbitals',{}).get(spin,{});expected=old.get('energies_hartree',[]);actual=channels[spin]['energies_hartree'];indices=old.get('indices_0based')
            if not expected:continue
            if indices is not None:
                valid=len(indices)==len(expected) and all(0<=i<len(actual) and abs(actual[i]-e)<3e-6 for i,e in zip(indices,expected))
            else:
                cursor=0;valid=True
                for e in expected:
                    match=next((i for i in range(cursor,len(actual)) if abs(actual[i]-e)<3e-6),None)
                    if match is None:valid=False;break
                    cursor=match+1
            if not valid:raise InputError('Энергии / spin JSON не соответствуют сохранённому выводу ORCA; используйте согласованный GBW.')
    open_shell=not restricted or any(abs(a-b)>1e-8 for a,b in zip(channels['alpha']['occupancies'],channels['beta']['occupancies']))
    return {'entries':entries,'rows':rows,'effective_occupancies':effective,'restricted':restricted,'orbitals':{'restricted':restricted,'open_shell':open_shell,**channels},'ao_count':width,'hf_type':kind}
