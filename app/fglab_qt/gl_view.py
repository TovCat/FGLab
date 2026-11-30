"""Qt-owned OpenGL host, caching genuine renderer output in a context-owned FBO."""
from . import ui_metrics
from .ui_metrics import measured
from time import perf_counter_ns
from PySide6.QtCore import Signal,QTimer
from PySide6.QtGui import QOpenGLContext
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QApplication
from .gl_target_cache import HiddenTargets
from fglab_core.gl_scene import OpenGLScene
from fglab_core.gl_present import PreparedFrame
from fglab_core.memory_budget import MemoryBudgetExceeded,MIB

class ScientificGL(QOpenGLWidget):
    framePrepared=Signal(object)
    backendFailed=Signal(str)
    memoryStatusChanged=Signal(str)
    allocationChanged=Signal()
    contextInitialized=Signal()
    def __init__(self,parent=None):
        super().__init__(parent)
        self.scene=None;self.frame=None;self.model_key=None;self.frame_key=None
        self.bind_scene=None;self.frame_setup=None;self.scene_revision=None
        self._bound_key=None;self._rendered_key=None;self._rendered_revision=None;self._failed=False
        self.draws=0;self.presents=0;self.context_generation=0
        self.memory_status='';self._memory_delay=500
        self._memory_timer=QTimer(self);self._memory_timer.setSingleShot(True)
        self._memory_timer.timeout.connect(self._retry_frame)

    def _target_cache(self):
        app=QApplication.instance()
        if not hasattr(app,'_fglab_hidden_targets'):
            cache=HiddenTargets();timer=QTimer(app);timer.setSingleShot(True)
            def trim():
                freed=cache.trim(0) if timer.property('pressure') else cache.trim()
                timer.setProperty('pressure',False)
                if freed and ui_metrics.active is not None:
                    ui_metrics.active.sample('gl_memory','hidden_targets_released',
                        source='GL attachment accounting',value=freed,unit='bytes')
            timer.timeout.connect(trim);app._fglab_hidden_targets=cache,timer
        return app._fglab_hidden_targets
    def showEvent(self,event):
        self._target_cache()[0].show(self)
        super().showEvent(event)
    def hideEvent(self,event):
        if self.scene and self.scene.targets.bytes:
            cache,timer=self._target_cache()
            cache.hide(self)
            if not timer.isActive():timer.start(250)
        super().hideEvent(event)
    def hidden_target_bytes(self):
        return self.scene.targets.bytes if self.scene and not self.isVisible() else 0
    def release_hidden_targets(self):
        if not self.hidden_target_bytes() or not self.isValid():return False
        self.makeCurrent()
        try:
            if QOpenGLContext.currentContext()!=self.context():return False
            self.scene.targets.release()
            return True
        finally:self.doneCurrent()

    def _wait_for_memory(self,error):
        budget=error.budget
        if not self.memory_status:
            needed=budget['requested_bytes']/MIB
            available=budget['available_bytes']/MIB
            self.memory_status=(f"3D · ожидание ОЗУ: {budget['operation']}; "
                                f"нужно {needed:.3f} МиБ, доступно {available:.3f} МиБ.")
            self.memoryStatusChanged.emit(self.memory_status)
        cache,timer=self._target_cache()
        if cache.views:
            timer.setProperty('pressure',True);timer.start(50)
        self.frame_key=None
        self._memory_timer.start(self._memory_delay)
        self._memory_delay=min(4000,self._memory_delay*2)

    def _retry_frame(self):
        if self.isVisible() and not self._failed:
            # A staged but occluded page may not get a paint event yet.
            self.prepare_current()
            self.update()

    def _memory_ready(self):
        if self.memory_status:
            self.memory_status='';self._memory_delay=500
            self.memoryStatusChanged.emit('')
    @measured('gl_cpu_render','ScientificGL.initialize_context')
    def initializeGL(self):
        context=self.context();self.context_generation+=1
        try:
            self.scene=OpenGLScene(None,current=lambda:QOpenGLContext.currentContext()==self.context(),resolver=lambda name:int(context.getProcAddress(name) or 0))
            self.scene.measure=ui_metrics.span
            self.frame=PreparedFrame(self.scene.resources)
            context.aboutToBeDestroyed.connect(self.release)
            self._failed=False;self._bound_key=None;self._rendered_key=None
            if ui_metrics.active is not None:
                info=self.scene.diagnostics.info
                ui_metrics.active.sample('gl_environment','context',source='glGetString',
                    details={k:info.get(k) for k in ('vendor','renderer','version','glsl','profile','depth_bits')})
            self.contextInitialized.emit()
        except Exception as error:self._failed=True;self.backendFailed.emit(str(error))
    def bind(self,key,bind_scene,scene_revision,frame_setup=None):
        if scene_revision is None:raise ValueError('A scientific scene revision is required.')
        if key!=self.model_key or scene_revision!=self.scene_revision:
            self.model_key=key;self.frame_key=None;self.bind_scene=bind_scene
            self.scene_revision=scene_revision;self.frame_setup=frame_setup;self.update()
        elif self.frame_key==key:self.framePrepared.emit(key)
    def invalidate_frame(self):
        self._rendered_key=None;self.frame_key=None;self.update()
    def resizeGL(self,width,height):
        self.frame_key=None;self._rendered_key=None;self.allocationChanged.emit()
    def paintGL(self):
        if self.scene is None or self._failed:return
        ratio=self.devicePixelRatioF();size=(round(self.width()*ratio),round(self.height()*ratio));key=self.model_key
        if key is None or key.viewport_px!=size or min(size)<=0:
            self.allocationChanged.emit();return
        try:
            if self._memory_timer.isActive():
                # Preserve a complete frame for the current geometry while
                # waiting. Never publish it as ready for a newer revision.
                if self._rendered_revision==self.scene_revision and self._rendered_key is not None and self.frame.shape==size:
                    self.frame.present(int(self.defaultFramebufferObject()))
                return
            recorder=ui_metrics.active
            started=perf_counter_ns() if recorder is not None else 0
            self._render_frame(size,ratio)
            # Qt can replace its FBO on resize/context recreation. Never cache
            # this destination ID and never SwapBuffers manually.
            self.frame.present(int(self.defaultFramebufferObject()));self.presents+=1
            if recorder is not None:
                recorder.rendered(self,started,framebuffer=list(size),device_pixel_ratio=ratio,
                                  fbo=self.scene.diagnostics.info.get('framebuffer'),
                                  actual_msaa=self.scene.aa.actual)
                info=self.scene.diagnostics.info
                if 'gpu_render_ms' in info and info['gpu_render_ms']!=getattr(self,'_profile_gpu_ms',None):
                    self._profile_gpu_ms=info['gpu_render_ms']
                    recorder.sample('gl_gpu_query','previous_render',source='GL timer query',
                                    value=self._profile_gpu_ms,unit='ms')
            if self.frame_key!=key:self.frame_key=key;self.framePrepared.emit(key)
        except MemoryBudgetExceeded as error:
            self._wait_for_memory(error)
        except Exception as error:
            self.frame_key=None;self._failed=True;self.backendFailed.emit(str(error))
    @measured('gl_cpu_render','ScientificGL.bind_render')
    def _render_frame(self,size,ratio):
        if self._bound_key!=self.scene_revision:
            if self.bind_scene:
                with ui_metrics.span('gl_cpu_render','ScientificGL.bind_scene'):
                    self.bind_scene(self.scene)
            self._bound_key=self.scene_revision
        if self._rendered_key!=self.model_key:
            if self.frame_setup:self.frame_setup(self.scene)
            self.scene.render_scale=ratio
            if ui_metrics.active is not None:
                ui_metrics.active.sample('gl_frame_context','submit',source='ScientificGL',details={
                    'framebuffer_px':size,'context_generation':self.context_generation,
                    'resize_allocation':self.frame.shape!=size,'framebuffer_before_px':self.frame.shape,
                    'view':self.metaObject().className(),'draw_number':self.draws+1})
            if self.frame.shape!=size:
                with ui_metrics.span('gl_cpu_render','ScientificGL.allocate_frame'):
                    self.frame.ensure(*size)
            with ui_metrics.span('gl_cpu_render','ScientificGL.submit_frame'):
                self.scene.draw(*size,output_fbo=self.frame.fbo,resolved_blank=True)
            self._rendered_key=self.model_key;self._rendered_revision=self.scene_revision;self.draws+=1
            self._memory_ready()
    @measured('gl_cpu_render','ScientificGL.prepare_current')
    def prepare_current(self):
        """Prepare an occluded, allocated widget without forcing a paint/event loop."""
        key=self.model_key;ratio=self.devicePixelRatioF();size=(round(self.width()*ratio),round(self.height()*ratio))
        if self._failed or self._memory_timer.isActive() or key is None or key.viewport_px!=size or min(size)<=0:return False
        if (self.frame_key == self._rendered_key == key and self._bound_key == self.scene_revision
                and self.scene is not None and self.frame is not None and self.frame.fbo and self.frame.shape == size):
            return True  # bind/paint already published this exact frame
        with ui_metrics.span('gl_cpu_render','ScientificGL.make_current'):
            self.makeCurrent()
        ready=False
        try:
            if self.scene is None or QOpenGLContext.currentContext()!=self.context():return False
            self._render_frame(size,ratio)
            destination=int(self.defaultFramebufferObject())
            if destination:self.scene.gl.glBindFramebuffer(0x8d40,destination)
            self.frame_key=key;ready=True
        except MemoryBudgetExceeded as error:
            self._wait_for_memory(error)
        except Exception as error:
            self.frame_key=None;self._failed=True;self.backendFailed.emit(str(error))
        finally:self.doneCurrent()
        # Route commits can run slots. Emit after releasing the GL context.
        if ready:self.framePrepared.emit(key)
        return ready
    def release(self):
        app=QApplication.instance()
        if app is not None and hasattr(app,'_fglab_hidden_targets'):
            app._fglab_hidden_targets[0].show(self)
        self._memory_timer.stop()
        self._memory_ready()
        if self.scene is None:return
        self.makeCurrent()
        try:
            if QOpenGLContext.currentContext()==self.context():
                if self.frame:self.frame.release()
                self.scene.close()
            else:
                # This callback runs during actual Qt context teardown.
                self.scene.context_deleted()
        finally:
            self.scene=None;self.frame=None;self._bound_key=None
            self._rendered_key=None;self.frame_key=None;self.doneCurrent()
    def closeEvent(self,event):self.release();super().closeEvent(event)
