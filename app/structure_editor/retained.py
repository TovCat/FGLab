"""Retained antialiased vector sprites; no viewport bitmap or PNG round trip.

Cairo draws the same document-coordinate bond conventions as SVG export.
Only changed bond shapes/labels are rasterized; pan moves canvas items, and
rigid translations move a tagged group. Images have transparent backgrounds.
"""
import math, time
import numpy as np
from . import render, labels as lettering

def bond_shape(s, b, scale, prepared):
    anchor = np.asarray(s.pos(b.a)) * [scale, -scale]
    a, z = np.asarray([s.pos(b.a), s.pos(b.b)]) * [scale, -scale] - anchor
    d = z - a
    length = float(np.linalg.norm(d))
    if length < 1e-08:
        return ([], np.zeros(2))
    u = d / length
    n = np.array([-u[1], u[0]])
    left,right=(prepared.labels.get(i) for i in (b.a,b.b))
    commands = []
    def stroke(o1=0.,o2=0.,trim1=0.,trim2=0.):
        v,w=n*o1,n*o2
        x=a+v+u*max(trim1,lettering.cut(left,u,length*.43,v))
        y=z+w-u*max(trim2,lettering.cut(right,-u,length*.43,w))
        commands.append(('line',np.array([x,y])))
    if b.style in ('up','down'):
        start=a+u*lettering.wide_cut(left,u,length*.43,n,1.)
        end=z-u*lettering.wide_cut(right,-u,length*.43,n,5.)
        if b.style=='up':commands.append(('polygon',np.array([start,end+n*4,end-n*4])))
        else:
            span=float(np.linalg.norm(end-start));count=max(3,min(80,round(span/3.9)))
            for t in np.linspace(.08,.98,count):
                middle=start+(end-start)*t;v=n*4*t
                commands.append(('line',np.array([middle-v,middle+v])))
    elif b.order in (2, 1.5):
        gap = 1.05 * max(4.0, min(6.0, scale * 0.17))
        if render.centred_double(s, b):
            stroke(gap/2,gap/2);stroke(-gap/2,-gap/2)
        else:
            side = render.double_side(s, b)
            trim=length*.04875
            branch_left=render.centered_junction(s,b.a) and not render.cycle_path(s,b)
            branch_right=render.centered_junction(s,b.b) and not render.cycle_path(s,b)
            stroke(-side*gap/2 if branch_left else 0.,-side*gap/2 if branch_right else 0.)
            stroke(side*gap*(.5 if branch_left else 1),side*gap*(.5 if branch_right else 1),
                   0. if branch_left else trim,0. if branch_right else trim)
    else:
        for off in {1: [0], 3: [-4.5, 0, 4.5]}[b.order]:stroke(off,off)
    origin = np.floor(np.min(np.concatenate([p for _, p in commands]), axis=0) - 3)
    return ([(kind, points - origin) for kind, points in commands], origin + anchor)
