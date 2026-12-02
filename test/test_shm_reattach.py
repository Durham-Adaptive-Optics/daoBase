#!/usr/bin/env python3
"""
Tests of the automatic follow of a SHM recreated by a pipeline restart (the SHM
file removed and made again): daoShmIsStale / daoShmReattach in libdao,
shm.is_stale(), shm.reattach(), auto_reattach and reattach_all() in daoShm.py.
The writer runs in another process, as a pipeline does.

Needs a daoBase build (waf build).

    python3 test/test_shm_reattach.py         # from the daoBase folder
"""
import glob
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BUILD = os.path.join(ROOT, "build", "src")
PYDIR = os.path.join(ROOT, "src", "python")
if not os.environ.get("LD_LIBRARY_PATH", "").startswith(BUILD):
    # the loader reads LD_LIBRARY_PATH at start: this build's libdao, not an installed one
    os.environ["LD_LIBRARY_PATH"] = BUILD + os.pathsep + os.environ.get("LD_LIBRARY_PATH", "")
    os.environ["PYTHONPATH"] = os.pathsep.join([PYDIR, os.path.join(ROOT, "build"),  # + generated *_pb2
                                                os.environ.get("PYTHONPATH", "")])
    os.execv(sys.executable, [sys.executable] + sys.argv)
ENV = dict(os.environ)
sys.path.insert(0, PYDIR)

import numpy as np   # noqa: E402
import daoShm as d   # noqa: E402

NAME = f"pyReattach{os.getpid()}"
P = f"/tmp/{NAME}.im.shm"
P2 = f"/tmp/{NAME}w.im.shm"


def writer(code):
    """Run code in another process (the pipeline), which exits leaving the SHM file."""
    subprocess.run([sys.executable, "-c", "import numpy as np, daoShm as d\n" + code],
                   check=True, env=ENV, capture_output=True)


def read_back():
    """The first value of the SHM at P, read by another process."""
    out = subprocess.run([sys.executable, "-c",
                          f"import daoShm as d; print(d.shm('{P}', auto_reattach=False).get_data()[0, 0])"],
                         env=ENV, capture_output=True, text=True).stdout.split()
    return out[-1] if out else None


def wipe():
    """What a pipeline stop does: the SHM file and its semaphores removed."""
    for f in [P, P2] + glob.glob(f"/dev/shm/sem.{NAME}_*") + glob.glob(f"/dev/shm/sem.{NAME}w_*"):
        try:
            os.remove(f)
        except FileNotFoundError:
            pass


ok = True


def check(label, cond):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + label)


