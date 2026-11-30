"""Versioned factual JANAF data, 298.15 K / 1 bar, per mole of gaseous atoms.

H increment is H(298.15)-H(0), including the tabulated electronic fine
structure. SOC corrects a nonrelativistic ground-term centroid to its lowest
J level: -sum((2J+1)*E_J)/sum(2J+1). NIST level energies are in cm^-1.
No network access is needed at calculation time.
"""
from dataclasses import dataclass,asdict

TEMPERATURE_K=298.15
PRESSURE_PA=100000.
CM_TO_KJMOL=.0119626565638697
DATASET='NIST-JANAF, Fourth Edition (1998), SRD 13; NIST Atomic Spectra Handbook'

@dataclass(frozen=True)
class AtomReference:
    multiplicity:int
    formation_h_kjmol:float
    formation_g_kjmol:float
    entropy_jmolk:float
    h_increment_kjmol:float
    table:str
    standard_state:str
    levels:tuple=()
    spectrum:str=''
    @property
    def soc_kjmol(self):
        return -sum(g*e for g,e in self.levels)/sum(g for g,e in self.levels)*CM_TO_KJMOL if self.levels else 0.
    @property
    def element_entropy_jmolk(self):
        # Consistent with JANAF's own formation reference; rounding ~0.004 J/K.
        return self.entropy_jmolk-(self.formation_h_kjmol-self.formation_g_kjmol)*1000/TEMPERATURE_K
    def to_dict(self):
        d=asdict(self);d.update(soc_kjmol=self.soc_kjmol,element_entropy_jmolk=self.element_entropy_jmolk,
            source='https://janaf.nist.gov/tables/'+self.table+'.html',
            spectrum_source='https://physics.nist.gov/PhysRefData/Handbook/Tables/'+self.spectrum+'table5.htm' if self.spectrum else None)
        return d

ATOMS={
 'H':AtomReference(2,217.999,203.278,114.716,6.197,'H-001','1/2 H2(g)'),
 'B':AtomReference(2,560.,515.993,153.435,6.316,'B-005','B(cr, beta-rhombohedral)',((2,0.),(4,15.287)),'boron'),
 'C':AtomReference(3,716.670,671.244,158.100,6.536,'C-003','C(graphite)',((1,0.),(3,16.41671),(5,43.41350)),'carbon'),
 'N':AtomReference(4,472.683,455.540,153.300,6.197,'N-002','1/2 N2(g)'),
 'O':AtomReference(3,249.173,231.736,161.058,6.725,'O-001','1/2 O2(g)',((5,0.),(3,158.265),(1,226.977)),'oxygen'),
 'F':AtomReference(2,79.390,62.289,158.750,6.518,'F-001','1/2 F2(g)',((4,0.),(2,404.141)),'fluorine'),
 'Si':AtomReference(3,450.,405.528,167.980,7.550,'Si-005','Si(cr)',((1,0.),(3,77.112),(5,223.157)),'silicon'),
 'P':AtomReference(4,316.390,279.980,163.198,6.197,'P-008','1/4 P4(cr, white; JANAF reference)'),
 'S':AtomReference(3,276.980,236.500,167.828,6.657,'S-006','1/8 S8(cr, alpha)',((5,0.),(3,396.055),(1,573.640)),'sulfur'),
 'Cl':AtomReference(2,121.302,105.306,165.189,6.272,'Cl-001','1/2 Cl2(g)',((4,0.),(2,882.35)),'chlorine'),
 'Br':AtomReference(2,111.860,82.369,175.017,6.197,'Br-001','1/2 Br2(l)',((4,0.),(2,3685.24)),'bromine'),
 'I':AtomReference(2,106.762,70.174,180.786,6.197,'I-001','1/2 I2(cr)',((4,0.),(2,7603.15)),'iodine'),
}
