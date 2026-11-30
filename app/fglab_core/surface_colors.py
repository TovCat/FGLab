"""Shared phase colours; field data and ESP colour maps are independent."""
DEFAULT_COLORS={'positive':'#c84149','negative':'#356cd0'}
COLORS=dict(DEFAULT_COLORS)
def set_colors(values):COLORS.update(values)
