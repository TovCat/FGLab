"""Task-oriented controls for the embedded plot editor. All changes use its document journal."""
from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QWidget,QLabel,QPushButton,QVBoxLayout,QHBoxLayout,QDialog,QLineEdit,QListWidget,QListWidgetItem,QFormLayout,QDoubleSpinBox,QCheckBox,QComboBox,QSizePolicy,QGridLayout)
from .color_picker import ColorPicker

def button(row,text,tip,slot):
    b=QPushButton(text);b.setToolTip(tip);b.clicked.connect(lambda _=False:slot());row.addWidget(b);return b

def header(ed,layout):
    w=QWidget();w.setObjectName('plotTaskHeader');row=QHBoxLayout(w);row.setContentsMargins(12,6,10,6)
    titles=QVBoxLayout();titles.setSpacing(0);small=QLabel('РАБОЧАЯ КНИГА');small.setProperty('railCaption',True);titles.addWidget(small)
    ed.book_title=QLabel();ed.book_title.setObjectName('bookCaption');ed.book_title.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred);titles.addWidget(ed.book_title);row.addLayout(titles,1)
    for key in ('open','save'):
        row.addWidget(ed.tools[key]);ed.tools[key].show()
    button(row,'Импорт','Добавить таблицу из файла.',ed.import_data)
    ed.context_export=button(row,'Экспорт','Экспортировать активный документ.',lambda:ed.safe(ed.worksheet.export_data if ed.pages.currentIndex() else ed.publication));ed.context_export.setObjectName('plotPrimary')
    button(row,'Команды','Найти команду или открыть дополнительные инструменты.',lambda:catalog(ed))
    layout.addWidget(w)

def objects(ed,kinds):
    layer=ed.layer_picker.currentData()
    return [o for o in ed.document.objects.values() if o.kind in kinds and (not layer or ed.document.parent_layer(o)==layer) and not o.data.get('render_only')]

def quick(ed,kind):
    if ed.busy:return
    layer=ed.layer_picker.currentData()
    items=objects(ed,('axis',) if kind=='Оси' else ('line','scatter','bar','errorbar') if kind=='Серии' else ('legend',))
    if not items:
        if kind=='Легенда' and layer:ed.select([layer]);ed.add_legend()
        else:ed.status.setText('В выбранном слое нет редактируемых объектов этого типа.')
        return
    dlg=QDialog(ed);dlg.setWindowTitle(kind);dlg.setMinimumWidth(345)
    lay=QVBoxLayout(dlg);form=QFormLayout();lay.addLayout(form)
    choice=QComboBox()
    for o in items:choice.addItem(o.name,o.id)
    form.addRow({'Оси':'Ось','Серии':'Серия','Легенда':'Легенда'}[kind],choice)
    change={};entry=QLineEdit();width=QDoubleSpinBox();width.setRange(.1,30);width.setDecimals(2)
    visible=QCheckBox('Показывать легенду');paint=QPushButton();color=['']
    def chip(c):
        color[0]=c;paint.setText(c.upper());paint.setStyleSheet('border-left:12px solid '+c+';')
    def choose():
        c=ColorPicker.getColor(QColor(color[0]),dlg)
        if c.isValid():chip(c.name())
    paint.clicked.connect(choose)
    if kind=='Оси':
        form.addRow('Подпись',entry)
        low=QLineEdit();high=QLineEdit();form.addRow('Минимум',low);form.addRow('Максимум',high)
        auto=QCheckBox('Автоматический диапазон');inverse=QCheckBox('Обратное направление')
        form.addRow(auto);form.addRow(inverse)
        auto.toggled.connect(low.setDisabled);auto.toggled.connect(high.setDisabled)
        error=QLabel();error.setWordWrap(True);form.addRow(error)
    elif kind=='Серии':form.addRow('Цвет',paint);form.addRow('Толщина линии',width)
    else:form.addRow(visible)
    def fill():
        props=items[choice.currentIndex()].properties
        if kind=='Оси':
            a,b=sorted((props['minimum'],props['maximum']));low.setText(str(a));high.setText(str(b));auto.setChecked(bool(props.get('auto',False)));inverse.setChecked(bool(props.get('inverted',False)));error.clear()
            linked=bool(items[choice.currentIndex()].data.get('linked'));auto.setDisabled(linked);inverse.setDisabled(linked);low.setDisabled(linked or auto.isChecked());high.setDisabled(linked or auto.isChecked())
        entry.setText(props.get('label',''));chip(props.get('color','#337bbb'));width.setEnabled('linewidth' in props);width.setValue(props.get('linewidth',1));visible.setChecked(bool(props.get('visible',True)))
    choice.currentIndexChanged.connect(fill);fill();row=QHBoxLayout();lay.addLayout(row)
    def full():
        ed.properties_on.setChecked(True);ed.select([choice.currentData()]);dlg.reject()
    button(row,'Все свойства','Открыть инспектор выбранного объекта.',full);row.addStretch()
    def accept():
        if kind=='Оси' and auto.isEnabled() and not auto.isChecked():
            import math
            try:
                a,b=[float(w.text().replace(',','.')) for w in (low,high)]
                if not (math.isfinite(a) and math.isfinite(b) and a<b):raise ValueError()
                if items[choice.currentIndex()].properties['scale']=='log' and a<=0:raise ValueError()
            except ValueError:
                error.setText('Проверьте границы: минимум должен быть меньше максимума, на логарифмической оси обе границы положительны.');return
        dlg.accept()
    button(row,'Отмена','Закрыть без изменений.',dlg.reject);button(row,'Применить','Сохранить изменение.',accept)
    if dlg.exec():
        obj=items[choice.currentIndex()]
        if kind=='Оси':
            change={'label':entry.text()}
            if auto.isEnabled():change.update(auto=auto.isChecked(),inverted=inverse.isChecked())
            if auto.isEnabled() and not auto.isChecked():change.update(minimum=float(low.text().replace(',','.')),maximum=float(high.text().replace(',','.')))
        elif kind=='Легенда':change={'visible':visible.isChecked()}
        else:
            change={'color':color[0]}
            if width.isEnabled():change['linewidth']=width.value()
        ed.safe(lambda:ed.document.style([obj.id],change))
    dlg.deleteLater()

