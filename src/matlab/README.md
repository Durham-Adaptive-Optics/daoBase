# MATLAB bindings

`daoShm.m` is a MATLAB class wrapping `daomex.c`, a MEX file that calls
`libdao`'s SHM API (see [`../../include/dao.h`](../../include/dao.h)). It
gives MATLAB the same create / open / read / write / close interface as
the Python, Julia and Rust bindings in this repo.

## Setup

`waf configure` looks for MATLAB (`matlab`, and the `mex` next to it) and
Octave (`mkoctfile`); `waf build` then compiles `daomex.c` with each one found
(`daomex.mexa64` for MATLAB, `daomex.mex` for Octave) and `waf install` puts
them, with `daoShm.m`, in `$DAOROOT/matlab`. The MEX files carry an rpath to
`$DAOROOT/lib`, so no `LD_LIBRARY_PATH` is needed:

```matlab
addpath(fullfile(getenv('DAOROOT'), 'matlab'))
```

`waf configure --without-matlab` skips it.

To build the MEX file by hand instead (from this directory), point it at
daoBase's headers and `libdao`:

```matlab
mex daomex.c -I$DAOROOT/include -L$DAOROOT/lib -ldao
```

Or with Octave instead of MATLAB:

```bash
mkoctfile --mex -I$DAOROOT/include -L$DAOROOT/lib -ldao daomex.c
```

(substitute `$DAOROOT` for wherever daoBase was installed - see [the
top-level README](../../README.md) - or point `-I`/`-L` at an in-tree `waf
build`'s `include`/`src` instead). This produces a platform-specific
`daomex.mex*` file (e.g. `daomex.mexa64` on Linux) alongside `daomex.c`.

Add this directory to MATLAB's path (`addpath`), and make sure `libdao.so`
is on your dynamic library path (`LD_LIBRARY_PATH` on Linux) before
starting MATLAB.

## Usage

```matlab
% Create a new SHM (or overwrite an existing one) sized/typed from the array.
w = daoShm('/tmp/test.im.shm', ones(4, 4, 'single'));

% Attach to an existing SHM from another process.
r = daoShm('/tmp/test.im.shm');

w.set_data(2 * ones(4, 4, 'single'));   % write the next frame
data = r.get_data();                    % read the latest frame

% Block until the next frame, on a semaphore of r's own (no other reader
% waits on it), then read it.
data = r.get_data(true);

w.close();
r.close();
```

`daoShm` is a handle class: `close()` releases the SHM (its mapped memory, and
its semaphore for other readers), and MATLAB calls it when the last reference
to the object is cleared (`clear r`, reassigning `r`, the end of a function).
Closing twice is harmless.

## Example

```matlab
example_basic
```

`example_basic.m` creates a SHM, writes to it, reads it back through a
second handle, and closes both.

## Naming

`daomex.c` calls `libdao`'s primary API (`daoShmCreate`, `daoShmOpen`,
`daoShmSetData`, ...). The older C names (`daoShmImageCreate`,
`daoShmShm2Img`, `daoShmImage2Shm`, ...) still exist in `libdao` for other
languages' or projects' compatibility, but this file doesn't use them.
