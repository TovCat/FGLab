"""OpenGL 3.3 entry points and context-owned, bounded GPU resources.

Only the Tk/context owner may enter this module. No PyOpenGL dependency and
no compatibility entry points. Every allocation is checked before ctypes.
"""
import ctypes as ct
import threading,weakref
import numpy as np

I=ct.c_int;U=ct.c_uint;F=ct.c_float;P=ct.c_void_p;Z=ct.c_ssize_t
SIGNATURES={
 'glGetString':(ct.c_char_p,[U]),'glGetStringi':(ct.c_char_p,[U,U]),'glGetError':(U,[]),'glGetIntegerv':(None,[U,P]),
 'glViewport':(None,[I,I,I,I]),'glClearColor':(None,[F,F,F,F]),'glClear':(None,[U]),
 'glEnable':(None,[U]),'glDisable':(None,[U]),'glColorMask':(None,[ct.c_ubyte]*4),'glDepthMask':(None,[ct.c_ubyte]),'glDepthFunc':(None,[U]),
 'glBlendFunc':(None,[U,U]),'glBlendEquation':(None,[U]),'glPolygonOffset':(None,[F,F]),
 'glPixelStorei':(None,[U,I]),'glReadPixels':(None,[I,I,I,I,U,U,P]),
 'glGenBuffers':(None,[I,P]),'glDeleteBuffers':(None,[I,P]),'glBindBuffer':(None,[U,U]),
 'glBufferData':(None,[U,Z,P,U]),'glBufferSubData':(None,[U,Z,Z,P]),
 'glGenVertexArrays':(None,[I,P]),'glDeleteVertexArrays':(None,[I,P]),'glBindVertexArray':(None,[U]),
 'glEnableVertexAttribArray':(None,[U]),'glVertexAttribPointer':(None,[U,I,U,ct.c_ubyte,I,P]),'glVertexAttribDivisor':(None,[U,U]),
 'glDrawElementsInstanced':(None,[U,I,U,P,I]),'glDrawElements':(None,[U,I,U,P]),'glDrawArrays':(None,[U,I,I]),
 'glCreateShader':(U,[U]),'glShaderSource':(None,[U,I,P,P]),'glCompileShader':(None,[U]),
 'glGetShaderiv':(None,[U,U,P]),'glGetShaderInfoLog':(None,[U,I,P,P]),'glDeleteShader':(None,[U]),
 'glCreateProgram':(U,[]),'glAttachShader':(None,[U,U]),'glLinkProgram':(None,[U]),
 'glGetProgramiv':(None,[U,U,P]),'glGetProgramInfoLog':(None,[U,I,P,P]),'glDeleteProgram':(None,[U]),
 'glUseProgram':(None,[U]),'glGetUniformLocation':(I,[U,ct.c_char_p]),'glUniform1i':(None,[I,I]),
 'glUniform1f':(None,[I,F]),'glUniform2f':(None,[I,F,F]),'glUniform3f':(None,[I,F,F,F]),'glUniform4f':(None,[I,F,F,F,F]),'glUniformMatrix4fv':(None,[I,I,ct.c_ubyte,P]),
 'glGenTextures':(None,[I,P]),'glDeleteTextures':(None,[I,P]),'glBindTexture':(None,[U,U]),'glActiveTexture':(None,[U]),
 'glGetTexLevelParameteriv':(None,[U,I,U,P]),'glTexImage2D':(None,[U,I,I,I,I,I,U,U,P]),'glTexParameteri':(None,[U,U,I]),'glTexImage2DMultisample':(None,[U,I,U,I,I,ct.c_ubyte]),
 'glBlitFramebuffer':(None,[I,I,I,I,I,I,I,I,U,U]),'glGenFramebuffers':(None,[I,P]),'glDeleteFramebuffers':(None,[I,P]),'glBindFramebuffer':(None,[U,U]),
 'glGetFramebufferAttachmentParameteriv':(None,[U,U,U,P]),'glFramebufferTexture2D':(None,[U,U,U,U,I]),'glCheckFramebufferStatus':(U,[U]),
 'glGenQueries':(None,[I,P]),'glDeleteQueries':(None,[I,P]),'glBeginQuery':(None,[U,U]),'glEndQuery':(None,[U]),
 'glGetQueryObjectiv':(None,[U,U,P]),'glGetQueryObjectui64v':(None,[U,U,P])}

