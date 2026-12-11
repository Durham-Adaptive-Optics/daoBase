#! /usr/bin/env python
# encoding: utf-8
# Sylvain Cetre and David Barr
import os,glob,platform,shutil
# the following two variables are used by the target "waf dist"
VERSION='0.0.1'
APPNAME='daoBase'

# if you want to cross-compile, use a different command line:
# CC=mingw-gcc AR=mingw-ar waf configure build

top = '.'
build = 'build'
include = 'include'
docs = 'docs'

from waflib import Configure, Logs, Utils, Context, Task
import subprocess
#Configure.autoconfig = True # True/False/'clobber'
from waflib.Tools import waf_unit_test

from build_tools import pkg_tool
def build_docs(conf):
	os.system("doxygen docs/Doxyfile")
	os.system(f"make -C {docs} html")

def clean_docs(conf):
	os.system(f"make -C {docs} clean")

def options(opt):
	opt.load('cxx compiler_c compiler_cxx gnu_dirs waf_unit_test')
 
	opt.add_option('--debug', dest='debug_flag', default=False, action='store_true',
             help='Adds \'-g\' to compiler flags to allow for debuging')
 
	opt.add_option('--sanitizer', dest='sanitizer_flag', default=False, action='store_true',
             help='flags for address sanitsation')
 
	opt.add_option('--test', dest='test_flag', default=False, action='store_true',
             help='flags for running tests')

	opt.add_option('--without-gpu', dest='without_gpu', default=False, action='store_true',
             help='build without GPU SHM support even if CUDA is found')

	opt.add_option('--without-javascript', dest='without_javascript', default=False, action='store_true',
             help='do not build the Node.js binding even if node-gyp is found')

	opt.add_option('--without-matlab', dest='without_matlab', default=False, action='store_true',
             help='do not build the MATLAB/Octave binding (daomex) even if matlab or mkoctfile is found')

def find_protoc(conf):
	# The generated *.pb.h only compile against the libprotobuf headers of the
	# same version, so use the protoc installed next to the libprotobuf that
	# pkg-config found (and not whichever protoc comes first in PATH).
	pc_version = conf.cmd_and_log(conf.env.PKGCONFIG + ['--modversion', 'protobuf']).strip()
	pc_prefix = conf.cmd_and_log(conf.env.PKGCONFIG + ['--variable=prefix', 'protobuf']).strip()
	protoc = conf.find_program('protoc', var='PROTOC', path_list=[os.path.join(pc_prefix, 'bin')], mandatory=False)
	if not protoc:
		protoc = conf.find_program('protoc', var='PROTOC')
	protoc_version = conf.cmd_and_log(protoc + ['--version']).split()[-1]
	# protoc 35.1 <-> libprotobuf 35.1.0, protoc 3.12.4 <-> libprotobuf 3.12.4
	if protoc_version.split('.')[:2] != pc_version.split('.')[:2]:
		conf.fatal(f'{protoc[0]} is version {protoc_version} but libprotobuf (pkg-config, prefix {pc_prefix}) '
				f'is {pc_version}: install the protoc matching that libprotobuf')
	conf.env.PROTOC_VERSION = protoc_version
	conf.msg('protoc version', protoc_version)

