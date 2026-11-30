"""Plot Studio as one retained workspace over the standalone Qt editor."""
import csv
import math
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QComboBox,
                               QTabWidget,QInputDialog,QMenu,QSizePolicy)
from .file_dialogs import get_open_file_name
from .message_boxes import MessageBox
from .workers import LatestWorker


def xy_data(path,cancel):
    path=Path(path)
    if path.stat().st_size>32*1024**2:raise ValueError('Таблица X/Y больше 32 МиБ.')
    x=[];y=[]
    with path.open(encoding='utf-8-sig',newline='') as stream:
        sample=stream.read(4096);stream.seek(0)
        delimiter='\t' if '\t' in sample else ';' if ';' in sample else ','
        header_allowed=True
        for line,row in enumerate(csv.reader(stream,delimiter=delimiter),1):
            if cancel.is_set():return None
            if not row or not any(s.strip() for s in row):continue
            try:
                if len(row)!=2:raise ValueError()
                a,b=(float(v.strip().replace(',','.')) for v in row)
                if not (math.isfinite(a) and math.isfinite(b)):raise ValueError()
            except ValueError:
                if header_allowed and len(row)==2 and all(any(c.isalpha() for c in v) for v in row) and not any(v.strip().casefold() in ('nan','inf','infinity','-inf','+inf') for v in row):
                    header_allowed=False;continue
                raise ValueError(f'Строка {line}: нужны два конечных числа X и Y.')
            header_allowed=False;x.append(a);y.append(b)
    if not x:raise ValueError('В файле нет числовых данных X/Y.')
    return x,y


