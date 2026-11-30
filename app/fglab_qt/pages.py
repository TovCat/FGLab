"""Persistent page registry; switching never constructs widgets or reads files."""
from PySide6.QtCore import QObject, Signal
from .state import Phase
from .ui_metrics import span


class Navigation(QObject):
    preparationRequested = Signal(str, object, object)
    committed = Signal(str, object)

    def __init__(self, stack, *, stage_occluded=False):
        super().__init__(stack)
        self.stack = stack
        self.stage_occluded = stage_occluded
        self.pages = {}
        self.aliases = {}
        self.pending = None
        self.serial = 0
        self.active = None

    def register(self, route, page, readiness, aliases=()):
        names = (route, *aliases)
        if len(set(names)) != len(names) or any(n in self.pages or n in self.aliases for n in names):
            raise ValueError('Duplicate Qt route or alias: ' + route)
        self.stack.addWidget(page)
        self.pages[route] = (page, readiness)
        if self.stage_occluded and self.stack.currentWidget() is not page:page.hide()
        self.aliases.update({name: route for name in aliases})

    def stage_initial(self, route):
        """Choose the only page to map when the top-level window first appears."""
        page = self.pages[route][0]
        self.stack.setCurrentWidget(page)
        for other, _ in self.pages.values():
            if other is not page:other.hide()
        page.show()

    def request(self, route, key):
        route = self.aliases.get(route, route)
        page, state = self.pages[route]
        if route != key.route:
            raise ValueError('Route and ViewKey disagree.')
        self.serial += 1
        if self.stage_occluded:
            self.hide_pending(except_page=page)
            visible=self.stack.currentWidget()
            if self.stack.isVisible() and visible is not page:
                with span('qt_route_prepare','Navigation.stage_under_current'):
                    page.setGeometry(self.stack.contentsRect())
                    page.stackUnder(visible)
                    page.show()
        self.pending = (self.serial, route, key)
        if state.ready(key):
            self.complete(*self.pending)
        else:
            self.preparationRequested.emit(route, key, self.serial)
        return self.serial

    def complete(self, serial, route, key):
        if self.pending != (serial, route, key):
            return False
        page, state = self.pages[route]
        if not state.ready(key):
            return False
        if self.active is not None and self.active != route:
            self.pages[self.active][1].phase = Phase.SUSPENDED
        with span('qt_route_prepare','Navigation.publish'):
            self.stack.setCurrentWidget(page)
            if self.stage_occluded:
                for other, _ in self.pages.values():
                    if other is not page:other.hide()
        state.phase = Phase.ACTIVE
        self.active = route
        self.pending = None
        # This reports a stack commit, NOT physical Windows presentation.
        self.committed.emit(route, key)
        return True

    def hide_pending(self, except_page=None):
        if self.pending is None:return
        page=self.pages[self.pending[1]][0]
        if page is not except_page and page is not self.stack.currentWidget():page.hide()

    def cancel_pending(self):
        if self.stage_occluded:self.hide_pending()
        self.serial += 1
        self.pending = None

    def invalidate_project(self):
        self.cancel_pending()
        for _, state in self.pages.values():
            state.key = state.layout_key = state.frame_key = None
            state.phase = Phase.CREATED
