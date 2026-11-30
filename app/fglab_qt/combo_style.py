"""Shared Studio dropdown surface without replacing the native Qt model/view."""
from .control_states import paper_disabled
from .theme_assets import control_arrows

STUDIOS={'structure','geometry','molecule','photophysics','crystal','surface','intermol','transport','exciton'}
PAPER={'photoControls','photoDrawer','nciOverlay','crystalLightHead'}


def bind(combo,app,theme,*,result_colors=None):
    node=combo;studio=False;paper=False;wizard=None;in_window=True
    while node is not None:
        name=node.objectName()
        studio |= node.property('fglabWorkspace') in STUDIOS
        paper |= name in PAPER
        if name=='moleculeWizard':wizard=getattr(node,'_wizard_colors',None)
        if in_window and node is not combo:
            if result_colors is None:
                result_colors=getattr(node,'_studio_combo_colors',None) or getattr(node,'_molecule_result_colors',None)
            if node.isWindow():in_window=False
        node=node.parentWidget()
    if not studio and not wizard and not result_colors:return
    if result_colors:
        r=result_colors
        p=dict(raised=r['paper'],outline=r['border'],ink=r['ink'],disabled=r['dim'],accent=r['accent'],
               hover=r['hover'],selected=r['selected'],panel=r['panel'])
    elif wizard:
        p=dict(raised=wizard['field'],outline=wizard['border'],ink=wizard['ink'],
               disabled=wizard['dim'],accent=wizard['accent'],hover=wizard['raised'],
               selected=wizard['selected'],panel=wizard['panel'])
    else:p=theme if not paper else {'raised':'#ffffff','outline':'#cddadc','ink':'#334e55',
            'disabled':'#677e84','accent':'#278579','hover':'#eaf4f1','selected':'#dcece6','panel':'#f8fbfa'}
    base=combo.styleSheet().split('/* fglab:studio-combo */',1)[0].rstrip()
    keys=('raised','outline','ink','disabled','accent','hover','selected','panel')
    signature=(tuple(p[k] for k in keys),base)
    if getattr(combo,'_studio_combo_skin',None)==signature and '/* fglab:studio-combo */' in combo.styleSheet():return
    arrows=control_arrows(app,p['ink'],p['disabled'])
    css=f'''
/* fglab:studio-combo */
QComboBox {{combobox-popup:0;background:{p['raised']};color:{p['ink']};border:1px solid {p['outline']};
            border-radius:7px;padding:2px 22px 2px 8px;}}
QComboBox:hover {{background:{p['hover']};}}
QComboBox:focus,QComboBox:on {{border-color:{p['accent']};}}
QComboBox:disabled {{color:{p['disabled']};background:{p['panel']};}}
QComboBox::drop-down {{subcontrol-origin:padding;subcontrol-position:top right;width:19px;border:0;}}
QComboBox::down-arrow {{image:url("{arrows['down']}");width:12px;height:12px;}}
QComboBox::down-arrow:disabled {{image:url("{arrows['down_disabled']}");}}
'''
    popup=f'''QAbstractItemView {{background:{p['panel']};color:{p['ink']};border:1px solid {p['outline']};
        border-radius:7px;padding:4px;outline:0;selection-background-color:{p['selected']};selection-color:{p['ink']};}}
        QAbstractItemView::item {{padding:5px 7px;min-height:16px;border-radius:4px;}}
        QAbstractItemView::item:hover {{background:{p['hover']};}}
        QAbstractItemView::item:selected {{background:{p['selected']};color:{p['ink']};}}
        QAbstractItemView::item:disabled {{color:{p['disabled']};}}'''
    popup+=f"""
    QScrollBar:vertical {{background:{p['panel']};width:10px;margin:0;}}
    QScrollBar:horizontal {{background:{p['panel']};height:10px;margin:0;}}
    QScrollBar::handle:vertical,QScrollBar::handle:horizontal {{background:{p['disabled']};border:0;border-radius:4px;min-width:20px;min-height:20px;}}
    QScrollBar::add-line,QScrollBar::sub-line {{height:0;width:0;}}
    QScrollBar::add-page,QScrollBar::sub-page,QAbstractScrollArea::corner {{background:{p['panel']};}}
    """
    if result_colors:
        if not hasattr(combo,'_focus_input'):
            from .combo_focus import FocusInput
            combo._focus_input=FocusInput(combo);combo.installEventFilter(combo._focus_input)
        css+=f"""QComboBox:focus:!on {{border-color:{p['outline']};color:{p['ink']};}}
        QComboBox[keyboardFocus="true"]:focus {{border-color:{p['accent']};}}"""
    value=base+css+paper_disabled(p['raised'],'QComboBox')
    if combo.styleSheet()!=value:combo.setStyleSheet(value)
    view=combo.view()
    if view.styleSheet()!=popup:view.setStyleSheet(popup)
    if combo.maxVisibleItems()!=12:combo.setMaxVisibleItems(12)
    combo._studio_combo_skin=signature
