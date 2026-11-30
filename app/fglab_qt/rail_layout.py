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
    columns = 3
    margin, header, gap, row_gap = 10, 18, 13, 4
    normal_min = 2 * margin + len(counts) * (header + 36) + (len(counts) - 1) * gap
    if height < normal_min:
        columns = max(3, max(counts))
        margin, header, gap, row_gap = 5, 14, 4, 2

    def group_height(count):
        rows = ceil(count / columns)
        return header + rows * 36 + max(0, rows - 1) * row_gap

    while 2 * margin + sum(map(group_height, counts)) + (len(counts) - 1) * gap > height:
        columns += 1

    width = 47 * columns + 12
    top = margin
    groups = []
    for index, count in enumerate(counts):
        end = top + group_height(count)
        groups.append(dict(
            heading=(11, top + (2 if header == 18 else 0), width - 22, 12),
            buttons=[(8 + i % columns * 47, top + header + i // columns * (36 + row_gap), 43, 36)
                     for i in range(count)],
            divider=(8, end + gap // 2, width - 16, 1) if index + 1 < len(counts) else None))
        top = end + gap
    return groups, width, columns
