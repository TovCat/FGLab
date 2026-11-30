"""Compact recommendation followed by the original opt-in technical details."""
from copy import deepcopy
from .auxiliary_dialog import present
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QTabWidget,QTextBrowser,QRadioButton,QWidget
from .workers import LatestWorker

class RecommendationDialog(QDialog):
    def __init__(self,owner,instance=None):
        super().__init__(owner);self.owner=owner;self.instance=instance;self.current=None;self.preference=owner.model.preferences.get(instance or 'geometry','balanced')
        self.setWindowTitle('Посоветовать уровень теории');self.resize(540,210)
        layout=QVBoxLayout(self);self.level=QLabel('Анализ структуры…');self.level.setWordWrap(True);self.level.setStyleSheet('font-size:20px;font-weight:600;');layout.addWidget(self.level)
        self.status=QLabel();self.status.setWordWrap(True);layout.addWidget(self.status);layout.addStretch()
        row=QHBoxLayout();technical=QPushButton('Техническая информация');technical.clicked.connect(self.technical);row.addWidget(technical);row.addStretch()
        close=QPushButton('Закрыть');close.clicked.connect(self.reject);row.addWidget(close)
        self.apply=QPushButton('Применить');self.apply.setEnabled(False);self.apply.clicked.connect(self.commit);row.addWidget(self.apply);layout.addLayout(row)
        self.worker=LatestWorker(self);self.worker.ready.connect(self.received);self.worker.failed.connect(lambda error:self.status.setText(str(error)));self.refresh()
    def refresh(self):
        model=deepcopy(self.owner.model);model.preferences[self.instance or 'geometry']=self.preference
        profile=deepcopy(self.owner.profile);self.apply.setEnabled(False)
        def advise(cancel):
            actual=profile
            if actual is None or actual.get('graph_status')=='pending':
                from fglab_core.theory_profile import compute,packet
                actual=compute(packet(model.molecule(),model.geometry['charge'],model.geometry['multiplicity']),cancel=cancel)
            return model.advice(self.instance,actual)
        self.worker.submit(advise)
    def received(self,rec):
        self.current=rec;data=rec['settings'];method=data.get('functional');basis=data.get('basis')
        from fglab_core.molecule_catalog import normalized
        self.level.setText((method+('' if normalized(method)=='r2scan3c' else ' / '+str(basis or ''))) if method else 'Нет автоматической рекомендации')
        self.status.setText({'recommended':'','provisional':'Предварительная рекомендация','requires_review':'Требуется проверка постановки','unsupported':'Автоматический маршрут недоступен','diagnostic_first':'Сначала электронная диагностика'}[rec['status']])
        self.apply.setEnabled(bool(data) and rec['status']!='unsupported')
        if hasattr(self,'technical_tabs'):self.fill_technical()
    def technical(self):
        if hasattr(self,'technical_window'):self.technical_window.show();self.technical_window.raise_();return
        window=self.technical_window=QDialog(self);window.setWindowTitle('Техническая информация');window.resize(860,660)
        layout=QVBoxLayout(window);self.technical_tabs={};book=QTabWidget();layout.addWidget(book)
        for key,title in [('protocol','Протокол'),('structure','Структура'),('evidence','Источники')]:
            page=QWidget();column=QVBoxLayout(page)
            if key=='protocol':
                row=QHBoxLayout()
                for value,text in [('fast','Предварительный'),('balanced','Рабочий'),('check','Проверка')]:
                    button=QRadioButton(text);button.setChecked(value==self.preference);button.toggled.connect(lambda on,v=value:self.select_preference(v) if on else None);row.addWidget(button)
                column.addLayout(row)
            view=QTextBrowser();view.setOpenExternalLinks(True);column.addWidget(view);self.technical_tabs[key]=view;book.addTab(page,title)
        present(window,(695,480));self.fill_technical();window.show()
    def select_preference(self,value):self.preference=value;self.refresh()
    def fill_technical(self):
        if not self.current:return
        from fglab_core.theory_explanation import structure,cost_summary
        import html
        rec=self.current
        protocol='\n\n'.join(['\n'.join(rec[k]) for k in ('reasons','notes','required_checks')])
        protocol+='\n\nАльтернативы:\n'+'\n'.join(str(r['settings'])+'\n'+r['goal']+'; '+r['cost']['class'] for r in rec['candidates'])
        protocol+='\n\nСтоимость:\n'+cost_summary(rec['cost'])+'\n\n'+'\n'.join(rec['deferred'])
        self.technical_tabs['protocol'].setPlainText(protocol);self.technical_tabs['structure'].setPlainText(structure(rec['features']))
        text=[]
        for row in rec['evidence']:
            url=row.get('url') or '';text.append(html.escape(row['id']+' · '+row['citation'])+'<br>'+('<a href="'+html.escape(url,quote=True)+'">'+html.escape(url)+'</a>' if url else ''))
        self.technical_tabs['evidence'].setHtml('<br><br>'.join(text))
    def commit(self):
        if not self.current or not self.apply.isEnabled():return
        model=self.owner.model;model.preferences[self.instance or 'geometry']=self.preference
        if self.instance:
            data=model.properties[self.instance];data.update(self.current['settings']);model.custom[self.instance]=not self.current['inherit_optimization'] or not model.optimize
            self.owner.render_property()
        else:
            model.custom_geometry=True;model.geometry.update(self.current['settings']);self.owner.sync_geometry()
        self.owner.invalidate();self.accept()
    def done(self,result):self.worker.cancel();super().done(result)
