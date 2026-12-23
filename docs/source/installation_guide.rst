Installation Guide
==================


This guide provides comprehensive installation instructions for DAO (Durham Adaptive Optics) on Linux, macOS, and Windows platforms.

Get the source code
===================

The DAO source code is hosted on GitHub. The recommended way to obtain the code is to clone the repository with git. Below are a few common options — pick the one that suits your environment.

Clone (SSH)
-----------

.. code-block:: bash

   git clone git@github.com:Durham-Adaptive-Optics/daoBase.git ~/daoBase
   cd ~/daoBase


.. note::
   For Windows build instructions, see the dedicated :ref:`windows-installation` section below.

Prerequisites
=============

Linux (RedHat-based distributions)
-----------------------------------

For RedHat-based distributions (CentOS, RHEL, Fedora):

.. code-block:: bash

   yum install openssl-devel protobuf-devel gsl-devel numactl-devel glibc-devel ncurses-devel redis gtest-devel zeromq zeromq-devel

Linux (Ubuntu/Debian)
----------------------

For Ubuntu and Debian-based distributions:

.. code-block:: bash

   sudo apt install -y libtool pkg-config build-essential autoconf automake python3 python-is-python3 libssl-dev libncurses5-dev libncursesw5-dev redis libgtest-dev libgsl-dev libzmq3-dev protobuf-compiler numactl libnuma-dev libzstd-dev

``libzstd`` is optional: without it ``daoShmNetd`` builds without ``--compress`` (see
:doc:`shm_net`).

macOS
-----

You need Homebrew for package management on macOS:

.. code-block:: bash

   brew install pkg-config zeromq protobuf gsl zstd

If you use Anaconda, there could be a conflict between protobuf versions, so uninstall the conda version:

.. code-block:: bash

   conda uninstall libprotobuf

Linux ARM64
-----------

ARM64 systems may encounter protobuf version mismatches. The recommended solution is to rebuild from source.

First, install Abseil:

.. code-block:: bash

   git clone https://github.com/abseil/abseil-cpp.git
   cd abseil-cpp
   mkdir build && cd build
   cmake .. -DCMAKE_POSITION_INDEPENDENT_CODE=ON -DCMAKE_BUILD_TYPE=Release
   make -j$(nproc)
   sudo make install

Then install Protocol Buffers:

.. code-block:: bash

   wget https://github.com/protocolbuffers/protobuf/releases/download/v25.3/protobuf-25.3.tar.gz
   tar zxvf protobuf-25.3.tar.gz
   cd protobuf-25.3
   mkdir -p cmake/build
   cd cmake/build

   cmake ../.. \
     -DCMAKE_POSITION_INDEPENDENT_CODE=ON \
     -Dprotobuf_BUILD_TESTS=OFF \
     -Dprotobuf_ABSL_PROVIDER=package

   make -j$(nproc)
   sudo make install
   sudo ldconfig

Build System (Waf)
==================

DAO uses the Waf build system. Install it as follows:

.. code-block:: bash

   mkdir ~/bin
   cd ~/bin
   wget https://waf.io/waf-2.0.26
   ln -s waf-2.0.26 waf
   chmod u+x *

Add ``$HOME/bin`` to your PATH environment variable.

Python Environment
==================

A Python installation is required. We recommend Miniconda, but any Python distribution will work.

Linux x86_64
-------------

.. code-block:: bash

   mkdir -p ~/miniconda3
   wget https://repo.anaconda.com/miniconda/Miniconda3-latest-Linux-x86_64.sh -O ~/miniconda3/miniconda.sh
   bash ~/miniconda3/miniconda.sh -b -u -p ~/miniconda3
   rm -rf ~/miniconda3/miniconda.sh
   ~/miniconda3/bin/conda init bash
   ~/miniconda3/bin/conda init zsh

Linux ARM64
-----------

