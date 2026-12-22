#!/usr/bin/env python3

'''
Read/Write access to SHM. Tjhe old interface is still available as shmOld object if needed
'''
import os, sys, struct
import tempfile
import numpy as np
# import astropy.io.fits as pf
import time
from threading import Thread
from threading import Event
import zmq
import datetime

#
# ctypes interface for dao
#
import ctypes
import logging
import weakref
import daoLog
# Load the shared library

# Windows has no /tmp: its temporary folder (a waf install sets daolog.txt below)
logFile = os.path.join(tempfile.gettempdir(), "daolog.txt") if sys.platform == "win32" else "/tmp/daolog.txt"
# pip install daobase: the libdao of that install, next to this file (daobase/)
_pipLib = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'daobase',
                       {'darwin': 'libdao.dylib', 'win32': 'dao.dll'}.get(sys.platform, 'libdao.so'))
if os.path.isfile(_pipLib):
    daoLib = ctypes.WinDLL(_pipLib) if sys.platform == "win32" else ctypes.CDLL(_pipLib)
    # libdao starts daoGpuShmd (GPU SHMs) from PATH: add the bin/ of this
    # environment, where pip put it, for a python run without activating it
    import sysconfig
    _pipBin = sysconfig.get_path('scripts')
    if _pipBin and _pipBin not in os.environ.get('PATH', '').split(os.pathsep):
        os.environ['PATH'] = os.environ.get('PATH', '') + os.pathsep + _pipBin
elif sys.platform == "linux" or sys.platform == "linux2":
    daoLib = ctypes.CDLL('libdao.so')
elif sys.platform == "darwin":
    daoroot = os.getenv('DAOROOT')
    daoLib = ctypes.CDLL(daoroot +'/lib/libdao.dylib')
elif sys.platform == "win32":
    # TODO - Add proper path
    daoLibPath = os.path.join(os.getenv('DAOROOT'), 'lib', 'dao-0.dll')
    daoLib = ctypes.WinDLL(daoLibPath)
    logFile = "daolog.txt"
else:
    raise Exception("Unsupported platform")

# Add function prototype for daoSetLogLevel
daoLib.daoSetLogLevel.argtypes = [ctypes.c_int]
daoLib.daoSetLogLevel.restype = None

# Network SHMs (daoNet.h): an SHM of another machine, made local by daoShmNetd
try:
    daoLib.daoNetResolve.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_int]
    daoLib.daoNetResolve.restype = ctypes.c_int
except AttributeError:                         # a libdao older than the network SHMs
    pass


def net_resolve(name, timeout_ms=0):
    """The local path of an SHM of another machine, once daoShmNetd holds its data
    (a replica with the same name), or None -- quickly when no service runs.
    name: a path, a bare name, or either prefixed by its machine ("rtc1:dm1Cmd")."""
    if not hasattr(daoLib, 'daoNetResolve') or not name:
        return None
    out = ctypes.create_string_buffer(1024)
    if daoLib.daoNetResolve(name.encode('utf-8'), out, len(out), int(timeout_ms)) != 0:
        return None
    return out.value.decode('utf-8')

# Add function prototype for daoGetLogLevel
daoLib.daoGetLogLevel.argtypes = []
daoLib.daoGetLogLevel.restype = ctypes.c_int

# Following a SHM recreated by a restart (daoShmIsStale / daoShmReattach in dao.c).
# Only readers that ask for it are affected: see shm.reattach() and reattach_all().
daoLib.daoShmIsStale.restype = ctypes.c_int
daoLib.daoShmReattach.restype = ctypes.c_int8
_attached = weakref.WeakSet()   # every shm attached to an existing file (readers)
daoLib.daoShmAutoReattachDefault.restype = ctypes.c_int
# off unless DAO_SHM_AUTO_REATTACH=1, or set_auto_reattach_default(True) in this process.
# The variable is for this process only: read, then removed from its environment, so
# the processes it starts (a pipeline, real-time code, tmux) never get it. A launcher
# sets it on the GUIs it starts; nothing they start in turn is affected.
_AUTO_REATTACH_DEFAULT = daoLib.daoShmAutoReattachDefault() != 0
os.environ.pop('DAO_SHM_AUTO_REATTACH', None)

def setLogLevel(logLevel):
    """Set the log level for the DAO library.
    
    Args:
        logLevel (int): The log level to set (0-4)
    """
    daoLib.daoSetLogLevel(logLevel)

def getLogLevel():
    """Get the current log level for the DAO library.
    
    Returns:
        int: The current log level (0-4)
    """
    return daoLib.daoGetLogLevel()

logging.TRACE = 5
logging.addLevelName(logging.TRACE, "TRACE")


ip = '127.0.0.1'
port = 5558
addr=f"tcp://{ip}:{port}"
logger = daoLog.daoLog(__name__, filename=logFile)
log = logging.getLogger(__name__)

def struct2Dict(structure):
    result = {}
    for field in structure._fields_:
        field_name = field[0]
        field_value = getattr(structure, field_name)
        
        if isinstance(field_value, ctypes.Array):
            # Convert array to a list
            field_value = list(field_value)
            
        result[field_name] = field_value
        
    return result

def make_timespec(seconds_float):
    sec = int(seconds_float)
    nsec = int((seconds_float - sec) * 1e9)
    return timespec(tv_sec=sec, tv_nsec=nsec)

def make_timespec_from_now(timeout_seconds):
    """
    Returns an absolute timespec 'now + timeout_seconds' for use with sem_timedwait.
    Works with CLOCK_REALTIME behavior.
    """
    now = time.time()
    future = now + timeout_seconds

    tv_sec = int(future)
    tv_nsec = int((future - tv_sec) * 1e9)

    return timespec(tv_sec=tv_sec, tv_nsec=tv_nsec)
class Complex64(ctypes.Structure):
    _fields_ = [("real", ctypes.c_float), ("imag", ctypes.c_float)]

class Complex128(ctypes.Structure):
    _fields_ = [("real", ctypes.c_double), ("imag", ctypes.c_double)]

def npType2CtypesType(npArray):
    npType = npArray.dtype.type
    ctypesType = {
        np.int8: ctypes.c_int8,
        np.uint8: ctypes.c_uint8,
        np.int16: ctypes.c_int16,
        np.uint16: ctypes.c_uint16,
        np.int32: ctypes.c_int32,
        np.uint32: ctypes.c_uint32,
        np.int64: ctypes.c_int64,
        np.uint64: ctypes.c_uint64,
        np.float32: ctypes.c_float,
        np.float64: ctypes.c_double,
        np.complex64: Complex64,
        np.complex128: Complex128
    }.get(npType)

    return ctypesType

def npType2DaoType(npArray):
    npType = npArray.dtype.type
    daoType = {
        np.uint8: 1,
        np.int8: 2,
        np.uint16: 3,
        np.int16: 4,
        np.uint32: 5,
        np.int32: 6,
        np.uint64: 7,
        np.int64: 8,
        np.float32: 9,
        np.float64: 10,
        np.complex64: 11,
        np.complex128: 12
    }.get(npType)

    return daoType

def daoType2NpType(daoType):
    npType = {
        1: np.uint8,
        2: np.int8,
        3: np.uint16,
        4: np.int16,
        5: np.uint32,
        6: np.int32,
        7: np.uint64,
        8: np.int64,
        9: np.float32,
        10: np.float64,
        11: np.complex64,
        12: np.complex128
    }.get(daoType)

    return npType

def daoType2CtypesType(daoType):
    ctypesType = {
        1: ctypes.c_uint8,
        2: ctypes.c_int8,
        3: ctypes.c_uint16,
        4: ctypes.c_int16,
        5: ctypes.c_uint32,
        6: ctypes.c_int32,
        7: ctypes.c_uint64,
        8: ctypes.c_int64,
        9: ctypes.c_float,
        10: ctypes.c_double,
        11: Complex64,
        12: Complex128
    }.get(daoType)

    return ctypesType

# Must match dao.h: size of the SHM name fields, and the SHM layout it describes
DAO_SHM_NAME_LEN = 256
DAO_SHM_MAGIC = 0x4D485344
DAO_SHM_LAYOUT_VERSION = 4 if sys.platform == 'darwin' else 3   # macOS: 16 semaphore counters; 3/4: packet table
DAO_PART_MAX = 2024                 # packets per frame (md.lastNbArray, daoShmSetDataPart)
DAO_PART_WAITER = 1 << 63           # set in md.lastNbArray[k] while a reader sleeps in wait_part
IMAGE_NB_SEMAPHORE = 16                                          # semaphores per SHM (dao.h)

# Define the struct timespec structure
class timespec(ctypes.Structure):
    _fields_ = [
        ('tv_sec', ctypes.c_int64),
        ('tv_nsec', ctypes.c_int64)
    ]

class TIMESPECFIXED(ctypes.Structure):
    _fields_ = [
        ('firstlong', ctypes.c_int64),
        ('secondlong', ctypes.c_int64)
    ]

class IMAGE_KEYWORD(ctypes.Structure):
    _fields_ = [
        ("name", ctypes.c_char * 16),
        ("type", ctypes.c_char),
        ("value", ctypes.c_double),  # Use the largest data type to accommodate all possible values
        ("comment", ctypes.c_char * 80)
    ]

