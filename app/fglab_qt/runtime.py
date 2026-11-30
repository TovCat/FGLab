"""Configure the one supported Qt binding before importing plotting backends."""
import os
import sys


def configure():
    if any(k.startswith(('PyQt5', 'PyQt6', 'PySide2')) for k in sys.modules):
        raise RuntimeError('FGLab Qt requires a clean PySide6 process.')
    if 'tkinter' in sys.modules:
        raise RuntimeError('Start Qt in a separate process from the legacy Tk client.')
    os.environ['QT_API'] = 'pyside6'
    from qt_runtime import configure_process
    configure_process()
    from PySide6.QtGui import QSurfaceFormat
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
    fmt.setDepthBufferSize(24)
    # The scientific engine owns its multisample targets. Qt's destination
    # remains single-sampled, so its final blit is valid at every AA setting.
    fmt.setSamples(0)
    QSurfaceFormat.setDefaultFormat(fmt)
