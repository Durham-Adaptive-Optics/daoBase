//! Rust bindings for daoBase's SHM interface (libdao).
//!
//! [`Shm`] mirrors the same create / open / set_data / get_data / close
//! shape as the Python (`daoShm.py`), Julia (`dao.jl`) and MATLAB
//! (`daoShm.m`) bindings, built on libdao's primary API - see
//! `daoBase/include/dao.h` for the underlying C functions.
//!
//! See this crate's README.md for a full walkthrough; `src/main.rs` is a
//! small runnable example (`cargo run`).

use std::collections::BTreeMap;
use std::ffi::{CStr, CString};
use std::os::raw::c_void;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

/// Raw FFI bindings generated from daoBase/include/dao.h by build.rs (via
/// bindgen), so the struct layouts can never drift from the real C header.
/// Most users want the safe [`Shm`] wrapper below instead of this module.
#[allow(non_camel_case_types, non_snake_case, non_upper_case_globals, dead_code)]
pub mod sys {
    include!(concat!(env!("OUT_DIR"), "/bindings.rs"));
}

/// The SHM data type codes accepted by `atype` (see dao.h's `_DATATYPE_*`
/// defines). Kept as plain literals here (rather than referencing
/// `sys::_DATATYPE_*`) since bindgen's inferred type for a `#define`
/// constant does not always match the `u8` the C functions expect.
#[repr(u8)]
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum DataType {
    UInt8 = 1,
    Int8 = 2,
    UInt16 = 3,
    Int16 = 4,
    UInt32 = 5,
    Int32 = 6,
    UInt64 = 7,
    Int64 = 8,
    Float = 9,
    Double = 10,
    ComplexFloat = 11,
    ComplexDouble = 12,
}

impl DataType {
    /// The `DataType` of an `atype` code (None: not a dao type).
    pub fn from_code(code: u8) -> Option<DataType> {
        Some(match code {
            1 => DataType::UInt8,
            2 => DataType::Int8,
            3 => DataType::UInt16,
            4 => DataType::Int16,
            5 => DataType::UInt32,
            6 => DataType::Int32,
            7 => DataType::UInt64,
            8 => DataType::Int64,
            9 => DataType::Float,
            10 => DataType::Double,
            11 => DataType::ComplexFloat,
            12 => DataType::ComplexDouble,
            _ => return None,
        })
    }

    /// Bytes per element.
    pub fn size(self) -> usize {
        match self {
            DataType::UInt8 | DataType::Int8 => 1,
            DataType::UInt16 | DataType::Int16 => 2,
            DataType::UInt32 | DataType::Int32 | DataType::Float => 4,
            DataType::UInt64 | DataType::Int64 | DataType::Double | DataType::ComplexFloat => 8,
            DataType::ComplexDouble => 16,
        }
    }
}

/// A complex float element (dao.h `complex_float`).
#[repr(C)]
#[derive(Clone, Copy, PartialEq, Debug, Default)]
pub struct ComplexF32 {
    pub re: f32,
    pub im: f32,
}

/// A complex double element (dao.h `complex_double`).
#[repr(C)]
#[derive(Clone, Copy, PartialEq, Debug, Default)]
pub struct ComplexF64 {
    pub re: f64,
    pub im: f64,
}

/// The error a typed read returns when `T` is not the SHM's element type.
pub const ERR_TYPE: i8 = -10;

/// Packet ids a reader can wait for ([`Shm::wait_part`]): below it.
pub const PART_MAX: u16 = sys::DAO_PART_MAX as u16;

/// Where a packet of a frame stands ([`Shm::wait_part`], [`Shm::check_part`]).
#[derive(Debug, PartialEq)]
pub enum Part<'a, T> {
    /// In the SHM: the whole frame holding it (the FIFO slot), the packet
    /// being at its own position. The writer keeps writing the other
    /// packets meanwhile; check again after copying to know the copy is not torn.
    Ready(&'a [T]),
    /// Not written yet (check_part only)
    NotReady,
    /// A later frame replaced it: the reader is a frame late
    Overwritten,
    /// wait_part only
    Timeout,
}

/// Ties a Rust element type to its dao `DataType` code, so
/// `Shm::create::<f32>(...)` can infer `atype` instead of taking it as a
/// separate, easy-to-get-wrong argument.
pub trait DaoType {
    const ATYPE: DataType;
}
impl DaoType for u8 { const ATYPE: DataType = DataType::UInt8; }
impl DaoType for i8 { const ATYPE: DataType = DataType::Int8; }
impl DaoType for u16 { const ATYPE: DataType = DataType::UInt16; }
impl DaoType for i16 { const ATYPE: DataType = DataType::Int16; }
impl DaoType for u32 { const ATYPE: DataType = DataType::UInt32; }
impl DaoType for i32 { const ATYPE: DataType = DataType::Int32; }
impl DaoType for u64 { const ATYPE: DataType = DataType::UInt64; }
impl DaoType for i64 { const ATYPE: DataType = DataType::Int64; }
impl DaoType for f32 { const ATYPE: DataType = DataType::Float; }
impl DaoType for f64 { const ATYPE: DataType = DataType::Double; }
impl DaoType for ComplexF32 { const ATYPE: DataType = DataType::ComplexFloat; }
impl DaoType for ComplexF64 { const ATYPE: DataType = DataType::ComplexDouble; }