try:
    wipe()
    writer(f"d.shm('{P}', np.full((4,4), 1, np.float32))")
    r = d.shm(P, auto_reattach=False)                  # explicit API first
    check("initial data", r.get_data()[0, 0] == 1)
    check("not stale right after open", not r.is_stale())
    check("reattach not needed", r.reattach() is False and r.generation == 0)

    # a restart: the file removed. Absent: not stale, the old mapping kept meanwhile
    wipe()
    check("absent file: not stale", not r.is_stale())
    check("absent file: reattach does nothing", r.reattach() is False)
    check("absent file: old mapping still readable", r.get_data()[0, 0] == 1)

    # a file there but not created yet (zeros, as right after O_TRUNC + stretch): refused
    with open(P, "wb") as f:
        f.write(b"\0" * 65536)
    check("half-created file: stale", r.is_stale())
    check("half-created file: reattach refused", r.reattach() is False and r.generation == 0)
    check("half-created file: old mapping kept", r.get_data()[0, 0] == 1)
    os.remove(P)

    # the new SHM, with another shape and values
    writer(f"d.shm('{P}', np.full((8,2), 7, np.float32))")
    check("recreated: stale", r.is_stale())
    check("recreated: reattach", r.reattach() is True and r.generation == 1)
    data = r.get_data()
    check("recreated: new shape and data", data.shape == (8, 2) and data[0, 0] == 7)
    check("recreated: not stale any more", not r.is_stale())

    # the new SHM's semaphores: another process posts, this reader wakes up
    w = subprocess.Popen([sys.executable, "-c",
                          f"import time, numpy as np, daoShm as d\nw = d.shm('{P}')\ntime.sleep(0.5)\n"
                          f"w.set_data(np.full((8,2), 9, np.float32))"], env=ENV)
    t0 = time.time()
    data = r.get_data(check=True, timeout=3)
    w.wait()
    check("semaphore wait on the new SHM woke up",
          data is not None and data[0, 0] == 9 and time.time() - t0 < 2.5)

    # automatic (the default): a plain d.shm(path) follows with no code change
    a = d.shm(P)
    check("default: auto_reattach on", a._auto_reattach is True)
    wipe()
    writer(f"d.shm('{P}', np.full((3,3), 5, np.float32))")
    a._next_stale_check = 0                            # instead of waiting up to 1 s
    check("auto: get_data follows", a.get_data()[0, 0] == 5 and a.generation == 1)
    wipe()
    writer(f"d.shm('{P}', np.full((2,5), 4, np.float32))")
    a._next_stale_check = 0
    check("auto: get_counter follows", a.get_counter() == 1 and a.get_data().shape == (2, 5))
    wipe()
    writer(f"d.shm('{P}', np.full((2,5), 0, np.float32))")
    a._next_stale_check = 0
    a.set_data(np.full((2, 5), 6, np.float32))
    check("auto: set_data lands in the new SHM", float(read_back()) == 6)

    # reattach_all: every SHM this process attached to
    done = d.reattach_all()
    check("reattach_all re-opens the others", r in done and r.get_data()[0, 0] == 6)
    check("reattach_all: nothing left to do", d.reattach_all() == [])

    # same file rewritten in place (no removal) with another size
    writer(f"d.shm('{P}', np.full((16,16), 3, np.float32))")
    check("in-place rewrite, new size: stale", r.is_stale())
    check("in-place rewrite: reattach", r.reattach() and r.get_data().shape == (16, 16))

    # the writer that creates a SHM never follows; opt-out per object and per process
    wr = d.shm(P2, np.zeros((2, 2), np.float32))
    check("creating writer: auto_reattach off", wr._auto_reattach is False)
    check("opt-out per object", d.shm(P, auto_reattach=False)._auto_reattach is False)
    out = subprocess.run([sys.executable, "-c", f"import daoShm as d; print(d.shm('{P}')._auto_reattach)"],
                         env=dict(ENV, DAO_SHM_AUTO_REATTACH="0"), capture_output=True, text=True).stdout.split()
    check("opt-out per process (DAO_SHM_AUTO_REATTACH=0)", out and out[-1] == "False")

    # threads: one shm object read and written by several threads while the SHM is
    # recreated, with other shapes, again and again. A read in progress must finish
    # on the handle it started with: no crash, and every frame read is one frame of
    # one SHM (each SHM is filled with a single value, so a frame read with the
    # pointer of one and the shape of another would not be uniform or not fit).
    import threading
    t = d.shm(P)                        # 16 x 16 here, from the in-place rewrite above
    bad, stop, reads = [], threading.Event(), [0]
    sizes = {256, 4, 6, 9}

    def reader():
        while not stop.is_set():
            f = t.get_data()
            if f.size not in sizes or f.min() != f.max():
                bad.append(f.shape)
            t.get_counter()
            reads[0] += 1
            time.sleep(0.0002)          # leave the GIL to the main thread now and then

    def setter():
        while not stop.is_set():
            try:
                t.set_data(np.full(t._frame_shape(), -1, np.float32))
            except (ValueError, TypeError):
                pass                    # the shape changed between the two calls: refused, not overrun
            time.sleep(0.0002)
    threads = [threading.Thread(target=reader) for _ in range(3)] + [threading.Thread(target=setter)]
    for th in threads:
        th.start()
    shapes = [(2, 2), (2, 3), (3, 3)]
    for k in range(30):
        wipe()
        writer(f"d.shm('{P}', np.full({shapes[k % 3]}, {k}, np.float32))")
        t._next_stale_check = 0         # re-open on the next call, from whichever thread
        time.sleep(0.02)
    stop.set()
    for th in threads:
        th.join()
    check(f"threads: {reads[0]} reads, {t.generation} re-opens, every frame whole", not bad and t.generation >= 20)
    check("threads: replaced handles kept, then closed", len(t._retired) > 0)
    t._retired = [(0.0, img) for _, img in t._retired]      # their time has come
    t._next_stale_check = 0
    t.get_data()
    check("threads: replaced handles closed after their delay", t._retired == [])
    t.close()

    # cost of the check (reader side only)
    n = 20000
    t0 = time.perf_counter()
    for _ in range(n):
        r.is_stale()
    print("is_stale: %.2f us/call" % ((time.perf_counter() - t0) / n * 1e6))
finally:
    wipe()

print("ALL PASS" if ok else "SOME FAILED")
sys.exit(0 if ok else 1)