def graphbar(ed):
    w=ed.canvas_tools;row=w.layout()
    for i in range(row.count()):
        item=row.itemAt(i).widget()
        if item:item.hide()
    while row.count():row.takeAt(0)
    ed.quick_buttons={}
    for name,tip,fn in [('Оси','Изменить подпись и свойства оси.',lambda:quick(ed,'Оси')),('Серии','Настроить цвет и толщину серии.',lambda:quick(ed,'Серии')),('Легенда','Добавить или настроить легенду.',lambda:quick(ed,'Легенда')),('Надпись','Указать место для надписи на графике.',lambda:ed.arm_tool('text')),('Анализ','Открыть обработку данных серии.',ed.open_analysis),('Уместить','Вписать данные в область графика.',ed.fit)]:
        ed.quick_buttons[name]=button(row,name,tip,lambda f=fn:ed.safe(f))
    ana=ed.quick_buttons['Анализ'];ed.analysis_action.changed.connect(lambda:ana.setEnabled(ed.analysis_action.isEnabled()));ana.setEnabled(ed.analysis_action.isEnabled())
    for k in ('undo','redo'):row.addWidget(ed.tools[k]);ed.tools[k].show()
    widgets=[row.itemAt(i).widget() for i in range(row.count())]
    inner=QWidget(w);grid=QGridLayout(inner);grid.setContentsMargins(0,0,0,0);grid.setHorizontalSpacing(4);grid.setVerticalSpacing(2)
    row.setContentsMargins(3,2,3,2)
    for b in widgets:row.removeWidget(b)
    row.addWidget(inner)
    prev=[None]
    def arrange(width):
        positions=[];x=0;y=0;c=0
        for b in widgets:
            bw=b.sizeHint().width()+5
            if x and x+bw>max(120,width-12):y+=1;c=0;x=0
            positions.append((y,c));x+=bw;c+=1
        if prev[0]!=positions:
            for b,(rr,cc) in zip(widgets,positions):grid.addWidget(b,rr,cc)
            grid.setColumnStretch(len(widgets),1);prev[0]=positions
        return (y+1)*max(31,max(b.sizeHint().height()+3 for b in widgets))+5
    ed.task_bar_height=arrange

