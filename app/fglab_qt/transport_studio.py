"""Persistent charge-transport contact list, scientific canvas and analysis."""
import json
from pathlib import Path
import numpy as np
from .auxiliary_dialog import present
from PySide6.QtCore import Qt,QSize,QRect,QModelIndex,QItemSelectionModel
from PySide6.QtGui import QColor,QPainter,QPen,QFont,QStandardItemModel,QStandardItem
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QComboBox, QCheckBox, QDialog, QListView, QStyledItemDelegate, QStyle, QAbstractItemView, QStackedWidget, QApplication
from fglab_qt.message_boxes import MessageBox as QMessageBox
from matplotlib.figure import Figure
from .plots import ScientificCanvas
from .workers import LatestWorker
from .mobility_studio import Studio,card,side,source_widget,command,label,finite
from .molecule_preview import MoleculePreview

class ContactDelegate(QStyledItemDelegate):
    def __init__(self,view):super().__init__(view);self.view=view
    def sizeHint(self,option,index):return QSize(250,69)
    def paint(self,p,opt,index):
        c=self.view.studio.colors
        if not c:return
        r=opt.rect.adjusted(0,0,-1,-6);on=bool(opt.state&QStyle.StateFlag.State_Selected);yes=index.data()=='☑';hover=bool(opt.state&QStyle.StateFlag.State_MouseOver);p.save();p.setRenderHint(QPainter.RenderHint.Antialiasing);p.setBrush(QColor(c['selected'] if on or hover else c['raised']));p.setPen(QPen(QColor(c['accent'] if on else c['outline']),1));p.drawRoundedRect(r.adjusted(1,1,-1,-1),8,8);check=QRect(r.left()+13,r.center().y()-7,14,14);p.setBrush(QColor('#5bb5af' if yes else c['panel']));p.setPen(QPen(QColor(c['muted']),1));p.drawRoundedRect(check,2,2)
        if yes:p.setPen(QPen(QColor('#ffffff'),1.8));p.drawLine(check.left()+3,check.top()+7,check.left()+6,check.top()+10);p.drawLine(check.left()+6,check.top()+10,check.left()+11,check.top()+3)
        pair=str(index.siblingAtColumn(2).data() or '');shift=str(index.siblingAtColumn(3).data() or '');distance=str(index.siblingAtColumn(4).data() or '');font=QFont(p.font());font.setPixelSize(12);font.setBold(True);p.setFont(font);p.setPen(QColor(c['ink']));text=f'Димер {index.row()+1:02d} · {pair}';p.drawText(QRect(r.left()+36,r.top()+12,r.width()-92,18),Qt.AlignmentFlag.AlignVCenter,p.fontMetrics().elidedText(text,Qt.TextElideMode.ElideRight,r.width()-92));font.setPixelSize(11);font.setBold(False);p.setFont(font);p.setPen(QColor(c['muted']));p.drawText(QRect(r.left()+36,r.top()+34,r.width()-46,17),Qt.AlignmentFlag.AlignVCenter,'Перенос '+shift);p.drawText(QRect(r.right()-75,r.top()+20,66,18),Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter,distance+' Å');p.restore()

