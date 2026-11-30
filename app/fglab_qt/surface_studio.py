"""Scenario state for the Surface workspace; the scientific engines stay shared."""
from copy import deepcopy
from pathlib import Path
import json
import numpy as np
from PySide6.QtCore import Qt,QSignalBlocker
from PySide6.QtWidgets import (QComboBox,QHBoxLayout,QVBoxLayout,QBoxLayout,QPushButton,QWidget,QMenu,
    QInputDialog,QLabel,QStackedWidget,QButtonGroup,QGroupBox)
from fglab_core.docking import DockingState,Pose,find_bonds
from fglab_core.camera import Camera
from .original_surface import GEOMETRY,DOCK_DEFAULTS
from .original_energy import DEFAULTS
from .detail_rows import DetailRows

TITLES={'scan':'Потенциальная энергия','point':'Докинг','esp':'ESP · поле подложки'}
SUBSTRATE=set(GEOMETRY.values())|{'block','bond_scale','termination_mode','molecular_states'}
RESULT_DIAGNOSTIC={'COMPLETE':'Готово','PARTIAL_FAILED_POINTS':'Частичная карта: есть пропуски',
                   'PRELIMINARY_PBC_NOT_CONVERGED':'Предварительно: PBC не сошлось'}

def energy_kind(summary):
    settings=summary.get('settings') or {}
    mode=settings.get('mode')
    if mode in ('scan','point'):return mode
    grid=(settings.get('nx'),settings.get('ny'))
    if isinstance(summary.get('points'),int) and summary['points']>1:return 'scan'
    if summary.get('points') is None and all(isinstance(n,int) and n>0 for n in grid) and grid[0]*grid[1]>1:return 'scan'
    return None

