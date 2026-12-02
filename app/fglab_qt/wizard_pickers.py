"""Private atom selection and draggable 1H equivalence groups from the Tk workflow."""
import colorsys,json,re
from PySide6.QtCore import Qt,Signal,QMimeData,QPoint
from PySide6.QtGui import QColor,QDrag,QPainter,QPen,QPixmap
from PySide6.QtWidgets import (QDialog,QWidget,QVBoxLayout,QHBoxLayout,QLineEdit,QLabel,
    QPushButton,QScrollArea,QSplitter,QFrame,QApplication)
from geometry_editor.model import Molecule
from .molecular_viewport import MolecularViewport
from .compact_dialog import skin
from .molecule_result_studio import colors,preferences

class AtomPicker(QDialog):
    def __init__(self,owner,instance,key,*,pes=False):
        super().__init__(owner);self.preferences=preferences(owner.host or owner);self.owner=owner;self.instance=instance;self.key=key;self.pes=pes
        self.data=owner.model.properties[instance];self.setWindowTitle('PES · выбор атомов' if pes else 'Выбор атомов · номера от 1');self.resize(720,570)
        layout=QVBoxLayout(self);row=QHBoxLayout();row.addWidget(QLabel('Атомы (1…N)'));self.input=QLineEdit(str(self.data[key]));row.addWidget(self.input,1);self.count=QLabel();row.addWidget(self.count);layout.addLayout(row)
        self.preview=MolecularViewport(preferences=getattr(owner.host,'preferences',{}));self.preview.mode='select';self.preview.internal_pick=True;self.preview.numbering=True
        self.preview.bind(Molecule.from_data(owner.model.state_snapshot()),fit=True);self.ids=self.preview.molecule.ids
        if pes:
            self.preview.toolbar.hide();self.preview.gesture_help.hide();self.preview.gesture_help.popup.hide()
        layout.addWidget(self.preview,1);self.preview.atomPicked.connect(self.pick);self.input.textEdited.connect(self.sync)
        row=QHBoxLayout();clear=QPushButton('Снять выделение');clear.clicked.connect(lambda:self.input.setText(''));self.input.textChanged.connect(self.sync);row.addWidget(clear);row.addStretch()
        apply=QPushButton('Готово' if pes else 'Применить');apply.setProperty('compactPrimary',True);apply.clicked.connect(self.apply);row.addWidget(apply);layout.addLayout(row);skin(self);self.sync()
    def selected(self):
        try:values=[int(v)-1 for v in re.split(r'[\s,;]+',self.input.text().strip()) if v]
        except ValueError:return []
        if len(values)!=len(set(values)) or any(i<0 or i>=len(self.ids) for i in values):return []
        if self.pes:
            from fglab_core.pes import KINDS
            if len(values)>KINDS[self.data['pes_coordinate']][1]:return []
        return values
    def sync(self,*args):
        selected=self.selected();self.preview.selected=[self.ids[i] for i in selected];self.preview.prepare()
        if self.pes:
            from fglab_core.pes import KINDS
            self.count.setText(f"{len(selected)} / {KINDS[self.data['pes_coordinate']][1]}")
            self.data[self.key]=self.input.text()
            if self.owner.form and self.owner.form.instance==self.instance:self.owner.form.refresh()
            self.owner.invalidate()
        else:self.count.setText('Выбраны: '+', '.join(str(i+1) for i in selected))
    def pick(self,ident):
        index=self.ids.index(ident);selected=self.selected()
        if index in selected:selected.remove(index)
        else:
            if self.pes:
                from fglab_core.pes import KINDS
                if len(selected)==KINDS[self.data['pes_coordinate']][1]:selected=[]
            selected.append(index)
        self.input.setText(' '.join(str(i+1) for i in selected))
    def apply(self):
        self.data[self.key]=self.input.text()
        if self.key=='epr_atoms':self.data['epr_nuclei_mode']='atoms'
        if self.owner.form:self.owner.form.refresh()
        self.owner.invalidate();self.close()
    def closeEvent(self,event):
        self.preview.release_renderer();self.preview.worker.close();self.preview.timer.stop();super().closeEvent(event)


