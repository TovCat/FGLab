"""Compatibility entry points for the shared memory budget."""
from . import memory_budget
from .memory_budget import system_available

def current():return memory_budget.current()

def available_bytes():return current().available()
def require_memory(required,operation):return current().require(required,operation)
