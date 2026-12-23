# daoBase for Windows

How to build and install daoBase on Windows (native, with MSVC). Under WSL, follow the Linux instructions instead.

The quickest way is the automated script (`install-windows-deps.ps1`), which installs every dependency and sets the
environment; then build daoBase with Waf. The manual steps the script automates are described at the end, for reference.

# Dependencies

Required:

| Dependency | Version | Used by |
|---|---|---|
| Microsoft Visual Studio (Build Tools) with the C++ workload | 2022 | the compiler (MSVC) |
| ZeroMQ | 4.3.5 | libdao, libdaoComponent |
| Protocol Buffers (`protoc` and libprotobuf) | 3.20.0 | libdaoProto, daoShmNetd |
| yaml-cpp | 0.8 or later | libdaoComponent |
| pkg-config | any (pkg-config-lite 0.28) | Waf finds ZeroMQ, Protocol Buffers and yaml-cpp with it |
| Python 3 (Miniconda) with numpy | | Waf, the Python binding |
| Waf | 2.0.26 | the build |

Optional (configure says whether it found them, and builds without them):

| Dependency | What it adds |
|---|---|
| libzstd | `daoShmNetd --compress` (without it, daoShmNetd sends and receives raw frames) |
| Rust (`cargo`) and LLVM (`libclang.dll`, e.g. in `C:\Program Files\LLVM\bin`) | the Rust binding (`waf configure --without-rust` skips it) |
| Node.js and node-gyp | the JavaScript binding |
| MATLAB or Octave | the MATLAB binding |

# Automated installation

## Run the script

In PowerShell **run as Administrator** (it installs the Visual Studio Build Tools):

```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
cd path\to\daoBase
.\install-windows-deps.ps1
```

With other locations:

```powershell
.\install-windows-deps.ps1 -InstallDir "D:\my-dao-deps" -DaoRoot "D:\dao" -DaoData "D:\dao-data"
```

Parameters:

- **`-InstallDir`** (default `C:\daoBase-deps`): where the dependencies go
- **`-DaoRoot`** (default `C:\daoBase`): where daoBase is installed (`DAOROOT`)
- **`-DaoData`** (default `C:\daoData`): the DAO data folder (`DAODATA`)
- **`-SkipVisualStudio`**: do not install the Visual Studio Build Tools (already installed)
- **`-SkipAdminCheck`**: run without Administrator rights (with `-SkipVisualStudio`)

It takes 30 to 60 minutes (ZeroMQ and Protocol Buffers are built from source). It can be run again: the steps already
done are skipped, so running it again also adds what a newer version of the script installs (e.g. yaml-cpp).

## What it installs

1. Microsoft Visual Studio Build Tools 2022 (via winget)
2. ZeroMQ 4.3.5, built from source
3. Protocol Buffers 3.20.0, built from source
4. pkg-config-lite 0.28-1, and the `.pc` files of ZeroMQ and Protocol Buffers
5. Miniconda, with the Python packages (numpy, zmq, protobuf 3.20.0, astropy, python-statemachine, statemachine,
   redis, sphinx, screeninfo)
6. yaml-cpp, with conda (conda-forge): it comes with its `.pc` file and its DLL
7. Waf 2.0.26 (a Python script, `C:\daoBase-deps\waf-2.0.26`)

It then sets, for the current user, `DAOROOT`, `DAODATA`, and adds to `PATH`, `PYTHONPATH` and `PKG_CONFIG_PATH` what
the build and DAO need:

| Variable | Added |
|---|---|
| `PATH` | `%DAOROOT%\bin`, `protobuf\bin`, `pkg-config\bin`, `miniconda3`, `miniconda3\Scripts`, `miniconda3\Library\bin` (yaml-cpp DLL, last) |
| `PYTHONPATH` | `%DAOROOT%\python` |
| `PKG_CONFIG_PATH` | `%DAOROOT%\lib\pkgconfig`, `C:\daoBase-deps\lib\pkgconfig` (ZeroMQ, Protocol Buffers), `miniconda3\Library\lib\pkgconfig` (yaml-cpp) |

Two orders matter in `PATH`:

