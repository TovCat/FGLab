"""Own temporary projects with OS leases; never remove another running session."""
from pathlib import Path
import os, tempfile, shutil
OWNED = {}

class Lease:

    def __init__(self, root):
        folder = Path(tempfile.gettempdir()) / 'fglab-project-leases'
        folder.mkdir(exist_ok=True)
        self.stream = (folder / (Path(root).name + '.lock')).open('a+b')
        self.stream.seek(0)
        self.stream.write(b'0')
        self.stream.flush()
        self.stream.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.stream.close()
            raise

    def close(self):
        self.stream.close()

def eligible(root):
    root = Path(root)
    return not root.is_symlink() and root.name.startswith('fglab-project-') and (root.parent.resolve() == Path(tempfile.gettempdir()).resolve()) and root.is_dir()

def claim(root):
    root = Path(root).resolve()
    if root in OWNED:
        return
    if not eligible(root):
        raise ValueError('Папка не является временным проектом FGLab.')
    OWNED[root] = Lease(root)

def discover():
    result = []
    for root in Path(tempfile.gettempdir()).glob('fglab-project-*'):
        if not eligible(root) or root.resolve() in OWNED:
            continue
        if root.name == 'fglab-project-leases':
            continue
        try:
            lease = Lease(root)
        except OSError:
            continue
        lease.close()
        result.append(root)
    return sorted(result, key=lambda p: p.stat().st_mtime, reverse=True)

def release(root):
    lease = OWNED.pop(Path(root).resolve(), None)
    if lease is not None:
        lease.close()

def discard(root):
    root = Path(root).resolve()
    if not eligible(root):
        raise ValueError('Недопустимый временный проект.')
    lease = OWNED.get(root) or Lease(root)
    try:
        shutil.rmtree(root)
    finally:
        lease.close()
        OWNED.pop(root, None)

def cleanup():
    errors = []
    for root in list(OWNED):
        try:
            if root.exists():
                discard(root)
            else:
                OWNED.pop(root).close()
        except OSError as error:
            errors.append(str(error))
    return errors