class CoreGL:
    def __init__(self,library,current=None,resolver=None):
        self.library=library;self.owner=threading.get_ident();self.current=current
        getter=getattr(library,'wglGetProcAddress',None)
        if getter is not None:getter.restype=P;getter.argtypes=[ct.c_char_p]
        for name,(result,args) in SIGNATURES.items():
            f=getattr(library,name,None) if resolver is None else None
            if resolver is not None:
                address=resolver(name)
                if address and address not in (1,2,3,P(-1).value):f=getattr(ct,'WINFUNCTYPE',ct.CFUNCTYPE)(result,*args)(address)
            if f is None and getter is not None:
                address=getter(name.encode())
                if address and address not in (1,2,3,P(-1).value):f=getattr(ct,'WINFUNCTYPE',ct.CFUNCTYPE)(result,*args)(address)
            if f is None:raise OSError('OpenGL 3.3: отсутствует '+name)
            f.restype=result;f.argtypes=args;setattr(self,name,f)
        self.check_owner()
        if (self.integer(0x821b),self.integer(0x821c))<(3,3) or not self.integer(0x9126)&1:raise OSError('Требуется OpenGL 3.3 Core Profile.')
    def check_owner(self):
        if threading.get_ident()!=self.owner:raise RuntimeError('OpenGL вызван не из потока владельца контекста.')
        if self.current is not None and not self.current():raise RuntimeError('Активен другой OpenGL-контекст.')
    def integer(self,name):
        value=I();self.glGetIntegerv(name,ct.byref(value));return value.value
    def string(self,name):return (self.glGetString(name) or b'Unknown').decode(errors='replace')
    def check(self,stage):
        error=self.glGetError()
        if error:raise OSError('OpenGL '+stage+': '+hex(error))

_LIVE=weakref.WeakSet()
class Resources:
    def __init__(self,gl):
        self.gl=gl;self.deleted=False;self.objects={};self.sizes={};self.external=0;self.upload_bytes=0;self.uploads=0
        # NVX exposes actual dedicated VRAM on NVIDIA. On other vendors use a
        # conservative process budget; never silently decimate scientific data.
        extensions=gl.integer(0x821d)
        self.budget=1024**3
        if extensions and hasattr(gl,'glGetStringi'):
            f=gl.glGetStringi;f.restype=ct.c_char_p;f.argtypes=[U,U]
            if any(f(0x1f03,i)==b'GL_NVX_gpu_memory_info' for i in range(extensions)):
                kb=gl.integer(0x9047)
                if kb>0:self.budget=int(kb*1024*.7)
        _LIVE.add(self)
    @property
    def bytes(self):return sum(self.sizes.values())+self.external
    def reserve(self,new,old=0):
        if new<0 or new>np.iinfo(np.intp).max:raise ValueError('Некорректный размер GPU-буфера.')
        total=sum(r.bytes for r in list(_LIVE))-old+new
        if total>self.budget:raise MemoryError(f'GPU: требуется {total/1024**2:.1f} МиБ; бюджет {self.budget/1024**2:.1f} МиБ. Геометрия не упрощалась; доступен CPU backend.')
    def new(self,kind):
        self.gl.check_owner();v=U();getattr(self.gl,'glGen'+kind)(1,ct.byref(v))
        if not v.value:raise OSError('Не создан GPU-объект '+kind)
        self.objects[v.value,kind]=True;return v.value
    def delete(self,kind,value):
        if not value or (value,kind) not in self.objects:return
        self.gl.check_owner();getattr(self.gl,'glDelete'+kind)(1,ct.byref(U(value)));self.objects.pop((value,kind));self.sizes.pop(value,None) if kind=='Buffers' else None
    def buffer(self,number,target,data):
        self.gl.check_owner();a=np.ascontiguousarray(data)
        if len(a)>2147483647 or a.nbytes>2147483647:raise ValueError('GPU-массив превышает диапазон GLsizei/2 ГиБ одного буфера.')
        if a.dtype.kind=='f' and not np.isfinite(a).all():raise ValueError('NaN/Inf в GPU-массиве; передача драйверу остановлена.')
        old=self.sizes.get(number,0);self.reserve(a.nbytes,old);g=self.gl;g.glBindBuffer(target,number)
        if old==a.nbytes and old:g.glBufferSubData(target,0,a.nbytes,a.ctypes.data)
        else:g.glBufferData(target,a.nbytes,a.ctypes.data if a.nbytes else None,0x88e8)
        g.check('upload');self.sizes[number]=a.nbytes;self.upload_bytes+=a.nbytes;self.uploads+=1
    def close(self):
        for value,kind in list(self.objects):self.delete(kind,value)
        self.external=0;_LIVE.discard(self)
    def context_deleted(self):
        """Only after successful native context deletion (drawable already gone)."""
        self.deleted=True;self.objects.clear();self.sizes.clear();self.external=0;_LIVE.discard(self)

