"""Normal mode animation on a shared or independent molecular preview."""
import time
from pathlib import Path
import numpy as np
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QHBoxLayout,QVBoxLayout,QLabel,QComboBox,QSlider,QCheckBox
from .analysis_widgets import ResultToolDialog,button
from .molecule_preview import MoleculePreview
from .workers import LatestWorker
from . import molecule_result_studio as studio
from fglab_core.docking import Molecule
class NormalModeTool(ResultToolDialog):
    def __init__(self,parent,app,folder,preview=None,*,molecule_studio=False):
        super().__init__(parent,'Колебания · '+Path(folder).name);self.controller=self;self.app=app;self.shared=preview is not None;self.active=True;self.playing=False;self.phase=0.;self.last=time.monotonic();self.modes=None;self.base=None;self.requested_mode=0;self.controls={};self.resize(460 if self.shared else 1000,320 if self.shared else 720);self.setMinimumSize(410 if self.shared else 780,300 if self.shared else 540);row=QHBoxLayout();self.choice=QComboBox();self.choice.currentIndexChanged.connect(self.select);row.addWidget(self.choice,1);self.play=button('▶ Анимация',self.toggle);row.addWidget(self.play);row.addWidget(button('Сброс',self.reset))
        if molecule_studio:self.choice.setAccessibleName('Нормальная мода')
        if molecule_studio:self.root.addWidget(studio.wrap(row));studio.primary(self.play)
        else:self.root.addLayout(row)
        slider_rows=[]
        for label,key,low,high,value in [('Амплитуда, Å','amplitude',0,2,.3),('Множитель векторов','multiplier',0,5,1.),('Циклов/с','speed',.1,3,1.)]:
            caption=QLabel(label);slider=QSlider(Qt.Orientation.Horizontal);slider.setRange(round(low*1000),round(high*1000));slider.setValue(round(value*1000));slider.valueChanged.connect(self.render);self.controls[key]=slider
            if molecule_studio:slider_rows.append((caption,slider))
            else:self.root.addWidget(caption);self.root.addWidget(slider)
        if molecule_studio:
            settings=QVBoxLayout();studio.mode_controls(settings,slider_rows,1000)
            self.root.addWidget(studio.wrap(settings))
        self.arrows=QCheckBox('Векторы');self.arrows.setChecked(True);self.arrows.toggled.connect(self.render);self.root.addWidget(self.arrows);self.preview=preview or MoleculePreview(self,app)
        if not self.shared:self.root.addWidget(self.preview,1)
        self.message=QLabel();self.root.addWidget(self.message)
        if molecule_studio:self.message.setWordWrap(True);studio.root_layout(self,self.root);studio.apply(self)
        self.timer=QTimer(self);self.timer.setInterval(40);self.timer.timeout.connect(self.animate);self.reader=LatestWorker(self);self.reader.ready.connect(self.loaded);self.reader.failed.connect(lambda error:self.message.setText(str(error)));self.reader.submit(lambda cancel:__import__('fglab_core.normal_modes',fromlist=['load']).load(Path(folder)/'normal_modes.npz'))
    def loaded(self,modes):
        if not len(modes['frequencies_cm1']):self.message.setText('В результате нет колебательных мод.');return
        self.modes=modes;self.base=modes['geometry_a'];self.preview.show(Molecule(modes['elements'],self.base.copy(),'Нормальные колебания'),preserve_view=self.shared);self.choice.addItems([f'{i+1}: {f:.2f} см⁻¹'+(' · мнимая' if f<0 else '') for i,f in enumerate(modes['frequencies_cm1'])]);self.choice.setCurrentIndex(min(self.requested_mode,self.choice.count()-1));self.render()
    def select(self,*unused):self.phase=0.;self.render()
    def render(self,*unused):
        if self.modes is None or self.choice.currentIndex()<0:return
        if self.shared and not self.active:self.preview.show(Molecule(self.modes['elements'],self.base.copy(),'Нормальные колебания'),preserve_view=True);self.active=True
        vector=self.modes['vectors'][self.choice.currentIndex()];self.preview.update_positions(self.base+self.controls['amplitude'].value()/1000*np.sin(self.phase)*vector);self.preview.set_vectors(vector,self.controls['multiplier'].value()/1000 if self.arrows.isChecked() else 0.,origins=self.base)
    def toggle(self):
        self.playing=not self.playing;self.play.setText('Ⅱ Пауза' if self.playing else '▶ Анимация');self.last=time.monotonic()
        if self.playing:self.timer.start()
        else:self.timer.stop()
    def animate(self):
        now=time.monotonic();self.phase=(self.phase+2*np.pi*self.controls['speed'].value()/1000*(now-self.last))%(2*np.pi);self.last=now;self.render()
    def reset(self):self.timer.stop();self.playing=False;self.play.setText('▶ Анимация');self.phase=0.;self.render()
    def close(self):
        self.reset()
        if self.modes is not None:self.preview.update_positions(self.base);self.preview.set_vectors(self.modes['vectors'][self.choice.currentIndex()],0.,origins=self.base)
        self.active=False;self.hide()
    def resume(self):self.active=False;self.render();self.show();self.raise_()
    def idle(self):return self.reader.idle() and self.preview.idle()
    def dispose(self):
        self.close();self.reader.close()
        if not self.shared:self.preview.dispose()
        self.scheduler.close();self.disposed=True
