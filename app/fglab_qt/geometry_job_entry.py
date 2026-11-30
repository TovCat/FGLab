"""Private, GUI-free host for the original RDKit geometry worker."""
import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from geometry_editor.chemistry import worker
from fglab_core.project_store import atomic_json
class Reply:
    def __init__(self,path):self.path=path
    def put(self,value):atomic_json(self.path,value)
if __name__=='__main__':
    request=json.loads(Path(sys.argv[1]).read_text(encoding='utf8'))
    worker(Reply(sys.argv[2]),request['operation'],request['geometry'],request['options'])
