"""Energy-map drawing; interpolated colors never create extra SCF results."""
import numpy as np

def energy_map(ax,points,values,nx,ny,periodic,lattice):
    if nx>1 and ny>1:
        grid=np.asarray(values).reshape(ny,nx)
        if periodic:
            grid=np.pad(grid,((0,1),(0,1)),mode='wrap')
            u,v=np.meshgrid(np.arange(nx+1)/nx,np.arange(ny+1)/ny)
            coords=np.stack([u,v],axis=-1)@np.asarray(lattice)
        else:coords=np.asarray(points)[:,2:4].reshape(ny,nx,2)
        plot=ax.pcolormesh(coords[:,:,0],coords[:,:,1],np.ma.masked_invalid(grid),shading='gouraud',cmap='coolwarm')
        ax.scatter(points[:,2],points[:,3],c='#153a47',s=4,alpha=.35)
    else:
        plot=ax.scatter(points[:,2],points[:,3],c=values,cmap='coolwarm',marker='s',s=120)
    failed=~np.isfinite(values)
    if failed.any():ax.scatter(points[failed,2],points[failed,3],c='black',marker='x',s=30)
    return plot
