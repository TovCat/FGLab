"""Native normal-mode animation; the original mode vectors and fixed bonds."""
import time
from pathlib import Path
import numpy as np
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QHBoxLayout,QVBoxLayout,QLabel,QComboBox,QPushButton,QSlider,QCheckBox
from .photo_tools import PhotoToolDialog
from .workers import LatestWorker
from . import molecule_result_studio as studio
from .molecular_viewport import MolecularViewport

class VibrationsDialog(PhotoToolDialog):
    def __init__(self,owner,folder,*,molecule_studio=False):
        super().__init__(owner,'Колебания · '+Path(folder).name,(1000,720),bind_study=not molecule_studio);self.setMinimumSize(780,540);self.modes=None;self.phase=0.;self.playing=False;self.last=time.monotonic();self.options={};self.base_model=None
        row=QHBoxLayout();self.choice=QComboBox();self.choice.currentIndexChanged.connect(self.select);row.addWidget(self.choice,1);self.play=QPushButton('▶ Анимация');self.play.clicked.connect(self.toggle);row.addWidget(self.play);reset=QPushButton('Сброс');reset.clicked.connect(self.reset);row.addWidget(reset)
        if molecule_studio:self.choice.setAccessibleName('Нормальная мода')
        controls=QVBoxLayout() if molecule_studio else self.root
        if molecule_studio:controls.addWidget(studio.wrap(row));studio.primary(self.play)
        else:controls.addLayout(row)
        slider_rows=[]
        for label,key,low,high,value in [('Амплитуда, Å','amplitude',0,2,.3),('Множитель векторов','multiplier',0,5,1.),('Циклов/с','speed',.1,3,1.)]:
            caption=QLabel(label);field=QSlider(Qt.Orientation.Horizontal);field.setRange(round(low*100),round(high*100));field.setValue(round(value*100));field.valueChanged.connect(self.render);self.options[key]=field
            if molecule_studio:slider_rows.append((caption,field))
            else:controls.addWidget(caption);controls.addWidget(field)
        if molecule_studio:
            settings=QVBoxLayout();studio.mode_controls(settings,slider_rows,100)
            controls.addWidget(studio.wrap(settings))
        self.arrows=QCheckBox('Векторы');self.arrows.setChecked(True);self.arrows.toggled.connect(self.render);controls.addWidget(self.arrows);self.preview=MolecularViewport(preferences=owner.preferences)
        if molecule_studio:
            controls.addStretch()
            body=QHBoxLayout();body.addWidget(studio.card(controls),45);body.addWidget(self.preview,55)
            self.root.addLayout(body,1);studio.root_layout(self,self.root)
        else:self.root.addWidget(self.preview,1)
        self.root.addWidget(self.message)
        if molecule_studio:studio.apply(self)
        self.timer=QTimer(self);self.timer.setInterval(40);self.timer.timeout.connect(self.animate);self.worker=LatestWorker(self);self.worker.ready.connect(self.loaded);self.worker.failed.connect(lambda error:self.message.setText(str(error)));self.worker.submit(lambda cancel:__import__('fglab_core.normal_modes',fromlist=['load']).load(Path(folder)/'normal_modes.npz'))
    def loaded(self,modes):
        from geometry_editor.model import Molecule
        if not len(modes['frequencies_cm1']):self.message.setText('В результате нет колебательных мод.');return
        self.modes=modes;self.base_model=Molecule()
        for element,xyz in zip(modes['elements'],modes['geometry_a']):self.base_model.add_atom(element,xyz)
        self.base_model.perceive_connectivity();self.preview.bind(self.base_model,True);self.choice.addItems([f'{i+1}: {f:.2f} см⁻¹'+(' · мнимая' if f<0 else '') for i,f in enumerate(modes['frequencies_cm1'])]);self.render()
    def select(self,*args):self.phase=0.;self.render()
    def render(self,*args):
        if self.modes is None or self.choice.currentIndex()<0:return
        vector=self.modes['vectors'][self.choice.currentIndex()];base=self.modes['geometry_a'];xyz=base+self.options['amplitude'].value()/100*np.sin(self.phase)*vector;m=self.base_model.copy()
        for atom,p in zip(m.atoms,xyz):atom.xyz=tuple(p)
        scale=self.options['multiplier'].value()/100 if self.arrows.isChecked() else 0.;self.preview.vector_endpoints=[(tuple(a),tuple(a+scale*v)) for a,v in zip(base,vector)] if scale else [];self.preview.bind(m)
    def toggle(self):
        self.playing=not self.playing;self.play.setText('Ⅱ Пауза' if self.playing else '▶ Анимация');self.last=time.monotonic()
        if self.playing:self.timer.start()
        else:self.timer.stop()
    def animate(self):
        now=time.monotonic();self.phase=(self.phase+2*np.pi*self.options['speed'].value()/100*(now-self.last))%(2*np.pi);self.last=now;self.render()
    def reset(self):self.timer.stop();self.playing=False;self.play.setText('▶ Анимация');self.phase=0.;self.render()
    def idle(self):return self.worker.idle() and self.preview.idle()
    def shutdown(self):self.timer.stop();self.worker.close();self.preview.worker.close();self.close()
    def closeEvent(self,event):self.timer.stop();self.worker.cancel();self.preview.worker.cancel();self.preview.release_renderer();super().closeEvent(event)