/// The metadata of one frame (as `get_meta_data` in Python): a copy, read
/// through libdao's `IMAGE_METADATA`.
#[derive(Clone, Debug, PartialEq)]
pub struct Metadata {
    pub name: String,
    pub naxis: u8,
    pub size: [u32; 3],
    pub nelement: u64,
    /// The `atype` code; [`DataType::from_code`] gives its type.
    pub atype: u8,
    pub creation_time: f64,
    pub last_access: f64,
    /// Acquisition time: ns since the epoch (CLOCK_REALTIME), as libdao
    /// writes it (`atime.tsfixed.secondlong`, see daoShmTimestampShmAt).
    pub atime_ns: i64,
    pub cnt0: u64,
    pub cnt1: u64,
    /// The frame ID.
    pub cnt2: u64,
    /// The frame is being written.
    pub write: bool,
    pub nbkw: u16,
    /// The number of semaphores.
    pub sem: u16,
    pub fifo_size: u32,
    pub fifo_last_written: u32,
    /// The layout version of the file (DAO_SHM_LAYOUT_VERSION).
    pub layout: u32,
    /// GPU SHM: its device, payload bytes and flags (DAO_GPU_MIRROR: the host
    /// copy is kept current by the writer); 0 otherwise.
    pub gpu_device: i32,
    pub gpu_size: u64,
    pub gpu_flags: u32,
}

/// What an SHM file holds, read from its header by [`info`] (libdao
/// daoShmInfo) without opening it.
#[derive(Clone, Debug, PartialEq)]
pub struct Info {
    pub name: String,
    pub naxis: u8,
    /// unused axes: 0
    pub size: [u32; 3],
    pub nelement: u64,
    /// The `atype` code; [`Info::dtype`] gives its type.
    pub atype: u8,
    pub fifo_size: u32,
    pub fifo_last_written: u32,
    /// Counters of the newest frame (cnt2: its frame ID).
    pub cnt0: u64,
    pub cnt1: u64,
    pub cnt2: u64,
    /// Its write time, ns since the epoch (0: none).
    pub atime_ns: i64,
    /// The newest frame is being written.
    pub write: bool,
    pub creation_time: f64,
    pub nsem: u16,
    pub nbkw: u16,
    pub layout: u32,
    /// The payload is on a GPU; its flags (DAO_GPU_MIRROR: the host copy is
    /// kept current), device and payload bytes.
    pub gpu: bool,
    pub gpu_flags: u32,
    pub gpu_device: i32,
    pub gpu_size: u64,
    pub file_size: u64,
    /// Packets in its packet table ([`Shm::set_part_layout`]), 0: none
    pub part_count: u32,
}

impl Info {
    /// The element type (None: an unknown `atype` code).
    pub fn dtype(&self) -> Option<DataType> {
        DataType::from_code(self.atype)
    }

    /// The shape: `naxis` sizes.
    pub fn shape(&self) -> Vec<u32> {
        self.size[..(self.naxis as usize).min(3)].to_vec()
    }
}

/// What the SHM file at `path` holds, read from its header without opening it:
/// no mapping, no semaphore, no GPU attach, nothing written (libdao
/// daoShmInfo; Python: `dao.shm_info`). For lists of SHMs: shape, type, FIFO,
/// GPU and the counters of the newest frame (two calls give its update rate).
/// `Err(DAO_NOTREADY)`: absent, being created or truncated; `Err(DAO_ERROR)`:
/// not a dao SHM of this layout.
pub fn info(path: &str) -> Result<Info, i8> {
    let cpath = CString::new(path).map_err(|_| sys::DAO_ERROR as i8)?;
    let mut i: sys::DAO_SHM_INFO = unsafe { std::mem::zeroed() };
    let r = unsafe { sys::daoShmInfo(cpath.as_ptr(), &mut i) };
    if r != 0 {
        return Err(r as i8);
    }
    Ok(Info {
        name: unsafe { CStr::from_ptr(i.name.as_ptr()) }.to_string_lossy().into_owned(),
        naxis: i.naxis,
        size: i.size,
        nelement: i.nelement,
        atype: i.atype,
        fifo_size: i.fifo_size,
        fifo_last_written: i.fifo_last_written,
        cnt0: i.cnt0,
        cnt1: i.cnt1,
        cnt2: i.cnt2,
        atime_ns: i.atime_ns,
        write: i.write != 0,
        creation_time: i.creation_time,
        nsem: i.nsem,
        nbkw: i.nbkw,
        layout: i.layout,
        gpu: i.gpu != 0,
        gpu_flags: i.gpu_flags,
        gpu_device: i.gpu_device,
        gpu_size: i.gpu_size,
        file_size: i.file_size,
        part_count: i.part_count,
    })
}