class Contacts(QListView):
    def __init__(self,studio):
        super().__init__();self.studio=studio;self._rows=QStandardItemModel(0,5,self);self.setModel(self._rows);self.setModelColumn(1);self.setMouseTracking(True);self.setItemDelegate(ContactDelegate(self));self.setUniformItemSizes(True);self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection);self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);self.setSpacing(0);self.selectionModel().selectionChanged.connect(studio.contact_selected)
    def clear(self):
        self._rows.removeRows(0,self._rows.rowCount())

    def add_record(self,key,values):
        self._rows.appendRow([QStandardItem(str(key)),*(QStandardItem(str(v)) for v in values)])

    def cells(self,key):
        return tuple(self._rows.item(int(key),i).text() for i in range(1,5))

    def update_record(self,key,*,values):
        for i,value in enumerate(values,1):
            self._rows.item(int(key),i).setText(str(value))

    def selected_keys(self):
        return tuple(self._rows.item(i.row(),0).text() for i in self.selectedIndexes())

    def select_keys(self,keys):
        self.clearSelection()
        keys=(keys,) if isinstance(keys,(str,int)) else keys
        for key in keys:
            index=self._rows.index(int(key),1)
            if index.isValid():
                self.selectionModel().setCurrentIndex(index,QItemSelectionModel.SelectionFlag.SelectCurrent)

    def key_at(self,point):
        index=self.indexAt(point)
        return str(index.row()) if index.isValid() else None

    def mousePressEvent(self,event):
        self._press=event.position();index=self.indexAt(event.position().toPoint());self._repeat=index.isValid() and self.selectionModel().isSelected(index);self._check=False
        if not index.isValid():self.clearSelection();self.setCurrentIndex(QModelIndex());return
        rect=self.visualRect(index)
        if rect.left()+8<=event.position().x()<=rect.left()+31:self.studio.p.toggle_contact(str(index.row()));self.viewport().update();self._check=True;return
        super().mousePressEvent(event)
    def mouseReleaseEvent(self,event):
        if self._check:self._check=False;return
        if self._repeat and not event.modifiers() and (event.position()-self._press).manhattanLength()<QApplication.startDragDistance():self.clearSelection();self.setCurrentIndex(QModelIndex());return
        super().mouseReleaseEvent(event)
    def keyPressEvent(self,event):
        if event.key()==Qt.Key.Key_Space:self.studio.p.toggle_selected();return
        super().keyPressEvent(event)

