"""Toolkit-independent view identity and latest-request-wins ownership."""
from dataclasses import dataclass
from enum import Enum, auto


@dataclass(frozen=True)
class ViewKey:
    project: str
    route: str
    model_revision: int
    result_revision: str
    viewport_px: tuple[int, int]
    dpi: float
    theme_revision: int
    backend: str
    settings_revision: int
    source_id: str = ''
    geometry_variant_id: str = ''


class Phase(Enum):
    CREATED = auto()
    BOUND = auto()
    PREPARED = auto()
    RENDER_READY = auto()
    ACTIVE = auto()
    SUSPENDED = auto()
    FAILED = auto()


class Readiness:
    """Independent acknowledgements must all identify the same actual view."""
    def __init__(self):
        self.key = None
        self.layout_key = None
        self.frame_key = None
        self.phase = Phase.CREATED

    def bind(self, key):
        if key != self.key:
            self.key = key
            self.layout_key = self.frame_key = None
            self.phase = Phase.BOUND

    def layout(self, key, size_px):
        if key != self.key or tuple(size_px) != key.viewport_px or min(size_px) <= 0:
            return False
        self.layout_key = key
        self.phase = Phase.PREPARED
        return True

    def frame(self, key):
        if key != self.key or self.layout_key != key:
            return False
        self.frame_key = key
        self.phase = Phase.RENDER_READY
        return True

    def ready(self, key):
        return (self.phase != Phase.FAILED and key is not None
                and self.key == self.layout_key == self.frame_key == key)

    def fail(self):
        self.frame_key = None
        self.phase = Phase.FAILED


class RequestClock:
    def __init__(self):
        self.epoch = 0
        self.serial = 0
        self.closed = False

    def request(self):
        self.serial += 1
        return self.epoch, self.serial

    def switch_project(self):
        self.epoch += 1
        self.serial += 1

    def accepts(self, token):
        return not self.closed and token == (self.epoch, self.serial)
