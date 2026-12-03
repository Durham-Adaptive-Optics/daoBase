% Tests of the follow of a SHM recreated by a pipeline restart, MATLAB binding
% (src/matlab: daoShm.m, daomex.c): off by default; turned on, get_data, set_data
% and get_counter re-open a SHM whose file was removed and made again. The writer runs in another
% process (Python, daoShm.py), as a pipeline does. daomex is built here, in a
% temporary folder (mkoctfile --mex on Octave, mex on MATLAB).
%
% Needs a daoBase build (waf build). From the daoBase folder:
%
%     LD_LIBRARY_PATH=build/src octave --no-gui test/test_shm_reattach.m

root = fileparts(fileparts(mfilename('fullpath')));
isOctave = exist('OCTAVE_VERSION', 'builtin') ~= 0;
if isOctave, pid = getpid(); else, pid = feature('getpid'); end
name = sprintf('mReattach%d', pid);
P = ['/tmp/' name '.im.shm'];
P2 = ['/tmp/' name 'w.im.shm'];

% daomex, built from this tree against this build's libdao
mexdir = tempname(); mkdir(mexdir);
src = fullfile(root, 'src', 'matlab', 'daomex.c');
inc = {['-I' fullfile(root, 'include')], ['-I' fullfile(root, 'build')]};
lib = {['-L' fullfile(root, 'build', 'src')], '-ldao'};
old = cd(mexdir);
if isOctave
    mkoctfile('--mex', inc{:}, lib{:}, src);
else
    mex(inc{:}, lib{:}, src);
end
cd(old);
addpath(mexdir, fullfile(root, 'src', 'matlab'));

% the writer: this build's libdao and daoShm.py, in another process
pyenv = sprintf('LD_LIBRARY_PATH=%s PYTHONPATH=%s:%s', fullfile(root, 'build', 'src'), ...
                fullfile(root, 'src', 'python'), fullfile(root, 'build'));
writer = @(code) system([pyenv ' python3 -c "import numpy as np, daoShm as d; ' code '" >/dev/null 2>&1']);
wipe = @() system(['rm -f ' P ' ' P2 ' /dev/shm/sem.' name '_* /dev/shm/sem.' name 'w_*']);
pick = {'FAIL', 'PASS'};
chk = @(label, c) fprintf('%s %s\n', pick{1 + logical(c)}, label);
res = [];

wipe(); writer(sprintf('d.shm(''%s'', np.full((4,4), 1, np.float32))', P));
d0 = daoShm(P);                                % default: off
r = daoShm(P); r.set_auto_reattach(true);
d = r.get_data(); c = d(1) == 1; res(end+1) = c; chk('initial data', c);
c = ~r.is_stale(); res(end+1) = c; chk('not stale', c);

wipe();
c = ~r.is_stale(); res(end+1) = c; chk('absent: not stale', c);
d = r.get_data(); c = d(1) == 1; res(end+1) = c; chk('absent: old mapping readable', c);

writer(sprintf('d.shm(''%s'', np.full((2,3), 7, np.float32))', P));
c = r.is_stale(); res(end+1) = c; chk('recreated: stale', c);
pause(1.1);                                    % checked at most once per second
d = r.get_data(); c = d(1) == 7 && numel(d) == 6 && r.generation() == 1;
res(end+1) = c; chk('auto: get_data follows', c);
d = d0.get_data(); c = d(1) == 1 && numel(d) == 16 && d0.generation() == 0;
res(end+1) = c; chk('default: stays on the old SHM', c);
d0.close();

% set_data from a reader handle lands in the new SHM
wipe(); writer(sprintf('d.shm(''%s'', np.full((2,3), 0, np.float32))', P));
pause(1.1);
r.set_data(single(5 * ones(2, 3)));
[~, out] = system(sprintf('%s python3 -c "import daoShm as d; print(d.shm(''%s'', auto_reattach=False).get_data()[0,0])" 2>/dev/null', pyenv, P));
lines = strsplit(strtrim(out), sprintf('\n'));
c = str2double(lines{end}) == 5; res(end+1) = c; chk('set_data lands in the new SHM', c);

% get_counter follows too
wipe(); writer(sprintf('d.shm(''%s'', np.full((1,2), 3, np.float32))', P));
pause(1.1);
c = r.get_counter() == 1 && r.generation() == 3; res(end+1) = c; chk('get_counter follows', c);

% opting out, explicit reattach
r.set_auto_reattach(false);
wipe(); writer(sprintf('d.shm(''%s'', np.full((1,3), 9, np.float32))', P));
pause(1.1);
c = numel(r.get_data()) == 2; res(end+1) = c; chk('opted out: still the old one', c);
c = r.reattach(); d = r.get_data();
c = c && numel(d) == 3 && d(1) == 9 && r.generation() == 4; res(end+1) = c; chk('explicit reattach', c);

% a SHM created here (the writer) never follows; a reader opened later does
w = daoShm(P2, single(zeros(2, 2)));
r2 = daoShm(P); r2.set_auto_reattach(true);
wipe(); writer(sprintf('d.shm(''%s'', np.full((1,4), 2, np.float32))', P));
writer(sprintf('d.shm(''%s'', np.full((3,3), 8, np.float32))', P2));
pause(1.1);
c = numel(r2.get_data()) == 4; res(end+1) = c; chk('a reader opened later follows', c);
c = numel(w.get_data()) == 4; res(end+1) = c; chk('created SHM: not followed', c);
w.close(); r2.close(); r.close();

% per process: DAO_SHM_AUTO_REATTACH=1
writer(sprintf('d.shm(''%s'', np.ones((2,2), np.float32))', P));
setenv('DAO_SHM_AUTO_REATTACH', '1');         % read at each open
r3 = daoShm(P);
unsetenv('DAO_SHM_AUTO_REATTACH');
wipe(); writer(sprintf('d.shm(''%s'', np.full((1,3), 4, np.float32))', P));
pause(1.1);
c = numel(r3.get_data()) == 3; res(end+1) = c; chk('DAO_SHM_AUTO_REATTACH=1: on', c);
r3.close();

wipe();
rmpath(mexdir); rmdir(mexdir, 's');
if all(res), disp('ALL PASS'), else, disp('SOME FAILED'), end
if ~all(res), exit(1), end
