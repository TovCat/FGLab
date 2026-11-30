-- Long-lived native worker: one SCF wavefunction per independent molecule.
local cfg=dofile(arg[1])
occ.set_num_threads(cfg.threads)
occ.set_data_directory("engine_data")
occ.set_log_level("error")
local bohr=1.8897261254578281
local model
if cfg.model=="Custom" then model=occ.CEParameterizedModel()
else model=occ.ce_model_from_string(cfg.model) end
local pair=occ.CEModelInteraction(model)
local monomers={}
for _,path in ipairs(cfg.wavefunctions) do monomers[#monomers+1]=occ.Wavefunction.load(path) end
local surface={}
for _,instance in ipairs(cfg.instances) do
  local w=monomers[instance.species+1]:copy()
  local p=instance.center_a
  w:transform(instance.rotation_columns,{p[1]*bohr,p[2]*bohr,p[3]*bohr})
  surface[#surface+1]=w
end
local guest0=monomers[#monomers]:copy()
guest0:rotate(cfg.rotation)
guest0:translate({0,0,cfg.z_a*bohr})
local function shifted(w,i,j)
  local copy=w:copy()
  copy:translate({(i*cfg.lattice[1][1]+j*cfg.lattice[2][1])*bohr,
                 (i*cfg.lattice[1][2]+j*cfg.lattice[2][2])*bohr,0})
  return copy
end
local function check_contact(a,b)
  local atoms_a,atoms_b=a.atoms,b.atoms
  for _,x in ipairs(atoms_a) do for _,y in ipairs(atoms_b) do
    local dx,dy,dz=x.x-y.x,x.y-y.y,x.z-y.z
    if dx*dx+dy*dy+dz*dz<(0.35*bohr)^2 then error("Atomic contact below 0.35 angstrom") end
  end end
end
local component_names={"electrostatic","polarization","dispersion","exchange_repulsion"}
local enabled=cfg.enabled or {true,true,true,true}
local function finite(v)
  return type(v)=="number" and v==v and v~=math.huge and v~=-math.huge
end
local function tail_text(v)
  return v==nil and "NA" or string.format("%.12g",v)
end
local function evaluate(id,x,y)
  local guest=guest0:copy();guest:translate({x*bohr,y*bohr,0})
  local sum={0,0,0,0};local total=0;local npairs=0
  local history={};local previous=nil;local previous_tail=nil
  local tail=nil;local shell=0;local converged=not cfg.periodic
  local bounds=cfg.cell_bounds or {{0,cfg.repeats_1-1},{0,cfg.repeats_2-1}}
  local expected=#surface*(bounds[1][2]-bounds[1][1]+1)*(bounds[2][2]-bounds[2][1]+1)
  local function add_cell(i,j)
    for _,base in ipairs(surface) do
      local a=guest:copy();local b=shifted(base,i,j)
      check_contact(a,b)
      local e=pair:compute(a,b)
      local values={e.coulomb_kjmol,e.polarization_kjmol,e.dispersion_kjmol,e.exchange_repulsion_kjmol}
      for k=1,4 do
        assert(finite(values[k]) and math.abs(values[k])<1e15,
          "Invalid "..component_names[k].." energy at pair "..(npairs+1))
        if enabled[k] then sum[k]=sum[k]+values[k] end
        assert(finite(sum[k]),"Nonfinite accumulated "..component_names[k].." energy")
      end
      assert(finite(e.total_kjmol),"Nonfinite total energy at pair "..(npairs+1))
      local selected=0
      for k=1,4 do if enabled[k] then selected=selected+values[k]*cfg.scales[k] end end
      total=total+selected;npairs=npairs+1
      assert(finite(total),"Nonfinite accumulated total energy")
      if npairs%32==0 then
        print(string.format((cfg.periodic and "SL_PROGRESS" or "SL_FIXED_PROGRESS").." %s %d %d %d",id,shell,npairs,expected));io.stdout:flush()
      end
      -- Eigen buffers live outside Lua's allocation accounting. Periodic
      -- collection prevents dead wavefunction copies accumulating in scans.
      if npairs%32==0 then collectgarbage("collect") end
    end
  end
  if not cfg.periodic then
    for i=bounds[1][1],bounds[1][2] do for j=bounds[2][1],bounds[2][2] do add_cell(i,j) end end
    print(string.format("SL_FIXED_PROGRESS %s 0 %d %d",id,npairs,expected));io.stdout:flush()
    tail=0
  else
    local last=-1;local radius=0
    while radius<=cfg.max_shell do
      shell=radius
      expected=#surface*(2*radius+1)^2
      for i=-radius,radius do for j=-radius,radius do
        if math.max(math.abs(i),math.abs(j))>last then add_cell(i,j) end
      end end
      shell=radius
      if previous and radius>=2 then
        -- Neutral cell/neutral guest Coulomb tails in 2D decay as 1/R or
        -- faster. The L1 change of scaled components at doubled radii is
        -- a conservative asymptotic tail indicator, NOT a rigorous bound.
        tail=0
        for k=1,4 do tail=tail+math.abs((sum[k]-previous[k])*cfg.scales[k]) end
        assert(finite(tail) and tail>=0,"Nonfinite PBC tail indicator")
        if radius>=4 and previous_tail~=nil and tail<=cfg.tolerance and previous_tail<=cfg.tolerance then converged=true end
        previous_tail=tail
      end
      history[#history+1]=string.format("%d:%.12g:%.12g:%.12g:%.12g:%s",radius,sum[1],sum[2],sum[3],sum[4],tail_text(tail))
      print(string.format("SL_PROGRESS %s %d %d %d %s %.12g",id,shell,npairs,expected,tail_text(tail),total));io.stdout:flush()
      previous={sum[1],sum[2],sum[3],sum[4]}
      if converged then break end
      last=radius;radius=radius==0 and 1 or radius*2
    end
  end
  local scaled_total=0
  for k=1,4 do scaled_total=scaled_total+sum[k]*cfg.scales[k] end
  assert(finite(scaled_total) and finite(total),"Nonfinite final interaction energy")
  assert(finite(tail) and tail>=0,"Missing or invalid final PBC tail indicator")
  assert(math.abs(total-scaled_total)<1e-6*math.max(1,math.abs(total)),"Scaled component sum mismatch")
  return sum,total,tail,shell,npairs,converged,table.concat(history,";")
end
print("SL_READY");io.stdout:flush()
for line in io.lines() do
  if line=="quit" then break end
  local id,x,y=line:match("^(%d+) (%S+) (%S+)$")
  if id then
    local ok,values,total,tail,shell,npairs,converged,history=pcall(evaluate,id,tonumber(x),tonumber(y))
    if ok then
      print(string.format("SL_POINT %s %.15g %.15g %.15g %.15g %.15g %.15g %d %d %d %s",id,
        values[1],values[2],values[3],values[4],total,tail,shell,npairs,converged and 1 or 0,history))
    else print("SL_ERROR "..id.." "..tostring(values):gsub("[\r\n]"," ")) end
    io.stdout:flush()
    -- Release temporary native Eigen buffers between scan points, also on errors.
    collectgarbage("collect")
  end
end