/// A handle to a dao SHM image, created with [`Shm::create`] or attached to
/// an existing one with [`Shm::open`]. The SHM is detached (not deleted;
/// see daoShmClose) when this is dropped.
///
/// A SHM attached with [`Shm::open`] can follow a pipeline restart by itself (the
/// SHM removed and made again): `get_data`, `set_data`, `counter`, `wait` and
/// `wait_sem` then check, at most once per second, whether the path now names a
/// new file and re-open it (`daoShmFollow`). Off by default; turn it on with
/// [`Shm::set_auto_reattach`] or `DAO_SHM_AUTO_REATTACH=1`. A SHM made with
/// [`Shm::create`] (the writer) never does. The borrow checker guarantees no
/// slice from `get_data` is alive when the old mapping is released.
pub struct Shm {
    image: Box<sys::IMAGE>,
    path: String,
    auto_reattach: bool,
    next_check: f64,
    generation: u64,
}

impl Shm {
    /// Create (or overwrite) a SHM at `name` (e.g. "/tmp/test.im.shm")
    /// with the given shape, holding elements of type `T`.
    pub fn create<T: DaoType>(name: &str, shape: &[u32]) -> Result<Shm, i8> {
        let mut image: Box<sys::IMAGE> = Box::new(unsafe { std::mem::zeroed() });
        let cname = CString::new(name).expect("SHM name must not contain a NUL byte");
        let result = unsafe {
            sys::daoShmCreate(
                &mut *image,
                cname.as_ptr(),
                shape.len() as std::os::raw::c_long,
                // dao.h's `size` parameter isn't const-qualified even
                // though daoShmCreate only reads it (same for `im` in
                // set_data below) - the C API just isn't const-correct
                // here, so the cast away from `*const` is trusted, not
                // unsound.
                shape.as_ptr() as *mut u32,
                T::ATYPE as u8,
                1, // shared
                0, // NBkw
            )
        };
        if result == 0 {
            Ok(Shm { image, path: name.to_string(), auto_reattach: false, next_check: 0.0, generation: 0 })
        } else {
            Err(result as i8)
        }
    }

    /// As [`Shm::create`], with the element type given at run time (e.g. read
    /// from another SHM or chosen by a user).
    pub fn create_with_type(name: &str, shape: &[u32], dtype: DataType) -> Result<Shm, i8> {
        let mut image: Box<sys::IMAGE> = Box::new(unsafe { std::mem::zeroed() });
        let cname = CString::new(name).expect("SHM name must not contain a NUL byte");
        let result = unsafe {
            sys::daoShmCreate(
                &mut *image,
                cname.as_ptr(),
                shape.len() as std::os::raw::c_long,
                shape.as_ptr() as *mut u32,
                dtype as u8,
                1, // shared
                0, // NBkw
            )
        };
        if result == 0 {
            Ok(Shm { image, path: name.to_string(), auto_reattach: false, next_check: 0.0, generation: 0 })
        } else {
            Err(result as i8)
        }
    }

    /// Create (or overwrite) a SHM keeping the last `depth` frames (a FIFO),
    /// read back with [`Shm::get_data_next`], [`Shm::get_data_at`] and
    /// [`Shm::get_history`] (Python: `shm(..., depth=N)`).
    pub fn create_fifo<T: DaoType>(name: &str, shape: &[u32], depth: u32) -> Result<Shm, i8> {
        let mut image: Box<sys::IMAGE> = Box::new(unsafe { std::mem::zeroed() });
        let cname = CString::new(name).expect("SHM name must not contain a NUL byte");
        let result = unsafe {
            sys::daoShmCreateFifo(
                &mut *image,
                cname.as_ptr(),
                shape.len() as std::os::raw::c_long,
                shape.as_ptr() as *mut u32,
                T::ATYPE as u8,
                1, // shared
                0, // NBkw
                depth,
            )
        };
        if result == 0 {
            Ok(Shm { image, path: name.to_string(), auto_reattach: false, next_check: 0.0, generation: 0 })
        } else {
            Err(result as i8)
        }
    }

    /// Attach to an existing SHM at `name`.
    pub fn open(name: &str) -> Result<Shm, i8> {
        let mut image: Box<sys::IMAGE> = Box::new(unsafe { std::mem::zeroed() });
        let cname = CString::new(name).expect("SHM name must not contain a NUL byte");
        let result = unsafe { sys::daoShmOpen(cname.as_ptr(), &mut *image) };
        if result == 0 {
            let auto_reattach = unsafe { sys::daoShmAutoReattachDefault() } != 0;
            Ok(Shm { image, path: name.to_string(), auto_reattach, next_check: 0.0, generation: 0 })
        } else {
            Err(result as i8)
        }
    }

