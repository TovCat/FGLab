"""Crystal Studio A presentation over the existing Qt scientific workspace."""
from .control_states import paper_disabled
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QPainter,QColor
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,
 QGridLayout,QComboBox,QCheckBox,QSplitter,QStackedWidget,QScrollArea,QFrame,
 QMenu,QWidgetAction,QSpinBox,QDialog,QTextBrowser,QAbstractItemView,QHeaderView,QSizePolicy)
from .scene_viewport import SceneViewport
from .atom_table import ClearableTable
from .table import SnapshotTable
from .studio_components import glyph, command, label,RailCommand
from .workbench_splitter import WorkbenchSplitter
from .nci_icons import SYMBOLS
SYMBOLS.update({'cr-morph': '<path d="m12 2 9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10"/>', 'cr-rough': '<path d="M2 20h20M3 16l3-6 4 4 4-9 4 7 3-3"/>', 'cr-compare': '<path d="M3 20V4M3 20h18M7 17V9M12 17V5M17 17V11"/>', 'cr-file': '<path d="M6 2h8l5 5v15H6zM14 2v5h5M9 12h7M9 16h7"/>', 'cr-normal': '<path d="M4 20h16M8 16l8-8M10 8h6v6"/>', 'cr-plus': '<path d="M5 12h14M12 5v14"/>'})
from .nci_dialogs import indicators


def field(title,widget,width=None):
    box=QWidget();col=QVBoxLayout(box);col.setContentsMargins(0,0,0,0);col.setSpacing(5)
    col.addWidget(label(title));widget.setMinimumWidth(0);widget.setFixedHeight(33);col.addWidget(widget)
    if width:box.setFixedWidth(width)
    return box


def shell(w):
    root=QVBoxLayout(w);root.setContentsMargins(16,14,16,10);root.setSpacing(9)
    top=QHBoxLayout();top.setContentsMargins(2,0,2,2);top.setSpacing(10)
    from .geometry_imports import GeometryCombo
    w.source=GeometryCombo();w.source.activated.connect(w.source_selected);top.addWidget(field('СТРУКТУРА CIF',w.source,275))
    w.source.set_importer(w.import_cif_file,'Загрузить CIF…')
    w.result_choice=GeometryCombo();w.result_choice.set_importer(w.choose_result,'Открыть результат…');w.result_choice.activated.connect(w.choose_history);top.addWidget(field('РЕЗУЛЬТАТ АНАЛИЗА',w.result_choice,280))
    top.addStretch()
    w.calculate_button=command('Рассчитать',lambda:operations_menu(w),'i-play',True);top.addWidget(w.calculate_button,0,Qt.AlignmentFlag.AlignBottom)
    w.export_button=command('Экспортировать',w.export_menu,'i-export');w.export_button.setToolTip('Экспорт');top.addWidget(w.export_button,0,Qt.AlignmentFlag.AlignBottom)
    bar=QWidget();bar.setFixedHeight(53);bar.setLayout(top);root.addWidget(bar)
    frame=QWidget();frame.setObjectName('crystalWork');row=QHBoxLayout(frame);row.setContentsMargins(1,1,1,1);row.setSpacing(0);root.addWidget(frame,1);w.workframe=frame
    w.split=QSplitter();w.split.setHandleWidth(0);w.split.setChildrenCollapsible(False);row.addWidget(w.split)
    w.left=QWidget();w.left.setObjectName('crystalRail');w.left.setFixedWidth(174);col=QVBoxLayout(w.left);col.setContentsMargins(9,11,9,12);col.setSpacing(4)
    scroll=QScrollArea();scroll.setFrameShape(QFrame.Shape.NoFrame);scroll.setWidgetResizable(True);scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    body=QWidget();body.setObjectName('crystalRailBody');tools=QVBoxLayout(body);tools.setContentsMargins(0,0,0,0);tools.setSpacing(4);w.view_buttons={};w.buttons={}
    for title,items in [('ПРОСМОТР',[('morphology','Морфология','cr-morph'),('surface','Rugosity','cr-rough'),('comparison','Сравнение','cr-compare')]),('РАСЧЁТЫ',[('bfdh','BFDH','i-play'),('ae','Attachment Energy','i-play'),('rugosity','Rugosity','i-play')]),('СВЕДЕНИЯ',[('faces','Грани','i-layers'),('crystal','Кристалл','cr-file')])]:
        if title!='ПРОСМОТР':line=QFrame();line.setObjectName('studioDivider');line.setFixedHeight(1);tools.addSpacing(11);tools.addWidget(line);tools.addSpacing(8)
        cap=label(title);cap.setContentsMargins(9,5,0,7);tools.addWidget(cap)
        for key,text,svg in items:
            if title=='ПРОСМОТР':call=lambda k=key:request_view(w,k)
            elif title=='РАСЧЁТЫ':call=lambda k=key:w.open_operation(k)
            else:call=lambda k=key:w.show_information(k)
            b=RailCommand(text,call,status=title=='ПРОСМОТР');b.setObjectName('crystalTool');tools.addWidget(b)
            if title=='ПРОСМОТР':b.setCheckable(True);w.view_buttons[key]=b
            else:w.buttons[key]=(b,svg)
    tools.addStretch();scroll.setWidget(body);col.addWidget(scroll,1);w.split.addWidget(w.left);w.content=QStackedWidget();w.split.addWidget(w.content);w.split.setSizes([174,1006]);w.split.setStretchFactor(1,1)
    w.status_label=QLabel(w);w.status_label.hide()


