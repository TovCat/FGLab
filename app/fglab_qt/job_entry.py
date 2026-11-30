"""Private process host for the unchanged scientific CLI, without Qt/Tk."""
import os
import runpy
import sys
from pathlib import Path

if __name__ == '__main__':
    # Isolate all ORCA descendants so cancellation also reaches native workers.
    if os.name != 'nt':
        os.setsid()
    main = Path(__file__).resolve().parents[1] / 'main.py'
    sys.path.insert(0, str(main.parent))
    sys.argv = [str(main), *sys.argv[1:]]
    runpy.run_path(str(main), run_name='__main__')