class SurfaceScenarios:
    def update_launch_state(self,*_):
        if not hasattr(self,'energy'):return
        ready=bool(self.store and getattr(self,'_surface_valid',False) and self.state.surface is not None and not self.busy() and not self._suspended)
        self.calculate_button.setEnabled(ready)
        self.energy.start_button.setEnabled(ready and self.state.molecule is not None)
        self.pose_group.setEnabled(self.state.molecule is not None)
        if hasattr(self,'_copy_action'):
            self._copy_action.setEnabled(bool(self.substrate_snapshot().get('cif') if self.section=='result' else self.values.get('cif')))

    def init_surface_work(self,column):
        self.inspector=QStackedWidget();self.inspector.setObjectName('surfaceInspector')
        self.inspector.addWidget(self.left)
        self.view_heading=QWidget();self.view_heading.setObjectName('surfaceViewHeading')
        line=QHBoxLayout(self.view_heading);line.setContentsMargins(9,5,8,5);line.setSpacing(4)
        self.view_title=QLabel();self.view_title.setWordWrap(True);line.addWidget(self.view_title,1)
        self.result_badge=QLabel();self.result_badge.setObjectName('surfaceBadge');line.addWidget(self.result_badge);self.result_badge.hide()
        self.view_choices=QButtonGroup(self);self.view_choices.setExclusive(True)
        self.view_buttons={}
        for key,title,tip in [('2d','Карта','Показать карту или вид сверху'),('3d','3D','Показать трёхмерную сцену'),('both','Рядом','Показать карту и 3D рядом')]:
            button=QPushButton(title);button.setCheckable(True);button.setToolTip(tip)
            button.clicked.connect(lambda checked=False,k=key:self.set_surface_representation(k))
            self.view_choices.addButton(button);self.view_buttons[key]=button;line.addWidget(button)
        column.addWidget(self.view_heading)
        self.work_views=QStackedWidget();self.work_views.addWidget(self.panes)
        empty=QWidget();empty.setObjectName('surfaceEmpty');layout=QVBoxLayout(empty)
        layout.addStretch();msg=QLabel('Пока нет результата');msg.setAlignment(Qt.AlignmentFlag.AlignCenter);layout.addWidget(msg)
        button=QPushButton('Перейти к подготовке');button.setProperty('transferRole','primary')
        button.clicked.connect(lambda:self.open_scenario(self.scenario,'prepare'))
        layout.addWidget(button,0,Qt.AlignmentFlag.AlignHCenter);layout.addStretch()
        self.work_views.addWidget(empty);column.addWidget(self.work_views,1)
        from PySide6.QtWidgets import QGridLayout
        self.preflight=QWidget();self.preflight.setObjectName('surfacePlan');card=QGridLayout(self.preflight);card.setContentsMargins(11,6,11,6);card.setHorizontalSpacing(10);card.setVerticalSpacing(1);card.setColumnStretch(1,1);column.addWidget(self.preflight)
        self.plan_title=QLabel();self.plan_title.setProperty('planTitle',True);card.addWidget(self.plan_title,0,0,1,2);self.plan_rows=[]
        for i in range(4):
            label=QLabel();value=QLabel();value.setWordWrap(True);value.setAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter);self.plan_rows.append((label,value));card.addWidget(label,i+1,0);card.addWidget(value,i+1,1)
        self.result_legend=QLabel();self.result_legend.setObjectName('surfaceLegend');self.result_legend.setWordWrap(True)
        column.addWidget(self.result_legend);column.addWidget(self.map_actions)

    def build_result_actions(self):
        from .wrap_layout import WrapLayout
        self.map_actions=QWidget();actions=WrapLayout(self.map_actions,gap=5)
        self.ascii_button=QPushButton('Данные · ASCII');self.ascii_button.clicked.connect(lambda:self.export_ascii() if self.scenario=='esp' else self.energy.export_ascii());actions.addWidget(self.ascii_button)
        self.image_button=QPushButton('Карта → PNG / SVG');self.image_button.clicked.connect(self.export_result_image);actions.addWidget(self.image_button)
        self.result_xyz=QPushButton('Геометрия → XYZ');menu=QMenu(self.result_xyz)
        menu.addAction('Только гость',lambda:self.export_result_xyz(False))
        menu.addAction('Подложка и гость',lambda:self.export_result_xyz(True))
        self.result_xyz.setMenu(menu);actions.addWidget(self.result_xyz)

    def export_result_image(self):
        if self.scenario=='point':self.export_png()
        elif self.scenario=='esp':self.export_map()
        else:self.energy.export_png()

    def build_surface_inspector(self):
        from .wizard_forms import scroll_page
        self.result_scroll,inner=scroll_page();layout=inner.layout()
        layout.setContentsMargins(8,8,8,8);layout.setSpacing(7)
        self.result_heading=QLabel();self.result_heading.setWordWrap(True);layout.addWidget(self.result_heading)
        self.esp_inspector=QGroupBox('Отсчёт на плоскости');box=QVBoxLayout(self.esp_inspector)
        self.esp_readout=QLabel();self.esp_readout.setWordWrap(True);box.addWidget(self.esp_readout)
        from .wrap_layout import WrapLayout
        buttons=QWidget();box.addWidget(buttons);row=WrapLayout(buttons,gap=4)
        for title,minimum in [('К минимуму',True),('К максимуму',False)]:
            button=QPushButton(title);button.clicked.connect(lambda checked=False,m=minimum:self.map_plot.select_extreme(m) if self.map_plot is not None else None);row.addWidget(button)
        self.display_card=QGroupBox('Отображение ESP');controls=QVBoxLayout(self.display_card)
        controls.addWidget(self.map_header)
        layer=QPushButton('Слой в 3D…');layer.clicked.connect(self.display_options);controls.addWidget(layer)
        layout.addWidget(self.esp_inspector);layout.addWidget(self.display_card);layout.addWidget(self.energy.result_info)
        self.provenance=QGroupBox('Происхождение');meta=QVBoxLayout(self.provenance)
        self.result_source=DetailRows(('Подложка','Грань','Метод','Уровень теории','Сетка','Успешные точки','Граница','Высота над поверхностью','Ноль потенциала','Статус'));meta.addWidget(self.result_source)
        diag=QPushButton('Диагностика');diag.clicked.connect(self.show_result_diagnostic);meta.addWidget(diag)
        copy=QPushButton('Взять параметры');copy.clicked.connect(self.take_result);meta.addWidget(copy)
        layout.addWidget(self.provenance)
        self.history_button=QPushButton('Открыть историю');self.history_button.clicked.connect(self.open_history);layout.addWidget(self.history_button)
        layout.addStretch();self.inspector.addWidget(self.result_scroll)

    def style_surface_work(self,p):
        if p['paperWorkbench']:
            card,ink,rule,selected,accent='#f7faf8','#23363d','#d6e1dc','#e5f2ed','#176e72'
        else:card,ink,rule,selected,accent=(p[k] for k in ('panel','ink','outline','selected','accent'))
        from .icons import icon
        from .control_states import paper_disabled
        graphite=p['paperWorkbench']
        surface='#edf2ef' if graphite else p['shell']
        self.setObjectName('surfaceWorkspace')
        self.setStyleSheet(f'QWidget#surfaceWorkspace {{background:{surface};}}')
        for button,key in [(self.scenario_buttons['scan'],'map'),(self.scenario_buttons['point'],'guest'),(self.scenario_buttons['esp'],'cube'),(self.section_buttons['prepare'],'settings'),(self.section_buttons['result'],'map'),(self.history_command,'layers'),(self.context_more,'more')]:
            button.setIcon(icon('work:'+key,p['ink'],15,self.devicePixelRatioF()))
        for button in (self.ascii_button,self.result_xyz,self.image_button):
            button.setIcon(icon('work:download',ink,14,self.devicePixelRatioF()))
        dim='#52676b' if p['paperWorkbench'] else p['muted']
        field='#ffffff' if p['paperWorkbench'] else p['raised']
        self.inspector._studio_combo_colors=dict(paper=field,ink=ink,border=rule,hover=selected,
                                               selected=selected,accent=accent,dim=dim,panel=card)
        from .theme_binding import style,style_roles
        for w in (self.view_heading,self.work_views.widget(1)):
            name=w.objectName()
            style(w,f"QWidget#{name} {{background:{card};border:1px solid {rule};border-radius:7px;}}"
                    f"QLabel,QGroupBox {{color:{ink};}} QPushButton {{background:{card};color:{ink};border-color:{rule};}}"
                    f"QPushButton:checked,QPushButton:hover {{background:{selected};border-color:{accent};}}"
                    f"QPushButton:focus {{border-color:{accent};}}")
        css=f'''
          QWidget#surfaceInspector {{background:{card};border:1px solid {rule};border-radius:7px;}}
          QWidget#surfaceInspector QWidget {{background:{card};color:{ink};}}
          QWidget#surfaceInspector QLabel {{background:transparent;}}
          QWidget#surfaceInspector QGroupBox {{border:1px solid {rule};border-radius:6px;margin-top:10px;padding-top:8px;}}
          QWidget#surfaceInspector QGroupBox::title {{subcontrol-origin:margin;left:8px;padding:0 3px;color:{dim};}}
          QWidget#surfaceInspector QLineEdit,QWidget#surfaceInspector QTableView {{background:{field};color:{ink};
                border:1px solid {rule};selection-background-color:{selected};selection-color:{ink};}}
          QWidget#surfaceInspector QHeaderView::section {{background:{card};color:{ink};border:0;border-bottom:1px solid {rule};padding:3px;}}
          QWidget#surfaceInspector QPushButton {{background:{field};color:{ink};border:1px solid {rule};}}
          QWidget#surfaceInspector QPushButton:hover {{background:{selected};border-color:{accent};}}
          QWidget#surfaceInspector QPushButton:disabled,QWidget#surfaceInspector QLineEdit:disabled {{background:{card};color:{dim};}}
          QWidget#surfaceInspector QPushButton:focus,QWidget#surfaceInspector QLineEdit:focus {{border-color:{accent};}}
        '''
        style(self.inspector,css+paper_disabled(card,'QWidget#surfaceInspector QPushButton','QWidget#surfaceInspector QToolButton'))
        style(self.map_actions,f"QPushButton {{background:{field};color:{ink};border:1px solid {rule};border-radius:6px;padding:4px 8px;}} QPushButton:hover:enabled {{background:{selected};}}" +paper_disabled(card,'QPushButton'))
        style(self.result_legend,f'color:{dim};background:{card};padding:5px 10px;border-top:1px solid {rule};')
        style(self.preflight,f'QWidget#surfacePlan {{background:{card};border-top:1px solid {rule};}} QLabel {{color:{ink};background:transparent;}} QLabel[planTitle="true"] {{font-weight:700;}}')
        style(self.context_kind,f'color:{p["muted"]};font-size:11px;background:transparent;')
        self.view_title.setStyleSheet(f'font-weight:700;color:{ink};font-size:14px;')
        self.result_heading.setStyleSheet(f'font-weight:700;color:{ink};font-size:14px;')
        style(self.result_badge,f'QLabel {{color:{ink};background:{selected};border:1px solid {rule};border-radius:5px;padding:3px 6px;font-size:11px;}} QLabel[preliminary="true"] {{color:#734b15;background:#faf0dc;border-color:#d9bd8a;}}')
        style(self.right,f'QWidget#surfaceWorkCard {{background:{card};border:1px solid {rule};border-radius:7px;}}')
        style(self.scenario_tabs,f"QWidget#surfaceScenarioTabs {{background:{p['panel']};border:1px solid {p['toolbarBorder']};border-radius:7px;}}"
            f" QPushButton {{min-height:32px;padding:0 12px;border:1px solid transparent;background:transparent;color:{p['ink']};}}"
            f" QPushButton:checked {{background:{p['toolActive']};color:{p['toolActiveInk']};border-bottom-color:{p['toolActiveBorder']};}}"
            f" QPushButton:hover {{background:{p['toolHover']};}} QPushButton:focus {{border-color:{p['accent']};}}")
        style(self.scenario_commands,f"QWidget#surfaceContextBar {{background:{p['toolbar']};border-radius:6px;}} QPushButton {{padding:5px 8px;}} QPushButton:checked {{background:{p['toolActive']};color:{p['toolActiveInk']};border-color:{p['toolActiveBorder']};}}")
        style_roles(self,p)
        for b in (self.calculate_button,self.energy.start_button):
            # Studio role styling is installed locally by the shared skin.
            b.setProperty('surfacePaperAction',True)
            b.setProperty('transferRole',None)
            style(b,f'QPushButton {{background:{accent};color:{"#ffffff" if graphite else p["accentInk"]};border:1px solid {accent};border-radius:6px;min-height:30px;}} QPushButton:hover:enabled {{border-color:{ink};}}'+paper_disabled(card,'QPushButton'))
            b.setIcon(icon('work:play','#ffffff' if graphite else p['accentInk'],15,self.devicePixelRatioF()))


    def update_plan(self):
        if self.section=='result':
            self.preflight.hide();return
        self.preflight.show()
        if self.scenario=='esp':
            title='Плоскость выборки'
            rows=[('Высота',f"{self.values['distance_a']} Å"),('Расчётная сетка',f"{self.values['nx']} × {self.values['ny']}"),('Метод границы','2D PBC · открытая нормаль'),('Ноль потенциала','Вакуум со стороны наблюдения')]
        else:
            title='План расчёта';p=self.energy.params;scan=self.scenario=='scan';periodic=p['boundary_mode']=='pbc'
            m,n=self.dock_values['m'],self.dock_values['n']
            try:extent=f"{int(m)+2*int(p['boundary_cells'])} × {int(n)+2*int(p['boundary_cells'])} ячеек с запасом"
            except (ValueError,TypeError):extent='Укажите размер окружения'
            rows=[('Расчёт',f"XY-скан · {p['nx']} × {p['ny']}" if scan else 'Одна текущая поза'),('Координаты','Сетка задаёт X/Y; зазор и ориентация фиксированы' if scan else 'X/Y, зазор и ориентация фиксированы'),('Область','Одна периодическая ячейка' if periodic else f'{m} × {n} центральных ячеек'),('В расчёте подложки','Периодическое окружение' if periodic else extent)]
        self.plan_title.setText(title)
        for (label,value),(key,text) in zip(self.plan_rows,rows):label.setText(key);value.setText(text)

    def show_result_diagnostic(self):
        from .message_boxes import MessageBox
        summary=self.data.summary if self.scenario=='esp' and self.data is not None else self.energy.summary
        if not summary:return
        box=MessageBox(self);box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.setWindowTitle('Диагностика · '+TITLES[self.scenario]);box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(self.diagnostic(summary));box.setInformativeText(self.result_source.text())
        fields=('convergence','pbc_convergence','fft_history','boundary','successful_points','converged_points','errors','model_scope')
        details={k:summary[k] for k in fields if summary.get(k) is not None}
        if details:box.setDetailedText(json.dumps(details,ensure_ascii=False,indent=2))
        box.open()

    def sync_result_summary(self,available,esp):
        self.result_badge.setVisible(available)
        self.provenance.setVisible(available)
        self.result_legend.setVisible(available)
        if not available:return
        summary=self.data.summary if esp else self.energy.summary
        settings=summary.get('settings') or {}
        status=self.diagnostic(summary);self.result_badge.setText(status);self.result_badge.setToolTip(status)
        method=(settings.get('mode_label') or settings.get('mode')) if esp else (settings.get('charge_method') if summary.get('engine_type')=='charges' else settings.get('model'))
        if esp:
            from fglab_core.sources import SOURCE_LABELS
            method=SOURCE_LABELS.get(method,method)
        theory=' / '.join(str(settings[k]) for k in ('functional','basis') if settings.get(k))
        grid=(len(self.data.x),len(self.data.y)) if esp else (settings.get('nx'),settings.get('ny'))
        substrate=self.substrate_snapshot()
        source=substrate.get('cif') or settings.get('cif')
        side=substrate.get('surface') or settings.get('surface')
        facet=' '.join(str(substrate.get(k,settings.get(k,'?'))) for k in ('h','k','l')) if side=='hkl' else side
        boundary=settings.get('boundary_mode')
        rows={'Подложка':Path(source).name if source else '', 'Грань':facet or '',
            'Метод':method or '', 'Уровень теории':theory,'Статус':status,
            'Сетка':f'{grid[0]} × {grid[1]}' if all(grid) and self.scenario!='point' else '',
            'Успешные точки':f"{self.energy.successful_points} / {len(self.energy.data['points'])}" if self.scenario=='scan' else '',
            'Граница':('2D PBC' if boundary=='pbc' else 'Конечный фрагмент') if boundary else '',
            'Высота над поверхностью':f"{summary['probe_z_a']:g} Å" if esp and summary.get('probe_z_a') is not None else '',
            'Ноль потенциала':'Вакуум со стороны наблюдения' if esp else ''}
        label=('Электростатический потенциал, '+self.map_values['units']) if esp else ('Фиксированная поза из расчёта' if self.scenario=='point' else self.energy.component.get()+', кДж/моль')
        self.result_legend.setText(label+('   ·   Нет отсчёта: пропуск на карте' if summary.get('status')=='PARTIAL_FAILED_POINTS' else ''))
        self.result_badge.setProperty('preliminary','Предвар' in status or 'пропуски' in status)
        self.result_badge.style().unpolish(self.result_badge);self.result_badge.style().polish(self.result_badge)
        self.result_source.update_values(rows)

    def set_surface_representation(self,key):
        if self.section=='result':
            self.presentation.setCurrentIndex(self.presentation.findData(key))
        elif self.pose_presentation!=key:
            self.pose_presentation=key;self.change_presentation();self.changed.emit()

    def resizeEvent(self,event):
        width=event.size().width();wide=width>=740
        direction=QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom
        panes=Qt.Orientation.Horizontal if wide else Qt.Orientation.Vertical
        if self.surface_row.direction()!=direction:self.surface_row.setDirection(direction)
        if hasattr(self,'context_row'):
            mode=QBoxLayout.Direction.LeftToRight if width>=1020 else QBoxLayout.Direction.TopToBottom
            if self.context_row.direction()!=mode:self.context_row.setDirection(mode)
        if self.panes.orientation()!=panes:self.panes.setOrientation(panes)
        if wide:
            inspector_width=340 if width>1000 else 302
            if self.inspector.minimumWidth()!=inspector_width:self.inspector.setFixedWidth(inspector_width)
            if self.inspector.maximumHeight()!=16777215:self.inspector.setMinimumHeight(0);self.inspector.setMaximumHeight(16777215)
        else:
            if self.inspector.maximumWidth()!=16777215:self.inspector.setMinimumWidth(0);self.inspector.setMaximumWidth(16777215)
            height=min(310,max(145,event.size().height()*2//5))
            if self.inspector.maximumHeight()!=height:self.inspector.setFixedHeight(height)
        super().resizeEvent(event)

    def init_scenarios(self,root):
        self.scenario='scan';self.section='prepare';self.pose_presentation='both';self._scenarios={};self._result_values={};self._presentation_epoch=0;self._scenario_jobs={};self._scenario_runtime={};self._split_ratios={};self._both_view_key=None
        self.panes.splitterMoved.connect(self.save_split_ratio);self.panes.reset.connect(self.reset_split_ratio)
        head=QWidget();row=QHBoxLayout(head);row.setContentsMargins(0,0,0,0);row.setSpacing(5)
        self.scenario_buttons={}
        head.setObjectName('surfaceScenarioTabs');self.scenario_tabs=head
        for key,title in TITLES.items():
            button=QPushButton(title);button.setCheckable(True);button.clicked.connect(lambda checked=False,k=key:self.open_scenario(k));row.addWidget(button);self.scenario_buttons[key]=button
        row.addStretch();root.insertWidget(0,head)
        from .wrap_layout import WrapLayout
        commands=QWidget();commands.setObjectName('surfaceContextBar');self.scenario_commands=commands
        context_row=QBoxLayout(QBoxLayout.Direction.LeftToRight,commands);context_row.setContentsMargins(10,5,8,5);context_row.setSpacing(4);self.context_row=context_row
        actions_host=QWidget();row=WrapLayout(actions_host,gap=5)
        context_row.addWidget(actions_host,2)
        context=QVBoxLayout();context.setSpacing(1);context_row.insertLayout(0,context,3)
        self.context_kind=QLabel();self.context_kind.setObjectName('surfaceContextKind')
        context.addWidget(self.context_kind);context.addWidget(self.context)
        self.section_buttons={}
        for key,title in [('prepare','Подготовка'),('result','Результат')]:
            button=QPushButton(title);button.setCheckable(True);button.clicked.connect(lambda checked=False,k=key:self.open_scenario(self.scenario,k));row.addWidget(button);self.section_buttons[key]=button
        self.history_command=QPushButton('История');self.history_command.clicked.connect(self.open_history);row.addWidget(self.history_command)
        self.context_more=QPushButton('Ещё');secondary_menu=QMenu(self.context_more);self._copy_action=secondary_menu.addAction('Скопировать подложку',self.copy_substrate);self.context_more.setMenu(secondary_menu);row.addWidget(self.context_more)
        self.result_actions=QPushButton('Действия');actions=QMenu(self.result_actions)
        self._pose_action=actions.addAction('Открыть позу в докинге',self.transfer_pose);self._min_action=actions.addAction('Открыть минимум в докинге',lambda:self.transfer_pose(True))
        actions.addAction('Папка расчёта',self.open_result_folder)
        self.result_actions.setMenu(actions);self.map_actions.layout().addWidget(self.result_actions)
        self.presentation=QComboBox(self);self.presentation.hide()
        for title,value in [('Карта','2d'),('3D','3d'),('Рядом','both')]:self.presentation.addItem(title,value)
        self.presentation.currentIndexChanged.connect(self.change_presentation)
        root.insertWidget(1,commands)
        self._scenario_seed=self.scenario_document()
    def scenario_document(self):
        return {'values':deepcopy(self.values),'dock_values':deepcopy(self.dock_values),'docking':self.state.to_dict(),
                'guest_index':self.guest_index,'energy':{**self.energy.document(),'result':str(self.energy.result_folder) if self.energy.result_folder else getattr(self,'_saved_result',(None,None))[1]},'esp_result':str(self.folder) if self.folder else getattr(self,'_saved_result',(None,None))[0],
                'esp_view':self.esp_view_document(),'cameras':deepcopy(self._cameras),'section':self.section,
                'split_ratios':{key[1]:v for key,v in self._split_ratios.items() if key[0]==self.scenario},'presentation':self.presentation.currentData(),'pose_presentation':self.pose_presentation,'active_camera':self.camera.snapshot()}
    def esp_view_document(self):
        sample=self.map_plot.selected if self.map_plot is not None else None
        xy=([float(self.current[0][sample[1]]),float(self.current[1][sample[0]])] if sample is not None and self.current is not None else getattr(self,'_pending_esp_xy',None))
        return {**deepcopy(self.map_values),'selected_xy':xy,'potential_3d':{'relief':self.potential_relief,'gain':self.potential_gain,'alpha':self.potential_alpha,
                'view':{'camera':self.camera.snapshot() if self.view=='potential' else self._cameras.get('potential',self.camera.snapshot())}}}
    def sync_scenario_controls(self):
        for key,button in self.scenario_buttons.items():button.setChecked(key==self.scenario)
        for key,button in self.section_buttons.items():button.setChecked(key==('prepare' if self.section=='substrate' else self.section))
        result=self.section=='result';esp=self.scenario=='esp';guest=not result and not esp
        self.result_actions.setVisible(result)
        self._pose_action.setVisible(not esp);self._min_action.setVisible(self.scenario=='scan')
        self.section_buttons['result'].setEnabled(True)
        self.source_group.setVisible(not result);self.surface_group.setVisible(not result)
        self.host_label.setVisible(not result);self.host_row.setVisible(not result)
        self.guest_group.setVisible(guest);self.guest_label.setVisible(guest);self.guest_row.setVisible(guest);self.pose_group.setVisible(guest)
        self.pose_group.setToolTip('X/Y используются для предпросмотра. Координаты расчёта задаёт сетка.' if self.scenario=='scan' else '');self.pose_group.setTitle('Поза предпросмотра' if self.scenario=='scan' else 'Положение гостя')
        self.theory_group.setVisible(esp and not result);self.plane_group.setVisible(esp and not result);self.actions.setVisible(esp and not result);self.geometry_button.hide()
        self.energy.controls.setVisible(guest);self.energy.actions.setVisible(guest);
        self.energy.start_button.setText('Рассчитать карту энергии' if self.scenario=='scan' else 'Рассчитать энергию взаимодействия')
        self.update_launch_state()
        self.energy.grid_controls.setVisible(self.scenario=='scan')
        available=bool(self.data is not None if esp else self.energy.data is not None)
        self.result_actions.setEnabled(available)
        self.inspector.setCurrentWidget(self.result_scroll if result else self.left)
        self.update_plan()
        self.context_kind.setText('Сохранённый результат' if result and available else 'Результат' if result else 'Следующий расчёт')
        self.result_heading.setText('Результаты')
        self.result_heading.setVisible(not available)
        self.esp_inspector.setVisible(result and esp and available)
        self.display_card.setVisible(result and esp and available)
        self.energy.result_info.setVisible(result and not esp and available)
        self.sync_result_summary(result and available,esp)
        self.map_actions.setVisible(result and available)
        self.image_button.setText('3D → PNG' if self.scenario=='point' else 'Карта → PNG / SVG')
        self.result_xyz.setVisible(not esp)
        self.view3d.toolbar.buttons['render'].setEnabled(result and available)
        self.change_presentation()
    def reset_split_ratio(self):
        if self._both_view_key is None:return
        ratio=.59 if self.section=='result' else .54
        self.panes.setSizes([round(ratio*1000),round((1-ratio)*1000)])
        self.save_split_ratio()

    def save_split_ratio(self,*_):
        if self._both_view_key is None:return
        sizes=self.panes.sizes()
        if min(sizes,default=0)>0:
            value=sizes[0]/sum(sizes)
            self._split_ratios[self._both_view_key]=max(.1,min(.9,value))
            self.changed.emit()

    def change_presentation(self,*unused):
        result=self.section=='result';esp=self.scenario=='esp';single=self.scenario=='point'
        ready=self.data is not None if esp else self.energy.data is not None
        pose=self.section=='prepare' and not esp;choices=(result and ready and not single) or pose
        view=(self.presentation.currentData() if result and not single else
              self.pose_presentation if pose else '3d')
        title=('Карта ESP' if esp else 'Энергия одной позы' if single else 'Карта энергии взаимодействия') if result else ('Поза пробной молекулы для скана' if pose and self.scenario=='scan' else 'Поза гостя' if pose else 'Поверхность и плоскость ESP' if esp else 'Геометрия подложки')
        self.view_title.setText(title)
        self.view_buttons['2d'].setText('Сверху' if pose else 'Карта')
        for key,button in self.view_buttons.items():button.setVisible(choices);button.setChecked(key==view)
        self.work_views.setCurrentIndex(int(result and not ready))
        if result and not ready and esp:view='3d'
        first=self.plot_stack if pose or result and not single else self.view3d
        if self.panes.indexOf(first)!=0:self.panes.insertWidget(0,first)
        self.view3d.setVisible(view!='2d');self.plot_stack.setVisible(view!='3d')
        key=(self.scenario,self.section) if view=='both' else None
        if key!=self._both_view_key and key is not None:
            ratio=self._split_ratios.get(key,.59 if result else .54)
            length=max(10,self.panes.width() if self.panes.orientation()==Qt.Orientation.Horizontal else self.panes.height())
            self.panes.setSizes([round(length*ratio),round(length*(1-ratio))])
        self._both_view_key=key
        self.energy.canvas.setVisible(not single)
        if result and self.view=='energy' and self.view3d.isVisibleTo(self):self.energy.schedule()
        if self.view=='potential' and result and view!='2d':self.schedule_potential()
        if self.plot.isVisibleTo(self):self.plot.draw_idle()
        else:self._plot_pending=False
        self.frame_ready()
        if result:self.changed.emit()
    def open_scenario(self,key,section=None,*,load_saved=True):
        if key not in TITLES:return
        if section is not None and section not in ('substrate','prepare','result'):return
        switch=key!=self.scenario
        if switch:
            self._scenarios[self.scenario]=self.scenario_document()
            self._scenario_runtime[self.scenario]=(self.state.surface,self.tiled,self.tree,self.crystal,self._signature,self.molecules,self.guest_bonds) if self._surface_valid_or_empty() else None
            self.geometry_timer.stop();self.draw_timer.stop();self.potential_timer.stop()
            for worker in (self.geometry_worker,self.guest_worker,self.dock_worker,self.potential_worker,self.map_worker,self.loader):worker.cancel()
            self.energy.loader.cancel()
            for dialog in tuple(self.dialogs)+tuple(self.energy.dialogs):dialog.reject()
            self._presentation_epoch+=1
            self.scenario=key;self._shown_view=None;self._dock_pending=None
            draft=self._scenarios.get(key)
            if draft is None:
                draft=deepcopy(self._scenario_seed);draft['section']='prepare'
                draft['values'].update({k:v for k,v in self.values.items() if k in SUBSTRATE})
                draft['docking']['surface']=self.state.surface.to_dict() if self.state.surface else None
                draft['docking'].update(repeats_1=self.state.repeats_1,repeats_2=self.state.repeats_2)
                draft['dock_values'].update(m=self.dock_values['m'],n=self.dock_values['n'])
            self.apply_scenario(draft)
            runtime=self._scenario_runtime.get(key)
            if runtime:
                self.state.surface,self.tiled,self.tree,self.crystal,self._signature,self.molecules,self.guest_bonds=runtime
                self._surface_valid=self.tiled is not None
        else:draft=None
        section=section or (draft.get('section','substrate') if draft else self.section)
        if section!=self.section:
            self._presentation_epoch+=1
            self.loader.cancel();self.energy.loader.cancel()
        self.section=section
        internal=('surface' if section=='substrate' else 'surface' if key=='esp' else 'position') if section!='result' else 'potential' if key=='esp' else 'energy'
        self._show_view(internal);self.sync_scenario_controls();self.update_context()
        if section=='result' and draft is None and load_saved:
            esp,energy=getattr(self,'_saved_result',(None,None))
            if key=='esp' and esp and self.data is None:self.load_result(esp,self.esp_view_document(),activate=False)
            elif key!='esp' and energy and self.energy.data is None:self.energy.load(energy,self.energy.result_view_document(),restore=True)
        if switch:
            self.camera.restore(draft.get('active_camera',Camera().snapshot()));self.refresh_catalog()
            if not self._surface_valid:self.schedule_surface()
        if draft and section=='result' and load_saved:
            if key=='esp' and draft.get('esp_result'):self.load_result(draft['esp_result'],draft.get('esp_view'),activate=False)
            elif key!='esp' and draft.get('energy',{}).get('result'):
                self.energy.load(draft['energy']['result'],draft['energy'].get('result_view'),restore=True)
        self.changed.emit()
    def _surface_valid_or_empty(self):
        return getattr(self,'_surface_valid',False) or self.state.surface is None
    def apply_scenario(self,draft):
        self.values=deepcopy(draft['values']);self.dock_values=deepcopy(DOCK_DEFAULTS)|deepcopy(draft['dock_values'])
        # Loading a draft must not tile a potentially large substrate on the UI thread.
        from fglab_core.docking import Molecule,SurfaceGeometry
        saved=draft['docking']
        self.state=DockingState(SurfaceGeometry.from_dict(saved['surface']) if saved.get('surface') else None,Molecule.from_dict(saved['molecule']) if saved.get('molecule') else None,Pose(**saved['pose']),int(saved['repeats_1']),int(saved['repeats_2']));self.guest_index=int(draft.get('guest_index',0));self.molecules=[self.state.molecule] if self.state.molecule else []
        self.guest_bonds=find_bonds(self.state.molecule.elements,self.state.molecule.xyz) if self.state.molecule else np.empty((0,2),int)
        self._cameras=deepcopy(draft.get('cameras',{}));self._surface_valid=False;self.tiled=None;self.crystal=None;self._signature=None
        self._restore_dock=True;self._restored_selection=[];self._potential_geometry=None
        self.energy.clear();data=draft.get('energy',{});self.energy.params.clear();self.energy.params.update(DEFAULTS|{k:v for k,v in data.items() if k in DEFAULTS})
        self.energy.params['mode']='point' if self.scenario=='point' else 'scan';self.energy.flags['reuse_scf']=bool(data.get('reuse_scf',True));self.energy.refresh_controls()
        self.energy.restore_result_view(data.get('result_view') or {})
        self.folder=None;self.data=None;self.stored_identity=None;self._result_values={};self._map_key=None;self.clear_plot('potential')
        self.map_values.update(m='1',n='1',nx='100',ny='100',units='В',cells=True,inside_cells=False);self.restore_map_view(draft.get('esp_view',{}))
        # Retain references to unopened results when moving rapidly among tabs.
        self._saved_result=(draft.get('esp_result'),draft.get('energy',{}).get('result'))
        self.sync_fields()
        self._split_ratios.update({(self.scenario,key):v for key,v in (draft.get('split_ratios') or {}).items() if isinstance(v,(int,float)) and .1<=v<=.9})
        self._both_view_key=None
        self.pose_presentation=draft.get('pose_presentation','both')
        if self.pose_presentation not in ('2d','3d','both'):self.pose_presentation='both'
        with QSignalBlocker(self.presentation):
            i=self.presentation.findData(draft.get('presentation'));self.presentation.setCurrentIndex(max(0,i))
    @staticmethod
    def history_entries(root,scenario,extra=(),cancel=None):
        from .surface_compute import check
        directory=Path(root)/'results'
        folders=list(extra)+[p for p in directory.iterdir() if p.is_dir() and not p.is_symlink() and not p.name.startswith(('_','.'))] if directory.is_dir() else list(extra)
        rows=[]
        for folder in dict.fromkeys(map(Path,folders)):
            if cancel is not None:check(cancel)
            esp=(folder/'potential.npz').is_file();energy=(folder/'interaction.npz').is_file()
            if not (esp if scenario=='esp' else energy):continue
            try:summary=json.loads((folder/'summary.json').read_text(encoding='utf8'))
            except (ValueError,OSError):continue
            if not isinstance(summary,dict):continue
            if energy and (summary.get('settings') or {}).get('mode') not in ('scan','point'):
                try:mode=json.loads((folder/'input.json').read_text(encoding='utf8')).get('settings',{}).get('mode')
                except (OSError,ValueError):mode=None
                if mode in ('scan','point'):summary['settings']={**(summary.get('settings') or {}),'mode':mode}
            key='esp' if esp else energy_kind(summary)
            if key==scenario or key is None and energy and scenario=='unknown':
                try:stamp=(folder/'summary.json').stat().st_mtime
                except OSError:continue
                rows.append((stamp,folder,summary))
        return [(folder,summary) for _,folder,summary in sorted(rows,key=lambda row:row[0],reverse=True)]
    def open_history(self):
        if not self.store:return
        identity=self.store.identity;root=self.store.root;scenario=self.scenario;epoch=self._presentation_epoch
        extra=tuple(job['folder'] for job in self._scenario_jobs.values() if job.get('folder'))
        self.history_worker.submit(lambda cancel:(identity,scenario,epoch,SurfaceScenarios.history_entries(root,scenario,extra,cancel),SurfaceScenarios.history_entries(root,'unknown',extra,cancel) if scenario!='esp' else []))
    def history_ready(self,packet):
        from datetime import datetime
        from .history_picker import select_history
        identity,scenario,epoch,rows,*rest=packet
        unknown=rest[0] if rest else []
        def current():
            return not self._closed and not self._suspended and self.store and self.store.identity==identity and self.scenario==scenario and self._presentation_epoch==epoch
        if not current():return
        def labels(records):
            for folder,summary in records:
                options=summary.get('settings') or {}
                source=options.get('cif') or summary.get('source')
                method=options.get('model') or options.get('charge_method') or options.get('mode_label') or options.get('functional') or '—'
                try:date=datetime.fromtimestamp((folder/'summary.json').stat().st_mtime).strftime('%d.%m.%Y %H:%M')
                except OSError:date='—'
                yield (f'{Path(source).name if source else folder.name} · {method}',self.diagnostic(summary),date)
        columns=[('source','Подложка · метод'),('status','Статус'),('time','Дата')]
        choice=select_history(self,'История · '+TITLES[scenario],columns,labels(rows),external=True,
                              extra='Без указанного режима…' if unknown else None)
        if choice=='extra' and current():
            rows=unknown
            choice=select_history(self,'Результаты без указанного режима',columns,labels(rows),
                note='В файлах не указан исходный сценарий. Открытие покажет данные в текущем режиме без изменения сохранённой записи.')
        if choice is None or not current():return
        if choice=='external':
            if scenario=='esp':self.choose_result()
            else:self.energy.open_result()
        elif scenario=='esp':self.load_result(rows[choice][0])
        else:self.energy.load(rows[choice][0])
    @staticmethod
    def diagnostic(summary):
        status=summary.get('status','')
        if status in RESULT_DIAGNOSTIC:return RESULT_DIAGNOSTIC[status]
        if status=='PRELIMINARY_NOT_CONVERGED':return 'Предварительно: ESP не сошёлся'
        if summary.get('convergence',{}).get('converged') is False:return 'Предварительно: ESP не сошёлся'
        return status or 'Данные результата'
    def open_result_folder(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        folder=self.folder if self.scenario=='esp' else self.energy.result_folder
        if folder:QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
    def result_settings(self):
        if self.scenario=='esp':return self._result_values
        return self.energy.summary.get('settings',{})
    def substrate_snapshot(self):
        if self.scenario=='esp':
            values=self._result_values
            return {k:v for k,v in values.items() if k in SUBSTRATE}
        snap=self.energy.result_snapshot.get('surface') or {}
        return {**{k:v for k,v in self.energy.summary.get('settings',{}).items() if k in SUBSTRATE},
                **{dst:snap[src] for src,dst in [('source','cif'),('face','surface'),('side','side'),('layers','layers'),('termination','termination')] if src in snap},
                **(dict(zip(('h','k','l'),snap['hkl'])) if snap.get('hkl') else {})}
    def copy_substrate(self):
        saved=deepcopy(self.substrate_snapshot() if self.section=='result' else {k:v for k,v in self.values.items() if k in SUBSTRATE})
        if not saved.get('cif'):return
        names=[v for k,v in TITLES.items() if k!=self.scenario];item,ok=QInputDialog.getItem(self,'Скопировать подложку','В черновик',names,0,False)
        if not ok:return
        target=next(k for k,v in TITLES.items() if v==item)
        self.open_scenario(target,'prepare',load_saved=False)
        if saved.get('cif')!=self.values.get('cif') and 'molecular_states' not in saved:self.values['molecular_states']=[]
        self.values.update(saved);self.sync_fields();self.refresh_catalog();self.schedule_surface();self.changed.emit()
    def take_result(self):
        settings=deepcopy(self.result_settings());substrate=self.substrate_snapshot()
        if not settings:return
        esp=self.scenario=='esp'
        for key,value in settings.items():
            if esp and key in self.values and key not in ('project_name','output'):self.values[key]=value
            elif not esp and key in self.energy.params and key!='mode':self.energy.params[key]=value
        if not esp:
            snap=self.energy.result_snapshot
            if snap.get('surface') and snap.get('molecule'):
                old=DockingState.from_dict(snap);self.state=old
                self.dock_values.update(m=str(old.repeats_1),n=str(old.repeats_2),guest=old.molecule.source)
                self.molecules=[old.molecule];self.guest_index=0;self.guest_bonds=find_bonds(old.molecule.elements,old.molecule.xyz)
                self._restore_dock=True
            self.energy.flags['reuse_scf']=bool(settings.get('reuse_scf',self.energy.flags['reuse_scf']))
        self.values.update(substrate);self.energy.refresh_controls();self.sync_fields()
        self.open_scenario(self.scenario,'prepare');self.refresh_catalog();self.schedule_surface()
    def transfer_pose(self,minimum=False):
        data=self.energy.data;snapshot=deepcopy(self.energy.result_snapshot)
        if data is None or not snapshot.get('surface') or not snapshot.get('molecule'):return
        if not minimum and not self.energy.point_selected:self.set_status('Сначала выберите точку на карте.');return
        good=np.flatnonzero(np.isfinite(data['total_kjmol']))
        if not len(good):self.set_status('Нет успешных точек.');return
        index=int(good[np.argmin(data['total_kjmol'][good])]) if minimum else self.energy.index
        if index not in good:self.set_status('Сначала выберите успешно рассчитанную точку.');return
        substrate=self.substrate_snapshot();snap=DockingState.from_dict(snapshot);pose=Pose(**(self.energy.summary.get('pose') or snapshot.get('pose',{}))).validate()
        pose.x_a,pose.y_a=map(float,self.energy.marker_xy if not minimum and self.energy.marker_xy is not None else data['points'][index,2:4])
        self.open_scenario('point','prepare',load_saved=False);self.values.update(substrate)
        self.state=snap;self.state.pose=pose;self._restore_dock=True;self.dock_values.update(m=str(snap.repeats_1),n=str(snap.repeats_2))
        self.molecules=[snap.molecule];self.guest_index=0;self.dock_values['guest']=snap.molecule.source
        self.guest_bonds=find_bonds(snap.molecule.elements,snap.molecule.xyz)
        self.sync_fields();self.refresh_catalog();self.schedule_surface();self.changed.emit()
    def export_result_xyz(self,scene):
        from PySide6.QtWidgets import QFileDialog
        from fglab_core.docking import write_xyz
        if self.scenario=='esp':
            if not scene or self.data is None or not self._result_values.get('cif'):return
            from fglab_core.potential_geometry import slab_geometry
            path=QFileDialog.getSaveFileName(self,'Сохранить XYZ','','XYZ (*.xyz)')[0]
            if not path:return
            settings=self.settings(overrides=self._result_values)
            repeats=tuple(int(self.map_values[k]) for k in ('m','n'));cache=self.cache
            def save(cancel):
                _,crystal=cache.crystal(settings,cancel)
                molecule,_,_=slab_geometry(crystal,settings,*repeats)
                return write_xyz(path,molecule.elements,molecule.xyz,'Снимок подложки ESP FGLab')
            self.writer.submit(save);return
        if not self.energy.result_snapshot.get('molecule') or not self.energy.point_selected:return
        state=DockingState.from_dict(self.energy.result_snapshot)
        state.pose=Pose(**(self.energy.summary.get('pose') or self.energy.result_snapshot.get('pose',{}))).validate();state.pose.x_a,state.pose.y_a=map(float,self.energy.marker_xy if self.energy.marker_xy is not None else self.energy.data['points'][self.energy.index,2:4])
        xyz=state.pose.transformed(state.molecule);elements=list(state.molecule.elements)
        if scene:
            atoms,positions,_=state.surface.tiled(state.repeats_1,state.repeats_2);elements=list(atoms)+elements;xyz=np.vstack((positions,xyz))
        path=QFileDialog.getSaveFileName(self,'Сохранить XYZ','','XYZ (*.xyz)')[0]
        if path:write_xyz(path,elements,xyz,'Снимок результата FGLab')
