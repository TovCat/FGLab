"""Qt experimental spectrum import with explicit columns, units and density conversion."""
from .file_dialogs import get_open_file_name
from pathlib import Path
import csv,numpy as np
from .auxiliary_dialog import present
from PySide6.QtWidgets import QDialog,QVBoxLayout,QFormLayout,QComboBox,QLineEdit,QCheckBox,QLabel,QPushButton,QFileDialog
from .spectral_tasks import SpectralTask
from .message_boxes import MessageBox

def export_figure(win,figure):
    path=QFileDialog.getSaveFileName(win,'Сохранить график','','PNG (*.png);;SVG (*.svg)')[0]
    if path:figure.savefig(path,dpi=200,bbox_inches='tight')

def import_spectrum(win,kind,apply):
    path=get_open_file_name(win,'Импорт спектра','','CSV / TSV / DAT (*.csv *.tsv *.dat *.txt);;Все файлы (*)')[0]
    if not path:return
    task=SpectralTask(win)
    def read(cancel):
        with open(path,encoding='utf-8-sig') as f:
            sample=f.read(8192);f.seek(0)
            try:dialect=csv.Sniffer().sniff(sample,delimiters=',;\t ')
            except csv.Error:dialect=csv.excel
            rows=[];header=[]
            for row in csv.reader(f,dialect):
                if cancel.is_set():return None
                if not row or row[0].startswith('#'):continue
                try:values=[float(v) for v in row if v.strip()]
                except ValueError:header=row;continue
                if len(values)>=2:rows.append(values)
        if not rows or len({len(r) for r in rows})!=1:raise ValueError('Не найдена прямоугольная таблица из ≥2 числовых столбцов.')
        a=np.asarray(rows)
        if not np.isfinite(a).all():raise ValueError('CSV содержит NaN / Inf.')
        return a,header
    def done(packet):
        if packet is not None:
            dialog=SpectrumColumns(win,kind,path,*packet,apply);dialog.show()
    task.submit(read,done,lambda error:MessageBox.warning(win,'Импорт спектра',str(error)))

class SpectrumColumns(QDialog):
    def __init__(self,owner,kind,path,data,header,apply):
        super().__init__(owner);self.kind=kind;self.path=path;self.data=data;self.apply=apply;self.setWindowTitle('Столбцы и единицы спектра');root=QVBoxLayout(self);form=QFormLayout();root.addLayout(form);self.fields={}
        for key,title,value,options in [('x','Столбец X, от 1','1',[str(i+1) for i in range(data.shape[1])]),('y','Столбец Y, от 1','2',[str(i+1) for i in range(data.shape[1])]),('unit','Единица X','mT' if kind=='epr' else 'WN',['mT','T','G'] if kind=='epr' else ['WN','EV','NM']),('shift','Сдвиг X в выбранной единице','0',None)]:
            if options:widget=QComboBox();widget.addItems(options);widget.setCurrentText(value)
            else:widget=QLineEdit(value)
            form.addRow(title,widget);self.fields[key]=widget
        self.normal=QCheckBox('Нормировать на максимум |Y|');self.normal.setChecked(True);root.addWidget(self.normal);self.density=QCheckBox('Y — спектральная плотность (якобиан)');self.density.setVisible(kind!='epr');root.addWidget(self.density);meta=QLabel('; '.join(header));meta.setWordWrap(True);root.addWidget(meta);self.message=QLabel();root.addWidget(self.message);b=QPushButton('Добавить');b.clicked.connect(self.commit);root.addWidget(b)
        if getattr(owner,'_molecule_result_colors',None):
            from . import molecule_result_studio as studio
            studio.primary(b);studio.root_layout(self,root);studio.apply(self)
        else:present(self,(450,325),primary=b)
    def commit(self):
        try:
            f=self.fields;axis=self.data[:,int(f['x'].currentText())-1]+float(f['shift'].text());intensity=self.data[:,int(f['y'].currentText())-1].copy();unit=f['unit'].currentText()
            if self.kind=='epr':axis=axis*{'mT':1,'T':1000,'G':.1}[unit]
            else:
                if np.any(axis<=0):raise ValueError('Спектральная энергия/длина волны должна быть положительной.')
                if unit=='EV':
                    if self.density.isChecked():intensity/=8065.544005
                    axis*=8065.544005
                elif unit=='NM':
                    if self.density.isChecked():intensity*=axis*axis/1e7
                    axis=1e7/axis
            if self.normal.isChecked() and np.max(abs(intensity)):intensity/=np.max(abs(intensity))
            order=np.argsort(axis);self.apply({'x':axis[order],'y':intensity[order],'label':Path(self.path).name,'normalized':self.normal.isChecked(),'density':self.density.isChecked(),'source_unit':unit,'shift':float(f['shift'].text())});self.accept();self.deleteLater()
        except (ValueError,IndexError) as error:self.message.setText(str(error))
