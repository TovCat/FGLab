"""Qt illustration scene controller using the established snapshot/export pipeline."""
from copy import deepcopy
from pathlib import Path
import math,numpy as np
from PIL import Image
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QLineEdit,QComboBox,QCheckBox,QSlider,QTabWidget
from .qt_state import field,fields
from .spectral_tasks import SpectralTask
from .light_compass import LightCompass
from .illustration_viewport import ExportViewport
class SceneExportEditor:
    def __init__(self,wizard,document):
        self.wizard=wizard;self.original=deepcopy(document);self.task=SpectralTask(wizard);self.closed=False;self.ready=False;self.viewport=ExportViewport(wizard.preview_host,document['size']);wizard.preview_host.layout().addWidget(self.viewport);self.size=document['size'];self._pending=None;self.cached=None;self.cached_sigma=None;self.deferred=False;self._preparing_sigma=None;direction=np.asarray(document['light']['direction'],float);az=math.degrees(math.atan2(direction[1],direction[0]));el=math.degrees(math.atan2(direction[2],np.linalg.norm(direction[:2])));self.defaults={'spheres':str(document['style']['sphere_detail']),'bonds':str(document['style']['bond_detail']),'aa':str(document.get('aa',4)),'sigma':'0','azimuth':f'{az:.8g}','elevation':f'{el:.8g}','brightness':str(document['light'].get('brightness',1)),'ambient':str(document['light'].get('ambient',.55)),'ssaa':'1'};self.variables=fields(dict(self.defaults),wizard);self.unlock=field(False,wizard);body=wizard.settings.layout();check=QCheckBox('Управление камерой');check.toggled.connect(lambda on:(self.unlock.set(on),self.viewport.lock(not on)));self.unlock.changed.connect(check.setChecked);body.addWidget(check);self.settings_book=QTabWidget();body.addWidget(self.settings_book);self.quality_controls={};self.light_sliders={}
        for title,items in [('Вид',[('Детализация сфер','spheres'),('Детализация связей','bonds'),('MSAA (0 / 2 / 4 / 8)','aa'),('SSAA экспорта (1 / 2)','ssaa')]),('Поле',[('Сглаживание, Å','sigma')]),('Свет',[('Азимут, °','azimuth'),('Возвышение, °','elevation'),('Основной свет','brightness'),('Фоновый свет','ambient')])]:
            page=QWidget();form=QFormLayout(page);self.settings_book.addTab(page,title)
            for label,key in items:
                row=QWidget();line=QHBoxLayout(row);line.setContentsMargins(0,0,0,0);var=self.variables[key];edit=QLineEdit(var.get());edit.setFixedWidth(78);edit.textEdited.connect(var.set)
                def sync(value,w=edit):
                    if not w.hasFocus():w.setText(str(value))
                var.changed.connect(sync)
                if key in ('azimuth','elevation','brightness','ambient'):
                    bounds={'azimuth':(-180,180),'elevation':(-90,90),'brightness':(0,3),'ambient':(0,1.5)}[key];slider=QSlider(Qt.Orientation.Horizontal);slider.setRange(round(bounds[0]*1000),round(bounds[1]*1000));slider.setValue(round(float(var.get())*1000));slider.valueChanged.connect(lambda value,var=var:var.set(f'{value/1000:.8g}'))
                    def from_value(value,w=slider):
                        try:n=round(float(value)*1000)
                        except ValueError:return
                        block=w.blockSignals(True);w.setValue(n);w.blockSignals(block)
                    var.changed.connect(from_value);line.addWidget(slider,1);self.light_sliders[key]=slider
                line.addWidget(edit);form.addRow(label,row)
                if key in ('spheres','bonds','aa'):self.quality_controls[key]=edit;edit.setEnabled(self.viewport.native is not None)
                if key=='sigma' and document['scalar'] is None:edit.setEnabled(False);form.addRow(QLabel('Скалярное поле не сохранено.'))
        self.light_indicator=LightCompass(self.viewport)
        for key,value in self.variables.items():value.changed.connect(lambda *unused,k=key:self.schedule(k))
        self.viewport.quality_changed=self.quality_changed;self.schedule()
    def quality_changed(self):
        for widget in self.quality_controls.values():widget.setEnabled(self.viewport.native is not None)

    def schedule(self, key=None):
        if self.wizard.busy:
            self.deferred = True
            return
        if key in ('azimuth', 'elevation', 'brightness', 'ambient'):
            try:
                self.light_indicator.point(float(self.variables['azimuth'].get()), float(self.variables['elevation'].get()))
            except ValueError:
                pass
        if self._pending is None:
            self._pending = self.wizard.scheduler.call_later(16, self.update)

    def update(self):
        self._pending = None
        try:
            values = {k: float(v.get().replace(',', '.')) for k, v in self.variables.items()}
            if not all((np.isfinite(v) for v in values.values())):
                raise ValueError('Параметры должны быть конечными.')
            if not 8 <= values['spheres'] <= 96 or not 6 <= values['bonds'] <= 96:
                raise ValueError('Сферы: 8–96; связи: 6–96 сегментов.')
            if values['aa'] not in (0, 2, 4, 8) or values['ssaa'] not in (1, 2):
                raise ValueError('MSAA: 0/2/4/8; supersampling: 1/2.')
            if values['sigma'] < 0 or min(values['ambient'], values['brightness']) < 0:
                raise ValueError('Сглаживание и яркость должны быть неотрицательными.')
            d = dict(self.cached if self.cached_sigma == values['sigma'] and self.cached is not None else self.original)
            d['style'] = deepcopy(self.original['style'])
            d['style'].update(sphere_detail=int(values['spheres']), bond_detail=int(values['bonds']))
            az, el = np.radians([values['azimuth'], values['elevation']])
            d['light'] = {'direction': [float(np.cos(el) * np.cos(az)), float(np.cos(el) * np.sin(az)), float(np.sin(el))], 'ambient': values['ambient'], 'brightness': values['brightness']}
            from fglab_core.scene_snapshot import prepare
            self.ready = False
            self.wizard.status.set('Подготовка снимка…')

            def apply(prepared):
                if self.closed:
                    return
                same = self.cached is not None and self.cached_sigma == values['sigma'] and all((self.cached['style'][k] == prepared['style'][k] for k in ('sphere_detail', 'bond_detail')))
                self.cached = prepared
                self.cached_sigma = values['sigma']
                if same and self.viewport.loaded:
                    self.viewport.document = prepared
                    if self.viewport.native:
                        self.viewport.native.scene.light_settings = deepcopy(prepared['light'])
                        self.viewport.native.request_draw()
                    else:
                        self.viewport.scene.light_settings = deepcopy(prepared['light'])
                        self.viewport.canvas.draw_idle()
                else:
                    self.viewport.load(prepared, restore=not self.viewport.loaded)
                if self.viewport.native:
                    self.viewport.native.scene.aa.configure({'aa_mode': str(int(values['aa'])) if values['aa'] else 'off', 'aa_adaptive': False, 'aa_frame_ms': 40})
                self.ready = True
                self.wizard.status.set('Готово')
                self.wizard.update_resolution()
            if self.cached_sigma == values['sigma'] and self.cached is not None:
                if self._preparing_sigma is not None:
                    self.task.cancel()
                    self._preparing_sigma = None
                apply(d)
            elif self._preparing_sigma != values['sigma']:
                self._preparing_sigma = values['sigma']

                def prepared_done(prepared):
                    self._preparing_sigma = None
                    if self.closed:
                        return
                    if float(self.variables['sigma'].get()) == values['sigma']:
                        apply(prepared)
                    self.schedule()

                def failed(error):
                    self._preparing_sigma = None
                    self.wizard.error(error)
                self.task.submit(lambda cancel: prepare(d, values['sigma'], cancel), prepared_done, failed)
        except (ValueError, MemoryError) as error:
            self.wizard.error(error)

    def reset(self):
        self.unlock.set(False)
        self.viewport.lock(True)
        self.viewport.loaded = False
        for k, v in self.defaults.items():
            self.variables[k].set(v)
        self.schedule()

    def save(self, path, scale):
        if self._pending:
            self.wizard.scheduler.cancel(self._pending)
            self._pending = None
            self.update()
        if not self.ready:
            raise ValueError('Подождите завершения подготовки сцены.')
        from fglab_core.local_compute_control import outcome
        self._save_health = outcome(self.wizard, 'begin')
        wizard = self.wizard
        wizard.busy = True
        self.previous_lock = self.viewport.locked
        self.viewport.lock(True)
        if self.viewport.native:
            from fglab_core.export_render import TiledImage
            self.viewport.native.current()
            self.job = TiledImage(self.viewport.native.scene, self.size, scale, int(self.variables['ssaa'].get()))

            def tile():
                if self.closed or getattr(self, 'job', None) is None:
                    return
                try:
                    self.viewport.native.current()
                    done = self.job.step()
                    wizard.status.set(f'Экспорт {min(100, 100 * self.job.y / self.job.fullh):.0f}%')
                    if done:
                        image = self.job.finish()
                        self.job = None
                        wizard.status.set('Сжатие PNG…')
                        self.viewport.native.request_draw()
                        self.write_image(path, image)
                    else:
                        wizard.scheduler.call_later(1, tile)
                except Exception as e:
                    self.cancel()
                    wizard.error(e)
            wizard.scheduler.call_later(1, tile)
        else:
            from fglab_core.export_render import cpu_image, atomic_image
            document = self.viewport.document
            camera = self.viewport.camera.snapshot()
            size = self.size
            ss = int(self.variables['ssaa'].get())

            def work(cancel):
                image = cpu_image(document, camera, size, scale * ss)
                if ss > 1:
                    image = image.resize((int(size[0] * scale), int(size[1] * scale)), Image.Resampling.LANCZOS)
                atomic_image(path, lambda p: image.save(p), cancel)
            self.task.submit(work, lambda _: self.saved(path), self.save_error)

    def write_image(self, path, image):
        from fglab_core.export_render import atomic_image
        self.task.submit(lambda cancel: atomic_image(path, lambda p: image.save(p), cancel), lambda _: self.saved(path), self.save_error)

    def saved(self, path):
        from fglab_core.local_compute_control import outcome
        outcome(self.wizard, 'success', token=getattr(self, '_save_health', None))
        self.wizard.busy = False
        self.viewport.lock(getattr(self, 'previous_lock', True))
        self.wizard.status.set('Сохранено: ' + str(path))
        if self.deferred:
            self.deferred = False
            self.schedule()

    def save_error(self, error):
        self.cancel()
        self.wizard.error(error)

    def cancel(self):
        self.task.cancel()
        self.wizard.busy = False
        self.viewport.lock(getattr(self, 'previous_lock', self.viewport.locked))
        if getattr(self, 'job', None):
            if self.viewport.native:
                self.viewport.native.current()
            self.job.close()
            self.job = None
            if self.viewport.native:self.viewport.native.request_draw()

    def close(self):
        if self.closed:
            return
        self.cancel()
        self.closed = True
        if self._pending:
            self.wizard.scheduler.cancel(self._pending)
            self._pending = None
        self.task.close()
        self.viewport.close()
