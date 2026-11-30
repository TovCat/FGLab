-- OCC supplies the complete SCF implementation and Gaussian wavefunction.
local cfg=dofile(arg[1])
occ.set_num_threads(cfg.threads)
occ.set_data_directory("engine_data")
occ.set_log_level("info")
local mol=occ.molecule_from_xyz_string(cfg.xyz)
assert(#mol:atoms()==cfg.natoms,"OCC XYZ reader lost atoms")
local basis=occ.AOBasis.load(mol:atoms(),cfg.basis)
local proc
if cfg.method=="hf" then proc=occ.HartreeFock(basis)
else proc=occ.DFT(cfg.method,basis) end
local kind=occ.SpinorbitalKind.Restricted
if cfg.multiplicity>1 then kind=occ.SpinorbitalKind.Unrestricted end
local scf=proc:scf(kind)
scf:set_charge_multiplicity(cfg.charge,cfg.multiplicity)
scf.convergence_settings.energy_threshold=1e-9
scf.convergence_settings.commutator_threshold=1e-7
local energy=scf:run()
assert(energy==energy and math.abs(energy)<1e12,"nonfinite SCF energy")
local wfn=scf:wavefunction()
wfn:save(cfg.output)
print(string.format("SL_SCF %.15g",energy))
-- The parent also checks the persisted converged flag; run() alone does not
-- raise on OCC's iteration limit. An unconverged wavefunction is never used.
