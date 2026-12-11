"""python -m daobase: which dao this Python uses, and what may hide the pip install.

Prints the files that `import dao` and `import daoShm` give, the libdao that is
really loaded, the daoGpuShmd that libdao would start (GPU SHMs), and the
daoShmNetd of the network SHMs, and whether one runs. Warns when
the pip install is shadowed: by PYTHONPATH (a waf install, $DAOROOT/python), by a
dao.py in the current directory, or by an empty entry of PYTHONPATH or
LD_LIBRARY_PATH, which means "the current directory". (A folder named dao with no
__init__.py is imported as a namespace package only when no dao.py is found.)

A terminal uses either a waf install (env.sh: DAOROOT, PYTHONPATH, LD_LIBRARY_PATH)
or a pip environment, never both. Exit status: 0 when nothing is wrong, 1 otherwise.
"""
import importlib.util
import os
import shutil
import sys
import sysconfig

import daobase

_warnings = 0


def info(label, value):
    print(f'  {label:<18} {value}')


def warn(text):
    global _warnings
    _warnings += 1
    print(f'  WARNING: {text}')


def entries(var):
    """the entries of a PATH-like variable, '' for an empty one; [] when unset"""
    value = os.environ.get(var)
    return value.split(os.pathsep) if value is not None else []


def where(directory):
    """why Python looks into directory: an explanation for the warnings"""
    directory = os.path.realpath(directory)
    if directory == os.path.realpath(os.getcwd()):
        return 'the current directory'
    for entry in entries('PYTHONPATH'):
        if entry and os.path.realpath(entry) == directory:
            return f'PYTHONPATH ({entry})'
    return directory


def check_module(name, pip_dir):
    """where `import name` goes, without running the module"""
    try:
        spec = importlib.util.find_spec(name)
    except Exception as e:                  # a broken package on the path
        warn(f'import {name} fails: {e}')
        return None
    if spec is None:
        warn(f'import {name}: not found')
        return None
    if spec.origin in (None, 'namespace'):  # a folder with no __init__.py
        folders = list(dict.fromkeys(spec.submodule_search_locations or []))
        info(name, f'namespace package {folders}')
        warn(f'import {name} gives the folder {folders[0] if folders else "?"}, not the module: '
             f'run Python from another directory, or rename that folder')
        return None
    info(name, spec.origin)
    directory = os.path.dirname(spec.origin)
    if os.path.realpath(directory) != os.path.realpath(pip_dir):
        warn(f'{name} comes from {where(directory)}, not from the pip install ({pip_dir})')
    return spec.origin


def loaded_libdao():
    """the libdao file that importing daoShm really loads, or an error text"""
    try:
        import daoShm
    except Exception as e:
        return None, f'import daoShm fails: {type(e).__name__}: {e}'
    try:                                    # Linux: the real file, whatever the loader picked
        with open('/proc/self/maps') as f:
            for line in f:
                path = line.split(None, 5)[-1].strip()
                if os.path.basename(path).startswith('libdao.'):
                    return os.path.realpath(path), None
    except OSError:
        pass
    return daoShm.daoLib._name, None        # elsewhere: the name it was loaded with


def gpu_daemons():
    """(pid, executable, socket) of the running daoGpuShmd of this user (Linux)"""
    found = []
    try:
        pids = [p for p in os.listdir('/proc') if p.isdigit()]
    except OSError:
        return found
    default = f'/tmp/daoGpuShmd-{os.getuid()}.sock'
    for pid in pids:
        try:
            with open(f'/proc/{pid}/comm') as f:
                if f.read().strip() != 'daoGpuShmd':
                    continue
            if os.stat(f'/proc/{pid}').st_uid != os.getuid():
                continue
            exe = os.readlink(f'/proc/{pid}/exe')
            with open(f'/proc/{pid}/environ', 'rb') as f:
                env = dict(v.split(b'=', 1) for v in f.read().split(b'\0') if b'=' in v)
            sock = env.get(b'DAO_GPU_SOCKET', b'').decode() or default
        except OSError:                     # exited meanwhile
            continue
        found.append((int(pid), exe, sock))
    return sorted(found)


