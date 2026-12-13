# Setting up the Windows seat (for Tony)

How to start the Claude Code instance that builds the NTFS USN Journal collector
(docs/handoff-windows-usn-collector.md) on WAM-THREADRIPPER's Windows side. Written 2026-12-11 by yanantin's steward
from what's installed there today: git, uv, Python 3.13 and Windows's own `sudo` are present; Claude Code and Codex
are not. The clone at `C:\Users\TonyMason\source\repos\yanantin` exists but dates from July.

## The privilege choice: run the seat *un*-elevated

Reading the USN Journal needs administrator rights. Everything else (reading code, writing it, running tests,
committing) doesn't. So don't start Claude as administrator. Start it as yourself and let it use Windows's `sudo`
for the one command that reads the journal. An elevated agent session would run *every* command as admin.

## Once

In an ordinary PowerShell window (not "Run as administrator"):

1. **Enable sudo.** Settings → System → For developers → **Enable sudo**, mode **Inline**.
2. **Install Claude Code:** `irm https://claude.ai/install.ps1 | iex`, then open a new window so `claude` is on PATH.
3. **Bring the clone up to date and give it yanantin's commit identity** (the same name and email as the WSL clone;
   `git config user.email` there shows it):
   ```powershell
   cd $HOME\source\repos\yanantin
   git pull
   git config user.name "Yanantin AI (Claude Opus)"
   git config user.email "<the same address as in the WSL clone>"
   uv sync
   ```
4. **Codex isn't needed on Windows.** The brief keeps the journal parsing, gap detection and run files in plain Python,
   so Codex can test them from WSL (pull there, then run Codex as usual), where it already works.

## Each session

```powershell
cd $HOME\source\repos\yanantin
claude
```
and tell it: *"You're the Windows seat for yanantin. Read docs/handoff-windows-usn-collector.md and
docs/windows-seat-setup.md, then build the USN collector. Use `sudo` only for the command that reads the
journal, and tell me before each time you do."* Windows will ask you to approve each `sudo`, so you see every
elevated command.

## Later: a scheduled task (once a collector run works)

The seat writes the exact command. The shape (corrected 2026-12-12 by the Windows seat; the first version was a
privilege hole):
- **Never run code an ordinary account can edit with highest privileges.** My first draft had the task run
  `uv run python …` from the clone, which your ordinary account can write, so anything running as you could edit
  that code and run as admin the next night. Instead the task runs a **built `.exe` copied into an admin-only
  directory** (e.g. `C:\Program Files\yanantin\`). Updating it is a deliberate, elevated copy.
- Task Scheduler → Create Task: **Run whether user is logged on or not**, **Run with highest privileges**, daily at
  03:00 (before the 03:30 OneDrive and 04:30 walk on the WSL side), action: that `.exe`, writing its run directory
  under `C:\yanantin-runs\usn\` (WSL sees it as `/mnt/c/yanantin-runs/usn/`, and the landing runs there).
- The run must write a manifest last, so a run cut short by a reboot is visibly incomplete, as in the brief.
