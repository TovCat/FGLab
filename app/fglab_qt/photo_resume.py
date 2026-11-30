"""Resume an existing native DAG; no additional plan approval step."""
import copy
from .auxiliary_dialog import present
from PySide6.QtWidgets import QHBoxLayout,QLabel,QSpinBox,QPushButton
from .photo_tools import PhotoToolDialog
class ResumeDialog(PhotoToolDialog):
    kind='resume'
    def __init__(self,owner,request):
        super().__init__(owner,'Возобновить расчёт',(850,600));self.request=copy.deepcopy(request);self.resources={}
        for key,title in [('cores','Ядра CPU'),('memory_per_core_mb','МБ на ядро (%MaxCore)')]:
            row=QHBoxLayout();row.addWidget(QLabel(title));field=QSpinBox();field.setRange(1,1048576);field.setValue(int(owner.preferences.get(key,request['settings'][key])));self.resources[key]=field;row.addWidget(field);self.root.addLayout(row)
        self.launch=QPushButton('Возобновить совместимые этапы');self.launch.clicked.connect(lambda:self.safe(self.run));self.root.addWidget(self.launch);self.root.addWidget(self.message);self.message.setWordWrap(True);present(self,(455,180),primary=self.launch)
    def run(self):
        if self.owner.server.submission_pending:return
        from fglab_core.task_resources import apply
        data=copy.deepcopy(self.request);data['study']=copy.deepcopy(self.study());data['settings'].update({k:v.value() for k,v in self.resources.items()});data['settings']['output']=str(self.owner.store.root/'results');apply(data['settings']);self.pending=True;self.launch.setEnabled(False);self.owner.submit_operation(data,self)
    def failure(self,error):self.pending=None;self.launch.setEnabled(True);self.message.setText(str(error))
    def done(self,result):self.pending=None;super().done(result)
