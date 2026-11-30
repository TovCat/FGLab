"""One publication profile shared by single and batch export."""
from dataclasses import asdict

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox,QFileDialog,QHBoxLayout,QInputDialog,QPushButton,QWidget
from fglab_core.plot_export import Publication
from fglab_core.plot_recipes import read_json,write_json

FORMATS=('PNG','SVG','PDF','TIFF')


def validate_profile(value):
    if (not isinstance(value,dict) or set(value)!={'format','version','name','publication','image_format'} or
            value['format']!='FGLab-ExportProfile' or type(value['version']) is not int or value['version']!=1 or
            not isinstance(value['name'],str) or not 1<=len(value['name'])<=100 or value['image_format'] not in FORMATS or
            not isinstance(value['publication'],dict) or
            set(value['publication'])!=set(Publication.__dataclass_fields__)):
        raise ValueError('Некорректный профиль экспорта.')
    options=value['publication']
    if (type(options['dpi']) is not int or
            any(type(options[key]) is not bool for key in ('crop','transparent')) or
            any(type(options[key]) not in (int,float) for key in ('width_mm','height_mm','margin_mm'))):
        raise ValueError('Проверьте типы параметров профиля.')
    return Publication(**options)


class ProfilePicker(QWidget):
    applied=Signal(object,str)

    def __init__(self,parent,get_settings,get_format):
        super().__init__(parent)
        self.get_settings,self.get_format=get_settings,get_format
        row=QHBoxLayout(self)
        row.setContentsMargins(0,0,0,0)
        self.choices=QComboBox()
        self.choices.setAccessibleName('Профиль экспорта')
        self.choices.addItem('Профиль размера…',None)
        for name,w,h in (('Одна колонка · 85 × 60 мм',85,60),('Две колонки · 178 × 120 мм',178,120),
                         ('Квадрат · 180 × 180 мм',180,180)):
            self.choices.addItem(name,asdict(Publication(w,h,300)))
        self.choices.activated.connect(self.select)
        row.addWidget(self.choices,1)
        for label,handler in (('Открыть профиль…',self.load),('Сохранить профиль…',self.save)):
            button=QPushButton(label)
            button.clicked.connect(handler)
            row.addWidget(button)

    def select(self,index):
        data=self.choices.itemData(index)
        if data:
            self.applied.emit(Publication(**data),self.get_format())

    def load(self):
        path,_=QFileDialog.getOpenFileName(self,'Открыть профиль','','Профиль (*.json)')
        if path:
            try:
                value=read_json(path)
                settings=validate_profile(value)
                self.applied.emit(settings,value['image_format'])
            except (OSError,ValueError) as error:
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.warning(self,'Профиль экспорта',str(error))

    def save(self):
        from PySide6.QtWidgets import QMessageBox
        try:
            settings=self.get_settings()
            name,ok=QInputDialog.getText(self,'Имя профиля','Название',text='Публикация')
            if not ok:
                return
            value=dict(format='FGLab-ExportProfile',version=1,name=name.strip(),
                       publication=asdict(settings),image_format=self.get_format())
            validate_profile(value)
            path,_=QFileDialog.getSaveFileName(self,'Сохранить профиль','Публикация.fglabexport.json','JSON (*.json)')
            if path:
                write_json(path,value)
        except (OSError,ValueError) as error:
            QMessageBox.warning(self,'Профиль экспорта',str(error))