class PlotWorkspace(QWidget):
    revision=0
    view_revision=0
    render_backend='qtagg'
    def __init__(self,main):
        super().__init__(main);self.main=main;self.editors=[];self.retired=[];self.project_root=None;self._transition=False;self.request=None
        self.worker=LatestWorker(self);self.worker.ready.connect(self.loaded);self.worker.failed.connect(self.failed)
        layout=QVBoxLayout(self);layout.setContentsMargins(12,10,12,10);layout.setSpacing(8)
        self.launchbar=QWidget();self.launchbar.setObjectName('plotStart');card=QVBoxLayout(self.launchbar);card.setContentsMargins(18,15,18,15);card.setSpacing(10)
        caption=QLabel('Начать работу');caption.setObjectName('startCaption');card.addWidget(caption)
        controls=QHBoxLayout();card.addLayout(controls);layout.addWidget(self.launchbar)
        self.buttons=[]
        for label,action in [('Новая книга',self.new_table),('Открыть…',self.open_dialog),('Импорт таблицы',self.import_data),
                             ('Сохранить как…',self.save_as),('В проект…',self.save_project_copy)]:
            b=QPushButton(label);b.clicked.connect(action);controls.addWidget(b);self.buttons.append(b)
        controls.addStretch()
        self.buttons[3].hide();self.buttons[4].hide()
        example=QPushButton('Открыть пример');example.clicked.connect(lambda:self.new().open_example(new_tab=False));controls.insertWidget(3,example)
        bar=QHBoxLayout();card.addLayout(bar);self.books_label=QLabel('В проекте');bar.addWidget(self.books_label)
        self.project_plots=QComboBox();self.project_plots.setToolTip('Открыть сохранённый документ из текущего проекта.');bar.addWidget(self.project_plots,1)
        self.open_saved=open_saved=QPushButton('Перейти');open_saved.clicked.connect(lambda:self.open_path(self.project_plots.currentData()));bar.addWidget(open_saved)
        self.tabs=QTabWidget();self.tabs.setTabBarAutoHide(True);self.tabs.setTabsClosable(True);self.tabs.tabCloseRequested.connect(self.close_tab);layout.addWidget(self.tabs,1)
        self.welcome=QLabel('Рабочие книги');self.welcome.setAlignment(Qt.AlignmentFlag.AlignCenter);self.welcome.setWordWrap(True)
        layout.insertWidget(0,self.welcome);self.welcome.setAlignment(Qt.AlignmentFlag.AlignLeft);self.welcome.setObjectName('booksHeading')
        self.launchbar.setSizePolicy(self.launchbar.sizePolicy().horizontalPolicy(),QSizePolicy.Policy.Maximum)
        self.empty_space=QWidget();layout.addWidget(self.empty_space,1);self.tabs.hide()
        self.status=QLabel();layout.addWidget(self.status)
        self.tabs.currentChanged.connect(self.sync_controls);self.sync_controls()
        self.project_plots.currentIndexChanged.connect(lambda:open_saved.setEnabled(bool(self.project_plots.currentData())));open_saved.setEnabled(False)

    def set_theme(self,palette):
        self._colors=palette
        self.setObjectName('hostPlotWorkspace');self.tabs.setObjectName('hostPlotBooks')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground,True)
        self.setStyleSheet(f"QWidget#plotStart {{background:{palette['panel']};border:1px solid {palette['outline']};border-radius:8px;}} QLabel#startCaption {{font-size:15px;font-weight:600;}} QLabel#booksHeading {{font-size:20px;font-weight:650;}} QWidget#hostPlotWorkspace,QTabWidget#hostPlotBooks::pane {{background:{palette['shell']};border:0;}}")
        for editor in self.editors:editor.set_theme(palette)
    def focus_editor(self):
        ed=self.current()
        if ed is None:self.refresh_projects()
        target=(ed.worksheet.view if ed.pages.currentIndex()==1 else ed.canvas) if ed else self.buttons[0]
        target.setFocus()
    def current(self):return self.tabs.currentWidget() if self.tabs.count() else None
    def sync_controls(self,*unused):
        active=bool(self.current());self.launchbar.setVisible(not active);self.buttons[3].setEnabled(active);self.buttons[4].setEnabled(active)
        for b in self.buttons[1:3]:b.setVisible(not active)
        self.empty_space.setVisible(not active);self.welcome.setVisible(not active);self.tabs.setVisible(active)
    def bind_project(self,store,*,relocate=False):
        old=self.project_root
        if old is not None and store.root!=old:
            if relocate:
                for editor in self.editors:
                    if editor.path and Path(editor.path).is_relative_to(old):
                        editor.path=str(store.root/Path(editor.path).relative_to(old))
                        editor.session.rebase_sources(old,store.root);editor.worksheet.refresh();self.update_title(editor)
            else:
                self.worker.switch_project();self.request=None
                for editor in self.editors[:]:self.release(editor)
        self.project_root=store.root
        self.refresh_projects(store)
    def refresh_projects(self,store=None):
        store=store or self.main.molecule.store
        if self.project_root is None:self.project_root=store.root
        current=self.project_plots.currentData();self.project_plots.clear()
        self.project_plots.addItem('Книги и графики…',None)
        for p in sorted((store.root/'inputs').rglob('*.fplot*')):
            if p.suffix.lower() not in ('.fplot','.fplotproj'):continue
            if p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(store.root/'inputs'):
                self.project_plots.addItem(p.name,str(p));self.project_plots.setItemData(self.project_plots.count()-1,str(p),Qt.ItemDataRole.ToolTipRole)
        self.project_plots.setCurrentIndex(max(0,self.project_plots.findData(current)))
        for w in (self.project_plots,self.books_label,self.open_saved):w.setVisible(self.project_plots.count()>1)
    def update_title(self,editor):
        index=self.tabs.indexOf(editor)
        if index<0:return
        name=Path(editor.path).name if editor.path else editor.plot_name
        self.tabs.setTabText(index,name+(' *' if editor.dirty else ''));self.tabs.setTabToolTip(index,str(editor.path or name))
    def add(self,*,figure=None,adapter=None,path=None,name='Иллюстрация',data=None,unsaved=False):
        from .plot_studio import PlotStudio
        if data is not None:adapter=None;figure=self.figure()
        editor=PlotStudio(self.tabs,figure,adapter,embedded=True);editor.parent_workspace=self
        if data is not None:
            from fglab_core.plot_worksheet_session import ProjectSession
            # Both sessions would otherwise own the same adapter. Use a fresh
            # placeholder on construction and replace it exactly once.
            editor.replace_project(ProjectSession(data))
        editor.path=path;editor.needs_first_save=unsaved
        editor.autosave=QTimer(editor);editor.autosave.setSingleShot(True)
        editor.autosave.timeout.connect(lambda:self.autosave_editor(editor))
        editor.file_menu.addSeparator()
        editor.file_menu.addAction('Новая книга FGLab',self.new_table)
        recent=editor.file_menu.addMenu('Книги текущего проекта')
        def fill():
            recent.clear();self.refresh_projects()
            for i in range(1,self.project_plots.count()):
                path=self.project_plots.itemData(i)
                recent.addAction(self.project_plots.itemText(i),lambda checked=False,p=path:self.open_path(p))
            if not recent.actions():recent.addAction('Нет сохранённых книг').setEnabled(False)
        recent.aboutToShow.connect(fill)
        editor.file_menu.addAction('Сохранить копию в проект…',self.save_project_copy)
        editor.file_menu.addAction('Перейти к исходному расчёту',lambda:self.go_to_result(editor))
        editor.file_menu.addAction('Закрыть книгу',lambda:self.close_tab(self.tabs.indexOf(editor)))
        editor.plot_name=name
        editor.documentStateChanged.connect(lambda:self.changed(editor))
        editor.writeFinished.connect(lambda ok:self.refresh_projects() if ok else None)
        self.editors.append(editor);index=self.tabs.addTab(editor,name);self.update_title(editor);self.tabs.setCurrentIndex(index)
        if hasattr(self,'_colors'):editor.set_theme(self._colors)
        self.sync_controls();self.main.select_route('plot');editor.update_title();return editor
    @staticmethod
    def figure():
        from matplotlib.figure import Figure
        f=Figure(figsize=(7.2,4.8),dpi=100);axes=f.add_subplot(111);axes.set_xlabel('X');axes.set_ylabel('Y');return f
    def new(self):
        from fglab_core.plot_adapter import PlotAdapter
        return self.add(adapter=PlotAdapter(self.figure(),copy=False))
    def new_table(self):
        from fglab_core.plot_workbook import Worksheet
        ed=self.new();sh=Worksheet.blank();ed.session.put(sh,'Создание листа')
        ed.worksheet.show_sheet(sh.id);ed.pages.setCurrentIndex(1)
        return ed
    def import_figure(self,figure):
        if self.request:return self
        from fglab_core.plot_adapter import PlotAdapter
        try:detached=PlotAdapter.detached_figure(figure)
        except (ValueError,MemoryError) as error:self.failed(error);return self
        # Snapshot live artists on the GUI thread; indexing/conversion works
        # against the detached Figure and cannot modify the scientific canvas.
        root=self.main.molecule.store.root
        name=next((ax.get_title() for ax in figure.axes if ax.get_title()),'График расчёта')
        source=getattr(figure,'_fglab_result_folder',None)
        route=getattr(getattr(self.main,'navigation',None),'active','') or ''
        origin=route
        if source:
            folder=Path(source)
            origin=(self.main.molecule.store.identity+':'+folder.relative_to(root).as_posix() if folder.is_relative_to(root/'results') else folder.name)
        self.request=('figure',None,root)
        self.status.setText('Импорт графика…');self.main.select_route('plot')
        def convert(cancel):
            from fglab_core.plot_fglab_bridge import result_project
            if cancel.is_set():return None
            adapter=PlotAdapter(detached,copy=False)
            try:return result_project(adapter,name,str(origin)[:1024],cancel)
            except Exception:adapter.close();raise
        self.worker.submit(convert)
        return self
    def open_dialog(self):
        path,_=get_open_file_name(self,'Открыть график',str(self.main.molecule.store.root),'Книги и графики FGLab (*.fplotproj *.fplot)')
        if path:self.open_path(path)
    def open_path(self,path):
        if not path or self.request:return False
        path=Path(path).resolve()
        for editor in self.editors:
            if editor.path and Path(editor.path).resolve()==path:
                self.tabs.setCurrentWidget(editor);self.main.select_route('plot');return True
        from fglab_core.plot_codec import load
        self.request=('open',str(path),self.main.molecule.store.root)
        if path.suffix.lower()=='.fplotproj':
            from fglab_core.plot_project import load_project
            context=(self.main.molecule.store.root,self.main.molecule.store.identity)
            self.worker.submit(lambda cancel:load_project(path,cancel,project_context=context))
        else:self.worker.submit(lambda cancel:load(path))
        self.status.setText('Открытие…')
        return True
    def import_data(self):
        if self.request:return
        editor=self.current() or self.new()
        editor.import_data()
    def load_xy(self,path,*,scatter=False):
        if self.request:return False
        self.request=('scatter' if scatter else 'line',str(path),self.main.molecule.store.root)
        self.worker.submit(lambda cancel:xy_data(path,cancel));return True
    def loaded(self,value):
        request,self.request=self.request,None
        if request is None or request[2]!=self.main.molecule.store.root or value is None:return
        kind,path,_=request
        try:
            note=''
            if kind=='open':
                if Path(path).suffix.lower()=='.fplotproj':self.add(data=value,path=path,name=Path(path).stem)
                else:self.add(adapter=value,path=path,name=Path(path).stem)
            elif kind=='figure':
                data,skipped=value;ed=self.add(data=data,name=data.graphs[0].name,unsaved=True)
                self.save_default(ed)
                if skipped:note=f'Серий без табличной привязки: {skipped}. Исходный вид сохранён.'
            else:
                from fglab_core.plot_adapter import PlotAdapter
                from fglab_core.plot_fglab_bridge import result_project
                f=self.figure();ax=f.axes[0];name=Path(path).stem
                (ax.scatter if kind=='scatter' else ax.plot)(*value,label=name)
                data,_=result_project(PlotAdapter(f,copy=False),name,Path(path).name)
                self.save_default(self.add(data=data,name=name,unsaved=True))
            self.status.setText(note)
            contents=getattr(self.main,'contents_dialog',None)
            if kind=='open' and contents and contents.isVisible() and contents.project_root==request[2]:
                record=contents.selected()
                if record and str(Path(record['path']).resolve())==path:contents.hide();self.main.raise_()
        except (ValueError,MemoryError,OSError) as error:self.failed(error)
    def failed(self,error):
        self.request=None;self.status.setText(str(error))
        if not self.isVisible():MessageBox.warning(self.main,'Plot Studio',str(error))
    def go_to_result(self,editor):
        store=self.main.molecule.store
        project,_,relative=editor.session.workbook.origin.partition(':')
        if project==store.identity and relative:
            folder=(store.root/relative).resolve()
            if folder.is_relative_to((store.root/'results').resolve()):
                record=next((r for r in store.calculations() if Path(r['folder']).resolve()==folder),None)
                if record:return self.main.load_project_calculation(record)
        editor.status.setText('Исходный расчёт отсутствует в этом проекте. Снимок данных доступен в книге.')
    def flush_before(self,retry):
        if self._transition:return False
        if self.request or not self.idle():
            # Saving a project during a table import/autosave must not lose the
            # user's command. Re-evaluate dirty editors after workers settle.
            self._transition=True
            store=self.main.molecule.store
            def resume():
                if self.main.molecule.store is not store or self.worker.clock.closed:
                    self._transition=False;return
                if self.request or not self.idle():
                    QTimer.singleShot(80,self,resume);return
                self._transition=False;retry()
            QTimer.singleShot(80,self,resume)
            self.status.setText('Сохранение проекта после завершения операции с графиком…')
            return False
        candidates=[ed for ed in self.editors if (not ed.path or self.owned(ed)) and (ed.needs_first_save or ed.session.dirty)]
        if not candidates:return True
        editor=candidates[0];editor.autosave.stop()
        self._transition=True;self.setEnabled(False)
        def done(ok):
            editor.writeFinished.disconnect(done);self._transition=False;self.setEnabled(True)
            if ok:QTimer.singleShot(0,self,retry)
            else:self.status.setText('Книга не сохранена: '+editor.status.text())
        editor.writeFinished.connect(done)
        try:
            if not self.save_default(editor):done(False)
        except (OSError,ValueError,MemoryError) as error:
            editor.status.setText(str(error));done(False)
        return False
    def save_as(self):
        if self.current():self.current().save_as()
    def save_project_copy(self):
        editor=self.current()
        if not editor or editor.busy:return
        name,ok=QInputDialog.getText(self,'Сохранить график в проект','Имя файла:',text=Path(editor.path).stem if editor.path else editor.plot_name)
        if ok and name.strip():editor.safe(lambda:self.save_in_project(editor,name.strip()))
    def owned(self,editor):
        return bool(editor.path and Path(editor.path).suffix.lower()=='.fplotproj' and
                    Path(editor.path).is_relative_to(self.main.molecule.store.root/'inputs'))
    def changed(self,editor):
        self.update_title(editor)
        if editor in self.editors and not getattr(self.main,'_project_switching',False) and not self._transition and not editor.busy and (self.owned(editor) or not editor.path) and (editor.needs_first_save or editor.session.dirty):
            editor.autosave.start(1200)
    def autosave_editor(self,editor):
        if editor in self.editors and not getattr(self.main,'_project_switching',False) and not self._transition and not editor.busy and (editor.needs_first_save or editor.session.dirty):
            editor.safe(lambda:self.save_default(editor))
    def save_default(self,editor):
        if self.owned(editor):return editor.save_to(editor.path)
        import re
        name=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',editor.plot_name)[:90].strip('. ') or 'График'
        return self.save_in_project(editor,name)
    def save_in_project(self,editor,name):
        name=name.strip()
        for ext in ('.fplotproj','.fplot'):
            if name.lower().endswith(ext):name=name[:-len(ext)]
        if not name or name in ('.','..') or len(name)>100 or any(ch in name for ch in '<>:"/\\|?*') or any(ord(ch)<32 for ch in name):
            raise ValueError('Укажите допустимое имя файла без пути.')
        from pathlib import PureWindowsPath
        if PureWindowsPath(name).is_reserved() or name.endswith(('.',' ')):name='График_'+name.rstrip('. ')
        root=self.main.molecule.store.root/'inputs'/'plots'
        root.mkdir(exist_ok=True);dest=root/(name+'.fplotproj')
        if dest.exists() or any(getattr(ed,'_pending_path',None)==dest for ed in self.editors):dest=root/(name+'-'+uuid4().hex[:8]+'.fplotproj')
        editor._pending_path=dest
        return editor.save_to(dest)
    def release(self,editor):
        index=self.tabs.indexOf(editor)
        if index>=0:self.tabs.removeTab(index)
        self.editors.remove(editor);editor.autosave.stop();editor._discard_close=True;editor.close();self.retired.append(editor);self.prune()
        self.sync_controls()
    def prune(self):
        for editor in self.retired[:]:
            if editor.idle():self.retired.remove(editor);editor.deleteLater()
        if self.retired:QTimer.singleShot(30,self,self.prune)
    def close_tab(self,index):
        editor=self.tabs.widget(index)
        if editor and self.allow_leave(lambda:self.release(editor),[editor]):self.release(editor)
    def allow_leave(self,retry,editors=None):
        editors=self.editors if editors is None else editors
        if self._transition or self.request or any(ed.busy for ed in editors):
            self.status.setText('Дождитесь завершения операции Plot Studio.');return False
        dirty=[ed for ed in editors if ed.dirty]
        if not dirty:return True
        b=MessageBox.StandardButton
        choice=MessageBox.question(self.main,'Графики проекта','Сохранить изменённые графики в проект перед закрытием?',b.Save|b.Discard|b.Cancel,b.Save)
        if choice==b.Discard:return True
        if choice!=b.Save:return False
        self._transition=True;self.setEnabled(False)
        def advance(ok=True):
            if not ok or not dirty:
                self._transition=False;self.setEnabled(True)
                if ok:QTimer.singleShot(0,self,retry)
                else:self.status.setText('Не удалось сохранить графики.')
                return
            editor=dirty.pop(0)
            def finished(success):
                editor.writeFinished.disconnect(finished);advance(success)
            editor.writeFinished.connect(finished)
            try:
                root=self.main.molecule.store.root/'inputs'
                if not self.save_default(editor):finished(False)
            except (ValueError,MemoryError,OSError) as error:
                self.status.setText(str(error));finished(False)
        advance();return False
    def idle(self):return self.worker.idle() and all(editor.idle() for editor in self.editors+self.retired)
    def shutdown(self):
        self.request=None;self.worker.close()
        for editor in self.editors[:]:self.release(editor)
