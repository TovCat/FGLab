"""One client-wide cancellation control; server jobs are never affected."""
import weakref

class LocalComputations:
    def __init__(self,app):self.app=app;self.sources={};self.error=None;self.serial=0;self.error_serial=0
    def begin(self):
        self.serial+=1;self.error=None;self.error_serial=self.serial;return self.serial
    def failed(self,error,token=None):
        token=self.serial if token is None else token
        if token>=self.error_serial:self.error=str(error);self.error_serial=token
    def success(self,token=None):
        token=self.serial if token is None else token
        if token>=self.error_serial:self.error=None
    def register(self,owner,active,cancel):
        self.sources[id(owner)]=(weakref.ref(owner),active,cancel)
    def active(self):
        result=[]
        for key,(owner,active,cancel) in list(self.sources.items()):
            if owner() is None:self.sources.pop(key,None);continue
            try:
                if active(owner()):result.append(lambda obj=owner(),fn=cancel:fn(obj))
            except (AttributeError,RuntimeError):pass
        return result
    def cancel(self):
        actions=self.active()
        for cancel in actions:
            try:cancel()
            except Exception as error:self.app.log('Остановка локальной операции: '+str(error))
        if actions:self.app.status.set('Запрошена остановка клиентских вычислений.')
        self.update()
    def update(self):
        callback=getattr(self.app,'local_computations_changed',None)
        if callback:callback(bool(self.active()))


def control_for(owner):
    """Resolve an explicit application service, or a Qt owner chain."""
    seen=set();node=owner
    while node is not None and id(node) not in seen:
        seen.add(id(node))
        control=getattr(node,'local_computations',None)
        if control is not None:return control
        service=getattr(node,'app',None)
        if service is not None and id(service) not in seen:node=service;continue
        parent=getattr(node,'parent',None);node=parent() if callable(parent) else None
    return None

def register(owner,active,cancel,app=None):
    control=control_for(app if app is not None else owner)
    if control is not None:control.register(owner,active,cancel)

def outcome(owner,state,error=None,token=None):
    control=control_for(owner)
    if control is None:return
    if state=='error':control.failed(error,token)
    elif state=='begin':return control.begin()
    elif state=='success':control.success(token)
