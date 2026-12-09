# Network SHMs: tests on real machines

`test/test_shm_net.py` runs two services on one machine. These tests cover what it
cannot: real networks, cables, reboots, other systems. Each test says what to do, what
should happen, and what counts as a failure.

Machines used below: **owner** (writes the SHM), **reader1** and **reader2**. With
three machines (Linux x86_64, Linux arm64, macOS), rotate the roles so that each
system is once an owner.

## Setup, on every machine

```bash
waf configure --prefix=$DAOROOT && waf && waf install
daoShmNet.py start
daoShmNet.py status          # the other machines under PEER within ~5 s
```

To watch a service while testing, in its own terminal:
`watch -n1 daoShmNet.py status`.

The SHMs below come from `examples/shmNet`: `writer.py` (owner) writes
`/tmp/netDemo.im.shm` at a set rate; `reader.py` (readers) prints frames/s, age,
skipped frames and the link every second.

Write down for each test: pass or fail, the machines and their roles, and the log
lines of `daoShmNetd` around a failure (`/tmp/daoShmNetd-7709.log`).

## 1. Discovery

| Test | Do | Expected |
|---|---|---|
| 1.1 Multicast | start the services with no options | each `status` lists the 2 others within 5 s |
| 1.2 Listed peers | `daoShmNet.py start --no-multicast --peer <other>` on every machine | the same, through the listed addresses |
| 1.3 Domains | one machine with `--domain other` | it sees none of the others, they do not see it |
| 1.4 Late start | stop a service for a minute, then start it | the others list it again within 5 s |

## 2. Streaming

| Test | Do | Expected |
|---|---|---|
| 2.1 Default rate | owner: `writer.py --rate 100`; both readers: `reader.py` | both ~25 frames/s, `skipped` growing, `link up` |
| 2.2 Every frame | reader1: `daoShmNet.py stop`, `daoShmNet.py start --rate 0`, `reader.py` again | reader1 ~100 frames/s, `skipped` ~0; reader2 still ~25 |
| 2.3 One SHM | reader2: restart its service with `--rate netDemo=10` | reader2 ~10 frames/s; `daoShmNet.py status`: `LIMIT HZ` 10 |
| 2.4 From C | reader: `examples/shmNet/reader.c` (see the README) on `/tmp/netDemo.im.shm` | frames arrive, no code change |
| 2.5 Big frames | owner: `python -c "import dao,numpy as n,time; s=dao.shm('/tmp/big.im.shm',n.zeros((1024,1024),n.float32))` then a loop of `s.set_data(...)` at 100 Hz; reader (its service with `--rate 0`): `python examples/shmNet/reader.py --name big` | the rate the network allows (1 GbE: ~25 frames/s of 4 MB); frames whole; `skipped` counts the rest |
| 2.6 Compression | as 2.5 with a uint16 camera-like image, over Wi-Fi; reader: restart its service with `--compress zstd` (both services built with libzstd: their log says `compression: zstd`) | more frames/s than 2.5, `status`: `CODEC zstd x…`; frames exact (compare a frame on both machines); restart the reader's service with the display open: still exact |
| 2.7 Clock | the two machines' clocks apart (one without NTP) | `status`: `CLOCK` the offset (±1 ms), `AGE` positive and small; `RATE HZ` ≤ the limit |

Fail: a reader stuck, a torn frame (a spot in two places), `link` down while the
owner runs.

## 3. Writes back

| Test | Do | Expected |
|---|---|---|
| 3.1 | reader1: `reader.py --send 1 2 3 4` | owner prints `command received: [1. 2. 3. 4.]` at once |
| 3.2 | reader2: `reader.py --send 5 6 7 8` | the same |
| 3.3 | owner started with `--read-only`; 3.1 again | refused: the owner prints nothing |

## 4. The writer stops, restarts, changes

