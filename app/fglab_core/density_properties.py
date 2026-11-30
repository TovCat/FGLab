"""SCF/KS real-space descriptors. Coordinates Å; derivatives and fields a.u."""
import numpy as np
from .models import InputError

FIELDS={
 'density':('Электронная плотность ρ','e/bohr³',.002),
 'promolecule':('Промолекулярная плотность · Thakkar','e/bohr³',.002),
 'deformation':('Деформационная плотность Δρ · Thakkar','e/bohr³',.005),
 'spin':('Спиновая плотность','e/bohr³',.002),
 'orbital':('Молекулярная орбиталь','bohr⁻³ᐟ²',.03),
 'esp':('Электростатический потенциал','Eh/e',.05),
 'laplacian':('Лапласиан ∇²ρ','e/bohr⁵',.1),
 'lagrangian':('Лагранжиан L = −¼∇²ρ','Eh/bohr³',.025),
 'kinetic_g':('Кинетическая плотность G','Eh/bohr³',.02),
 'kinetic_k':('Кинетическая плотность K','Eh/bohr³',.02),
 'gradient_norm':('Модуль градиента |∇ρ|','e/bohr⁴',.05),
 'weizsacker':('Кинетическая плотность Вейцзеккера','Eh/bohr³',.02),
 'pauli':('Кинетическая плотность Паули G−τW','Eh/bohr³',.02),
 'iri':('Interaction Region Indicator · IRI','a.u.',1.),
 'dori':('Density Overlap Regions Indicator · DORI','1',.9),
 'elf':('Electron Localization Function · ELF','1',.8),
 'lol':('Localized Orbital Locator · LOL','1',.5),
 'rdg':('Reduced density gradient · RDG','1',.5),
 'signed':('sign(λ₂)ρ','e/bohr³',.02),
 'alie':('Average local ionization energy · ALIE','Eh',.4),
 'fukui_plus':('Fukui f⁺ · нуклеофильная атака','e/bohr³',.005),
 'fukui_minus':('Fukui f⁻ · электрофильная атака','e/bohr³',.005),
 'fukui_zero':('Fukui f⁰ · радикальная атака','e/bohr³',.005),
 'fukui_dual':('Двойственный дескриптор Δf','e/bohr³',.005)}


def descriptors(wave,points,*,floor=1e-10,elf_regularizer=1e-5,iri_exponent=1.1):
    from .orca_derivatives import orbitals
    mo,g,h=orbitals(wave,points);q=wave.occ
    # Restricted spatial MOs may include singly occupied ROHF/ROKS orbitals.
    qa=np.minimum(q,1) if wave.restricted else q*(wave.spins>0);qb=q-qa
    density=mo**2@q;gradient=2*np.einsum('pm,pmi,m->pi',mo,g,q)
    hessian=2*(np.einsum('pmi,pmj,m->pij',g,g,q)+np.einsum('pm,pmij,m->pij',mo,h,q))
    lap=np.trace(hessian,axis1=1,axis2=2);kg=.5*np.einsum('pmi,pmi,m->p',g,g,q);kk=-.5*np.einsum('pm,pmii,m->p',mo,h,q)
    ra=mo**2@qa;rb=mo**2@qb;ga=2*np.einsum('pm,pmi,m->pi',mo,g,qa);gb=gradient-ga
    def weiz(r,grad):return np.divide(np.einsum('pi,pi->p',grad,grad),8*r,out=np.zeros_like(r),where=r>floor*.01)
    d=np.maximum(kg-weiz(ra,ga)-weiz(rb,gb),0)+elf_regularizer
    d0=.3*(6*np.pi**2)**(2/3)*(ra**(5/3)+rb**(5/3));valid=density>floor
    ratio=np.divide(d,d0,out=np.full_like(d,np.inf),where=d0>0)
    with np.errstate(over='ignore'):elf=1/(1+ratio**2)
    lol=np.divide(d0,d0+kg,out=np.zeros_like(d0),where=d0+kg>0)
    from .nci_fields import rdg
    s,signed,_=rdg(density,gradient,hessian)
    alie=np.divide(mo**2@(q*np.abs(wave.energies)),density,out=np.zeros_like(density),where=valid)
    g2=np.einsum('pi,pi->p',gradient,gradient);hg=np.einsum('pij,pj->pi',hessian,gradient);u=density[:,None]*hg-g2[:,None]*gradient
    numerator=4*np.einsum('pi,pi->p',u,u);denominator=numerator+g2**3
    dori=np.divide(numerator,denominator,out=np.ones_like(density),where=denominator>1e-290)
    dori[(g2==0)&(np.linalg.norm(hessian,axis=(1,2))==0)]=0
    iri=np.divide(np.sqrt(g2),np.maximum(density,floor)**iri_exponent)
    tw=weiz(density,gradient)
    return {'density':density,'spin':ra-rb,'gradient':gradient,'hessian':hessian,'gradient_norm':np.sqrt(g2),'weizsacker':tw,'pauli':np.maximum(kg-tw,0),'iri':iri,'dori':dori,'laplacian':lap,'lagrangian':-.25*lap,'kinetic_g':kg,'kinetic_k':kk,'elf':elf,'lol':lol,'rdg':s,'signed':signed,'alie':alie,'valid':valid}