.. code-block:: bash

   mkdir -p ~/miniconda3
   curl -L https://repo.anaconda.com/miniconda/Miniconda3-latest-Linux-aarch64.sh -o ~/miniconda3/miniconda.sh
   bash ~/miniconda3/miniconda.sh -b -u -p ~/miniconda3
   rm -rf ~/miniconda3/miniconda.sh
   ~/miniconda3/bin/conda init bash
   ~/miniconda3/bin/conda init zsh

macOS ARM64
-----------

.. code-block:: bash

   mkdir -p ~/miniconda3
   curl -L https://repo.anaconda.com/miniconda/Miniconda3-latest-MacOSX-arm64.sh -o ~/miniconda3/miniconda.sh
   bash ~/miniconda3/miniconda.sh -b -u -p ~/miniconda3
   rm -rf ~/miniconda3/miniconda.sh
   ~/miniconda3/bin/conda init bash
   ~/miniconda3/bin/conda init zsh

Python Packages
================

Install the required Python packages:

.. code-block:: bash

   pip install posix_ipc zmq protobuf==3.20.0 astropy python-statemachine statemachine redis numpy sphinx screeninfo

.. note::

   **daoServer** (the distributed SHM registry daemon) requires ``redis``,
   ``zmq``, and ``numpy`` — all of which are included in the command above.
   A running **Redis server** is also required on at least one machine in the
   cluster; see :doc:`daoServer` for installation instructions and usage.

For macOS, check your protoc version and install the corresponding protobuf:

.. code-block:: bash

   protoc --version
   # If version is 29.3, install:
   pip install protobuf==5.29.3

Environment Variables
=====================

Linux/macOS
-----------

Add these environment variables to your shell configuration file (``.bashrc``, ``.zshrc``, etc.):

.. code-block:: bash

   export DAOROOT=$HOME/DAOROOT
   export DAODATA=$HOME/DAODATA
   export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:$DAOROOT/lib:$DAOROOT/lib64
   export PATH=$PATH:$HOME/bin:$HOME/DAOROOT/bin
   export PYTHONPATH=$PYTHONPATH:$DAOROOT/python
   export PKG_CONFIG_PATH=$PKG_CONFIG_PATH:$DAOROOT/lib/pkgconfig

For macOS, add these additional variables:

.. code-block:: bash

   export DYLD_LIBRARY_PATH=$DYLD_LIBRARY_PATH:/opt/homebrew/lib
   export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:/opt/homebrew/lib
   export CPLUS_INCLUDE_PATH=$CPLUS_INCLUDE_PATH:/opt/homebrew/include
   export C_INCLUDE_PATH=$C_INCLUDE_PATH:/opt/homebrew/include
   export CPATH=$CPATH:/opt/homebrew/include
   export PKG_CONFIG_PATH=/opt/homebrew/lib/pkgconfig

.. important::
   Ensure that the DAOROOT directory exists:
   
   .. code-block:: bash
   
      mkdir $HOME/DAOROOT

Building DAO
============

Once all prerequisites are installed and environment variables are set:

.. code-block:: bash

   waf configure --prefix=$DAOROOT
   waf
   waf install

Build Options
=============

Debug Build
-----------

To build with debugging support:

.. code-block:: bash

   waf build --debug

Address Sanitizer
-----------------

For development and debugging (developers only):

.. code-block:: bash

   waf build --sanitizer

Unit Tests
----------

To build and run unit tests:

.. code-block:: bash

   waf --test

Documentation
=============

To build the documentation (requires Doxygen and Sphinx):

.. code-block:: bash

   waf build_docs

To clean the documentation build:

.. code-block:: bash

   waf clean_docs

.. _windows-installation:

Windows Installation
====================

daoBase builds natively on Windows with MSVC. The full instructions, including the manual installation of each
dependency and a troubleshooting list, are in ``windows-build.md`` at the top of the daoBase repository; under WSL,
follow the Linux instructions instead.

Dependencies
------------