def operations_menu(w):
    menu=QMenu(w)
    for key,text in [('bfdh','BFDH'),('ae','Attachment Energy'),('rugosity','Rugosity')]:
        a=menu.addAction(text,lambda k=key:w.open_operation(k));a.setEnabled(w.buttons[key][0].isEnabled())
    w._operation_menu=menu;menu.popup(w.calculate_button.mapToGlobal(w.calculate_button.rect().bottomLeft()))


def request_view(w,key):w.show_view(key);w.routeRequested.emit(key);w.changed.emit()


def sync_views(w):
    for key,b in w.view_buttons.items():
        b.setChecked(key==w.view);s=w.summary or {};b.available=bool((s.get('bfdh_morphology') or s.get('morphology')) if key=='morphology' else s.get('rugosity') if key=='surface' else s.get('attachment_energy') and s.get('bfdh_morphology'));b.update()


def morphology(w):
    page=QWidget();row=QHBoxLayout(page);row.setContentsMargins(0,0,0,0);row.setSpacing(0);center=QWidget();col=QVBoxLayout(center);col.setContentsMargins(0,0,0,0);col.setSpacing(0)
    head=QWidget();head.setObjectName('crystalLightHead');head.setFixedHeight(51);bar=QHBoxLayout(head);bar.setContentsMargins(13,5,13,5);bar.setSpacing(10);bar.addWidget(label('Морфология','studioLightTitle'))
    w.model_choice=QComboBox(page);w.model_choice.addItems(['bfdh','ae']);w.model_choice.hide();w.model_choice.currentTextChanged.connect(w.model_changed)
    segments=QWidget();segments.setObjectName('crystalModels');line=QHBoxLayout(segments);line.setContentsMargins(3,3,3,3);line.setSpacing(2);w.model_buttons={}
    for key,text in [('bfdh','BFDH'),('ae','AE')]:
        b=command(text,lambda k=key:w.model_choice.setCurrentText(k));b.setCheckable(True);b.setFixedHeight(29);line.addWidget(b);w.model_buttons[key]=b
    bar.addWidget(segments);bar.addStretch();w.layers_button=command('Слои ▾',lambda:layers_menu(w),'i-layers');bar.addWidget(w.layers_button);col.addWidget(head)
    w.morph_preview=SceneViewport(preferences=w.preferences);w.morph_preview.sceneClicked.connect(w.scene_pick);w.morph_preview.sceneHovered.connect(w.scene_hover);w.morph_preview.framePrepared.connect(lambda:w.framePrepared.emit() if w.view=='morphology' else None);w.morph_preview.cameraChanged.connect(w.camera_changed);w.morph_preview.setProperty('ownSceneMenu',True);w.morph_preview.contextRequested.connect(w.viewport_menu);col.addWidget(w.morph_preview,1);row.addWidget(center,1)
    side=QWidget();side.setObjectName('crystalInspector');side.setFixedWidth(234);sc=QVBoxLayout(side);sc.setContentsMargins(0,0,0,0);sc.setSpacing(0);h=QWidget();h.setObjectName('crystalInspectorHead');hc=QVBoxLayout(h);hc.setContentsMargins(14,15,14,13);hc.setSpacing(5);hc.addWidget(label('ВЫБРАННАЯ ГРАНЬ'));w.selected_face_label=label('—','studioFaceTitle');hc.addWidget(w.selected_face_label);sc.addWidget(h)
    scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.Shape.NoFrame);body=QWidget();body.setObjectName('crystalInspectorBody');bc=QVBoxLayout(body);bc.setContentsMargins(14,13,14,13);bc.setSpacing(12);w.inspector_values={}
    for title,keys in [('ГЕОМЕТРИЯ',[('d','d(hkl)'),('area','Доля площади')]),('ATTACHMENT ENERGY',[('ae','AE'),('conv','Сходимость')]),('RUGOSITY',[('sar','SAR min'),('rq','Rq')])]:
        card=QWidget();card.setObjectName('studioCard');cc=QVBoxLayout(card);cc.setContentsMargins(11,11,11,11);cc.setSpacing(9);cc.addWidget(label(title))
        for key,text in keys:
            r=QHBoxLayout();r.setContentsMargins(0,0,0,0);r.addWidget(label(text,'studioKey'));value=label('—','studioValue');value.setAlignment(Qt.AlignmentFlag.AlignRight);r.addWidget(value,1);cc.addLayout(r);w.inspector_values[key]=value
        bc.addWidget(card)
    bc.addStretch();scroll.setWidget(body);sc.addWidget(scroll,1);row.addWidget(side);w.morph_inspector=side;w.add_page('morphology',page)
    w._layers=QMenu(w);panel=QWidget();panel.setObjectName('crystalLayers');lc=QVBoxLayout(panel);lc.setContentsMargins(12,12,12,12);lc.setSpacing(10)
    for title,key in [('BFDH поверх AE','overlay_bfdh'),('Молекулы','show_atoms'),('Рёбра','show_edges'),('hkl','show_hkl'),('Оси','show_axes')]:
        f=QCheckBox(title);f.setChecked(w.controls[key]);f.toggled.connect(lambda on,k=key:w.visual_changed(k,on));lc.addWidget(f);setattr(w,key+'_widget',f)
    w.colors=QComboBox();w.colors.addItems(['Авто','Семейства','SAR min']);w.colors.currentTextChanged.connect(lambda value:w.visual_changed('color_mode',value));lc.addWidget(label('Цвет морфологии'));lc.addWidget(w.colors);action=QWidgetAction(w._layers);action.setDefaultWidget(panel);w._layers.addAction(action)


