#!/usr/bin/env python3
"""End-to-end test of the pip install of daoBase (pip install daobase, import dao).

Creates a new venv, pip installs this repo into it, and checks: the installed
files, `python -m daobase`, 2-D and 1-D SHM round trips, and GPU SHMs with a
daoGpuShmd of its own (Linux with GPU support only, skipped elsewhere). Prints
PASS / FAIL / SKIP per check; exit status 0 when nothing failed. Linux, macOS and
Windows; only the standard library.

Run it from a normal terminal: if a waf install is set up there (DAOROOT,
PYTHONPATH, LD_LIBRARY_PATH), it also checks that `python -m daobase` detects it.
The checks themselves run without those variables.

    python3 test/pip/run.py                    # temporary venv, removed at the end
    python3 test/pip/run.py --venv ~/venvdao   # deletes and recreates it, kept
    py test\\pip\\run.py                         # Windows

The venv is made by the Python that runs this script (or --python). Everything
else it creates is in a temporary folder, and it stops only the daoGpuShmd it
started.
"""
import argparse
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WINDOWS = sys.platform == 'win32'
LINUX = sys.platform.startswith('linux')
LIBDAO = {'darwin': 'libdao.dylib', 'win32': 'dao.dll'}.get(sys.platform, 'libdao.so')
WAF_VARS = ('PYTHONPATH', 'LD_LIBRARY_PATH', 'DAOROOT')

counts = {'PASS': 0, 'FAIL': 0, 'SKIP': 0}


def report(status, text, details=None):
    counts[status] += 1
    print(f'{status}  {text}')
    if details and status == 'FAIL':
        for line in details.strip().splitlines()[-15:]:
            print(f'      {line}')


def check(condition, text, details=None):
    report('PASS' if condition else 'FAIL', text, details)
    return condition