# Define the IMAGE_METADATA structure
if sys.platform == "darwin":
    # Define the IMAGE_METADATA structure
    class IMAGE_METADATA(ctypes.Structure):
        class ATIME(ctypes.Union):
            _fields_ = [
                ("ts", timespec),
                ("tsfixed", TIMESPECFIXED)
            ]

        _fields_ = [
            ("magic", ctypes.c_uint32),          # DAO_SHM_MAGIC
            ("layout", ctypes.c_uint32),         # DAO_SHM_LAYOUT_VERSION
            ("name", ctypes.c_char * DAO_SHM_NAME_LEN),
            ("naxis", ctypes.c_uint8),
            ("size", ctypes.c_uint32 * 3),
            ("nelement", ctypes.c_uint64),
            ("atype", ctypes.c_uint8),
            ("creation_time", ctypes.c_double),
            ("last_access", ctypes.c_double),
            ("atime", ATIME),
            ("shared", ctypes.c_uint8),
            ("status", ctypes.c_uint8),
            ("logflag", ctypes.c_uint8),
            ("sem", ctypes.c_uint16),
            ("cnt0", ctypes.c_uint64),
            ("cnt1", ctypes.c_uint64),
            ("cnt2", ctypes.c_uint64),
            ("write", ctypes.c_uint8),
            ("NBkw", ctypes.c_uint16),
            ("lastPos", ctypes.c_uint32),
            ("lastNb", ctypes.c_uint32),
            ("packetNb", ctypes.c_uint32),
            ("packetTotal", ctypes.c_uint32),
            ("lastNbArray", ctypes.c_uint64 * DAO_PART_MAX),
            ("semCounter", ctypes.c_uint32 * IMAGE_NB_SEMAPHORE),
            ("semLogCounter", ctypes.c_uint32),
            ("fifo_size", ctypes.c_uint32),
            ("fifo_last_written", ctypes.c_uint32),
            # GPU payload (daoShmCreateGpu), see dao.h
            ("gpu_magic", ctypes.c_uint32),
            ("gpu_device", ctypes.c_int32),
            ("gpu_uuid", ctypes.c_uint8 * 16),
            ("gpu_flags", ctypes.c_uint32),
            ("gpu_size", ctypes.c_uint64),
            ("gpu_id", ctypes.c_uint64),
            # packet table (daoShmSetPartLayout), see dao.h
            ("partCount", ctypes.c_uint32),
            ("partStart", ctypes.c_uint32 * (DAO_PART_MAX + 1))
        ]
else:
    # Define the IMAGE_METADATA structure
    class IMAGE_METADATA(ctypes.Structure):
        class ATIME(ctypes.Union):
            _fields_ = [
                ("ts", timespec),
                ("tsfixed", TIMESPECFIXED)
            ]

        _fields_ = [
            ("magic", ctypes.c_uint32),          # DAO_SHM_MAGIC
            ("layout", ctypes.c_uint32),         # DAO_SHM_LAYOUT_VERSION
            ("name", ctypes.c_char * DAO_SHM_NAME_LEN),
            ("naxis", ctypes.c_uint8),
            ("size", ctypes.c_uint32 * 3),
            ("nelement", ctypes.c_uint64),
            ("atype", ctypes.c_uint8),
            ("creation_time", ctypes.c_double),
            ("last_access", ctypes.c_double),
            ("atime", ATIME),
            ("shared", ctypes.c_uint8),
            ("status", ctypes.c_uint8),
            ("logflag", ctypes.c_uint8),
            ("sem", ctypes.c_uint16),
            ("cnt0", ctypes.c_uint64),
            ("cnt1", ctypes.c_uint64),
            ("cnt2", ctypes.c_uint64),
            ("write", ctypes.c_uint8),
            ("NBkw", ctypes.c_uint16),
            ("lastPos", ctypes.c_uint32),
            ("lastNb", ctypes.c_uint32),
            ("packetNb", ctypes.c_uint32),
            ("packetTotal", ctypes.c_uint32),
            ("lastNbArray", ctypes.c_uint64 * DAO_PART_MAX),
            ("fifo_size", ctypes.c_uint32),
            ("fifo_last_written", ctypes.c_uint32),
            # GPU payload (daoShmCreateGpu), see dao.h
            ("gpu_magic", ctypes.c_uint32),
            ("gpu_device", ctypes.c_int32),
            ("gpu_uuid", ctypes.c_uint8 * 16),
            ("gpu_flags", ctypes.c_uint32),
            ("gpu_size", ctypes.c_uint64),
            ("gpu_id", ctypes.c_uint64),
            # packet table (daoShmSetPartLayout), see dao.h
            ("partCount", ctypes.c_uint32),
            ("partStart", ctypes.c_uint32 * (DAO_PART_MAX + 1))
        ]
    

if sys.platform == "win32":
    # Define the IMAGE structure
    class IMAGE(ctypes.Structure):
    #    # Define the nested structure for the 'array' union
    #    class ArrayUnion(ctypes.Union):
    #        _fields_ = [
    #            ('UI8', ctypes.POINTER(ctypes.c_uint8)),
    #            ('SI8', ctypes.POINTER(ctypes.c_int8)),
    #            ('UI16', ctypes.POINTER(ctypes.c_uint16)),
    #            ('SI16', ctypes.POINTER(ctypes.c_int16)),
    #            ('UI32', ctypes.POINTER(ctypes.c_uint32)),
    #            ('SI32', ctypes.POINTER(ctypes.c_int32)),
    #            ('UI64', ctypes.POINTER(ctypes.c_uint64)),
    #            ('SI64', ctypes.POINTER(ctypes.c_int64)),
    #            ('F', ctypes.POINTER(ctypes.c_float)),
    #            ('D', ctypes.POINTER(ctypes.c_double)),
    #            # Add more fields for other data types if needed
    #        ]
            
        _fields_ = [
            ('name', ctypes.c_char * DAO_SHM_NAME_LEN),
            ('used', ctypes.c_uint8),
            ('shmfd', ctypes.POINTER(ctypes.c_void_p)),
            ('memsize', ctypes.c_uint64),
            ('semlog', ctypes.POINTER(ctypes.c_void_p)),
            ('md', ctypes.POINTER(IMAGE_METADATA)),
    #        ('_pad', ctypes.c_uint64),  # Pad to align to 8-byte boundary
            ('array', ctypes.c_void_p),
            ('semptr', ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))),
            ('kw', ctypes.POINTER(IMAGE_KEYWORD)),
            ('semReadPID', ctypes.POINTER(ctypes.c_int32)),
            ('semWritePID', ctypes.POINTER(ctypes.c_int32)),
            ('shmfm', ctypes.POINTER(ctypes.c_void_p)),
            ('fifo_last_read', ctypes.c_uint32),
            ('fifo_last_read_cnt0', ctypes.c_uint64),
            # GPU SHM: device pointer of the payload, private GPU state
            ('d_array', ctypes.c_void_p),
            ('gpu', ctypes.c_void_p)
        ]
else:
    # Define the IMAGE structure
    class IMAGE(ctypes.Structure):
    #    # Define the nested structure for the 'array' union
    #    class ArrayUnion(ctypes.Union):
    #        _fields_ = [
    #            ('UI8', ctypes.POINTER(ctypes.c_uint8)),
    #            ('SI8', ctypes.POINTER(ctypes.c_int8)),
    #            ('UI16', ctypes.POINTER(ctypes.c_uint16)),
    #            ('SI16', ctypes.POINTER(ctypes.c_int16)),
    #            ('UI32', ctypes.POINTER(ctypes.c_uint32)),
    #            ('SI32', ctypes.POINTER(ctypes.c_int32)),
    #            ('UI64', ctypes.POINTER(ctypes.c_uint64)),
    #            ('SI64', ctypes.POINTER(ctypes.c_int64)),
    #            ('F', ctypes.POINTER(ctypes.c_float)),
    #            ('D', ctypes.POINTER(ctypes.c_double)),
    #            # Add more fields for other data types if needed
    #        ]
            
        _fields_ = [
            ('name', ctypes.c_char * DAO_SHM_NAME_LEN),
            ('used', ctypes.c_uint8),
            ('shmfd', ctypes.c_int32),
            ('memsize', ctypes.c_uint64),
            ('semlog', ctypes.POINTER(ctypes.c_void_p)),
            ('md', ctypes.POINTER(IMAGE_METADATA)),
    #        ('_pad', ctypes.c_uint64),  # Pad to align to 8-byte boundary
            ('array', ctypes.c_void_p),
            ('semptr', ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))),
            ('kw', ctypes.POINTER(IMAGE_KEYWORD)),
            ('semReadPID', ctypes.POINTER(ctypes.c_int32)),
            ('semWritePID', ctypes.POINTER(ctypes.c_int32)),
            ('fifo_last_read', ctypes.c_uint32),
            ('fifo_last_read_cnt0', ctypes.c_uint64),
            # GPU SHM: device pointer of the payload, private GPU state
            ('d_array', ctypes.c_void_p),
            ('gpu', ctypes.c_void_p)
        ]

