"""Minimal ctypes wrapper for Windows Job Objects."""
import ctypes
from ctypes import wintypes as w

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")

CREATE_SUSPENDED = 0x4
BELOW_NORMAL = 0x4000
LIMIT_PRIORITY, LIMIT_JOB_MEMORY, KILL_ON_CLOSE = 0x20, 0x200, 0x2000


class Basic(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", w.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", w.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD)]


class Extended(ctypes.Structure):
    _fields_ = [("Basic", Basic), ("IoCounters", ctypes.c_uint64 * 6),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


class CpuRate(ctypes.Structure):
    _fields_ = [("ControlFlags", w.DWORD), ("CpuRate", w.DWORD)]


k32.CreateJobObjectW.restype = w.HANDLE
k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
k32.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
k32.OpenProcess.restype = w.HANDLE
k32.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
k32.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
k32.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
k32.CloseHandle.argtypes = [w.HANDLE]
ntdll.NtResumeProcess.argtypes = [w.HANDLE]


def _check(ok):
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    return ok


def create(mem_mb: int, cpu_percent: int):
    job = _check(k32.CreateJobObjectW(None, None))
    info = Extended()
    info.Basic.LimitFlags = KILL_ON_CLOSE | LIMIT_PRIORITY
    info.Basic.PriorityClass = BELOW_NORMAL
    if mem_mb > 0:  # caps committed memory of the whole job; allocations beyond it fail
        info.Basic.LimitFlags |= LIMIT_JOB_MEMORY
        info.JobMemoryLimit = mem_mb << 20
    try:
        _check(k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)))
        if 0 < cpu_percent < 100:
            rate = CpuRate(0x1 | 0x4, cpu_percent * 100)  # ENABLE | HARD_CAP
            _check(k32.SetInformationJobObject(job, 15, ctypes.byref(rate), ctypes.sizeof(rate)))
    except OSError:
        close(job)
        raise
    return job


def assign_and_resume(job, pid: int):
    handle = _check(k32.OpenProcess(0x0001 | 0x0100 | 0x0800, False, pid))
    try:
        _check(k32.AssignProcessToJobObject(job, handle))
        if ntdll.NtResumeProcess(handle) != 0:
            raise OSError("NtResumeProcess failed")
    finally:
        k32.CloseHandle(handle)


def terminate(job):
    k32.TerminateJobObject(job, 1)


def close(job):
    k32.CloseHandle(job)
