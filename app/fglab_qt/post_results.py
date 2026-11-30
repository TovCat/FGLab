"""Postprocessing result catalogue and controls, independent of the next recipe."""
from pathlib import Path
from .auxiliary_dialog import present
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor,QPen,QPalette
from PySide6.QtWidgets import QWidget,QDialog,QComboBox,QMenu,QLabel,QStyle,QStyleOptionViewItem,QStyledItemDelegate,QButtonGroup
from .result_catalog import ResultCatalog,ResultDelegate
from .post_studio import caption, column, row, button
from .post_state import read_result,result_name,source_matches,tool_for,geometry_only
from fglab_core.density_properties import FIELDS

class PostResultDelegate(ResultDelegate):
    def __init__(self,catalog,owner):
        super().__init__(catalog);self.owner=owner
    def paint(self,painter,option,index):
        c=self.owner.post_colors;active=index.data(Qt.ItemDataRole.UserRole) in self.parent().active
        opt=QStyleOptionViewItem(option);selected=bool(opt.state&QStyle.StateFlag.State_Selected)
        if active:painter.fillRect(opt.rect,QColor(c['selected']))
        opt.state&=~QStyle.StateFlag.State_Selected
        opt.palette.setColor(QPalette.ColorRole.Text,QColor(c['ink']))
        QStyledItemDelegate.paint(self,painter,opt,index)
        if selected:
            painter.save();painter.setPen(QPen(QColor(c['accent']),1));painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(opt.rect.adjusted(1,1,-2,-2),4,4);painter.restore()

