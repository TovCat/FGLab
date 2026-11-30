"""Curated native ORCA 6.1 HF/DFT and orbital basis suggestions.

This is a search aid, not a claim that every method supports every response.
Sources: ORCA 6.1 DFT tables, composite methods and Basis Sets chapter.
"""
from difflib import SequenceMatcher
METHODS=('B3LYP/G','PBE0','B3LYP','PBE','BP86','TPSS','TPSSh','CAM-B3LYP','wB97X-D3BJ','R2SCAN-3C',
 'B3LYP-D3BJ','B3LYP/G-D3BJ','PBE0-D3BJ','PBE-D3BJ','R2SCAN','R2SCAN-D4','BLYP','LDA','revPBE',
 'M06L','M06','M062X','M06-2X','wB97X','wB97','wB97X-D3','wB97X-V','wB97M-V','B97M-V','B97M-D4',
 'SCANFUNC','RSCAN','revTPSS','B1LYP','B3PW91','O3LYP','X3LYP','BHANDHLYP','HF')
BASES=('def2-TZVP','def2-SVP','def2-TZVPP','def2-SVPD','def2-TZVPD','def2-QZVP','cc-pVDZ','cc-pVTZ','aug-cc-pVDZ','6-31G(d)',
 'def2-SV(P)','def2-TZVPPD','def2-QZVPP','def2-QZVPPD','ma-def2-SVP','ma-def2-TZVP','ma-def2-TZVPP',
 'ma-def2-QZVPP','cc-pVQZ','cc-pV5Z','aug-cc-pVTZ','aug-cc-pVQZ','STO-3G','3-21G','6-31G','6-31G*',
 '6-31G**','6-31+G*','6-31++G**','6-311G**','6-311++G**','pcseg-0','pcseg-1','pcseg-2','pcseg-3','aug-pcseg-1','aug-pcseg-2','pcSseg-0','pcSseg-1','pcSseg-2','pcSseg-3','pcJ-0','pcJ-1','pcJ-2','pcJ-3','EPR-II','EPR-III')

def normalized(value):return ''.join(c for c in str(value).lower().replace('ω','w').replace('²','2') if c.isalnum() or c in '+*')
def suggestions(query,choices,limit=10):
    query=normalized(query)
    if not query:return list(choices[:limit])
    def score(item):
        word=normalized(item);return (word==query,word.startswith(query),query in word,SequenceMatcher(None,query,word).ratio())
    return sorted(choices,key=score,reverse=True)[:limit]
