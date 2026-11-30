"""Paper/teal presentation, opt-in on the roots of Molecule result tools."""
from .control_states import paper_disabled
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (QApplication,QComboBox,QFrame,QHBoxLayout,
    QLabel,QMenu,QPushButton,QSizePolicy,QWidget)
from fglab_core.gui_themes import palette
from .theme_binding import style
from .theme_assets import control_arrows


def preferences(widget):
    owner=widget
    while owner is not None:
        if hasattr(owner,'preferences'):return owner.preferences
        owner=owner.parentWidget()
    return {}


def colors(prefs):
    p=palette(prefs)
    if p['paperWorkbench'] or (prefs.get('gui_theme')=='teal' and prefs.get('gui_light_panels',True)):
        return dict(bg='#f4f6f3',paper='#ffffff',panel='#f9fbfa',ink='#253942',muted='#516972',
                    rule='#dce6e2',border='#cbd9d5',hover='#ebf4f1',selected='#e3f2ef',
                    accent='#176e79',action='#346c76',actionInk='#f4fffc',dim='#708387',
                    ok='#1a665d',warn='#735228',warnBg='#fcf5e8',warnRule='#e8d7b6',scroll='#b5c9c4')
    return dict(bg=p['shell'],paper=p['studioField'],panel=p['panel'],ink=p['ink'],muted=p['muted'],
                rule=p['outline'],border=p['studioFieldBorder'],hover=p['hover'],selected=p['selected'],
                accent=p['accent'],action=p['action'],actionInk=p['actionInk'],dim=p['disabled'],
                ok=p['accent'],warn=p['ink'],warnBg=p['raised'],warnRule=p['outline'],scroll=p['disabled'])


class ThemeOnShow(QObject):
    def eventFilter(self,watched,event):
        if event.type()==QEvent.Type.Show:apply(watched)
        return False


