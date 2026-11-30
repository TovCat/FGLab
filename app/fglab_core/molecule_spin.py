"""Minimal-spin starting suggestion from the real electron count, including charge."""
from .models import integer_value,InputError

def electron_count(elements,charge):
    import gemmi
    n=sum(gemmi.Element(e).atomic_number for e in elements)-integer_value(charge,'Заряд')
    if n<1:raise InputError('Для молекулы требуется хотя бы один электрон.')
    return n

def suggested_multiplicity(elements,charge=0):return 1+electron_count(elements,charge)%2

def compatible(n,multiplicity):
    try:m=integer_value(multiplicity,'Мультиплетность')
    except (ValueError,TypeError):return False
    return 1<=m<=n+1 and (n-m+1)%2==0
