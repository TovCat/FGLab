"""Normal-mode preview owned by the IR result window, independent of the workspace."""
import time
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from PySide6.QtCore import QSignalBlocker,QTimer,Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QPushButton,QSlider,QCheckBox
from fglab_core.docking import Molecule
from .molecule_preview import MoleculePreview
from .workers import LatestWorker
from . import molecule_result_studio as studio


class IRVibrationPreview(QWidget):
    def __init__(self,preferences,parent=None):
        super().__init__(parent)
        self.setMinimumWidth(255)
        self.identity=None;self.modes=None;self.phase=0.;self.result_frequencies=();self.pending_row=None
        root=QVBoxLayout(self);root.setContentsMargins(0,0,0,0);root.setSpacing(6)
        root.addWidget(QLabel('Колебания · 3D'))
        self.choice=QComboBox();self.choice.setAccessibleName('Нормальная мода');self.choice.setPlaceholderText('Выберите моду')
        self.choice.currentIndexChanged.connect(self.select_mode);root.addWidget(self.choice)
        self.preview=MoleculePreview(self,SimpleNamespace(preferences=preferences,log=self.report))
        self.preview.setMinimumHeight(155);root.addWidget(self.preview,1)
        controls=QVBoxLayout();controls.setSpacing(3)
        row=QHBoxLayout();self.play=studio.primary(QPushButton('▶ Пуск'));self.play.setToolTip('Воспроизвести или приостановить колебания.');self.play.clicked.connect(self.toggle)
        self.arrows=QCheckBox('Векторы');self.arrows.setChecked(True);self.arrows.toggled.connect(self.render)
        reset=QPushButton('Сброс');reset.setToolTip('Остановить анимацию и вернуть исходное положение.');reset.clicked.connect(self.reset)
        row.addWidget(self.play);row.addWidget(reset);row.addWidget(self.arrows);controls.addLayout(row)
        sliders=[]
        for title,attr,lo,hi,value in [('Амплитуда, Å','amplitude',0,200,30),('Множитель векторов','multiplier',0,500,100),('Циклов/с','speed',10,300,100)]:
            control=QSlider(Qt.Orientation.Horizontal);control.setRange(lo,hi);control.setValue(value)
            control.setToolTip(title);setattr(self,attr,control);sliders.append((QLabel(title),control))
            if attr!='speed':control.valueChanged.connect(self.render)
        studio.mode_controls(controls,sliders,100);self.controls=studio.card(controls);root.addWidget(self.controls)
        self.message=QLabel();self.message.setWordWrap(True);root.addWidget(self.message)
        self.timer=QTimer(self);self.timer.setInterval(40);self.timer.timeout.connect(self.animate)
        self.reader=LatestWorker(self);self.reader.ready.connect(self.loaded);self.reader.failed.connect(self.load_failed)
        self.choice.setEnabled(False);self.controls.setEnabled(False)

    def report(self,message):
        self.message.setText(str(message))

    def clear(self):
        self.pause();self.reader.cancel();self.identity=None;self.modes=None;self.result_frequencies=();self.pending_row=None
        with QSignalBlocker(self.choice):self.choice.clear()
        self.choice.setEnabled(False);self.controls.setEnabled(False);self.message.clear()
        self.preview.clear()

    def bind(self,result,identity):
        if identity==self.identity:return
        self.clear();self.identity=identity
        ir=result.get('ir_data') or {};self.result_frequencies=tuple(ir.get('frequencies_cm1',()))
        file=Path(result['folder'])/'normal_modes.npz'
        if file.is_file():
            from fglab_core.normal_modes import load
            self.report('Загрузка колебательных мод…')
            self.reader.submit(lambda cancel:(identity,load(file)))
        elif ir.get('normal_modes_cartesian') is not None:
            # Imported IR results can contain display vectors directly.
            m=result['molecule'];vectors=np.asarray(ir['normal_modes_cartesian'],float)
            if vectors.shape==(len(self.result_frequencies),len(m.elements),3) and np.isfinite(vectors).all():
                self.loaded((identity,dict(elements=m.elements,geometry_a=m.xyz,frequencies_cm1=self.result_frequencies,vectors=vectors)))
            else:self.load_failed('Некорректные векторы колебательных мод.')
        else:
            m=result['molecule'];self.preview.show(Molecule(m.elements,m.xyz.copy(),m.name),preserve_view=False)
            self.report('В результате нет векторов колебательных мод.')

    def load_failed(self,error):
        self.report(error)

    def loaded(self,packet):
        identity,modes=packet
        if identity!=self.identity:return
        frequencies=modes['frequencies_cm1']
        if not len(frequencies):
            self.report('В результате нет колебательных мод.');return
        self.modes=modes;self.phase=0.
        self.preview.show(Molecule(modes['elements'],modes['geometry_a'].copy(),'Колебания'),preserve_view=False)
        # Match the saved order for spectra built from the same normal modes.
        display=self.result_frequencies if len(self.result_frequencies)==len(frequencies) else frequencies
        with QSignalBlocker(self.choice):
            self.choice.addItems([f'{i+1}: {f:.2f} см⁻¹'+(' · мнимая' if f<0 else '') for i,f in enumerate(display)])
            self.choice.setCurrentIndex(-1)
        self.choice.setEnabled(True);self.controls.setEnabled(False)
        if self.pending_row is None:self.report('Выберите моду в таблице или в списке.')
        else:self.select_spectrum_row(self.pending_row)
        if self.isVisible():self.preview.fit_view()

    def select_spectrum_row(self,index):
        self.pending_row=index
        if self.modes is None:return
        frequencies=self.modes['frequencies_cm1']
        if index is None or not 0<=index<len(self.result_frequencies):self.choice.setCurrentIndex(-1)
        elif len(frequencies)==len(self.result_frequencies):self.choice.setCurrentIndex(index)
        else:
            frequency=self.result_frequencies[index];nearest=int(np.argmin(abs(np.asarray(frequencies)-frequency)))
            if np.isclose(frequencies[nearest],frequency,atol=.05,rtol=0):self.choice.setCurrentIndex(nearest)
            else:
                self.choice.setCurrentIndex(-1);self.report('Для выбранной частоты нет сохранённого вектора.')

    def select_mode(self,index):
        self.phase=0.;self.controls.setEnabled(index>=0)
        if index<0:
            self.pause()
            if self.modes is not None:
                self.preview.update_positions(self.modes['geometry_a'])
                self.preview.set_vectors(np.zeros_like(self.modes['geometry_a']),0.)
            self.report('Выберите моду в таблице или в списке.')
        else:self.message.clear();self.render()

    def render(self,*args):
        if self.modes is None or self.choice.currentIndex()<0:return
        vector=self.modes['vectors'][self.choice.currentIndex()];base=self.modes['geometry_a']
        self.preview.update_positions(base+self.amplitude.value()/100*np.sin(self.phase)*vector)
        self.preview.set_vectors(vector,self.multiplier.value()/100 if self.arrows.isChecked() else 0.,origins=base)

    def toggle(self):
        if self.timer.isActive():self.pause()
        elif self.choice.currentIndex()>=0 and self.isVisible():
            self.last=time.monotonic();self.play.setText('Ⅱ Пауза');self.timer.start()

    def pause(self):
        self.timer.stop();self.play.setText('▶ Пуск')

    def reset(self):
        self.pause();self.phase=0.;self.render()

    def animate(self):
        now=time.monotonic();self.phase=(self.phase+2*np.pi*self.speed.value()/100*(now-self.last))%(2*np.pi)
        self.last=now;self.render()

    def showEvent(self,event):
        super().showEvent(event)
        QTimer.singleShot(0,self,self.preview.fit_view)

    def hideEvent(self,event):
        self.pause();super().hideEvent(event)

    def idle(self):return self.reader.idle() and self.preview.idle()
    def shutdown(self):self.pause();self.reader.close();self.preview.dispose()
