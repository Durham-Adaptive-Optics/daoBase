"""
Network SHMs (daoShmNetd, daoNet): two services on this machine, as two machines.

Service A owns the SHMs (in its own directory); service B replicates them (its
replicas prefixed B_: on one machine, a replica with the very same name would
share its source's semaphores). They reach each other through --peer, on their
own ports and domain: nothing goes out on the network.

    PYTHONPATH=src/python LD_LIBRARY_PATH=build/src python -m pytest test/test_shm_net.py
"""
import os
import random
import shutil
import socket
import struct
import subprocess
import sys
import time

import numpy as np
import pytest

import daoNet
import daoShm

BASE = random.randint(20000, 30000)
A = {'node': 'nodeA', 'dir': f'/tmp/daonetTestA{os.getpid()}', 'port': BASE, 'control': BASE + 1}
B = {'node': 'nodeB', 'dir': f'/tmp/daonetTestB{os.getpid()}', 'port': BASE + 10, 'control': BASE + 11,
     'prefix': 'B_'}
DOMAIN = f'test{os.getpid()}'
B_EXTRA = ['--idle', '3', '--rate', 'fastx=0', '--rate', 'nodeA:ten*=10', '--compress', 'zc*=zstd']


def _start(svc, peer, extra=()):
    args = [daoNet.service_executable(), '--name', svc['node'], '--domain', DOMAIN, '--dir', svc['dir'],
            '--port', str(svc['port']), '--control-port', str(svc['control']),
            '--beacon-port', str(svc['port'] + 5), '--no-multicast', '--peer', f"127.0.0.1:{peer['port']}"]
    if svc.get('prefix'):
        args += ['--replica-prefix', svc['prefix']]
    log = open(os.path.join(svc['dir'], 'daoShmNetd.log'), 'a')          # removed with the directory
    proc = subprocess.Popen(args + list(extra), stdout=log, stderr=subprocess.STDOUT)
    t0 = time.monotonic()
    while not daoNet.running(svc['control']):
        assert proc.poll() is None, 'daoShmNetd exited'
        assert time.monotonic() - t0 < 5, 'daoShmNetd does not answer'
        time.sleep(0.05)
    return proc