def catalog(ed):
    dlg=QDialog(ed);dlg.setWindowTitle('Команды Plot Studio');dlg.resize(620,460)
    lay=QVBoxLayout(dlg);search=QLineEdit();search.setPlaceholderText('Поиск по всем командам…');lay.addWidget(search)
    mid=QHBoxLayout();lay.addLayout(mid,1);groups=QListWidget();groups.setMaximumWidth(148);lst=QListWidget();mid.addWidget(groups);mid.addWidget(lst,1);records=[]
    names={'Файл':'Книга','Вид':'Рабочая область','Правка':'Правка','График':'График','Справка':'Справка','Анализ':'Обработка'}
    if not hasattr(ed,'_catalog_menus'):ed._catalog_menus=set()
    def visit(menu,group,prefix=''):
        ed._catalog_menus.add(menu);ed._catalog_menus.add(menu.menuAction())
        menu.aboutToShow.emit()
        for a in menu.actions():
            title=a.text().split('\t')[0].replace('&','')
            if a.isSeparator() or not title or title.startswith('Найти команду'):continue
            child=a.menu()
            if child:visit(child,group,prefix+title+' / ');continue
            records.append((group,prefix+title+(' ✓' if a.isChecked() else ''),a.trigger,a.isEnabled()))
    for m in ed.menuBar().actions():
        menu=m.menu()
        if menu is not None:ed._catalog_menus.add(m);visit(menu,names.get(m.text(),m.text()))
    visit(ed.worksheet.sheet_menu,'Листы')
    for mode,title in [('text','Текст в слое'),('text-data','Текст в координатах данных'),('text-page','Текст на странице'),('line','Отрезок'),('arrow','Стрелка'),('rect','Прямоугольник'),('ellipse','Эллипс'),('picture','Изображение'),('read','Координаты X/Y'),('point','Ближайшая точка')]:
        records.append(('Рисунок',title,lambda m=mode:(ed.pages.setCurrentIndex(0),ed.arm_tool(m)),True))
    for i in range(ed.layer_picker.count()):
        records.append(('Рисунок','Активный слой / '+ed.layer_picker.itemText(i),lambda n=i:ed.layer_picker.setCurrentIndex(n),True))
    records.extend([('Рисунок','Добавить слой',ed.add_layer,True),('Рисунок','Вернуть выбор' if ed.mode.currentIndex() else 'Включить масштаб',lambda:ed.mode.setCurrentIndex(1-ed.mode.currentIndex()),True)])
    groups.addItems(['Все',*dict.fromkeys(r[0] for r in records)])
    row=QHBoxLayout();lay.addLayout(row);row.addStretch();button(row,'Закрыть','Закрыть каталог.',dlg.reject);run=button(row,'Выполнить','Запустить выбранную команду.',dlg.accept)
    def fill():
        lst.clear();g=groups.currentItem();term=search.text().casefold().strip()
        for i,(group,title,fn,on) in enumerate(records):
            if (term or not g or g.text() in ('Все',group)) and term in (group+' '+title).casefold():
                item=QListWidgetItem(title);item.setToolTip(group+' · '+title);item.setData(Qt.ItemDataRole.UserRole,i);lst.addItem(item)
                if not on:item.setFlags(Qt.ItemFlag.NoItemFlags)
        if lst.count():lst.setCurrentRow(0)
        sync()
    def sync():
        item=lst.currentItem();run.setEnabled(bool(item and item.flags()&Qt.ItemFlag.ItemIsEnabled))
    search.textChanged.connect(fill);groups.currentRowChanged.connect(fill);lst.currentRowChanged.connect(sync)
    lst.itemActivated.connect(lambda _:dlg.accept() if run.isEnabled() else None);search.returnPressed.connect(lambda:dlg.accept() if run.isEnabled() else None)
    groups.setCurrentRow(1 if groups.count()>1 else 0);search.setFocus()
    accepted=dlg.exec()
    if accepted and lst.currentItem() is not None:
        fn=records[lst.currentItem().data(Qt.ItemDataRole.UserRole)][2];ed.safe(fn)
    dlg.deleteLater()
