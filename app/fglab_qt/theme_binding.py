"""Stable QSS bindings and bounded recolouring for the existing GUI palettes."""
import re
import weakref
from .event_router import subscribe,unsubscribe
from PySide6.QtCore import QObject,QEvent,QTimer,Qt
from PySide6.QtGui import QPalette,QColor
from PySide6.QtWidgets import QApplication,QPushButton,QScrollBar,QComboBox,QWidget,QCheckBox,QToolButton
from shiboken6 import isValid
ROLES={name:getattr(QPalette.ColorRole,enum) for name,enum in {
 'window':'Window','window-text':'WindowText','button':'Button','button-text':'ButtonText',
 'base':'Base','text':'Text','alternate-base':'AlternateBase','highlight':'Highlight',
 'highlighted-text':'HighlightedText','mid':'Mid','midlight':'Midlight','light':'Light',
 'dark':'Dark','link':'Link','link-visited':'LinkVisited'}.items()}
COLOR=re.compile(r'#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?\b')

def slot(selector,name):
    if name=='selection-background-color':return 'highlight'
    if name=='selection-color':return 'highlighted-text'
    if name=='color':
        if ':disabled' in selector:return 'link-visited'
        if ':checked' in selector or ':selected' in selector:return 'highlighted-text'
        if 'Button' in selector:return 'button-text'
        if any(x in selector for x in ('LineEdit','ComboBox','SpinBox','ItemView','TreeWidget','TextEdit')):return 'text'
        return 'window-text'
    if name.startswith('border') or name=='outline':return 'link' if ':focus' in selector else 'midlight' if ':hover' in selector else 'mid'
    if name in ('background','background-color'):
        if ':checked' in selector or ':selected' in selector:return 'highlight'
        if ':pressed' in selector:return 'dark'
        if ':hover' in selector:return 'light'
        if 'Button' in selector:return 'button'
        if any(x in selector for x in ('LineEdit','ComboBox','SpinBox','TextEdit')):return 'base'
        if 'ItemView' in selector:return 'alternate-base'
        return 'window'

def style(widget,css):
    # A QWidget's palette is rewritten by QStyleSheetStyle.polish(). Substituting
    # an explicit semantic fill with palette(window/button) therefore loses it
    # on the first Show. Keep the small, cached local rule authoritative.
    widget._fglab_style_bindings={}
    if widget.styleSheet()!=css:widget.setStyleSheet(css)
    skin=getattr(QApplication.instance(),'_fglab_control_skin',None)
    if skin:widget._fglab_skin_epoch=skin.epoch

def style_roles(root,p):
    buttons=[root] if isinstance(root,QPushButton) else root.findChildren(QPushButton)
    for b in buttons:
        studio=b.property('studioRole');transfer=b.property('transferRole')
        if not studio and not transfer:continue
        if studio:
            primary=studio=='primary';element=studio=='element'
            values={'button':p['studioPrimary' if primary else 'studioElement' if element else 'studioControl'],'button-text':p['studioPrimaryInk' if primary else 'studioInk'],'mid':p['studioPrimaryBorder' if primary else 'studioControlBorder'],'light':p['studioPrimaryHover' if primary else 'studioHover'],'dark':p['studioPressed'],'highlight':p['toolActive'],'highlighted-text':p['studioSelectedInk']}
        else:
            primary=transfer=='primary';values={'button':p['action' if primary else 'transfer'],'button-text':p['actionInk' if primary else 'transferInk'],'mid':p['actionBorder' if primary else 'transferBorder'],'light':p['actionHover' if primary else 'transferHover']}
        pal=QPalette(QApplication.palette())
        for role,value in values.items():pal.setColor(ROLES[role],QColor(value))
        if b.palette()!=pal:b.setPalette(pal)
        primary=(studio=='primary' if studio else transfer=='primary')
        if primary:
            colors={role:value for role,value in values.items()}
            css=f"QPushButton {{background:{colors['button']};color:{colors['button-text']};border:1px solid {colors['mid']};border-radius:7px;outline:0;}} QPushButton:hover {{background:{colors['light']};}} QPushButton:disabled {{background:{p['panel']};color:{p['disabled']};border-color:{p['outline']};}} QPushButton:focus {{border-color:{p['accent']};}}"
            if b.styleSheet()!=css:b.setStyleSheet(css)
        elif transfer=='normal':
            css=f"QPushButton:disabled {{background:{p['panel']};color:{p['disabled']};border-color:{p['outline']};}}"
            if b.styleSheet()!=css:b.setStyleSheet(css)
        skin=getattr(QApplication.instance(),'_fglab_control_skin',None)
        if skin:b._fglab_skin_epoch=skin.epoch