class TransportStudio(Studio):
    def __init__(self,p):
        super().__init__(p,'transport');self.loaded_signature=None;self.last_pair=None;self.network_keys=set();self.site_available=False;self.network_reader=LatestWorker(p);self.network_reader.ready.connect(self.network_ready);self.network_reader.failed.connect(lambda e:p.app.status.set(str(e)));self.shell();choice=p.source_choice;self.source=choice;self.top.addWidget(label('CIF','mobilityCaption'));self.top.addWidget(source_widget(choice,197));self.top.addWidget(label('МОЛЕКУЛА','mobilityCaption'));self.central=QComboBox();self.central.setFixedSize(105,33);self.central.activated.connect(lambda i:p.values['central'].set(str(self.central.itemData(i)+1)));self.top.addWidget(self.central);self.top.addWidget(label('РАДИУС','mobilityCaption'));self.radius=self.simple(p.values['cutoff_a'],title='Радиус');self.radius.setFixedSize(66,33);self.top.addWidget(self.radius);self.top.addWidget(QLabel('Å'));self.top.addWidget(command('Сформировать димеры',self.generate));self.top.addStretch();self.result_box(156)
        left=QWidget();left.setObjectName('mobilitySide');left.setFixedWidth(278);col=QVBoxLayout(left);col.setContentsMargins(12,0,12,0);col.setSpacing(0);cap=label('Димеры','mobilitySideTitle');cap.setFixedHeight(48);col.addWidget(cap);self.cards=Contacts(self);p.contacts=self.cards;col.addWidget(self.cards,1);self.count=QLabel();self.count.setContentsMargins(0,8,0,8);col.addWidget(self.count);self.row.addWidget(left);self.left=left;self.preview=MoleculePreview(p,p.app,compact_toolbar=True);p.preview=self.preview;self.preview.setMinimumWidth(0);self.row.addWidget(self.preview,1);right,body=side(302,'Расчёт и анализ');self.right=right;self.row.addWidget(right)
        box,c=card('ПАРАМЕТРЫ ТРАНСПОРТА');grid=QGridLayout();grid.setContentsMargins(0,0,0,0);grid.setSpacing(8)
        for i,(title,var,options) in enumerate([('Носитель',p.carrier,{'Дырки':'hole','Электроны':'electron'}),('Плоскость',p.analysis_plane,['ab','ac','bc']),('Температура, K',p.values['temperature_k'],None),('Метод λ',p.values['reorganization_method'],{'Four-point':'four_point','Кристалл':'four_point_crystal','Huang–Rhys':'huang_rhys'})]):
            host=QWidget();fc=QVBoxLayout(host);fc.setContentsMargins(0,0,0,0);fc.setSpacing(5);fc.addWidget(label(title,'mobilityCaption'));fc.addWidget(self.simple(var,options,title,self.settings_changed));grid.addWidget(host,i//2,i%2)
        c.addLayout(grid);c.addWidget(label('Электронная структура','mobilityCaption'));self.theory=command('',self.parameters);c.addWidget(self.theory);self.site=QCheckBox('Учитывать Site energies');self.site.toggled.connect(self.site_changed);c.addWidget(self.site);line=QHBoxLayout();self.run=command('Рассчитать',self.calculate,'i-play',True);line.addWidget(self.run,1);gear=command('',self.parameters,'i-gear');gear.setFixedWidth(34);line.addWidget(gear);c.addLayout(line);self.state=QLabel();self.state.setWordWrap(True);self.state.hide();c.addWidget(self.state);body.addWidget(box)
        box,c=card('ПОДВИЖНОСТЬ');self.metric=label('—','mobilityMetric');c.addWidget(self.metric);self.curve_stack=QStackedWidget();self.curve_stack.setFixedHeight(180);self.figure=Figure(figsize=(2.6,1.8));self.canvas=ScientificCanvas(self.figure,p);self.curve_stack.addWidget(self.canvas);empty=label('Транспорт не рассчитан','mobilityEmpty');empty.setAlignment(Qt.AlignmentFlag.AlignCenter);self.curve_stack.addWidget(empty);self.curve_stack.setCurrentIndex(1);c.addWidget(self.curve_stack);line=QHBoxLayout();self.details_button=command('График и таблица переходов',self.details);line.addWidget(self.details_button,1);line.addWidget(command('CSV',p.export_csv));c.addLayout(line);body.addWidget(box);body.addStretch()
        self.details_window=QDialog(p);self.details_window.setWindowTitle('Транспорт · переходы');self.details_window.resize(1050,620);dc=QVBoxLayout(self.details_window);p.build_details(self.details_window,dc);exports=QHBoxLayout();exports.addStretch();exports.addWidget(command('График CSV',p.export_csv));exports.addWidget(command('Таблица CSV',p.export_table_csv));dc.addLayout(exports)
        present(self.details_window,(890,505))
        for v in [*p.values.values(),p.site,p.carrier,p.analysis_plane]:
            v.changed.connect(self.changed)
        p.analysis_plane.changed.connect(self.plane_changed)
        self.refresh()

    def plane_changed(self,*unused):
        if not self.p._transport_loading:
            self.p.values['plane'].set(self.p.analysis_plane.get())
    def site_changed(self,on):self.p.site.set(on);self.settings_changed()
    def clear_preview(self):self.last_pair=None;self.preview.clear();self.p.preview_window=None
    def inspected(self):
        if self.p.crystal is not None:self.show_central()
        self.changed()
    def show_central(self):
        self.last_pair=None;p=self.p
        if p.crystal is None:self.preview.clear();return
        from fglab_core.docking import Molecule
        i=max(0,min(len(p.crystal.instances)-1,int(p.values['central'].get())-1));m=p.crystal.instances[i];sp=p.crystal.species[m.species];self.preview.show(Molecule(sp.elements,m.xyz,'Молекула',''),preserve_view=False)
    def generate(self):
        try:
            p=self.p
            if not p.cif.get():raise ValueError('Выберите CIF.')
            cutoff=finite(self.radius.text(),'Радиус',1e-9)
            central=self.central.currentData()
            if central is None:central=int(p.values['central'].get())-1
            def ready():
                self.show_central();p.app.autosave_project();self.settings_changed();self.refresh()
            p.request_contacts(cutoff,central,after=ready)
        except Exception as e:QMessageBox.warning(self.p,'Димеры',str(e))
    def contact_selected(self,*a):
        if self._sync:return
        selection=self.p.contacts.selected_keys()
        if selection:self.p.show_dimer(index=int(selection[0]))
        else:self.preview.set_selection([]);self.show_central()
    def show_pair(self,pair,a,b,cell,title):
        from fglab_core.docking import Molecule,find_bonds
        xyz=np.vstack([pair['xyz_a'],pair['xyz_b']]);bonds=np.vstack([find_bonds(a,np.asarray(pair['xyz_a'])),find_bonds(b,np.asarray(pair['xyz_b']))+len(a)]);self.preview.show(Molecule(a+b,xyz,'Димер',''),preserve_view=False,bonds=bonds,groups={'A':range(len(a)),'B':range(len(a),len(a)+len(b))});
        self.preview._crystal_cell=np.asarray(cell,float);self.preview.show_crystal_axes=True
        from fglab_core.view_layers import sync_layers
        sync_layers(self.preview);width,height=self.preview.viewport();self.preview.camera.fit(np.vstack([self.preview.xyz,-self.preview.origin,np.asarray(cell)-self.preview.origin]),width/max(1,height));self.preview.redraw();self.last_pair=pair;return self.preview
    def cleared(self):self.loaded_signature=None;self.network_keys=set();self.network_reader.cancel();self.curve_stack.setCurrentIndex(1);self.metric.setText('—');self.changed()
    def signature(self):
        c=self.p.crystal
        if c is None:return None
        if getattr(self,'_signed_crystal',None) is not c:
            from fglab_core.crystal_analysis import signature
            self._signed_crystal=c;self._signature=signature(c)
        return self._signature
    def network_ready(self,packet):
        identity,folder,keys,site_available=packet
        if identity==self.p.app.store.identity and str(self.p.folder)==folder:self.network_keys=keys;self.site_available=site_available;self.changed()
    def load_network_keys(self):
        p=self.p;self.site_available=bool((p.summary or {}).get('site_model'));self.network_keys={tuple(row['key']) for row in (p.summary or {}).get('pairs',[]) if 'key' in row};file=p.folder/'quantum-network.json'
        if not file.is_file():return
        identity=p.app.store.identity;folder=str(p.folder);self.network_keys=None
        def read(cancel):
            import ijson
            with file.open('rb') as stream:
                keys=set()
                for key in ijson.items(stream,'pairs.item.key'):
                    if cancel.is_set():return identity,folder,set(),False
                    keys.add(tuple(key))
                stream.seek(0);site_available=False
                for prefix,event,value in ijson.parse(stream):
                    if cancel.is_set():return identity,folder,set(),False
                    if prefix=='site_model':site_available=event!='null';break
            return identity,folder,keys,site_available
        self.network_reader.submit(read)
    def loaded(self):
        p=self.p;saved=tuple(self.last_pair.get('key',[])) if self.last_pair else None
        camera=self.preview.view_state();previous=self.loaded_signature
        def finish():
            self._sync=True
            try:
                self.loaded_signature=self.signature();self.load_network_keys()
                if saved and previous==self.loaded_signature:
                    index=next((i for i,row in enumerate(p.contact_rows) if tuple(row['key'])==saved),None)
                    if index is not None:
                        p.contacts.select_keys(str(index));p.show_dimer(index=index);self.preview.restore_view(camera)
                    else:self.show_central()
                else:self.show_central()
                self.source.refresh();self.draw_curve()
            finally:self._sync=False
            self.changed()
        try:
            if p.summary and Path(p.cif.get()).is_file():
                p.request_contacts(float(p.values['cutoff_a'].get()),int(p.values['central'].get())-1,
                                   p.summary.get('settings',{}).get('selected_contact_keys'),after=finish)
            else:self.draw_curve()
        except Exception as e:p.app.status.set(str(e))
        self.changed()
    def compatible(self):
        p=self.p
        if not p.summary or self.loaded_signature!=self.signature():return False
        from fglab_core.catalog import method_name,basis_name
        old=p.summary['settings']
        for key in ('functional','basis','reorganization_method','embedding_cutoff_a','embedding_charge_method','site_charge_method','ewald_real_cut_a','ewald_kmax','site_tolerance_ev'):
            current={'CHELPG':'chelpg','MBIS':'mbis','Mulliken':'mulliken','Löwdin':'lowdin'}[p.site_charge.get()] if key=='site_charge_method' else p.values[key].get();a,b=current,old.get(key)
            if key in ('functional','basis'):
                if a is None or b is None:return False
                try:a,b=(method_name(a),method_name(b)) if key=='functional' else (basis_name(a),basis_name(b))
                except Exception:return False
            if str(a).lower()!=str(b).lower():
                try:
                    if float(a)==float(b):continue
                except (TypeError,ValueError):pass
                return False
        if p.site.get() and not self.site_available:return False
        return self.network_keys is not None and all(tuple(row['key']) in self.network_keys for i,row in enumerate(p.contact_rows) if i in p.contact_enabled)
    def calculate(self,stage=None):
        p=self.p
        if p.app.busy or self.network_keys is None:return False
        if self.compatible():
            from fglab_core.client_routes import reprocess_transport
            reprocess_transport(p);return True
        return bool(p.start())
    def settings_changed(self,stage=None):
        if self.compatible():
            from fglab_core.client_routes import schedule_transport
            schedule_transport(self.p)
        self.changed()
    def details(self):self.p.draw_table();self.details_window.show();self.details_window.raise_()
    def draw_curve(self):
        p=self.p
        try:
            if not p.summary or not p.summary.get('carriers'):raise ValueError('Транспорт не рассчитан')
            from fglab_core.transport_analysis import angular_curve
            angles,curve=angular_curve(p.summary,p.carrier.get(),p.analysis_plane.get());self.figure.clear();ax=self.figure.add_subplot(111,projection='polar');ax.plot(np.deg2rad(angles),curve,color='#176e79');ax.tick_params(labelsize=7);self.figure.tight_layout(pad=.7);self.canvas.draw_idle();p.figure=self.figure;p.current_curve=curve;self.metric.setText(f'{max(curve):.5g} см²/(В·с)');self.curve_stack.setCurrentIndex(0)
        except Exception:self.curve_stack.setCurrentIndex(1);self.metric.setText('—');p.current_curve=None
    def refresh(self):
        if not hasattr(self,'cards'):return
        p=self.p;self.theory.setText(p.values['functional'].get()+' / '+p.values['basis'].get()+' ▾');self.site.blockSignals(True);self.site.setChecked(p.site.get());self.site.blockSignals(False);self.count.setText(f'{len(p.contact_enabled)} из {len(p.contact_rows)} включены');self.cards.viewport().update();stamp=id(p.crystal)
        if getattr(self,'_crystal',None)!=stamp:
            self._crystal=stamp;self.central.blockSignals(True);self.central.clear()
            if p.crystal is not None:
                from fglab_core.crystal import independent_instances
                for i,index in enumerate(independent_instances(p.crystal)):self.central.addItem(f'{i+1} · {p.crystal.species[p.crystal.instances[index].species].formula}',index)
            self.central.blockSignals(False)
        if p.crystal is not None:
            try:self.central.setCurrentIndex(p.crystal.instances[int(p.values['central'].get())-1].species)
            except (ValueError,IndexError):self.central.setCurrentIndex(-1)
        self.result_catalog();stale=bool(p.summary and self.loaded_signature!=self.signature());self.state.setText('Результат относится к другой геометрии.' if stale else '');self.run.setEnabled(bool(p.contact_rows and p.contact_enabled) and not p.app.busy and self.network_keys is not None);self.details_button.setEnabled(bool(p.summary and p.summary.get('carriers') and not stale))
        self.state.setVisible(bool(self.state.text()))
        if stale or not p.summary:self.curve_stack.setCurrentIndex(1);self.metric.setText('—')
        elif self.network_keys is None:self.state.setText('Чтение сохранённой электронной сети…')
        elif not self.compatible():
            self.state.setText('Требуются новые электронные данные.')
            if getattr(p,'_local_timer',None):p.scheduler.cancel(p._local_timer);p._local_timer=None
        elif p.summary:
            try:
                if any(float(p.values[k].get())!=float(p.summary['settings'].get(k,p.defaults[k])) for k in ('temperature_k','lambda_hole_ev','lambda_electron_ev','cutoff_a')):self.state.setText('Параметры изменены · результат не обновлён')
            except (TypeError,ValueError):self.state.setText('Проверьте параметры расчёта')
        self.state.setVisible(bool(self.state.text()))
    def suspend(self):super().suspend();self.details_window.hide()