- `protobuf\bin` before `miniconda3\Library\bin`: conda has its own `protoc` and libprotobuf DLL, of another version.
- Miniconda's Python before any other: the script appends to the user `PATH`, so a Python installed from python.org
  (in the user `PATH`) or the Microsoft Store alias comes first; the script warns about it. Move `miniconda3` and
  `miniconda3\Scripts` up in the user `PATH` (Settings, "Edit environment variables for your account"), or use the
  setup scripts below, which put them first.

These are picked up by terminals opened **after** the script. In a terminal already open, load them with one of the
two scripts it writes:

```powershell
. C:\daoBase-deps\setup-dao-env.ps1      # PowerShell (also defines a waf command)
```

```bat
C:\daoBase-deps\setup-dao-env.bat        & rem CMD
```

## Installed layout

```
C:\daoBase-deps\
├── downloads\          # downloaded archives
├── build\              # build folders
├── zeromq\             # ZeroMQ
├── protobuf\           # Protocol Buffers (bin\protoc.exe)
├── pkg-config\         # pkg-config (bin\pkg-config.exe)
├── lib\pkgconfig\      # libzmq.pc, protobuf.pc
├── miniconda3\         # Python; Library\ holds yaml-cpp (bin\, lib\pkgconfig\yaml-cpp.pc)
├── waf-2.0.26          # Waf
├── setup-dao-env.bat   # environment for a CMD session
└── setup-dao-env.ps1   # environment for a PowerShell session
```

# Build

Check first that `python` is Miniconda's (Waf runs with it, and DAO uses its packages):

```powershell
Get-Command python | Select-Object Source        # C:\daoBase-deps\miniconda3\python.exe
```