def main():
    pkg_dir = os.path.dirname(os.path.abspath(daobase.__file__))
    pip_dir = os.path.dirname(pkg_dir)      # site-packages: dao.py and daoShm.py are there
    pip_lib = daobase.libdao_path()

    print('daobase (pip install)')
    info('version', daobase.__version__)
    info('python', sys.executable)
    info('libdao', pip_lib or 'MISSING')
    if not pip_lib:
        warn(f'no libdao in {pkg_dir}: reinstall with pip install daobase')

    print('\nimport')
    check_module('dao', pip_dir)
    daoshm = check_module('daoShm', pip_dir)

    print('\nlibdao loaded by daoShm')
    lib, error = loaded_libdao()
    if error:
        warn(error)
    else:
        info('file', lib)
        if pip_lib and os.path.realpath(lib) != os.path.realpath(pip_lib):
            warn(f'this is not the libdao of the pip install ({pip_lib})')

    print('\nenvironment')
    for var in ('PYTHONPATH', 'LD_LIBRARY_PATH'):
        values = entries(var)
        info(var, os.environ.get(var, '(unset)'))
        if '' in values:
            warn(f'{var} has an empty entry, which means the current directory '
                 f'(e.g. a leading or trailing ":", or "::")')
    info('DAOROOT', os.environ.get('DAOROOT', '(unset)'))
    if os.environ.get('DAOROOT'):
        warn('DAOROOT is set: this terminal also has a waf install (env.sh). Use one or the '
             'other: unset PYTHONPATH LD_LIBRARY_PATH DAOROOT, or open a new terminal')

    if sys.platform.startswith('linux'):
        print('\ndaoGpuShmd (GPU SHMs)')
        # libdao (start_daemon in daoGpu.c) tries $DAO_GPU_DAEMON, then $DAOROOT/bin,
        # then the first daoGpuShmd of PATH; daoShm appends the bin/ of the pip environment
        path = os.environ.get('PATH', '')
        scripts = sysconfig.get_path('scripts')
        if daoshm and os.path.realpath(os.path.dirname(daoshm)) == os.path.realpath(pip_dir) and scripts:
            path = path + os.pathsep + scripts
        candidates = [os.environ.get('DAO_GPU_DAEMON', '')]
        if os.environ.get('DAOROOT'):
            candidates.append(os.path.join(os.environ['DAOROOT'], 'bin', 'daoGpuShmd'))
        candidates.append(shutil.which('daoGpuShmd', path=path) or '')
        started = next((c for c in candidates if c and os.access(c, os.X_OK)), None)
        sock = os.environ.get('DAO_GPU_SOCKET') or f'/tmp/daoGpuShmd-{os.getuid()}.sock'
        info('would start', started or 'not found in PATH')
        info('socket', sock)
        pip_daemon = os.path.join(scripts, 'daoGpuShmd') if scripts else None
        if started and pip_daemon and os.path.isfile(pip_daemon) \
                and os.path.realpath(started) != os.path.realpath(pip_daemon):
            warn(f'libdao would start {started}, not the one of the pip install ({pip_daemon})')
        for pid, exe, s in gpu_daemons():
            mark = '  <- serves this socket' if s == sock else ''
            info(f'running pid {pid}', f'{exe}  socket {s}{mark}')
            if s == sock and started and os.path.realpath(exe) != os.path.realpath(started):
                print(f'  note: libdao uses this running daemon and does not start {started}; '
                      f'set DAO_GPU_SOCKET for a separate one')
        # libdao starts the daemon by name: pkill -f with its path does not find it
        print('  (to stop one: kill <pid>)')

    print('\ndaoShmNetd (network SHMs)')
    try:
        import daoNet
    except Exception as e:                  # noqa: BLE001 -- reported, not raised
        warn(f'import daoNet failed: {e}')
    else:
        try:
            exe = daoNet.service_executable()
        except daoNet.ServiceError:
            exe = None
        info('program', exe or 'not found')
        scripts = sysconfig.get_path('scripts')
        pip_netd = os.path.join(scripts, 'daoShmNetd.exe' if sys.platform == 'win32' else 'daoShmNetd') \
            if scripts else None
        if not exe:
            warn('no daoShmNetd: reinstall with pip install daobase')
        elif pip_netd and os.path.isfile(pip_netd) and os.path.realpath(exe) != os.path.realpath(pip_netd):
            warn(f'daoShmNet.py start would run {exe}, not the one of the pip install ({pip_netd})')
        port = daoNet.control_port()
        # a service of either install serves this Python: they speak the same protocol
        info('service', f'running (control port {port})' if daoNet.running(port)
             else f'not running (control port {port}): daoShmNet.py start, for network SHMs')

    print()
    if _warnings:
        print(f'{_warnings} warning(s): the pip install of daobase may not be the one used.')
    else:
        print('OK: this Python uses the pip install of daobase.')
    return 1 if _warnings else 0


if __name__ == '__main__':
    sys.exit(main())
