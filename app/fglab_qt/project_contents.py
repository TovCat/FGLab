"""Native Qt project files, geometry lineage and calculation history."""
from pathlib import Path
from html import escape
from PySide6.QtCore import Qt,QEvent,QTimer,QSignalBlocker,QSize,QRectF
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QSplitter,QTextBrowser,QPushButton,QFrame,QWidget,QButtonGroup,QHeaderView,QLineEdit)
from fglab_core.gui_themes import palette
from .record_table import RecordTable
from .atom_table import RowFocusDelegate
from PySide6.QtGui import QColor,QFontMetrics
from PySide6.QtWidgets import QStyle,QStyleOptionViewItem
from .studio_components import ElidedLabel
from .message_boxes import MessageBox

class ContentsDelegate(RowFocusDelegate):
    def paint(self,painter,option,index):
        if index.column()!=1 or not index.data():return super().paint(painter,option,index)
        opt=QStyleOptionViewItem(option);self.initStyleOption(opt,index)
        opt.text='';opt.state&=~QStyle.StateFlag.State_HasFocus
        opt.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem,opt,painter,opt.widget)
        value=str(index.data())
        c=self.parent().window()._colors
        light=QColor(c['paper']).lightnessF()>.65
        state=value.casefold()
        bg,fg=(c['panel'],c['muted'])
        if light:
            if state in ('complete','completed','доступен'):bg,fg='#e8f3ed','#3c715d'
            elif state in ('running','pending','queued'):bg,fg='#faf0e3','#956436'
            elif state in ('нет файла','failed','cancelled','error'):bg,fg='#f8ebeb','#9b5055'
        painter.save();font=painter.font();font.setPixelSize(10);painter.setFont(font)
        fm=QFontMetrics(font);value=fm.elidedText(value,Qt.TextElideMode.ElideRight,int(opt.rect.width())-18)
        width=min(opt.rect.width()-6,fm.horizontalAdvance(value)+14)
        rt=QRectF(opt.rect.x()+3,opt.rect.center().y()-9,width,18)
        painter.setRenderHint(painter.RenderHint.Antialiasing);painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(bg));painter.drawRoundedRect(rt,4,4)
        painter.setPen(QColor(fg));painter.drawText(rt,Qt.AlignmentFlag.AlignCenter,value);painter.restore()