class PostResults:
    def build_viewer(self):
        area=self.stage.center
        self.viewer=QWidget();self.viewer.setObjectName('postViewer');self.viewer_layout=column(self.viewer,(1,1,1,1),3)
        top=QWidget();top.setObjectName('postViewerHead');head=column(top,(10,7,8,5),3);self.viewer_layout.addWidget(top)
        line=row();head.addLayout(line)
        self.viewer_title=caption('','title');line.addWidget(self.viewer_title,1)
        self.view_menu=button('Вид',self.viewer_options);line.addWidget(self.view_menu)
        self.export_menu=button('Экспорт',self.viewer_export);line.addWidget(self.export_menu)
        self.actions_menu=button('Действия',self.viewer_actions);line.addWidget(self.actions_menu)
        self.back_button=button('К результату',self.return_to_result);line.addWidget(self.back_button)
        self.viewer_meta=caption('','subtle');head.addWidget(self.viewer_meta)
        self.center_col.addWidget(self.viewer,1)
        self.catalog_panel=QWidget();self.catalog_panel.setObjectName('postCatalog');layout=column(self.catalog_panel,(8,5,8,6),4)
        top=row();layout.addLayout(top)
        self.result_count=caption('Результаты','heading');top.addWidget(self.result_count,1)
        self.result_filter=QComboBox();self.result_filter.addItem('Этот анализ',False);self.result_filter.addItem('Все для источника',True)
        self.result_filter.currentIndexChanged.connect(self.render_results)
        self.result_filter.activated.connect(lambda *a:self.app.autosave_project());top.addWidget(self.result_filter)
        self.filter_group=QButtonGroup(self.catalog_panel);self.filter_segments=QWidget();segments=row(self.filter_segments,3)
        for index in range(self.result_filter.count()):
            item=button(self.result_filter.itemText(index),lambda i=index:self.choose_result_filter(i))
            item.setCheckable(True);item.setChecked(index==self.result_filter.currentIndex());self.filter_group.addButton(item,index);segments.addWidget(item)
        top.addWidget(self.filter_segments);self.result_filter.hide()
        self.result_filter.currentIndexChanged.connect(lambda i:self.filter_group.button(i).setChecked(True) if self.filter_group.button(i) else None)
        self.results=ResultCatalog(self.catalog_panel,self.open_selected);self.results.setItemDelegate(PostResultDelegate(self.results,self))
        self.results.setFixedHeight(44);layout.addWidget(self.results)
        self.empty_results=caption('Нет результатов для выбранного анализа.','subtle');layout.addWidget(self.empty_results)
        show=button('Открыть',self.open_selected);top.addWidget(show);self.open_button=show
        show.setEnabled(False)
        self.results.recordSelected.connect(lambda keys:show.setEnabled(bool(keys)))
        self.center_col.addWidget(self.catalog_panel)
        self.results.itemExpanded.connect(self.fit_results)
        self.results.itemCollapsed.connect(self.fit_results)

    def choose_result_filter(self,index):
        if self.result_filter.currentIndex()==index:return
        self.result_filter.setCurrentIndex(index);self.app.autosave_project()

    def reflow_result_filter(self,width):
        if not hasattr(self,'filter_segments'):return
        compact=width<465
        self.result_filter.setVisible(compact);self.filter_segments.setVisible(not compact)

    def fit_results(self,*unused):
        view=self.results
        count=sum(1+(view.topLevelItem(i).childCount() if view.topLevelItem(i).isExpanded() else 0)
                  for i in range(view.topLevelItemCount()))
        unit=max(view.fontMetrics().height()+8,view.sizeHintForRow(0))
        view.setFixedHeight(max(32, min(4,max(1,count))*unit+4))

    def tool_title(self):
        from .post_state import TOOLS
        return TOOLS[self.tool][0]

    def update_viewer(self):
        result=self.summary if not self._sampling_preview else None
        if result:
            self.viewer_title.setText(result_name(result))
            source=result.get('source_wavefunction')
            method=self.source_label() if self.result_matches(result) else Path(source).name if source else 'Геометрия'
            self.viewer_meta.setText('Результат · '+method)
        else:
            self.viewer_title.setText(self.tool_title())
            name=getattr(self.source_molecule,'name','') if self.source_molecule is not None else 'Выберите геометрию'
            self.viewer_meta.setText(('Предпросмотр · '+self.render_mode.get()+' · ' if self._sampling_preview else '')+name)
        for b in (self.view_menu,self.export_menu,self.actions_menu):b.setVisible(bool(result))
        self.back_button.setVisible(bool(self._sampling_preview and self.summary))
        self.refresh_view_actions()

    def refresh_view_actions(self):
        if not hasattr(self,'views'):return
        page=self.views.currentWidget()
        visible=not self._sampling_preview and self.summary is not None
        self.view_menu.setVisible(visible and (page is self.plot_page or
                                  page is self.population_result_page or page is self.scatter_page or page is self.geometry_page and self.summary['mode'] in ('topology','isosurface')))
        self.export_menu.setEnabled(visible)

    def menu_at(self,button,items):
        menu=QMenu(button)
        from .theme_binding import style
        c=self.post_colors
        style(menu,f"QMenu{{background:{c['card']};color:{c['ink']};border:1px solid {c['rule']};padding:4px;}} "
                   f"QMenu::item{{color:{c['ink']};padding:5px 12px;}} QMenu::item:selected{{color:{c['ink']};background:{c['selected']};}} "
                   f"QMenu::item:disabled{{color:{c['dim']};}}")
        for name,operation,available in items:
            if operation is None:menu.addSeparator();continue
            action=menu.addAction(name);action.setEnabled(available)
            action.triggered.connect(lambda checked=False,fn=operation:self.safe(fn))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(button.mapToGlobal(button.rect().bottomLeft()))

    def viewer_options(self):
        mode=self.summary['mode'];page=self.views.currentWidget()
        if page is self.scatter_page:items=[('Обновить распределение',lambda:self.refresh_scatter(force=True),True)]
        elif mode=='topology':items=[('Список CP и видимость',self.show_cp_list,True)]
        elif page is self.plot_page:items=[('Оси, шкалы и оформление',self.plot_settings,True)]
        elif mode in ('charges','bond-orders','aromaticity','fukui-condensed'):items=[('Показать в 3D',lambda:self.views.setCurrentWidget(self.geometry_page),True)]
        else:items=[('Отрисовка 3D',self.preview.drawing,True)]
        self.menu_at(self.view_menu,items)

    def parameters_available(self):
        return bool(self.summary and (self.summary.get("source_wavefunction") or geometry_only(self.summary)) and self.result_matches(self.summary))

    def contour_available(self):
        from fglab_core.density_grid_cache import candidate
        return bool(self.summary and self.folder and self.parameters_available() and candidate(self.folder,self.summary))

    def viewer_actions(self):
        self.menu_at(self.actions_menu,[
            ('О результате',self.result_info,True),
            ('Взять параметры',self.take_parameters,self.parameters_available()),
            ('Новое изозначение',self.new_contour,self.contour_available()),
            ('Закрыть результат',self.hide_result,True)])

    def viewer_export(self):
        page=self.views.currentWidget();drawable=page in (self.geometry_page,self.plot_page,self.scatter_page)
        self.menu_at(self.export_menu,[('Данные · CSV',self.export_csv,True),('Текущий вид · PNG',self.export_png,drawable),
                                      ('Сетка · CUBE',self.export_cube,(self.folder/'field.cube').is_file())])

    def info_dialog(self,title,lines):
        dialog=QDialog(self);dialog.setWindowTitle(title);dialog.resize(540,320)
        layout=column(dialog,(10,10,10,10));body=caption('\n'.join(lines))
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        from PySide6.QtWidgets import QScrollArea
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(body);layout.addWidget(scroll,1)
        layout.addWidget(button('Закрыть',dialog.accept));body.setWordWrap(True);present(dialog,(510,260));return self.open_dialog(dialog)

    def result_info(self):
        s=self.summary
        lines=[result_name(s),'Результат: '+str(self.folder),'Волновая функция: '+str(s.get('source_wavefunction') or 'не сохранена или не требуется')]
        lines+=['',*self.parameter_notes(s)]
        lines+=['']+[str(x) for x in s.get('warnings',[])]
        return self.info_dialog('О результате',lines)

    def source_info(self):
        lines=[self.source_label(),str(self.source.get() or 'Геометрия не выбрана')]
        if self.source.get() and Path(self.source.get()).suffix.lower()=='.cif':
            lines+=['Молекула CIF: '+str(1+self.source_index.get())]
        if self.wave_folder:lines.append(str(self.wave_folder))
        if self.source_stamp:lines.append('Отпечаток геометрии: '+str(self.source_stamp))
        lines.append(self.source_health)
        return self.info_dialog('Сведения об источнике',lines)

    def result_matches(self,summary):
        return bool(summary and source_matches(summary,self.wave_folder,self.context_ref,self.source_stamp,self.app.store.root))

    def result_index(self):
        root=self.app.store.root
        if self._result_store!=self.app.store.identity:self._result_cache.clear();self._result_store=self.app.store.identity
        seen=set();items={}
        for record in self.app.store.calculations():
            if record['kind']!='density-postprocessing':continue
            folder=Path(record['folder']);path=folder/'summary.json'
            try:
                stamp=path.stat().st_mtime_ns
                if self._result_cache.get(folder,(None,))[0]!=stamp:self._result_cache[folder]=(stamp,read_result(folder))
                s=self._result_cache[folder][1]
                if not isinstance(s,dict) or not s.get('mode'):continue
                items[str(folder)]=(folder,s);seen.add(folder)
            except (OSError,ValueError):continue
        self._result_cache={k:v for k,v in self._result_cache.items() if k in seen}
        return items

    def refresh_results(self):
        if not self.ready:return
        self.all_results=self.result_index();self.render_results()

    def render_results(self,*unused):
        if not self.ready:return
        from fglab_core.density_grid_cache import category_identity
        rows=[];active=[];groups={};self.result_rows={}
        show_all=self.result_filter.currentData()
        for key,(folder,s) in self.all_results.items():
            if not self.result_matches(s) or not show_all and tool_for(s['mode'],s.get('field'))!=self.tool:continue
            self.result_rows[key]=folder
            is_active=folder==self.folder and not self._sampling_preview
            if s['mode']=='isosurface':
                try:group='grid:'+category_identity(s)
                except (KeyError,TypeError,ValueError):group='grid:'+key
                if group not in groups:
                    groups[group]=[{'key':group,'group':True,'text':result_name(s)+'  ·  '+str(s.get('settings',{}).get('spacing_a','—'))+' Å'}]
                groups[group].append({'key':key,'parent':group,'text':'Изозначение '+str(s.get('isovalue','—'))+
                    (' · '+FIELDS[s['overlay']][0] if s.get('overlay') in FIELDS else '')})
                if is_active:active.extend([group,key])
            else:
                rows.append({'key':key,'text':result_name(s)})
                if is_active:active.append(key)
        self.result_groups={key:[r['key'] for r in entries[1:]] for key,entries in groups.items()}
        for entries in groups.values():rows.extend(entries)
        if rows!=self.results.rows or set(active)!=self.results.active:self.results.set_rows(rows,active);self.fit_results()
        self.open_button.setEnabled(bool(self.results.selected_keys()))
        self.result_count.setText(f'Результаты · {sum(1 for row in rows if row["key"] in self.result_rows)}')
        self.empty_results.setText('Нет результатов для выбранного источника.' if show_all else 'Нет результатов для выбранного анализа.')
        self.empty_results.setVisible(not rows);self.results.setVisible(bool(rows))

    def open_selected(self):
        keys=self.results.selected_keys()
        if not keys:return
        key=keys[0]
        if key in self.result_groups:
            children=self.result_groups[key];key=next((k for k in children if self.result_rows[k]==self.folder),children[0])
        if key in self.result_rows:self.safe(lambda:self.load_result(self.result_rows[key],adopt=False))

    def open_library(self):
        self.refresh_results()
        dialog=QDialog(self);dialog.setWindowTitle('Результаты проекта · Постпроцессинг');dialog.resize(680,420)
        layout=column(dialog,(9,9,9,9))
        from PySide6.QtWidgets import QLineEdit
        search=QLineEdit();search.setPlaceholderText('Свойство, источник, папка…');layout.addWidget(search)
        def choose():
            keys=listing.selected_keys()
            if keys and keys[0] in self.all_results:
                self.safe(lambda:self.load_result(self.all_results[keys[0]][0],adopt=True));dialog.accept()
        listing=ResultCatalog(dialog,choose);listing.setItemDelegate(PostResultDelegate(listing,self));layout.addWidget(listing,1)
        note=caption('','subtle');layout.addWidget(note)
        go=button('Открыть',choose);go.setEnabled(False);layout.addWidget(go)
        def select(keys):
            go.setEnabled(bool(keys))
            foreign=bool(keys and keys[0] in self.all_results and not self.result_matches(self.all_results[keys[0]][1]))
            go.setText('Перейти к источнику результата' if foreign else 'Открыть')
            note.setText('Другой источник. Если входные файлы недоступны, откроется сохранённый результат.' if foreign else '')
        def draw(*unused):
            q=search.text().casefold().strip();entries=[]
            for key,(folder,s) in self.all_results.items():
                title=result_name(s);wave=s.get('source_wavefunction')
                tail=(Path(wave).name if wave else 'Геометрия')+' · '+folder.name
                if q in (title+' '+tail+' '+str(folder)).casefold():entries.append({'key':key,'text':title+' · '+tail})
            listing.set_rows(entries);select(listing.selected_keys())
        listing.recordSelected.connect(select);search.textChanged.connect(draw);draw()
        return self.open_dialog(dialog)
