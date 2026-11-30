"""Opt-in presentation of small tools. Style lazy windows on their first Show."""
from PySide6.QtCore import QEvent,QObject

class _OnShow(QObject):
    def eventFilter(self,win,event):
        if event.type()==QEvent.Type.Show:
            from .molecule_result_studio import apply
            apply(win)
            win.removeEventFilter(self)  # ThemeOnShow now handles subsequent shows.
        return False

def present(win,size=None,primary=None):
    if win.property('auxiliaryStudio'):return
    win.setProperty('auxiliaryStudio',True)
    if primary is not None:primary.setProperty('resultAction','primary')
    if size:
        screen=win.screen().availableGeometry()
        win.resize(min(size[0],screen.width()-24),min(size[1],screen.height()-52))
    layout=win.layout()
    if layout:
        layout.setContentsMargins(10,9,10,9);layout.setSpacing(7)
    # No tree walk, synchronous polish, scene preparation or theme lookup at startup.
    win._aux_show=_OnShow(win);win.installEventFilter(win._aux_show)

def shell_colors(prefs):
    from fglab_core.gui_themes import palette
    p=palette(prefs)
    return dict(bg=p['shell'],paper=p['raised'],panel=p['panel'],ink=p['ink'],muted=p['muted'],
        rule=p['outline'],border=p['outline'],hover=p['hover'],selected=p['selected'],accent=p['accent'],
        action=p['accent'],actionInk=p['accentInk'],dim=p['disabled'],ok=p['good'],warn=p['ink'],
        warnBg=p['raised'],warnRule=p['outline'],scroll=p['muted'])

def extra_rules(c,arrows):
    # Select only locally marked controls. Embedded canvases and other windows own their paint.
    tag='[moleculeResultControl="true"]'
    return f"""
    QAbstractSpinBox{tag} {{background:{c['paper']};color:{c['ink']};border:1px solid {c['border']};border-radius:6px;min-height:29px;padding:0 20px 0 7px;}}
    QAbstractSpinBox{tag}:focus {{border-color:{c['accent']};}}
    QAbstractSpinBox{tag}:disabled {{color:{c['dim']};background:{c['panel']};}}
    QAbstractSpinBox{tag}::up-button,QAbstractSpinBox{tag}::down-button {{width:17px;border:0;background:{c['panel']};}}
    QAbstractSpinBox{tag}::up-arrow {{image:url("{arrows['up']}");width:10px;height:10px;}}
    QAbstractSpinBox{tag}::down-arrow {{image:url("{arrows['down']}");width:10px;height:10px;}}
    QRadioButton{tag} {{color:{c['ink']};spacing:6px;}}
    QRadioButton{tag}::indicator {{width:12px;height:12px;border:1px solid {c['muted']};border-radius:7px;background:{c['paper']};}}
    QRadioButton{tag}::indicator:checked {{background:{c['accent']};border:3px solid {c['border']};width:8px;height:8px;}}
    QCheckBox{tag}::indicator:disabled,QRadioButton{tag}::indicator:disabled {{border-color:{c['border']};background:{c['panel']};}}
    QCheckBox{tag}::indicator:disabled:checked,QRadioButton{tag}::indicator:disabled:checked {{background:{c['dim']};}}
    QCheckBox{tag}:hover,QRadioButton{tag}:focus {{color:{c['accent']};}}
    QPushButton{tag}:disabled {{background:{c['panel']};color:{c['dim']};border:1px dashed {c['border']};}}
    QTreeView{tag}::item,QListView{tag}::item {{padding:3px 5px;min-height:20px;}}
    QPlainTextEdit{tag},QTextBrowser{tag} {{padding:5px;}}
    QTabBar{tag}::tab {{margin:0;padding:6px 9px;}}
    QToolTip {{background:{c['panel']};color:{c['ink']};border:1px solid {c['border']};padding:4px;}}
    """

def compact_form(dialog,size):
    """Compact a single-page FormDialog in place; preserve fields and buttons."""
    from PySide6.QtWidgets import QLabel,QFormLayout,QSizePolicy
    dialog.findChild(QLabel,'nciDialogHead').hide()
    dialog.tabs.tabBar().hide()
    for form in dialog.forms.values():
        form.setHorizontalSpacing(10);form.setVerticalSpacing(6)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        card=form.parentWidget().parentWidget()
        heading=card.layout().itemAt(0).widget()
        if isinstance(heading,QLabel):heading.hide()
        card.layout().setContentsMargins(4,3,4,3);card.layout().setSpacing(0)
        card.parentWidget().layout().setContentsMargins(3,2,3,2)
    for field in dialog.fields.values():
        field.setMinimumWidth(0);field.setMaximumWidth(16777215);field.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
    for row in dialog.rows.values():
        line=row.layout()
        if line.count()>1 and line.itemAt(0).spacerItem():line.takeAt(0)
    dialog.footer.parentWidget().setFixedHeight(43);dialog.footer.setContentsMargins(0,4,0,0)
    dialog.setMinimumSize(330,145);present(dialog,size,primary=dialog.apply)
