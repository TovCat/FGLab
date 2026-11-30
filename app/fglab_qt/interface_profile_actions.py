"""Bounded, non-scientific interactions in the existing screenshot tour."""
from collections import Counter

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractItemView, QHeaderView

QUICK = {'structure','geometry','molecule','polymer','photophysics.diagram',
         'crystal.morphology','intermol.dimer','intermol.hirshfeld','intermol.nfhsa',
         'transport','exciton.model','postprocessing.plot','surface.surface'}

def plan(scenes, preset, repeats, cap, capture):
    if capture.profile_passive:
        return scenes[:cap]
    if preset == 'quick':
        selected = [s for s in scenes if s.key=='workspace-'+s.route and s.route in QUICK]
        scenes = selected or scenes[:8]
    repeated = [s for s in scenes if s.key.startswith('workspace-')]
    if preset == 'stress':
        repeated += [s for s in scenes if s.key in ('settings','demo-molecule-uv','nci-dimer-method')]
        if capture.demo:
            from .interface_capture import Scene
            def large_scene():
                # 64 copies of the same real editor model. One-time, bounded,
                # and only in the demo process; original model is restored.
                c=capture
                owner=c.main.geometry
                c._stress_geometry=owner.m.copy(),owner.viewport.camera.snapshot()
                template=owner.m.data()
                template['name']='ДЕМО · 64 копии геометрии'
                atoms,bonds=template['atoms'],template['bonds']
                stride=template['next_id']
                for i in range(1,64):
                    shift=(6*(i%4),6*((i//4)%4),6*(i//16))
                    template['atoms']=template['atoms']+[
                        dict(a,id=a['id']+i*stride,xyz=[v+d for v,d in zip(a['xyz'],shift)]) for a in atoms]
                    template['bonds']=template['bonds']+[
                        dict(b,a=b['a']+i*stride,b=b['b']+i*stride) for b in bonds]
                template['next_id']=stride*64
                from geometry_editor.model import Molecule
                owner.replace(Molecule.from_data(template))
                owner.fit()
                return c.main
            def restore(_):
                owner=capture.main.geometry
                model,camera=capture._stress_geometry
                owner.replace(model)
                owner.viewport.camera.restore(camera)
                owner.viewport.prepare()
            def long_contacts():
                p=capture.main.transport.panel
                original=(float(p.values['cutoff_a'].get()),int(p.values['central'].get())-1,
                          [row['key'] for i,row in enumerate(p.contact_rows) if i in p.contact_enabled])
                capture._stress_contacts=original
                p.generate_contacts(12.,original[1])
                return capture.main
            def restore_contacts(_):
                p=capture.main.transport.panel
                p.generate_contacts(*capture._stress_contacts)
                p.studio.show_central()
            scenes=scenes+[
                Scene('profile-large-geometry','3D · 64 копии геометрии',large_scene,'geometry',cleanup=restore),
                Scene('profile-contact-sphere','Подвижность · сфера 12 Å',long_contacts,'transport',cleanup=restore_contacts),
            ]
    if cap < 3 or repeats < 2 or not repeated:
        return scenes[:cap]
    # Keep distinct primary scenes, plus separated visits to representative
    # routes. A large catalog must not silently consume the whole repeat budget.
    priority = ('structure','geometry','molecule','intermol.dimer',
                'postprocessing.plot','crystal.comparison','surface.position')
    candidates = sorted(repeated, key=lambda s: priority.index(s.route) if s.route in priority else len(priority))
    reserve = min(cap//3 if preset!='full' else 24, len(candidates)*(repeats-1))
    focus = candidates[:max(1, min(len(candidates), reserve//(repeats-1)))]
    warm = (focus * (repeats-1))[:reserve]
    if preset == 'stress':
        # Keep the explicit stress scenes even when the standard catalog is long.
        stress = [s for s in scenes if s.key.startswith('profile-')]
        scenes = stress + [s for s in scenes if s not in stress]
    essential = {s.key for s in focus}
    primary = scenes[:cap-len(warm)]
    for scene in focus:
        if scene not in primary:
            insert = next((i for i in range(len(primary)-1,-1,-1) if primary[i].key not in essential), None)
            if insert is not None:primary[insert]=scene
    return primary + warm

class ProfileActions:
    def __init__(self, capture):
        self.capture = capture
        self.recorder = capture.profiler
        self.visits = Counter()
        self.seen = set()

    def begin(self, scene):
        self.visits[scene.key] += 1
        self.recorder.begin_scene(scene.key, scene.route, self.visits[scene.key])
        self.route_started = False

    def ready(self):
        if self.route_started:
            self.recorder.action_phase('route', 'ready_observed')
            self.recorder.finish_action('route')
            self.route_started = False

    def route_committed(self,route,key):
        if self.route_started and self.capture.current and self.capture.current.route.partition('.')[0]==route:
            self.recorder.action_phase('route','logical_commit')

    def dispatch(self, name, widget, operation, source):
        c = self.capture
        self.recorder.finish_action(name)
        self.recorder.begin_action(name, widget, source)
        owner=widget.parentWidget()
        model=owner.selectionModel() if isinstance(owner,QAbstractItemView) and widget is owner.viewport() else None
        def changed(*unused):
            self.recorder.action_phase(name,'selection_model_changed')
        if model is not None:
            model.selectionChanged.connect(changed)
        c._injecting = True
        try:
            operation()
        finally:
            c._injecting = False
            if model is not None:
                from shiboken6 import isValid
                if isValid(model):model.selectionChanged.disconnect(changed)
        self.recorder.action_phase(name, 'handler_return')

    def interaction(self):
        c, profile = self.capture, self.recorder
        if c.profile_passive:
            return
        if c.target is c.main and c.current.route:
            root = c.root
            widgets = [w for w in root.findChildren(QAbstractItemView)
                       if not isinstance(w,QHeaderView) and w.isVisible() and w.model()
                       and w.model().rowCount() and w.viewport().height()>10]
            if c.current.route=='intermol.dimer':
                profile.skip('table.select','Снимок сохраняет открытый расчёт димера; смена пары заменяет результат.')
            if widgets and c.current.route!='intermol.dimer':
                view = widgets[0]
                current=view.selectedIndexes()
                column=getattr(view,'modelColumn',lambda:0)()
                if current:
                    index=next((i for i in current if not hasattr(view,'isColumnHidden') or not view.isColumnHidden(i.column())),current[0])
                else:
                    if hasattr(view,'isColumnHidden') and view.isColumnHidden(column):column+=1
                    index=view.model().index(0,column)
                position = view.visualRect(index).center()
                if view.viewport().rect().contains(position) :
                    prior_selection=view.selected_keys() if hasattr(view,'selected_keys') else None
                    # Click and repeat are separate timer steps. This covers
                    # normal selection and toggling without activating a dialog.
                    yield lambda: self.dispatch('table.select', view.viewport(), lambda:QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=position), 'QTest.mouseClick')
                    if current:
                        yield lambda: self.dispatch('table.repeat', view.viewport(), lambda:QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=position), 'QTest.mouseClick')
                    # Preserve the selection expected by the screenshot.
                    if prior_selection:
                        yield lambda: view.select_keys(prior_selection)
                    if view.verticalScrollBar().maximum() > 0:
                        bar = view.verticalScrollBar()
                        value = bar.value()
                        yield lambda: self.dispatch('table.scroll', view.viewport(), lambda:bar.setValue(min(bar.maximum(),value+max(1,bar.pageStep()))), 'QScrollBar.setValue')
                        yield lambda: bar.setValue(value)
            page = c.main.pages[c.current.route.partition('.')[0]]
            previews = getattr(page,'previews',lambda:[])()
            views = [p.view for p in previews if p.view.isVisible()]
            if not views and c.current.route == 'geometry':
                views = [c.main.geometry.viewport]
            if not views and c.current.route == 'molecule':
                views = [c.main.molecule.viewport]
            if views:
                view = views[0]
                target = getattr(view,'gl',None)
                if target is None or not target.isVisible():
                    target = view
                center = target.rect().center()
                steps = profile.plan['rotate_steps']
                if min(target.width(),target.height())>100:
                    camera = view.camera.snapshot()
                    button=Qt.MouseButton.RightButton if c.current.route=='geometry' else Qt.MouseButton.LeftButton
                    for i in range(steps):
                        def rotate(i=i):
                            before=view.camera.snapshot()
                            delta = QPoint(18 if i%2==0 else -18,10 if i%2==0 else -10)
                            QTest.mousePress(target,button,pos=center)
                            try:
                                QTest.mouseMove(target,center+delta)
                            finally:
                                QTest.mouseRelease(target,button,pos=center+delta)
                            if before!=view.camera.snapshot():
                                self.recorder.action_phase('viewport.drag','camera_changed')
                        yield lambda rotate=rotate: self.dispatch('viewport.drag',target,rotate,'QTest.mousePress/move/release')
                    def restore():
                        view.camera.restore(camera)
                        view.prepare()
                    yield restore
            if c.current.route=='geometry' and c.demo and 'geometry.compute' not in self.seen:
                self.seen.add('geometry.compute')
                yield from self.local_geometry()
            if c.current.key not in self.seen and c.current.route == 'structure':
                self.seen.add(c.current.key)
                yield self.project_io
                old_theme=c.main.preferences.get('gui_theme','graphite')
                alternate='nord' if old_theme!='nord' else 'graphite'
                yield lambda: self.dispatch('theme.apply',c.main,lambda:self.theme(alternate),'Qt theme apply')
                yield lambda: self.theme(old_theme)
                if profile.preset == 'stress':
                    old = c.main.size()
                    def resize():
                        c.main.showNormal()
                        c.main.resize(max(960,old.width()-100),max(640,old.height()-80))
                    yield lambda: self.dispatch('window.resize',c.main,resize,'QWidget.showNormal/resize')
                    yield c.main.showMaximized

    def local_geometry(self):
        from .geometry_job import GeometryJob
        from time import monotonic
        job=GeometryJob(self.capture);self.geometry_probe=job
        def failed(error):self.recorder.skip('rdkit.workload',str(error),status='error')
        job.failed.connect(failed)
        replies=[]
        job.ready.connect(replies.append)
        deadline=monotonic()+22
        yield lambda:job.start('smiles',{},dict(smiles='c1ccc(-c2ccccc2)cc1',name='Benchmark · biphenyl'))
        while not job.idle() and monotonic()<deadline:yield lambda:None
        if replies:
            data=replies.pop()['data']
            yield lambda:job.start('optimize',data,dict(steps=400))
            while not job.idle() and monotonic()<deadline:yield lambda:None
            if replies:
                info=replies[-1].get('info',{})
                self.recorder.sample('scientific_workload','rdkit.biphenyl',source='isolated geometry worker',status='ok',details={k:info[k] for k in ('method','converged') if k in info})
        if not job.idle():
            self.recorder.skip('rdkit.workload','Истекло время проверки RDKit.',status='error')
        job.close()
    def theme(self,key):
        from fglab_core.gui_themes import THEMES
        if key not in THEMES:
            return
        self.capture.main.preferences['gui_theme']=key
        self.capture.main.apply_theme(self.capture.main.preferences)

    def project_io(self):
        from .projects import load_project
        from .ui_metrics import span
        c = self.capture
        store = c.main.molecule.store
        doc = c.main.project_snapshot()
        session = c.main.project_session
        context = self.recorder.context
        def run():
            with span('project_worker','project.private_roundtrip'):
                store.write(doc)
                return load_project(store.root)['store'].identity
        session.save(store,doc)
        session.save(store,doc,explicit=True)
        session.submit('profile-copy', run)
        self.recorder.sample('scenario','project.private_roundtrip',source='ProjectSession',context=context,status='submitted')

    def finalize(self):
        if hasattr(self,'geometry_probe'):self.geometry_probe.close()
        self.recorder.skip('physical_present', 'Внешний источник ETW/PresentMon не подключён.', status='not_applicable')
        self.recorder.skip('DPI', 'DPI фиксирован на время одного профиля. Для сравнения нужен отдельный запуск.')
        self.recorder.skip('quantum_jobs', 'ORCA/OCC и серверные задания заблокированы.')