def apply(root, prefs=None):
    """Apply to one result root; never installs an application stylesheet."""
    prefs=preferences(root) if prefs is None else prefs
    auxiliary=bool(root.property('auxiliaryStudio'))
    if auxiliary:
        from .auxiliary_dialog import shell_colors
        c=shell_colors(prefs)
    else:c=colors(prefs)
    if getattr(root,'_molecule_result_colors',None)==c:return
    controls=list(local_controls(root,auxiliary=auxiliary))
    for control in controls:control.setProperty('moleculeResultControl',True)
    root._molecule_result_colors=c
    if not hasattr(root,'_molecule_result_theme'):
        root._molecule_result_theme=ThemeOnShow(root);root.installEventFilter(root._molecule_result_theme)
        root.setProperty('moleculeResultStudio',True)
    p=QPalette(root.palette())
    for role,key in ((p.ColorRole.Window,'bg'),(p.ColorRole.Base,'paper'),(p.ColorRole.AlternateBase,'panel'),
                     (p.ColorRole.WindowText,'ink'),(p.ColorRole.Text,'ink'),(p.ColorRole.Button,'paper'),
                     (p.ColorRole.ButtonText,'ink'),(p.ColorRole.Highlight,'selected'),(p.ColorRole.HighlightedText,'ink')):
        p.setColor(role,QColor(c[key]))
    for role,key in ((p.ColorRole.Light,'hover'),(p.ColorRole.Dark,'selected'),(p.ColorRole.Mid,'border'),(p.ColorRole.Link,'accent'),(p.ColorRole.LinkVisited,'dim')):
        p.setColor(role,QColor(c[key]))
    for role in (p.ColorRole.WindowText,p.ColorRole.Text,p.ColorRole.ButtonText):
        p.setColor(p.ColorGroup.Disabled,role,QColor(c['dim']))
    root.setPalette(p)
    for menu in (w for w in controls if isinstance(w,QMenu)):menu.setPalette(p)
    arrows=control_arrows(QApplication.instance(),c['muted'],c['dim'])
    extra=''
    if auxiliary:
        from .auxiliary_dialog import extra_rules
        extra=extra_rules(c,arrows)
    style(root,f'''
      QWidget[moleculeResultStudio="true"] {{background:{c['bg']};color:{c['ink']};}}
      QWidget[moleculeResultControl="true"][resultCard="true"] {{background:{c['panel']};border:1px solid {c['rule']};border-radius:7px;}}
      QLabel[moleculeResultControl="true"] {{color:{c['muted']};background:transparent;}}
      QLabel[moleculeResultControl="true"][resultWarning="true"] {{color:{c['warn']};background:{c['warnBg']};border:1px solid {c['warnRule']};border-radius:6px;padding:6px 8px;}}
      QPushButton[moleculeResultControl="true"],QComboBox[moleculeResultControl="true"],QLineEdit[moleculeResultControl="true"] {{background:{c['paper']};color:{c['ink']};border:1px solid {c['border']};border-radius:6px;min-height:29px;padding:0 8px;}}
      QPushButton[moleculeResultControl="true"]:checked,QPushButton[moleculeResultControl="true"]:pressed {{background:{c['selected']};color:{c['ink']};border-color:{c['accent']};}}
      QPushButton[moleculeResultControl="true"]:hover,QComboBox[moleculeResultControl="true"]:hover {{background:{c['hover']};}}
      QPushButton[moleculeResultControl="true"]:focus,QComboBox[moleculeResultControl="true"]:focus,QLineEdit[moleculeResultControl="true"]:focus {{border-color:{c['accent']};}}
      QPushButton[moleculeResultControl="true"]:disabled,QComboBox[moleculeResultControl="true"]:disabled,QLineEdit[moleculeResultControl="true"]:disabled,QCheckBox[moleculeResultControl="true"]:disabled {{color:{c['dim']};}}
      QPushButton[moleculeResultControl="true"][resultAction="primary"] {{background:{c['action']};color:{c['actionInk']};border-color:{c['accent']};font-weight:650;}}
      QPushButton[moleculeResultControl="true"][resultAction="primary"]:hover {{background:{c['accent']};}}
      QPushButton[moleculeResultControl="true"][resultAction="primary"]:disabled {{background:{c['panel']};color:{c['dim']};border-color:{c['rule']};}}
      QPushButton[moleculeResultControl="true"][resultIcon="true"] {{padding:0;}}
      QComboBox[moleculeResultControl="true"] {{padding-right:23px;combobox-popup:0;}}
      QComboBox[moleculeResultControl="true"]::drop-down {{subcontrol-origin:padding;subcontrol-position:top right;width:20px;border:0;}}
      QComboBox[moleculeResultControl="true"]::down-arrow {{image:url("{arrows['down']}");width:12px;height:12px;}}
      QComboBox[moleculeResultControl="true"]::down-arrow:disabled {{image:url("{arrows['down_disabled']}");}}
      QCheckBox[moleculeResultControl="true"] {{color:{c['ink']};spacing:5px;}}
      QCheckBox[moleculeResultControl="true"]::indicator {{width:13px;height:13px;border:1px solid {c['border']};border-radius:3px;background:{c['paper']};}}
      QCheckBox[moleculeResultControl="true"]::indicator:checked {{border:3px solid {c['paper']};width:9px;height:9px;background:{c['accent']};}}
      QCheckBox[moleculeResultControl="true"]:focus {{color:{c['accent']};}}
      QTabWidget[moleculeResultControl="true"]::pane {{border:0;border-top:1px solid {c['rule']};background:transparent;}}
      QTabBar[moleculeResultControl="true"]::tab {{color:{c['muted']};background:transparent;border:0;border-bottom:2px solid transparent;padding:7px 10px;}}
      QTabBar[moleculeResultControl="true"]::tab:selected {{border-bottom-color:{c['accent']};color:{c['accent']};font-weight:650;}}
      QTabBar[moleculeResultControl="true"]::tab:hover:!disabled {{background:{c['hover']};}}
      QTabBar[moleculeResultControl="true"]::tab:disabled {{color:{c['dim']};}}
      QTableView[moleculeResultControl="true"],QTreeView[moleculeResultControl="true"],QListView[moleculeResultControl="true"],QTextEdit[moleculeResultControl="true"],QPlainTextEdit[moleculeResultControl="true"] {{background:{c['paper']};alternate-background-color:{c['panel']};color:{c['ink']};border:1px solid {c['rule']};border-radius:6px;gridline-color:{c['rule']};selection-background-color:{c['selected']};selection-color:{c['ink']};}}
      QTableView[moleculeResultControl="true"]::item:selected,QTreeView[moleculeResultControl="true"]::item:selected,QListView[moleculeResultControl="true"]::item:selected {{color:{c['ink']};background:{c['selected']};}}
      QHeaderView[moleculeResultControl="true"] {{background:{c['panel']};color:{c['muted']};border:0;}}
      QHeaderView[moleculeResultControl="true"]::section {{background:{c['panel']};color:{c['muted']};padding:4px 7px;border:0;border-bottom:1px solid {c['rule']};font-weight:650;}}
      QTableView[moleculeResultControl="true"] QTableCornerButton::section {{background:{c['panel']};border:0;border-bottom:1px solid {c['rule']};}}
      QSlider[moleculeResultControl="true"]::groove:horizontal {{height:4px;border-radius:2px;background:{c['border']};}}
      QSlider[moleculeResultControl="true"]::sub-page:horizontal {{height:4px;border-radius:2px;background:{c['accent']};}}
      QSlider[moleculeResultControl="true"]::handle:horizontal {{width:12px;height:12px;margin:-5px 0;background:{c['paper']};border:1px solid {c['accent']};border-radius:6px;}}
      QSlider[moleculeResultControl="true"]::handle:horizontal:hover,QSlider[moleculeResultControl="true"]::handle:horizontal:focus {{background:{c['selected']};}}
      QMenu[moleculeResultControl="true"] {{background:{c['paper']};color:{c['ink']};border:1px solid {c['border']};padding:4px;}}
      QMenu[moleculeResultControl="true"]::item {{color:{c['ink']};padding:5px 20px 5px 10px;}}
      QMenu[moleculeResultControl="true"]::item:selected {{background:{c['selected']};color:{c['ink']};}}
      QMenu[moleculeResultControl="true"]::item:disabled {{color:{c['dim']};}}
      QGroupBox[moleculeResultControl="true"] {{color:{c['ink']};border:1px solid {c['rule']};border-radius:6px;margin-top:10px;padding-top:4px;}}
      QGroupBox[moleculeResultControl="true"]::title {{subcontrol-origin:margin;left:8px;padding:0 4px;}}
      QSplitter[moleculeResultControl="true"]::handle {{background:{c['rule']};}}
      QSplitter[moleculeResultControl="true"]::handle:hover {{background:{c['scroll']};}}
      QAbstractScrollArea[moleculeResultControl="true"]::corner {{background:{c['panel']};}}
      QScrollBar[moleculeResultControl="true"]::add-page,QScrollBar[moleculeResultControl="true"]::sub-page {{background:{c['panel']};}}
      QScrollArea[moleculeResultControl="true"], QWidget[resultViewport="true"] {{background:{c['panel']};border:0;}}
      QScrollBar[moleculeResultControl="true"]:vertical {{background:{c['panel']};width:10px;margin:0;}}
      QScrollBar[moleculeResultControl="true"]:horizontal {{background:{c['panel']};height:10px;margin:0;}}
      QScrollBar[moleculeResultControl="true"]::handle {{background:{c['scroll']};border:0;border-radius:4px;min-height:24px;min-width:24px;}}
      QScrollBar[moleculeResultControl="true"]::add-line,QScrollBar[moleculeResultControl="true"]::sub-line {{width:0;height:0;}}
    '''+extra+paper_disabled(c['paper'],'QPushButton[moleculeResultControl="true"]','QPushButton[moleculeResultControl="true"][resultAction="primary"]'))
    for control in controls:
        if isinstance(control,QComboBox):bind_combo(control,c)
        if control.property('resultSegment'):
            # The shared capsule paints from semantic palette roles.
            p.setColor(p.ColorRole.Button,QColor(c['paper']))
            p.setColor(p.ColorRole.Light,QColor(c['hover']))
            p.setColor(p.ColorRole.Dark,QColor(c['selected']))
            p.setColor(p.ColorRole.Mid,QColor(c['border']))
            p.setColor(p.ColorRole.Link,QColor(c['accent']))
            p.setColor(p.ColorGroup.Disabled,p.ColorRole.ButtonText,QColor(c['dim']))
            control.setPalette(p)


