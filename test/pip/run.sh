#!/usr/bin/env bash
# End-to-end test of the pip install of daoBase (pip install daobase, import dao).
#
# Creates a new venv, pip installs this repo into it, and checks: the installed
# files, `python -m daobase`, 2-D and 1-D SHM round trips, and GPU SHMs with a
# daoGpuShmd of its own (skipped without GPU support). Prints PASS / FAIL / SKIP
# per check; exit status 0 when nothing failed.
#
# Run it from a normal terminal: if a waf install is set up there (DAOROOT,
# PYTHONPATH, LD_LIBRARY_PATH), it also checks that `python -m daobase` detects it.
# The checks themselves run without those variables.
#
#   test/pip/run.sh                      # temporary venv, removed at the end
#   VENV=~/venvdao test/pip/run.sh       # deletes and recreates ~/venvdao, kept
#   PYTHON=~/miniconda3/bin/python3 test/pip/run.sh   # a python with venv
#
# It touches nothing else: its SHMs, socket and daemon are named /tmp/pipTest<pid>*,
# and it stops only the daoGpuShmd it started.

SRC=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
PYTHON=${PYTHON:-python3}
T=/tmp/pipTest$$
if [ -n "$VENV" ]; then KEEP=1; else VENV=$T.venv; KEEP=0; fi

pass=0; fail=0; skip=0
ok() { if [ "$1" = 0 ]; then echo "PASS  $2"; pass=$((pass+1)); else echo "FAIL  $2"; fail=$((fail+1)); fi; }
skipped() { echo "SKIP  $1"; skip=$((skip+1)); }

WAF_PYTHONPATH=$PYTHONPATH WAF_LD=$LD_LIBRARY_PATH WAF_DAOROOT=$DAOROOT
unset PYTHONPATH LD_LIBRARY_PATH DAOROOT VIRTUAL_ENV DAO_GPU_SOCKET
cd /tmp || exit 1

echo "== 1. new venv $VENV"
rm -rf "$VENV"
"$PYTHON" -m venv "$VENV" && source "$VENV/bin/activate"; ok $? "venv created and activated ($PYTHON)"
[ -n "$VIRTUAL_ENV" ] || { echo "no venv: give a python with the venv module, PYTHON=..."; exit 1; }
python -c "import dao" 2>/dev/null; [ $? != 0 ]; ok $? "no dao before install"

echo "== 2. pip install $SRC"
pip install -q "$SRC" >$T.pip 2>&1; ok $? "pip install"; grep -iE "error" $T.pip
SP=$(python -c "import sysconfig; print(sysconfig.get_path('purelib'))")
for f in daobase/libdao.so daobase/__main__.py dao.py daoShm.py; do [ -f "$SP/$f" ]; ok $? "installed $f"; done
for f in daoGpuShmd daoServer.py daoShmSem.py; do [ -x "$VENV/bin/$f" ]; ok $? "installed bin/$f"; done

echo "== 3. python -m daobase"
python -m daobase >$T.diag; ok $? "OK in a clean environment"
python -c "import dao, daoShm; assert dao.__file__.startswith('$SP') and daoShm.daoLib._name.startswith('$SP')"
ok $? "dao.py and libdao come from the venv"
(cd / && python -c "import dao; assert dao.__file__.startswith('$SP')"); ok $? "same from another directory"
if [ -n "$WAF_DAOROOT" ]; then
    PYTHONPATH=$WAF_PYTHONPATH LD_LIBRARY_PATH=$WAF_LD DAOROOT=$WAF_DAOROOT python -m daobase >$T.diag
    [ $? = 1 ]; ok $? "the waf environment of this terminal is detected"
    grep -E "WARNING|warning\(s\)" $T.diag | sed 's/^/      /'
else
    skipped "no waf environment in this terminal (DAOROOT unset)"
fi
mkdir -p $T.d && (cd $T.d && touch dao.py && python -m daobase | grep -q "dao comes from the current directory")
ok $? "a dao.py in the current directory is detected"

echo "== 4. SHM"
python -c "
import dao, numpy as np
a = np.arange(12, dtype=np.float32).reshape(3, 4)
w = dao.shm('$T.2d.im.shm', a); r = dao.shm('$T.2d.im.shm')
assert np.array_equal(r.get_data(), a) and r.get_data().dtype == np.float32
b = np.arange(5, dtype=np.int16)
w1 = dao.shm('$T.1d.im.shm', b); w1.set_data(b * 10); r1 = dao.shm('$T.1d.im.shm')
assert list(r1.get_data().ravel()) == [0, 10, 20, 30, 40] and r1.get_data().dtype == np.int16
" 2>/dev/null; ok $? "2-D float32 and 1-D int16 round trip"

echo "== 5. GPU SHM (socket $T.sock)"
pid=
if [ "$(python -c 'import daoShm; print(daoShm.daoLib.daoShmGpuAvailable())' 2>/dev/null)" != 1 ]; then
    skipped "no GPU SHM support (libdao built without CUDA, or no GPU)"
else
    export DAO_GPU_SOCKET=$T.sock
    python -c "
import ctypes, dao, daoShm
L = daoShm.daoLib
img = daoShm.IMAGE(); size = (ctypes.c_uint32 * 2)(4, 3)
L.daoShmCreateGpu.argtypes = [ctypes.POINTER(daoShm.IMAGE), ctypes.c_char_p, ctypes.c_long, ctypes.POINTER(ctypes.c_uint32), ctypes.c_uint8, ctypes.c_int, ctypes.c_int, ctypes.c_uint32]
assert L.daoShmCreateGpu(ctypes.byref(img), b'$T.gpu.im.shm', 2, size, 9, 0, 0, 1) == 0
assert dao.shm('$T.gpu.im.shm').is_gpu()
" 2>/dev/null; ok $? "GPU SHM created and read"
    daoGpuShmd --list 2>/dev/null | grep -q "$T.gpu.im.shm"; ok $? "daoGpuShmd --list shows it"
    # libdao starts the daemon by name (no path in its command line): find it by its socket
    for p in $(grep -l "DAO_GPU_SOCKET=$T.sock" /proc/[0-9]*/environ 2>/dev/null | cut -d/ -f3); do
        [ "$(cat /proc/$p/comm 2>/dev/null)" = daoGpuShmd ] && pid=$p
    done
    [ -n "$pid" ] && [ "$(readlink /proc/$pid/exe)" = "$VENV/bin/daoGpuShmd" ]
    ok $? "the daemon is the one of the venv (pid $pid)"
    unset DAO_GPU_SOCKET
fi

echo "== 6. cleanup"
[ -n "$pid" ] && kill $pid
deactivate
[ $KEEP = 1 ] || rm -rf "$VENV"
rm -rf $T.*
sleep 0.5
[ -z "$pid" ] || ! kill -0 $pid 2>/dev/null; ok $? "test daemon stopped, test files removed"
[ $KEEP = 1 ] && echo "      venv kept: $VENV"

echo
echo "$pass passed, $fail failed, $skip skipped"
[ $fail = 0 ]
