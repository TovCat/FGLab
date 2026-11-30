"""Area-weighted fingerprints with exact contact identities and data bounds."""
import numpy as np
from .models import InputError


def contact_codes(inner,outer,elements,external_elements):
    inside=np.asarray(elements,dtype='U3')[np.asarray(inner,int)]
    outside=np.asarray(external_elements,dtype='U3')[np.asarray(outer,int)]
    pairs=np.column_stack([inside,outside])
    types,codes=np.unique(pairs,axis=0,return_inverse=True)
    return [a+'···'+b for a,b in types],codes.astype(np.int32)


def tight_range(values):
    low,high=float(np.min(values)),float(np.max(values))
    if low==high:
        epsilon=max(abs(low)*1e-6,1e-6)
        return max(0.,low-epsilon),high+epsilon
    return low,high


class FingerprintData:
    def __init__(self,di,de,area,codes,types,bins=150):
        self.di=np.asarray(di,float);self.de=np.asarray(de,float);self.area=np.asarray(area,float)
        self.codes=np.asarray(codes,int);self.types=list(types)
        n=len(self.di)
        if not n or any(a.shape!=(n,) for a in (self.de,self.area,self.codes)) or not all(np.isfinite(a).all() for a in (self.di,self.de,self.area)):
            raise InputError('Повреждены точки fingerprint.')
        if np.any(self.di<0) or np.any(self.de<0) or np.any(self.area<0) or self.area.sum()<=0 or self.codes.min()<0 or self.codes.max()>=len(types):
            raise InputError('Повреждены расстояния, площади или типы контактов fingerprint.')
        self.limits=(tight_range(self.di),tight_range(self.de))
        self.hist,self.x_edges,self.y_edges=np.histogram2d(self.di,self.de,bins=bins,range=self.limits,weights=self.area)
        self.percent={name:100*float(self.area[self.codes==i].sum()/self.area.sum()) for i,name in enumerate(self.types)}
        self._selected={}

    def types_for(self,mode='forward'):
        if mode=='forward':return self.types
        if mode=='reverse':return sorted('···'.join(reversed(n.split('···'))) for n in self.types)
        if mode=='combined':return sorted({'···'.join(sorted(n.split('···'))) for n in self.types})
        raise ValueError('Неизвестный режим контактов.')

    def mask(self,contact,mode='forward'):
        if contact is None:return np.ones(len(self.di),bool)
        if contact not in self.types_for(mode):raise ValueError('Неизвестный тип контакта: '+str(contact))
        a,b=contact.split('···')
        names=[contact] if mode=='forward' else [b+'···'+a] if mode=='reverse' else [contact,b+'···'+a]
        ids=[self.types.index(n) for n in set(names) if n in self.types]
        return np.isin(self.codes,ids)

    def percentages(self,mode='forward'):
        return {name:100*float(self.area[self.mask(name,mode)].sum()/self.area.sum()) for name in self.types_for(mode)}

    def selected_histogram(self,contact,mode='forward'):
        if contact is None:return self.hist
        key=(mode,contact)
        if key not in self._selected:
            mask=self.mask(contact,mode)
            self._selected[key]=np.histogram2d(self.di[mask],self.de[mask],bins=(self.x_edges,self.y_edges),weights=self.area[mask])[0]
        return self._selected[key]

    @classmethod
    def from_arrays(cls,arrays,summary):
        if 'contact_code' in arrays and 'contact_types' in arrays:
            codes=arrays['contact_code'];types=arrays['contact_types'].tolist()
        else:types,codes=contact_codes(arrays['inner_atom'],arrays['outer_atom'],summary['elements'],summary['external_elements'])
        # Rebuild from raw samples, including legacy samples outside the old 0–4 range.
        return cls(arrays['d_i'],arrays['d_e'],arrays['area_a2'],codes,types)