    /// Whether this handle follows a restart by itself (see [`Shm`]).
    pub fn set_auto_reattach(&mut self, on: bool) {
        self.auto_reattach = on;
    }

    /// Bumped each time the SHM was re-opened: shape, type and counter may have changed.
    pub fn generation(&self) -> u64 {
        self.generation
    }

    /// True if the file at this SHM's path is no longer the one this handle
    /// maps (the SHM was recreated). False while the file is absent.
    pub fn is_stale(&mut self) -> bool {
        unsafe { sys::daoShmIsStale(&mut *self.image) != 0 }
    }

    /// Re-open this SHM from its path, if it is stale (or always, with `force`).
    /// `Ok(true)`: re-opened; `Ok(false)`: not needed, or not possible yet (file
    /// absent or still being created; the old mapping is kept).
    pub fn reattach(&mut self, force: bool) -> Result<bool, i8> {
        if !force && !self.is_stale() {
            return Ok(false);
        }
        match unsafe { sys::daoShmReattach(&mut *self.image) } {
            0 => {
                self.generation += 1;
                Ok(true)
            }
            -3 => Ok(false), // DAO_NOTREADY
            r => Err(r as i8),
        }
    }

    fn follow(&mut self) {
        if self.auto_reattach
            && unsafe { sys::daoShmFollow(&mut *self.image, &mut self.next_check) } != 0
        {
            self.generation += 1;
        }
    }

    /// Write `data` as the next frame and release the SHM's semaphores.
    pub fn set_data<T>(&mut self, data: &[T]) -> Result<(), i8> {
        self.follow();
        let result = unsafe {
            sys::daoShmSetData(
                &mut *self.image,
                data.as_ptr() as *mut c_void,
                data.len() as u32,
            )
        };
        if result == 0 { Ok(()) } else { Err(result as i8) }
    }

    /// Write a whole frame given as raw bytes in the SHM's own type (e.g. a frame
    /// read with [`Shm::get_bytes`], or a .npy payload): `data` must hold
    /// exactly one frame, otherwise `Err(ERR_TYPE)`.
    pub fn set_bytes(&mut self, data: &[u8]) -> Result<(), i8> {
        self.follow();
        if data.len() != self.frame_bytes() || data.is_empty() {
            return Err(ERR_TYPE);
        }
        let result = unsafe {
            sys::daoShmSetData(&mut *self.image, data.as_ptr() as *mut c_void, self.nelement() as u32)
        };
        if result == 0 { Ok(()) } else { Err(result as i8) }
    }

    /// Write one packet of a frame (e.g. a few camera lines) at element
    /// offset `position`, without publishing the frame: readers waiting on
    /// this packet ([`Shm::wait_part`]) wake up; the counters and semaphores
    /// move at [`Shm::set_data_part_finalize`]. Readers can wait for packets
    /// below [`PART_MAX`] only; start frame numbers at 1 (0 is what a SHM
    /// never written by parts holds).
    pub fn set_data_part<T: DaoType>(&mut self, data: &[T], position: u32, packet_id: u16,
                                     packet_total: u16, frame: u64) -> Result<(), i8> {
        self.follow();
        self.check_type::<T>()?;
        let result = unsafe {
            sys::daoShmSetDataPart(&mut *self.image, data.as_ptr() as *mut _, data.len() as u32,
                                   position, packet_id, packet_total, frame)
        };
        if result == 0 { Ok(()) } else { Err(result as i8) }
    }

    /// Publish the frame written by [`Shm::set_data_part`] (counters,
    /// timestamp, semaphores), as [`Shm::set_data`] does for a whole frame.
    pub fn set_data_part_finalize(&mut self) -> Result<(), i8> {
        let result = unsafe { sys::daoShmSetDataPartFinalize(&mut *self.image) };
        if result == 0 { Ok(()) } else { Err(result as i8) }
    }

