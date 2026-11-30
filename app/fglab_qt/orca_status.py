"""Cancellable Qt startup discovery, independent of calculation and editor state."""
from .workers import LatestWorker
from .message_boxes import MessageBox

def check_startup(app):
    from fglab_core.orca_runtime import discover
    worker=LatestWorker(app)
    def done(installation):app.orca_installation=installation;app.log('ORCA '+installation.version+': '+str(installation.executable))
    worker.ready.connect(done);worker.failed.connect(lambda error:MessageBox.warning(app.window(),'ORCA не найдена',str(error)));worker.submit(lambda cancel:discover(cancel_event=cancel));return worker