| Test | Do | Expected |
|---|---|---|
| 4.1 Stop | Ctrl+C `writer.py` | readers: `no frame for 2 s`, `link up` (the service is fine) |
| 4.2 Restart | start `writer.py` again | the readers continue, nothing restarted |
| 4.3 New shape | owner: recreate `/tmp/netDemo.im.shm` as 64×64 (a Python one-liner with `dao.shm(path, zeros((64,64)))`) | the readers' replica follows: `dao.shm('/tmp/netDemo.im.shm').get_data().shape` is (64, 64) there; no crash |

## 5. A service stops

| Test | Do | Expected |
|---|---|---|
| 5.1 Owner's service, cleanly | owner: `daoShmNet.py stop` | readers: `link DOWN` within ~4 s, last frame kept |
| 5.2 Back | owner: `daoShmNet.py start` | readers: frames again within ~3 s, by themselves |
| 5.3 Owner's service killed | owner: `pkill -9 daoShmNetd`, wait 10 s, start it | as 5.1 then 5.2 |
| 5.4 Reader's service restarted | reader1: `daoShmNet.py stop`, wait 10 s, `daoShmNet.py start`; `reader.py` left running | `reader.py`: `link DOWN`, then frames again by itself within ~3 s of the start; the owner and reader2 are not affected |
| 5.5 Reader's service killed | as 5.4 with `pkill -9 daoShmNetd` | the same |

## 6. The network fails

| Test | Do | Expected |
|---|---|---|
| 6.1 Cable | unplug the owner's cable (or Wi-Fi off) for 10 s | readers: `link DOWN` within ~4 s; back within ~3 s of plugging it in |
| 6.2 Interface | Linux owner: `sudo ip link set <if> down; sleep 30; sudo ip link set <if> up` | the same |
| 6.3 Loss and delay | Linux owner: `sudo tc qdisc add dev <if> root netem loss 5% delay 20ms`; 2 minutes; then `sudo tc qdisc del dev <if> root` | frames continue, age ~20 ms more, frames whole; normal again after |
| 6.4 Long cut | unplug for 10 minutes | as 6.1, and it comes back |

## 7. A machine stops

| Test | Do | Expected |
|---|---|---|
| 7.1 Owner reboots | `sudo reboot` the owner; then start its service and `writer.py` | readers: `link DOWN`, last frame kept; frames again once it is back |
| 7.2 Laptop sleeps | close the Mac's lid for 2 minutes (as owner, then as reader) | as 7.1 after waking |

## 8. Use over time

| Test | Do | Expected |
|---|---|---|
| 8.1 Idle replica (Linux) | stop every reader of a replica, wait 40 s | its file in `/tmp` removed (`--idle 30`) |
| 8.2 Kept replica | `daoShmNet.py want netDemo --keep`, no reader, 40 s | still there; `daoShmNet.py release netDemo` removes it |
| 8.3 Long run | writer at 100 Hz, both readers (one `--rate 0`), 12 hours | no stop; `daoShmNetd` memory and open files stable: `ps -o rss= -p $(pgrep daoShmNetd)` and `ls /proc/$(pgrep daoShmNetd)/fd \| wc -l` the same at the start and the end |

## 9. Names

| Test | Do | Expected |
|---|---|---|
| 9.1 Same name on two machines | `writer.py` on two machines | a reader's open of `netDemo` fails: on several machines; `<machine>:netDemo` works |
| 9.2 A local SHM wins | a reader has its own `/tmp/netDemo.im.shm` | it opens its own, not the network's |

## 10. Hostile input, with checks of the service's memory (Linux)

```bash
cc -O1 -g -fsanitize=address,undefined -pthread -Iinclude -DDAO_NET_ZSTD src/c/daoShmNetd.c src/c/dao.c \
   src/c/daoGpu.c src/c/daoThreadPosix.c src/c/daoNetClient.c -o /tmp/asan/daoShmNetd -lzstd -ldl -lrt
PATH=/tmp/asan:$PATH ASAN_OPTIONS=detect_leaks=0 DAO_NET_TEST_KEEP=1 python -m pytest test/test_shm_net.py
grep -E 'AddressSanitizer|runtime error' /tmp/daonetTest*/daoShmNetd.log    # nothing
```

Run it on x86_64 and arm64 (`mkdir -p /tmp/asan` first; on macOS, add nothing for `-lrt`).
