# Testing `pip install` of daoBase

[`run.sh`](run.sh) checks the pip install of daoBase (`pip install daobase`,
then `import dao`) from start to finish. It creates a new venv, installs this
repo into it with pip, and runs these checks:

- the installed files: `libdao`, the Python modules, `daoGpuShmd` and the apps;
- `python -m daobase`: it reports no problem in a clean environment, and it
  detects a `dao.py` in the current directory;
- if the terminal also has a waf install (`DAOROOT`, `PYTHONPATH`,
  `LD_LIBRARY_PATH`), `python -m daobase` detects it;
- a 2-D and a 1-D SHM round trip;
- a GPU SHM served by a `daoGpuShmd` of its own. This is skipped when libdao
  was built without CUDA.

Each check prints PASS, FAIL or SKIP. The script exits with status 0 when no
check failed.

```bash
test/pip/run.sh                      # temporary venv, removed at the end
VENV=~/venvdao test/pip/run.sh       # deletes and recreates ~/venvdao, then keeps it
PYTHON=~/miniconda3/bin/python3 test/pip/run.sh   # a Python that has the venv module
```

Run it from a normal terminal. The checks themselves run with `DAOROOT`,
`PYTHONPATH` and `LD_LIBRARY_PATH` unset. The script touches nothing else:
everything it creates is named `/tmp/pipTest<pid>*`, and it stops only the
`daoGpuShmd` it started.
