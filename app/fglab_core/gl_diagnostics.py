"""Small crash breadcrumb plus opt-in timings; no unbounded per-frame log."""
from pathlib import Path
import json,os,time,mmap,ctypes as ct

class Diagnostics:
    def __init__(self,gl):
        from .gl_safety import root
        folder=root();folder.mkdir(parents=True,exist_ok=True);self.path=folder/(str(os.getpid())+'-'+str(id(self))+'-stage.txt');self.stream=self.path.open('w+b');self.stream.truncate(8192);self.map=mmap.mmap(self.stream.fileno(),8192);self.extended=os.environ.get('FGLAB_GL_DIAGNOSTICS')=='1';self.samples=[]
        depth=ct.c_int();attachment=0x8d00 if gl.integer(0x8ca6) else 0x1801
        gl.glGetFramebufferAttachmentParameteriv(0x8d40,attachment,0x8216,ct.byref(depth))
        self.info={'vendor':gl.string(0x1f00),'renderer':gl.string(0x1f01),'version':gl.string(0x1f02),'glsl':gl.string(0x8b8c),'profile':'core','depth_bits':depth.value,'pid':os.getpid(),'context':id(gl),'diagnostics':self.extended}
        self.stage('context verified')
    def stage(self,name,**values):
        self.info.update(values);self.info['last_successful_stage']=name;self.info['time']=time.time()
        raw=json.dumps(self.info,ensure_ascii=False).encode()[:8191];self.map.seek(0);self.map.write(raw+b' '*(8192-len(raw)))
    def frame(self,elapsed,resources,**values):
        if self.extended:
            self.samples.append(elapsed)
            if len(self.samples)>120:self.samples.pop(0)
        self.stage('frame submitted',gpu_bytes_estimate=resources.bytes,upload_bytes=resources.upload_bytes,uploads=resources.uploads,cpu_frame_ms=elapsed,**values)
    def close(self):
        self.stage('resources released',cpu_frame_samples_ms=self.samples if self.extended else [])
        self.map.flush();self.map.close();self.stream.close()
        # Keep a bounded history of closed contexts; never remove a live marker.
        closed=[]
        for file in self.path.parent.glob('*-stage.txt'):
            try:
                row=json.loads(file.read_text(encoding='utf8').strip())
                if row.get('last_successful_stage')=='resources released':closed.append((row.get('time',0),file))
            except (OSError,ValueError):continue
        for _,file in sorted(closed)[:-24]:
            try:file.unlink()
            except OSError:pass