class ProjectContents(QDialog):
    def __init__(self,services):
        super().__init__(services.window());self.app=services;self.project_root=services.store.root
        self.setWindowTitle('Содержимое проекта · FGLab');self.resize(1000,655);self.setMinimumSize(680,430)
        col=QVBoxLayout(self);col.setContentsMargins(0,0,0,0);col.setSpacing(0)
        head=QFrame();head.setObjectName('contentsHead');row=QHBoxLayout(head);row.setContentsMargins(20,13,20,13)
        self.badge_icon=QLabel();self.badge_icon.setFixedSize(35,35);row.addWidget(self.badge_icon)
        titles=QVBoxLayout();titles.setSpacing(2);row.addLayout(titles,1)
        title=QLabel('Содержимое проекта');title.setObjectName('contentsTitle');titles.addWidget(title)
        subtitle=QLabel('Исходные геометрии, связанные расчёты и файлы проекта');subtitle.setObjectName('contentsSubtitle');titles.addWidget(subtitle);col.addWidget(head)
        bar=QFrame();bar.setObjectName('contentsProject');row=QHBoxLayout(bar);row.setContentsMargins(20,9,20,9)
        self.folder_icon=QLabel();self.folder_icon.setFixedSize(30,30);row.addWidget(self.folder_icon)
        labels=QVBoxLayout();labels.setSpacing(0);row.addLayout(labels,1)
        self.name=ElidedLabel('');self.name.setTextFormat(Qt.TextFormat.PlainText);self.name.setObjectName('contentsProjectName');labels.addWidget(self.name)
        self.caption=ElidedLabel('');self.caption.setObjectName('contentsPath');self.caption.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse);labels.addWidget(self.caption)
        self.project_badge=QLabel();self.project_badge.setObjectName('contentsBadge');row.addWidget(self.project_badge);col.addWidget(bar)
        body=QWidget();body.setObjectName('contentsBody');layout=QVBoxLayout(body);layout.setContentsMargins(16,14,16,14)
        self.split=QSplitter(Qt.Orientation.Horizontal);self.split.setChildrenCollapsible(False);self.split.setHandleWidth(12);layout.addWidget(self.split);col.addWidget(body,1)
        left=QFrame();left.setObjectName('contentsCard');left.setMinimumWidth(385);lc=QVBoxLayout(left);lc.setContentsMargins(0,0,0,0);lc.setSpacing(0)
        tools=QWidget();tl=QVBoxLayout(tools);tl.setContentsMargins(12,9,12,10);tl.setSpacing(6)
        headings=QHBoxLayout();label=QLabel('Файлы и расчёты');label.setObjectName('contentsSection');headings.addWidget(label,1)
        self.counts=QLabel();self.counts.setObjectName('contentsMuted');headings.addWidget(self.counts);tl.addLayout(headings)
        filters=QHBoxLayout();filters.setSpacing(4);self.search=QLineEdit();self.search.setPlaceholderText('Поиск по содержимому');self.search.setClearButtonEnabled(True);self.search.setMinimumWidth(90);self.search.setAccessibleName('Поиск по содержимому')
        filters.addWidget(self.search,1);self.filters=QButtonGroup(self);self.filters.setExclusive(True)
        for i,text in enumerate(('Все','Геометрии','Расчёты','Файлы')):
            b=QPushButton(text);b.setObjectName('contentsFilter');b.setCheckable(True);b.setChecked(i==0);self.filters.addButton(b,i);filters.addWidget(b)
        self.filters.idClicked.connect(self.apply_filter);tl.addLayout(filters);lc.addWidget(tools)
        self.tree=RecordTable(self,[('status','Состояние')],tree=True);self.tree.setObjectName('contentsTree');self.tree.setItemDelegate(ContentsDelegate(self.tree));self.tree.setHeaderLabels(['Файл / расчёт','Состояние'])
        self.tree.header().setStretchLastSection(False);self.tree.header().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch);self.tree.header().setSectionResizeMode(1,QHeaderView.ResizeMode.Fixed);self.tree.setColumnWidth(1,102)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideMiddle);self.tree.setIndentation(17);self.tree.setIconSize(QSize(15,15));lc.addWidget(self.tree,1);self.split.addWidget(left)
        self.empty=QLabel();self.empty.setObjectName('contentsMuted');self.empty.setMargin(12);self.empty.setWordWrap(True);self.empty.hide();lc.addWidget(self.empty)
        right=QFrame();right.setObjectName('contentsCard');right.setMinimumWidth(228);rc=QVBoxLayout(right);rc.setContentsMargins(0,0,0,0);rc.setSpacing(0)
        title=QLabel('Сведения об объекте');title.setObjectName('contentsDetailHeader');rc.addWidget(title)
        self.details=QTextBrowser();self.details.setObjectName('contentsDetails');self.details.setOpenExternalLinks(False);self.details.document().setDocumentMargin(16);rc.addWidget(self.details,1);self.split.addWidget(right);self.split.setSizes([540,410])
        footer=QFrame();footer.setObjectName('contentsFooter');line=QHBoxLayout(footer);line.setContentsMargins(17,14,17,14)
        self.selection_caption=ElidedLabel('Нет выделения');self.selection_caption.setObjectName('contentsMuted');line.addWidget(self.selection_caption,1)
        self.open_button=QPushButton('Открыть');self.open_button.setObjectName('contentsOpen');self.open_button.clicked.connect(self.open_selected);self.open_button.setAutoDefault(False);line.addWidget(self.open_button)
        self.delete_button=QPushButton('Удалить из проекта');self.delete_button.setObjectName('contentsDelete');self.delete_button.clicked.connect(self.delete_selected);line.addWidget(self.delete_button)
        for title,action in [('Обновить',self.refresh),('Закрыть',self.close)]:
            button=QPushButton(title);button.setAutoDefault(False);button.clicked.connect(action);line.addWidget(button)
        col.addWidget(footer)
        self.tree.recordSelected.connect(self.describe);self.tree.recordActivated.connect(lambda *a:self.open_selected())
        self.tree.installEventFilter(self)
        self.search_timer=QTimer(self);self.search_timer.setSingleShot(True);self.search_timer.setInterval(100);self.search_timer.timeout.connect(self.apply_filter)
        self.search.textChanged.connect(lambda:self.search_timer.start());self.search.returnPressed.connect(self.apply_filter)
        self.busy_timer=QTimer(self);self.busy_timer.setInterval(250);self.busy_timer.timeout.connect(self.sync_actions)
        self.set_theme();self.refresh()

    def eventFilter(self,watched,event):
        if watched is self.tree and event.type()==QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter):
            self.open_selected();return True
        return super().eventFilter(watched,event)

    def showEvent(self,event):
        super().showEvent(event);self.set_theme();self.describe();self.busy_timer.start()

    def hideEvent(self,event):
        self.busy_timer.stop();super().hideEvent(event)

    def set_theme(self):
        from .icons import icon
        from .molecule_result_studio import colors
        prefs=self.app.preferences;c=colors(prefs);self._colors=c
        if (prefs.get('gui_theme') in (None,'graphite','teal') and prefs.get('gui_light_panels',True) is not False and not prefs.get('gui_colors')):
            c={**c,'bg':'#eef4f1','paper':'#ffffff','panel':'#f4f8f6','selected':'#d8eeea','ink':'#29414b','muted':'#567178','accent':'#176e72'}
        p=palette(prefs)
        self._colors=c
        self.setStyleSheet(f'''
          QFrame#contentsHead {{background:{p['header']};border-bottom:1px solid {p['headerBorder']};}}
          QLabel#contentsTitle {{color:{p['ink']};font-size:18px;font-weight:650;}}
          QLabel#contentsSubtitle {{color:{p['muted']};font-size:12px;}}
          QFrame#contentsProject,QFrame#contentsFooter {{background:{c['panel']};border-bottom:1px solid {c['rule']};}}
          QWidget#contentsBody {{background:{c['bg']};}}
          QSplitter::handle {{background:{c['bg']};}}
          QFrame#contentsCard {{background:{c['paper']};border:1px solid {c['border']};border-radius:8px;}}
          QLabel#contentsSection,QLabel#contentsProjectName {{color:{c['ink']};font-weight:650;}}
          QLabel#contentsDetailHeader {{background:{c['panel']};color:{c['ink']};padding:11px 15px;border-bottom:1px solid {c['rule']};font-weight:650;}}
          QLabel#contentsPath,QLabel#contentsMuted {{color:{c['muted']};font-size:11px;}}
          QLabel#contentsBadge {{color:{c['accent']};background:{c['selected']};padding:4px 8px;border-radius:5px;font-size:11px;}}
          QLineEdit {{background:{c['panel']};color:{c['ink']};border:1px solid {c['border']};border-radius:6px;padding:5px 7px;}}
          QPushButton {{background:{c['paper']};color:{c['ink']};border:1px solid {c['border']};border-radius:6px;padding:6px 11px;}}
          QPushButton:hover {{background:{c['hover']};}}
          QPushButton:focus,QLineEdit:focus {{border-color:{c['accent']};}}
          QPushButton#contentsFilter {{padding:5px 6px;font-size:11px;border-color:transparent;color:{c['muted']};background:{c['panel']};}}
          QPushButton#contentsFilter:checked {{background:{c['selected']};color:{c['accent']};border-color:{c['border']};}}
          QPushButton#contentsOpen {{background:{c['accent']};color:#fff;border-color:{c['accent']};}}
          QPushButton#contentsDelete {{color:#b0575d;}}
          QPushButton:disabled {{color:{c['dim']};background:{c['panel']};border-color:{c['rule']};}}
          QTreeWidget#contentsTree,QTextBrowser#contentsDetails {{background:{c['paper']};color:{c['ink']};border:0;selection-background-color:{c['selected']};selection-color:{c['ink']};}}
          QTreeWidget#contentsTree::item {{height:33px;border-bottom:1px solid {c['panel']};}}
          QTreeWidget#contentsTree::item:selected {{background:{c['selected']};color:{c['ink']};}}
          QScrollBar:vertical {{background:{c['panel']};width:10px;margin:0;}}
          QScrollBar::handle:vertical {{background:{c['scroll']};border:0;border-radius:4px;min-height:22px;}}
          QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0;}}
          QHeaderView {{border:0;}}
          QHeaderView::section {{background:{c['panel']};color:{c['muted']};border:0;border-bottom:1px solid {c['rule']};padding:7px;font-size:11px;}}
        ''')
        dpr=self.devicePixelRatioF()
        self.badge_icon.setPixmap(icon('work:layers',p['accent'],24,dpr).pixmap(QSize(24,24),dpr))
        self.folder_icon.setPixmap(icon('work:up-folder',c['accent'],19,dpr).pixmap(QSize(19,19),dpr))

    def sync_actions(self):
        record=self.selected()
        busy=self.app.busy or getattr(self.app.window(),'_project_switching',False)
        valid=bool(record and not busy and self.project_root==self.app.store.root)
        self.open_button.setEnabled(valid and record['entry_kind']!='geometry_missing')
        self.delete_button.setEnabled(valid and (record['entry_kind']!='geometry_missing' or Path(record['path']).suffix.lower()=='.cif'))

    def describe(self,*unused):
        record=self.selected();c=self._colors
        selected=self.tree.selectedItems();name=selected[0].text(0) if selected else ''
        self.selection_caption.setText('Выбрано: '+name if name else 'Нет выделения')
        if not record:
            title=name or 'Сведения об объекте'
            hint='Группа записей проекта.' if name else 'Выберите геометрию, расчёт или файл слева.'
            self.details.setHtml(f'<h3>{escape(title)}</h3><p>{escape(hint)}</p>')
        else:
            kind=record.get('label') or ('Геометрия' if record.get('_kind')=='geometry' else 'Файл проекта')
            meta=[('Тип',kind),('Состояние',record.get('status') or selected[0].text(1))]
            if record.get('geometry_links'):
                meta.append(('Источник','; '.join(r['name'] for r in record['geometry_links'] if r.get('name'))))
            if record.get('size') is not None:meta.append(('Размер',f"{record['size']:,} байт".replace(',',' ')))
            fields=''.join(f'<p><b>{escape(k)}:</b> {escape(str(v))}</p>' for k,v in meta if v)
            description=escape(record.get('description') or '');path=escape(str(record.get('path','')))
            self.details.setHtml(f'<h2 style="color:{c["ink"]}">{escape(name)}</h2>{fields}<hr><b>Описание и параметры</b><p>{description.replace(chr(10),"<br>")}</p><b>Путь</b><p>{path}</p>')
        self.sync_actions()

    def apply_filter(self,*unused):
        query=tuple(self.search.text().casefold().replace('ё','е').split())
        category=self.filters.checkedId()
        matched=set()
        for key,kind,haystack in self._search_index:
            if (category==0 or category==kind) and all(word in haystack for word in query):
                item=self.tree.records[key]
                while item:
                    matched.add(item.data(0,Qt.ItemDataRole.UserRole));item=item.parent()
        filtered=bool(query or category>0)
        outer=self.tree.updatesEnabled();self.tree.setUpdatesEnabled(False)
        try:
            if filtered and self._unfiltered_expansion is None:self._unfiltered_expansion={k:i.isExpanded() for k,i in self.tree.records.items()}
            for key,item in self.tree.records.items():
                item.setHidden(filtered and key not in matched)
                if filtered and key in matched and item.childCount():item.setExpanded(True)
                elif not filtered and self._unfiltered_expansion is not None:item.setExpanded(self._unfiltered_expansion.get(key,item.isExpanded()))
            if not filtered:self._unfiltered_expansion=None
            if any(key not in matched for key in self.tree.selected_keys()) and filtered:self.tree.clearSelection();self.tree.setCurrentItem(None)
            self.empty.setText('Ничего не найдено.' if filtered else 'В проекте пока нет файлов и расчётов.')
            self.empty.setVisible(not matched if filtered else not self.tree.records)
        finally:self.tree.setUpdatesEnabled(outer)
        self.describe()

    def open_selected(self):
        record=self.selected()
        if not record or record['entry_kind']=='geometry_missing' or self.app.busy or getattr(self.app.window(),'_project_switching',False):return
        if self.project_root!=self.app.store.root:self.refresh();return
        try:
            opened=self.app.load_project_input(record['path']) if record['entry_kind']=='input' else self.app.load_project_calculation(record)
            if opened:self.hide();self.app.window().raise_()
        except Exception as error:MessageBox.warning(self,'Содержимое проекта',str(error))

    def refresh(self):
        from .icons import icon
        same=self.project_root==self.app.store.root
        selected=self.tree.selected_keys() if same else ()
        existing=getattr(self,'_unfiltered_expansion',None)
        expansion=(existing if existing is not None else {k:i.isExpanded() for k,i in self.tree.records.items()}) if same else {}
        scroll=self.tree.verticalScrollBar().value() if same else 0
        self.caption.setText(str(self.app.store.root));self.caption.setToolTip(str(self.app.store.root))
        temporary=self.app.store.temporary
        main=self.app.window();project=getattr(getattr(main,'surface',None),'values',{})
        self.name.setText(str(project.get('project_name') or ('Без проекта' if temporary else self.app.store.root.name)));self.name.setToolTip(self.name.text())
        self.project_badge.setText('Временный проект' if temporary else 'Сохранённый проект')
        self.tree.setUpdatesEnabled(False)
        try:
            with QSignalBlocker(self.tree),self.app.store.catalog_snapshot():
                self.rebuild_records()
                self._search_index=[];geometry=files=0;calculations=set();dpr=self.devicePixelRatioF()
                for key,item in self.tree.records.items():
                    r=self.records.get(key)
                    category=0 if not r else 1 if r.get('_kind')=='geometry' else 2 if r['entry_kind']=='calculation' else 3
                    glyph={0:'up-folder',1:'cube',2:'list',3:'table'}[category]
                    item.setIcon(0,icon('work:'+glyph,self._colors['accent'],15,dpr));item.setToolTip(0,item.text(0))
                    if key in expansion:item.setExpanded(expansion[key])
                    if r:
                        geometry+=category==1;files+=category==3
                        if category==2:calculations.add(r['path'])
                    value=' '.join((item.text(0),item.text(1),str(r or ''))).casefold().replace('ё','е')
                    self._search_index.append((key,category,value))
                self.counts.setText(f'{geometry} геом. · {len(calculations)} расч. · {files} файлов')
                self.tree.select_keys(selected);self.tree.verticalScrollBar().setValue(scroll)
                self._unfiltered_expansion=None;self.apply_filter()
        finally:self.tree.setUpdatesEnabled(True)

    def rebuild_records(self):
        self.project_root = self.app.store.root
        self.records = {}
        self.tree.clear()

        calculations = self.app.store.calculations()
        geometries = self.app.store.geometries(include_missing=True)
        by_id = {r['id']: r for r in geometries}
        self.geometry_nodes = {}
        for calculation in calculations:
            for link in calculation.get('geometry_links', []):
                by_id.setdefault(link['id'], {**link, 'available': False})
        for i, row in enumerate(by_id.values()):
            key = 'geometry:' + row['id']
            self.geometry_nodes[row['id']] = key
            name = row['name'] + (' (исходный файл удалён / недоступен)' if not row.get('available') else '')
            description = 'Геометрия проекта: ' + row['name'] + '\nSHA256: ' + row['sha256'] + '\nПуть: ' + row['path']
            self.records[key] = {**row, 'description': description, '_kind':'geometry', 'entry_kind': 'input' if row.get('available') else 'geometry_missing'}
            self.tree.add_record(key=key, label=name, values=('Доступен' if row.get('available') else 'Нет файла',), expanded=True)
        for i, record in enumerate(calculations):
            ids = [link['id'] for link in record.get('geometry_links', [])] + record.get('geometry_context', {}).get('geometry_ids', [])
            parents = list(dict.fromkeys((self.geometry_nodes[ident] for ident in ids if ident in self.geometry_nodes)))
            if not parents:
                if not 'unresolved' in self.tree.records:
                    self.tree.add_record(key='unresolved', label='Источник геометрии не установлен', expanded=True)
                parents = ['unresolved']
            for j, parent in enumerate(parents):
                context = record.get('geometry_context')
                if context:
                    from fglab_core.molecule_context import CATEGORIES, variant_label
                    category = parent + '_' + context.get('category','')
                    if not category in self.tree.records:
                        self.tree.add_record(key=category, label=CATEGORIES.get(context.get('category',''),'Геометрия расчёта'), expanded=True, parent=parent)
                    parent = category
                    if context.get('category','') == 'optimized':
                        variant = parent + '_' + context['variant_id']
                        if not variant in self.tree.records:
                            self.tree.add_record(key=variant, label=variant_label(context), expanded=True, parent=parent)
                        parent = variant
                from fglab_core.molecule_variants import geometry_only
                if context and context.get('category','') == 'optimized' and geometry_only(record):
                    if parent not in self.records:
                        self.records[parent] = {**record, 'entry_kind': 'calculation', 'path': record['folder']}
                        self.tree.records[parent].setText(1,record['status'])
                        continue
                key = 'calc:' + record['folder'] + ':' + parent
                self.records[key] = {**record, 'entry_kind': 'calculation', 'path': record['folder']}
                self.tree.add_record(key=key, label=record['label'] + ' · ' + record['name'], values=(record['status'],), parent=parent)
        other = [r for r in self.app.store.inputs() if Path(r['path']).suffix.lower() not in __import__('fglab_core.project_geometry', fromlist=['FORMATS']).FORMATS]
        if other:
            self.tree.add_record(key='other', label='Прочие файлы проекта', expanded=True)
        for i, row in enumerate(other):
            key = 'file:' + row['path']
            self.records[key] = {**row, 'entry_kind': 'input'}
            self.tree.add_record(key=key, label=row['name'], parent='other')


    def selected(self):
        rows = self.tree.selected_keys()
        return self.records.get(rows[0]) if rows else None

    def delete_selected(self):
        record = self.selected()
        if not record or self.app.busy or getattr(self.app.window(),'_project_switching',False):
            return
        if self.project_root != self.app.store.root:
            self.refresh()
            return
        cif = record['entry_kind'] in ('input', 'geometry_missing') and Path(record['path']).suffix.lower() == '.cif'
        if record['entry_kind'] == 'geometry_missing' and (not cif):
            return
        message = 'Удалить из проекта «' + record['name'] + '»?\n'
        try:
            if cif:
                from fglab_core.project_removal import cif_plan
                plan = cif_plan(self.app.store, record['path'])
                message += f"CIF будет окончательно удалён из папки проекта вместе со всеми связанными результатами расчётов ({len(plan['calculations'])}), включая зависимые расчёты. Это действие нельзя отменить."
            elif record['entry_kind'] == 'calculation':
                message += 'Будет удалена папка этого расчёта со всеми её файлами.'
            else:
                message += 'Будет удалена копия исходного файла в проекте.'
            if not MessageBox.question(self,'Удаление из проекта',message)==MessageBox.StandardButton.Yes:
                return
            if self.project_root!=self.app.store.root or self.app.busy or getattr(self.app.window(),'_project_switching',False):return
            self.app.remove_project_entry(record['path'], record['entry_kind'])
            self.refresh()
        except Exception as error:
            MessageBox.warning(self, 'Удаление из проекта', str(error))