class HydrogenChip(QPushButton):
    hover=Signal(object)
    def __init__(self,atom,color,owner,parent):
        super().__init__(f'({atom+1})H',parent);self.color=color;self.atom=atom;self.owner=owner;self.start=None;self.setFixedSize(55,24)
        self.setStyleSheet(f'QPushButton {{color:#183440;background:{color};border:1px solid #77949c;border-radius:5px;font-weight:700;padding:0px;}}')
    def enterEvent(self,e):self.owner.highlight(self.atom);super().enterEvent(e)
    def leaveEvent(self,e):self.owner.highlight(None);super().leaveEvent(e)
    def mousePressEvent(self,event):self.start=event.position().toPoint();super().mousePressEvent(event)
    def mouseMoveEvent(self,event):
        if self.start is None or (event.position().toPoint()-self.start).manhattanLength()<QApplication.startDragDistance():return
        drag=QDrag(self);data=QMimeData();data.setData('application/x-fglab-hydrogen',str(self.atom).encode());drag.setMimeData(data)
        pixmap=QPixmap(self.size()*self.devicePixelRatioF());pixmap.setDevicePixelRatio(self.devicePixelRatioF());pixmap.fill(Qt.GlobalColor.transparent)
        painter=QPainter(pixmap);painter.setRenderHint(QPainter.RenderHint.Antialiasing);painter.setBrush(QColor(self.color));painter.setPen(QPen(QColor('#77949c'),1));painter.drawRoundedRect(self.rect().adjusted(1,1,-1,-1),5,5);font=self.font();font.setBold(True);painter.setFont(font);painter.setPen(QColor('#183440'));painter.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,self.text());painter.end()
        drag.setPixmap(pixmap);drag.setHotSpot(self.start);self.owner.highlight(None);self.start=None;drag.exec(Qt.DropAction.MoveAction)
    def mouseReleaseEvent(self,event):self.start=None;super().mouseReleaseEvent(event)

