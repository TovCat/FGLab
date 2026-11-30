"""Explicit spin-resolved SOMO labels from ORCA orbital occupations."""
from .models import HARTREE_V


def somo_orbitals(orbitals):
    """Occupation-index convention; unrestricted alpha/beta MOs stay distinct."""
    # Incomplete orbital metadata never implies a radical.
    if 'alpha' not in orbitals or 'beta' not in orbitals:return []
    a,b=(int(orbitals.get(spin,{}).get('occupied',0)) for spin in ('alpha','beta'))
    if a==b:return []
    spin='alpha' if a>b else 'beta';energies=orbitals.get(spin,{}).get('energies_hartree',[])
    return [{'spin':spin,'index':i+1,'energy_hartree':float(energies[i]),'energy_ev':float(energies[i])*HARTREE_V} for i in range(min(a,b),max(a,b)) if i<len(energies)]
