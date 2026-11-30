"""NCI/IRI/DORI histogram over saved grids, with local presentation state."""
import numpy as np
from PySide6.QtWidgets import QWidget,QLineEdit
from matplotlib.figure import Figure
from matplotlib.colors import LogNorm
from .plots import ScientificCanvas
from .spectral_tasks import SpectralTask
from .post_studio import row,column,button,caption
from fglab_core.nci_histogram import histogram
from fglab_core.density_properties import FIELDS

def scatter_available(self):
    s=self.summary or {};mode=s.get('mode')
    return bool(s.get('field') in ('rdg','iri','dori') and s.get('overlay')=='signed' and (
        mode=='plane' and 'mapped' in self.packet and 'values' in self.packet or
        mode=='isosurface' and self.folder and all((self.folder/f).is_file() for f in ('mapped.npy','field.npy','domain-mask.npz'))))

def add_page(owner):
    owner.scatter_page=page=QWidget();layout=column(page,(6,5,6,4));bar=row();layout.addLayout(bar)
    for title,attr in [('|sign(λ₂)ρ| ≤','scatter_bound'),('Индикатор ≤','scatter_height')]:
        bar.addWidget(caption(title));value=QLineEdit();value.setFixedWidth(60);setattr(owner,attr,value);bar.addWidget(value)
        value.returnPressed.connect(lambda:owner.refresh_scatter(force=True))
    bar.addStretch();bar.addWidget(button('Обновить',lambda:owner.refresh_scatter(force=True)))
    owner.scatter_status=caption('','subtle');layout.addWidget(owner.scatter_status)
    owner.scatter_figure=Figure(layout='constrained')
    canvas=owner.scatter_canvas=ScientificCanvas(owner.scatter_figure,page);layout.addWidget(canvas,1)
    owner.scatter_task=SpectralTask(page,track=False);owner._scatter_folder=None
    i=owner.views.addTab(page,'Распределение');owner.views.setTabEnabled(i,False);owner.views.setTabVisible(i,False)

def refresh_scatter(self,force=False):
    if self.views.currentWidget() is not self.scatter_page or not self.scatter_available() or self._sampling_preview:return
    folder=self.folder;s=self.summary;values=self.packet;key=s['field'];mode=s['mode']
    if self._scatter_folder==folder and not force:return
    if self._scatter_folder!=folder:
        self.scatter_bound.setText(str(s.get('settings',{}).get('rho_max',.05)))
        self.scatter_height.setText('1' if key=='dori' else '2')
    self._scatter_folder=folder
    try:b,h=(float(v.text().replace(',','.')) for v in (self.scatter_bound,self.scatter_height))
    except ValueError:b=h=0
    if not np.isfinite([b,h]).all() or min(b,h)<=0:
        self.scatter_status.setText('Укажите положительные конечные границы.');return
    self.scatter_status.setText('Чтение сохранённой сетки…')
    def read(cancel):
        if mode=='isosurface':
            from fglab_core.memory_budget import load_npz_array
            x=np.load(folder/'mapped.npy',mmap_mode='r',allow_pickle=False)
            y=np.load(folder/'field.npy',mmap_mode='r',allow_pickle=False)
            valid=load_npz_array(folder/'domain-mask.npz','valid')
        else:x,y,valid=values['mapped'],values['values'],values.get('valid')
        return histogram(x,y,[[-b,b],[0,h]],mask=valid)
    def draw(packet):
        if self.folder!=folder:return
        count,x,y=packet;fig=self.scatter_figure;fig._fglab_result_folder=str(folder);fig.clear()
        ax=fig.add_subplot(111);image=ax.pcolormesh(x,y,np.ma.masked_equal(count.T,0),norm=LogNorm(vmin=1,vmax=max(2,int(count.max()))),cmap='viridis',shading='auto')
        fig.colorbar(image,ax=ax,label='Число узлов сетки');ax.set_xlabel('sign(λ₂)ρ, e/bohr³')
        ax.set_ylabel(FIELDS[key][0]);ax.axvline(0,color='#78888e',lw=.8)
        self.scatter_canvas.draw_idle();self.scatter_status.setText('')
    self.scatter_task.submit(read,draw,lambda e:self.scatter_status.setText(str(e)))

def window(owner):
    if not scatter_available(owner):raise ValueError('Нужна 2D/3D сетка RDG, IRI или DORI с нанесённым sign(λ₂)ρ.')
    owner.views.setCurrentWidget(owner.scatter_page)
    refresh_scatter(owner)
    return owner.scatter_page
