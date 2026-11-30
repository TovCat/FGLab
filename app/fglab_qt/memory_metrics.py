"""Optional, Windows-only commit telemetry for the UI test process."""
import os


def commit_headroom():
    if os.name != 'nt':
        return None
    import ctypes as c
    from ctypes import wintypes as w

    class Performance(c.Structure):
        _fields_ = [('size', w.DWORD)] + [(name, c.c_size_t) for name in
                    ('commit_total', 'commit_limit', 'commit_peak', 'physical_total',
                     'physical_available', 'system_cache', 'kernel_total',
                     'kernel_paged', 'kernel_nonpaged', 'page_size')] + [
                    (name, w.DWORD) for name in ('handles', 'processes', 'threads')]

    try:
        info = Performance()
        info.size = c.sizeof(info)
        if c.windll.psapi.GetPerformanceInfo(c.byref(info), info.size):
            return max(0, info.commit_limit-info.commit_total)*info.page_size
    except (AttributeError, OSError):
        pass
    return None
