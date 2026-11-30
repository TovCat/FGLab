"""Disposable, bounded advisor process; independent of ORCA/server queue."""
from pathlib import Path
import sys,json
sys.path.insert(0,str(Path(__file__).resolve().parent))
if __name__=='__main__':
    from fglab_core.theory_features import analyze
    try:print(json.dumps(analyze(json.load(sys.stdin)),ensure_ascii=False,allow_nan=False))
    except Exception as error:print(json.dumps({'error':type(error).__name__+': '+str(error)}));sys.exit(1)