def configure(conf):
	conf.load('cxx compiler_c compiler_cxx gnu_dirs waf_unit_test')
	conf.load('build_tools.pkg_tool')
	conf.write_config_header('config.h')

	# -march=native, only if its code runs here: some VMs (UTM on Apple silicon)
	# advertise SVE but fault on it (SIGILL).
	conf.env.MARCH_NATIVE = ['-march=native'] if conf.check_cc(
		fragment="""#ifdef __ARM_FEATURE_SVE
#include <arm_sve.h>
int main(void) { return svcntw() == 0; }
#else
int main(void) { return 0; }
#endif""",
		cflags=['-march=native'], execute=True, mandatory=False,
		msg='Checking that -march=native code runs') else []

	# set required libs 
	conf.check_cfg( package='libzmq',
					args='--cflags --libs',
					uselib_store='ZMQ'
					)

	conf.check_cfg( package='protobuf',
					args='--cflags --libs',
					uselib_store='PROTOBUF'
					)
	find_protoc(conf)

	# network SHMs: zstd compresses frames for slow links (daoShmNetd --compress), optional
	conf.env.HAVE_ZSTD = bool(conf.check_cfg(package='libzstd', args='--cflags --libs',
								uselib_store='ZSTD', mandatory=False))
	conf.msg('daoShmNetd compression (libzstd)', 'yes' if conf.env.HAVE_ZSTD else 'no',
			color='GREEN' if conf.env.HAVE_ZSTD else 'YELLOW')

	conf.check_cfg( package='yaml-cpp',
					args='--cflags --libs',
					uselib_store='YAMLCPP'
					)

	# GPU SHMs: only the CUDA headers are needed at build time; libdao loads
	# the driver (libcuda.so.1) at run time, so it still runs without a GPU.
	conf.env.CUDA_INCLUDE = ''
	if platform.system() == 'Linux' and not conf.options.without_gpu:
		candidates = [os.environ.get('CUDA_HOME', ''), os.environ.get('CUDA_PATH', ''), '/usr/local/cuda']
		nvcc = conf.find_program('nvcc', var='NVCC', mandatory=False)
		if nvcc:
			candidates.append(os.path.dirname(os.path.dirname(os.path.realpath(nvcc[0]))))
		for root in candidates:
			if root and os.path.isfile(os.path.join(root, 'include', 'cuda.h')):
				conf.env.CUDA_INCLUDE = os.path.join(root, 'include')
				break
	conf.msg('GPU SHM support (cuda.h)', conf.env.CUDA_INCLUDE or 'no', color='GREEN' if conf.env.CUDA_INCLUDE else 'YELLOW')

	# Node.js binding (src/javascript): built by node-gyp, optional
	conf.env.NODE_GYP = []
	if not conf.options.without_javascript:
		node = conf.find_program('node', var='NODE', mandatory=False)
		node_gyp = conf.find_program('node-gyp', var='NODE_GYP', mandatory=False)
		if not (node and node_gyp):
			conf.env.NODE_GYP = []
		else:
			# gyp runs in a Python that has its gyp package: the system one
			# (with a conda Python first in PATH, node-gyp fails)
			conf.find_program('python3', var='GYP_PYTHON', path_list=['/usr/bin'], mandatory=False)
	conf.msg('Node.js binding (node-gyp)', 'yes' if conf.env.NODE_GYP else 'no',
			color='GREEN' if conf.env.NODE_GYP else 'YELLOW')

	# MATLAB / Octave binding (src/matlab, daomex): built with each one found, optional.
	# MATLAB's mex is taken next to the matlab executable: a `mex` in PATH may be TeX's.
	conf.env.MKOCTFILE = []
	conf.env.MATLAB_MEX = []
	if not conf.options.without_matlab:
		if not conf.find_program('mkoctfile', var='MKOCTFILE', mandatory=False):
			conf.env.MKOCTFILE = []
		matlab = conf.find_program('matlab', var='MATLAB', mandatory=False)
		if matlab:
			mex = os.path.join(os.path.dirname(os.path.realpath(matlab[0])), 'mex')
			if os.access(mex, os.X_OK):
				conf.env.MATLAB_MEX = [mex]
	conf.msg('MATLAB binding (mex)', conf.env.MATLAB_MEX[0] if conf.env.MATLAB_MEX else 'no',
			color='GREEN' if conf.env.MATLAB_MEX else 'YELLOW')
	conf.msg('Octave binding (mkoctfile --mex)', 'yes' if conf.env.MKOCTFILE else 'no',
			color='GREEN' if conf.env.MKOCTFILE else 'YELLOW')

	# add some custom locations
	conf.env.PYTHONDIR		= f'{conf.env.PREFIX}/python'
	conf.env.DATADIR		= f'{conf.env.PREFIX}/data'
	conf.env.PKGCONFIGDIR	= f'{conf.env.LIBDIR}/pkgconfig'
	conf.env.JULIADIR		= f'{conf.env.PREFIX}/julia'
	conf.env.NODEDIR		= f'{conf.env.PREFIX}/lib/node_modules/dao'
	conf.env.MATLABDIR		= f'{conf.env.PREFIX}/matlab'

