"""Inline polymer recipe controls; all changes use the existing validators/history."""
import copy
from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QWidget,QVBoxLayout,QFormLayout,QComboBox,QDoubleSpinBox,QLineEdit,QPushButton,QSpinBox,QCheckBox

PREPARATIONS={'none':'Без подготовки','MMFF94s':'MMFF94s','MMFF94':'MMFF94','UFF':'UFF','gfn-ff':'GFN-FF · ORCA','native-gfn2-xtb':'GFN2-xTB · ORCA','native-spgfn2-xtb':'SP → GFN2-xTB · ORCA'}

class RecipeControls(QWidget):
    def __init__(self,p):
        super().__init__();self.p=p;form=QFormLayout(self);form.setContentsMargins(0,0,0,0);form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows);self.fields={}
        for key,label,choices in [('head','Атом A · ID',None),('tail','Атом B · ID',None),('bond_order','Кратность',{1:'1',2:'2',3:'3'}),('length_a','Длина, Å',None),('torsion_deg','Торсион, °',None),('head_cap','Конец A',{'source':'Исходная','H':'Водород'}),('head_leaving','Уходящие A',None),('tail_cap','Конец B',{'source':'Исходная','H':'Водород'}),('tail_leaving','Уходящие B',None)]:
            w=QComboBox() if choices else QLineEdit();w.setMinimumWidth(0);w.setAccessibleName(label);w.setToolTip('Номера уходящих атомов через пробел; пусто — автоматический выбор явных H.' if key.endswith('leaving') else label)
            if choices:
                for value,title in choices.items():w.addItem(title,value)
                w.activated.connect(lambda _,k=key:self.commit(k))
            else:
                if key.endswith('leaving'):w.setPlaceholderText('Авто · явные H')
                w.editingFinished.connect(lambda k=key:self.commit(k))
            self.fields[key]=w;form.addRow(label,w)
    def refresh(self):
        defaults={'bond_order':1,'length_a':1.47,'torsion_deg':180.,'head_cap':'source','tail_cap':'source'}
        self.setEnabled(bool(self.p.repeat))
        for key,w in self.fields.items():
            value=self.p.rule.get(key,defaults.get(key))
            with QSignalBlocker(w):
                if isinstance(w,QComboBox):w.setCurrentIndex(w.findData(value))
                elif key.endswith('leaving'):w.setText(' '.join(map(str,value)) if value is not None else '')
                else:w.setText(f'{value:g}' if isinstance(value,(int,float)) else str(value))
    def commit(self,key):
        def run():
            w=self.fields[key]
            if isinstance(w,QComboBox):value=w.currentData()
            elif key.endswith('leaving'):value=[int(x) for x in w.text().replace(',',' ').split()] if w.text().strip() else None
            elif key in ('head','tail'):value=int(w.text())
            else:value=float(w.text().replace(',','.'))
            self.p.edit_rule(**{key:value})
        self.p.safe(run);self.refresh()

class LinkControls(QWidget):
    def __init__(self,p):
        super().__init__();self.p=p;self._sync=False;form=QFormLayout(self);form.setContentsMargins(0,0,0,0);form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.which=QSpinBox();self.which.setMinimum(1);self.which.setToolTip('Выберите пару соседних звеньев.')
        self.angle=QDoubleSpinBox();self.angle.setRange(-180,180);self.angle.setDecimals(6);self.angle.setKeyboardTracking(False);self.angle.setToolTip('Изменить торсион выбранной межзвенной связи.')
        self.all=QCheckBox('Все межзвенные связи');self.all.setToolTip('Применить угол ко всем межзвенным связям текущего олигомера.')
        form.addRow('Связь между звеньями',self.which);form.addRow('Торсион, °',self.angle);form.addRow(self.all)
        self.which.valueChanged.connect(self.refresh);self.angle.editingFinished.connect(self.apply)
    def refresh(self,*_):
        links=(self.p.meta or {}).get('links') or [];self.setVisible(bool(links))
        if not links:return
        self._sync=True
        with QSignalBlocker(self.which):self.which.setMaximum(len(links))
        with QSignalBlocker(self.angle):self.angle.setValue(float(self.p.meta['torsions_deg'][self.which.value()-1]))
        self._sync=False
    def apply(self):
        if self._sync or not self.p.meta:return
        def run():
            from fglab_core.polymer_geometry import twist
            m=self.p.current.copy();meta=copy.deepcopy(self.p.meta)
            for i in range(len(meta['links'])) if self.all.isChecked() else [self.which.value()-1]:m,meta=twist(m,meta,i,self.angle.value())
            if m.signature()!=self.p.current.signature():self.p.persist_edit(m,meta)
        self.p.safe(run);self.refresh()