def layers_menu(w):w._layers.popup(w.layers_button.mapToGlobal(w.layers_button.rect().bottomLeft()))


def surface(w):
    page=QWidget();col=QVBoxLayout(page);col.setContentsMargins(0,0,0,0);col.setSpacing(0)
    head=QWidget();head.setObjectName('crystalLightHead');head.setFixedHeight(75);bar=QGridLayout(head);bar.setContentsMargins(12,9,12,11);bar.setHorizontalSpacing(9);bar.setVerticalSpacing(8);items=[]
    w.surface_face_choice=QComboBox();w.offset_choice=QComboBox();w.surface_view=QComboBox();w.surface_view.addItems(['Совмещённый','Топография','Карта высот'])
    for title,f,width in [('ГРАНЬ',w.surface_face_choice,107),('СРЕЗ (OFFSET / D)',w.offset_choice,170),('ОТОБРАЖЕНИЕ',w.surface_view,150)]:items.append(field(title,f,width))
    w.surface_face_choice.activated.connect(lambda i:w.select_face(w.surface_face_choice.itemData(i)));w.offset_choice.activated.connect(w.select_offset);w.surface_view.currentTextChanged.connect(w.surface_mode_changed);w.surface_repeats=[]
    for title in ('T₁','T₂'):
        f=QSpinBox();f.setRange(1,100);f.setValue(1);f.valueChanged.connect(w.show_rugosity);items.append(field(title,f,56));w.surface_repeats.append(f)
    w.align_button=command('Нормаль',w.align,'i-target');w.align_button.setToolTip('Вид вдоль нормали');items.append(w.align_button);w.split_reset=command('½ / ½',lambda:w.surface_split.reset_sizes());w.split_reset.setToolTip('Восстановить разделение');items.append(w.split_reset);col.addWidget(head)
    for i,item in enumerate(items):bar.addWidget(item,0,i,Qt.AlignmentFlag.AlignBottom)
    bar.setColumnStretch(len(items),1);w.surface_header=head;w.surface_controls=items
    w.surface_split=WorkbenchSplitter();w.surface_split.splitterMoved.connect(lambda *a:split_changed(w));w.surface_split.reset.connect(lambda:split_changed(w));col.addWidget(w.surface_split,1);w.surface_stacks=[]
    for index,title in enumerate(('3D · Поверхность','2D · SAR vs offset')):
        pane=QWidget();pc=QVBoxLayout(pane);pc.setContentsMargins(0,0,0,0);pc.setSpacing(0);cap=label(title,'studioPaneTitle');cap.setFixedHeight(42);cap.setContentsMargins(14,0,0,0);pc.addWidget(cap);stack=QStackedWidget();pc.addWidget(stack,1)
        if index==0:
            w.surface_preview=SceneViewport(preferences=w.preferences);w.surface_preview.framePrepared.connect(lambda:w.framePrepared.emit() if w.view=='surface' else None);w.surface_preview.cameraChanged.connect(w.camera_changed);stack.addWidget(w.surface_preview)
        else:w.surface_plot_page=QWidget();layout=QVBoxLayout(w.surface_plot_page);layout.setContentsMargins(0,0,0,0);stack.addWidget(w.surface_plot_page);w.surface_plot_title=cap
        empty=QWidget();empty.setObjectName('studioEmpty');ec=QVBoxLayout(empty);ec.addStretch();text=label('Rugosity не рассчитана' if index==0 else 'Нет данных для графика','studioEmptyText');text.setAlignment(Qt.AlignmentFlag.AlignCenter);ec.addWidget(text)
        if index==0:ec.addWidget(command('Рассчитать Rugosity',lambda:w.open_operation('rugosity'),'i-play'),0,Qt.AlignmentFlag.AlignHCenter)
        ec.addStretch();stack.addWidget(empty);stack.setCurrentIndex(1);w.surface_stacks.append(stack);w.surface_split.addWidget(pane)
    w.surface_split.reset_sizes();w.surface_summary=label('—','studioSummary');w.surface_summary.setFixedHeight(35);w.surface_summary.setContentsMargins(15,0,0,0);col.addWidget(w.surface_summary);w.add_page('surface',page)


