# Rust bindings

This crate wraps `libdao`'s SHM API (see
[`../../include/dao.h`](../../include/dao.h)), giving Rust the same
create / open / read / write / close interface as the Python, Julia and
MATLAB bindings in this repo.

Unlike those, this one doesn't hand-transcribe the C structs: `build.rs`
runs [`bindgen`](https://docs.rs/bindgen) over `dao.h` (via `wrapper.h`) at
build time and generates the raw FFI layer (`dao::sys`) from it directly,
so it can't drift out of sync with the real struct layout. [`Shm`], in
`src/lib.rs`, is a small safe wrapper over that raw layer.

## Setup

You need `libclang` installed for `bindgen` to parse `dao.h` (e.g.
`apt install libclang-dev` on Debian/Ubuntu, `dnf install clang-devel`,
`brew install llvm` on macOS).

**With waf** (daoBase's build): when `waf configure` finds cargo and libclang
(`Rust binding (cargo): yes`), `waf` builds this crate against the libdao it
just built, `waf --test` also runs its tests, and `waf install` copies it to
`$DAOROOT/rust/dao`. A program then uses it with, in its `Cargo.toml`:

```toml
[dependencies]
dao = { path = "/path/to/DAOROOT/rust/dao" }
```

`waf configure --without-rust` skips it. The first build fetches bindgen from
crates.io: offline, `waf` warns and goes on without it.

**By hand**, in this folder:

```bash
cargo build
cargo test
```

`build.rs` links against `libdao` by searching, in order:
- `$DAO_LIB_DIR` (set by waf to the libdao it just built)
- `$DAOROOT/lib` and `$DAOROOT/lib64` (an installed daoBase - see
  [the top-level README](../../README.md))
- `../../build/src` (an in-tree `waf build`, no install needed)
- `../../lib`, `../../lib64` (the crate installed in `$DAOROOT/rust/dao`)

## Usage

```rust
use dao::Shm;

// Create a new SHM (or overwrite an existing one).
let mut w = Shm::create::<f32>("/tmp/test.im.shm", &[4, 4])?;

// Attach to an existing SHM from another process.
let mut r = Shm::open("/tmp/test.im.shm")?;

w.set_data(&[1.0f32; 16])?;       // write the next frame
let data: &[f32] = r.get_data()?; // read the latest frame

// Wait for the next frame on a semaphore of this handle's own, then read it.
r.wait()?;
let data: &[f32] = r.get_data()?;
```

The SHM is closed automatically when a `Shm` is dropped. Everything goes
through libdao, as in the Python client (`daoShm.py`):

| | Rust | Python |
|---|---|---|
| Type, shape | `atype()`, `naxis()`, `shape()`, `nelement()`, `fifo_size()` | `image.md` fields |
| Newest frame | `get_data::<T>()` (`Err(ERR_TYPE)` if `T` is not the SHM's type), `get_bytes()` (any type) | `get_data()` |
| Write | `set_data(&[T])`, `set_bytes(&[u8])` (one frame in the SHM's type) | `set_data()` |
| Create | `create::<T>(name, shape)`, `create_with_type(name, shape, DataType)` | `shm(name, data)` |
| FIFO | `create_fifo::<T>(name, shape, depth)`, `get_data_next::<T>(wait)`, `get_data_at::<T>(i)`, `get_history::<T>(n)` (oldest first), `reset_tail()` | `shm(..., depth=N)`, `get_data_next`, `get_data_arbitrary`, `get_history`, `reset_tail` |
| Metadata | `metadata(None)` (newest frame) or `metadata(Some(i))`: a `Metadata` copy; `counter()`, `frame_id()` (cnt2), `timestamp()` | `get_meta_data`, `get_counter`, `get_frame_id`, `get_timestamp` |
| Without opening the SHM | `dao::info(path)`: an `Info` read from the file's header (shape, type, FIFO, GPU, counters of the newest frame; libdao daoShmInfo) | `dao.shm_info(path)` |
| Partial writes / reads | `set_data_part(&[T], position, packet, packet_total, frame)`, `set_data_part_finalize()`, `wait_part::<T>(frame, packet, timeout, spin_ns)` (0 sleep, -1 spin, N spin then sleep), `check_part::<T>(frame, packet)`: a `Part` (`Ready(frame)`, `NotReady`, `Overwritten`, `Timeout`); packet table: `set_part_layout(&start)`, `set_part_layout_uniform(n, first_id)`, `part_range(id)`, `wait_part_range::<T>(...)` | `set_data_part`, `set_data_part_finalize`, `wait_part`, `check_part`, `set_part_layout`, `get_part_range`, `wait_part_range` |
| Waits | `wait()`, `wait_timeout(d)`, `wait_sem(n)`, `wait_sem_timeout(n, d)` (`Ok(false)`: timeout), `wait_counter()` (polls cnt0) | `get_data(check=True, timeout=, spin=)` |
| Semaphores | `sem()`, `release_sem()`, `sem_in_use(n)`, `sem_users()` (semaphore -> PIDs, Linux) | `sem`, `sem_in_use`, `sem_users` |
| GPU SHMs | `is_gpu()`, `device_ptr()`, `begin_write()`, `commit(stream, sync)`; `get_data` reads the host copy libdao refreshes | `is_gpu`, `device_ptr`, `begin_write`, `commit` |
| Restart of the writer | `set_auto_reattach`, `is_stale()`, `reattach(force)`, `generation()` | `is_stale`, `reattach` |

Complex SHMs read as `ComplexF32` / `ComplexF64` (`re`, `im`).
Not in Rust: Python's ZeroMQ `publish` / `subscribe` and the `x=` / `y=`
crops (slice the returned frame instead).

The raw, bindgen-generated bindings (`dao::sys`, including `sys::IMAGE`,
`sys::IMAGE_METADATA`, and every `daoShm*`/`daoSem*` C function) are also
public, for anything `Shm` doesn't cover.

## Example

```bash
cargo run
```

`src/main.rs` creates a SHM, writes to it, reads it back through a second
handle, and lets both close on drop.

## Naming

`Shm` calls `libdao`'s primary API (`daoShmCreate`, `daoShmOpen`,
`daoShmSetData`, `daoShmGetData`, ...). The older C names
(`daoShmImageCreate`, `daoShmShm2Img`, `daoShmImage2Shm`, ...) still exist
in `libdao` for other languages' or projects' compatibility - and are
still reachable via `dao::sys` - but `Shm` doesn't use them.