class ControlSkin(QObject):
    def __init__(self,app):
        super().__init__(app);self.app=app;self.bars=weakref.WeakSet();self.epoch=0;self.css='';self.colors=None;self.binding=False;self.recoloring=False;self.combo_binding=False
        subscribe(self,QEvent.Type.Polish,QEvent.Type.Show,QEvent.Type.WinIdChange)
    def eventFilter(self,widget,event):
        kind=event.type()
        if kind not in (QEvent.Type.Polish,QEvent.Type.Show,QEvent.Type.WinIdChange):return False
        if kind==QEvent.Type.Polish and isinstance(widget,(QPushButton,QToolButton,QCheckBox)):
            if widget.focusPolicy() in (Qt.FocusPolicy.StrongFocus,Qt.FocusPolicy.ClickFocus):
                widget.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        if kind==QEvent.Type.Show and isinstance(widget,QWidget) and self.needs_recolor(widget):self.recolor(widget)
        if kind in (QEvent.Type.Polish,QEvent.Type.Show) and isinstance(widget,QPushButton) and self.colors and (widget.property('transferRole') or widget.property('studioRole')) and not self.binding:
            self.binding=True
            try:style_roles(widget,self.colors)
            finally:self.binding=False
        if kind==QEvent.Type.Show and getattr(widget,'_qt_gui_canvas',False) and self.colors:widget.apply_gui_palette(self.colors)
        if kind in (QEvent.Type.Show,QEvent.Type.WinIdChange) and self.colors and hasattr(widget,'isWindow') and widget.isWindow():
            from .window_chrome import apply
            if kind==QEvent.Type.WinIdChange:
                widget._fglab_caption_colors=None
                QTimer.singleShot(0,widget,lambda w=widget:apply(w,self.colors) if w.isVisible() else None)
            else:apply(widget,self.colors)
        if kind in (QEvent.Type.Polish,QEvent.Type.Show) and isinstance(widget,QComboBox):self.bind_combo(widget)
        if kind in (QEvent.Type.Polish,QEvent.Type.Show) and isinstance(widget,QScrollBar):self.bars.add(widget);self.bind(widget)
        return False
    def bind_combo(self,combo):
        if self.combo_binding or not self.colors:return
        from .combo_style import bind
        self.combo_binding=True
        try:bind(combo,self.app,self.colors)
        finally:self.combo_binding=False
    @staticmethod
    def current_workspace(widget):
        window=widget.window();navigation=getattr(window,'navigation',None)
        if navigation is None:return True
        node=widget
        while node is not None:
            route=node.property('fglabWorkspace')
            if route:return route==(navigation.active or 'structure')
            node=node.parentWidget()
        return True
    @staticmethod
    def mapped_branch(root):
        # A page in the staging stack may itself be occluded. Descend only into
        # its displayed layout (not inactive tabs or separately owned windows).
        stack=[root]
        while stack:
            widget=stack.pop()
            yield widget
            stack.extend(w for w in widget.children()
                         if isinstance(w,QWidget) and not w.isWindow() and not w.isHidden())
    def needs_recolor(self,w):
        return (self.epoch>1 and getattr(w,'_fglab_skin_epoch',1)!=self.epoch
                and w.testAttribute(Qt.WidgetAttribute.WA_StyleSheetTarget))
    def prepare_page(self,page):
        if getattr(page,'_fglab_prepared_skin',None)==self.epoch:return
        for widget in self.mapped_branch(page):
            if self.needs_recolor(widget):self.recolor(widget)
            if isinstance(widget,QComboBox):self.bind_combo(widget)
        page._fglab_prepared_skin=self.epoch
    def bind(self,bar):
        if self.binding or self.colors is None or not isValid(bar):return
        self.binding=True
        try:
            if bar.styleSheet()!=self.css:bar.setStyleSheet(self.css)
        finally:self.binding=False
    def recolor(self,widget):
        if not isValid(widget):return
        if self.recoloring:return
        self.recoloring=True
        try:
            # QSS caches palette(role) brushes. Invalidate only a mapped widget;
            # hidden tools are recoloured before their first paint on Show.
            widget.style().unpolish(widget);pal=QPalette(self.app.palette())
            for role,color in getattr(widget,'_fglab_style_bindings',{}).items():pal.setColor(ROLES[role],QColor(color))
            widget.setPalette(pal);widget.style().polish(widget);widget._fglab_skin_epoch=self.epoch
            if widget.property('studioRole') or widget.property('transferRole'):style_roles(widget,self.colors)
        finally:self.recoloring=False
    def palette_changed(self,colors):
        if self.colors==colors:return
        from .theme_assets import control_arrows
        arrows=control_arrows(self.app,colors['ink'],colors['disabled']);self.colors=colors
        css=''
        for key in ('up','down','left','right'):
            css+='QScrollBar::'+key+'-arrow {image:url("'+arrows[key]+'");width:8px;height:8px;}'
            css+='QScrollBar::'+key+'-arrow:disabled {image:url("'+arrows[key+'_disabled']+'");}'
        self.css=css
        self.epoch+=1
        for window in self.app.topLevelWidgets():
            if not window.isVisible():continue
            for w in self.mapped_branch(window):
                if isinstance(w,QComboBox):self.bind_combo(w)
                if getattr(w,'_qt_gui_canvas',False) and self.current_workspace(w):w.apply_gui_palette(colors)
                if self.needs_recolor(w) and self.current_workspace(w):self.recolor(w)
        from .window_chrome import apply
        for window in self.app.topLevelWidgets():
            if not window.isVisible():continue
            if window.property('moleculeResultStudio'):
                from .molecule_result_studio import apply as apply_results
                apply_results(window)
            if window.objectName()=='moleculeWizard' and hasattr(window,'apply_studio_theme'):window.apply_studio_theme()
            apply(window,colors)
        for bar in list(self.bars):
            if isValid(bar) and bar.isVisible():self.bind(bar)
