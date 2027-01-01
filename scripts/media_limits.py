"""Single decoder per interpreter. Attach limits before giving it any input."""
import os
import subprocess
import threading
import time

SLOT = threading.BoundedSemaphore(1)
MEMORY = 768 * 1024**2


def linux_limits():
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    resource.setrlimit(resource.RLIMIT_CPU, (10, 12))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def windows_job(proc):
    import ctypes as c
    from ctypes import wintypes as w

    class Basic(c.Structure):
        _fields_ = [('processTime', c.c_longlong), ('jobTime', c.c_longlong),
                    ('flags', w.DWORD), ('min', c.c_size_t), ('max', c.c_size_t),
                    ('active', w.DWORD), ('affinity', c.c_size_t),
                    ('priority', w.DWORD), ('scheduling', w.DWORD)]

    class Extended(c.Structure):
        _fields_ = [('basic', Basic), ('io', c.c_ulonglong * 6),
                    ('processMemory', c.c_size_t), ('jobMemory', c.c_size_t),
                    ('peak', c.c_size_t * 2)]

    k = c.WinDLL('kernel32', use_last_error=True)
    k.CreateJobObjectW.restype = w.HANDLE
    handle = k.CreateJobObjectW(None, None)
    if not handle:
        raise c.WinError(c.get_last_error())
    job = w.HANDLE(handle)
    limit = Extended()
    limit.basic.flags = 0x2000 | 0x100 | 8 | 2
    limit.basic.active = 1
    limit.basic.processTime = 120000000
    limit.processMemory = MEMORY
    if not (k.SetInformationJobObject(job, 9, c.byref(limit), c.sizeof(limit))
            and k.AssignProcessToJobObject(job, w.HANDLE(proc._handle))):
        code = c.get_last_error()
        k.CloseHandle(job)
        raise c.WinError(code)
    return lambda: k.CloseHandle(job)


def bounded(args, data, deadline, env):
    with SLOT:
        remaining = min(15, deadline - time.monotonic())
        if remaining <= 0:
            raise TimeoutError()
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=env,
                              preexec_fn=None if os.name=='nt' else linux_limits) as proc:
            close = None
            try:
                if os.name == 'nt':
                    close = windows_job(proc)
                out, _ = proc.communicate(data, timeout=remaining)
                return subprocess.CompletedProcess(args, proc.returncode, out)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                if close:
                    close()
