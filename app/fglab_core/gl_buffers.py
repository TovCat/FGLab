"""Indexed meshes and instanced primitives. Geometry/color updates are independent."""
import ctypes as ct
import numpy as np
from .gl_core import attribute

def finite(value,shape,name):
    a=np.ascontiguousarray(value,np.float32)
    if a.shape!=shape or not np.isfinite(a).all():raise ValueError('Некорректный GPU-массив '+name)
    return a

class Mesh:
    def __init__(self,r):
        self.r=r;self.g=r.gl;self.vao=r.new('VertexArrays');self.vbo=r.new('Buffers');self.cbo=r.new('Buffers');self.ebo=r.new('Buffers');self.count=0;self.old={}
    @staticmethod
    def prepare(vertices,colors,normals=None,mode=4):
        xyz=np.ascontiguousarray(vertices,np.float32).reshape(-1,3);n=len(xyz)
        from .geometry_memory import require_memory
        require_memory(n*192,'Индексация GPU-сетки')
        if n>2147483647 or n*4>2147483647:raise ValueError('Превышен безопасный размер одного индексного GPU-буфера.')
        if mode not in (1,4) or n%(3 if mode==4 else 2):raise ValueError('Незавершённый примитив OpenGL.')
        rgba=finite(colors,(n,4),'RGBA');normal=np.zeros_like(xyz) if normals is None else finite(normals,xyz.shape,'нормали')
        finite(xyz,xyz.shape,'вершины')
        if not n:
            return np.empty((0,6),np.float32),rgba,np.empty(0,np.uint32),mode,False,False
        # Exact tuple welding preserves hard-normal and colour seams.
        records=np.concatenate((xyz,normal,rgba),axis=1)
        unique,indices=np.unique(records,axis=0,return_inverse=True);has_opaque=bool(np.any(rgba[:,3]>=.999));has_transparent=bool(np.any(rgba[:,3]<.999))
        geometry=np.ascontiguousarray(unique[:,:6]);color=np.ascontiguousarray(unique[:,6:]);indices=np.ascontiguousarray(indices,np.uint32)
        if len(indices)>2147483647 or (len(indices) and int(indices.max())>=len(unique)):raise ValueError('Некорректные индексы OpenGL.')
        return geometry,color,indices,mode,has_opaque,has_transparent
    def update(self,vertices,colors,normals=None,mode=4):self.upload_prepared(self.prepare(vertices,colors,normals,mode))
    def upload_prepared(self,packet):
        geometry,color,indices,self.mode,self.has_opaque,self.has_transparent=packet;self.count=len(indices)
        if self.mode not in (1,4) or geometry.ndim!=2 or geometry.shape[1]!=6 or color.shape!=(len(geometry),4) or indices.dtype!=np.uint32 or (len(indices) and int(indices.max())>=len(geometry)):raise ValueError('Некорректная подготовленная GPU-сетка.')
        g=self.g;g.glBindVertexArray(self.vao)
        for name,number,target,data in [('geo',self.vbo,0x8892,geometry),('color',self.cbo,0x8892,color),('index',self.ebo,0x8893,indices)]:
            if name not in self.old or not np.array_equal(data,self.old[name]):self.r.buffer(number,target,data);self.old[name]=data
        g.glBindBuffer(0x8892,self.vbo);attribute(g,0,3,24,0);attribute(g,1,3,24,12)
        g.glBindBuffer(0x8892,self.cbo);attribute(g,2,4,16,0);g.glBindBuffer(0x8893,self.ebo);g.glBindVertexArray(0)
    def draw(self,pass_kind=None):
        if pass_kind is not None and hasattr(self,'has_opaque') and not (self.has_opaque if pass_kind==0 else self.has_transparent):return
        if self.count:self.g.glBindVertexArray(self.vao);self.g.glDrawElements(self.mode,self.count,0x1405,None)
    def close(self):
        self.r.delete('VertexArrays',self.vao)
        for n in (self.vbo,self.cbo,self.ebo):self.r.delete('Buffers',n)
        self.count=0;self.old.clear()

