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

## What kegsmr looks for in reviews

These come from kegsmr's review comments on past pull requests. Check your work against them before opening a PR or pushing a change.

**Keep it simple**
- The simplest change that works. "Too complicated" and "too messy" are the most common review comments. If a fix needs a new file, a new
  data file, a cache or a class, first ask whether a few plain lines would do (eg. an extra JSON file next to a cache whose filenames are
  already the MD5s wasn't needed).
- A bug fix changes only what the bug needs. It must not change how the UI looks, rename things or tidy up code nearby.
- Put new code in the file it belongs with. Don't split it into a new module unless asked.
- Fix things in the right place: if a value is already sent in the protocol headers, use it there rather than adding something new.
  Something that might need tuning goes in the settings (eg. the performance settings) rather than being hard-coded.

**Look at what's already there first**
- Check how the code handled the case before, especially in the older (v0.8) code. Often it already worked, with a better message.
  Don't add code for cases that are already handled.
- If the same logic is needed in two places, share it in one function (or a small class when there's a lot of it), rather than copying it.
  Don't leave two functions with the same name.
- Be careful in sensitive code that has worked for years (eg. savegame syncing). A bug there is unlikely, so prove it before changing it,
  and say what the change could affect elsewhere.

**Follow the conventions**
- Follow the existing conventions in the file. Eg. `core/dbpf.py` has one function to read each subfile. If a convention really should
  change, change it everywhere so it stays consistent.
- One name for one thing within a function (not `file_table` and `filetable` side by side).
- Clear names that say what something does (eg. `purge_temp_files()`, not `delete_rejected_save()` for code that clears temporary files).
- No inline ifs, even chained ones. Use `if ...: continue` to skip items in a loop rather than nesting.
- Long imports continue with a backslash and a tab, not parentheses.
- An empty method body is `...` or `pass`.
- Durations as plain numbers (eg. days as an int), not `timedelta` constants.
- No stray blank lines, and no `getattr()` tricks for attributes that should simply be set in `__init__`.

**Comments, logs and messages**
- Only comment where it helps someone understand why. kegsmr often asks for comments to be removed, so don't comment the obvious.
- Don't change messages players see (eg. in the game monitor) unless asked. They were chosen carefully, and the window is sized for them.
- Error messages should be short and helpful. Don't tell players to change launcher settings.
- Logs are short. No traceback for expected failures (a server that's offline, a closed connection), and name the server
  (`host:port`) in anything about a server.
- The new protocol is simply how SC4MP works now: don't call it "v0.9" in names or logs. Old code paths get a suffix instead
  (eg. `server_info_0_8()`).

**Tests and testing**
- Only add a test that would catch a real bug. Check it: it must fail without your change and pass with it, and say so in the PR.
- Test behaviour that matters to players and hosts (savegames, syncing, the protocol, safety checks) through the real code, eg. a real
  server and real files, rather than mocking the thing being tested.
- Don't write tests for the wording of a message or a text file, a constant, that a function exists, or anything an existing test
  already covers. Don't test internal details that would break on a harmless rewrite.
- Keep tests organized like the ones already there: one file per area (eg. `tests/test_save.py` for pushes, `tests/test_chat.py` for
  chat), a test class per feature, and the shared helpers in `tests/harness.py` rather than setup copied into each test. Put a new test
  in the file and class it belongs with; only start a new file for an area that has none. If several tests need the same setup, add a
  helper method instead of copying it.
- Name each test after the behaviour it checks (eg. `test_push_claims_tile`), keep it short, and give it one line saying what bug it
  guards against.
- If a change can't be checked by an automated test (eg. how something looks, or behaviour in game), don't write a token test for it:
  say how you tested it by hand instead.
- Anything visible must be tested on Windows, with screenshots in the PR. Think about Windows 7 too (eg. a fallback that's only used
  on Windows 7).
- Think about servers on a dynamic IP address, and other players' setups, before changing how servers are found or remembered.
- New behaviour that players might not want should have a setting to turn it off.

**Pull requests**
- One PR per change. If a branch for the issue already exists, push to it instead of opening another PR, and never open a duplicate
  PR against `feature` for a bug fix.
- Keep the diff as tight as possible: no unrelated changes (eg. don't add your own files to `.gitignore`).
