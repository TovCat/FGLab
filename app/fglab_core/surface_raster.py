"""Pixel-centre Gouraud rasterization without transparent triangle-edge seams.

Used only for molecular field surfaces in the CPU fallback. Shared edges use
one top-left coverage rule, then fragments are alpha-composited back-to-front.
"""
import numpy as np


def rasterize(points,rgba,width,height,depths=None):
    p=np.asarray(points,float);c=np.asarray(rgba,float)
    if not len(p):return None
    lo=np.maximum(np.ceil(p.min(axis=1)-.5).astype(int),0);hi=np.minimum(np.floor(p.max(axis=1)-.5).astype(int)+1,[width,height])
    sizes=np.maximum(hi-lo,0);counts=np.prod(sizes,axis=1);valid=counts>0
    original=np.flatnonzero(valid)
    if depths is not None:depths=np.asarray(depths)[valid]
    p=p[valid];c=c[valid];lo=lo[valid];sizes=sizes[valid];counts=counts[valid]
    if not len(p):return None
    from .geometry_memory import require_memory
    samples=int(counts.sum()) if depths is None else min(int(counts.sum()),131072)
    require_memory(samples*(220 if depths is not None else 100)+width*height*(16 if depths is not None else 4),'Растеризация изоповерхности CPU')
    if depths is not None:
        zbuffer=np.full(height*width,np.inf);owners=np.full(height*width,-1,np.int32);image=np.zeros((height*width,4),np.uint8)
    pixel_parts=[];color_parts=[];order_parts=[]
    # Limit temporary barycentric arrays; final samples are compacted to coverage.
    start=0;total=len(p)
    if depths is not None:
        ends=np.cumsum(counts,dtype=np.int64);begins=ends-counts;total=int(ends[-1])
    while start<total:
        if depths is not None:
            # Split even a single viewport-sized triangle into bounded chunks.
            stop=min(start+131072,total);sequence=np.arange(start,stop)
            ids=np.searchsorted(ends,sequence,side='right');local=sequence-begins[ids]
        else:
            stop=min(len(p),start+1024)
            while stop>start+1 and counts[start:stop].sum()>131072:stop=start+(stop-start)//2
            n=counts[start:stop];ids=np.repeat(np.arange(start,stop),n);local=np.arange(n.sum())-np.repeat(np.cumsum(n)-n,n)
        xy=lo[ids]+np.column_stack([local%sizes[ids,0],local//sizes[ids,0]])
        sample=xy+.5;t=p[ids];edge=t[:,[1,2,0]]-t
        area=(t[:,1,0]-t[:,0,0])*(t[:,2,1]-t[:,0,1])-(t[:,1,1]-t[:,0,1])*(t[:,2,0]-t[:,0,0])
        sign=np.where(area>=0,1.,-1.);relative=sample[:,None,:]-t
        values=(edge[:,:,0]*relative[:,:,1]-edge[:,:,1]*relative[:,:,0])*sign[:,None]
        oriented=edge*sign[:,None,None];top=(oriented[:,:,1]>0)|((oriented[:,:,1]==0)&(oriented[:,:,0]<0))
        inside=(np.abs(area)>1e-15)&np.all((values>1e-10)|((np.abs(values)<=1e-10)&top),axis=1)
        if np.any(inside):
            weights=values[inside][:,[1,2,0]]/np.abs(area[inside,None]);colors=np.einsum('ij,ijk->ik',weights,c[ids[inside]],optimize=False)
            pixels=xy[inside,1]*width+xy[inside,0];tri=ids[inside]
            if depths is None:
                pixel_parts.append(pixels);color_parts.append(colors.astype(np.float32));order_parts.append(tri)
            else:
                z=np.einsum('ij,ij->i',depths[tri],weights)
                keep=np.flatnonzero((colors[:,3]>0)&np.isfinite(z))
                perm=keep[np.lexsort((tri[keep],z[keep],pixels[keep]))]
                if len(perm):
                    nearest=perm[np.r_[True,np.diff(pixels[perm])!=0]]
                    nearest=nearest[z[nearest]<zbuffer[pixels[nearest]]]
                    pix=pixels[nearest];zbuffer[pix]=z[nearest];owners[pix]=original[tri[nearest]]
                    image[pix]=np.rint(np.clip(colors[nearest],0,1)*255).astype(np.uint8)
        start=stop
    if depths is not None:return image.reshape(height,width,4),owners.reshape(height,width)
    if not pixel_parts:return None
    pixels=np.concatenate(pixel_parts);colors=np.concatenate(color_parts);order=np.concatenate(order_parts)
    # Input triangles follow the scene's painter order: larger id is in front.
    permutation=np.lexsort((-order,pixels));pixels=pixels[permutation];colors=colors[permutation]
    starts=np.r_[0,np.flatnonzero(pixels[1:]!=pixels[:-1])+1];lengths=np.diff(np.r_[starts,len(pixels)])
    alpha=np.clip(colors[:,3].astype(float),0,1);logs=np.log1p(-np.minimum(alpha,1-1e-12));prefix=np.cumsum(logs)
    base=np.repeat(np.r_[0,prefix[starts[1:]-1]],lengths);before=prefix-logs-base;weight=alpha*np.exp(before)
    rgb=np.add.reduceat(colors[:,:3]*weight[:,None],starts);opacity=-np.expm1(np.add.reduceat(logs,starts))
    image=np.zeros((height*width,4),np.uint8);selected=pixels[starts]
    image[selected,:3]=np.rint(np.clip(rgb/np.maximum(opacity[:,None],1e-30),0,1)*255).astype(np.uint8);image[selected,3]=np.rint(opacity*255).astype(np.uint8)
    return image.reshape(height,width,4)


def draw(renderer,gc,points,colors):
    # Renderer coordinates are bottom-up; draw_image expects row zero at bottom.
    width=int(np.ceil(renderer.width));height=int(np.ceil(renderer.height));data=rasterize(points,colors,width,height)
    if data is not None:renderer.draw_image(gc,0,0,data)

def front_layers(renderer,points,colors,z,order,first,starts):
    """Partition visible pixels into existing painter runs, preserving atom overlays."""
    data=rasterize(points,colors,int(np.ceil(renderer.width)),int(np.ceil(renderer.height)),depths=z)
    if data is None:return {}
    image,owners=data
    y,x=np.nonzero(owners>=0)
    if not len(x):return {}
    runs=np.empty(len(points),dtype=np.intp)
    for a,b in zip(starts[:-1],starts[1:]):
        idx=order[a:b]-first
        if 0<=idx[0]<len(points):runs[idx]=a
    group=runs[owners[y,x]];perm=np.argsort(group,kind='stable');bounds=np.r_[0,np.flatnonzero(np.diff(group[perm]))+1,len(perm)]
    return {group[perm[a]]:(x[perm[a:b]],y[perm[a:b]],image[y[perm[a:b]],x[perm[a:b]]]) for a,b in zip(bounds[:-1],bounds[1:])}

def draw_layer(renderer,gc,layer):
    if layer is None:return
    x,y,rgba=layer;x0=x.min();y0=y.min()
    tile=np.zeros((y.max()-y0+1,x.max()-x0+1,4),np.uint8)
    tile[y-y0,x-x0]=rgba;renderer.draw_image(gc,int(x0),int(y0),tile)