class Program:
    def __init__(self,gl,vertex,fragment,geometry=None):
        self.gl=gl;self.id=gl.glCreateProgram();self.locations={};shaders=[]
        try:
            for kind,source in [(0x8b31,vertex),(0x8b30,fragment)]+([(0x8dd9,geometry)] if geometry else []):
                shader=gl.glCreateShader(kind);shaders.append(shader);text=ct.c_char_p(source.encode());gl.glShaderSource(shader,1,ct.byref(text),None);gl.glCompileShader(shader);ok=I();gl.glGetShaderiv(shader,0x8b81,ct.byref(ok))
                if not ok.value:
                    log=ct.create_string_buffer(16384);gl.glGetShaderInfoLog(shader,len(log),None,log);raise OSError('GLSL compile: '+log.value.decode(errors='replace'))
                gl.glAttachShader(self.id,shader)
            gl.glLinkProgram(self.id);ok=I();gl.glGetProgramiv(self.id,0x8b82,ct.byref(ok))
            if not ok.value:
                log=ct.create_string_buffer(16384);gl.glGetProgramInfoLog(self.id,len(log),None,log);raise OSError('GLSL link: '+log.value.decode(errors='replace'))
        except Exception:self.close();raise
        finally:
            for shader in shaders:gl.glDeleteShader(shader)
    def use(self):self.gl.glUseProgram(self.id)
    def location(self,name):
        if name not in self.locations:self.locations[name]=self.gl.glGetUniformLocation(self.id,name.encode())
        return self.locations[name]
    def integer(self,name,value):self.gl.glUniform1i(self.location(name),value)
    def scalar(self,name,value):self.gl.glUniform1f(self.location(name),value)
    def vector(self,name,value):self.gl.glUniform3f(self.location(name),*value)
    def pair(self,name,a,b):self.gl.glUniform2f(self.location(name),a,b)
    def matrix(self,name,value):
        a=np.ascontiguousarray(np.asarray(value,np.float32).T)
        if a.shape!=(4,4) or not np.isfinite(a).all():raise ValueError('Некорректная матрица OpenGL.')
        self.gl.glUniformMatrix4fv(self.location(name),1,0,a.ctypes.data)
    def close(self):
        if self.id:self.gl.glDeleteProgram(self.id);self.id=0

def attribute(g,index,size,stride,offset,divisor=0):
    g.glEnableVertexAttribArray(index);g.glVertexAttribPointer(index,size,0x1406,0,stride,P(offset));g.glVertexAttribDivisor(index,divisor)
