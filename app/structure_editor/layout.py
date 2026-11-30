"""Keep RDKit ring depiction, adjust acyclic carbon branch junctions."""
import numpy as np

def organic_layout(s):
    for center in s.ids:
        neighbours=s.neighbours(center)
        if s.atom(center).element!='C' or len(neighbours)!=4:continue
        branches=[]
        for neighbour in neighbours:
            seen={center};todo=[neighbour];branch=[]
            while todo:
                i=todo.pop()
                if i in seen:continue
                seen.add(i);branch.append(i);todo.extend(s.neighbours(i))
            branches.append(branch)
        if any(set(a)&set(b) for i,a in enumerate(branches) for b in branches[i+1:]):continue
        p=s.pos(center);v=s.pos(neighbours[0])-p;base=np.arctan2(v[1],v[0])
        for n,branch,target in zip(neighbours,branches,base+np.array([0,2*np.pi/3,-2*np.pi/3,np.pi])):
            d=s.pos(n)-p;angle=target-np.arctan2(d[1],d[0]);c,t=np.cos(angle),np.sin(angle);rot=np.array([[c,-t],[t,c]])
            for ident in branch:
                pos=p+rot@(s.pos(ident)-p);a=s.atom(ident);a.x,a.y=map(float,pos)
    return s
