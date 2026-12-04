"""Files of the pip install of daoBase (pip install daobase).

The Python API is the module dao (import dao). This package only holds libdao,
which daoShm loads from here when daoBase was installed with pip.
"""
import os
import sys

try:
    from importlib.metadata import version as _version
    __version__ = _version('daobase')
except Exception:                       # not installed with pip
    __version__ = 'unknown'


# the file name of libdao in this package, per platform (see setup.py)
LIBDAO_NAME = {'darwin': 'libdao.dylib', 'win32': 'dao.dll'}.get(sys.platform, 'libdao.so')


def libdao_path():
    """the path of the libdao of the pip install, or None"""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), LIBDAO_NAME)
    return path if os.path.isfile(path) else None
