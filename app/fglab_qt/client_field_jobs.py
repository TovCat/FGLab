"""Qt progress delivery for unchanged client field execution/publication."""
from pathlib import Path
import re
from shiboken6 import isValid
from fglab_core.client_fields import publish

def start(panel,mode,spacing,spin=None,index=None,apply=None):
    source=Path(panel.folder);key=panel.field_key;project=panel.app.store.identity;request=panel._field_request;pool=panel.app.client_compute
    def current():return isValid(panel) and panel.app.store.identity==project and panel.folder==source and panel.field_key==key and panel._field_request is request
    def deliver(target):
        if not current():return
        if apply:apply(target)
        elif mode=='orbital':panel.load_cube_safe(target)
        else:panel.load_fields_safe(target)
    data={'folder':str(source),'mode':mode,'spacing_a':float(spacing),'spin':spin,'index':index};bar=panel.local_field_progress;bar.setRange(0,0);bar.show()
    def failed(error):
        if current():bar.hide();panel.field_status.set(str(error))
    ident=pool.submit('molecule-fields','orbital-field',data,deliver,publish_artifact=publish,on_error=failed);task=pool.tasks.get('molecule-fields')
    def poll():
        if not current():return
        task=pool.tasks.get('molecule-fields')
        if task and task['id']==ident:
            try:
                log=task['directory']/'client.log'
                with log.open('rb') as stream:stream.seek(max(0,log.stat().st_size-4096));tail=stream.read().decode('utf8',errors='ignore')
                points=re.findall(r'FGLAB_GRID (\d+)/(\d+)',tail)
                if points:
                    done,total=map(int,points[-1]);bar.setRange(0,10000);bar.setValue(round(10000*done/max(total,1)));panel.field_status.set(('ESP' if mode=='esp' else 'Поле')+f' · {100*done/max(total,1):.0f}%')
            except (OSError,ValueError):pass
            panel.scheduler.call_later(80,poll)
        elif task is None:bar.hide()
    panel.scheduler.call_later(80,poll);return ident
