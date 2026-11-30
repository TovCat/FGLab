"""Native MDI windows for the graphs and worksheets in a Plot Studio project."""
from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMdiArea, QMdiSubWindow, QPushButton,
    QTabBar, QVBoxLayout, QWidget)


class GraphPreview(QWidget):
    def __init__(self,graph):
        super().__init__()
        self.graph=graph
        self.image=QImage()
        self.dirty=True

    def paintEvent(self,event):
        if self.dirty:
            self.dirty=False
            canvas=self.graph.adapter.figure.canvas
            if hasattr(canvas,'buffer_rgba') and not isinstance(canvas,QWidget):
                figure=canvas.figure
                figure._studio_screen=True
                try:
                    canvas.draw()
                    data=canvas.buffer_rgba()
                    width,height=canvas.get_width_height()
                    self.image=QImage(data,width,height,width*4,QImage.Format.Format_RGBA8888).copy()
                finally:
                    figure._studio_screen=False
        if not self.image.isNull():
            painter=QPainter(self)
            size=self.image.size().scaled(self.size(),Qt.AspectRatioMode.KeepAspectRatio)
            from PySide6.QtCore import QRect
            rect=QRect((self.width()-size.width())//2,(self.height()-size.height())//2,size.width(),size.height())
            painter.drawImage(rect,self.image)


class DocumentWindow(QMdiSubWindow):
    def __init__(self,key,preview):
        super().__init__()
        from .plot_widgets import workspace_icon
        self.key,self.preview=key,preview
        self.setWindowIcon(workspace_icon(key[0]))
        self.host=QWidget()
        self.content=QVBoxLayout(self.host)
        self.content.setContentsMargins(0,0,0,0)
        self.setWidget(self.host)
        self.setWindowFlags(Qt.WindowType.SubWindow|Qt.WindowType.WindowTitleHint|
                            Qt.WindowType.WindowMinMaxButtonsHint|Qt.WindowType.WindowCloseButtonHint)
        self.content.addWidget(preview)
        self.setMinimumSize(180,135)

    def mount(self,editor):
        self.preview.hide()
        self.content.addWidget(editor)
        editor.show()

    def unmount(self,editor,parking):
        self.content.removeWidget(editor)
        editor.setParent(parking)
        editor.hide()
        self.preview.show()


class ProjectDesktop(QWidget):
    currentChanged=Signal(int)

    def __init__(self,studio):
        super().__init__()
        self.setObjectName('projectDesktop')
        self.studio=studio
        self.documents={}
        self.editors=[]
        self.mounted={}
        self.mode=0
        self.syncing=False
        self.parking=QWidget(self)
        self.parking.hide()
        layout=QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(5)
        self.bar=QHBoxLayout()
        self.tabs=QTabBar()
        self.tabs.currentChanged.connect(self.setCurrentIndex)
        self.bar.addWidget(self.tabs)
        self.bar.addStretch()
        layout.addLayout(self.bar)
        self.area=QMdiArea()
        self.area.setObjectName('documentArea')
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.area.setOption(QMdiArea.AreaOption.DontMaximizeSubWindowOnActivation)
        self.area.subWindowActivated.connect(self.activate_window)
        self.geometry_timer = QTimer(self)
        self.geometry_timer.setSingleShot(True)
        self.geometry_timer.timeout.connect(self.refresh_title)
        layout.addWidget(self.area,1)

    def focus_mode(self,enabled):
        self.area.setViewMode(QMdiArea.ViewMode.TabbedView if enabled else QMdiArea.ViewMode.SubWindowView)
        self.area.setOption(QMdiArea.AreaOption.DontMaximizeSubWindowOnActivation,not enabled)
        if enabled:
            sub=self.area.activeSubWindow()
            if sub:
                sub.showMaximized()
        if not enabled:
            self.tile()

    def refresh_title(self):
        if self.studio.saved_workspace is not None and not self.studio.closed:
            self.studio.update_title()

    def eventFilter(self, widget, event):
        if event.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide):
            self.geometry_timer.start(50)
        return super().eventFilter(widget, event)

    def addTab(self,widget,title):
        widget.setParent(self.parking)
        self.editors.append(widget)
        self.tabs.blockSignals(True)
        self.tabs.addTab(title)
        self.tabs.blockSignals(False)

    def tabBar(self):
        return self.tabs

    def setCornerWidget(self,panel,corner):
        self.bar.addWidget(panel)
        focus=QPushButton('Документ')
        focus.setCheckable(True)
        focus.setToolTip('Переключать документы вкладками')
        focus.setAccessibleName('Режим одного документа')
        focus.toggled.connect(self.focus_mode)
        self.focus_button=focus
        # Document selection is owned by the real MDI tab bar. Retain the
        # mode API for commands which switch to a particular graph or sheet.
        focus.hide()
        self.tabs.hide()
        from PySide6.QtWidgets import QMenu,QToolButton
        button=QToolButton(self);button.setText('Вид');button.setToolTip('Размещение графиков и листов.')
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu=self.studio.view_menu.addMenu('Размещение документов') if self.studio.embedded else QMenu(button)
        menu.addAction('Вкладки',lambda:focus.setChecked(True))
        for label,slot in (('Сравнить рядом',self.tile),('Каскад',self.area.cascadeSubWindows)):
            def arrange(checked=False,handler=slot):
                focus.setChecked(False);handler()
            menu.addAction(label,arrange)
        if self.studio.embedded:button.hide()
        else:button.setMenu(menu);self.bar.addWidget(button)

    def currentIndex(self):
        return self.mode

    def key_for_mode(self,mode):
        session=self.studio.session
        return ('graph',session.active_id) if mode==0 else ('table',session.sheet)

    def set_mode(self,mode):
        changed=self.mode!=mode
        self.mode=mode
        self.tabs.blockSignals(True)
        self.tabs.setCurrentIndex(mode)
        self.tabs.blockSignals(False)
        if changed:self.currentChanged.emit(mode)

    def setCurrentIndex(self,mode):
        if not self.documents or self.syncing:
            self.set_mode(mode)
            return
        self.syncing=True
        try:
            sub=self.documents.get(self.key_for_mode(mode))
            if sub:
                sub.showNormal() if sub.isMinimized() else sub.show()
                self.area.setActiveSubWindow(sub)
                if self.area.viewMode()==QMdiArea.ViewMode.TabbedView:
                    sub.raise_()
                    target=self.studio.canvas if mode==0 else self.studio.worksheet.view
                    target.setFocus(Qt.FocusReason.OtherFocusReason)
            self.set_mode(mode)
        finally:
            self.syncing=False

    def activate_window(self,sub):
        if sub is None or self.syncing or self.studio.closed:
            return
        mode=0 if sub.key[0]=='graph' else 1
        if self.studio.busy:
            return
        self.syncing=True
        try:
            ident=sub.key[1]
            if mode==0 and self.studio.session.active_id!=ident:
                self.studio.session.select_graph(ident)
            if mode==1 and ident is not None and self.studio.worksheet.active_sheet!=ident:
                self.studio.worksheet.show_sheet(ident)
            self.set_mode(mode)
        finally:
            self.syncing=False
        self.refresh(activate=False)

    def tile(self):
        if hasattr(self,'focus_button') and self.focus_button.isChecked():
            sub=self.area.activeSubWindow()
            if sub:
                sub.showMaximized()
            return
        for sub in self.documents.values():
            if sub.isVisible() and (sub.isMinimized() or sub.isMaximized()):sub.showNormal()
        windows=[sub for sub in self.documents.values() if sub.isVisible()]
        if not windows:
            return
        if len(windows)>6:
            self.area.cascadeSubWindows()
            return
        rows=[[sub for sub in windows if sub.key[0]==kind] for kind in ('graph','table')]
        rows=[row for row in rows if row]
        width,height=self.area.viewport().width(),self.area.viewport().height()
        gap=6
        top=0
        for i,row in enumerate(rows):
            row_height=(height-gap)*3//5 if len(rows)==2 and i==0 else height-top
            for j,sub in enumerate(row):
                left=(width+gap)*j//len(row)
                right=(width+gap)*(j+1)//len(row)-gap
                sub.setGeometry(left,top,max(180,right-left),max(135,row_height))
            top+=row_height+gap

    def snapshot(self):
        result=[]
        for (kind,key),sub in self.documents.items():
            if key is None:
                continue
            geometry=sub.normalGeometry() if sub.isMaximized() or sub.isMinimized() else sub.geometry()
            state='hidden' if sub.isHidden() else 'maximized' if sub.isMaximized() else (
                'minimized' if sub.isMinimized() else 'normal')
            if min(geometry.width(),geometry.height())>=100:
                result.append((kind,key,geometry.getRect(),state))
        return tuple(result)

    def restore(self,layout):
        if not layout:
            return
        self.syncing=True
        try:
            for kind,key,rect,state in layout:
                sub=self.documents.get((kind,key))
                if not sub:continue
                sub.showNormal()
                sub.setGeometry(*rect)
                if state=='hidden':sub.hide()
                elif state=='maximized':sub.showMaximized()
                elif state=='minimized':sub.showMinimized()
            selected=self.documents.get(self.key_for_mode(self.mode))
            if selected and not selected.isHidden():
                self.area.setActiveSubWindow(selected)
        finally:
            self.syncing=False

    def refresh(self,deltas=(),*,activate=False):
        if self.syncing or len(self.editors)!=2 or self.studio.closed:
            return
        from .plot_worksheet import WorksheetModel, style_data_table
        from PySide6.QtWidgets import QTableView
        s=self.studio.session
        objects={('graph',g.id):g for g in s.graphs}
        objects.update({('table',sheet.id):sheet for sheet in s.workbook.worksheets})
        if not s.workbook.worksheets:
            objects[('table',None)]=None
        previous=self.area.activeSubWindow()
        added=[]
        self.syncing=True
        try:
            for mode,editor in enumerate(self.editors):
                old=self.mounted.get(mode)
                if old and (old.key!=self.key_for_mode(mode) or old.key not in objects):
                    old.unmount(editor,self.parking)
                    self.mounted.pop(mode)
            for key in self.documents.keys()-objects.keys():
                sub=self.documents.pop(key)
                self.area.removeSubWindow(sub)
                sub.deleteLater()
            for key,obj in objects.items():
                sub=self.documents.get(key)
                if sub is None:
                    if key[0]=='graph':
                        preview=GraphPreview(obj)
                    else:
                        preview=QTableView()
                        style_data_table(preview,getattr(self.studio,'_grid_theme',None))
                        preview.setModel(WorksheetModel(self.studio.worksheet))
                        preview.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
                    sub=self.documents[key]=DocumentWindow(key,preview)
                    self.area.addSubWindow(sub)
                    sub.installEventFilter(self)
                    sub.resize(460,310)
                    added.append(sub)
                    if obj is not None:sub.show()
                sub.setWindowTitle(('График · ' if key[0]=='graph' else 'Таблица · ')+(
                    obj.name if obj is not None else 'Нет данных'))
                if key[0]=='table':
                    sub.preview.model().set_sheet(obj)
                elif any(delta.document is obj.document for delta in deltas):
                    sub.preview.dirty=True
                    sub.preview.update()
            for mode,editor in enumerate(self.editors):
                sub=self.documents[self.key_for_mode(mode)]
                if self.mounted.get(mode) is not sub:
                    sub.mount(editor)
                    self.mounted[mode]=sub
            current=self.documents[self.key_for_mode(self.mode)]
            if activate or added and previous is None:
                current.show()
                self.area.setActiveSubWindow(current)
            elif previous in self.documents.values():
                self.area.setActiveSubWindow(previous)
            if self.area.viewMode()==QMdiArea.ViewMode.TabbedView:
                selected=self.area.activeSubWindow()
                if selected:
                    selected.showMaximized()
            if added and len(added) == len(objects):
                QTimer.singleShot(0, self.tile if len(objects) <= 5 else self.area.cascadeSubWindows)
        finally:
            self.syncing=False
