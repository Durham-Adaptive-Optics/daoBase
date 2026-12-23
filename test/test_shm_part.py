#!/usr/bin/env python3
"""
Tests of partial writes / reads from Python: shm.set_data_part,
set_data_part_finalize, check_part and wait_part. The writer runs in another
process, line by line like a camera readout; the reader waits for each packet.

Needs a daoBase build (waf build).

    python3 test/test_shm_part.py         # from the daoBase folder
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

NAME = f"pyPart{os.getpid()}"
P = f"/tmp/{NAME}.im.shm"
ROWS, COLS, LINES, FRAMES = 64, 32, 8, 20
NPKT = ROWS // LINES

ok = True


def check(label, cond):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + label)


def wipe():
    for f in [P] + glob.glob(f"/dev/shm/sem.{NAME}_*"):
        try:
            os.remove(f)
        except FileNotFoundError:
            pass


WRITER = """
import sys, time, numpy as np, daoShm as d
w = d.shm('{P}')
time.sleep(0.2)
for f in range({F0}, {F0} + {FRAMES}):
    for p in range(1, {NPKT} + 1):
        for l in range({LINES}):
            row = (p - 1) * {LINES} + l
            w.set_data_part(np.full({COLS}, f * 100 + row, np.uint16), row * {COLS}, p, {NPKT}, f)
        time.sleep(0.001)
    w.set_data_part_finalize()
"""


def run(f0, spins):
    """A writer process sends FRAMES frames from frame f0; the reader waits for
    each packet, frame f with spin_ns spins[f % len(spins)].
    Returns (late, bad, reader CPU fraction)."""
    code = WRITER.format(P=P, F0=f0, FRAMES=FRAMES, NPKT=NPKT, LINES=LINES, COLS=COLS)
    w = subprocess.Popen([sys.executable, "-c", code], env=ENV)
    bad = late = 0
    c0 = time.process_time()
    t0 = time.time()
    for f in range(f0, f0 + FRAMES):
        for p in range(1, NPKT + 1):
            res, view = r.wait_part(f, p, timeout=5, spin_ns=spins[f % len(spins)])
            if res == r.DAO_OVERWRITE:
                late += 1
                continue
            if res != r.DAO_SUCCESS:
                bad += 1
                continue
            row = (p - 1) * LINES
            bad += int(view[row, 0] != f * 100 + row)
    load = (time.process_time() - c0) / (time.time() - t0)
    w.wait()
    check("writer process exited", w.returncode == 0)
    return late, bad, load


try:
    wipe()
    r = d.shm(P, np.zeros((ROWS, COLS), np.uint16))

    # single process: ready, not ready, overwritten, timeout
    check("not written yet", r.check_part(1, 1)[0] == r.DAO_NOTREADY)
    r.set_data_part(np.full(COLS, 5, np.uint16), 0, 1, NPKT, 1)
    res, view = r.check_part(1, 1)
    check("packet there, zero-copy view of the frame", res == r.DAO_SUCCESS and view.shape == (ROWS, COLS) and view[0, 0] == 5)
    r.set_data_part_finalize()
    r.set_data_part(np.full(COLS, 6, np.uint16), 0, 1, NPKT, 2)
    check("later frame: overwritten", r.wait_part(1, 1)[0] == r.DAO_OVERWRITE)
    t0 = time.time()
    res, _ = r.wait_part(3, 2, timeout=0.05)
    check("timeout", res == r.DAO_TIMEOUT and 0.04 < time.time() - t0 < 0.5)
    try:
        r.set_data_part(np.zeros(COLS, np.float32), 0, 1, NPKT, 1)
        check("wrong dtype refused", False)
    except TypeError:
        check("wrong dtype refused", True)
    check("packet past DAO_PART_MAX written", r.set_data_part(np.zeros(COLS, np.uint16), 0, d.DAO_PART_MAX, 1, 1) == r.DAO_SUCCESS)
    try:
        r.wait_part(1, d.DAO_PART_MAX)
        check("...but cannot be waited for", False)
    except ValueError:
        check("...but cannot be waited for", True)

    # packet table (in the SHM header)
    check("no packet table", r.get_part_range(1) is None and r.wait_part_range(1, 1)[0] == r.DAO_NOTREADY)
    check("uniform table, ids from 1", r.set_part_layout_uniform(NPKT, 1) == r.DAO_SUCCESS
          and r.get_part_range(0) == (0, 0) and r.get_part_range(2) == (LINES * COLS, LINES * COLS))
    check("table seen by shm_info", d.shm_info(P)["part_count"] == NPKT + 1)
    r.set_data_part(np.full(COLS, 9, np.uint16), LINES * COLS, 2, NPKT, 5)            # first line of packet 2
    check("packet not announced by its first line", r.check_part(5, 2)[0] == r.DAO_NOTREADY)
    r.set_data_part(np.full((LINES - 1) * COLS, 9, np.uint16), (LINES + 1) * COLS, 2, NPKT, 5)   # the rest
    res, view, pos, nb = r.wait_part_range(5, 2, timeout=1)
    check("announced by its last write, range given", res == r.DAO_SUCCESS and (pos, nb) == (LINES * COLS, LINES * COLS)
          and (view.flat[pos:pos + nb] == 9).all())
    wf = r.write_frame()
    wf.flat[3 * LINES * COLS] = 42
    check("in place: announce_part", r.announce_part(4, 5) == r.DAO_SUCCESS and r.check_part(5, 4)[1].flat[3 * LINES * COLS] == 42)
    check("any table", r.set_part_layout([0, 10, 10, 300]) == r.DAO_SUCCESS and r.get_part_range(2) == (10, 290))
    check("bad table refused", r.set_part_layout([0, 20, 10]) == r.DAO_ERROR and r.get_part_range(2) == (10, 290))
    check("table removed", r.set_part_layout([]) == r.DAO_SUCCESS and r.get_part_range(1) is None)
    r.set_data_part_finalize()

    # writer process, reader here: every packet, in order, with its data
    late, bad, load = run(10, [0])           # frame numbers above the ones used above
    check(f"sleeping reader: {FRAMES * NPKT} packets, right data (late {late}, bad {bad})", bad == 0 and late == 0)
    print("sleeping reader CPU %.0f %%" % (100 * load))
    if sys.platform.startswith("linux"):
        check("reader sleeps between packets", load < 0.5)
    late, bad, load = run(10 + FRAMES, [0, -1, 50000])   # sleep, spin, spin then sleep
    check(f"spin_ns 0 / -1 / 50000: {FRAMES * NPKT} packets, right data (late {late}, bad {bad})", bad == 0 and late == 0)
finally:
    wipe()

print("ALL PASS" if ok else "SOME FAILED")
sys.exit(0 if ok else 1)