def split_changed(w):
    if w.surface_split.width()>0:w._workspace_state['surface_split']=w.surface_split.sizes();w.changed.emit()


def surface_available(w,available):
    for stack in w.surface_stacks:stack.setCurrentIndex(0 if available else 1)
    if not available:w.surface_summary.setText('—')
    else:
        records=w._surface['samples'];r=records[w.selected_offset];w.surface_summary.setText(f"Минимум SAR: {w._surface['minimum']:.4f}     Выбранный: {r['sar']:.4f}     Offset / d: {r['offset']:.4f}")
        w.surface_plot_title.setText('2D · Карта высот' if w.settings_data['view']=='Карта высот' else '2D · SAR vs offset')


def inspector(w):
    sync_views(w)
    for key,b in w.model_buttons.items():b.setChecked(key==w.display_model.get())
    f=w.face();w.selected_face_label.setText('('+w.selected_hkl+')' if f else '—');values={}
    if f:
        values['d']=f"{f['d_spacing_a']:.4f} Å"
        if 'morphology_area_fraction' in f:values['area']=f"{100*f['morphology_area_fraction']:.2f} %"
        if 'attachment_energy_kjmol' in f:values['ae']=f"{f['attachment_energy_kjmol']:.3f} кДж/моль";values['conv']='Да' if f.get('converged') else 'Не подтверждена'
        r=(w.summary or {}).get('rugosity',{}).get(w.selected_hkl,{})
        if r.get('samples'):values['sar']=f"{r['minimum']:.4f}";values['rq']=f"{r['samples'][min(w.selected_offset,len(r['samples'])-1)]['rq_a']:.4f} Å"
    for k,field in w.inspector_values.items():field.setText(values.get(k,'—'))