    /// Is packet `packet_id` of frame `frame` in the SHM? Does not wait.
    pub fn check_part<T: DaoType>(&mut self, frame: u64, packet_id: u16) -> Result<Part<'_, T>, i8> {
        self.check_type::<T>()?;
        let mut ptr: *mut c_void = std::ptr::null_mut();
        let r = unsafe { sys::daoShmCheckPart(&mut *self.image, frame, packet_id, &mut ptr) } as i32;
        self.part(r, ptr)
    }

    /// Wait until packet `packet_id` of frame `frame` is in the SHM, to
    /// process a frame while it is still being written (camera readout).
    /// `timeout`: `None` waits forever. `spin_ns`: 0 sleeps at once (futex on
    /// Linux, a few us to wake up, no CPU), -1 spins only (lowest latency, one
    /// core at 100 %), N spins N ns then sleeps.
    pub fn wait_part<T: DaoType>(&mut self, frame: u64, packet_id: u16,
                                 timeout: Option<Duration>, spin_ns: i64) -> Result<Part<'_, T>, i8> {
        self.check_type::<T>()?;
        let ts = timeout.map(|t| {
            let until = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default() + t;
            sys::timespec { tv_sec: until.as_secs() as _, tv_nsec: until.subsec_nanos() as _ }
        });
        let tsp = ts.as_ref().map_or(std::ptr::null(), |t| t as *const sys::timespec);
        let mut ptr: *mut c_void = std::ptr::null_mut();
        let r = unsafe { sys::daoShmWaitPart(&mut *self.image, frame, packet_id, tsp, spin_ns, &mut ptr) } as i32;
        self.part(r, ptr)
    }

    /// The frame being written (the next FIFO slot), to compute it in place;
    /// announce each packet with [`Shm::announce_part`], then
    /// [`Shm::set_data_part_finalize`].
    pub fn write_frame<T: DaoType>(&mut self) -> Result<&mut [T], i8> {
        self.check_type::<T>()?;
        let ptr = unsafe { sys::daoShmWriteFrame(&mut *self.image) };
        if ptr.is_null() {
            return Err(1);
        }
        Ok(unsafe { std::slice::from_raw_parts_mut(ptr as *mut T, self.nelement()) })
    }

    /// Announce packet `packet_id` of frame `frame`, written in place
    /// ([`Shm::write_frame`]): wakes the readers waiting for it.
    pub fn announce_part(&mut self, packet_id: u16, frame: u64) -> Result<(), i8> {
        let r = unsafe { sys::daoShmAnnouncePart(&mut *self.image, packet_id, frame) };
        if r == 0 { Ok(()) } else { Err(r as i8) }
    }

    /// Describe where each packet of a frame is (the packet table, in the SHM
    /// header): packet `id` covers the elements `start[id]..start[id + 1]`.
    /// Call it before writing parts, and again between two frames when the
    /// geometry changes. With a table, a packet written in several
    /// [`Shm::set_data_part`] calls is announced by the write that reaches its
    /// end. An empty `start` removes the table.
    pub fn set_part_layout(&mut self, start: &[u32]) -> Result<(), i8> {
        let n = start.len().saturating_sub(1) as u32;
        let r = unsafe { sys::daoShmSetPartLayout(&mut *self.image, start.as_ptr(), n) };
        if r == 0 { Ok(()) } else { Err(r as i8) }
    }

    /// The packet table of a frame cut in `n_packets` packets of (about) the
    /// same size, in order, numbered from `first_id` (0 or 1).
    pub fn set_part_layout_uniform(&mut self, n_packets: u32, first_id: u32) -> Result<(), i8> {
        let r = unsafe { sys::daoShmSetPartLayoutUniform(&mut *self.image, n_packets, first_id) };
        if r == 0 { Ok(()) } else { Err(r as i8) }
    }

    /// Where packet `packet_id` is in a frame (element range), `None` if the
    /// SHM has no packet table.
    pub fn part_range(&mut self, packet_id: u16) -> Result<Option<std::ops::Range<usize>>, i8> {
        let (mut pos, mut nb) = (0u32, 0u32);
        match unsafe { sys::daoShmGetPartRange(&mut *self.image, packet_id, &mut pos, &mut nb) } as i32 {
            0 => Ok(Some(pos as usize..(pos + nb) as usize)),
            sys::DAO_NOTREADY => Ok(None),
            r => Err(r as i8),
        }
    }

    /// [`Shm::wait_part`], also giving where the packet is in the frame:
    /// `frame[range]` is the packet. `None` at once if the SHM has no packet
    /// table (read whole frames instead).
    pub fn wait_part_range<T: DaoType>(&mut self, frame: u64, packet_id: u16, timeout: Option<Duration>,
                                       spin_ns: i64)
                                       -> Result<Option<(Part<'_, T>, std::ops::Range<usize>)>, i8> {
        let range = match self.part_range(packet_id)? {
            Some(r) => r,
            None => return Ok(None),
        };
        Ok(Some((self.wait_part::<T>(frame, packet_id, timeout, spin_ns)?, range)))
    }

    fn part<T>(&self, r: i32, ptr: *mut c_void) -> Result<Part<'_, T>, i8> {
        match r {
            0 => Ok(Part::Ready(unsafe { std::slice::from_raw_parts(ptr as *const T, self.nelement()) })),
            sys::DAO_NOTREADY => Ok(Part::NotReady),
            sys::DAO_OVERWRITE => Ok(Part::Overwritten),
            sys::DAO_TIMEOUT => Ok(Part::Timeout),
            r => Err(r as i8),
        }
    }

    /// A view of the most recently written frame. `T` must be the SHM's
    /// element type ([`Shm::atype`]); otherwise `Err(ERR_TYPE)`. A GPU SHM is
    /// read through its host copy, refreshed by libdao.
    pub fn get_data<T: DaoType>(&mut self) -> Result<&[T], i8> {
        self.follow();
        self.check_type::<T>()?;
        let mut ptr: *mut c_void = std::ptr::null_mut();
        let mut idx: u32 = 0;
        let mut cnt0: u64 = 0;
        let result = unsafe {
            sys::daoShmGetData(&mut *self.image, &mut ptr, &mut idx, &mut cnt0)
        };
        if result != 0 {
            return Err(result as i8);
        }
        Ok(unsafe { std::slice::from_raw_parts(ptr as *const T, self.nelement()) })
    }

    /// The most recently written frame as raw bytes, whatever its type
    /// ([`Shm::atype`] tells how to read them).
    pub fn get_bytes(&mut self) -> Result<&[u8], i8> {
        self.follow();
        let mut ptr: *mut c_void = std::ptr::null_mut();
        let mut idx: u32 = 0;
        let mut cnt0: u64 = 0;
        let result = unsafe {
            sys::daoShmGetData(&mut *self.image, &mut ptr, &mut idx, &mut cnt0)
        };
        if result != 0 {
            return Err(result as i8);
        }
        Ok(unsafe { std::slice::from_raw_parts(ptr as *const u8, self.frame_bytes()) })
    }

    /// The next frame of a FIFO SHM after the last one read by this handle
    /// (waits for a new one first with `wait`). The flag is true when frames
    /// were overwritten before being read (DAO_OVERWRITE).
    pub fn get_data_next<T: DaoType>(&mut self, wait: bool) -> Result<(&[T], bool), i8> {
        self.follow();
        self.check_type::<T>()?;
        if wait {
            let r = unsafe { sys::daoShmWaitData(&mut *self.image) };
            if r != 0 {
                return Err(r as i8);
            }
        }
        let mut ptr: *mut c_void = std::ptr::null_mut();
        let mut idx: u32 = 0;
        let mut cnt0: u64 = 0;
        let result = unsafe {
            sys::daoShmGetDataNext(&mut *self.image, &mut ptr, &mut idx, &mut cnt0)
        };
        let overwritten = result as i32 == sys::DAO_OVERWRITE;
        if result != 0 && !overwritten {
            return Err(result as i8);
        }
        Ok((unsafe { std::slice::from_raw_parts(ptr as *const T, self.nelement()) }, overwritten))
    }

    /// Frame `index` (modulo the FIFO depth) of a FIFO SHM.
    pub fn get_data_at<T: DaoType>(&mut self, index: u32) -> Result<&[T], i8> {
        self.follow();
        self.check_type::<T>()?;
        let mut ptr: *mut c_void = std::ptr::null_mut();
        let idx = index % self.fifo_size().max(1);
        let result = unsafe { sys::daoShmGetDataAt(&mut *self.image, &mut ptr, idx as _) };
        if result != 0 {
            return Err(result as i8);
        }
        Ok(unsafe { std::slice::from_raw_parts(ptr as *const T, self.nelement()) })
    }

    /// The last `n` frames of a FIFO SHM, oldest first (Python: `get_history`).
    pub fn get_history<T: DaoType + Copy>(&mut self, n: u32) -> Result<Vec<Vec<T>>, i8> {
        self.follow();
        self.check_type::<T>()?;
        let depth = self.fifo_size();
        if n < 1 || n > depth {
            return Err(sys::DAO_ERROR as i8);
        }
        let last = unsafe { (*self.image.md).fifo_last_written };
        let first = (last + depth + 1 - n) % depth;
        let mut out = Vec::with_capacity(n as usize);
        for k in 0..n {
            let frame = self.get_data_at::<T>((first + k) % depth)?;
            out.push(frame.to_vec());
        }
        Ok(out)
    }

    /// Point this handle's FIFO reading at the newest frame: (its index, its cnt0).
    pub fn reset_tail(&mut self) -> Result<(u32, u64), i8> {
        let mut idx: u32 = 0;
        let mut cnt0: u64 = 0;
        let r = unsafe { sys::daoShmResetReadTail(&mut *self.image, &mut idx, &mut cnt0) };
        if r == 0 { Ok((idx, cnt0)) } else { Err(r as i8) }
    }

    /// Block until the next frame, on a semaphore of this handle's own (no other
    /// reader waits on it; taken at the first wait, kept until the handle is dropped).
    pub fn wait(&mut self) -> Result<(), i8> {
        self.follow();
        let result = unsafe { sys::daoShmWait(&mut *self.image) };
        if result == 0 { Ok(()) } else { Err(result as i8) }
    }

    /// Block until semaphore `sem_nb` is posted (a new frame is available).
    pub fn wait_sem(&mut self, sem_nb: i32) -> Result<(), i8> {
        self.follow();
        let result = unsafe { sys::daoShmWaitSem(&mut *self.image, sem_nb) };
        if result == 0 { Ok(()) } else { Err(result as i8) }
    }

    /// The SHM's update counter (incremented on every write).
    pub fn counter(&mut self) -> u64 {
        self.follow();
        unsafe { sys::daoShmGetCounter(&mut *self.image) }
    }

    /// The SHM's shape, as declared at creation: a `naxis`-length prefix of
    /// `[size_x, size_y, size_z]` (trailing unused entries are 0).
    pub fn shape(&self) -> [u32; 3] {
        unsafe { (*self.image.md).size }
    }

    /// The path this handle was opened or created with.
    pub fn path(&self) -> &str {
        &self.path
    }

    /// The element type (None: an unknown `atype` code).
    pub fn atype(&self) -> Option<DataType> {
        DataType::from_code(unsafe { (*self.image.md).atype })
    }

    /// The number of axes (1, 2 or 3).
    pub fn naxis(&self) -> u8 {
        unsafe { (*self.image.md).naxis }
    }

    /// The number of elements of a frame.
    pub fn nelement(&self) -> usize {
        unsafe { (*self.image.md).nelement as usize }
    }

    /// The FIFO depth (1: not a FIFO).
    pub fn fifo_size(&self) -> u32 {
        unsafe { (*self.image.md).fifo_size }
    }

    /// The metadata of the newest frame (`None`) or of FIFO frame `index`
    /// (Python: `get_meta_data`).
    pub fn metadata(&mut self, index: Option<u32>) -> Metadata {
        self.follow();
        let seg = match index {
            Some(i) => i % self.fifo_size().max(1),
            None => {
                let mut ptr: *mut c_void = std::ptr::null_mut();
                let mut idx: u32 = 0;
                let mut cnt0: u64 = 0;
                unsafe { sys::daoShmGetData(&mut *self.image, &mut ptr, &mut idx, &mut cnt0) };
                idx
            }
        };
        let (md0, md) = unsafe { (&*self.image.md, &*self.image.md.add(seg as usize)) };
        Metadata {
            name: unsafe { CStr::from_ptr(md.name.as_ptr()) }.to_string_lossy().into_owned(),
            naxis: md.naxis,
            size: md.size,
            nelement: md.nelement,
            atype: md.atype,
            creation_time: md.creation_time,
            last_access: md.last_access,
            atime_ns: unsafe { md.atime.tsfixed.secondlong },
            cnt0: md.cnt0,
            cnt1: md.cnt1,
            cnt2: md.cnt2,
            write: md.write != 0,
            nbkw: md.NBkw,
            sem: md.sem,
            fifo_size: md0.fifo_size,
            fifo_last_written: md0.fifo_last_written,
            layout: md0.layout,
            gpu_device: md0.gpu_device,
            gpu_size: md0.gpu_size,
            gpu_flags: md0.gpu_flags,
        }
    }

    /// The frame ID of the newest frame (cnt2).
    pub fn frame_id(&mut self) -> u64 {
        self.metadata(None).cnt2
    }

    /// The acquisition time of the newest frame.
    pub fn timestamp(&mut self) -> SystemTime {
        let m = self.metadata(None);
        UNIX_EPOCH + Duration::from_nanos(m.atime_ns.max(0) as u64)
    }

    /// As [`Shm::wait`], giving up after `timeout`: Ok(false) on timeout.
    pub fn wait_timeout(&mut self, timeout: Duration) -> Result<bool, i8> {
        self.wait_sem_timeout(sys::DAO_SEM_AUTO, timeout)
    }

    /// As [`Shm::wait_sem`], giving up after `timeout`: Ok(false) on timeout.
    pub fn wait_sem_timeout(&mut self, sem_nb: i32, timeout: Duration) -> Result<bool, i8> {
        self.follow();
        let until = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default() + timeout;
        let ts = sys::timespec { tv_sec: until.as_secs() as _, tv_nsec: until.subsec_nanos() as _ };
        match unsafe { sys::daoShmWaitSemTimeout(&mut *self.image, sem_nb, &ts) } as i32 {
            0 => Ok(true),
            sys::DAO_TIMEOUT => Ok(false),
            r => Err(r as i8),
        }
    }

    /// Wait for the next frame by polling the counter, not on a semaphore
    /// (Python: `spin=True`).
    pub fn wait_counter(&mut self) -> Result<(), i8> {
        self.follow();
        let r = unsafe { sys::daoShmWaitCounter(&mut *self.image) };
        if r == 0 { Ok(()) } else { Err(r as i8) }
    }

    /// This handle's own semaphore (taken at its first wait), or -1.
    pub fn sem(&mut self) -> i32 {
        unsafe { sys::daoShmClaimSem(&mut *self.image) }
    }

    /// Give this handle's semaphore back (dropping the handle does it too).
    pub fn release_sem(&mut self) -> Result<(), i8> {
        let r = unsafe { sys::daoShmReleaseSem(&mut *self.image) };
        if r == 0 { Ok(()) } else { Err(r as i8) }
    }

    /// True if a reader (of any process) waits on semaphore `sem_nb`.
    pub fn sem_in_use(&mut self, sem_nb: i32) -> Result<bool, i8> {
        match unsafe { sys::daoShmSemInUse(&mut *self.image, sem_nb) } {
            r if r < 0 => Err(r as i8),
            r => Ok(r != 0),
        }
    }

    /// The semaphores readers wait on: semaphore -> PIDs. The PIDs are found
    /// on Linux, for the processes this user may inspect (empty: taken, PID
    /// unknown), as in Python.
    pub fn sem_users(&mut self) -> BTreeMap<i32, Vec<i32>> {
        let nsem = unsafe { (*self.image.md).sem } as i32;
        let mut users: BTreeMap<i32, Vec<i32>> = BTreeMap::new();
        for s in 0..nsem {
            if self.sem_in_use(s).unwrap_or(false) {
                users.insert(s, Vec::new());
            }
        }
        #[cfg(target_os = "linux")]
        if !users.is_empty() {
            sem_pids(&self.path, &mut users);
        }
        users
    }

    /// True if the payload of this SHM is on a GPU (daoShmCreateGpu).
    pub fn is_gpu(&self) -> bool {
        unsafe { sys::daoShmIsGpu(&*self.image) != 0 }
    }

    /// The device pointer of a GPU payload in this process (null: none).
    pub fn device_ptr(&self) -> *mut c_void {
        self.image.d_array
    }

    /// Mark the frame as being written, before GPU work on [`Shm::device_ptr`];
    /// [`Shm::commit`] publishes it.
    pub fn begin_write(&mut self) -> Result<(), i8> {
        let r = unsafe { sys::daoShmBeginWrite(&mut *self.image) };
        if r == 0 { Ok(()) } else { Err(r as i8) }
    }

    /// Publish data written on the GPU once the work queued on `stream` (a
    /// CUDA stream, null: the default one) is done. `sync`: wait for the
    /// stream and publish now.
    pub fn commit(&mut self, stream: *mut c_void, sync: bool) -> Result<(), i8> {
        let r = unsafe {
            if sync {
                sys::daoShmCommitSync(&mut *self.image, stream)
            } else {
                sys::daoShmCommit(&mut *self.image, stream)
            }
        };
        if r == 0 { Ok(()) } else { Err(r as i8) }
    }

    fn check_type<T: DaoType>(&self) -> Result<(), i8> {
        if unsafe { (*self.image.md).atype } == T::ATYPE as u8 { Ok(()) } else { Err(ERR_TYPE) }
    }

    fn frame_bytes(&self) -> usize {
        self.nelement() * self.atype().map_or(0, DataType::size)
    }
}

