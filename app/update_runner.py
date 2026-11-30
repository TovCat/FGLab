"""Independent, acknowledged update supervisor. Uses only the base stdlib."""
from pathlib import Path
import ctypes,json,os,subprocess,sys,time


def wait_parent(pid,pump=lambda:None):
    if os.name=='nt':
        from ctypes import wintypes as w
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];kernel.OpenProcess.restype=w.HANDLE
        kernel.WaitForSingleObject.argtypes=[w.HANDLE,w.DWORD];kernel.WaitForSingleObject.restype=w.DWORD
        kernel.CloseHandle.argtypes=[w.HANDLE];kernel.CloseHandle.restype=w.BOOL
        handle=kernel.OpenProcess(0x00100000,False,pid)
        if not handle:
            if ctypes.get_last_error()==87:return
            raise OSError(ctypes.get_last_error(),'Не удалось проверить прежний процесс FGLab.')
        try:
            for _ in range(1200):
                state=kernel.WaitForSingleObject(handle,100);pump()
                if state==0:return
                if state!=258:raise OSError(ctypes.get_last_error(),'Ошибка ожидания FGLab.')
        finally:kernel.CloseHandle(handle)
    else:
        for _ in range(1200):
            try:os.kill(pid,0)
            except ProcessLookupError:return
            pump();time.sleep(.1)
    raise RuntimeError('Не завершился прежний процесс FGLab.')


def atomic(path,value):
    path=Path(path);temporary=path.with_suffix(path.suffix+'.tmp')
    temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8');os.replace(temporary,path)


def write_status(file,state,**fields):
    from datetime import datetime,timezone
    atomic(Path(file).parent/'last-update.json',{'state':state,'time':datetime.now(timezone.utc).isoformat(),'job':str(file),**fields})


class ProgressWindow:
    """Native Windows status window: independent of target Tcl/Tk and packages."""
    def __init__(self,enabled):
        self.handle=None
        if not enabled or os.name!='nt':return
        from ctypes import wintypes as w
        self.user=ctypes.WinDLL('user32',use_last_error=True);u=self.user
        u.CreateWindowExW.argtypes=[w.DWORD,w.LPCWSTR,w.LPCWSTR,w.DWORD,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,w.HWND,w.HMENU,w.HINSTANCE,ctypes.c_void_p];u.CreateWindowExW.restype=w.HWND
        u.SetWindowTextW.argtypes=[w.HWND,w.LPCWSTR];u.DestroyWindow.argtypes=[w.HWND]
        u.PeekMessageW.argtypes=[ctypes.POINTER(w.MSG),w.HWND,w.UINT,w.UINT,w.UINT]
        u.TranslateMessage.argtypes=[ctypes.POINTER(w.MSG)];u.DispatchMessageW.argtypes=[ctypes.POINTER(w.MSG)];u.DispatchMessageW.restype=ctypes.c_ssize_t
        u.GetSystemMenu.argtypes=[w.HWND,w.BOOL];u.GetSystemMenu.restype=w.HMENU
        u.EnableMenuItem.argtypes=[w.HMENU,w.UINT,w.UINT]
        self.handle=u.CreateWindowExW(0,'STATIC','FGLab · Обновление пакетов',0x10cf0000,100,100,760,420,None,None,None,None)
        if not self.handle:raise OSError(ctypes.get_last_error(),'Не удалось открыть окно обновления.')
        self.text=u.CreateWindowExW(0,'EDIT','Подготовка обновления…',0x50300844,12,12,714,350,self.handle,None,None,None)
        if not self.text:raise OSError(ctypes.get_last_error(),'Не удалось создать журнал обновления.')
        u.EnableMenuItem(u.GetSystemMenu(self.handle,False),0xf060,1)
        self.message_type=w.MSG
    def pump(self,text=None):
        if not self.handle:return
        if text is not None:self.user.SetWindowTextW(self.text,text)
        msg=self.message_type()
        while self.user.PeekMessageW(ctypes.byref(msg),None,0,0,1):self.user.TranslateMessage(ctypes.byref(msg));self.user.DispatchMessageW(ctypes.byref(msg))
    def close(self):
        if self.handle:self.user.DestroyWindow(self.handle);self.handle=None


