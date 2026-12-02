"""Themed package-update window for the detached Windows stdlib process."""
import ctypes
import os
import re

_DEFAULT = {'shell':'#202b39','header':'#151f2c','panel':'#283646','raised':'#263343',
            'ink':'#edf2f8','brandInk':'#f1f5f9','muted':'#bdcad9','outline':'#465b70','accent':'#68cbbb'}

def theme(values=None):
    if not isinstance(values,dict):values={}
    return {name:values.get(name) if re.fullmatch(r'#[0-9a-fA-F]{6}',str(values.get(name))) else default
            for name,default in _DEFAULT.items()}

def colorref(value):
    rgb=bytes.fromhex(value[1:])
    return int.from_bytes(rgb,'little')

class ProgressWindow:
    def __init__(self,enabled,colors=None):
        self.handle=None;self.children={};self.brushes={};self.fonts=[];self.last=None
        if not enabled or os.name!='nt':return
        from ctypes import wintypes as w
        u=self.user=ctypes.WinDLL('user32',use_last_error=True)
        g=self.gdi=ctypes.WinDLL('gdi32',use_last_error=True)
        k=ctypes.WinDLL('kernel32',use_last_error=True)
        result=ctypes.c_ssize_t
        def bind(lib,name,args,returns):
            fn=getattr(lib,name);fn.argtypes=args;fn.restype=returns;return fn
        bind(u,'CreateWindowExW',[w.DWORD,w.LPCWSTR,w.LPCWSTR,w.DWORD,*([ctypes.c_int]*4),w.HWND,w.HMENU,w.HINSTANCE,ctypes.c_void_p],w.HWND)
        bind(u,'DefWindowProcW',[w.HWND,w.UINT,w.WPARAM,w.LPARAM],result)
        bind(u,'GetClientRect',[w.HWND,ctypes.POINTER(w.RECT)],w.BOOL)
        bind(u,'FillRect',[w.HDC,ctypes.POINTER(w.RECT),w.HBRUSH],ctypes.c_int)
        bind(u,'MoveWindow',[w.HWND,*([ctypes.c_int]*4),w.BOOL],w.BOOL)
        bind(u,'SendMessageW',[w.HWND,w.UINT,w.WPARAM,w.LPARAM],result)
        bind(u,'SetWindowTextW',[w.HWND,w.LPCWSTR],w.BOOL)
        bind(u,'DestroyWindow',[w.HWND],w.BOOL)
        bind(u,'ShowWindow',[w.HWND,ctypes.c_int],w.BOOL)
        bind(u,'PeekMessageW',[ctypes.POINTER(w.MSG),w.HWND,w.UINT,w.UINT,w.UINT],w.BOOL)
        bind(u,'TranslateMessage',[ctypes.POINTER(w.MSG)],w.BOOL)
        bind(u,'DispatchMessageW',[ctypes.POINTER(w.MSG)],result)
        bind(u,'GetSystemMenu',[w.HWND,w.BOOL],w.HMENU)
        bind(u,'EnableMenuItem',[w.HMENU,w.UINT,w.UINT],w.BOOL)
        bind(u,'SystemParametersInfoW',[w.UINT,w.UINT,ctypes.c_void_p,w.UINT],w.BOOL)
        bind(g,'CreateSolidBrush',[w.COLORREF],w.HBRUSH)
        bind(g,'SetTextColor',[w.HDC,w.COLORREF],w.COLORREF)
        bind(g,'SetBkColor',[w.HDC,w.COLORREF],w.COLORREF)
        bind(g,'DeleteObject',[w.HANDLE],w.BOOL)
        bind(g,'CreateFontW',[*([ctypes.c_int]*5),*([w.DWORD]*8),w.LPCWSTR],w.HFONT)
        bind(k,'GetModuleHandleW',[w.LPCWSTR],w.HINSTANCE)
        winproc=ctypes.WINFUNCTYPE(result,w.HWND,w.UINT,w.WPARAM,w.LPARAM)
        class WindowClass(ctypes.Structure):
            _fields_=[('style',w.UINT),('window_proc',winproc),('extra_class',ctypes.c_int),('extra_window',ctypes.c_int),
                      ('instance',w.HINSTANCE),('icon',w.HICON),('cursor',w.HANDLE),('background',w.HBRUSH),
                      ('menu',w.LPCWSTR),('name',w.LPCWSTR)]
        bind(u,'RegisterClassW',[ctypes.POINTER(WindowClass)],w.ATOM)
        bind(u,'UnregisterClassW',[w.LPCWSTR,w.HINSTANCE],w.BOOL)
        self.colors={n:colorref(v) for n,v in theme(colors).items()}
        self.brushes={n:g.CreateSolidBrush(self.colors[n]) for n in ('shell','header','panel','raised','outline')}
        self._procedure=winproc(self._window_proc)
        self._name='FGLabUpdate'+str(os.getpid());self._module=k.GetModuleHandleW(None)
        self._registered=False;self._rect=w.RECT;self.message_type=w.MSG
        self._registered=bool(u.RegisterClassW(ctypes.byref(WindowClass(3,self._procedure,0,0,self._module,None,None,None,None,self._name))))
        try:
            if not self._registered:raise OSError(ctypes.get_last_error(),'Не удалось зарегистрировать окно обновления.')
            area=w.RECT(0,0,1024,768);u.SystemParametersInfoW(0x0030,0,ctypes.byref(area),0)
            width=min(780,area.right-area.left-24);height=min(485,area.bottom-area.top-24)
            x=area.left+(area.right-area.left-width)//2;y=area.top+(area.bottom-area.top-height)//2
            # Fixed frame prevents controls from falling out of view on small displays.
            self.handle=u.CreateWindowExW(0,self._name,'FGLab · Обновление пакетов',0x00CA0000,x,y,width,height,None,None,self._module,None)
            if not self.handle:raise OSError(ctypes.get_last_error(),'Не удалось открыть окно обновления.')
            u.EnableMenuItem(u.GetSystemMenu(self.handle,False),0xf060,1)
            for name,cls,title,style,size,weight,face in [
                ('title','STATIC','FGLab   /   Обновление пакетов',0,22,650,'Segoe UI'),
                ('status','STATIC','Подготовка обновления…',0,16,600,'Segoe UI'),
                ('label','STATIC','ЖУРНАЛ  ·  FGLab перезапустится автоматически',0,13,400,'Segoe UI'),
                ('log','EDIT','',0x00200844,14,400,'Consolas')]:
                child=u.CreateWindowExW(0,cls,title,0x50000000|style,0,0,1,1,self.handle,None,self._module,None)
                if not child:raise OSError(ctypes.get_last_error(),'Не удалось создать журнал обновления.')
                self.children[name]=child
                font=g.CreateFontW(-size,0,0,0,weight,0,0,0,1,0,0,5,0,face)
                if font:self.fonts.append(font);u.SendMessageW(child,0x0030,font,1)
            u.SendMessageW(self.children['log'],0x00D3,3,(8<<16)|8)
            self._resize(self.handle);u.ShowWindow(self.handle,5)
        except Exception:
            self.close()
            raise

    def _resize(self,handle):
        if len(self.children)!=4:return
        r=self._rect();u=self.user;u.GetClientRect(handle,ctypes.byref(r))
        for name,x,y,width,height in [('title',16,13,r.right-32,31),('status',17,70,r.right-34,24),
                                     ('label',17,103,r.right-34,18),('log',17,127,r.right-34,r.bottom-144)]:
            u.MoveWindow(self.children[name],x,y,max(1,width),max(1,height),True)

    def _window_proc(self,handle,msg,wp,lp):
        u=self.user
        if msg==0x0010:return 0
        if msg==0x0005:self._resize(handle)
        if msg==0x0014:
            r=self._rect();u.GetClientRect(handle,ctypes.byref(r));u.FillRect(wp,ctypes.byref(r),self.brushes['shell'])
            r.bottom=min(r.bottom,57);u.FillRect(wp,ctypes.byref(r),self.brushes['header'])
            if r.bottom==57:r.top=56;u.FillRect(wp,ctypes.byref(r),self.brushes['outline'])
            return 1
        if msg in (0x0133,0x0138):
            is_title=lp==self.children.get('title');is_log=lp==self.children.get('log')
            bg='header' if is_title else 'raised' if is_log else 'shell'
            ink='brandInk' if is_title else 'muted' if lp==self.children.get('label') else 'ink'
            self.gdi.SetTextColor(wp,self.colors[ink]);self.gdi.SetBkColor(wp,self.colors[bg]);return self.brushes[bg]
        return u.DefWindowProcW(handle,msg,wp,lp)

    def pump(self,text=None):
        if not self.handle:return
        if text is not None and text!=self.last:
            self.last=text;heading,_,log=text.partition('\r\n')
            u=self.user;child=self.children['log']
            u.SetWindowTextW(self.children['status'],heading);u.SetWindowTextW(child,log)
            last=len(log.encode('utf-16-le'))//2
            u.SendMessageW(child,0x00B1,last,last);u.SendMessageW(child,0x00B7,0,0)
        msg=self.message_type()
        while self.user.PeekMessageW(ctypes.byref(msg),None,0,0,1):
            self.user.TranslateMessage(ctypes.byref(msg));self.user.DispatchMessageW(ctypes.byref(msg))

    def close(self):
        if self.handle:self.user.DestroyWindow(self.handle);self.handle=None
        if self.brushes:
            for handle in (*self.brushes.values(),*self.fonts):
                if handle:self.gdi.DeleteObject(handle)
            self.brushes.clear();self.fonts.clear()
        if getattr(self,'_registered',False):
            self.user.UnregisterClassW(self._name,self._module);self._registered=False
