"""The original 3D editor SMILES dialog and append/replace choice."""
from .auxiliary_dialog import present
from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QLineEdit,QCheckBox,QPushButton

class SmilesDialog(QDialog):
    def __init__(self,editor):
        super().__init__(editor);self.setWindowTitle('Построить из SMILES');self.setModal(True);self.resize(470,160)
        layout=QVBoxLayout(self);layout.setContentsMargins(12,12,12,12);layout.addWidget(QLabel('SMILES'))
        self.value=QLineEdit('c1ccsc1');layout.addWidget(self.value);self.replace=QCheckBox('Заменить структуру');self.replace.setChecked(editor.replace_smiles);layout.addWidget(self.replace)
        button=QPushButton('Построить 3D');button.clicked.connect(self.accept);layout.addWidget(button);self.value.returnPressed.connect(self.accept);self.value.setFocus();present(self,(410,150),primary=button)