def theme(w,p):
    w.setStyleSheet(style(p));w.surface_split.set_theme(p)
    for b,key in w.buttons.values():b.setIcon(glyph(key,p['studioInk'],17,w.devicePixelRatioF()))
    for key,b in w.view_buttons.items():b.setIcon(glyph({'morphology':'cr-morph','surface':'cr-rough','comparison':'cr-compare'}[key],p['studioInk'],17,w.devicePixelRatioF()))
    for b,key in [(w.export_button,'i-export'),(w.calculate_button,'i-play')]:b.setIcon(glyph(key,p['studioInk'],17,w.devicePixelRatioF()))
    w.layers_button.setIcon(glyph('i-layers','#4b6870',17,w.devicePixelRatioF()));w.align_button.setIcon(glyph('cr-normal','#4b6870',17,w.devicePixelRatioF()))
    for preview in (w.morph_preview,w.surface_preview):preview.toolbar.set_theme(p)
    w._layers.setStyleSheet(style(p))
    for d in w.dialogs:
        if hasattr(d,'set_theme'):d.set_theme(p)
    for d in w.info_windows.values():d.setStyleSheet(style(p))


def style(p):
    from fglab_core.gui_themes import workbench_tone
    return f'''QDialog {{background:{p['toolbar']};}} QPushButton {{font-size:12px;}} QComboBox,QLineEdit,QSpinBox {{font-size:12px;min-width:0;}} QLabel#studioCaption {{color:{p['muted']};font-size:10px;font-weight:650;letter-spacing:.7px;}} QWidget#crystalWork {{background:white;border:1px solid {p['outline']};border-radius:10px;}} QWidget#crystalRail,QWidget#crystalRailBody,QWidget#crystalInspector,QWidget#crystalInspectorBody {{background:{p['toolbar']};}} QPushButton#crystalTool {{text-align:left;padding:0 9px;background:transparent;border:1px solid transparent;border-radius:7px;}} QPushButton#crystalTool:hover {{background:{p['raised']};border-color:{p['outline']};}} QPushButton#crystalTool:focus {{border-color:{p['accent']};}} QPushButton#crystalTool:checked {{background:{p['selected']};border-color:{p['accent']};}} QFrame#studioDivider {{background:{p['outline']};border:0;}} QWidget#crystalInspectorHead {{border-bottom:1px solid {p['outline']};}} QLabel#studioFaceTitle {{font-size:20px;font-weight:700;}} QWidget#studioCard {{background:{p['raised']};border:1px solid {p['outline']};border-radius:9px;}} QLabel#studioKey {{color:{p['muted']};font-size:11px;}} QLabel#studioValue {{font-size:11px;}} QWidget#crystalLightHead {{background:{workbench_tone(p,'#f7f9f8','workPaper')};border-bottom:1px solid {workbench_tone(p,'#dde6e4','workRule')};}} QWidget#crystalLightHead QLabel {{color:{workbench_tone(p,'#6b858d','muted')};}} QWidget#crystalLightHead QComboBox,QWidget#crystalLightHead QSpinBox,QWidget#crystalLightHead QPushButton {{background:{workbench_tone(p,'#ffffff','workCard')};color:{workbench_tone(p,'#3f5962','workInk')};border:1px solid {workbench_tone(p,'#d1dfdf','workRule')};border-radius:7px;font-size:12px;}} QWidget#crystalModels {{background:{workbench_tone(p,'#ffffff','workCard')};border:1px solid {workbench_tone(p,'#d1dfdf','workRule')};border-radius:8px;}} QWidget#crystalModels QPushButton {{border:0;background:transparent;}} QWidget#crystalModels QPushButton:checked {{background:{workbench_tone(p,'#dbece9','workSelected')};color:{workbench_tone(p,'#146d68','workAccent')};}} QLabel#studioLightTitle,QLabel#studioPaneTitle {{background:{workbench_tone(p,'#fafcfb','workPaper')};color:{workbench_tone(p,'#344f57','workInk')};font-size:12px;font-weight:650;border-bottom:1px solid {workbench_tone(p,'#e1ebe8','workRule')};}} QLabel#studioSummary {{background:{workbench_tone(p,'#f7faf8','workPaper')};color:{workbench_tone(p,'#426e70','muted')};font-size:11px;border-top:1px solid {workbench_tone(p,'#dfe8e5','workRule')};}} QWidget#studioEmpty {{background:{workbench_tone(p,'#ffffff','workCard')};}} QLabel#studioEmptyText {{color:{workbench_tone(p,'#789098','muted')};font-size:13px;}} QSplitter::handle {{background:{workbench_tone(p,'#e3eae8','workRule')};border:1px solid {workbench_tone(p,'#d5dfdd','workRule')};}} QSplitter#crInfoSplit::handle {{background:transparent;border:0;}} QSplitter::handle:hover {{background:{workbench_tone(p,'#cdded8','workRule')};}} QTableView {{font-size:11px;gridline-color:{p['outline']};}} QHeaderView::section {{font-size:10px;padding:9px;border:0;background:{p['raised']};color:{p['muted']};}} QLabel#crInfoTitle {{font-size:16px;font-weight:650;border-bottom:1px solid {p['outline']};}} QLabel#crInfoSource {{font-size:12px;color:{p['muted']};background:{p['raised']};border-bottom:1px solid {p['outline']};}} QWidget#crInfoFooter {{border-top:1px solid {p['outline']};}} QTextBrowser {{font-size:12px;padding:12px;border:1px solid {p['outline']};border-radius:9px;background:{p['raised']};}}'''+indicators(p)+paper_disabled(p['workCard'],'QWidget#crystalLightHead QPushButton','QWidget#crystalModels QPushButton')


