"""Bound only hidden render scratch. Complete frames and scenes stay resident."""
from weakref import WeakKeyDictionary

HIDDEN_LIMIT = 128 * 1024**2


class HiddenTargets:
    def __init__(self):
        self.views = WeakKeyDictionary()

    def show(self, view):
        self.views.pop(view, None)

    def hide(self, view):
        self.show(view)
        self.views[view] = None

    def trim(self, limit=HIDDEN_LIMIT):
        # Entries are ordered from oldest hide to newest. The caller is the
        # GUI thread; do not switch contexts from a live render callback.
        entries = [(view, view.hidden_target_bytes()) for view in self.views]
        remaining = sum(size for _, size in entries)
        freed = 0
        for view, size in entries:
            if remaining <= limit:
                break
            if size and view.release_hidden_targets():
                remaining -= size
                freed += size
                self.show(view)
        return freed
