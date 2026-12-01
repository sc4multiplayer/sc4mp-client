# CLAUDE.md

This is the SC4MP launcher ("client") of the SimCity 4 Multiplayer Project: the program players run to join servers, sync plugins and regions, and push their saved cities. Python 3.8 with tkinter.

## This repository

- Almost all of the code is in `sc4mpclient.py`. Keep new code there, next to the code it belongs with.
- `core/` is shared with sc4mp-server and must stay **byte-for-byte the same** in both repositories (`tests/test_core.py` checks it). Change it in both together, in matching PRs.
- While the game runs, the launcher talks to the SC4MP DLL (sc4mp-dll) over a local TCP connection with one JSON message per line (`GameBridge`). Keep messages backward compatible: older DLLs must keep working, and new message types must be safe for them to ignore.
- The game monitor, the bridge and the tk UI run on different threads. Protect anything they share, and don't touch tk widgets from other threads.
- Savegames must never be lost or corrupted: write files to a temporary file and replace the original in one step, and never replace a savegame the game has open.
- **Tests:** `python -m unittest discover tests`. They start a real server, so set `SC4MP_SERVER_PATH` to a checkout of sc4mp-server (CI uses the server branch with the same name, then main). tkinter must be installed.

## Rules for every SC4MP repository

These come from the project's owner (kegsmr). Follow them in every change, comment and pull request.

- **Gather context before starting any work.** Read as much as the task needs before changing anything: the code involved and the code
  that calls it, this file, README.md, CONTRIBUTING.md and other documentation, the issue or PR and its discussion, related issues and PRs,
  the git history of the lines you're changing (git log, git blame), and the tests. Changes that span repositories (eg. the launcher,
  the server and the DLL) need the other repositories read too. If something still isn't clear, ask instead of guessing.
- **Never merge or close pull requests**, and don't close issues either. The owner does that.
- **Never change version numbers**, and don't suggest any: not in code, PR titles, branch names, release notes or anywhere else. The owner decides them.
- **Keep changes small and focused.** Change only what the task needs, and follow the code and file structure that's already there.
- **Style:** tabs for indentation. No inline ifs or ternaries (`a if b else c`, `x ? y : z`): write a plain if/else.
- **Comments and docstrings** are in plain, simple language with no jargon. They say *why* the code is there, not *what* it does, so anyone can review it. Split long comments into short lines.
- **Python is 3.8**, the last version that runs on Windows 7. Don't use newer syntax or modules. Don't add an external module without the owner's approval; one that's optional must fail gracefully when it isn't installed (see CONTRIBUTING.md in sc4mp-client).
- **Issues and pull requests:** work starts from an issue. Name the branch and the PR title `<issue number>-<short-slug>` (eg. `451-refresh-in-game`), put "Closes #<issue>" in the PR description, and assign the PR to kegsmr.
- **Bug fixes go to main.** A long-running feature branch gets main merged into it; don't open separate bug-fix PRs against a feature branch.
- **Show that it works:** say how the change was tested, with test output, and screenshots for anything visible.
- **Never put passwords, tokens or other secrets** in code, logs, comments or PRs.
