"""Explicit hardware diagnostic using the production Qt Core-profile backend."""
import json,time,os
from pathlib import Path
import numpy as np

def run():
    from fglab_qt.runtime import configure
    configure();os.environ['FGLAB_GL_DIAGNOSTICS']='1'
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton
    from fglab_qt.message_boxes import MessageBox
    from fglab_qt.scene_viewport import SceneViewport,empty_document
    from .gl_safety import root as diagnostics_root
    from .gl_scene import unit_sphere
    from .camera import Camera
    app=QApplication.instance() or QApplication([]);root=QWidget();root.setWindowTitle('FGLab · диагностика OpenGL 3.3');root.resize(1100,750);col=QVBoxLayout(root);status=QLabel('Создание трёх независимых Qt OpenGL-контекстов…');col.addWidget(status);body=QHBoxLayout();col.addLayout(body,1);views=[];errors=[];samples=[];output=diagnostics_root()/('probe-'+time.strftime('%Y%m%d-%H%M%S'));output.mkdir(parents=True,exist_ok=True);report={'native_WGL':os.name=='nt','binding':'PySide6 QOpenGLWidget','driver_crash_proven_fixed':False,'output':str(output),'stages':[]};pending=False;step=0;started=0.;deadline=time.monotonic()+30
    for i in range(3):
        view=SceneViewport(preferences=__import__('fglab_core.preferences',fromlist=['load']).load()[0]);body.addWidget(view,2 if i==0 else 1);view.failed.connect(lambda error:errors.append(str(error)));views.append(view);d=empty_document();xyz=np.stack(np.meshgrid(np.arange(8)*1.6,np.arange(6)*1.6,np.arange(3)*1.6),axis=-1).reshape(-1,3) if i==0 else np.array([[0.,0.,0.],[1.3,0,0],[-.5,.8,0]]);d['guest']=(['C']*len(xyz),xyz,np.empty((0,2),int) if i==0 else np.array([[0,1],[0,2]]));view.bind_document(d,True)
    def finish(error=None):
        timer.stop()
        if error:report.update(status='failed',error=str(error))
        else:
            for i,view in enumerate(views):
                view.gl.grabFramebuffer().save(str(output/f'canvas-{i+1}.png'));report['stages'].append(view.gl.scene.diagnostics.info.copy())
            report.update(status='completed',cpu_event_to_frame_ms_median=float(np.median(samples)),cpu_event_to_frame_ms_p95=float(np.percentile(samples,95)),notes='Измеряется доставка кадра Qt, не физическое время DWM. Этот сценарий не доказывает устранение прежнего сбоя драйвера.')
        (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8');MessageBox.information(root,'Диагностика 3D',report['status']+'\n'+str(output));root.close();app.quit()
    def advance():
        nonlocal pending,step,deadline,started
        if errors:return finish('; '.join(errors))
        if time.monotonic()>deadline:return finish('Истекло время ожидания кадра / аппаратный контекст недоступен.')
        if any(v.backend!='gpu' or v.gl is None or v.gl.scene is None for v in views):return
        if not all(v.idle() and v.gl.frame_key is not None for v in views):return
        if pending:samples.append((time.perf_counter()-started)*1000);pending=False
        if step>=90:return finish()
        status.setText(f'Поворот / прозрачность / MSAA / resize · {step+1}/90')
        for i,view in enumerate(views):
            view.camera.rotate(9,-3)
            if step%15==0:
                d=dict(view.document);d['style']=dict(d['style'],numbering=i==2)
                if i==1:
                    tri=unit_sphere(64).reshape(-1,3,3)*2.5;d['mesh']=(tri,np.tile([.2,.5,.8,.45 if step%30==0 else 1.],(len(tri),1)));d['normals']=None
                if i==2:d['selected']=[(step//15)%3]
                view.bind_document(d)
            view.request_frame()
        if step in (20,40,60):root.resize(980 if step==40 else 1180,680 if step==40 else 790)
        started=time.perf_counter();deadline=time.monotonic()+30;pending=True;step+=1
    timer=QTimer(root);timer.setInterval(16);timer.timeout.connect(advance);root.show();timer.start();app.exec()
    for view in views:view.worker.close();view.release_renderer()
    return 0 if report.get('status')=='completed' else 1