def local_controls(root,*,auxiliary=False):
    """Do not style nested tools, native file dialogs or Plot Studio."""
    for child in root.children():
        if not isinstance(child,QWidget) or (child.isWindow() and not isinstance(child,QMenu)):
            continue
        # Scientific widgets own their tools and colours. Do not traverse their scenes.
        if auxiliary and any(cls.__name__ in ('MolecularViewport','MoleculePreview','ScientificCanvas','PlotStudio') for cls in type(child).__mro__):continue
        yield child
        yield from local_controls(child,auxiliary=auxiliary)



def bind_combo(box,c):
    # Main-window combo skin can style the same QComboBox on first Show.
    # Put the result rule in a local layer, so it remains correct after that bind.
    from .combo_style import bind
    bind(box,QApplication.instance(),palette(preferences(box)),result_colors=c)


def root_layout(root,layout):
    layout.setContentsMargins(10,10,10,10);layout.setSpacing(8)


def card(layout):
    """Give a pre-existing control row a local card without rebuilding controls."""
    frame=QFrame();frame.setProperty('resultCard',True)
    layout.setContentsMargins(8,6,8,6);layout.setSpacing(7);frame.setLayout(layout)
    return frame


def wrap(layout):
    holder=card(layout)
    holder.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Fixed)
    return holder