def information(w):
    w.info_windows={};w.info_sources={};w._information_texts={}
    for key,title,size in [('faces','Грани',(1050,650)),('crystal','Кристалл',(730,620))]:
        win=QDialog(w);win.setWindowTitle('Кристалл · '+title);win.resize(*size);win.setMinimumSize(600,400);root=QVBoxLayout(win);root.setContentsMargins(0,0,0,0);root.setSpacing(0);w.info_windows[key]=win
        cap=label(win.windowTitle(),'crInfoTitle');cap.setFixedHeight(60);cap.setContentsMargins(19,0,19,0);root.addWidget(cap);source=label('','crInfoSource');source.setFixedHeight(35);source.setContentsMargins(18,0,18,0);w.info_sources[key]=source;root.addWidget(source)
        body=QWidget();col=QVBoxLayout(body);col.setContentsMargins(20,16,20,18);col.setSpacing(12);root.addWidget(body,1)
        if key=='faces':
            split=QSplitter();split.setObjectName('crInfoSplit');split.setHandleWidth(12);split.setChildrenCollapsible(False);w.table=ClearableTable();w.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);w.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection);w.table.verticalHeader().hide();w.table.verticalHeader().setDefaultSectionSize(31);w.table_model=SnapshotTable((),parent=w.table);w.table.setModel(w.table_model);w.table.selectionModel().selectionChanged.connect(w.table_pick);split.addWidget(w.table)
            detail=QWidget();detail.setObjectName('studioCard');dc=QVBoxLayout(detail);dc.setContentsMargins(15,15,15,15);dc.setSpacing(8);w.face_title=label('','studioCaption');dc.addWidget(w.face_title);w.face_details=QTextBrowser();w.face_details.setStyleSheet('QTextBrowser {border:0;background:transparent;padding:0;font-size:12px;}');dc.addWidget(w.face_details,1)
            actions=QHBoxLayout();actions.setSpacing(8);w.normal_button=command('Вид вдоль нормали',w.align);w.open_surface_button=command('Импортировать в «Поверхность»',w.open_surface)
            for b in (w.normal_button,w.open_surface_button):b.setStyleSheet('font-size:11px;padding:0 9px;');actions.addWidget(b)
            dc.addLayout(actions);split.addWidget(detail);split.setSizes([600,390]);col.addWidget(split,1);w.faces_split=split
        else:
            w.particle_choice=QComboBox();w.particle_choice.addItems(['smoothest','mean','selected']);w.particle_choice.currentTextChanged.connect(lambda value:(w.settings_data.__setitem__('particle_mode',value),w.update_inspector(),w.changed.emit()));col.addWidget(field('Particle Rugosity',w.particle_choice,300));box=QWidget();box.setObjectName('studioCard');bc=QVBoxLayout(box);bc.setContentsMargins(14,13,14,13);bc.addWidget(label('СВЕДЕНИЯ О КРИСТАЛЛЕ'));w.crystal_details=QTextBrowser();w.crystal_details.setStyleSheet('QTextBrowser {border:0;background:transparent;padding:0;}');bc.addWidget(w.crystal_details,1);col.addWidget(box,1)
        footer=QWidget();footer.setObjectName('crInfoFooter');fc=QHBoxLayout(footer);fc.setContentsMargins(18,12,18,12);fc.addStretch();fc.addWidget(command('Закрыть',win.hide,primary=True));root.addWidget(footer)


def resize(w):
    width=w.width();wide=width>=1000;small=width<740
    w.left.setFixedWidth(174 if wide else 135 if small else 150);w.morph_inspector.setFixedWidth(234 if wide else 186 if small else 214)
    w.source.parentWidget().setFixedWidth(275 if wide else 160 if small else 220);w.result_choice.parentWidget().setFixedWidth(280 if wide else 175 if small else 236)
    w.export_button.setText('Экспортировать' if width>=940 else '');w.calculate_button.setText('Рассчитать' if width>=940 else '')
    # Do not force a wide scientific split to make compact controls fit.
    if hasattr(w,'surface_controls'):
        layout=w.surface_header.layout();two=(w.width()-32-w.left.width())<750
        for i,item in enumerate(w.surface_controls):layout.addWidget(item,i//4 if two else 0,i%4 if two else i,Qt.AlignmentFlag.AlignBottom)
        layout.setColumnStretch(len(w.surface_controls),0 if two else 1);w.surface_header.setFixedHeight(140 if two else 75)
        orientation=Qt.Orientation.Vertical if small else Qt.Orientation.Horizontal
        if w.surface_split.orientation()!=orientation:w.surface_split.setOrientation(orientation)