def restart_environment(plan):
    env=os.environ.copy();prefix=Path(plan['restart'][0]).parent
    if prefix.name=='bin':prefix=prefix.parent
    for name in ('PYTHONHOME','PYTHONPATH','TCL_LIBRARY','TK_LIBRARY','PSIDATADIR','FGLAB_STARTUP_PROGRESS'):env.pop(name,None)
    env['PATH']=os.pathsep.join([str(prefix),str(prefix/'Library/bin'),str(prefix/'DLLs'),str(prefix/'Scripts'),env.get('PATH','')])
    env['CONDA_PREFIX']=str(prefix);env['FGLAB_AFTER_UPDATE']='1'
    return env


def main(file):
    file=Path(file);log=file.with_suffix('.log');window=None;committed=False;parent_exited=False;code=1
    try:
        plan=json.loads(file.read_text(encoding='utf8'));window=ProgressWindow(plan.get('show_progress',True))
        # Prove the manager can actually start before asking the parent to exit.
        with log.open('a',encoding='utf8',buffering=1) as output:
            output.write('FGLab: проверка отдельного менеджера пакетов\n')
            options={'stdin':subprocess.DEVNULL,'stdout':output,'stderr':subprocess.STDOUT,'close_fds':True}
            if os.name=='nt':options['creationflags']=subprocess.CREATE_NO_WINDOW
            probe=subprocess.Popen([plan['command'][0],'--version'],**options)
            deadline=time.monotonic()+25
            while probe.poll() is None:
                window.pump();time.sleep(.05)
                if time.monotonic()>deadline:probe.kill();probe.wait();raise RuntimeError('Менеджер пакетов не отвечает.')
            if probe.returncode:raise RuntimeError('Менеджер пакетов не запускается. См. журнал: '+str(log))
        write_status(file,'ready',message='Менеджер готов',log=str(log));atomic(file.with_suffix('.ready'),{'pid':os.getpid()})
        if plan.get('handshake'):
            deadline=time.monotonic()+40
            while not file.with_suffix('.commit').exists():
                if file.with_suffix('.cancel').exists() or time.monotonic()>deadline:
                    write_status(file,'cancelled',message='Запуск обновления отменён',log=str(log));return 2
                window.pump();time.sleep(.05)
        committed=True;write_status(file,'waiting',message='Ожидание завершения FGLab',log=str(log));window.pump('Ожидание завершения FGLab…\r\nЖурнал: '+str(log))
        wait_parent(plan['parent_pid'],window.pump);parent_exited=True
        write_status(file,'running',message='Обновление пакетов',log=str(log))
        with log.open('a',encoding='utf8',buffering=1) as output:
            output.write('FGLab: установка пакетов\n'+subprocess.list2cmdline(plan['command'])+'\n');output.flush()
            process=subprocess.Popen(plan['command'],**{**options,'stdout':output})
            while process.poll() is None:
                tail=log.read_bytes()[-14000:].decode('utf8',errors='replace')
                window.pump('Установка пакетов. Дождитесь автоматического запуска FGLab.\r\n'+tail.replace('\n','\r\n'));time.sleep(.15)
            code=process.returncode
        write_status(file,'completed' if code==0 else 'failed',returncode=code,log=str(log),message='Обновление завершено' if code==0 else 'Ошибка установки пакетов')
    except Exception as exc:
        with log.open('a',encoding='utf8') as output:output.write(str(exc)+'\n')
        write_status(file,'failed',returncode=code,log=str(log),message=str(exc))
    finally:
        if window:window.close()
    # Startup failure leaves the original app alive. Never launch over it.
    if not committed or not parent_exited:return code
    try:
        options={'stdin':subprocess.DEVNULL,'close_fds':True,'env':restart_environment(plan),'cwd':str(Path(plan['restart'][-1]).parent)}
        if os.name=='nt':options['creationflags']=subprocess.CREATE_NO_WINDOW
        with log.open('ab',buffering=0) as output:subprocess.Popen(plan['restart'],stdout=output,stderr=subprocess.STDOUT,**options)
    except Exception as exc:
        message='Не удалось перезапустить FGLab: '+str(exc)+'\nЖурнал: '+str(log)
        write_status(file,'failed',returncode=code,log=str(log),message=message)
        if os.name=='nt':ctypes.windll.user32.MessageBoxW(None,message,'FGLab · Обновление',0x10)
        return 1
    for suffix in ('.ready','.commit','.cancel'):file.with_suffix(suffix).unlink(missing_ok=True)
    file.unlink(missing_ok=True);return code

if __name__=='__main__':sys.exit(main(sys.argv[1]))
