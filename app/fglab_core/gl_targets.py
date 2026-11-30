"""Bounded multisample opaque + weighted OIT targets, including shared depth.

Two transparent passes use ordinary GL3.3 blending, without GL4-only indexed
blend state. Composite per sample, then average; no mismatched depth blit.
"""
import ctypes as ct
from .gl_core import U

class Targets:
    def __init__(self,resources):
        self.r=resources;self.g=resources.gl;self.shape=None;self.fbos=[];self.textures=[];self.bytes=0;self.allocations=0
        self.maximum=min(self.g.integer(0x8d57),self.g.integer(0x910e),self.g.integer(0x910f))
        self.max_size=min(self.g.integer(0x0d33),self.g.integer(0x84e8))
    def ensure(self,width,height,samples,transparent=True,restore_fbo=0):
        shape=(int(width),int(height),max(1,int(samples)))
        if shape==getattr(self,'requested_shape',None) and transparent==getattr(self,'_transparent',None):return False
        w,h,n=shape
        if min(w,h)<=0 or max(w,h)>self.max_size or n>max(1,self.maximum):raise ValueError('Неподдерживаемые размеры/кратность framebuffer.')
        size=w*h*n*(18 if transparent else 8);self.r.reserve(size,self.bytes);self.release();g=self.g
        try:
            self.r.external+=size;self.bytes=size
            actual_samples=None
            for fmt in ((0x8058,0x881a,0x822d,0x81a6) if transparent else (0x8058,0x81a6)): # RGBA8, RGBA16F, R16F, DEPTH24
                t=self.r.new('Textures');self.textures.append(t);g.glBindTexture(0x9100,t);g.glTexImage2DMultisample(0x9100,n,fmt,w,h,1)
                g.check('multisample texture')
                sample_count=ct.c_int();g.glGetTexLevelParameteriv(0x9100,0,0x9106,ct.byref(sample_count))
                if sample_count.value<1 or sample_count.value>max(1,self.maximum):raise OSError('Некорректное число MSAA samples.')
                if actual_samples is not None and actual_samples!=sample_count.value:raise OSError('Несовместимые MSAA samples цвета / глубины.')
                actual_samples=sample_count.value
            for i in range(3 if transparent else 1):
                f=self.r.new('Framebuffers');self.fbos.append(f);g.glBindFramebuffer(0x8d40,f)
                g.glFramebufferTexture2D(0x8d40,0x8ce0,0x9100,self.textures[i],0)
                g.glFramebufferTexture2D(0x8d40,0x8d00,0x9100,self.textures[-1],0)
                depth=ct.c_int();g.glGetFramebufferAttachmentParameteriv(0x8d40,0x8d00,0x8216,ct.byref(depth))
                if depth.value<24:raise OSError('Framebuffer глубина менее 24 бит.')
                status=g.glCheckFramebufferStatus(0x8d40)
                if status!=0x8cd5:raise OSError('Неполный framebuffer: '+hex(status))
            g.check('framebuffer');actual_bytes=w*h*actual_samples*(18 if transparent else 8);self.r.reserve(actual_bytes,self.bytes);self.r.external+=actual_bytes-self.bytes;self.bytes=actual_bytes;self.requested_shape=shape;self.shape=(w,h,actual_samples);self._transparent=transparent;self.allocations+=1
        except Exception:self.release();raise
        finally:g.glBindFramebuffer(0x8d40,restore_fbo);g.glBindTexture(0x9100,0)
        return True
    def opaque(self):
        g=self.g;g.glBindFramebuffer(0x8d40,self.fbos[0]);g.glEnable(0x809d);g.glEnable(0x0b71);g.glDepthMask(1);g.glDisable(0x0be2);g.glClearColor(1,1,1,1);g.glClear(0x4100)
    def transparent(self,pass_kind):
        g=self.g;g.glBindFramebuffer(0x8d40,self.fbos[pass_kind]);g.glDepthMask(0);g.glEnable(0x0be2);g.glBlendEquation(0x8006)
        if pass_kind==1:g.glClearColor(0,0,0,0);g.glBlendFunc(1,1)
        else:g.glClearColor(1,1,1,1);g.glBlendFunc(0,0x0303)
        g.glClear(0x4000)
    def composite(self,program,vao,destination=0):
        g=self.g;g.glDepthMask(1);g.glDisable(0x0b71);g.glDisable(0x0be2)
        if not self._transparent:
            w,h,_=self.shape;g.glBindFramebuffer(0x8ca8,self.fbos[0]);g.glBindFramebuffer(0x8ca9,destination);g.glBlitFramebuffer(0,0,w,h,0,0,w,h,0x4000,0x2600);g.glBindFramebuffer(0x8d40,destination);return
        g.glBindFramebuffer(0x8d40,destination);program.use();program.integer('samples',self.shape[2]);program.integer('use_oit',int(self._transparent));g.glBindVertexArray(vao)
        for i,name in enumerate(('opaque_tex','accum_tex','reveal_tex')):
            g.glActiveTexture(0x84c0+i);g.glBindTexture(0x9100,self.textures[i] if self._transparent else self.textures[0]);program.integer(name,i)
        g.glDrawArrays(4,0,3);g.glActiveTexture(0x84c0);g.glBindVertexArray(0)
    def release(self):
        for f in self.fbos:self.r.delete('Framebuffers',f)
        for t in self.textures:self.r.delete('Textures',t)
        self.fbos=[];self.textures=[];self.r.external-=self.bytes;self.bytes=0;self.shape=None;self.requested_shape=None