def _stop(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(3)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture(scope='module')
def services():
    for d in (A['dir'], B['dir']):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
    procs = {'A': _start(A, B), 'B': _start(B, A, B_EXTRA)}
    os.environ['DAO_NET_CONTROL'] = str(B['control'])        # this process: "machine B"
    yield procs                                              # a test may restart one: stop what is there
    for proc in procs.values():
        _stop(proc)
    if not os.environ.get('DAO_NET_TEST_KEEP'):              # =1: keep the services' logs to look at
        for d in (A['dir'], B['dir']):
            shutil.rmtree(d, ignore_errors=True)


def _source(name, data):
    return daoShm.shm(f"{A['dir']}/{name}.im.shm", data)


def _wait_listed(name, timeout=6.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if any(s['name'] == name and s['node'] == 'nodeA' for s in daoNet.ls()):
            return
        time.sleep(0.1)
    raise AssertionError(f'{name} never listed on B')


def _eventually(check, timeout=5.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if check():
            return True
        time.sleep(0.05)
    return False


def test_discovery_lists_the_other_machine(services):
    src = _source('listed', np.zeros((8, 4), np.float32))
    _wait_listed('listed')
    entry = [s for s in daoNet.ls() if s['name'] == 'listed'][0]
    assert entry == {'node': 'nodeA', 'name': 'listed', 'shape': '8x4', 'type': 'float32', 'state': 'remote'}
    peers = {p['node'] for p in daoNet.status()['peers']}
    assert 'nodeA' in peers
    del src


def test_open_by_name_like_a_local_shm(services):
    src = _source('frames', np.arange(12, dtype=np.float32).reshape(4, 3))
    _wait_listed('frames')
    t0 = time.monotonic()
    r = daoShm.shm('nodeA:frames')                            # not on "B": made local
    assert time.monotonic() - t0 < 2.0
    assert r.image.name.decode().endswith('/B_frames.im.shm')
    assert np.array_equal(r.get_data(), np.arange(12, dtype=np.float32).reshape(4, 3))
    for k in range(20):                                       # every write arrives, in order
        c0 = r.get_counter()
        src.set_data(np.full((4, 3), k, np.float32))
        assert _eventually(lambda: r.get_counter() > c0, 2.0)
        assert np.array_equal(r.get_data(), np.full((4, 3), k, np.float32))
    kw = daoNet.keywords(r)
    assert kw['NET_REPLICA'] == 'nodeA' and kw['NET_LINK'] == 1
    assert kw['NET_SRC_CNT'] == src.get_counter()
    assert 0 <= kw['NET_AGE_US'] < 1_000_000                  # one machine: one clock


def test_semaphores_wake_the_reader(services):
    """A reader waiting on a replica's semaphore wakes at each frame of the source."""
    import threading
    src = _source('sem', np.zeros(16, np.float64))
    _wait_listed('sem')
    r = daoShm.shm('nodeA:sem')
    while r.get_data(check=True, semNb=2, timeout=0.02) is not None:
        pass                                                  # the posts made so far
    got = []

    def reader():
        for _ in range(5):
            v = r.get_data(check=True, semNb=2, timeout=2.0)
            got.append(None if v is None else v[0])

    t = threading.Thread(target=reader)
    t.start()
    for k in range(5):
        time.sleep(0.05)
        src.set_data(np.full(16, k + 1, np.float64))
    t.join(10)
    assert got == [1.0, 2.0, 3.0, 4.0, 5.0]


def test_a_fast_writer_skips_frames_never_tears_them(services):
    n = 256 * 1024                                            # 1 MB of float32
    src = _source('fast', np.zeros(n, np.float32))
    _wait_listed('fast')
    r = daoShm.shm('nodeA:fast')
    for k in range(1, 400):                                   # as fast as it goes
        src.set_data(np.full(n, k, np.float32))
    # the last frame published (not just its first bytes in: a frame is received in place,
    # and published, counter + 1, once whole; as locally, a read during a write tears)
    assert _eventually(lambda: daoNet.keywords(r)['NET_SRC_CNT'] == src.get_counter(), 5.0)
    assert r.get_data()[0] == 399
    for _ in range(50):                                       # every frame read is whole
        v = r.get_data()
        assert v.min() == v.max()
    kw = daoNet.keywords(r)
    assert kw['NET_SRC_CNT'] == src.get_counter()
    assert kw['NET_DROPPED'] >= 0


def test_a_write_on_the_replica_goes_to_the_owner(services):
    src = _source('cmd', np.zeros(4, np.float32))
    _wait_listed('cmd')
    r = daoShm.shm('nodeA:cmd')
    c_src, c_rep = src.get_counter(), r.get_counter()
    r.set_data(np.array([1, 2, 3, 4], np.float32))           # written on "B"
    assert _eventually(lambda: np.array_equal(src.get_data(), [1, 2, 3, 4]))
    assert src.get_counter() == c_src + 1
    time.sleep(0.5)
    assert r.get_counter() == c_rep + 1                       # its echo is not published again
    src.set_data(np.array([5, 6, 7, 8], np.float32))          # and the owner's writes still arrive
    assert _eventually(lambda: np.array_equal(r.get_data(), [5, 6, 7, 8]))


def test_a_recreated_source_reaches_the_replica(services):
    _source('shape', np.zeros((4, 4), np.float32))
    _wait_listed('shape')
    r = daoShm.shm('nodeA:shape')
    assert r.get_data().shape == (4, 4)
    _source('shape', np.ones((2, 8), np.float32))            # recreated: another shape
    assert _eventually(lambda: daoShm.shm(r.image.name.decode()).get_data().shape == (2, 8), 6.0)


def test_the_link_goes_down_and_comes_back(services):
    src = _source('link', np.zeros(8, np.float32))
    _wait_listed('link')
    r = daoShm.shm('nodeA:link')
    assert daoNet.keywords(r)['NET_LINK'] == 1
    _stop(services['A'])
    assert _eventually(lambda: daoNet.keywords(r)['NET_LINK'] == 0, 8.0)
    assert np.array_equal(r.get_data(), np.zeros(8))          # the last value stays
    services['A'] = _start(A, B)
    src.set_data(np.full(8, 3, np.float32))
    assert _eventually(lambda: daoNet.keywords(r)['NET_LINK'] == 1 and r.get_data()[0] == 3, 12.0)


@pytest.mark.skipif(not sys.platform.startswith('linux'), reason='unused replicas are dropped on Linux only')
def test_an_unused_replica_is_dropped_a_kept_one_not(services):
    _source('idle', np.zeros(8, np.float32))
    _source('kept', np.zeros(8, np.float32))
    _wait_listed('idle')
    _wait_listed('kept')
    path = daoNet.want('idle')                                # replicated, nobody maps it
    kept = daoNet.want('kept', keep=True)
    assert os.path.exists(path) and os.path.exists(kept)
    assert _eventually(lambda: not os.path.exists(path), 12.0)
    assert os.path.exists(kept)
    daoNet.release('kept')
    assert not os.path.exists(kept)


def _write_for(src, seconds, hz):
    """Write the source at hz for seconds (values 1, 2, ...); the last value written."""
    k, t0 = 0, time.monotonic()
    while time.monotonic() - t0 < seconds:
        k += 1
        src.set_data(np.full(src.get_data().shape, k, np.float32))
        time.sleep(1.0 / hz)
    return k


def _replica(key):
    return next(r for r in daoNet.status()['replicas'] if r['shm'] == key)


def test_a_replica_receives_25_frames_a_second_by_default(services):
    src = _source('slow', np.zeros(64, np.float32))
    _wait_listed('slow')
    r = daoShm.shm('nodeA:slow')
    c0 = r.get_counter()
    last = _write_for(src, 2.0, 200)                          # 200 Hz on the owner
    got = r.get_counter() - c0
    assert 30 <= got <= 60, got                               # 25 Hz: ~50 in 2 s
    assert _replica('nodeA:slow')['limit_hz'] == 25
    assert _eventually(lambda: r.get_data()[0] == last, 1.0)  # the last frame always arrives
    assert daoNet.keywords(r)['NET_DROPPED'] > 0              # the frames in between: skipped


def test_status_rate_clock_and_age(services):
    """RATE HZ counts frames over >= 1 s (not an average of 1/dt, thrown off by bursts),
    falls to 0 when frames stop; the owner's clock is measured from the heartbeats (one
    machine here: an offset of ~0) and corrects AGE."""
    src = _source('rateck', np.zeros(64, np.float32))
    _wait_listed('rateck')
    r = daoShm.shm('nodeA:rateck')
    _write_for(src, 3.0, 200)                                 # 200 Hz on the owner, 25 Hz limit
    rep = _replica('nodeA:rateck')
    assert 15 <= rep['rate_hz'] <= 30, rep['rate_hz']
    assert rep['clock_offset_us'] is not None                 # a clock reply came (every second)
    assert abs(rep['clock_offset_us']) < 5000, rep['clock_offset_us']
    assert 0 <= rep['age_us'] < 1000000, rep['age_us']
    assert 0 <= daoNet.keywords(r)['NET_AGE_US'] < 1000000
    time.sleep(3.5)                                           # no frame: it does not flow now
    assert _replica('nodeA:rateck')['rate_hz'] == 0.0


def _zstd_built():
    """this daoShmNetd compresses (built with libzstd): it says so when it starts"""
    log = open(os.path.join(B['dir'], 'daoShmNetd.log')).read()
    return 'compression: zstd' in log


def _image(shape, k, rng):
    """a camera-like uint16 frame: a smooth spot that moves with k, read noise"""
    y, x = np.mgrid[:shape[0], :shape[1]]
    spot = 3000 * np.exp(-((x - shape[1] / 2 - k % 20) ** 2 + (y - shape[0] / 2) ** 2) / 200.0)
    return (spot + rng.normal(100, 5, shape)).clip(0, 4095).astype(np.uint16)


def test_compressed_frames_arrive_exact(services):
    """B runs with --compress zc*=zstd: its replicas of zc* receive frames compressed by
    the owner (byte shuffle + zstd), decompressed exactly; other SHMs stay raw."""
    if not _zstd_built():
        pytest.skip('daoShmNetd built without libzstd')
    rng = np.random.default_rng(1)
    src = _source('zcImg', _image((256, 256), 0, rng))
    _wait_listed('zcImg')
    r = daoShm.shm('nodeA:zcImg')
    for k in range(1, 60):                                    # ~2.4 s at 25 Hz
        last = _image((256, 256), k, rng)
        src.set_data(last)
        time.sleep(0.04)
    assert _eventually(lambda: np.array_equal(r.get_data(), last), 2.0)   # the last one, exact
    time.sleep(1.2)
    rep = _replica('nodeA:zcImg')
    assert rep['codec'] == 'zstd'
    assert rep['ratio'] > 1.3, rep['ratio']                   # noisy 12-bit frames: about x2
    assert rep['limit_hz'] == 25 and rep['rate_hz'] <= 30, rep['rate_hz']   # codec= keeps rate=
    src.set_data(last)                                        # and every frame was exact
    assert _eventually(lambda: np.array_equal(r.get_data(), last), 2.0)
    _source('plainImg', np.zeros((64, 64), np.uint16))
    _wait_listed('plainImg')
    daoShm.shm('nodeA:plainImg')
    assert _replica('nodeA:plainImg')['codec'] is None       # not asked: raw


def test_compressed_noise_small_frames_writes_and_shapes(services):
    """What does not compress goes raw (exact all the same), a small frame too; a write on
    a compressed replica reaches its owner; another shape and type is followed."""
    if not _zstd_built():
        pytest.skip('daoShmNetd built without libzstd')
    rng = np.random.default_rng(2)
    noise = _source('zcNoise', rng.random((128, 128)).astype(np.float32))
    small = _source('zcSmall', np.arange(16, dtype=np.float32))
    _wait_listed('zcNoise')
    _wait_listed('zcSmall')
    rn, rs = daoShm.shm('nodeA:zcNoise'), daoShm.shm('nodeA:zcSmall')
    frame = rng.random((128, 128)).astype(np.float32)
    noise.set_data(frame)
    assert _eventually(lambda: np.array_equal(rn.get_data(), frame), 2.0)
    small.set_data(np.arange(16, dtype=np.float32) * 2)
    assert _eventually(lambda: np.array_equal(rs.get_data(), np.arange(16) * 2), 2.0)
    rs.set_data(np.full(16, 7, np.float32))                  # written on "B": raw, to the owner
    assert _eventually(lambda: np.array_equal(small.get_data(), np.full(16, 7)), 2.0)
    _source('zcNoise', np.full((32, 48), 513, np.uint16))   # recreated: another shape and type
    assert _eventually(lambda: daoShm.shm(rn.image.name.decode()).get_data().shape == (32, 48), 6.0)
    rn2 = daoShm.shm(rn.image.name.decode())
    assert _eventually(lambda: np.array_equal(rn2.get_data(), np.full((32, 48), 513)), 3.0)
    assert _replica('nodeA:zcNoise')['codec'] == 'zstd'


def test_the_service_sets_a_rate_per_shm(services):
    """B runs with --rate fastx=0 --rate nodeA:ten*=10 (the fixture)."""
    fast = _source('fastx', np.zeros(64, np.float32))
    ten = _source('tenHz', np.zeros(64, np.float32))
    _wait_listed('fastx')
    _wait_listed('tenHz')
    rf, rt = daoShm.shm('nodeA:fastx'), daoShm.shm('nodeA:tenHz')   # plain opens: no rate asked
    assert _replica('nodeA:fastx')['limit_hz'] == 0
    assert _replica('nodeA:tenHz')['limit_hz'] == 10
    c0 = rf.get_counter()
    _write_for(fast, 1.0, 200)
    assert rf.get_counter() - c0 > 120, rf.get_counter() - c0          # every frame
    c0 = rt.get_counter()
    _write_for(ten, 2.0, 200)
    assert 12 <= rt.get_counter() - c0 <= 26, rt.get_counter() - c0    # ~10 Hz


def test_nowhere_and_no_service_fail_fast(services):
    with pytest.raises(FileNotFoundError):
        daoShm.shm('/tmp/noSuchShmAnywhere.im.shm')
    os.environ['DAO_NET_CONTROL'] = str(_free_port())           # no service there
    try:
        t0 = time.monotonic()
        with pytest.raises(FileNotFoundError):
            daoShm.shm('/tmp/noSuchShmAnywhere.im.shm')
        assert time.monotonic() - t0 < 0.5
    finally:
        os.environ['DAO_NET_CONTROL'] = str(B['control'])


def test_a_restarted_service_takes_its_replicas_over(services):
    src = _source('kept2', np.zeros(4, np.float32))
    _wait_listed('kept2')
    r = daoShm.shm('nodeA:kept2')                             # a program keeps it open
    src.set_data(np.full(4, 1, np.float32))
    assert _eventually(lambda: r.get_data()[0] == 1)
    _stop(services['B'])                                      # the reader's service stops
    path = r.image.name.decode()
    assert os.path.exists(path)                               # mapped: kept, link down
    assert _eventually(lambda: daoNet.keywords(r)['NET_LINK'] == 0, 2.0)
    services['B'] = _start(B, A, B_EXTRA)                     # and starts again
    src.set_data(np.full(4, 2, np.float32))
    assert _eventually(lambda: r.get_data()[0] == 2, 8.0)     # the same open replica: frames again
    assert daoNet.keywords(r)['NET_LINK'] == 1
    assert np.array_equal(daoShm.shm('nodeA:kept2').get_data(), np.full(4, 2))   # a new open too


def test_a_restarted_service_decompresses_its_adopted_replicas(services):
    """The reader's service restarts and adopts the replica it left (a display keeps it
    open): the compressed frames still arrive exact (the byte shuffle undone with the
    replica's element size, which the adopted replica has from its file, not from META)."""
    if not _zstd_built():
        pytest.skip('daoShmNetd built without libzstd')
    rng = np.random.default_rng(3)
    src = _source('zcKept', _image((128, 128), 0, rng))
    _wait_listed('zcKept')
    r = daoShm.shm('nodeA:zcKept')                            # a display keeps it open
    first = _image((128, 128), 1, rng)
    src.set_data(first)
    assert _eventually(lambda: np.array_equal(r.get_data(), first), 3.0)
    _stop(services['B'])                                      # the reader's service restarts:
    services['B'] = _start(B, A, B_EXTRA)                     # it adopts the replica it left
    last = _image((128, 128), 2, rng)
    src.set_data(last)
    assert _eventually(lambda: daoNet.keywords(r)['NET_LINK'] == 1 and np.array_equal(r.get_data(), last), 8.0), \
        'adopted compressed replica: frames not exact'
    assert _replica('nodeA:zcKept')['codec'] == 'zstd'


_WRITER = """
import sys, time, numpy as np, daoShm
s = daoShm.shm(sys.argv[1], np.zeros((32, 32), np.float32)); k = 0
while True:
    k += 1; s.set_data(np.full((32, 32), k, np.float32)); time.sleep(0.01)
"""


def _writer(name):
    """A writer process at 100 Hz, as a real one (it creates the SHM, in place if it exists)."""
    return subprocess.Popen([sys.executable, '-c', _WRITER, f"{A['dir']}/{name}.im.shm"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _frames_in(path, seconds):
    """Frames a new reader process (as reader.py) of `path` (a name) gets in so many seconds."""
    code = ('import sys, time, daoShm\n'
            'r = daoShm.shm(sys.argv[1]); n = 0; t0 = time.monotonic()\n'
            'while time.monotonic() - t0 < float(sys.argv[2]):\n'
            '    n += r.get_data(check=True, timeout=0.5) is not None\n'
            'print(n)\n')
    out = subprocess.run([sys.executable, '-c', code, path, str(seconds)], capture_output=True, text=True,
                         env=dict(os.environ, DAO_NET_CONTROL=str(B['control'])))
    assert out.stdout.strip(), out.stderr[-800:]
    return int(out.stdout.strip().splitlines()[-1])


def test_the_writer_restarts_while_no_one_reads(services):
    """Reader stopped, writer stopped, a reader started first, then the writer: frames."""
    w = _writer('restartW')
    try:
        _wait_listed('restartW')
        path = 'nodeA:restartW'                               # opened by name, as a program does
        assert _frames_in(path, 2) > 20                       # ~25 Hz
        w.kill(); w.wait()                                    # reader gone, then the writer
        time.sleep(1.5)
        assert _frames_in(path, 1.5) <= 1                     # a reader before the writer: nothing new
        w = _writer('restartW')                               # the writer again: the SHM recreated in place
        time.sleep(2.5)
        assert _frames_in(path, 2) > 20
        w.kill(); w.wait()
        time.sleep(1.0)
        w = _writer('restartW')                               # and once more
        time.sleep(2.5)
        assert _frames_in(path, 2) > 20
    finally:
        w.kill()


@pytest.mark.skipif(not sys.platform.startswith('linux'), reason='Linux only: it tells which replicas are mapped')
def test_a_stopped_service_leaves_no_unused_replica(services):
    _source('unused', np.zeros(4, np.float32))
    _wait_listed('unused')
    path = daoNet.want('unused')                              # replicated, nobody maps it
    assert os.path.exists(path)
    _stop(services['B'])
    try:
        assert not os.path.exists(path)                       # no dead replica for a later open
    finally:
        services['B'] = _start(B, A, B_EXTRA)


# --- hostile input: what another machine sends is checked, never trusted -----------
HEADER = struct.Struct('<IHHIIQQqQ2Q')                          # DaoNetHeader, 64 bytes
META = struct.Struct('<256sBBH3IQQ')                             # DaoNetMeta, 288 bytes
MAGIC, VERSION = 0x54454E44, 1


def _header(kind, size, cnt=0):
    return HEADER.pack(MAGIC, VERSION, kind, 0, 0, cnt, 0, 0, size, 0, 0)


def _send_quietly(port, data, wait=0.2):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=2) as c:
            c.sendall(data)
            time.sleep(wait)
    except OSError:
        pass                                                  # closed on us: what we want


def _alive_and_working(name):
    assert daoNet.running(A['control']) and daoNet.running(B['control'])
    src = _source(name, np.zeros(4, np.float32))
    _wait_listed(name)
    r = daoShm.shm(daoNet.want(f'nodeA:{name}'))
    src.set_data(np.full(4, 3, np.float32))
    assert _eventually(lambda: r.get_data()[0] == 3)


def test_garbage_on_the_data_port_is_refused(services):
    _source('target', np.zeros(16, np.float32))
    _wait_listed('target')
    port = A['port']
    _send_quietly(port, os.urandom(4096))                     # noise
    _send_quietly(port, b'X' * 100000)                        # a line without end
    _send_quietly(port, b'SUBSCRIBE noSuchShm nodeX\n')
    sub = b'SUBSCRIBE target nodeX rate=nan\n'                # then broken messages
    _send_quietly(port, sub + b'\0' * 64)                     # bad magic
    _send_quietly(port, sub + _header(4, 1 << 40))           # a WRITE of 1 TB
    _send_quietly(port, sub + _header(4, 8) + b'12345678')    # a WRITE of the wrong size
    _send_quietly(port, sub + _header(3, 1000) + os.urandom(1000))   # a heartbeat with payload
    many = []
    try:                                                      # more connections than allowed
        for _ in range(600):
            many.append(socket.create_connection(('127.0.0.1', port), timeout=2))
    except OSError:
        pass
    finally:
        for c in many:
            c.close()
    time.sleep(0.5)
    _alive_and_working('afterGarbage')


def _fake_owner(answers):
    """A data port answering CATALOG with answers['catalog'] (lines) and SUBSCRIBE with
    answers['stream'] (bytes, after OK); its port."""
    srv = socket.socket()
    srv.bind(('127.0.0.1', 0))
    srv.listen(16)
    srv.settimeout(0.5)
    stop = []

    def serve():
        while not stop:
            try:
                c, _ = srv.accept()
            except OSError:
                continue
            with c:
                c.settimeout(2)
                try:
                    line = c.makefile('rb').readline()
                    if line.startswith(b'CATALOG'):
                        c.sendall(answers['catalog'])
                    elif line.startswith(b'SUBSCRIBE'):
                        c.sendall(b'OK\n' + answers['stream'])
                        time.sleep(0.5)
                except OSError:
                    pass
        srv.close()

    import threading
    threading.Thread(target=serve, daemon=True).start()
    return srv.getsockname()[1], stop


def _announce(node, port):
    """A beacon to B, as a machine of the domain would send it."""
    msg = f'DAONET 1 domain={DOMAIN} node={node} port={port} catalog=1'.encode()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
        u.sendto(msg, ('127.0.0.1', B['port'] + 5))


def test_a_lying_owner_cannot_make_a_replica_overflow(services):
    def meta(nelement, sizes=(4, 1, 1), naxis=1, atype=9, elsize=4):
        return _header(1, META.size) + META.pack(b'bad', naxis, atype, 0, *sizes, nelement, elsize)
    cases = {
        'more': meta(1 << 20),                                # nelement > the shape: an overflow
        'huge': meta(1 << 40, sizes=(1 << 20, 1 << 20, 1)) ,  # beyond any memory
        'type': meta(4, atype=99, elsize=0),                  # an unknown type
        'axes': meta(4, naxis=7),
        'zero': meta(0, sizes=(0, 1, 1)),
        'frame': meta(4) + _header(2, 1 << 20) + b'\0' * 4096,  # a frame larger than the SHM
    }
    for i, (case, stream) in enumerate(cases.items()):
        catalog = f'NODE evil{i} 1 {DOMAIN}\nSHM bad 1 4 1 1 9 0 1 0\nEND\n'.encode()
        port, stop = _fake_owner({'catalog': catalog, 'stream': stream})
        try:
            _announce(f'evil{i}', port)
            assert _eventually(lambda: any(x['node'] == f'evil{i}' for x in daoNet.ls()), 5.0), case
            with pytest.raises(daoNet.ServiceError):
                daoNet.want(f'evil{i}:bad', timeout=1.5)
        finally:
            stop.append(1)
        assert daoNet.running(B['control']), case
    big = f'NODE evilList 1 {DOMAIN}\n'.encode() + b'SHM x 1 1 1 1 9 0 1 0\n' * 150000 + b'END\n'
    port, stop = _fake_owner({'catalog': big, 'stream': b''})  # a catalog without end: capped
    try:
        _announce('evilList', port)
        time.sleep(3)
    finally:
        stop.append(1)
    _alive_and_working('afterLiar')


def _free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]