class GroupRow(QFrame):
    def __init__(self,owner,index,color,atoms,*,new=False):
        super().__init__();self.setObjectName('nmrGroup');self.owner=owner;self.index=index;self.new=new;self.setAcceptDrops(True);self.setMinimumHeight(70)
        self.setStyleSheet('QFrame#nmrGroup {border:1px '+('dashed' if new else 'solid')+' '+owner.theme['border']+';border-radius:7px;}')
        layout=QVBoxLayout(self);layout.setContentsMargins(6,6,6,6)
        if new:layout.addWidget(QLabel('+ Новая группа'))
        elif index is not None:
            label=QLabel(f'●  Группа {index+1}');label.setStyleSheet(f'color:#183440;background:{color};border:0;');layout.addWidget(label)
        self.chips=QWidget();layout.addWidget(self.chips);self.atoms=list(atoms);self.color=color;self.widgets=[HydrogenChip(a,color,owner,self.chips) for a in sorted(atoms)]
    def resizeEvent(self,e):
        cols=max(1,(self.width()-12)//60)
        for i,w in enumerate(self.widgets):w.move((i%cols)*60,(i//cols)*29)
        self.chips.setFixedHeight(max(25,((len(self.widgets)+cols-1)//cols)*29));super().resizeEvent(e)
    def mousePressEvent(self,event):
        self.owner.selected=None if self.owner.selected==self.index else self.index;self.owner.select_rows();super().mousePressEvent(event)
    def dragEnterEvent(self,e):
        if e.mimeData().hasFormat('application/x-fglab-hydrogen'):self.setProperty('drop',True);self.setStyleSheet('QFrame#nmrGroup {border:1px dashed '+self.owner.theme['accent']+';border-radius:7px;}');e.acceptProposedAction()
    def dragLeaveEvent(self,e):self.owner.select_rows();super().dragLeaveEvent(e)
    def dropEvent(self,e):
        try:atom=int(bytes(e.mimeData().data('application/x-fglab-hydrogen')).decode())
        except ValueError:return
        self.owner.assign(atom,len(self.owner.groups) if self.new else self.index);e.acceptProposedAction()

class HydrogenGroups(QDialog):
    def __init__(self,owner,instance):
        super().__init__(owner);self.preferences=preferences(owner.host or owner);self.owner=owner;self.data=owner.model.properties[instance];self.groups=[];self.colors=[];self.selected=None;self.theme=colors(self.preferences)
        self.snapshot=owner.model.state_snapshot();self.hydrogens=[i for i,a in enumerate(self.snapshot['atoms']) if a['element']=='H'];self.serial=0
        from fglab_core.molecule_spectroscopy import equivalence
        elements=[a['element'] for a in self.snapshot['atoms']]
        try:
            stored=json.loads(self.data.get('nmr_hydrogen_groups') or '[]')
            seen=[i for g in stored for i in g]
            if any(i not in self.hydrogens for i in seen) or len(seen)!=len(set(seen)):raise ValueError()
            self.groups=[set(g) for g in stored]
            canonical=lambda rows:'; '.join(' '.join(str(i+1) for i in sorted(g)) for g in rows if len(g)>=2)
            expected=[set(g) for g in equivalence(self.data['nmr_equivalent_atoms'],elements,'HC') if all(i in self.hydrogens for i in g)]
            if canonical(self.groups)!=canonical(expected):self.groups=expected
        except (ValueError,TypeError):self.groups=[]
        for _ in self.groups:self.colors.append(self.new_color())
        self.setWindowTitle('Эквивалентные водороды · ¹H ЯМР');self.resize(min(980,self.screen().availableGeometry().width()-24),min(620,self.screen().availableGeometry().height()-50));self.setMinimumSize(610,390)
        root=QVBoxLayout(self);split=QSplitter();left=QWidget();column=QVBoxLayout(left);column.setContentsMargins(0,0,6,0);column.addWidget(QLabel('Группы эквивалентных ¹H'));self.scroll=QScrollArea();self.scroll.setWidgetResizable(True);column.addWidget(self.scroll,1)
        row=QHBoxLayout();add=QPushButton('Добавить группу');add.clicked.connect(self.add);row.addWidget(add);delete=QPushButton('Удалить');delete.clicked.connect(self.delete);row.addWidget(delete);column.addLayout(row)
        column.addWidget(QLabel('Водороды без группы'));self.pool_scroll=QScrollArea();self.pool_scroll.setWidgetResizable(True);self.pool_scroll.setMaximumHeight(150);column.addWidget(self.pool_scroll)
        split.addWidget(left);self.preview=MolecularViewport(preferences=getattr(owner.host,'preferences',{}));self.preview.mode='orbit';self.preview.numbering=False;self.preview.bind(Molecule.from_data(self.snapshot),fit=True);split.addWidget(self.preview);split.setSizes([360,660]);root.addWidget(split,1)
        row=QHBoxLayout();row.addStretch();cancel=QPushButton('Отмена');cancel.clicked.connect(self.reject);row.addWidget(cancel);apply=QPushButton('Применить');apply.setProperty('compactPrimary',True);apply.clicked.connect(self.apply);row.addWidget(apply);root.addLayout(row);skin(self);self.redraw()
    def new_color(self):
        h=(self.serial*.61803398875+.05)%1;self.serial+=1
        return '#%02x%02x%02x'%tuple(int(v*255) for v in colorsys.hsv_to_rgb(h,.23,.98))
    def add(self):self.groups.append(set());self.colors.append(self.new_color());self.selected=len(self.groups)-1;self.redraw()
    def delete(self):
        if self.selected is None or self.selected>=len(self.groups):return
        self.groups.pop(self.selected);self.colors.pop(self.selected);self.selected=None;self.redraw()
    def assign(self,atom,target):
        if atom not in self.hydrogens:return
        if target==len(self.groups):self.groups.append(set());self.colors.append(self.new_color())
        for group in self.groups:group.discard(atom)
        if target is not None:self.groups[target].add(atom)
        self.selected=target;self.redraw()
    def redraw(self):
        host=QWidget();layout=QVBoxLayout(host);layout.setContentsMargins(0,0,0,0);layout.setSpacing(3);self.rows=[]
        for i,(group,color) in enumerate(zip(self.groups,self.colors)):
            row=GroupRow(self,i,color,group);layout.addWidget(row);self.rows.append(row)
        row=GroupRow(self,len(self.groups),'#e0e8ec',[],new=True);layout.addWidget(row);self.rows.append(row);layout.addStretch();old=self.scroll.takeWidget()
        if old:old.deleteLater()
        self.scroll.setWidget(host);assigned=set().union(*self.groups) if self.groups else set();pool=GroupRow(self,None,'#e0e8ec',set(self.hydrogens)-assigned)
        old=self.pool_scroll.takeWidget()
        if old:old.deleteLater()
        self.pool_scroll.setWidget(pool);self.highlight(None);self.select_rows()
        colors=[None]*len(self.snapshot['atoms'])
        for group,color in zip(self.groups,self.colors):
            for i in group:colors[i]=color
        self.preview.atom_colors=colors;self.preview.frame_key=None;self.preview.prepare()
    def select_rows(self):
        for i,row in enumerate(self.rows):row.setStyleSheet('QFrame#nmrGroup {border:1px '+('solid '+self.theme['accent'] if i==self.selected else ('dashed ' if row.new else 'solid ')+self.theme['border'])+';border-radius:7px;}')
    def highlight(self,atom):self.preview.selected=[] if atom is None else [self.preview.molecule.ids[atom]];self.preview.prepare()
    def apply(self):
        self.data['nmr_equivalent_atoms']='; '.join(' '.join(str(i+1) for i in sorted(g)) for g in self.groups if len(g)>=2)
        self.data['nmr_hydrogen_groups']=json.dumps([sorted(g) for g in self.groups]);self.data['nmr_equivalence']='manual'
        if self.owner.form:self.owner.form.refresh()
        self.owner.invalidate();self.accept()
    def done(self,result):self.preview.release_renderer();self.preview.worker.close();self.preview.timer.stop();super().done(result)
