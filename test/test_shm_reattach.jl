# Tests of the follow of a SHM recreated by a pipeline restart, Julia binding
# (src/julia/dao.jl): off by default; turned on, get_data, set_data and get_counter
# re-open a SHM whose file was removed and made again; get_data's zero-copy views read before
# stay valid (the old mapping is kept until release_retired). The writer runs in
# another process (Python, daoShm.py), as a pipeline does.
#
# Needs a daoBase build (waf build). From the daoBase folder:
#
#     LD_LIBRARY_PATH=build/src julia test/test_shm_reattach.jl

const ROOT = dirname(@__DIR__)
include(joinpath(ROOT, "src", "julia", "dao.jl"))

const NAME = "jlReattach$(getpid())"
const P = "/tmp/$NAME.im.shm"
const P2 = "/tmp/$(NAME)w.im.shm"
# the writer's environment: this build's libdao and daoShm.py
const PYENV = ("LD_LIBRARY_PATH" => joinpath(ROOT, "build", "src") * ":" * get(ENV, "LD_LIBRARY_PATH", ""),
               "PYTHONPATH" => joinpath(ROOT, "src", "python") * ":" * joinpath(ROOT, "build"))

python(code) = addenv(`python3 -c "import numpy as np, daoShm as d; $code"`, PYENV...)
writer(code) = run(pipeline(python(code), stdout=devnull, stderr=devnull))
read_back() = parse(Float64, split(strip(read(python("print(d.shm('$P', auto_reattach=False).get_data()[0,0])"), String)))[end])
function wipe()          # what a pipeline stop does: the SHM file and its semaphores removed
    for f in (P, P2)
        isfile(f) && rm(f)
    end
    for f in readdir("/dev/shm")
        (startswith(f, "sem.$(NAME)_") || startswith(f, "sem.$(NAME)w_")) && rm(joinpath("/dev/shm", f))
    end
end

ok = true
check(label, c) = (global ok &= c; println(c ? "PASS " : "FAIL ", label))
quiet(f) = redirect_stdout(f, devnull)          # dao.shm prints what it does

try
    wipe(); writer("d.shm('$P', np.full((4,4), 1, np.float32))")
    d0 = quiet(() -> dao.shm(P))
    check("default: off", !dao._follow[d0].auto)
    r = quiet(() -> dao.connect_shm(P; auto_reattach=true))
    check("initial data", dao.get_data(r)[1, 1] == 1f0)
    check("not stale", !dao.is_stale(r))
    old_view = dao.get_data(r)

    wipe()
    check("absent: not stale", !dao.is_stale(r))
    check("absent: old mapping readable", dao.get_data(r)[1, 1] == 1f0)

    writer("d.shm('$P', np.full((2,3), 7, np.float32))")
    check("recreated: stale", dao.is_stale(r))
    dao._follow[d0].next_check = 0.0
    check("default: stays on the old SHM", dao.get_data(d0)[1, 1] == 1f0 && dao.generation(d0) == 0)
    dao._follow[r].next_check = 0.0             # instead of waiting up to 1 s
    check("auto: get_data follows", dao.get_data(r)[1, 1] == 7f0 && dao.generation(r) == 1)
    check("auto: new shape", sort(collect(dao.get_size(r)[1:2])) == [2, 3])
    check("a view read before stays valid (old mapping kept)", old_view[1, 1] == 1f0 && length(dao._retired) == 1)

    # set_data from a reader handle lands in the new SHM
    wipe(); writer("d.shm('$P', np.full((2,3), 0, np.float32))")
    dao._follow[r].next_check = 0.0
    dao.set_data(r, fill(5f0, 3, 2))
    check("set_data lands in the new SHM", read_back() == 5.0)

    # get_counter follows too
    wipe(); writer("d.shm('$P', np.full((1,2), 3, np.float32))")
    dao._follow[r].next_check = 0.0
    check("get_counter follows", dao.get_counter(r) == 1 && dao.generation(r) == 3)

    # opting out, explicit reattach
    dao.set_auto_reattach(r, false)
    wipe(); writer("d.shm('$P', np.full((1,3), 9, np.float32))")
    dao._follow[r].next_check = 0.0
    check("opted out: still the old one", dao.get_data(r)[1, 1] == 3f0)
    check("explicit reattach", dao.reattach(r) && dao.get_data(r)[1, 1] == 9f0 && dao.generation(r) == 4)

    # the writer (created here) is not followed; DAO_SHM_AUTO_REATTACH=1 turns it on for a process
    w = quiet(() -> dao.shm(P2, fill(0f0, 2, 2)))
    check("created SHM: not followed", !haskey(dao._follow, w))
    out = read(addenv(`julia -e "include(\"$(joinpath(ROOT, "src", "julia", "dao.jl"))\"); print(dao.daoShmAutoReattachDefault())"`,
                      "DAO_SHM_AUTO_REATTACH" => "1"), String)
    check("DAO_SHM_AUTO_REATTACH=1: on", endswith(strip(out), "1"))

    dao.release_retired()
    check("release_retired", isempty(dao._retired))
finally
    wipe()
end
println(ok ? "ALL PASS" : "SOME FAILED")
exit(ok ? 0 : 1)