def build_javascript(task):
	"""node-gyp rebuild in src/javascript, linking the libdao of this build, then
	copy the addon to the build directory"""
	bld = task.generator.bld
	src = bld.path.find_dir('src/javascript').abspath()
	env = dict(os.environ)
	env['DAOROOT'] = bld.env.PREFIX            # rpath of the installed addon
	if bld.env.GYP_PYTHON:
		env['PYTHON'] = bld.env.GYP_PYTHON[0]
	run = subprocess.run(bld.env.NODE_GYP + ['rebuild'], cwd=src, env=env,
			stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
	if run.returncode:
		Logs.error(run.stdout)
		return run.returncode
	shutil.copyfile(os.path.join(src, 'build', 'Release', 'dao.node'), task.outputs[0].abspath())

def matlab_mexext():
	"""MATLAB's MEX file extension on this platform (what mexext returns)."""
	system, machine = platform.system(), platform.machine().lower()
	if system == 'Darwin':
		return 'mexmaca64' if machine in ('arm64', 'aarch64') else 'mexmaci64'
	if system == 'Windows':
		return 'mexw64'
	return 'mexa64'

def build_mex(task):
	"""daomex.c -> the MEX file of MATLAB (mex) or Octave (mkoctfile --mex), linking
	the libdao of this build, with an rpath to the installed one"""
	bld = task.generator.bld
	src = task.inputs[0].abspath()
	out = task.outputs[0]
	flags = ['-I' + bld.path.find_dir('include').abspath(), '-I' + bld.bldnode.abspath(),
			'-L' + bld.bldnode.find_dir('src').abspath(), '-ldao']
	rpath = f'-Wl,-rpath,{bld.env.LIBDIR}'
	if out.suffix() == '.mex':                  # Octave
		cmd = bld.env.MKOCTFILE + ['--mex'] + flags + [rpath, '-o', out.abspath(), src]
	else:                                       # MATLAB
		cmd = bld.env.MATLAB_MEX + flags + [f'LDFLAGS=$LDFLAGS {rpath}',
				'-outdir', out.parent.abspath(), '-output', 'daomex', src]
	# objects in the build folder, not next to the source
	run = subprocess.run(cmd, cwd=out.parent.abspath(), stdout=subprocess.PIPE,
			stderr=subprocess.STDOUT, text=True)
	if run.returncode:
		Logs.error(run.stdout)
		return run.returncode

def build(bld):
	bld.env.DEFINES=['WAF=1']
	Logs.info("Building proto files...")
	bld.recurse('proto')
	Logs.info("Recursing into src...")
	bld.recurse('src')
 
	# install header files
	header_files = glob.glob('build/*.h')
	for file in header_files:
		bld.install_files(bld.env.INCLUDEDIR, file, relative_trick=False)
    # install python files
	python_files = glob.glob('build/*.py')
	for file in python_files:
		bld.install_files(bld.env.PYTHONDIR, file, relative_trick=False)
    # install python files
	build_files = glob.glob('build_tools/*.py')
	for file in build_files:
		bld.install_files(f'{bld.env.PYTHONDIR}/build_tools', file, relative_trick=False)
	#pkgconfig 
	pc_files = glob.glob('build/*.pc')
	for file in pc_files:
		bld.install_files(bld.env.PKGCONFIGDIR, file, relative_trick=False)
	# include
	files = glob.glob('include/*.h')
	for file in files:
		bld.install_files(bld.env.INCLUDEDIR, file, relative_trick=False)
	files = glob.glob('include/*.hpp')
	for file in files:
		bld.install_files(bld.env.INCLUDEDIR, file, relative_trick=False)
	# src
	files = glob.glob('src/python/*.py')
	for file in files:
		bld.install_files(bld.env.PYTHONDIR, file, relative_trick=False)

	files = glob.glob('src/julia/*.jl')
	for file in files:
		bld.install_files(bld.env.JULIADIR, file, relative_trick=False)

	# Node.js binding: $PREFIX/lib/node_modules/dao (NODE_PATH=$DAOROOT/lib/node_modules)
	if bld.env.NODE_GYP:
		bld.add_group()                         # after libdao is built
		js = bld.path.find_dir('src/javascript')
		bld(rule=build_javascript,
			source=js.ant_glob('daoShm.c binding.gyp') + [bld.path.find_node('include/dao.h')],
			target='javascript/dao.node')
		bld.install_files(bld.env.NODEDIR, js.ant_glob('index.js index.d.ts package.json README.md'))
		bld.install_files(f'{bld.env.NODEDIR}/build/Release', 'javascript/dao.node')
	# MATLAB / Octave binding: $PREFIX/matlab (addpath(fullfile(getenv('DAOROOT'), 'matlab')))
	if bld.env.MKOCTFILE or bld.env.MATLAB_MEX:
		bld.add_group()                         # after libdao is built
		ml = bld.path.find_dir('src/matlab')
		targets = []
		if bld.env.MKOCTFILE:
			targets.append('matlab/octave/daomex.mex')
		if bld.env.MATLAB_MEX:
			targets.append(f'matlab/daomex.{matlab_mexext()}')
		for target in targets:
			bld(rule=build_mex, source=[ml.find_node('daomex.c'), bld.path.find_node('include/dao.h')],
				target=target)
		bld.install_files(bld.env.MATLABDIR, targets + ml.ant_glob('*.m README.md'))
	# apps
	files = glob.glob('apps/*.py')
	for file in files:
		bld.install_files(bld.env.BINDIR, file, chmod=0o0755, relative_trick=False)
	# gui
	files = glob.glob('gui/*.ui')
	for file in files:
		bld.install_files(bld.env.DATADIR, file, relative_trick=False)
	files = glob.glob('gui/*.py')
	for file in files:
		bld.install_files(bld.env.BINDIR, file, chmod=0o0755, relative_trick=False)
	# script
	files = glob.glob('scripts/*')
	for file in files:
		bld.install_files(bld.env.BINDIR, file, chmod=0o0755, relative_trick=False)
	# logo
	files = glob.glob('logo/*.png')
	for file in files:
		bld.install_files(bld.env.DATADIR, file, relative_trick=False)
	
	# uncommment to run tests
#	bld(features='test', source='test/daoBaseTestEvent.py', target='daoBaseTestEvent', 
#        exec_command='python -m pytest ${SRC}')
	if bld.options.test_flag:
		bld.recurse('test')
		bld.add_post_fun(waf_unit_test.summary)
		bld.add_post_fun(waf_unit_test.set_exit_code) # make waf exit with failure code if a test fails (used for CI pipeline).
