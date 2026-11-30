"""Shared, editable ORCA 6 choices; no native imports at GUI startup."""
from .molecule_catalog import METHODS as FUNCTIONALS,BASES
def method_name(value):return str(value).strip().lower()
def basis_name(value):
    value=str(value).strip().lower()
    return 'def2-'+value[4:] if value.startswith('def2') and not value.startswith('def2-') else value
