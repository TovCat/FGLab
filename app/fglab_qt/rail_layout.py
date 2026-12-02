"""Fit a single stack of tool groups by growing their button grids sideways."""
from math import ceil


def minimum_height(group_count):
    # One row of full-size buttons per group, with readable labels and dividers.
    return 10 + 50 * group_count + 4 * max(0, group_count - 1)


def tool_groups(counts, height):
    """Return group geometry, panel width and number of button columns."""
    if not counts:
        return [], 153, 3
    height = max(minimum_height(len(counts)), int(height))
    margin, header, gap, row_gap = 10, 18, 13, 4
    def fit(cols):
        return 2*margin+sum(group_height(n,cols) for n in counts)+(len(counts)-1)*gap
    def group_height(count, cols):
        rows = ceil(count / cols)
        return header + rows*36 + max(0,rows-1)*row_gap
    limit=max(counts)
    # First try the normal spacing for each width; switch to compact spacing
    # only if even the widest normal one-row layout cannot fit.
    if fit(limit)>height:margin,header,gap,row_gap=5,14,4,2
    columns=next(c for c in range(1,limit+1) if fit(c)<=height)

    width = max(105,47*columns+12)
    top = margin
    groups = []
    for index, count in enumerate(counts):
        end = top + group_height(count,columns)
        groups.append(dict(
            heading=(11, top + (2 if header == 18 else 0), width - 22, 12),
            buttons=[(8 + i % columns * 47, top + header + i // columns * (36 + row_gap), 43, 36)
                     for i in range(count)],
            divider=(8, end + gap // 2, width - 16, 1) if index + 1 < len(counts) else None))
        top = end + gap
    return groups, width, columns
