# daoShmNetd as a service: Linux, macOS, Windows

`daoShmNetd` is the program that makes the SHMs of other machines local (network
SHMs). Each machine runs one. You can start it by hand (`daoShmNet.py start`), but
usually you want it to start by itself and to come back if it crashes. This page
explains how, on each system.

## Who runs it

**One service per machine, run by the user who runs the dao programs**, not by root
or an administrator.

- It reads and writes that user's SHMs.
- It creates the copies of other machines' SHMs as that user. They are readable by
  that user only (mode 0600), so programs of other users cannot open them.

So the service is always installed for one user, not for the whole machine.

**Started by hand or from a GUI**: `daoShmNet.py start` and the *Start* button of
daoTools' `daoNetdDisp.py` run `daoShmNetd` directly, not through systemd or launchd:
it is not restarted after a crash, its log is
`<temp dir>/daoShmNetd-<control port>.log`, and at the next log-in the service starts
its own, with the options of its service file. Their *Stop* (`daoShmNet.py stop`)
stops either one. To restart the installed service (after a `waf install`), use
`systemctl --user restart daoShmNetd` or `launchctl kickstart -k
gui/$(id -u)/org.dao.shmnetd`.

## The install script

`daoShmNetdService` (bash, for Linux and macOS) and `daoShmNetdService.ps1`
(PowerShell, for Windows) install the service. `waf install` puts both in
`$DAOROOT/bin`. Each script:

1. finds `daoShmNetd` and checks that it starts without the shell's environment (a
   service has none);
2. asks for the options of `daoShmNetd` (or takes them after `--`) and checks them;
3. offers to stop a `daoShmNetd` started by hand, so that the service takes over;
4. shows the service file before writing it (and a diff if one exists already);
5. asks whether to start it now, and at each log-in;
6. ends with the commands to start, stop and follow it.

| | Linux, macOS | Windows |
|---|---|---|
| Install, asking at each step | `daoShmNetdService` | `.\daoShmNetdService.ps1` |
| Install, no questions | `daoShmNetdService -y -- --rate 0` | `.\daoShmNetdService.ps1 install -Yes -- --rate 0` |
| Show what it would do | `daoShmNetdService --dry-run` | `.\daoShmNetdService.ps1 -DryRun` |
| Installed? running? | `daoShmNetdService status` | `.\daoShmNetdService.ps1 status` |
| Remove | `daoShmNetdService uninstall` | `.\daoShmNetdService.ps1 uninstall` |

The options of `daoShmNetd` come after `--`, the same on every system. The common
ones:

| Option | What |
|---|---|
| `--domain NAME` | the machines of one instrument see each other (default `dao`) |
| `--rate HZ` | the frames a second a copy receives (default 25; `0`: every frame, for a machine running control loops) |
| `--rate NAME=HZ` | the same for one SHM (repeatable) |
| `--compress zstd` | the frames a copy receives compressed by their owner, lossless: for a slow link such as Wi-Fi (`--compress NAME=zstd` for one SHM; needs libzstd at build time) |
| `--peer HOST` | another machine, when the network does not pass multicast (repeatable) |
| `--dir DIR` | the folder of the SHMs (default `/tmp`; on Windows, see below) |

`daoShmNetd --help` lists them all.

To change the options later, run the install script again with the new options: it
replaces the service file and restarts the service.

## Linux: systemd

The script writes a **user unit**, `~/.config/systemd/user/daoShmNetd.service`. It
starts at each log-in of the user, and is restarted 2 s after a crash. A clean stop
(`systemctl --user stop`, `daoShmNet.py stop`) is not restarted.

The commands always take `--user`. Without it, systemd looks for a system service
and answers `Unit daoShmNetd.service could not be found`.

```bash
systemctl --user status daoShmNetd       # running? its last log lines
systemctl --user start daoShmNetd
systemctl --user stop daoShmNetd         # until the next start or log-in
systemctl --user restart daoShmNetd      # after an upgrade (waf install)
systemctl --user enable daoShmNetd       # start at each log-in (disable: no more)
journalctl --user -u daoShmNetd -f       # its log
```

**At boot, before anyone logs in**: a user unit runs only while the user is logged
in, unless lingering is on for that user. The script offers to turn it on:

```bash
sudo loginctl enable-linger $USER        # disable-linger: only while logged in
```

## macOS: launchd