class Instances:
    def __init__(self,r,base):
        self.r=r;self.g=r.gl;self.base=base;self.vao=r.new('VertexArrays');self.transforms=r.new('Buffers');self.colors=r.new('Buffers');self.count=0;self.old={}
    def update(self,transforms,colors):
        matrix=np.ascontiguousarray(np.asarray(transforms,np.float32).reshape(-1,4,4).transpose(0,2,1));color=finite(colors,(len(matrix),4),'цвета инстансов')
        finite(matrix,matrix.shape,'трансформации')
        if len(matrix) and np.any(abs(np.linalg.det(matrix[:,:3,:3]))<1e-20):raise ValueError('Вырожденная матрица инстанса.')
        self.count=len(matrix);self.has_opaque=bool(np.any(color[:,3]>=.999));self.has_transparent=bool(np.any(color[:,3]<.999));g=self.g;g.glBindVertexArray(self.vao)
        g.glBindBuffer(0x8892,self.base.vbo);attribute(g,0,3,24,0);attribute(g,1,3,24,12)
        for key,number,data in [('matrix',self.transforms,matrix),('color',self.colors,color)]:
            if key not in self.old or not np.array_equal(data,self.old[key]):self.r.buffer(number,0x8892,data);self.old[key]=data
        g.glBindBuffer(0x8892,self.colors);attribute(g,2,4,16,0,1)
        g.glBindBuffer(0x8892,self.transforms)
        for i in range(4):attribute(g,3+i,4,64,i*16,1)
        g.glBindBuffer(0x8893,self.base.ebo);g.glBindVertexArray(0)
    def draw(self,pass_kind=None):
        if pass_kind is not None and hasattr(self,'has_opaque') and not (self.has_opaque if pass_kind==0 else self.has_transparent):return
        if self.count:self.g.glBindVertexArray(self.vao);self.g.glDrawElementsInstanced(4,self.base.count,0x1405,None,self.count)
    def close(self):
        self.r.delete('VertexArrays',self.vao);self.r.delete('Buffers',self.transforms);self.r.delete('Buffers',self.colors);self.old.clear();self.count=0

class Lines:
    def __init__(self,r):
        self.r=r;self.g=r.gl;self.vao=r.new('VertexArrays');self.buffer=r.new('Buffers');self.count=0;self.old=None
    def update(self,segments,colors,widths):
        s=np.asarray(segments,np.float32).reshape(-1,2,3);c=np.asarray(colors,np.float32);c=finite(c,(len(s),2,4),'цвета концов линий') if c.ndim==3 else np.repeat(finite(c,(len(s),4),'цвета линий')[:,None,:],2,axis=1);w=np.asarray(widths,np.float32)
        if w.shape!=(len(s),) or not np.isfinite(w).all() or np.any(w<=0):raise ValueError('Некорректная ширина линий.')
        data=np.concatenate((s,np.broadcast_to(w[:,None,None],(len(s),2,1)),c),axis=2).reshape(-1,8).astype(np.float32)
        self.count=len(data)
        if self.old is not None and np.array_equal(data,self.old):return
        self.r.buffer(self.buffer,0x8892,data);self.old=data;g=self.g;g.glBindVertexArray(self.vao);g.glBindBuffer(0x8892,self.buffer);attribute(g,0,3,32,0);attribute(g,1,1,32,12);attribute(g,2,4,32,16);g.glBindVertexArray(0)
    def draw(self,pass_kind=None):
        if pass_kind is not None and hasattr(self,'has_opaque') and not (self.has_opaque if pass_kind==0 else self.has_transparent):return
        if self.count:self.g.glBindVertexArray(self.vao);self.g.glDrawArrays(1,0,self.count)
    def close(self):self.r.delete('VertexArrays',self.vao);self.r.delete('Buffers',self.buffer)
