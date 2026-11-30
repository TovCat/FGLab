"""Bidirectional selection using the viewport's existing atom picker."""
import numpy as np
from PySide6.QtCore import QSignalBlocker
from fglab_core.population_matrix import LABELS

def select_cp(self,keys):
    for table in (self.cp_table,self.topology_table):
        if table.selected_keys()!=tuple(keys):
            with QSignalBlocker(table):table.select_keys(keys)
    self.draw_topology()

def pick_result(self,x,y):
    if self._sampling_preview or not self.summary:return False
    mode=self.summary.get('mode')
    if mode in LABELS:
        hit=self.preview.atom_at(x,y)
        keys=self.population_table.selected_keys()
        if hit is None or keys and hit in self.atomic_ids[int(keys[0])]:
            self.population_table.select_keys(());self.preview.set_selection([]);return True
        if hit is not None:
            options=[i for i,atoms in enumerate(self.atomic_ids) if hit in atoms]
            # A multi-atom index (bond / ring) cannot be identified by this atom picker alone.
            idx=next((i for i in options if len(self.atomic_ids[i])==1),None)
            if idx is not None:
                if idx//100!=self.population_page:
                    self.population_page=idx//100;self.populate_atomic_table(reset=False)
                self.population_table.select_keys(str(idx));self.preview.set_selection([hit]);return True
        return False
    if mode=='topology' and self.cp_table.selected_keys() and self.preview.atom_at(x,y) is None:
        self.select_cp(());return True
    return False