The script writes a **launch agent**, `~/Library/LaunchAgents/org.dao.shmnetd.plist`.

- It starts at each log-in of the user. macOS has no lingering: an agent runs only
  while the user is logged in. To run without anyone logged in, a launch daemon is
  needed, which runs as root: not recommended, see "Who runs it".
- It is restarted after a crash. A clean stop (`daoShmNet.py stop`) is not
  restarted (`KeepAlive` with `SuccessfulExit` false).
- Its log is `~/Library/Logs/daoShmNetd.log`.

```bash
launchctl print gui/$(id -u)/org.dao.shmnetd | grep state      # running?
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/org.dao.shmnetd.plist
                                         # load it: starts now and at each log-in
launchctl bootout gui/$(id -u)/org.dao.shmnetd
                                         # unload it: stops it, not started at log-in
launchctl kickstart -k gui/$(id -u)/org.dao.shmnetd            # restart it
daoShmNet.py stop                        # stop it until the next log-in
tail -f ~/Library/Logs/daoShmNetd.log    # its log
```

To check it after installing: `kickstart -k` gives a new pid; after
`pkill -9 daoShmNetd` launchd starts a new one within seconds; after
`daoShmNet.py stop` it stays stopped.

The first time `daoShmNetd` listens on the network, macOS may ask whether it may
accept incoming connections: answer **Allow**.

## Windows: a scheduled task

Windows services need an administrator and run as another account, so the script
makes a **scheduled task** of the user instead, run at each log-on.

- `daoShmNetd.exe` runs hidden, with no window. A PowerShell wrapper appends its
  output to `%LOCALAPPDATA%\daoShmNetd.log`.
- It is restarted after a crash, at most once a minute (the shortest delay of Task
  Scheduler). A clean stop is not restarted.
- **The SHM folder**: Windows has no `/tmp`, and a task starts in
  `C:\Windows\System32`. The script asks for the folder where your programs create
  their SHMs, and passes it as `--dir`. The default is `$env:DAO_SHM_DIR`, or
  `C:\tmp`. Use the same folder in your programs.
- **The firewall**: the other machines reach this one on TCP 7710 and UDP 7711. Run
  as administrator, the script offers to add a firewall rule. Otherwise, Windows asks
  at the first start: answer **Allow**.

Run it in PowerShell. If scripts are refused, allow them once for your user:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

```powershell
.\daoShmNetdService.ps1 status           # installed? running?
.\daoShmNetdService.ps1 start            # start it now
.\daoShmNetdService.ps1 stop             # stop it until the next start or log-on
Disable-ScheduledTask daoShmNetd         # no more at log-on (Enable-ScheduledTask: again)
Get-Content "$env:LOCALAPPDATA\daoShmNetd.log" -Wait          # its log
```

The task is also visible in Task Scheduler (`taskschd.msc`), under the name
`daoShmNetd`.

## After installing, on every system

```bash
daoShmNet.py status                      # the machines it sees, its copies, its streams
daoShmNet.py ls                          # every SHM of the network
```

Without Python, the control port answers plain-text commands, on this machine only:
`echo STATUS | nc 127.0.0.1 7709` (also `LIST`, `PING`, `QUIT`).

## When it does not work

| What you see | What to do |
|---|---|
| The service does not start; its log says `control port 7709 busy` | A `daoShmNetd` started by hand still runs: `daoShmNet.py stop`, then start the service. |
| `error while loading shared libraries: libdao.so.0` (Linux) | An old build: rebuild and install daoBase (`waf && waf install`). `daoShmNetd` is now built with the path of libdao in it. |
| `daoShmNet.py status` shows no other machine | The same `--domain` on all machines? Multicast passing on that network? If not, use `--peer HOST`. Firewall: TCP 7710 and UDP 7711 open. |
| The copies belong to the wrong user | The service runs as another user: install it as the user who runs the dao programs. |
| Windows: the copies are not where the programs look | `--dir` differs from the folder of the programs' SHMs: install again with the right folder. |

## Status

- **Linux**: the service and the script are tested.
- **macOS**: the service and the script are tested: install, restart (`kickstart -k`),
  restart by launchd after a crash, no restart after a clean stop.
- **Windows**: neither is tested yet.

The design of the network SHMs, all the options and the performance are in
[docs/source/shm_net.rst](docs/source/shm_net.rst).
