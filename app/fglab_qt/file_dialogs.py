"""Theme-aware open dialog shared by the application workspaces."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor,QPalette
from PySide6.QtWidgets import QApplication,QDialog,QFileDialog,QDialogButtonBox,QComboBox,QLineEdit,QToolButton

from fglab_core.gui_themes import palette
from .molecule_result_studio import preferences


def project_name(value):
    name=str(value).strip()
    devices={'CON','PRN','AUX','NUL','CONIN$','CONOUT$'}|{f'{prefix}{i}' for prefix in ('COM','LPT') for i in '123456789¹²³'}
    if (not name or name.endswith('.') or any(ord(c)<32 or c in '<>:"/\\|?*' for c in name)
            or name.split('.')[0].rstrip().upper() in devices):
        raise ValueError('Введите допустимое название папки проекта.')
    return name


class ProjectSaveDialog(QFileDialog):
    destination=None

    def accept(self):
        from .message_boxes import MessageBox
        entry=self.findChild(QLineEdit,'fileNameEdit')
        try:
            name=project_name(entry.text())
            path=Path(self.directory().absolutePath())/name
            if path.exists() or path.is_symlink():
                raise ValueError('Папка с таким названием уже существует.')
        except ValueError as error:
            MessageBox.warning(self,self.windowTitle(),str(error));return
        self.destination=path
        QDialog.accept(self)


def open_dialog(parent,title,initial='',filters='',*,save_project=False,save_file=False):
    # Set the option before any other configuration: use the same themed
    # widgets on Windows and Linux, independent of the OS file-dialog palette.
    saving=save_project or save_file
    dialog=(ProjectSaveDialog if save_project else QFileDialog)(parent)
    dialog.setOption(QFileDialog.Option.DontUseNativeDialog,True)
    dialog.setWindowTitle(title);dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave if saving else QFileDialog.AcceptMode.AcceptOpen)
    dialog.setFileMode(QFileDialog.FileMode.AnyFile if saving else QFileDialog.FileMode.ExistingFile)
    if filters:dialog.setNameFilters(filters.split(';;'))
    if initial:
        target=Path(initial)
        if target.is_dir():dialog.setDirectory(str(target))
        else:
            dialog.setDirectory(str(target.parent))
            dialog.selectFile(target.name)
            entry=dialog.findChild(QLineEdit,'fileNameEdit')
            if entry is not None and not entry.text():entry.setText(target.name)
    dialog.setLabelText(QFileDialog.DialogLabel.FileName,'Название проекта:' if save_project else 'Имя файла:')
    dialog.setLabelText(QFileDialog.DialogLabel.FileType,'Тип файлов:')
    dialog.setLabelText(QFileDialog.DialogLabel.LookIn,'Папка:')
    dialog.setLabelText(QFileDialog.DialogLabel.Accept,'Сохранить' if saving else 'Открыть')
    dialog.setLabelText(QFileDialog.DialogLabel.Reject,'Отмена')

    p=palette(preferences(parent) if parent else {})
    v=QPalette(dialog.palette())
    for role,key in (('Window','shell'),('Base','raised'),('AlternateBase','panel'),('Button','raised'),('WindowText','ink'),('Text','ink'),('ButtonText','ink'),('Highlight','selected'),('HighlightedText','ink'),('Mid','outline')):
        v.setColor(getattr(QPalette.ColorRole,role),QColor(p[key]))
    for role in ('WindowText','Text','ButtonText'):
        v.setColor(QPalette.ColorGroup.Disabled,getattr(QPalette.ColorRole,role),QColor(p['disabled']))
    dialog.setPalette(v)
    dialog.setStyleSheet(f"""
    QFileDialog {{background:{p['shell']};color:{p['ink']};}}
    QLabel {{color:{p['muted']};}}
    QTreeView,QListView {{background:{p['panel']};color:{p['ink']};alternate-background-color:{p['raised']};border:1px solid {p['outline']};border-radius:5px;selection-background-color:{p['selected']};selection-color:{p['ink']};}}
    QHeaderView {{background:{p['raised']};color:{p['muted']};border:0;}}
    QHeaderView::section {{background:{p['raised']};color:{p['muted']};padding:4px 6px;border:0;border-bottom:1px solid {p['outline']};}}
    QLineEdit,QPushButton,QToolButton {{color:{p['ink']};background:{p['raised']};border:1px solid {p['outline']};border-radius:6px;padding:3px 7px;min-height:22px;}}
    QToolButton {{padding:3px;}}
    QScrollBar:vertical {{width:10px;margin:0;background:{p['panel']};}}
    QScrollBar:horizontal {{height:10px;margin:0;background:{p['panel']};}}
    QScrollBar::handle {{background:{p['muted']};border-radius:4px;min-width:20px;min-height:20px;}}
    QScrollBar::add-page,QScrollBar::sub-page,QAbstractScrollArea::corner {{background:{p['panel']};}}
    QScrollBar::add-line,QScrollBar::sub-line {{width:0;height:0;}}
    QPushButton:hover,QToolButton:hover {{background:{p['hover']};border-color:{p['accent']};}}
    QToolButton:checked {{background:{p['selected']};border-color:{p['accent']};}}
    QLineEdit:focus,QPushButton:focus,QToolButton:focus {{border-color:{p['accent']};}}
    QPushButton:disabled,QToolButton:disabled {{color:{p['disabled']};background:{p['panel']};border:1px dashed {p['outline']};}}
    QPushButton[openPrimary="true"]:enabled {{background:{p['accent']};color:{p['accentInk']};border-color:{p['accent']};}}
    """)
    buttons=dialog.findChild(QDialogButtonBox)
    primary=buttons.button(QDialogButtonBox.StandardButton.Save if saving else QDialogButtonBox.StandardButton.Open) if buttons else None
    if primary:primary.setProperty('openPrimary',True)
    if save_project:
        from PySide6.QtWidgets import QLabel
        for cls,name in ((QComboBox,'fileTypeCombo'),(QLabel,'fileTypeLabel')):
            control=dialog.findChild(cls,name)
            if control:control.hide()
    from .icons import icon
    for name,key in {'backButton':'undo','forwardButton':'redo','toParentButton':'work:up-folder',
                     'newFolderButton':'work:new-folder','listModeButton':'work:list','detailModeButton':'work:table'}.items():
        button=dialog.findChild(QToolButton,name)
        if button:button.setIcon(icon(key,p['ink'],16,dialog.devicePixelRatioF()))
    from .combo_style import bind
    dialog._studio_combo_colors=dict(paper=p['raised'],panel=p['panel'],ink=p['ink'],dim=p['disabled'],
                                     accent=p['accent'],border=p['outline'],hover=p['hover'],selected=p['selected'])
    for combo in dialog.findChildren(QComboBox):bind(combo,QApplication.instance(),p)
    screen=dialog.screen().availableGeometry()
    dialog.resize(min(800,screen.width()-32),min(500,screen.height()-52))
    return dialog


def get_open_file_name(parent,title,initial='',filters=''):
    dialog=open_dialog(parent,title,initial,filters)
    try:
        if dialog.exec()==QDialog.DialogCode.Accepted:
            paths=dialog.selectedFiles()
            if paths:return paths[0],dialog.selectedNameFilter()
        return '',''
    finally:dialog.deleteLater()


def get_project_destination(parent,initial,name=''):
    dialog=open_dialog(parent,'Сохранить проект как',initial,save_project=True)
    if name:dialog.selectFile(name)
    try:
        return dialog.destination if dialog.exec()==QDialog.DialogCode.Accepted else None
    finally:dialog.deleteLater()

def get_save_file_name(parent,title,initial='',filters=''):
    dialog=open_dialog(parent,title,initial,filters,save_file=True)
    def suffix(name_filter):
        import re
        ext=re.search(r'\*\.([A-Za-z0-9]+)',name_filter)
        dialog.setDefaultSuffix(ext[1] if ext else '')
    suffix(dialog.selectedNameFilter());dialog.filterSelected.connect(suffix)
    try:
        if dialog.exec()==QDialog.DialogCode.Accepted:
            paths=dialog.selectedFiles()
            if paths:return paths[0],dialog.selectedNameFilter()
        return '',''
    finally:dialog.deleteLater()