Required: Visual Studio Build Tools 2022 (C++ workload), ZeroMQ 4.3.5, Protocol Buffers 3.20.0, yaml-cpp (0.8 or later),
pkg-config, Python 3 with numpy (Miniconda), Waf 2.0.26.

Optional: libzstd (``daoShmNetd --compress``), Rust with LLVM's ``libclang.dll`` (the Rust binding; ``--without-rust``
skips it), Node.js / node-gyp, MATLAB or Octave.

Automated installation
----------------------

In PowerShell run as Administrator, from the daoBase folder:

.. code-block:: powershell

   Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
   .\install-windows-deps.ps1          # -InstallDir, -DaoRoot, -DaoData to change the locations

It builds ZeroMQ and Protocol Buffers, installs pkg-config, Miniconda with the Python packages, yaml-cpp (conda-forge)
and Waf in ``C:\daoBase-deps``, and sets ``DAOROOT``, ``DAODATA``, ``PATH``, ``PYTHONPATH`` and ``PKG_CONFIG_PATH`` for
the user (``PKG_CONFIG_PATH`` includes ``miniconda3\Library\lib\pkgconfig`` for yaml-cpp, ``PATH``
``miniconda3\Library\bin`` for its DLL). Open a new terminal afterwards, or load ``C:\daoBase-deps\setup-dao-env.ps1``
(PowerShell) / ``setup-dao-env.bat`` (CMD). Running the script again skips what is already installed.

Building on Windows
-------------------

``python`` must be Miniconda's (``Get-Command python``): a Python from python.org or the Microsoft Store alias may come
first in ``PATH`` (the script warns about it; ``setup-dao-env.ps1`` puts Miniconda first). In ``PATH``, ``protobuf\bin``
must come before ``miniconda3\Library\bin`` (conda's own protoc and libprotobuf are another version).

Waf is a Python script: run it with ``python`` and its path. In PowerShell the environment variable is
``$env:DAOROOT`` (``$DAOROOT`` is an empty PowerShell variable):

.. code-block:: powershell

   python "C:\daoBase-deps\waf-2.0.26" configure --prefix=$env:DAOROOT
   python "C:\daoBase-deps\waf-2.0.26"
   python "C:\daoBase-deps\waf-2.0.26" install

In CMD, use ``--prefix=%DAOROOT%``. If ``configure`` does not find MSVC, run from the "x64 Native Tools Command Prompt
for VS 2022".

Windows Limitations
-------------------

- The documentation and the unit tests (``waf --test``) are not built on Windows; the address sanitiser is not available.
- A SHM cannot be created over a file still open in another process.
- ``daoShmNetd`` has no compression without libzstd (it still exchanges raw frames with compressing services).
- Partial reads (``daoShmWaitPart``) with ``spin_ns = 0`` poll instead of sleeping.
- libdaoNuma is Linux only.

Troubleshooting
===============

common errors:

.. code-block:: console

  daoLogging.pb.h:15:2: error: #error "This file was generated by a newer version of protoc which is"
     15 | #error "This file was generated by a newer version of protoc which is"
        |  ^~~~~
  daoLogging.pb.h:16:2: error: #error "incompatible with your Protocol Buffer headers. Please update"
     16 | #error "incompatible with your Protocol Buffer headers. Please update"
        |  ^~~~~
  daoLogging.pb.h:17:2: error: #error "your headers."
     17 | #error "your headers."
        |  ^~~~~
  In file included from daoLogging.pb.cc:4:
  daoLogging.pb.h:29:10: fatal error: google/protobuf/generated_message_tctable_decl.h: No such file or directory
     29 | #include "google/protobuf/generated_message_tctable_decl.h"
        |          ^~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
  compilation terminated.

This is caused by the wrong protoc being used and typcally the one comes with anaconda.


fix by

.. code-block:: shell

  which protoc

.. code-block:: shell

  protoc --version

.. code-block:: shell

  conda uninstall protobuf

.. code-block:: shell

  rm $(which protoc)

Then install the correct protoc.
