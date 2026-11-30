"""Validate the capability and physical identity of persisted quantum properties."""
from pathlib import Path
import hashlib,json,math,zipfile
import numpy as np
import gemmi

def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()

def artifacts(folder,names):return {name:digest(Path(folder)/name) for name in names}

