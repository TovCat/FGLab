"""Qt precision and reference-value dialogs for real-space analysis."""
import numpy as np
from .auxiliary_dialog import present
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QLineEdit,QPushButton,QGroupBox
from .nci_dialogs import FormDialog
class PrecisionDialog(QDialog):
    def __init__(self,p):
        super().__init__(p);self.setWindowTitle('Точность постпроцессинга');col=QVBoxLayout(self);form=QFormLayout();col.addLayout(form)
        for title,key in [('Показатель IRI, a','iri_exponent'),('Минимум ρ для IRI','iri_rho_floor'),('Минимум ρ, e/bohr³','rho_floor'),('Максимум ρ для NCI','rho_max'),('Добавка D в ELF, a.u.','elf_regularizer'),('Шаг стартов CP, Å','seed_spacing_a'),('Минимум ρ для CP','cp_rho_floor'),('Допуск |∇ρ|, a.u.','gradient_tolerance'),('Итераций поиска CP','cp_maxiter'),('Шаг пути, Å','path_step_a'),('Максимум длины пути, Å','path_length_a'),('Запас области, Å','padding_a')]:
            edit=QLineEdit(str(p.values[key].get()));edit.textEdited.connect(p.values[key].set);p.values[key].changed.connect(edit.setText);form.addRow(title,edit)
        button=QPushButton('Закрыть');button.clicked.connect(self.close);col.addWidget(button)
class AromaticReferences(FormDialog):
    def __init__(self,p):
        from fglab_core.aromaticity import HOMA,FLU
        super().__init__(p,'Эталонные параметры',width=680,height=650);self.page('Параметры');self.references={}
        for title,values,columns in [('HOMA93 · Ropt, Å / α, Å⁻²',HOMA,2),('FLU · reference DI (HF/6-31G*)',FLU,1)]:
            self.forms['Параметры'].addRow(QLabel(title))
            for pair,default in values.items():
                preset=p.population_parameters.get('homa_parameters' if columns==2 else 'flu_references',{}).get(pair,default);preset=preset if columns==2 else [preset]
                line=QHBoxLayout()
                for j,value in enumerate(preset):
                    edit=QLineEdit(str(value));self.references[columns,pair,j]=edit
                    term=('Ropt' if j==0 else 'α') if columns==2 else 'DI'
                    edit.setAccessibleName(pair+' · '+term);line.addWidget(QLabel(term));line.addWidget(edit,1)
                self.forms['Параметры'].addRow(pair,line)
        self.forms['Параметры'].addRow(QLabel('HOMA: doi:10.1021/ci00011a011\nFLU: doi:10.1063/1.1824895'))
        from .auxiliary_dialog import compact_form
        compact_form(self,(500,510))
    def commit(self):
        try:
            self.check_context()
            from fglab_core.aromaticity import HOMA,FLU
            h={key:[float(self.references[2,key,j].text()) for j in range(2)] for key in HOMA};f={key:float(self.references[1,key,0].text()) for key in FLU}
            if not all(np.isfinite(v) and v>0 for values in list(h.values())+[[v] for v in f.values()] for v in values):raise ValueError('Положительные конечные параметры.')
            self.owner.population_parameters={'homa_parameters':h,'flu_references':f};self.accept()
        except Exception as error:self.fail(error)