class DAO_SHM_INFO(ctypes.Structure):
    """dao.h DAO_SHM_INFO: what an SHM file holds, read by daoShmInfo."""
    _fields_ = [
        ("name", ctypes.c_char * DAO_SHM_NAME_LEN),
        ("naxis", ctypes.c_uint8),
        ("atype", ctypes.c_uint8),
        ("write", ctypes.c_uint8),
        ("gpu", ctypes.c_uint8),
        ("size", ctypes.c_uint32 * 3),
        ("nelement", ctypes.c_uint64),
        ("fifo_size", ctypes.c_uint32),
        ("fifo_last_written", ctypes.c_uint32),
        ("cnt0", ctypes.c_uint64),
        ("cnt1", ctypes.c_uint64),
        ("cnt2", ctypes.c_uint64),
        ("atime_ns", ctypes.c_int64),
        ("creation_time", ctypes.c_double),
        ("nsem", ctypes.c_uint16),
        ("nbkw", ctypes.c_uint16),
        ("layout", ctypes.c_uint32),
        ("gpu_flags", ctypes.c_uint32),
        ("gpu_device", ctypes.c_int32),
        ("gpu_size", ctypes.c_uint64),
        ("file_size", ctypes.c_uint64),
        ("part_count", ctypes.c_uint32),
    ]

daoLib.daoShmInfo.argtypes = [ctypes.c_char_p, ctypes.POINTER(DAO_SHM_INFO)]
daoLib.daoShmInfo.restype = ctypes.c_int8

def shm_info(path):
    """What the SHM file at path holds, read from its header without opening it (no
    mapping, no semaphore, no GPU attach, nothing written): a dict with name, shape,
    dtype (numpy), naxis, atype, nelement, fifo_size, fifo_last_written, cnt0, cnt1,
    cnt2 (of the newest frame), atime_ns, creation_time, write, gpu, gpu_flags,
    gpu_device, gpu_size, nsem, nbkw, layout, file_size, part_count. Two calls give the update
    rate (cnt0). None if the file is absent, still being created, or not a dao SHM.

    Example: [(p, dao.shm_info(p)["shape"]) for p in glob.glob("/tmp/*.im.shm")]"""
    info = DAO_SHM_INFO()
    if daoLib.daoShmInfo(str(path).encode('utf-8'), ctypes.byref(info)) != 0:
        return None
    d = {f: getattr(info, f) for f, _ in DAO_SHM_INFO._fields_}
    d['name'] = info.name.decode('utf-8', 'replace')
    d['size'] = list(info.size)
    d['shape'] = tuple(int(n) for n in info.size[:info.naxis])
    d['dtype'] = daoType2NpType(info.atype)
    d['write'] = bool(info.write)
    d['gpu'] = bool(info.gpu)
    return d

