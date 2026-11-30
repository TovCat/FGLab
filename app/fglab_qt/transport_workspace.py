"""Native charge-transport workspace, independent of legacy form sources."""
from .workspace_base import ScientificWorkspace
from .transport_panel import TransportPanel
class TransportWorkspace(ScientificWorkspace):
    panel_type=TransportPanel;kind='transport';title='Транспорт зарядов'