def primary(button):
    button.setProperty('resultAction','primary')
    return button


def export_menu(parent,buttons, *, title='Экспорт'):
    """Retain the original buttons and signal contracts behind compact actions."""
    menu=QMenu(parent);trigger=QPushButton(title,parent);trigger.setMenu(menu)
    entries=[]
    for button in buttons:
        action=menu.addAction(button.text());action.triggered.connect(button.click)
        entries.append((action,button));button.setParent(trigger);button.hide()
    def sync():
        for action,button in entries:action.setEnabled(button.isEnabled())
    menu.aboutToShow.connect(sync);sync()
    return trigger


def export_commands(parent,commands):
    from .analysis_widgets import button
    return export_menu(parent,[button(title,callback) for title,callback in commands])


def remove_exports(layout,buttons):
    for button in buttons:layout.removeWidget(button)


def format_readonly(widget):
    from PySide6.QtGui import QFontDatabase
    widget.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
    widget.document().setDocumentMargin(12)


def mode_controls(layout,rows, divisor):
    """Use the existing sliders/ranges; show their value next to the handle."""
    for label,slider in rows:
        row=QHBoxLayout();row.addWidget(label)
        value=QLabel();value.setAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter)
        value.setMinimumWidth(43)
        def sync(n,view=value):view.setText(f'{n/divisor:g}')
        slider.setAccessibleName(label.text());label.setBuddy(slider)
        slider.valueChanged.connect(sync);sync(slider.value())
        row.addStretch(1);row.addWidget(value);layout.addLayout(row);layout.addWidget(slider)
