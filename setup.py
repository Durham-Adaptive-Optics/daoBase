"""pip install of the daoBase Python modules: pip install daobase, then import dao.

Builds libdao (src/c, C only, no dependency beyond libc) and the *_pb2.py of
proto/ (with the protoc of grpcio-tools), and installs them with the modules of
src/python. The C++ libraries, the headers and the other bindings are built by
waf (./install.sh), not by pip.
"""
import glob
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys

from setuptools import Command, setup
from setuptools.command.bdist_wheel import bdist_wheel
from setuptools.command.build import build
from setuptools.dist import Distribution

HERE = os.path.dirname(os.path.abspath(__file__))
PROTOS = ['daoCommand.proto', 'daoLogging.proto', 'daoEvent.proto', 'daoFileServer.proto']
GPU_DAEMON_DIR = os.path.join('build-pip', 'bin')      # relative: data_files wants it so


def version():
    """the VERSION of the wscript"""
    with open(os.path.join(HERE, 'wscript'), encoding='utf-8') as f:
        return re.search(r"^VERSION\s*=\s*'([^']+)'", f.read(), re.M).group(1)


def cuda_include():
    """the CUDA include folder when cuda.h is found (GPU SHMs), else None"""
    if platform.system() != 'Linux' or os.environ.get('DAO_WITHOUT_GPU'):
        return None
    roots = [os.environ.get('CUDA_HOME', ''), os.environ.get('CUDA_PATH', ''), '/usr/local/cuda']
    nvcc = shutil.which('nvcc')
    if nvcc:
        roots.append(os.path.dirname(os.path.dirname(os.path.realpath(nvcc))))
    for root in roots:
        if root and os.path.isfile(os.path.join(root, 'include', 'cuda.h')):
            return os.path.join(root, 'include')
    return None


def protobuf_version():
    """the version of the protobuf runtime of the build environment (that of grpcio-tools)"""
    from google.protobuf import __version__
    return __version__