class Evaluator:
    def __init__(self,source,fields,settings,log=print):
        from pathlib import Path
        import json,gemmi
        from .orca_local_fields import Wavefunction
        source=Path(source);self.result=json.loads((source/'wavefunction.json').read_text(encoding='utf-8-sig'))['result'];self.settings=settings;self.fields=set(fields);self.wave=Wavefunction(source/'orca_state/job.json',self.result,density=True);self.extra=None;self.potential=None
        if not np.isfinite(self.wave.energies).all():raise InputError('Неизвестные энергии МО: ALIE недоступна.')
        if 'orbital' in fields:self.extra=Wavefunction(source/'orca_state/job.json',self.result,spin=settings.get('spin','alpha'),index=int(settings.get('orbital_index',1)),density=False)
        if 'esp' in fields:
            from .local_esp import ElectrostaticPotential
            self.potential=ElectrostaticPotential(self.wave,self.result,log)
        fractional=self.wave.restricted and np.any(abs(self.wave.occ-np.rint(self.wave.occ))>1e-6)
        if fractional and self.fields & {'elf','lol','spin'}:raise InputError('Для спиновых дескрипторов нужны однозначные α/β-заселённости; дробные restricted occupations не интерпретируются автоматически.')
        self.warnings=[];expected=sum(gemmi.Element(e).atomic_number for e in self.result['elements'])-int(self.result.get('charge',0))
        self.has_ecp=abs(expected-self.wave.occ.sum())>1e-5
        self.atomic_references={}
        if self.fields & {'promolecule','deformation'}:
            from .atomic_reference import reference
            if self.has_ecp and 'deformation' in self.fields:raise InputError('Нельзя вычитать полную промолекулярную плотность из валентной ECP-плотности. Нужна all-electron волновая функция.')
            self.atomic_references={e:(r,np.log(rho)) for e in set(self.result['elements']) for r,rho in [reference(e)]}
        if self.has_ecp:self.warnings.append('Плотность не содержит всех core-электронов (ECP): ядерная QTAIM-топология недоступна; поля относятся к явно представленным электронам.')
        if np.any(self.wave.energies>0):self.warnings.append('Есть занятые МО с положительной энергией: ALIE не подтверждает электронную связанность системы.')
        self.block=max(1,self.wave.block_size(settings.get('memory_gb',1))//8)
        if self.potential:self.block=min(self.block,128)
        self.fukui=None
        if any(k.startswith('fukui_') for k in fields):
            from .fukui import FukuiEvaluator
            self.fukui=FukuiEvaluator(source,settings,log,base_wave=self.wave,base_result=self.result);self.block=min(self.block,self.fukui.block);self.warnings.extend(self.fukui.warnings)
    def evaluate(self,points):
        floor=float(self.settings.get('rho_floor',1e-10))
        if self.fields & {'laplacian','lagrangian','kinetic_g','kinetic_k','elf','lol','rdg','signed','gradient_norm','weizsacker','pauli','iri','dori'} or self.settings.get('sample_gradient'):
            out=descriptors(self.wave,points,floor=floor,elf_regularizer=float(self.settings.get('elf_regularizer',1e-5)),iri_exponent=float(self.settings.get('iri_exponent',1.1)))
        else:
            mo=self.wave.values(points);squared=mo**2;rho=squared@self.wave.occ;spin=squared@(2*np.minimum(self.wave.occ,1)-self.wave.occ if self.wave.restricted else self.wave.occ*self.wave.spins)
            out={'density':rho,'spin':spin,'valid':rho>floor,'alie':np.divide(squared@(self.wave.occ*np.abs(self.wave.energies)),rho,out=np.zeros_like(rho),where=rho>floor)}
        if self.extra:out['orbital']=self.extra.values(points)[:,0]
        if self.fukui:out.update(self.fukui.evaluate(points))
        if self.atomic_references:
            from .models import BOHR
            promol=np.zeros(len(points))
            for element,center in zip(self.result['elements'],self.result['geometry_a']):
                radius=np.linalg.norm(np.asarray(points)-center,axis=1)/BOHR;r,logrho=self.atomic_references[element];promol+=np.exp(np.interp(radius,r,logrho,right=-np.inf))
            out.update(promolecule=promol,deformation=out['density']-promol)
        if self.potential:
            out['esp']=self.potential.values(points)
            for center in self.wave.xyz:out['esp'][np.linalg.norm(np.asarray(points)-center,axis=1)<1e-8]=np.nan
        return out
