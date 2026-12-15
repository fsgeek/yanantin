# What yanantin does only because it runs on WSL (remove deliberately on the Fedora move)

Started 2026-12-15. Tony: "Another thing that will get fixed once we're on Fedora." Each item here is a workaround
whose cause goes away with WSL and Docker Desktop. On the move, remove it or confirm it's still needed, so nothing
outlives its reason and nobody later mistakes it for something load-bearing.

| Workaround | Where | Why it exists | On Fedora |
|---|---|---|---|
| Wait up to 45 min for Docker before the walk and the backup | `deploy/ensure-arango-objects.sh` (`DOCKER_WAIT_SECONDS`) | Docker Desktop starts only when Tony logs in to Windows; after a Windows Update reboot the 2026-12-11 backup ran before it existed | Docker/Podman is a boot-time system service: remove the wait, or keep a short one |
| A container can fail to start after a reboot even with `--restart always` | `deploy/arango-objects-run.sh` (header notes 2026-11-14) | Docker Desktop restarted the volume-only containers and not this one | Expect `--restart always` (or a systemd unit) to work; verify after the first reboot |
| Port forwarder refused `127.0.0.1:8532` on recreate; a plain `docker start` a minute later worked | `deploy/arango-objects-run.sh` (2026-12-06) | Docker Desktop's port forwarding | Gone with Docker Desktop |
| `/mnt/c` crossings are slow, and WSL's git sees colon names differently from Git for Windows | the Windows clone; USN runs land from `/mnt/c/yanantin-runs/usn/` | WSL's 9P/DrvFs layer and its name mapping | The Windows machine becomes a separate host: USN runs reach Fedora over ssh/rsync like the other walks |
| Browser sign-in opened via `powershell.exe Start-Process` | Graph sign-in (scratch script, 2026-12-09) | The redirect listener is in WSL, the browser in Windows | Open the browser on the same host, or sign in where the listener runs |
| systemd *user* timers depend on WSL staying up | all yanantin timers | WSL's lifecycle | Same units; enable lingering for the user so they run without a login |

When the move happens, walk this table top to bottom and strike each line with what was done.