def run(cmd, env, cwd):
    """runs cmd; returns (exit status, stdout + stderr)"""
    p = subprocess.run(cmd, env=env, cwd=cwd, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True)
    return p.returncode, p.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--venv', help='venv to delete, recreate and keep (default: a temporary one)')
    parser.add_argument('--python', default=sys.executable, help='the Python that makes the venv')
    args = parser.parse_args()

    tmp = tempfile.mkdtemp(prefix='pipTest')
    venv = os.path.abspath(os.path.expanduser(args.venv)) if args.venv else os.path.join(tmp, 'venv')
    bindir = os.path.join(venv, 'Scripts' if WINDOWS else 'bin')
    py = os.path.join(bindir, 'python.exe' if WINDOWS else 'python')

    waf_env = dict(os.environ)          # the environment of this terminal
    env = {k: v for k, v in os.environ.items()
           if k not in WAF_VARS + ('VIRTUAL_ENV', 'PYTHONHOME', 'DAO_GPU_SOCKET')}
    env['PATH'] = bindir + os.pathsep + env.get('PATH', '')   # as an activated venv
    env['VIRTUAL_ENV'] = venv
    waf_env['PATH'] = env['PATH']
    daemon = None

    print(f'== 1. new venv {venv}')
    shutil.rmtree(venv, ignore_errors=True)
    status, out = run([args.python, '-m', 'venv', venv], env, tmp)
    if not check(status == 0 and os.path.isfile(py), f'venv created ({args.python})', out):
        print('give a Python that has the venv module: --python ...')
        return 1
    status, _ = run([py, '-c', 'import dao'], env, tmp)
    check(status != 0, 'no dao before install')

    print(f'== 2. pip install {SRC}')
    status, out = run([py, '-m', 'pip', 'install', '-q', SRC], env, tmp)
    if not check(status == 0, 'pip install', out):
        return 1
    sp = run([py, '-c', "import sysconfig; print(sysconfig.get_path('purelib'))"], env, tmp)[1].strip()
    for f in ('daobase/' + LIBDAO, 'daobase/__main__.py', 'dao.py', 'daoShm.py'):
        check(os.path.isfile(os.path.join(sp, f)), f'installed {f}')
    netd = 'daoShmNetd.exe' if sys.platform == 'win32' else 'daoShmNetd'
    for f in ['daoServer.py', 'daoShmSem.py', 'daoShmNet.py', netd] + (['daoGpuShmd'] if LINUX else []):
        check(os.path.isfile(os.path.join(bindir, f)), f'installed {os.path.basename(bindir)}/{f}')

    print('== 3. python -m daobase')
    status, out = run([py, '-m', 'daobase'], env, tmp)
    check(status == 0, 'OK in a clean environment', out)
    where = ('import os, dao, daoShm, daobase; '
             'r = os.path.realpath; sp = r(%r); '
             'assert r(dao.__file__).startswith(sp), dao.__file__; '
             'assert r(daoShm.daoLib._name) == r(daobase.libdao_path()), daoShm.daoLib._name' % sp)
    status, out = run([py, '-c', where], env, tmp)
    check(status == 0, 'dao.py and libdao come from the venv', out)
    status, out = run([py, '-c', where], env, os.path.abspath(os.sep))
    check(status == 0, 'same from another directory', out)
    if waf_env.get('DAOROOT'):
        status, out = run([py, '-m', 'daobase'], waf_env, tmp)
        if check(status == 1, 'python -m daobase detects the waf environment of this terminal', out):
            print('      (run on purpose with the DAOROOT, PYTHONPATH and LD_LIBRARY_PATH of this')
            print('       terminal; the other checks run without them). It reported:')
            for line in out.splitlines():
                if 'WARNING: ' in line:
                    print('        - ' + line.split('WARNING: ', 1)[1].strip())
    else:
        report('SKIP', 'python -m daobase detects a waf environment: none in this terminal (DAOROOT unset)')
    d = os.path.join(tmp, 'cwd')
    os.makedirs(d)
    open(os.path.join(d, 'dao.py'), 'w').close()
    status, out = run([py, '-m', 'daobase'], env, d)
    check('dao comes from the current directory' in out, 'a dao.py in the current directory is detected', out)

    print('== 4. SHM')
    shm2, shm1 = os.path.join(tmp, 'pipTest2d.im.shm'), os.path.join(tmp, 'pipTest1d.im.shm')
    status, out = run([py, '-c', f'''
import dao, numpy as np
a = np.arange(12, dtype=np.float32).reshape(3, 4)
w = dao.shm({shm2!r}, a); r = dao.shm({shm2!r})
assert np.array_equal(r.get_data(), a) and r.get_data().dtype == np.float32, r.get_data()
b = np.arange(5, dtype=np.int16)
w1 = dao.shm({shm1!r}, b); w1.set_data(b * 10); r1 = dao.shm({shm1!r})
assert list(r1.get_data().ravel()) == [0, 10, 20, 30, 40] and r1.get_data().dtype == np.int16, r1.get_data()
'''], env, tmp)
    check(status == 0, '2-D float32 and 1-D int16 round trip', out)

    print('== 5. network SHM')
    # two services on this machine, as two machines (A owns the SHM, B replicates it),
    # on ports of their own: a daoShmNetd already running here is not used nor touched
    status, out = run([py, '-c', f'''
import os, random, subprocess, sys, time
import numpy as np
import daoNet, daoShm
exe = daoNet.service_executable()
assert os.path.realpath(os.path.dirname(exe)) == os.path.realpath({bindir!r}), exe
base = random.randint(20000, 30000)
dirs = {{n: os.path.join({tmp!r}, 'net' + n) for n in 'AB'}}
ports = {{'A': base, 'B': base + 10}}
procs = []
try:
    for n, peer in (('A', 'B'), ('B', 'A')):
        os.makedirs(dirs[n])
        log = open(os.path.join({tmp!r}, 'daoShmNetd' + n + '.log'), 'w')
        procs.append(subprocess.Popen([exe, '--name', 'pipNode' + n, '--domain', 'pipTest%d' % base,
            '--dir', dirs[n], '--port', str(ports[n]), '--control-port', str(ports[n] + 1),
            '--beacon-port', str(ports[n] + 5), '--no-multicast', '--peer', '127.0.0.1:%d' % ports[peer]],
            stdout=log, stderr=subprocess.STDOUT))
        t0 = time.monotonic()
        while not daoNet.running(ports[n] + 1):
            assert procs[-1].poll() is None and time.monotonic() - t0 < 10, 'daoShmNetd ' + n + ' does not start'
            time.sleep(0.05)
    src = daoShm.shm(os.path.join(dirs['A'], 'pipNet.im.shm'), np.arange(6, dtype=np.float32))
    os.environ['DAO_NET_CONTROL'] = str(ports['B'] + 1)      # this process: on "machine B"
    t0 = time.monotonic()
    while not any(x['name'] == 'pipNet' and x['node'] == 'pipNodeA' for x in daoNet.ls()):
        assert time.monotonic() - t0 < 10, 'pipNet never listed on B'
        time.sleep(0.1)
    r = daoShm.shm('pipNodeA:pipNet')                        # opened by name, as a local SHM
    assert np.array_equal(r.get_data(), np.arange(6)), r.get_data()
    src.set_data(np.full(6, 7, np.float32))                  # A writes: B sees it
    t0 = time.monotonic()
    while daoNet.keywords(r)['NET_SRC_CNT'] != src.get_counter():
        assert time.monotonic() - t0 < 5, 'the write of A never reached B'
        time.sleep(0.02)
    assert np.array_equal(r.get_data(), np.full(6, 7)), r.get_data()
    r.set_data(np.full(6, 9, np.float32))                    # B writes: it goes to A
    t0 = time.monotonic()
    while not np.array_equal(src.get_data(), np.full(6, 9)):
        assert time.monotonic() - t0 < 5, 'the write of B never reached A'
        time.sleep(0.02)
finally:
    for p in procs:
        p.terminate()
    for p in procs:
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
print('network ok')
'''], env, tmp)
    check(status == 0 and 'network ok' in out,
          'network SHM: opened by name through two daoShmNetd of the venv, written both ways', out)

    print('== 6. GPU SHM')
    status, out = run([py, '-c', 'import daoShm; print(daoShm.daoLib.daoShmGpuAvailable())'], env, tmp)
    if not LINUX:
        report('SKIP', f'no GPU SHMs on {sys.platform}')
    elif out.strip().splitlines()[-1:] != ['1']:
        report('SKIP', 'no GPU SHM support (libdao built without CUDA, or no GPU)')
    else:
        sock, shmg = os.path.join(tmp, 'gpu.sock'), os.path.join(tmp, 'pipTestGpu.im.shm')
        genv = dict(env, DAO_GPU_SOCKET=sock)
        status, out = run([py, '-c', f'''
import ctypes, dao, daoShm
L = daoShm.daoLib
img = daoShm.IMAGE(); size = (ctypes.c_uint32 * 2)(4, 3)
L.daoShmCreateGpu.argtypes = [ctypes.POINTER(daoShm.IMAGE), ctypes.c_char_p, ctypes.c_long, ctypes.POINTER(ctypes.c_uint32), ctypes.c_uint8, ctypes.c_int, ctypes.c_int, ctypes.c_uint32]
assert L.daoShmCreateGpu(ctypes.byref(img), {shmg.encode()!r}, 2, size, 9, 0, 0, 1) == 0, 'create'
assert dao.shm({shmg!r}).is_gpu(), 'is_gpu'
'''], genv, tmp)
        check(status == 0, 'GPU SHM created and read', out)
        status, out = run([os.path.join(bindir, 'daoGpuShmd'), '--list'], genv, tmp)
        check(shmg in out, 'daoGpuShmd --list shows it', out)
        # libdao starts the daemon by name (no path in its command line): find it by its socket
        for pid in filter(str.isdigit, os.listdir('/proc')):
            try:
                with open(f'/proc/{pid}/comm') as f:
                    if f.read().strip() != 'daoGpuShmd':
                        continue
                with open(f'/proc/{pid}/environ', 'rb') as f:
                    if f'DAO_GPU_SOCKET={sock}'.encode() in f.read().split(b'\0'):
                        daemon = (int(pid), os.readlink(f'/proc/{pid}/exe'))
            except OSError:
                pass
        check(daemon is not None and os.path.realpath(daemon[1]) == os.path.realpath(os.path.join(bindir, 'daoGpuShmd')),
              f'the daemon is the one of the venv (pid {daemon[0] if daemon else "?"})')

    print('== 7. cleanup')
    if daemon:
        os.kill(daemon[0], signal.SIGTERM)
        time.sleep(0.5)
    shutil.rmtree(tmp, ignore_errors=True)
    stopped = True
    if daemon:
        try:
            os.kill(daemon[0], 0)
            stopped = False
        except OSError:
            pass
    check(stopped and not os.path.exists(tmp), 'test daemon stopped, test files removed')
    if args.venv:
        print(f'      venv kept: {venv}')

    print(f"\n{counts['PASS']} passed, {counts['FAIL']} failed, {counts['SKIP']} skipped")
    return 0 if counts['FAIL'] == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
