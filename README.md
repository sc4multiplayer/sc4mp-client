# SC4MP Client
A launcher for the PC videogame [SimCity 4](https://en.wikipedia.org/wiki/SimCity_4) that facilitates multiplayer gameplay. Uses [python 3.8.10](https://www.python.org/downloads/release/python-3810/), [pyinstaller](https://pyinstaller.org/) and [Inno Setup](https://jrsoftware.org/isinfo.php) script. Built to work with the [SC4MP Server](https://github.com/sc4multiplayer/sc4mp-server).

# Installation
Download and run the installer from the [latest release](https://github.com/sc4multiplayer/sc4mp-client/releases/latest).

## macOS
The launcher runs from source on macOS, with the Steam copy of Aspyr's Mac version of the game ("Sim City 4 Deluxe Edition.app").

1. Install Python 3 with Tk (eg. from [python.org](https://www.python.org/downloads/macos/), or `brew install python python-tk`). Pillow (`pip3 install pillow`) is optional, for the loading backgrounds.
2. Download the source ZIP, extract it, open Terminal in the extracted folder and run `python3 sc4mpclient.py`.
3. When you join a server, Steam has to be running, and Aspyr's launcher window opens first: click **Play** there.

What doesn't work on macOS: the in-game chat and save status (they come from the SC4MP DLL, a Windows DLL the Mac version can't load; the launcher's status window is used instead), DLL mods that servers send, hosting servers, and updating automatically (download the new source instead).

### Your SimCity 4 folder while you play
The Mac version always plays out of `~/Documents/SimCity 4`, so while it runs, the launcher renames that folder to `SimCity 4 (SC4MP backup)` and puts a link named `SimCity 4`, to the launcher's folder, in its place. Once the game has closed, the link is removed and your folder renamed back. If the launcher closed or crashed meanwhile, or didn't see the game running, this is done the next time it starts while the game is closed.

The launcher's folder (*Launcher > Settings > Storage...*) must not be inside `~/Documents/SimCity 4`, as it was by default in old versions.

To put your folder back by hand, with the game and the launcher closed: delete the `SimCity 4` link (Finder shows it with an arrow; deleting it doesn't delete the launcher's folder), then rename `SimCity 4 (SC4MP backup)` back to `SimCity 4`. If both are folders, the launcher won't start the game until you've chosen which one to keep.

# Usage
Follow the instructions included in the `Readme.html` file.

# Compiling
To compile the source code, run the `setup.py` script. Then run the `setup.iss` script in the [Inno Setup Compiler](https://jrsoftware.org/isdl.php) to build the installer.
