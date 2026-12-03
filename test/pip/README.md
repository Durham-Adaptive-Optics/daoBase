# Testing `pip install` of daoBase

[`run.py`](run.py) checks the pip install of daoBase (`pip install daobase`,
then `import dao`) from start to finish, on Linux, macOS and Windows. It
creates a new venv, installs this repo into it with pip, and runs these
checks:

- the installed files: `libdao` (`libdao.so`, `libdao.dylib` or `dao.dll`),
  the Python modules, the apps, and `daoGpuShmd` on Linux;
- `python -m daobase`: it reports no problem in a clean environment, and it
  detects a `dao.py` in the current directory;
- if the terminal also has a waf install (`DAOROOT`, `PYTHONPATH`,
  `LD_LIBRARY_PATH`), `python -m daobase` detects it;
- a 2-D and a 1-D SHM round trip;
- a GPU SHM served by a `daoGpuShmd` of its own. This runs only on Linux, and
  is skipped when libdao was built without CUDA.

Each check prints PASS, FAIL or SKIP. The script exits with status 0 when no
check failed. It needs only the Python standard library.

```bash
python3 test/pip/run.py                    # temporary venv, removed at the end
python3 test/pip/run.py --venv ~/venvdao   # deletes and recreates ~/venvdao, then keeps it
python3 test/pip/run.py --python ~/miniconda3/bin/python3   # the Python that makes the venv
```

On Windows, run `py test\pip\run.py`. The "Build Tools for Visual Studio"
(the C++ compiler) must be installed.

Run it from a normal terminal. The checks themselves run with `DAOROOT`,
`PYTHONPATH` and `LD_LIBRARY_PATH` unset. The script touches nothing else:
everything it creates is in a temporary folder, and it stops only the
`daoGpuShmd` it started.