If not, for this session (Miniconda's Python first, its `Library\bin` last):

```powershell
$env:PATH = "C:\daoBase-deps\miniconda3;C:\daoBase-deps\miniconda3\Scripts;" + (($env:PATH -split ';' | Where-Object { $_ -ne "C:\daoBase-deps\miniconda3\Library\bin" }) -join ';') + ";C:\daoBase-deps\miniconda3\Library\bin"
```

Waf is a Python script, not a command: run it with `python` and its path. The variables are written differently in
PowerShell (`$env:DAOROOT`) and in CMD (`%DAOROOT%`); in PowerShell, `$DAOROOT` is an (empty) PowerShell variable, not
the environment variable.

PowerShell:

```powershell
cd path\to\daoBase
python "C:\daoBase-deps\waf-2.0.26" configure --prefix=$env:DAOROOT
python "C:\daoBase-deps\waf-2.0.26"
python "C:\daoBase-deps\waf-2.0.26" install
```

To type `waf` instead (what `setup-dao-env.ps1` does), in the session or in your PowerShell profile (`notepad $PROFILE`):

```powershell
function waf { python "C:\daoBase-deps\waf-2.0.26" @args }
```

CMD:

```bat
cd path\to\daoBase
python "C:\daoBase-deps\waf-2.0.26" configure --prefix=%DAOROOT%
python "C:\daoBase-deps\waf-2.0.26"
python "C:\daoBase-deps\waf-2.0.26" install
```

`configure` finds MSVC by itself. If it does not, run the commands from the "x64 Native Tools Command Prompt for VS 2022"
(Start menu), which sets up the compiler environment.

## Build options

- `--debug`: debugging support.
- `--without-rust`: do not build the Rust binding even if cargo and libclang are there.
- The address sanitiser (`--sanitizer`) is not available on Windows.

## Check the installation

```powershell
python -c "import dao, numpy as np; s = dao.shm(r'C:\daoData\test.im.shm', np.zeros((4, 4), np.float32)); print(s.get_data())"
```

# Troubleshooting

- **`waf : The term 'waf' is not recognized`**: Waf is not a command, run `python "C:\daoBase-deps\waf-2.0.26" ...`, or
  define the `waf` function above.
- **`Checking for 'yaml-cpp' : not found`**: yaml-cpp is missing, or its `.pc` folder is not in `PKG_CONFIG_PATH`
  (environments set up by an older version of the script). Run the script again, or by hand:

  ```powershell
  C:\daoBase-deps\miniconda3\Scripts\conda.exe install -y --override-channels -c conda-forge yaml-cpp
  $env:PKG_CONFIG_PATH += ";C:\daoBase-deps\miniconda3\Library\lib\pkgconfig"
  $env:PATH += ";C:\daoBase-deps\miniconda3\Library\bin"
  pkg-config --cflags --libs yaml-cpp
  ```

  (the last two lines for this session only; running the script again sets them for good).
- **`protoc.exe is version 35.1 but libprotobuf ... is 3.20.0`**: Waf found another `protoc` (conda's, in
  `miniconda3\Library\bin`) before the one built with Protocol Buffers. Add the line
  `prefix=C:/daoBase-deps/protobuf` at the top of `C:\daoBase-deps\lib\pkgconfig\protobuf.pc` (what the script now
  writes), or give it for one configure: `$env:PROTOC = "C:\daoBase-deps\protobuf\bin\protoc.exe"`. Keep
  `protobuf\bin` before `miniconda3\Library\bin` in `PATH`, so that programs load the 3.20 libprotobuf DLL.
- **`ModuleNotFoundError: No module named 'dao'`**: `waf install` was not run (no `%DAOROOT%\python\dao.py`), or
  `python` is not Miniconda's (`Get-Command python`): another Python (python.org, the Microsoft Store alias) comes first
  in `PATH` and has neither the DAO path nor the packages. Put `C:\daoBase-deps\miniconda3` and its `Scripts` before it
  in the user `PATH`, or run `C:\daoBase-deps\miniconda3\python.exe`.
- **`Checking for 'libzmq'` or `'protobuf'` not found**: `PKG_CONFIG_PATH` does not contain
  `C:\daoBase-deps\lib\pkgconfig`: open a new terminal, or load `setup-dao-env.ps1` / `setup-dao-env.bat`.
- **`--prefix=` empty, files installed in the wrong place**: in PowerShell, write `$env:DAOROOT`, not `$DAOROOT`.
- **A DAO program does not start (missing DLL)**: `PATH` must contain `%DAOROOT%\bin`, `protobuf\bin` and
  `miniconda3\Library\bin` (yaml-cpp).
- **"Execution Policy" errors**: run `Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser` first.
- **The script needs Administrator rights**: to install the Visual Studio Build Tools; with them already installed, use
  `-SkipVisualStudio -SkipAdminCheck`.
- **Python 3.14 `DeprecationWarning` about tar archives**, printed by Waf when it unpacks itself the first time: harmless.

# Limitations

- A SHM cannot be created over a file that exists and is still open in another process (on Linux and macOS it can).
- `daoShmNetd` has no compression unless libzstd is found: `--compress` is accepted, its log says so, and it sends and
  receives raw frames, working with compressing services on other machines all the same.
- Partial reads (`daoShmWaitPart`) with `spin_ns = 0` poll (`Sleep(0)`) instead of sleeping: Windows has no futex shared
  between processes.
- libdaoNuma (NUMA placement) is Linux only.
- The unit tests (`waf --test`) and the documentation are not built on Windows.

# Uninstall

`uninstall-windows-deps.ps1` removes the dependencies and the DAO entries of the environment variables:

```powershell
.\uninstall-windows-deps.ps1                     # PowerShell as Administrator (recommended)
.\uninstall-windows-deps.ps1 -KeepMiniconda      # keep Miniconda
.\uninstall-windows-deps.ps1 -Force              # no confirmation
.\uninstall-windows-deps.ps1 -InstallDir "D:\my-dao-deps" -DaoRoot "D:\dao" -DaoData "D:\dao-data"
```

It removes the dependency installations (ZeroMQ, Protocol Buffers, pkg-config, Waf), the `DAOROOT` and `DAODATA` folders
and variables, the DAO entries of `PATH`, `PYTHONPATH` and `PKG_CONFIG_PATH`, and, after asking, the Visual Studio Build
Tools and Miniconda (with yaml-cpp).

# Manual installation (what the script does)

## Visual Studio

Install the Visual Studio Build Tools 2022 (https://visualstudio.microsoft.com/downloads/) with the "Desktop
development with C++" workload. The commands below run in the "x64 Native Tools Command Prompt for VS 2022".

## ZeroMQ

Download the ZeroMQ 4.3.5 source (https://github.com/zeromq/libzmq/releases/tag/v4.3.5) and build it with CMake:

```bat
cd libzmq-4.3.5
mkdir build
cd build
cmake -G "NMake Makefiles" -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=C:\daoBase-deps\zeromq -DBUILD_TESTS=OFF ..
nmake
nmake install
```

## Protocol Buffers

Download "protobuf-cpp-3.20.0" (https://github.com/protocolbuffers/protobuf/releases/tag/v3.20.0):

```bat
cd protobuf-3.20.0\cmake
mkdir build
cd build
cmake -G "NMake Makefiles" -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=C:\daoBase-deps\protobuf -Dprotobuf_BUILD_TESTS=OFF -Dprotobuf_MSVC_STATIC_RUNTIME=OFF ..
nmake
nmake install
```

## pkg-config

Install a Windows build of pkg-config (pkg-config-lite 0.28-1, https://sourceforge.net/projects/pkgconfiglite/files/)
and add its `bin` folder to `PATH`.

ZeroMQ and Protocol Buffers built this way have no `.pc` file: write them in a folder of your choice
(`C:\daoBase-deps\lib\pkgconfig`), named **`libzmq.pc`** and **`protobuf.pc`** (the names Waf looks for). The `prefix=`
line of `protobuf.pc` tells Waf where the matching `protoc` is (`prefix\bin`): without it, Waf takes the first `protoc`
in `PATH`, which may be another version (conda installs one). Use `/` in the
paths (or `\\`: a single `\` is not understood). Check the library names in the `lib` folders (`libzmq-v143-mt-4_3_5.lib`
for instance: `-llibzmq-v143-mt-4_3_5`).

```
Name: libzmq
Description: ZeroMQ
Version: 4.3.5
Libs: -LC:/daoBase-deps/zeromq/lib -llibzmq-v143-mt-4_3_5
Cflags: -IC:/daoBase-deps/zeromq/include
```

```
prefix=C:/daoBase-deps/protobuf

Name: protobuf
Description: Protocol Buffers
Version: 3.20.0
Libs: -LC:/daoBase-deps/protobuf/lib -llibprotobuf
Cflags: -IC:/daoBase-deps/protobuf/include
```

## Python (Miniconda) and yaml-cpp

Install Miniconda ("Miniconda3 Windows 64-bit", https://docs.anaconda.com/miniconda/), then, in the "Anaconda Prompt
(miniconda3)":

```bat
pip install numpy zmq protobuf==3.20.0 astropy python-statemachine statemachine redis sphinx screeninfo
conda install -y --override-channels -c conda-forge yaml-cpp
```

yaml-cpp lands in `miniconda3\Library`, with its `.pc` file (`Library\lib\pkgconfig`) and its DLL (`Library\bin`).

## Waf

Download Waf 2.0.26 (https://waf.io/waf-2.0.26) and keep it anywhere, e.g. `C:\daoBase-deps\waf-2.0.26`.

## Environment

For every session (or once, as user environment variables). Miniconda's Python comes first, `protobuf\bin` before conda's
`Library\bin`:

```bat
set DAOROOT=C:\daoBase
set DAODATA=C:\daoData
set PATH=C:\daoBase-deps\miniconda3;C:\daoBase-deps\miniconda3\Scripts;%PATH%;%DAOROOT%\bin;C:\daoBase-deps\protobuf\bin;C:\daoBase-deps\pkg-config\bin;C:\daoBase-deps\miniconda3\Library\bin
set PYTHONPATH=%PYTHONPATH%;%DAOROOT%\python
set PKG_CONFIG_PATH=%PKG_CONFIG_PATH%;%DAOROOT%\lib\pkgconfig;C:\daoBase-deps\lib\pkgconfig;C:\daoBase-deps\miniconda3\Library\lib\pkgconfig
```

Then build as in [Build](#build).
