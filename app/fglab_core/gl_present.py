"""One complete RGBA8 presentation framebuffer per live native canvas."""
class PreparedFrame:
    def __init__(self,resources):self.r=resources;self.g=resources.gl;self.fbo=0;self.texture=0;self.shape=None;self.bytes=0
    def ensure(self,width,height):
        shape=(int(width),int(height))
        if shape==self.shape:return
        w,h=shape;maximum=self.g.integer(0x0d33)
        if min(shape)<1 or max(shape)>maximum:raise ValueError('Некорректный размер буфера готового кадра.')
        cost=w*h*4;self.r.reserve(cost,self.bytes);self.release();g=self.g
        try:
            self.r.external+=cost;self.bytes=cost;self.texture=self.r.new('Textures');g.glBindTexture(0x0de1,self.texture)
            g.glTexImage2D(0x0de1,0,0x8058,w,h,0,0x1908,0x1401,None)
            g.glTexParameteri(0x0de1,0x2801,0x2600);g.glTexParameteri(0x0de1,0x2800,0x2600)
            self.fbo=self.r.new('Framebuffers');g.glBindFramebuffer(0x8d40,self.fbo);g.glFramebufferTexture2D(0x8d40,0x8ce0,0x0de1,self.texture,0)
            if g.glCheckFramebufferStatus(0x8d40)!=0x8cd5:raise OSError('Неполный framebuffer готового кадра.')
            g.check('prepared frame allocation');self.shape=shape
        except Exception:self.release();raise
    def present(self,destination=0):
        if not self.fbo or self.shape is None:raise RuntimeError('Кадр ещё не подготовлен.')
        w,h=self.shape;g=self.g;g.glBindFramebuffer(0x8ca8,self.fbo);g.glBindFramebuffer(0x8ca9,destination)
        g.glBlitFramebuffer(0,0,w,h,0,0,w,h,0x4000,0x2600);g.glBindFramebuffer(0x8d40,destination);g.check('prepared frame present')
    def release(self):
        self.r.delete('Framebuffers',self.fbo);self.r.delete('Textures',self.texture);self.r.external-=self.bytes;self.fbo=self.texture=self.bytes=0;self.shape=None
