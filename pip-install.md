# Installing the daoBase Python API with pip

`pip install` gives you the Python API of daoBase (`import dao`) in any Python
environment, such as a venv, with no conda, no waf and no `DAOROOT`. It works
on Linux (x86_64 and arm64), macOS and Windows.

- **What you get:**
  - the Python modules (`dao`, `daoShm`, `daoLog`, ...);
  - `libdao`, built on your machine;
  - the apps `daoServer.py`, `daoShmSem.py` and `daoShmNet.py`;
  - `daoShmNetd`, the service of the network SHMs (section 7);
  - on Linux, `daoGpuShmd`, for GPU SHMs.
- **What you don't get:** the C++ library, the headers, the C tools and the
  other language bindings. For those, use the waf install (`./install.sh`, see
  the [README](README.md)).

A SHM created by a pip install can be read by a waf install, and the other way
around.

## 1. Prerequisites

pip builds `libdao` from its C sources, so you need a C compiler, plus git and
Python 3 with `venv`.

### Linux

Debian or Ubuntu:

```bash
sudo apt install build-essential git python3 python3-venv libzstd-dev    # libzstd: optional, daoShmNetd --compress
```

Fedora, Rocky or RHEL:

```bash
sudo dnf install gcc git python3
```

GPU SHMs are built in when the CUDA toolkit (`cuda.h`) is found at build time,
in `$CUDA_HOME`, `$CUDA_PATH`, `/usr/local/cuda` or next to `nvcc`. The CUDA
toolkit is optional: without it, everything except GPU SHMs works.

### macOS

```bash
xcode-select --install        # the C compiler (cc)
```

The `python3` of macOS, Homebrew or Miniconda all work. macOS has no GPU SHMs.

### Windows, starting from a new installation

Everything below runs in PowerShell. `winget` comes with Windows 10 and 11.

1. Install git, Python and the C compiler (MSVC):

   ```powershell
   winget install Git.Git
   winget install Python.Python.3.13
   winget install Microsoft.VisualStudio.2022.BuildTools --override "--quiet --wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
   ```

   The Build Tools take several GB and 10 to 20 minutes to install. Accept the
   administrator prompt. If Visual Studio is already installed with "Desktop
   development with C++", you can skip that line.

2. **Close PowerShell and open a new one**, so that it finds the new
   programs, then check them:

   ```powershell
   git --version          # git version 2.x
   py --version           # Python 3.13.x
   ```

3. Allow the activation script of a venv to run, once for your user:

   ```powershell
   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
   ```

Windows has no GPU SHMs.

Python 3.13 and 3.14 have both been tested on Windows. Several Python versions
can be installed side by side. Choose one with `py`: `py --list` shows them,
and `py -3.13` runs 3.13. For a Python version newer than 3.14, check first
that it works: `grpcio-tools`, used at build time, has Windows wheels for a new
Python version only some time after its release.

## 2. Install

Create a venv and activate it.

Linux and macOS:

```bash
python3 -m venv ~/venvdao
source ~/venvdao/bin/activate
```

Windows:

```powershell
py -3.13 -m venv $HOME\venvdao
& $HOME\venvdao\Scripts\Activate.ps1
```

Then install daobase. These commands are the same on every system. To install
from GitHub, with no clone:

```bash
pip install "git+https://github.com/Durham-Adaptive-Optics/daoBase.git@main"
```

To install from a clone of daoBase instead:

```bash
git clone https://github.com/Durham-Adaptive-Optics/daoBase.git
pip install ./daoBase
```

The install takes about a minute: most of it is the build of `libdao`. It ends
with `Successfully installed daobase-...`.

The pip package is named `daobase`. In Python, you import it as `dao`.

## 3. Check the install

```bash
python -m daobase
```

This prints the `dao.py`, the `libdao` and the `daoGpuShmd` that this Python
uses. It ends with:

```
OK: this Python uses the pip install of daobase.
```

To try a SHM:

```bash
python -c "import dao, numpy as np; w = dao.shm('test.im.shm', np.ones((2, 3), np.float32)); print(dao.shm('test.im.shm').get_data())"
```

This prints a 2 × 3 array of ones. Delete `test.im.shm` afterwards.

On Windows, a SHM is a real file at the path you give: use full paths. The
log file of daoShm is `%TEMP%\daolog.txt` on Windows, and `/tmp/daolog.txt`
elsewhere.

## 4. A terminal uses either the waf install or pip, never both

The waf environment (`DAOROOT`, `PYTHONPATH`, `LD_LIBRARY_PATH`, often set in
`~/.bashrc` by `install.sh`) takes priority over the venv, and nothing tells
you so. Python then imports `$DAOROOT/python/dao.py` and the waf `libdao`, even
inside the venv. `python -m daobase` shows it, with warnings, and exits with
status 1.

To use the venv in such a terminal, unset the waf variables first:

