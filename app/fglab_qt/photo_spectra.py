"""Live, geometry-bound native result browser for photophysics."""
import copy,json
from pathlib import Path
from PySide6.QtCore import QUrl,QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QComboBox,QPushButton,QLabel,QStackedWidget,QTextBrowser
from .workers import LatestWorker
from fglab_core.photophysics_model import signature

class SpectraPage(QWidget):
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.context=None;self.manual=False;self.selected=None;self.token=None;self.panel=None;self.retired=[];self.pending=None;self._sync=False
        root=QVBoxLayout(self);root.setContentsMargins(5,5,5,5);row=QHBoxLayout();self.choice=QComboBox();self.choice.setMinimumWidth(0);row.addWidget(self.choice,1);self.choice.activated.connect(self.choose);self.files=QPushButton('Native файлы');self.files.clicked.connect(self.native_files);row.addWidget(self.files);root.addLayout(row);self.host=QStackedWidget();root.addWidget(self.host,1);self.empty=QLabel('В текущей модели ещё нет рассчитанных спектров / native результатов.');self.empty.setWordWrap(True);self.host.addWidget(self.empty);self.message=QLabel();self.message.setWordWrap(True);root.addWidget(self.message)
        self.worker=LatestWorker(self);self.worker.ready.connect(self.loaded);self.worker.failed.connect(self.failed)
    def refresh(self):
        context=(self.owner.current,self.owner.model_id());study=self.owner.study
        if context!=self.context:self.context=context;self.manual=False;self.selected=None;self.token=None;self.pending=None;self.worker.cancel();self.clear_panel()
        nodes=sorted([n for n in (study or {}).get('nodes',{}).values() if n.get('outputs',{}).get('analysis_folder') and n.get('status')=='completed' and n['model']==context[1]],key=lambda n:n.get('finished') or 0);ids=[n['id'] for n in nodes];self._sync=True;self.choice.clear()
        for node in nodes:self.choice.addItem(node['title']+' · '+node['id'][:8],copy.deepcopy(node))
        if ids:self.choice.setCurrentIndex(ids.index(self.selected) if self.manual and self.selected in ids else len(ids)-1)
        self._sync=False;self.files.setEnabled(bool(ids))
        if ids:self.show_current()
        else:self.worker.cancel();self.pending=None;self.token=None;self.clear_panel();self.host.setCurrentWidget(self.empty)
    def choose(self,index):
        self.manual=True
        node=self.choice.itemData(index)
        if node:self.selected=node['id']
        self.show_current()
    def show_current(self):
        node=self.choice.currentData()
        if node is None:return
        token=signature([self.context,node['id'],node.get('finished'),node['outputs']['analysis_folder']])
        if token==self.token or token==self.pending:return
        state=self.view_state() if self.panel and self.selected==node['id'] else None;folder=Path(node['outputs']['analysis_folder']);context=self.context;self.pending=token;self.message.setText('Чтение результата…')
        def read(cancel):
            from fglab_core.result_discovery import discover
            summary=discover(folder)
            if 'ir' not in summary and (folder/'ir.json').is_file():summary['ir']=json.loads((folder/'ir.json').read_text(encoding='utf8'))
            return context,token,node['id'],folder,summary,state
        self.worker.submit(read)
    def loaded(self,packet):
        context,token,key,folder,summary,state=packet
        if context!=self.context or token!=self.pending:return
        try:panel=self.build_panel(folder,summary,token)
        except Exception as error:self.failed(error);return
        self.clear_panel();self.message.clear();self.token=token;self.pending=None;self.selected=key;self.panel=panel;self.host.addWidget(panel);self.host.setCurrentWidget(panel)
        if state and hasattr(panel,'restore_view_state'):panel.restore_view_state(state)
    def failed(self,error):self.pending=None;self.message.setText(str(error))
    def build_panel(self,folder,summary,token):
        if summary.get('vibronic'):
            from .vibronic_spectrum import VibronicPanel
            panel=VibronicPanel(self.owner,folder,summary)
        elif summary.get('excited_optimization'):
            from .photo_results import ExcitedOptimizationPanel
            panel=ExcitedOptimizationPanel(self.owner,folder,summary)
        elif summary.get('ir'):
            from .spectrum import SpectrumPanel
            panel=QWidget();column=QVBoxLayout(panel);button=QPushButton('Моды · 3D');button.clicked.connect(lambda:self.open_vibrations(folder));column.addWidget(button);spectrum=SpectrumPanel();column.addWidget(spectrum,1);spectrum.bind(summary['ir'],None,(str(folder),token));spectrum.show_sticks.setChecked(True);panel.spectrum=spectrum;panel.idle=spectrum.idle;panel.shutdown=spectrum.shutdown;panel.view_state=lambda:self.spectrum_state(spectrum);panel.restore_view_state=lambda data:self.restore_spectrum(spectrum,data)
        elif summary.get('excited_states'):
            from .uv_spectrum import UVSpectrumPanel
            panel=UVSpectrumPanel();panel.bind(summary['excited_states'],identity=(str(folder),token));panel.view_state=lambda:self.spectrum_state(panel);panel.restore_view_state=lambda data:self.restore_spectrum(panel,data)
        elif summary.get('soc'):
            from .photo_results import SOCPanel
            panel=SOCPanel(self.owner,summary)
        else:
            from fglab_core.molecule_summary import format_summary
            panel=QTextBrowser();panel.setPlainText(format_summary(summary));panel.idle=lambda:True;panel.shutdown=lambda:None
        control=getattr(panel,'spectrum',panel)
        if hasattr(control,'bounds'):self.wrap_spectrum_controls(control)
        return panel
    @staticmethod
    def wrap_spectrum_controls(panel):
        from PySide6.QtWidgets import QScrollArea,QSizePolicy
        from .wrap_layout import WrapLayout
        toolbar=panel.layout().itemAt(0).widget()
        if not isinstance(toolbar,QScrollArea):return
        old=toolbar.takeWidget();rows=old.layout();host=QWidget();flow=WrapLayout(host,gap=6)
        while rows.count():
            row=rows.takeAt(0).layout()
            if row is None:continue
            widgets=[]
            while row.count():
                item=row.takeAt(0);widget=item.widget()
                if widget is not None:widgets.append(widget)
            if widgets and isinstance(widgets[0],QLabel) and widgets[0].text()=='X от':
                for i in range(0,8,4):
                    group=QWidget();line=QHBoxLayout(group);line.setContentsMargins(0,0,0,0);line.setSpacing(3)
                    for widget in widgets[i:i+4]:line.addWidget(widget)
                    flow.addWidget(group)
                widgets=widgets[8:]
            for widget in widgets:flow.addWidget(widget)
        toolbar.hide();panel.layout().replaceWidget(toolbar,host);old.deleteLater();toolbar.deleteLater()
        sizing=QSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Minimum);sizing.setHeightForWidth(True);host.setSizePolicy(sizing)
    @staticmethod
    def spectrum_state(panel):return panel.values()
    @staticmethod
    def restore_spectrum(panel,state):
        panel._sync=True;panel.fwhm.setText(state['width']);panel.unit.setCurrentText(state['unit']);panel.show_sticks.setChecked(state['sticks']);panel.invert_x.setChecked(state['invert_x']);panel.invert_y.setChecked(state['invert_y'])
        if hasattr(panel,'normalized'):panel.normalized.setChecked(state.get('normalized',False))
        for key,field in panel.bounds.items():field.setText(state[key])
        panel._sync=False;panel.schedule()
    def view_state(self):return self.panel.view_state() if self.panel and hasattr(self.panel,'view_state') else None
    def clear_panel(self):
        if self.panel is not None:self.panel.shutdown();self.host.removeWidget(self.panel);self.panel.hide();self.retired.append(self.panel);self.panel=None
        self.collect_retired()
    def collect_retired(self):
        pending=[]
        for panel in self.retired:
            if panel.idle():panel.deleteLater()
            else:pending.append(panel)
        self.retired=pending
        if pending:QTimer.singleShot(40,self.collect_retired)
    def open_vibrations(self,folder):
        from .vibrations_view import VibrationsDialog
        window=VibrationsDialog(self.owner,folder);self.owner.dialogs.append(window);window.show()
    def native_files(self):
        node=self.choice.currentData()
        if node:QDesktopServices.openUrl(QUrl.fromLocalFile(str(node['folder'])))
    def cancel(self):self.worker.cancel();self.pending=None
    def idle(self):return self.worker.idle() and (self.panel is None or self.panel.idle()) and all(panel.idle() for panel in self.retired)
    def shutdown(self):self.worker.close();self.pending=None;self.clear_panel()
