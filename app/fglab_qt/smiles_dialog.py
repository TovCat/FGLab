"""Single themed SMILES form for the 2D and 3D editors."""
from PySide6.QtWidgets import QDialog,QLineEdit,QCheckBox
from . import compact_dialog as compact

class SmilesDialog(QDialog):
    def __init__(self,editor,*,geometry=True,title=None,accept_text=None):
        super().__init__(editor)
        self.setWindowTitle(title or ('Построить 3D из SMILES' if geometry else 'Импорт SMILES'))
        self.setModal(True)
        root,body=compact.body(self,scroll=False)
        group=compact.group('Химическая структура');body.addWidget(group)
        self.value=QLineEdit();self.value.setPlaceholderText('Например: c1ccccc1')
        self.value.setAccessibleName('SMILES');group.layout().addWidget(self.value)
        self.replace=QCheckBox('Заменить текущую структуру')
        self.replace.setChecked(getattr(editor,'replace_smiles',False));self.replace.setVisible(geometry)
        if geometry:group.layout().addWidget(self.replace)
        self.submit,_=compact.footer(self,root,apply=self.accept,apply_text=accept_text or ('Построить 3D' if geometry else 'Импортировать'))
        self.submit.setEnabled(False);self.value.textChanged.connect(lambda text:self.submit.setEnabled(bool(text.strip())))
        self.value.returnPressed.connect(self.submit.click)
        compact.fit(self,460);self.value.setFocus()
    def textValue(self):return self.value.text()
    def setOkButtonText(self,text):self.submit.setText(text)