```bash
unset PYTHONPATH LD_LIBRARY_PATH DAOROOT                # Linux, macOS
```

```powershell
Remove-Item Env:PYTHONPATH, Env:DAOROOT -ErrorAction SilentlyContinue   # Windows
```

This lasts until you close the terminal.

## 5. The complete test

[`test/pip/run.py`](test/pip/README.md) tests the install from start to
finish:

- it creates a new venv and installs the clone into it;
- it checks the installed files and `python -m daobase`;
- it runs SHM round trips;
- it shares a SHM between two `daoShmNetd` of its own, as two machines would;
- on Linux with GPU support, it tests a GPU SHM with a `daoGpuShmd` of its own.

It removes everything it created at the end. From a clone of daoBase:

```bash
python3 test/pip/run.py                  # Linux, macOS
```

```powershell
py -3.13 test\pip\run.py                 # Windows
```

Each check prints PASS, FAIL or SKIP. The result should end with `0 failed`.
These are the results of the tests made so far:

| Platform | Result | Skipped |
|---|---|---|
| Linux x86_64, with a GPU | 23 passed | none |
| Linux arm64 | 17 passed, before the network SHMs (expected now: 20) | GPU (no CUDA) |
| macOS | 16 passed, before the network SHMs (expected now: 19) | GPU |
| Windows, Python 3.13 and 3.14 | 15 passed, before the network SHMs (expected now: 18) | GPU, and the waf environment check |

The check "python -m daobase detects the waf environment of this terminal"
runs only when the terminal has a waf install (`DAOROOT` set). When it runs,
it lists what the diagnostic found. That list is expected: the check sets the
waf variables on purpose, and the other checks run without them.

## 6. GPU SHMs (Linux)

- `libdao` starts `daoGpuShmd` when needed. It looks for it in
  `$DAO_GPU_DAEMON`, then in `$DAOROOT/bin`, then on `PATH`. If a daemon is
  already running on the socket, `libdao` uses that one.
- The socket is `/tmp/daoGpuShmd-<uid>.sock`. Set `DAO_GPU_SOCKET` to use a
  separate one.
- `python -m daobase` lists the running daemons, with their program and
  socket. To stop one, use `kill <pid>`. `pkill -f <path>` does not find it,
  because `libdao` starts it by name.
- To build without GPU support, set `DAO_WITHOUT_GPU=1` when you run
  `pip install`.

## 7. Network SHMs

`daoShmNetd` makes the SHMs of other machines local. Each machine runs one; a
SHM of another machine then opens by its name, as a local one (a copy with the
same name, kept up to date by the service). See the daoBase docs, "Network SHMs".

```bash
daoShmNet.py start          # on each machine
daoShmNet.py ls             # every SHM of the network
python -c "import dao; print(dao.shm('rtc1:dm1Cmd').get_data())"   # the SHM dm1Cmd of machine rtc1
```

- `daoShmNetd` of the pip install has libdao built in: it needs nothing beyond
  the system's C library.
- A copy receives at most 25 frames a second by default (a smooth display). The
  service sets it: `daoShmNet.py start --rate 0` for every frame (a machine running
  control loops), or `--rate NAME=HZ` for one SHM.
- Over a slow link (Wi-Fi), `daoShmNet.py start --compress zstd` on the reading
  machine has the owners compress the frames it receives (lossless). The build
  uses libzstd when it finds it (`libzstd-dev`, `brew install zstd`); without it,
  frames go raw.
- Run the service as the user who runs the dao programs, not as root: the copies
  belong to that user.
- A service of a pip install and one of a waf install work together.
- The machines need TCP 7710 and UDP 7711 open between them.
- `python -m daobase` shows which `daoShmNetd` would start, and whether one runs.

## 8. Troubleshooting

| What you see | What to do |
|---|---|
| `Microsoft Visual C++ 14.0 or greater is required`, or `cl.exe` not found (Windows) | Install the Build Tools with the C++ workload (section 1), then open a new PowerShell. |
| `cc: not found` or `command 'cc' failed` | Install a C compiler: `build-essential`, `gcc`, or `xcode-select --install` on macOS. |
| `python -m daobase` says `dao comes from PYTHONPATH` | A waf environment is active: see section 4. |
| `dao comes from the current directory` | There is a `dao.py` in the folder you run from. Run from another folder. |
| `import dao` gives `<module 'dao' (namespace)>` | daobase is not installed in this Python, and the current folder has a subfolder named `dao`. Activate the venv. |
| The build of `grpcio-tools` fails, or takes very long | No wheel exists for your Python version yet. Use a tested Python version: 3.13 or 3.14. |
| protobuf version conflict | daobase needs protobuf 7. The conda environment made by `install.sh` pins an older protobuf. Do not install daobase in that environment: use a venv. |
| `activate.ps1 cannot be loaded because running scripts is disabled` | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`. |

## Uninstall

```bash
pip uninstall daobase
```

You can also delete the venv folder.
