"""Native renderer PNG export, tiled on GUI/GL thread or CPU in a worker."""
from threading import Event
from PySide6.QtCore import QObject,QTimer,Signal
from .workers import LatestWorker
class SceneExport(QObject):
    completed=Signal(str)
    failed=Signal(object)
    def __init__(self,viewport):
        super().__init__(viewport);self.viewport=viewport;self.worker=LatestWorker(self);self.worker.ready.connect(lambda value:self.completed.emit(str(value)));self.worker.failed.connect(self.failed);self.tile=None;self.cancelled=Event();self.path=None;self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.step)
    def start(self,path):
        import copy
        self.cancel();v=self.viewport;v.prepare();self.scale=float(v.preferences.get('png_scale',2.))
        if not 1<=self.scale<=8:raise ValueError('Множитель PNG: 1…8.')
        self.path=str(path);self.cancelled=Event();self.camera=v.camera.snapshot();self.size=(v.width(),v.height());value=v.frame_document();self.document=copy.deepcopy(value[0] if isinstance(value,tuple) else value)
        if not self.document.get('_world_numbering'):self.document['style']['numbering']=v.numbering
        if v.backend=='gpu' and v.gl and v.gl.isValid() and v.gl.scene is not None:
            gl=v.gl
            try:
                from fglab_core.export_render import TiledImage
                gl.prepare_current();gl.makeCurrent();self.revision=gl.scene_revision;self.tile=TiledImage(gl.scene,self.size,scale=self.scale,tile=768)
            except Exception as error:self.failed.emit(error);return
            finally:gl.doneCurrent()
            self.timer.start(0)
        else:
            camera=self.camera;size=self.size;document=self.document;destination=self.path;scale=self.scale
            def render(cancel):
                from fglab_core.export_render import cpu_image,atomic_image
                from fglab_core.view_export import trim_background
                image=trim_background(cpu_image(document,camera,size,scale),padding=8);atomic_image(destination,lambda p:image.save(p),cancel);return destination
            self.worker.submit(render)
    def step(self):
        v=self.viewport;gl=v.gl
        if self.tile is None or self.cancelled.is_set():return
        try:
            if gl is None or not gl.isValid():raise ValueError('Графический контекст закрыт во время экспорта.')
            if gl.scene_revision!=self.revision:raise ValueError('Сцена изменилась во время экспорта. Повторите сохранение.')
            gl.makeCurrent();live_camera=gl.scene.camera.snapshot()
            try:done=self.tile.step()
            finally:gl.scene.camera.restore(live_camera)
            if done:
                from .original_scene_math import decorate_gl
                from fglab_core.scene import MolecularScene
                from fglab_core.scene_snapshot import apply
                from fglab_core.camera import Camera
                scene=MolecularScene();scene.camera=Camera();apply(scene,self.document,restore_camera=False);scene.camera.restore(self.camera)
                image=self.tile.image;self.tile.close();gl.scene.camera.restore(live_camera);self.tile=None;decorate_gl(image,scene,self.scale);destination=self.path
                def write(cancel):
                    from fglab_core.export_render import atomic_image
                    from fglab_core.view_export import trim_background
                    atomic_image(destination,lambda p:trim_background(image,padding=8).save(p),cancel);return destination
                self.worker.submit(write)
            else:self.timer.start(0)
        except Exception as error:self.cancel();self.failed.emit(error)
        finally:
            if gl:gl.doneCurrent()
    def cancel(self):
        self.timer.stop();self.cancelled.set();self.worker.cancel()
        if self.tile is not None:
            gl=self.viewport.gl
            live_camera=gl.scene.camera.snapshot() if gl and gl.scene else None
            try:
                if gl and gl.isValid():gl.makeCurrent()
                self.tile.close()
            finally:
                self.tile=None
                if live_camera is not None and gl.scene:gl.scene.camera.restore(live_camera)
                if gl:gl.doneCurrent()
    def idle(self):return self.worker.idle() and self.tile is None and not self.timer.isActive()
    def shutdown(self):self.cancel();self.worker.close()
