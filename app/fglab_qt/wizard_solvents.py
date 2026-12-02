"""Model-aware native solvent picker and per-user recent menu."""
from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QDialog, QComboBox
from fglab_core.molecule_settings import SOLVENTS
from fglab_core.orca_solvents import choices, resolve, normalize
from .wizard_widgets import SuggestionEntry
from .message_boxes import MessageBox
from . import wizard_studio as studio

OTHER='@choose-solvent'

def recent(model):
    from fglab_core.preferences import load
    result=[]
    for name in load()[0].get('solvent_recent',[]):
        try:result.append(resolve(name,model)[0])
        except ValueError:pass
    return tuple(dict.fromkeys(result))

def remember(name):
    from fglab_core.preferences import load,save
    prefs=load()[0];prefs['solvent_recent']=[name,*[n for n in prefs.get('solvent_recent',[]) if normalize(n)!=normalize(name)]][:12]
    save(prefs,apply_graphics=False)

class SolventCombo(QComboBox):
    def fill(self,current,model):
        if getattr(self,'_filled',None)==(current,model):return
        self._filled=(current,model)
        with QSignalBlocker(self):
            self.clear();self.addItem(SOLVENTS['gas'],'gas')
            seen=set()
            for name in (*recent(model),*(n for n in SOLVENTS if n!='gas')):
                try:canonical=resolve(name,model)[0]
                except ValueError:continue
                if canonical in seen or len(seen)>=len(SOLVENTS)-1:continue
                seen.add(canonical);self.addItem(SOLVENTS.get(name,name),name)
            index=self.findData(current)
            if index<0 and current:
                try:
                    canonical=resolve(current,model)[0]
                    index=next((i for i in range(1,self.count()) if resolve(self.itemData(i),model)[0]==canonical),-1)
                except ValueError:pass
                if index<0:
                    index=self.count();self.addItem(SOLVENTS.get(current,current),current)
            self.addItem('Другой…',OTHER)
            self.setCurrentIndex(max(0,index))

class SolventPicker(QDialog):
    def __init__(self,parent,model,initial):
        super().__init__(parent.window())
        self.model=model;self.value=None
        self.setWindowTitle('Растворитель ORCA')
        self.setObjectName('moleculeWizard')
        root=studio.column(self,(15,13,15,12));studio.heading(root,'Другой растворитель')
        self.field=SuggestionEntry(choices(model),studio=True)
        self.field.entry.setPlaceholderText('Введите название из каталога ORCA')
        self.field.entry.setAccessibleName('Растворитель ORCA')
        if initial not in SOLVENTS:self.field.set_value(initial)
        root.addWidget(self.field);root.addStretch()
        from PySide6.QtWidgets import QHBoxLayout
        row=QHBoxLayout();row.addStretch()
        row.addWidget(studio.button('Отмена',action=self.reject));row.addWidget(studio.button('Выбрать','primary',self.apply));root.addLayout(row)
        self.field.entry.returnPressed.connect(self.apply)
        from .molecule_result_studio import preferences
        owner=parent.window()
        self._wizard_colors=studio.apply_studio(self,preferences(getattr(owner,'host',None) or parent))
        self.resize(540,198);self.field.entry.setFocus()
    def apply(self):
        try:
            choice=resolve(self.field.entry.text(),self.model)
            if choice[0]=='gas':raise ValueError('Газовая фаза выбирается в основном списке.')
        except ValueError as exc:
            MessageBox.warning(self,'Растворитель ORCA',str(exc));return
        self.value=choice[0]
        try:remember(self.value)
        except OSError as exc:MessageBox.warning(self,'Недавние растворители',str(exc))
        self.accept()