/// Linux: the PIDs holding the semaphores of `users`. A reader holds semaphore s
/// with an open-file-description lock on byte 2^62 + s of the SHM file (dao.c,
/// SEM_LOCK_BASE), listed in /proc/<pid>/fdinfo/<fd>.
#[cfg(target_os = "linux")]
fn sem_pids(path: &str, users: &mut BTreeMap<i32, Vec<i32>>) {
    use std::os::unix::fs::MetadataExt;
    let meta = match std::fs::metadata(path) {
        Ok(m) => m,
        Err(_) => return,
    };
    let d = meta.dev();
    let major = ((d >> 8) & 0xfff) | ((d >> 32) & !0xfff);
    let minor = (d & 0xff) | ((d >> 12) & !0xff);
    let dev = format!(" {:02x}:{:02x}:{} ", major, minor, meta.ino());
    let base: i64 = 1 << 62;
    let procs = match std::fs::read_dir("/proc") {
        Ok(p) => p,
        Err(_) => return,
    };
    for p in procs.flatten() {
        let pid: i32 = match p.file_name().to_string_lossy().parse() {
            Ok(v) => v,
            Err(_) => continue,
        };
        let fds = match std::fs::read_dir(format!("/proc/{}/fdinfo", pid)) {
            Ok(f) => f,
            Err(_) => continue,
        };
        for fd in fds.flatten() {
            let text = match std::fs::read_to_string(fd.path()) {
                Ok(t) => t,
                Err(_) => continue,
            };
            for line in text.lines() {
                if !(line.starts_with("lock:") && line.contains("OFDLCK") && line.contains(&dev)) {
                    continue;
                }
                let start = line.split_whitespace().rev().nth(1).and_then(|v| v.parse::<i64>().ok());
                if let Some(s) = start.map(|v| (v - base) as i32) {
                    if let Some(list) = users.get_mut(&s) {
                        if !list.contains(&pid) {
                            list.push(pid);
                        }
                    }
                }
            }
        }
    }
}

impl Drop for Shm {
    fn drop(&mut self) {
        unsafe {
            sys::daoShmClose(&mut *self.image);
        }
    }
}