class build_dao(Command):
    """compiles libdao and generates the *_pb2.py into the build folder"""
    description = 'build libdao and the protobuf modules'
    user_options = []

    def initialize_options(self):
        self.build_lib = None
        self.build_temp = None

    def finalize_options(self):
        self.set_undefined_options('build_py', ('build_lib', 'build_lib'))
        self.set_undefined_options('build', ('build_temp', 'build_temp'))

    def run(self):
        os.makedirs(self.build_lib, exist_ok=True)
        self.build_pb2()
        self.build_libdao()

    def build_pb2(self):
        from grpc_tools import protoc
        proto_dir = os.path.join(HERE, 'proto')
        for proto in PROTOS:
            self.announce(f'protoc {proto}', level=2)
            if protoc.main(['protoc', f'-I{proto_dir}', f'--python_out={self.build_lib}',
                            os.path.join(proto_dir, proto)]) != 0:
                raise RuntimeError(f'protoc failed on {proto}')

    def build_libdao(self):
        system = platform.system()
        if system == 'Linux':
            sources, name = ['dao.c', 'daoGpu.c', 'daoThreadPosix.c'], 'libdao.so'
            flags, libs = ['-shared', '-fPIC', f'-Wl,-soname,{name}'], ['-ldl', '-lpthread', '-lrt']
        elif system == 'Darwin':
            sources, name = ['dao.c', 'daoGpu.c', 'daoThreadPosix.c'], 'libdao.dylib'
            flags, libs = ['-dynamiclib', '-fPIC', f'-Wl,-install_name,@loader_path/{name}'], ['-ldl']
        elif system == 'Windows':
            return self.build_libdao_msvc()
        else:
            raise RuntimeError(f'pip install of daobase is not supported on {system}: use waf')
        cc = shlex.split(os.environ.get('CC', 'cc'))
        cflags = ['-O3', '-pthread', '-Wall', '-Wextra', '-fstack-protector'] + shlex.split(os.environ.get('CFLAGS', ''))
        cflags += ['-I' + os.path.join(HERE, 'include')]
        cuda = cuda_include()
        if cuda:
            cflags += ['-DDAO_HAVE_CUDA', '-I' + cuda]
        self.announce(f'GPU SHM support (cuda.h): {cuda or "no"}', level=2)
        out_dir = os.path.join(self.build_lib, 'daobase')
        os.makedirs(out_dir, exist_ok=True)
        cmd = cc + cflags + flags + [os.path.join(HERE, 'src', 'c', s) for s in sources] \
            + ['-o', os.path.join(out_dir, name)] + libs + shlex.split(os.environ.get('LDFLAGS', ''))
        self.announce(' '.join(cmd), level=2)
        subprocess.check_call(cmd)
        if system == 'Linux':
            # the daemon that keeps the GPU SHM payloads alive, which libdao starts on
            # demand (no CUDA dependency); installed in the bin/ of the environment
            os.makedirs(GPU_DAEMON_DIR, exist_ok=True)
            cmd = cc + ['-O2', '-Wall', '-Wextra', '-I' + os.path.join(HERE, 'include'),
                        os.path.join(HERE, 'src', 'c', 'daoGpuShmd.c'), '-o', os.path.join(GPU_DAEMON_DIR, 'daoGpuShmd')]
            self.announce(' '.join(cmd), level=2)
            subprocess.check_call(cmd)

    def build_libdao_msvc(self):
        """Windows: dao.dll with MSVC, found and set up by setuptools, as for any C
        extension (the "Build Tools for Visual Studio" must be installed). The same
        sources and libraries as the Windows build of waf; no GPU SHMs, no daoGpuShmd."""
        from distutils.ccompiler import new_compiler    # setuptools' own distutils
        compiler = new_compiler()
        sources = [os.path.join(HERE, 'src', 'c', s) for s in ('dao.c', 'daoGpu.c', 'daoThreadWin32.c')]
        objects = compiler.compile(sources, output_dir=self.build_temp,
                                   include_dirs=[os.path.join(HERE, 'include')],
                                   macros=[('_CRT_SECURE_NO_WARNINGS', None)])
        out_dir = os.path.join(self.build_lib, 'daobase')
        os.makedirs(out_dir, exist_ok=True)
        # linked as a C extension is (SHARED_OBJECT, which gives /DLL: link_shared_lib
        # uses the flags of a static library, with no /DLL). export_symbols=[] puts the
        # import library (dao.lib, dao.exp) in build_temp, not in the package; the
        # functions are exported by the DLL_EXPORT of dao.h.
        compiler.link(compiler.SHARED_OBJECT, objects, 'dao.dll', output_dir=out_dir,
                      libraries=['advapi32', 'winmm'], export_symbols=[])


class build_with_dao(build):
    sub_commands = [('build_dao', None)] + build.sub_commands


class BinaryDistribution(Distribution):
    """the wheel holds libdao: platform wheel (linux_x86_64, ...), not py3-none-any"""
    def has_ext_modules(self):
        return True


class bdist_wheel_py3(bdist_wheel):
    """tag py3-none-<platform>: libdao is loaded with ctypes, not as a Python
    extension, so one wheel per platform serves every Python 3 (not cp313-cp313)"""
    def get_tag(self):
        return 'py3', 'none', super().get_tag()[2]


# the modules of src/python, installed at the top level as with waf (import dao,
# import daoShm, ...), so the code that uses them works unchanged
modules = sorted(os.path.splitext(os.path.basename(f))[0] for f in glob.glob(os.path.join(HERE, 'src', 'python', '*.py'))
                 if not os.path.basename(f).startswith('example_'))
# (the *_pb2 modules are written into the build folder by build_dao)

setup(
    version=version(),
    package_dir={'': 'src/python', 'daobase': 'src/python/daobase'},
    py_modules=modules,
    packages=['daobase'],
    scripts=['apps/daoShmSem.py', 'apps/daoServer.py'],
    data_files=[('bin', [os.path.join(GPU_DAEMON_DIR, 'daoGpuShmd')])] if platform.system() == 'Linux' else [],
    # protobuf: the *_pb2.py need a runtime of the version of the protoc that made them
    install_requires=['numpy', 'pyzmq', 'redis', 'pyyaml', 'python-statemachine',
                      f'protobuf>={protobuf_version()},<{int(protobuf_version().split(".")[0]) + 1}'],
    cmdclass={'build_dao': build_dao, 'build': build_with_dao, 'bdist_wheel': bdist_wheel_py3},
    distclass=BinaryDistribution,
)