class shm:
    DAO_SUCCESS = 0
    DAO_ERROR = 1
    DAO_TIMEOUT = -1
    DAO_OVERWRITE = -2
    DAO_NOTREADY = -3

    def __init__(self, fname=None, data=None, nbkw=0, pubPort=5555, subPort=5555, subHost='localhost', logLevel=0, depth=1,
                 gpu=None, mirror=True, auto_reattach=None):
        # auto_reattach: a SHM attached by path (dao.shm(path), not created here)
        #      follows a SHM recreated by a pipeline restart: get_data, set_data,
        #      get_meta_data/get_counter, get_history, get_data_next check at most
        #      once per second (~40 ns per call otherwise, see reattach()).
        #      None (default): off, unless set_auto_reattach_default(True) was
        #      called in this process or DAO_SHM_AUTO_REATTACH=1. A SHM created
        #      here (data given), i.e. the writer that makes it, never does.
        if auto_reattach is None:
            auto_reattach = _AUTO_REATTACH_DEFAULT
        self.generation = 0             # bumped by each reattach(): drop caches made from the old SHM
        self._auto_reattach = bool(auto_reattach) and data is None
        self._next_stale_check = 0.0
        # gpu: CUDA device index to create a GPU SHM (payload on the GPU, see
        #      daoShmCreateGpu); only used with data. mirror: keep the /tmp host
        #      copy current, so CPU readers and tools keep working.
        # int8_t daoShmCreate1D(const char *name, uint32_t nbVal, IMAGE **image);
        self.daoShmCreate1D = daoLib.daoShmCreate1D
        self.daoShmCreate1D.argtypes = [
            ctypes.c_char_p,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.POINTER(IMAGE))
        ]
        self.daoShmCreate1D.restype = ctypes.c_int8

        # set the log level
        setLogLevel(logLevel)

        # int8_t daoShmOpen(const char *name, IMAGE *image);
        self.daoShmOpen = daoLib.daoShmOpen
        self.daoShmOpen.argtypes = [
            ctypes.c_char_p,
            ctypes.POINTER(IMAGE)
        ]
        self.daoShmOpen.restype = ctypes.c_int8

        # int8_t daoShmSetData(IMAGE *image, void *im, uint32_t nbVal);
        self.daoShmSetData = daoLib.daoShmSetData
        self.daoShmSetData.argtypes = [
            ctypes.POINTER(IMAGE),
            ctypes.c_void_p,
            ctypes.c_uint32
        ]
        self.daoShmSetData.restype = ctypes.c_int8

        # int8_t daoShmSetDataQuiet(IMAGE *image, void *im, uint32_t nbVal);
        self.daoShmSetDataQuiet = daoLib.daoShmSetDataQuiet
        self.daoShmSetDataQuiet.argtypes = [
            ctypes.POINTER(IMAGE),
            ctypes.c_void_p,
            ctypes.c_uint32
        ]
        self.daoShmSetDataQuiet.restype = ctypes.c_int8

        # int8_t daoShmSetDataPart(IMAGE *image, char *im, uint32_t nbVal, uint32_t position,
        #                          uint16_t packetId, uint16_t packetTotal, uint64_t frameNumber);
        self.daoShmSetDataPart = daoLib.daoShmSetDataPart
        self.daoShmSetDataPart.argtypes = [
            ctypes.POINTER(IMAGE),
            ctypes.POINTER(ctypes.c_char),
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint16,
            ctypes.c_uint16,
            ctypes.c_uint64
        ]
        self.daoShmSetDataPart.restype = ctypes.c_int8

        # int8_t daoShmSetDataPartFinalize(IMAGE *image);
        self.daoShmSetDataPartFinalize = daoLib.daoShmSetDataPartFinalize
        self.daoShmSetDataPartFinalize.argtypes = [ctypes.POINTER(IMAGE)]
        self.daoShmSetDataPartFinalize.restype = ctypes.c_int8

        # int8_t daoShmWaitPart(IMAGE *image, uint64_t frameNumber, uint16_t packetId,
        #                       const struct timespec *timeout, int64_t spin_ns, void **segment_ptr);
        self.daoShmWaitPart = daoLib.daoShmWaitPart
        self.daoShmWaitPart.argtypes = [
            ctypes.POINTER(IMAGE),
            ctypes.c_uint64,
            ctypes.c_uint16,
            ctypes.POINTER(timespec),
            ctypes.c_int64,
            ctypes.POINTER(ctypes.c_void_p)
        ]
        self.daoShmWaitPart.restype = ctypes.c_int8

        # int8_t daoShmCheckPart(IMAGE *image, uint64_t frameNumber, uint16_t packetId, void **segment_ptr);
        self.daoShmCheckPart = daoLib.daoShmCheckPart
        self.daoShmCheckPart.argtypes = [
            ctypes.POINTER(IMAGE),
            ctypes.c_uint64,
            ctypes.c_uint16,
            ctypes.POINTER(ctypes.c_void_p)
        ]
        self.daoShmCheckPart.restype = ctypes.c_int8

        # in-place writes: the frame being written, then announce each packet
        self.daoShmWriteFrame = daoLib.daoShmWriteFrame
        self.daoShmWriteFrame.argtypes = [ctypes.POINTER(IMAGE)]
        self.daoShmWriteFrame.restype = ctypes.c_void_p
        self.daoShmAnnouncePart = daoLib.daoShmAnnouncePart
        self.daoShmAnnouncePart.argtypes = [ctypes.POINTER(IMAGE), ctypes.c_uint16, ctypes.c_uint64]
        self.daoShmAnnouncePart.restype = ctypes.c_int8

        # packet table (where each packet of a frame is)
        self.daoShmSetPartLayout = daoLib.daoShmSetPartLayout
        self.daoShmSetPartLayout.argtypes = [ctypes.POINTER(IMAGE), ctypes.POINTER(ctypes.c_uint32),
                                             ctypes.c_uint32]
        self.daoShmSetPartLayout.restype = ctypes.c_int8
        self.daoShmSetPartLayoutUniform = daoLib.daoShmSetPartLayoutUniform
        self.daoShmSetPartLayoutUniform.argtypes = [ctypes.POINTER(IMAGE), ctypes.c_uint32, ctypes.c_uint32]
        self.daoShmSetPartLayoutUniform.restype = ctypes.c_int8
        self.daoShmGetPartRange = daoLib.daoShmGetPartRange
        self.daoShmGetPartRange.argtypes = [ctypes.POINTER(IMAGE), ctypes.c_uint16,
                                            ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32)]
        self.daoShmGetPartRange.restype = ctypes.c_int8


        # int8_t daoShmCreateFifo(IMAGE *image, const char *name, long naxis, uint32_t *size,
        #                         uint8_t atype, int shared, int NBkw, uint32_t fifo_size);
        self.daoShmCreateFifo = daoLib.daoShmCreateFifo
        self.daoShmCreateFifo.argtypes = [
            ctypes.POINTER(IMAGE),
            ctypes.c_char_p,
            ctypes.c_long,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.c_uint8,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint32
        ]
        self.daoShmCreateFifo.restype = ctypes.c_int8

        # int8_t daoShmCreate(IMAGE *image, const char *name, long naxis, uint32_t *size,
        #                     uint8_t atype, int shared, int NBkw);
        self.daoShmCreate = daoLib.daoShmCreate
        self.daoShmCreate.argtypes = [
            ctypes.POINTER(IMAGE),
            ctypes.c_char_p,
            ctypes.c_long,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.c_uint8,
            ctypes.c_int,
            ctypes.c_int
        ]
        self.daoShmCreate.restype = ctypes.c_int8

        # int8_t daoShmCombine(IMAGE **imageCube, IMAGE *image, int nbChannel, int nbVal);
        self.daoShmCombine = daoLib.daoShmCombine
        self.daoShmCombine.argtypes = [
            ctypes.POINTER(ctypes.POINTER(IMAGE)),
            ctypes.POINTER(IMAGE),
            ctypes.c_int,
            ctypes.c_int
        ]
        self.daoShmCombine.restype = ctypes.c_int8

        # uint64_t daoShmGetCounter(IMAGE *image);
        self.daoShmGetCounter = daoLib.daoShmGetCounter
        self.daoShmGetCounter.argtypes = [ctypes.POINTER(IMAGE)]
        self.daoShmGetCounter.restype = ctypes.c_uint64

        self.daoShmWaitSem = daoLib.daoShmWaitSem
        self.daoShmWaitSem.argtypes = [
            ctypes.POINTER(IMAGE),
            ctypes.c_int32
        ]
        self.daoShmWaitSem.restype = ctypes.c_int8

        self.daoShmWaitSemTimeout = daoLib.daoShmWaitSemTimeout
        self.daoShmWaitSemTimeout.argtypes = [
            ctypes.POINTER(IMAGE),
            ctypes.c_int32,
            ctypes.POINTER(timespec)
        ]
        self.daoShmWaitSemTimeout.restype = ctypes.c_int8

        # this handle's own semaphore (dao.h, DAO_SEM_AUTO)
        self.daoShmClaimSem = daoLib.daoShmClaimSem
        self.daoShmClaimSem.argtypes = [ctypes.POINTER(IMAGE)]
        self.daoShmClaimSem.restype = ctypes.c_int32

        self.daoShmSemInUse = daoLib.daoShmSemInUse
        self.daoShmSemInUse.argtypes = [ctypes.POINTER(IMAGE), ctypes.c_int32]
        self.daoShmSemInUse.restype = ctypes.c_int8

        self.daoShmReleaseSem = daoLib.daoShmReleaseSem
        self.daoShmReleaseSem.argtypes = [ctypes.POINTER(IMAGE)]
        self.daoShmReleaseSem.restype = ctypes.c_int8

        self.daoShmWaitCounter = daoLib.daoShmWaitCounter
        self.daoShmWaitCounter.argtypes = [ctypes.POINTER(IMAGE)]
        self.daoShmWaitCounter.restype = ctypes.c_int8

        # FIFO functions
        self.daoShmGetDataNext = daoLib.daoShmGetDataNext
        self.daoShmGetDataNext.argtypes = [ctypes.POINTER(IMAGE), ctypes.POINTER(ctypes.c_void_p),\
                                              ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint64)]
        self.daoShmGetDataNext.restype = ctypes.c_int8

        self.daoShmWaitData = daoLib.daoShmWaitData
        self.daoShmWaitData.argtypes = [ctypes.POINTER(IMAGE)]
        self.daoShmWaitData.restype = ctypes.c_int8

        self.daoShmGetDataAt = daoLib.daoShmGetDataAt
        self.daoShmGetDataAt.argtypes = [ctypes.POINTER(IMAGE), ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint32]
        self.daoShmGetDataAt.restype = ctypes.c_int8

        self.daoShmGetData = daoLib.daoShmGetData
        self.daoShmGetData.argtypes = [ctypes.POINTER(IMAGE), ctypes.POINTER(ctypes.c_void_p),\
                                              ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint64)]
        self.daoShmGetData.restype = ctypes.c_int8

        self.daoShmCheckOverwrite = daoLib.daoShmCheckOverwrite
        self.daoShmCheckOverwrite.argtypes = [ctypes.POINTER(IMAGE)]
        self.daoShmCheckOverwrite.restype = ctypes.c_int8

        self.daoShmResetReadTail = daoLib.daoShmResetReadTail
        self.daoShmResetReadTail.argtypes = [ctypes.POINTER(IMAGE), ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint64)]
        self.daoShmResetReadTail.restype = ctypes.c_int8

        # int8_t daoShmClose(IMAGE *image);
        self.daoShmClose = daoLib.daoShmClose
        self.daoShmClose.argtypes = [ctypes.POINTER(IMAGE)]
        self.daoShmClose.restype = ctypes.c_int8

        # GPU SHMs (daoGpu.c)
        self.daoShmCreateGpu = daoLib.daoShmCreateGpu
        self.daoShmCreateGpu.argtypes = [ctypes.POINTER(IMAGE), ctypes.c_char_p, ctypes.c_long,
                                         ctypes.POINTER(ctypes.c_uint32), ctypes.c_uint8, ctypes.c_int,
                                         ctypes.c_int, ctypes.c_uint32]
        self.daoShmCreateGpu.restype = ctypes.c_int8
        self.daoShmIsGpu = daoLib.daoShmIsGpu
        self.daoShmIsGpu.argtypes = [ctypes.POINTER(IMAGE)]
        self.daoShmIsGpu.restype = ctypes.c_int
        self.daoShmCommit = daoLib.daoShmCommit
        self.daoShmCommit.argtypes = [ctypes.POINTER(IMAGE), ctypes.c_void_p]
        self.daoShmCommit.restype = ctypes.c_int8
        self.daoShmCommitSync = daoLib.daoShmCommitSync
        self.daoShmCommitSync.argtypes = [ctypes.POINTER(IMAGE), ctypes.c_void_p]
        self.daoShmCommitSync.restype = ctypes.c_int8
        self.daoShmBeginWrite = daoLib.daoShmBeginWrite
        self.daoShmBeginWrite.argtypes = [ctypes.POINTER(IMAGE)]
        self.daoShmBeginWrite.restype = ctypes.c_int8

        self.image=IMAGE()
        if fname == '':
            log.error("Need at least a SHM name")
        elif data is not None:
            if depth < 1:
                log.warning("Invalid depth passed (depth < 1). Forcing to 1...")
                depth = 1

            log.info("%s will be created or overwritten" % (fname,))
            data = np.asarray(data)
            if data.ndim == 0:
                data = data.reshape(1)          # a scalar: a 1-D SHM of one element
            if data.ndim > 3 or data.size == 0:
                raise ValueError("daoShm.shm: '%s': shape %s, a SHM has 1 to 3 axes of at least "
                                 "one element" % (fname, data.shape))
            dataSize = data.shape
            if gpu is not None:
                if depth != 1:
                    raise ValueError("daoShm.shm: FIFO (depth > 1) GPU SHMs are not supported")
                result = self.daoShmCreateGpu(ctypes.byref(self.image), fname.encode('utf-8'), len(dataSize),
                                              (ctypes.c_uint32 * len(dataSize))(*dataSize),
                                              npType2DaoType(data), int(gpu), nbkw,
                                              1 if mirror else 0)
                if result != self.DAO_SUCCESS:
                    raise OSError("daoShm.shm: failed to create GPU SHM '%s' on device %s" % (fname, gpu))
            else:
                result = self.daoShmCreateFifo(ctypes.byref(self.image), fname.encode('utf-8'), len(dataSize),\
                                (ctypes.c_uint32 * len(dataSize))(*dataSize),\
                                npType2DaoType(data), 1, 0, depth)
                if result != self.DAO_SUCCESS:
                    raise OSError("daoShm.shm: failed to create SHM '%s'" % (fname,))
            if data.flags['C_CONTIGUOUS']:
                cData = data.ctypes.data_as(ctypes.c_void_p)
            else:
                cData = np.ascontiguousarray(data).ctypes.data_as(ctypes.c_void_p)
            nbVal = ctypes.c_uint32(data.size)
            # Call the daoShmImage2Shm function to feel the SHM
            result = self.daoShmSetData(ctypes.byref(self.image), cData, nbVal)
        else:
            # log.info("loading existing %s " % (fname))
            # Fail cleanly instead of letting the C layer mmap nothing and
            # segfault later on the first get_data()/set_data().
            if fname is None:
                raise FileNotFoundError("daoShm.shm: no shared memory file name")
            if not os.path.isfile(fname):
                # not on this machine: the network SHM service brings it (daoNet),
                # a replica with the same name -- used from here as any SHM
                resolved = net_resolve(fname)
                if resolved is None:
                    raise FileNotFoundError(
                        "daoShm.shm: shared memory file '%s' does not exist (here, nor on the "
                        "network: daoShmNet.py ls lists the network's SHMs)" % (fname,))
                fname = resolved
            result = self.daoShmOpen(fname.encode('utf-8'), ctypes.byref(self.image))
            if result != self.DAO_SUCCESS:
                raise OSError(
                    "daoShm.shm: failed to load shared memory file '%s' "
                    "(dao error %d)" % (fname, result))
            _attached.add(self)
        # Cache the SHM element type and count once. atype/naxis/size/nelement are
        # written only at creation and never mutated, so set_data() can validate
        # incoming arrays against these cached ints for a few tens of ns instead
        # of walking the ctypes metadata struct on every call.
        self._cache_expected_type()
        # Publisher
        self.pubPort = pubPort
        self.pubContext = 0# zmq.Context()
        
        self.pubEvent = Event()
        self._pubThread = None          # made on first use (pubThread): it refers back to this
                                        # object, which would then not be freed when dropped
        self.pubEnable = False
        self.last_received_counter = 0  # Track last counter received from subscription
        #self.pubThread.start()
        # Subscriber
        self.subPort = subPort
        self.subHost = subHost
        self.subContext = 0 # zmq.Context()
        self.subEvent = Event()
        self._subThread = None          # made on first use (subThread)
        self.subEnable = False
        #self.subThread.start()

    @property
    def pubThread(self):
        ''' The thread publishing this SHM (publish), made on first use. '''
        if self._pubThread is None:
            self._pubThread = Thread(target=self.publish)
        return self._pubThread

    @pubThread.setter
    def pubThread(self, thread):
        self._pubThread = thread

    @property
    def subThread(self):
        ''' The thread subscribing to a remote SHM (subscribe), made on first use. '''
        if self._subThread is None:
            self._subThread = Thread(target=self.subscribe)
        return self._subThread

    @subThread.setter
    def subThread(self, thread):
        self._subThread = thread

    # --------------------------------------------------------------
    # Following a SHM recreated by a restart (readers, e.g. GUIs)
    # --------------------------------------------------------------
    def is_stale(self):
        ''' True if the file at this SHM's path is no longer the one this object
        maps: the SHM was recreated (pipeline restart). False while the file is
        absent. Two system calls, nothing read through the mapping. '''
        if not self.image.md:
            return False
        return daoLib.daoShmIsStale(ctypes.byref(self.image)) != 0

    def reattach(self, force=False):
        ''' Re-open this SHM from its path, in place: references to this object
        stay valid. Only if it is stale, unless force. Returns True if it was
        re-opened (self.generation is then bumped: the shape, type, counters may
        have changed), False if not needed or not possible yet (file absent or
        still being created: call again later; the old mapping is kept).
        Never closes, removes or resets anything the writer or other readers use.
        Not thread-safe: no other thread may be reading this object meanwhile.
        The old handle is closed: raw pointers into it taken earlier (zero-copy
        views, GPU registrations) become invalid, so code that keeps them must
        not turn this on (it is off by default). '''
        if not force and not self.is_stale():
            return False
        if daoLib.daoShmReattach(ctypes.byref(self.image)) != self.DAO_SUCCESS:
            return False
        self._cache_expected_type()
        self.last_received_counter = 0
        self.generation += 1
        return True

    def _maybe_reattach(self):
        now = time.monotonic()
        if now >= self._next_stale_check:
            self._next_stale_check = now + 1.0
            self.reattach()

    def _frame_shape(self):
        ''' The numpy shape of one frame: the first naxis sizes of the SHM,
        (n,) for a 1-D SHM, (rows, cols) for 2-D, (n0, n1, n2) for 3-D. '''
        md = self.image.md.contents
        return tuple(int(md.size[i]) for i in range(md.naxis))

    def _cache_expected_type(self):
        ''' --------------------------------------------------------------
        Cache the SHM element dtype (as np.dtype.num) and element count so
        set_data() can validate incoming arrays cheaply. Silently disables
        the check if the metadata cannot be read.
        '''
        self._expected_dtype_num = None
        self._expected_nelement = None
        try:
            md = self.image.md.contents
            npType = daoType2NpType(md.atype)
            if npType is not None:
                self._expected_dtype_num = np.dtype(npType).num
            naxis = md.naxis
            nelement = 1
            for i in range(naxis):
                nelement *= md.size[i]
            self._expected_nelement = int(nelement)
        except (ValueError, AttributeError):
            pass

    def set_data(self, data):
        ''' --------------------------------------------------------------
        Upload new data to the SHM file.

        Parameters:
        ----------
        - data: the array to upload to SHM
        '''
        # Cheap guard against a caller passing an array whose dtype or element
        # count does not match the SHM. The C layer trusts data.size as the
        # memcpy count and reads the element size from the SHM's own atype, so a
        # mismatch means silent corruption (wrong dtype) or a buffer overrun
        # (too many elements). Costs ~50 ns; the SHM type/geometry is immutable.
        if self._auto_reattach:
            self._maybe_reattach()      # after a restart: write into the new SHM, not the removed one
        if self._expected_dtype_num is not None \
                and data.dtype.num != self._expected_dtype_num:
            raise TypeError(
                "set_data: array dtype %s does not match SHM type (dao atype %d)"
                % (data.dtype, self.image.md.contents.atype))
        if self._expected_nelement is not None \
                and data.size != self._expected_nelement:
            raise ValueError(
                "set_data: array has %d elements but SHM expects %d"
                % (data.size, self._expected_nelement))

        # Call the daoShmImage2Shm function to feel the SHM
        if data.flags['C_CONTIGUOUS']:
            cData = data.ctypes.data_as(ctypes.c_void_p)
        else:
            cData = np.ascontiguousarray(data).ctypes.data_as(ctypes.c_void_p)

        nbVal = ctypes.c_uint32(data.size)
        result = self.daoShmSetData(ctypes.byref(self.image), cData, nbVal)

    def set_data_part(self, data, position, packet_id, packet_total, frame):
        ''' --------------------------------------------------------------
        Write one packet of a frame (e.g. a few camera lines) without
        publishing the frame: readers waiting on this packet (wait_part) wake
        up, the counters and semaphores move at set_data_part_finalize().

        Parameters:
        ----------
        - data: array of the SHM dtype, written at element offset position
        - position: offset of the packet in the frame (elements)
        - packet_id: packet number; readers can wait for packets below
                     DAO_PART_MAX (2024) only
        - packet_total: number of packets in a frame
        - frame: frame number (from 1), the same for all packets of a frame
        Returns DAO_SUCCESS or DAO_ERROR.
        -------------------------------------------------------------- '''
        if self._expected_dtype_num is not None \
                and data.dtype.num != self._expected_dtype_num:
            raise TypeError(
                "set_data_part: array dtype %s does not match SHM type (dao atype %d)"
                % (data.dtype, self.image.md.contents.atype))
        data = np.ascontiguousarray(data)
        return self.daoShmSetDataPart(ctypes.byref(self.image),
                                      ctypes.cast(data.ctypes.data, ctypes.POINTER(ctypes.c_char)),
                                      data.size, position, packet_id, packet_total, frame)

    def set_data_part_finalize(self):
        ''' Publish the frame written by set_data_part (counters, timestamp,
        semaphores), like set_data does for a whole frame. '''
        return self.daoShmSetDataPartFinalize(ctypes.byref(self.image))

    def _part_frame(self, seg_ptr):
        ''' Zero-copy view of the frame (FIFO slot) starting at seg_ptr '''
        atype = self.image.md.contents.atype
        arrayPtr = ctypes.cast(seg_ptr, ctypes.POINTER(daoType2CtypesType(atype)))
        return np.ctypeslib.as_array(arrayPtr, shape=self._frame_shape())

    def check_part(self, frame, packet_id):
        ''' --------------------------------------------------------------
        Is packet packet_id of frame frame in the SHM? Does not wait.

        Returns (result, view): result is DAO_SUCCESS, DAO_NOTREADY (not
        written yet) or DAO_OVERWRITE (a later frame replaced it); view is a
        zero-copy view of the whole frame holding the packet (None if not
        DAO_SUCCESS). Call it again after copying the packet out of the view:
        if it is no longer DAO_SUCCESS, the copy may be torn.
        -------------------------------------------------------------- '''
        seg_ptr = ctypes.c_void_p(None)
        result = self.daoShmCheckPart(ctypes.byref(self.image), frame, packet_id, ctypes.byref(seg_ptr))
        if result == self.DAO_ERROR:
            raise ValueError("check_part: packet_id %d out of range or GPU SHM" % packet_id)
        return (result, self._part_frame(seg_ptr) if result == self.DAO_SUCCESS else None)

    def wait_part(self, frame, packet_id, timeout=None, spin_ns=0):
        ''' --------------------------------------------------------------
        Wait until packet packet_id of frame frame is in the SHM, to process
        a frame while it is still being written (camera readout).

        Parameters:
        ----------
        - frame: frame number given to set_data_part / daoShmSetDataPart
        - packet_id: packet number
        - timeout: seconds, None to wait forever (Ctrl+C still works)
        - spin_ns: 0 sleeps at once (futex on Linux, a few us to wake up, no
                   CPU), -1 spins only (lowest latency, one core at 100 %),
                   N spins N ns then sleeps
        Returns (result, view) as check_part, result DAO_TIMEOUT on timeout.
        -------------------------------------------------------------- '''
        end = None if timeout is None else time.time() + timeout
        seg_ptr = ctypes.c_void_p(None)
        while True:
            # wait in slices so that Python can handle KeyboardInterrupt
            step = 0.1 if end is None else min(0.1, max(0.0, end - time.time()))
            ts = make_timespec_from_now(step)
            result = self.daoShmWaitPart(ctypes.byref(self.image), frame, packet_id,
                                         ctypes.byref(ts), spin_ns, ctypes.byref(seg_ptr))
            if result != self.DAO_TIMEOUT or (end is not None and time.time() >= end):
                break
        if result == self.DAO_ERROR:
            raise ValueError("wait_part: packet_id %d out of range or GPU SHM" % packet_id)
        return (result, self._part_frame(seg_ptr) if result == self.DAO_SUCCESS else None)

    def write_frame(self):
        ''' Zero-copy writable view of the frame being written (the next FIFO
        slot): compute into it, announce_part() each packet, then
        set_data_part_finalize(). '''
        ptr = self.daoShmWriteFrame(ctypes.byref(self.image))
        if not ptr:
            raise ValueError("write_frame: not on a GPU SHM")
        return self._part_frame(ptr)

    def announce_part(self, packet_id, frame):
        ''' Announce packet packet_id of frame frame, written in place in
        write_frame(): wakes the readers waiting for it. '''
        return self.daoShmAnnouncePart(ctypes.byref(self.image), packet_id, frame)

    def set_part_layout(self, start):
        ''' --------------------------------------------------------------
        Describe where each packet of a frame is (the packet table, in the SHM
        header): packet id covers the elements [start[id], start[id+1]) of a
        frame. Call it before writing parts, and again between two frames when
        the geometry changes. With a table, a packet written in several
        set_data_part calls is announced by the write that reaches its end.

        Parameters:
        ----------
        - start: nPackets + 1 element offsets, not decreasing (an empty list
                 removes the table)
        Returns DAO_SUCCESS or DAO_ERROR.
        -------------------------------------------------------------- '''
        start = np.ascontiguousarray(start, dtype=np.uint32)
        n = max(len(start) - 1, 0)
        return self.daoShmSetPartLayout(ctypes.byref(self.image),
                                        start.ctypes.data_as(ctypes.POINTER(ctypes.c_uint32)), n)

    def set_part_layout_uniform(self, n_packets, first_id=0):
        ''' The packet table of a frame cut in n_packets packets of (about) the
        same size, in order, numbered from first_id (0 or 1). '''
        return self.daoShmSetPartLayoutUniform(ctypes.byref(self.image), n_packets, first_id)

    def get_part_range(self, packet_id):
        ''' (position, nb) of packet packet_id in a frame (the packet table), or
        None if the SHM has no packet table. '''
        pos = ctypes.c_uint32(0)
        nb = ctypes.c_uint32(0)
        result = self.daoShmGetPartRange(ctypes.byref(self.image), packet_id, ctypes.byref(pos),
                                         ctypes.byref(nb))
        if result == self.DAO_NOTREADY:
            return None
        if result != self.DAO_SUCCESS:
            raise ValueError("get_part_range: packet %d past the packet table" % packet_id)
        return (pos.value, nb.value)

    def wait_part_range(self, frame, packet_id, timeout=None, spin_ns=0):
        ''' --------------------------------------------------------------
        wait_part, also giving where the packet is: (result, view, position, nb),
        view the zero-copy whole frame and view.flat[position:position + nb] the
        packet. result DAO_NOTREADY at once if the SHM has no packet table.
        -------------------------------------------------------------- '''
        rng = self.get_part_range(packet_id)
        if rng is None:
            return (self.DAO_NOTREADY, None, 0, 0)
        result, view = self.wait_part(frame, packet_id, timeout=timeout, spin_ns=spin_ns)
        return (result, view, rng[0], rng[1])

    def get_data_next(self, wait=False, reform=True, x=None, y=None):
        ''' --------------------------------------------------------------
        Reads and returns the next data part of the SHM file

        Parameters:
        ----------
        - wait: integer (last index) if not False, waits image update
        - reform: boolean, if True, reshapes the array in a 2-3D format
        - x, y: optional slice objects to extract only a sub-region of the
                image (e.g. x=slice(5,10), y=slice(10,15) for a 5x5 crop).
                Same convention as get_data.
        -------------------------------------------------------------- '''
        if self._auto_reattach:
            self._maybe_reattach()

        if wait == True:
            result = self.daoShmWaitData(ctypes.byref(self.image))
            if result != 0:
                log.error("Error waiting for counter")
                return None
        
        arrayPtr = ctypes.c_void_p(None)
        temp32 = ctypes.c_uint32()
        temp64 = ctypes.c_uint64()
        
        result = self.daoShmGetDataNext(ctypes.byref(self.image), ctypes.byref(arrayPtr),\
                                           ctypes.byref(temp32),  ctypes.byref(temp64))
        
        data = None
        
        if result == self.DAO_SUCCESS or result == self.DAO_OVERWRITE:
            arrayPtr = ctypes.cast(arrayPtr,\
                                ctypes.POINTER(daoType2CtypesType(self.image.md.contents.atype)))
            data = np.ctypeslib.as_array(arrayPtr, shape=self._frame_shape())

            # Apply the requested ROI to the zero-copy view *before* the
            # complex-reconstruction/cast below, so only the sub-region ends
            # up being copied out of shared memory instead of the whole frame.
            if x is not None or y is not None:
                ySlice = y if y is not None else slice(None)
                xSlice = x if x is not None else slice(None)
                if data.ndim == 1:
                    data = data[xSlice]
                else:
                    data = data[ySlice, xSlice]

            # Check if the dtype is structured (i.e., for complex types)
            if data.dtype.fields is not None and 'real' in data.dtype.fields and 'imag' in data.dtype.fields:
                # Reconstruct complex array by combining real and imaginary parts
                data = data['real'] + 1j * data['imag']

            # Cast to the desired NumPy type (e.g., complex64, complex128, or float, or...)
            data = data.astype(daoType2NpType(self.image.md.contents.atype))

        return (result, data)
    

    def get_data_arbitrary(self, index, x=None, y=None):
        ''' --------------------------------------------------------------
        Reads and returns the requested data segment of the SHM file

        Parameters:
        ----------
        - wait: integer (last index) if not False, waits image update
        - reform: boolean, if True, reshapes the array in a 2-3D format
        - x, y: optional slice objects to extract only a sub-region of the
                image (e.g. x=slice(5,10), y=slice(10,15) for a 5x5 crop).
                Same convention as get_data.
        -------------------------------------------------------------- '''

        # First, check the requested number of items is valid
        fifo_size = self.image.md[0].fifo_size
        fifo_idx = index % fifo_size
        
        arrayPtr = ctypes.c_void_p(None)
        
        result = self.daoShmGetDataAt(ctypes.byref(self.image), ctypes.byref(arrayPtr),\
                                           ctypes.c_uint32(fifo_idx))

        # Cast our void pointer to the desired type
        arrayPtr = ctypes.cast(arrayPtr.value,\
                               ctypes.POINTER(daoType2CtypesType(self.image.md.contents.atype)))

        data = np.ctypeslib.as_array(arrayPtr, shape=self._frame_shape())

        # Apply the requested ROI to the zero-copy view *before* the
        # complex-reconstruction/cast below, so only the sub-region ends up
        # being copied out of shared memory instead of the whole frame.
        if x is not None or y is not None:
            ySlice = y if y is not None else slice(None)
            xSlice = x if x is not None else slice(None)
            if data.ndim == 1:
                data = data[xSlice]
            else:
                data = data[ySlice, xSlice]

        # Check if the dtype is structured (i.e., for complex types)
        if data.dtype.fields is not None and 'real' in data.dtype.fields and 'imag' in data.dtype.fields:
            # Reconstruct complex array by combining real and imaginary parts
            data = data['real'] + 1j * data['imag']

        # Cast to the desired NumPy type (e.g., complex64, complex128, or float, or...)
        data = data.astype(daoType2NpType(self.image.md.contents.atype))

        return data


    # ------------------------------------------------------------------
    # GPU SHMs
    def is_gpu(self):
        ''' True if the payload of this SHM lives on a GPU (daoShmCreateGpu). '''
        return bool(self.daoShmIsGpu(ctypes.byref(self.image)))

    def device_ptr(self):
        ''' Device pointer (int) of the GPU payload in this process, or None. '''
        return self.image.d_array or None

    def begin_write(self):
        ''' Mark the frame as being written, before launching GPU work on
        device_ptr(); commit() clears it. Readers (get_data) then never return
        a frame that is half written. '''
        self.daoShmBeginWrite(ctypes.byref(self.image))

    def commit(self, stream=0, sync=False):
        ''' Publish data written on the GPU (e.g. by a kernel into device_ptr()):
        once the work already queued on `stream` is done, cnt0 is incremented,
        the timestamp set and the semaphores posted. `stream` is a CUDA stream
        handle (int, or a CuPy stream); 0 is the default stream.
        sync=False returns at once (published by a CUDA callback); sync=True
        waits for the stream and publishes directly, ~10-15 us sooner. '''
        handle = getattr(stream, "ptr", stream) or None
        fn = self.daoShmCommitSync if sync else self.daoShmCommit
        if fn(ctypes.byref(self.image), ctypes.c_void_p(handle)) != self.DAO_SUCCESS:
            raise OSError("daoShm.shm: commit failed")

    def get_device_array(self):
        ''' CuPy array viewing the GPU payload in place (no copy). Writes to it
        are published with commit(). Requires CuPy. '''
        import cupy
        ptr = self.device_ptr()
        if ptr is None:
            raise ValueError("daoShm.shm: not a GPU SHM, or its GPU is not accessible here")
        md = self.image.md.contents
        shape = tuple(int(n) for n in md.size[:md.naxis])
        dtype = np.dtype(daoType2NpType(md.atype))
        device = self._cupy_device(cupy, bytes(md.gpu_uuid))
        mem = cupy.cuda.UnownedMemory(ptr, int(md.nelement) * dtype.itemsize, self, device)
        return cupy.ndarray(shape, dtype, cupy.cuda.MemoryPointer(mem, 0))

    @staticmethod
    def _cupy_device(cupy, uuid):
        for i in range(cupy.cuda.runtime.getDeviceCount()):
            if bytes(cupy.cuda.runtime.getDeviceProperties(i)["uuid"]) == uuid:
                return i
        raise ValueError("daoShm.shm: the SHM's GPU is not visible to CuPy")

    @property
    def sem(self):
        ''' This object's own semaphore: one no other reader waits on, taken at
        its first wait and kept until close() (or the end of the process). '''
        return self.daoShmClaimSem(ctypes.byref(self.image))

    def sem_in_use(self, semNb):
        ''' True if a reader (of any process) waits on semaphore semNb. '''
        result = self.daoShmSemInUse(ctypes.byref(self.image), semNb)
        if result < 0:
            raise ValueError("daoShm.shm: no semaphore %d" % (semNb,))
        return bool(result)

    def sem_users(self):
        ''' The semaphores readers wait on: {semNb: [PIDs]}. The PIDs are found on
        Linux, for the processes this user may inspect ([]: taken, PID unknown).
        A reader that gave a semaphore number already taken by another is not listed. '''
        nsem = self.image.md.contents.sem
        users = {s: [] for s in range(nsem) if self.sem_in_use(s)}
        if not users or not os.path.isdir('/proc/self/fdinfo'):
            return users
        # a reader holds semaphore s with a lock on byte 2**62 + s of the SHM file
        # (dao.c, SEM_LOCK_BASE); /proc/<pid>/fdinfo/<fd> lists its open files' locks
        st = os.fstat(self.image.shmfd)
        dev = '%02x:%02x:%d' % (os.major(st.st_dev), os.minor(st.st_dev), st.st_ino)
        base = 1 << 62
        for pid in os.listdir('/proc'):
            if not pid.isdigit():
                continue
            try:
                fds = os.listdir('/proc/%s/fdinfo' % pid)
            except OSError:
                continue
            for fd in fds:
                try:
                    with open('/proc/%s/fdinfo/%s' % (pid, fd)) as f:
                        for line in f:
                            if line.startswith('lock:') and 'OFDLCK' in line and ' ' + dev + ' ' in line:
                                s = int(line.split()[-2]) - base
                                if s in users and int(pid) not in users[s]:
                                    users[s].append(int(pid))
                except (OSError, ValueError):
                    continue
        return users

    def _wait_sem(self, semNb, timeout):
        ''' Waits for the next post of semaphore semNb (None: this object's own).
        Returns False on timeout. '''
        if semNb is None:
            semNb = -1                               # DAO_SEM_AUTO
        try:
            if timeout == 0:
                # On Windows, daoShmWaitSem returns DAO_TIMEOUT (=-1) after a short
                # internal timeout so that Python regains control and can process
                # KeyboardInterrupt. We loop here in Python so Ctrl+C works correctly.
                result = self.DAO_TIMEOUT
                while result == self.DAO_TIMEOUT:
                    result = self.daoShmWaitSem(ctypes.byref(self.image), semNb)
            else:
                ts = make_timespec_from_now(timeout)
                result = self.daoShmWaitSemTimeout(ctypes.byref(self.image), semNb, ctypes.byref(ts))
                if result == self.DAO_TIMEOUT:
                    log.error("Timeout waiting for semaphore")
                    return False
        except BaseException:
            # interrupted (Ctrl+C...): give the semaphore back now. The traceback keeps
            # this object alive (IPython keeps the last one), so it would otherwise stay
            # taken; a next wait takes one again.
            self.daoShmReleaseSem(ctypes.byref(self.image))
            raise
        if result != self.DAO_SUCCESS:
            raise RuntimeError("daoShm.shm: cannot wait on a semaphore of %s (see the error above)"
                               % (self.image.md.contents.name.decode(errors='replace'),))
        return True

    def get_data(self, check=False, reform=True, semNb=None, timeout=0, spin=False, x=None, y=None):
        ''' --------------------------------------------------------------
        Reads and returns the newest data segment of the SHM file

        Parameters:
        ----------
        - check: integer (last index) if not False, waits image update
        - semNb: the semaphore to wait on; None (default): this object's own,
                 one no other reader waits on (see sem)
        - reform: boolean, if True, reshapes the array in a 2-3D format
        - x, y: optional slice objects to extract only a sub-region of the
                image (e.g. x=slice(5,10), y=slice(10,15) for a 5x5 crop).
                The view onto shared memory is zero-copy regardless of
                image size, so slicing it before the final dtype cast
                means only the requested sub-region is actually copied.
        -------------------------------------------------------------- '''
        if self._auto_reattach:
            self._maybe_reattach()
        if check == True:
            if spin == True:
                result = self.daoShmWaitCounter(ctypes.byref(self.image))
            elif not self._wait_sem(semNb, timeout):
                return None

        arrayPtr = ctypes.c_void_p(None)
        seg_idx = ctypes.c_uint32(0)
        seg_cnt0 = ctypes.c_uint64(0)
        
        result = self.daoShmGetData(ctypes.byref(self.image), ctypes.byref(arrayPtr),\
                                           ctypes.byref(seg_idx), ctypes.byref(seg_cnt0))
        
        # Cast our void pointer to the desired type
        arrayPtr = ctypes.cast(arrayPtr.value,\
                               ctypes.POINTER(daoType2CtypesType(self.image.md.contents.atype)))

        data = np.ctypeslib.as_array(arrayPtr, shape=self._frame_shape())

        # Apply the requested ROI to the zero-copy view *before* the
        # complex-reconstruction/cast below, so only the sub-region ends up
        # being copied out of shared memory instead of the whole frame.
        if x is not None or y is not None:
            ySlice = y if y is not None else slice(None)
            xSlice = x if x is not None else slice(None)
            if data.ndim == 1:
                data = data[xSlice]
            else:
                data = data[ySlice, xSlice]

        # Check if the dtype is structured (i.e., for complex types)
        if data.dtype.fields is not None and 'real' in data.dtype.fields and 'imag' in data.dtype.fields:
            # Reconstruct complex array by combining real and imaginary parts
            data = data['real'] + 1j * data['imag']

        # Cast to the desired NumPy type (e.g., complex64, complex128, or float, or...)
        data = data.astype(daoType2NpType(self.image.md.contents.atype))

        return data



    def get_history(self, num_items=1, check=False, semNb=None, timeout=0, spin=False, buffer=False, x=None, y=None):
        ''' --------------------------------------------------------------
        Reads and returns the last N segments written to the SHM

        Parameters:
        ----------
        - num_items: Number of items to return
        - check:  if True, waits for the next semaphore post before reading history
        - semNb:  semaphore number to wait on (used when check=True or buffer=True);
                  None (default): this object's own, one no other reader waits on
        - timeout: seconds to wait for semaphore (0 = wait indefinitely)
        - spin:   if True, use counter-based wait instead of semaphore
        - buffer: if True, waits for num_items new writes since last call before
                  returning the array (implies semaphore waiting per write)
        - x, y: optional slice objects to crop each returned frame to a
                sub-region (e.g. x=slice(5,10), y=slice(10,15) for a 5x5
                crop). Same convention as get_data - only the requested
                sub-region is copied out of shared memory per history entry.
        -------------------------------------------------------------- '''
        if self._auto_reattach:
            self._maybe_reattach()

        # First, check the requested number of items is valid
        fifo_size = self.image.md[0].fifo_size

        if (num_items < 1):
            log.error("Cannot read less than 1 item")
            return None
        elif (num_items > fifo_size):
            log.error("Cannot read more segments than exist")
            return None

        def _wait_one():
            """Wait for a single new semaphore post. Returns False on timeout."""
            if spin:
                self.daoShmWaitCounter(ctypes.byref(self.image))
                return True
            return self._wait_sem(semNb, timeout)

        if buffer:
            # Accumulate num_items new writes before reading
            for _ in range(num_items):
                if not _wait_one():
                    return None
        elif check:
            # Wait for the next semaphore post (next write) before reading
            if not _wait_one():
                return None

        # Now determine the size of array to reserve
        frame_shape = self._frame_shape()

        # Compute the cropped per-frame shape (if x/y were requested) so the
        # preallocated history buffer, and thus every per-frame copy below,
        # only ever holds the requested sub-region instead of full frames.
        ySlice = y if y is not None else slice(None)
        xSlice = x if x is not None else slice(None)
        if len(frame_shape) == 1:
            cropped_frame_shape = (len(range(*xSlice.indices(int(frame_shape[0])))),)
        else:
            cropped_frame_shape = (len(range(*ySlice.indices(int(frame_shape[0])))),
                                    len(range(*xSlice.indices(int(frame_shape[1]))))) + tuple(frame_shape[2:])

        result_shape = (num_items,) + cropped_frame_shape

        history_data = np.empty(result_shape, dtype=daoType2NpType(self.image.md.contents.atype))

        # Determine the index to read backwards from
        idx_base = self.image.md[0].fifo_last_written - num_items + 1

        element_ctype = daoType2CtypesType(self.image.md.contents.atype)

        for idx_offset in range(num_items):
            # Calculate index
            current_idx = (idx_base + idx_offset) % fifo_size

            arrayPtr = ctypes.c_void_p(None)
            self.daoShmGetDataAt(ctypes.byref(self.image), ctypes.byref(arrayPtr), ctypes.c_uint32(current_idx))
            arrayPtr = ctypes.cast(arrayPtr.value, ctypes.POINTER(element_ctype))

            current_data = np.ctypeslib.as_array(arrayPtr, shape=frame_shape)

            if x is not None or y is not None:
                if len(frame_shape) == 1:
                    current_data = current_data[xSlice]
                else:
                    current_data = current_data[ySlice, xSlice]

            if current_data.dtype.fields is not None \
                    and 'real' in current_data.dtype.fields \
                    and 'imag' in current_data.dtype.fields:
                # Reconstruct complex array by combining real and imaginary parts
                current_data = current_data['real'] + 1j * current_data['imag']

            history_data[idx_offset] = current_data 

        # Cast to the desired NumPy type (e.g., complex64, complex128, or float, or...)
        history_data = history_data.astype(daoType2NpType(self.image.md.contents.atype))

        return history_data



    def get_meta_data(self, index=None):
        ''' --------------------------------------------------------------
        Get the metadata fraction of the SHM file.
        Populate the shm object mtdata dictionary.

        Parameters:
        ----------
        - verbose: (boolean, default: True), prints its findings
        -------------------------------------------------------------- '''

        if self._auto_reattach:
            self._maybe_reattach()
        if (index == None):
            # get latest metadata from FIFO
            seg_ptr = ctypes.c_void_p(None)
            seg_idx = ctypes.c_uint32(0)
            seg_cnt0 = ctypes.c_uint64(0)

            self.daoShmGetData(ctypes.byref(self.image),\
                                        ctypes.byref(seg_ptr),\
                                        ctypes.byref(seg_idx),
                                        ctypes.byref(seg_cnt0))
        else:
            # get requested metadata from FIFO
            fifo_size = self.image.md.contents.fifo_size
            adjusted_index = index % fifo_size
            seg_idx = ctypes.c_uint32(adjusted_index)

        md = self.image.md[seg_idx.value]
        self.mtdata=struct2Dict(md)

        #decode time
        # it will replace the C timestamp to something readble
        mdt=self.mtdata['atime']
        mdts=struct2Dict(mdt)

        mdt1=mdts['ts']
        mdt1s=struct2Dict(mdt1)
        mdts['ts'] = mdt1s

        mdt2=mdts['tsfixed']
        mdt2s=struct2Dict(mdt2)
        mdts['tsfixed'] = mdt2s

        self.mtdata['atime'] = mdts

        # Graft current FIFO values into this metadata from image->md[0]
        self.mtdata['fifo_last_written'] = self.image.md.contents.fifo_last_written
        self.mtdata['fifo_size'] = self.image.md.contents.fifo_size

        return self.mtdata

    def get_counter(self,):
        ''' --------------------------------------------------------------
        The counter (cnt0) of the newest frame, read by libdao
        (daoShmGetCounter) from the mapping: under a microsecond
        -------------------------------------------------------------- '''
        if self._auto_reattach:
            self._maybe_reattach()
        return int(self.daoShmGetCounter(ctypes.byref(self.image)))

    def get_frame_id(self,):
        ''' --------------------------------------------------------------
        The frame ID (cnt2) of the newest frame, read from the metadata
        libdao maps
        -------------------------------------------------------------- '''
        if self._auto_reattach:
            self._maybe_reattach()
        md = self.image.md
        last = md[0].fifo_last_written
        return int(md[last if last < md[0].fifo_size else 0].cnt2)

    def get_timestamp(self, ):
        md=self.get_meta_data()
        tv_sec = self.mtdata['atime']['ts']['tv_sec']
        tv_nsec = self.mtdata['atime']['ts']['tv_nsec']

        # now I have tv_sec and tv_nsec we convert to a datetime
        return datetime.datetime.fromtimestamp(tv_sec) + datetime.timedelta(microseconds=tv_nsec/1000)

    def reset_tail(self, ):
        ''' --------------------------------------------------------------
        Reset the reading tail for this instance of the SHM
        -------------------------------------------------------------- '''
        tail_index = ctypes.c_uint32()
        tail_timestamp = ctypes.c_uint64()
        result = self.daoShmResetReadTail(
            ctypes.byref(self.image),
            ctypes.byref(tail_index),
            ctypes.byref(tail_timestamp)
        )
        return result

    def publish(self):
        self.pubContext = zmq.Context()
        self.pubSocket = self.pubContext.socket(zmq.PUB)
        self.pubSocket.bind("tcp://*:%d" % (self.pubPort))
        self.pubThreadCounter = self.get_counter()
        while True:
            if self.pubEnable:
                current_counter = self.get_counter()
                if current_counter > self.pubThreadCounter:
                    # Only publish if this counter wasn't just received from subscription
                    if current_counter != self.last_received_counter:
                        topic = 'frameData'
                        self.pubSocket.send_string(topic, zmq.SNDMORE)
                        self.pubSocket.send_pyobj(self.get_data())
                    self.pubThreadCounter = current_counter
            if self.pubEvent.is_set():
                break
            time.sleep(0.001)
        self.pubSocket.close()
        self.pubContext.term()
    
    def subscribe(self):
        self.subContext = zmq.Context()
        self.subSocket = self.subContext.socket(zmq.SUB)
        self.subSocket.connect("tcp://%s:%d" % (self.subHost, self.subPort))
        self.subSocket.setsockopt(zmq.SUBSCRIBE, b'frameData')
        self.subSocket.setsockopt(zmq.CONFLATE, 1)
        self.subSocket.setsockopt(zmq.RCVTIMEO, 100)  # Set a 1-second timeout for receiving
        topic = 'frameData'
        while True:
            if self.subEnable:
                try:
                    topic = self.subSocket.recv_string()
                    frameData = self.subSocket.recv_pyobj()
                    # Store current counter before updating data
                    self.last_received_counter = self.get_counter() + 1  # Predict next counter
                    self.set_data(frameData)
                except zmq.Again:
                    # Timeout occurred, check if we need to exit
                    if self.subEvent.is_set():
                        break
            if self.subEvent.is_set():
                break
        self.subSocket.close()
        self.subContext.term()

    def close(self):
        ''' --------------------------------------------------------------
        Close the SHM file.

        -------------------------------------------------------------- '''
        if not self.image.md:           # not open, or already closed
            return
        result = self.daoShmClose(ctypes.byref(self.image))

    def __del__(self):
        ''' --------------------------------------------------------------
        Destructor to ensure proper resource cleanup.
        
        This method is automatically called when the object is garbage collected.
        -------------------------------------------------------------- '''
        try:
            # an open SHM: unmapped, its file closed, its semaphore free for other readers
            if hasattr(self, 'image') and self.image.md:
                self.close()
        except:
            # Suppress errors during garbage collection
            pass


def set_auto_reattach_default(on=True):
    ''' Make the SHMs this process attaches to from now on (dao.shm(path)) follow
    a pipeline restart by themselves (see shm.reattach), or not. For a GUI: call
    it once at start-up. This process only: unlike DAO_SHM_AUTO_REATTACH=1, the
    processes it starts (a pipeline, real-time code) are not affected. Off by
    default. A SHM opened earlier keeps its setting. '''
    global _AUTO_REATTACH_DEFAULT
    _AUTO_REATTACH_DEFAULT = bool(on)


def reattach_all():
    ''' Re-open every SHM this process attached to (dao.shm(path)) that was
    recreated since (a pipeline restart). Call it from a GUI timer, about once a
    second, in the thread that reads the SHMs. Returns the shm objects re-opened:
    their generation was bumped, so caches made from the old SHM can be dropped.
    Only this process's own handles change: the writer and other readers,
    real-time ones included, are not affected. '''
    done = []
    for obj in list(_attached):
        try:
            if obj.reattach():
                done.append(obj)
        except Exception as e:
            log.warning("reattach_all: %s: %s" % (getattr(obj.image, 'name', b''), e))
    return done
