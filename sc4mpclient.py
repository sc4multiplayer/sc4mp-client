from __future__ import annotations

import configparser
import ctypes
import gc
import hashlib
import inspect
import json
import math
import os
import platform
import random
import re
import shutil
import socket
import string
import struct
import subprocess
import sys
import threading as th
import time
import tkinter as tk
import tkinter.font as tkfont
import traceback
import webbrowser
from argparse import ArgumentParser, Namespace
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path, PureWindowsPath
from tkinter import Menu, filedialog, messagebox, ttk
from typing import NamedTuple, Optional, Union

try:
	from PIL import Image, ImageTk
	sc4mp_has_pil = True
except ImportError:
	sc4mp_has_pil = False

from core.config import Config
from core.database import Database
from core.dbpf import SC4Savegame, SC4Config
from core.networking import ClientSocket, NetworkException, RefusedException
from core.util import *


# Globals

SC4MP_VERSION = "0.9.5"

SC4MP_SERVERS = get_server_list()

SC4MP_GITHUB_REPO = "sc4multiplayer/sc4mp-client"

SC4MP_URL = "https://www.sc4mp.org/"
SC4MP_CONTRIBUTORS_URL = f"https://github.com/{SC4MP_GITHUB_REPO}/contributors/"
SC4MP_ISSUES_URL = f"https://github.com/{SC4MP_GITHUB_REPO}/issues/"
SC4MP_RELEASES_URL = f"https://github.com/{SC4MP_GITHUB_REPO}/releases/"

SC4MP_AUTHOR_NAME = "SimCity 4 Multiplayer Project"
SC4MP_WEBSITE_NAME = "www.sc4mp.org"
SC4MP_LICENSE_NAME = "MIT-0"

SC4MP_CONFIG_PATH = "config.ini"
SC4MP_LOG_PATH = "sc4mpclient.log"
SC4MP_README_PATH = "readme.html"
SC4MP_RESOURCES_PATH = "resources"

SC4MP_TITLE = format_title("SC4MP Launcher", version=SC4MP_VERSION)
SC4MP_ICON: Path = Path(SC4MP_RESOURCES_PATH) / "icon.png"

SC4MP_HOST = "localhost" #SC4MP_SERVERS[0][0]
SC4MP_PORT = 7240 #SC4MP_SERVERS[0][1]

SC4MP_BUFFER_SIZE = 4096

SC4MP_DELAY = .1

SC4MP_ARROW = "→" if is_windows() and platform.release() == "7" else "🡒"	# Windows 7 can't display "🡒"

SC4MP_LAUNCHERMAP_ENABLED = False  #TODO replace with config setting eventually

SC4MP_CONFIG_DEFAULTS = [
	("GENERAL", [

		("default_host", SC4MP_HOST),
		("default_port", SC4MP_PORT),

		("auto_update", True),
		("release_notes_version", SC4MP_VERSION),
		("show_release_notes", True),

		("use_server_browser", True),
		("server_browser_filter", ""),
		("scan_lan", True),
		("stat_mayors_online_cutoff", 60),
		("show_actual_download", True),
		("show_rank_bars", True),
		("show_offline_servers", True),
		("use_fullscreen_background", True),
		("use_launcher_map", True),
		("use_game_overlay", 1),
		("legacy_game_monitor", False),
		("allow_game_monitor_exit", True),

		("save_server_passwords", True),
		("ignore_third_party_server_warnings", False),
		("ignore_token_errors", False),
		("ignore_risky_file_warnings", False),

		("custom_plugins", False),
		("custom_plugins_path", Path("~/Documents/SimCity 4/Plugins")
   			.expanduser()),

		("sync_simcity_4_cfg", True),
		("auto_refresh", True),

		("autosave", True),
		("autosave_interval", 15),	# minutes

	]),
	("STORAGE", [

		("storage_path", Path("_SC4MP").absolute()),
		("cache_size", 8000),
		("offline_regions", True)

	]),
	("SC4", [

		("game_path", ""),
		("use_steam_browser_protocol", 0),

		("resw", 0),			#1200
		("resh", 0),			#800
		("fullscreen", True),	#False

		("cpu_count", 1),
		("cpu_priority", "high"),

		("additional_properties", "")

	]),
	("HOSTING", [

		("server_version", ""),
		("server_path", ""),
		("configs_path", ""),

	]),
	("DEBUG", [

		("random_server_stats", False),
		("ignore_incompatable_versions", False),

	])
]

SC4MP_LAUNCHPATH = None
SC4MP_LAUNCHRESW = None
SC4MP_LAUNCHRESH = None
SC4MP_CUSTOMPATH = None

SC4MP_RISKY_FILE_EXTENSIONS = [".bat", ".bin", ".cmd", ".com", ".cpl", ".dll",
	".exe", ".gadget", ".inf1", ".ins", ".inx", ".isu", ".jar", ".job", ".jse",
	".lnk", ".msc", ".msi", ".msp", ".mst", ".paf", ".pif", ".py", ".ps1",
	".reg", ".rgs", ".scr", ".sct", ".sh", ".shb", ".shs", ".u3p", ".vb",
	".vbe", ".vbs", ".vbscript", ".ws", ".wsf", ".wsh"]

SC4MP_URL_PREFIX = "sc4mp://"

SC4MP_OFFLINE_REGIONS_FREE_SPACE = 500000000	# bytes of disk space to leave free when saving copies of regions

SC4MP_SERVERS_DOMAIN = "servers.sc4mp.org"
SC4MP_INVITES_DOMAIN = "invite.sc4mp.org"

# Where the SC4MP Server installer records its installation (its Inno Setup `AppId`)
SC4MP_SERVER_UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{C580F605-37B3-4065-B595-5366F512E542}_is1"

sc4mp_ui = None

sc4mp_current_server = None

sc4mp_offline_regions_locks = {}	# by server ID, so the copy of a server's regions isn't updated by two threads at once (eg. exporting while the game monitor saves)
sc4mp_offline_regions_locks_lock = th.Lock()

sc4mp_game_monitor_x = 10
sc4mp_game_monitor_y = 40

sc4mp_beta = None

sc4mp_shutting_down = False	# set when the launcher closes, so threads still running don't report errors from its closed windows


# Functions

def main():
	"""The main function.

	Arguments:
		None

	Returns:
		None
	"""

	try:

		# Parse arguments
		args = parse_args()

		# URL launch behavior
		url_launch = args.url is not None and args.url.startswith(SC4MP_URL_PREFIX)
		url_launch_exit_after = True

		# Exit if already runnning (unless launching using URL)
		if not args.allow_multiple:
			try:
				count = process_count("sc4mpclient.exe")
				if count is not None and count > 1:
					if url_launch:
						url_launch_exit_after = False
						if process_exists("simcity 4.exe"):
							return
						else:
							try:
								our_pid: int = os.getpid()
								pids: list[int] = get_image_pids("sc4mpclient.exe")
								if pids is not None:
									if our_pid in pids:
										pids.remove(our_pid)
									for pid in pids:
										if subprocess.call(f"TASKKILL /F /PID {pid}", shell=True) != 0:
											return
							except Exception:
								return
					else:
						tk.Tk().withdraw()
						close_splash()
						messagebox.showerror(
							title=SC4MP_TITLE,
							message="SC4MP Launcher is already running!"
						)
						return
			except Exception:
				pass

		# Set working directory
		exec_path = Path(sys.executable)
		exec_file = exec_path.name
		exec_dir = exec_path.parent
		if exec_file == "sc4mpclient.exe":
			os.chdir(exec_dir)

		# Output
		sys.stdout = Logger()
		set_thread_name("Main", enumerate=False)

		# Title
		print(SC4MP_TITLE)

		# -u / --force-update and -k / --skip-update arguments (any other argument skips the update check too, unless forced)
		global sc4mp_force_update, sc4mp_skip_update
		sc4mp_force_update = args.force_update
		sc4mp_skip_update = args.skip_update or (len(sys.argv) > 1 and not sc4mp_force_update)

		# --no-ui argument
		global sc4mp_ui
		sc4mp_ui = not args.no_ui

		# --exit-after argument
		global sc4mp_exit_after
		sc4mp_exit_after = args.exit_after

		# --allow-multiple argument
		global sc4mp_allow_multiple
		sc4mp_allow_multiple = args.allow_multiple

		# --host, --port and --password arguments
		global sc4mp_host, sc4mp_port, sc4mp_password
		sc4mp_host = args.host
		sc4mp_port = args.port
		sc4mp_password = args.password

		# Launch using URL
		if url_launch:
			try:
				url = args.url
				url = url.replace(SC4MP_URL_PREFIX, "", 1)
				if url.endswith("/"):
					url = url[:-1]
				url = url.split(":")
				if len(url) > 1:
					sc4mp_host = ":".join(url[:-1])
					sc4mp_port = int(url[-1])
				else:
					sc4mp_host = url[0]
					sc4mp_port = 7240
				sc4mp_exit_after = url_launch_exit_after
			except Exception:
				show_error(f"Invalid URL.\n\nURLs must adhere to:\nsc4mp://<host>:<port>\n\nURL given:\n{args.url}")
				return

		# Prep
		prep()

		# Client
		if sc4mp_ui:
			if sc4mp_host is not None and sc4mp_port is not None:
				if sc4mp_exit_after:
					sc4mp_ui = tk.Tk()
					sc4mp_ui.withdraw()
				else:
					sc4mp_ui = UI()
				server = Server(sc4mp_host, sc4mp_port)
				server.password = sc4mp_password
				ServerLoaderUI(server)
			else:
				sc4mp_ui = UI()
			close_splash()
			sc4mp_ui.mainloop()
		else:
			sc4mp_ui = None
			if sc4mp_host == None or sc4mp_port == None:
				print("[PROMPT] Connect to server:")
			if sc4mp_host == None:
				sc4mp_host = input("[PROMPT] - Enter server address... ")
			if sc4mp_port == None:
				sc4mp_port = int(input("[PROMPT] - Enter server port... "))
			server = Server(sc4mp_host, sc4mp_port)
			server.fetch()
			if sc4mp_password == None and server.password_enabled:
				sc4mp_password = input("[PROMPT] - Enter server password... ")
			server.password = sc4mp_password
			ServerLoader(None, server).run()

	except KeyboardInterrupt:

		pass

	except Exception as e:

		# Fatal error
		fatal_error()

	# Cleanup
	print("Shutting down...")
	cleanup()


def parse_args() -> Namespace:
	"""Parse command line arguments"""

	parser = ArgumentParser(prog="SC4MP Launcher",
						 description="SimCity 4 Multiplayer Launcher")

	parser.add_argument("url", nargs="?", help="join the server at an \"sc4mp://<host>:<port>\" link")

	parser.add_argument("-k", "--skip-update", help="skip the update check at startup", action="store_true")

	parser.add_argument("-u", "--force-update", help="force update at startup (Windows-only)", action="store_true")

	parser.add_argument("--no-ui", help="run without the UI, asking for the server in the command line", action="store_true")

	parser.add_argument("--host", help="join the server at this host when starting")

	parser.add_argument("--port", help="the port of the server to join", type=int)

	parser.add_argument("--password", help="the password of the server to join, if it has one")

	parser.add_argument("--exit-after", help="exit after leaving the server", action="store_true")

	parser.add_argument("--allow-multiple", help="allow more than one launcher, and game, to run at once", action="store_true")

	# Unknown arguments, eg. the old single-dash flags, are ignored rather than stopping the launcher
	args, unknown_args = parser.parse_known_args()
	if unknown_args:
		print(f"[WARNING] Ignoring unknown arguments: {' '.join(unknown_args)}")

	return args


def prep():
	"""Prepares the client to launch."""

	load_config()
	check_updates()
	create_subdirectories()
	load_database()


def cleanup():

	global sc4mp_shutting_down
	sc4mp_shutting_down = True

	sc4mp_servers_database.end = True


def load_config():
	"""Loads settings from the configuration file."""

	global sc4mp_config

	print("Loading config...")

	sc4mp_config = Config(
		SC4MP_CONFIG_PATH,
		SC4MP_CONFIG_DEFAULTS,
		error_callback=show_error,
		update_constants_callback=update_config_constants
	)


def check_updates():

	if sc4mp_config["GENERAL"]["auto_update"] and (not sc4mp_skip_update):

		print("Checking for updates...")

		try:

			global sc4mp_ui

			# Get the path of the executable file which is currently running
			exec_path = Path(sys.executable)
			exec_file = exec_path.name
			exec_dir = exec_path.parent

			# Only update if running a Windows distribution
			if sc4mp_force_update or exec_file == "sc4mpclient.exe":

				# Get latest release info
				latest_release_info = get_release_info()

				# Download the update if the version is newer
				if sc4mp_force_update or unformat_version(latest_release_info["tag_name"]) > unformat_version(SC4MP_VERSION):

					# Local function for update thread
					def update(ui=None):

						try:

							set_thread_name("UpdtThread", enumerate=False)

							# Function to pause updates when user presses <ESC>
							def pause():
								while ui.pause:
									time.sleep(.1)

							# Function to write to console and update ui
							def report(message):
								print(message)
								ui.label["text"] = message

							# Function to stop the update if the user cancelled it. A partial download is left in the update directory,
							# which is purged before the next update, since deleting a just-written installer can take minutes on Windows
							def cancelled():
								if ui is None or not ui.cancel:
									return False
								report("Update cancelled.")
								ui.parent.quit()
								return True

							# Change working directory to the one where the
							# executable can be found
							if exec_file == "sc4mpclient.exe":
								os.chdir(exec_dir)

							# Purge update directory
							try:
								if os.path.exists("update"):
									purge_directory(Path("update"))
							except Exception:
								pass

							# Delete uninstaller if exists
							try:
								for filename in ["unins000.dat", "unins000.exe"]:
									if os.path.exists(filename):
										os.unlink(filename)
							except Exception:
								pass

							# Give the user a chance to cancel the update
							if ui is not None:
								report("Preparing update...")
								time.sleep(3)

							# Pause if necessary
							pause()

							# Loop until download is successful
							while True:

								try:

									# Update UI
									report("Downloading update...")

									# Pause if necessary
									pause()

									# Stop if the user cancelled
									if cancelled():
										return

									# Get download URL
									download_url = None
									for asset in latest_release_info["assets"]:
										if asset["name"].startswith("sc4mp-client-installer-windows"):
											download_url = asset["browser_download_url"]
											destination = os.path.join("update", asset["name"])
											break

									# Raise an exception if the download URL was not found
									if download_url is None:
										raise ClientException("The correct release asset was not found.")

									# Pause if necessary
									pause()

									# Prepare destination
									os.makedirs("update", exist_ok=True)
									if os.path.exists(destination):
										os.unlink(destination)

									# Pause if necessary
									pause()

									# Download file (with a timeout so a stalled
									# connection can't block cancelling forever)
									download_size = int(open_url(download_url).headers["Content-Length"])
									if ui is not None:
										ui.label["text"] = "Downloading update... (0%)"
										ui.progress_bar["mode"] = "determinate"
										ui.progress_bar["maximum"] = download_size
										ui.progress_bar["value"] = 0
									with open_url(download_url) as rfile:
										with open(destination, "wb") as wfile:
											download_size_downloaded = 0
											while download_size_downloaded < download_size:
												pause()
												if ui is not None and ui.cancel:
													break
												if ui is not None:
													ui.label["text"] = f"Downloading update... ({int(100 * (download_size_downloaded / download_size))}%)"
													ui.progress_bar["value"] = download_size_downloaded
												bytes_read = rfile.read(SC4MP_BUFFER_SIZE)
												download_size_downloaded += len(bytes_read)
												wfile.write(bytes_read)

									# Stop and delete the partial download if the user cancelled
									if cancelled():
										return

									# Pause if necessary
									pause()

									# Report installing update
									report("Installing update...")
									if ui is not None:
										ui.progress_bar['mode'] = "indeterminate"
										ui.progress_bar['maximum'] = 100
										ui.progress_bar.start(2)

									# Pause if necessary
									pause()

									# Stop if the user cancelled
									if cancelled():
										return

									# Start installer in very silent mode and exit
									subprocess.Popen([os.path.abspath(destination), f"/dir={os.getcwd()}", "/verysilent"])
									ui.destroy()

								except Exception as e:

									show_error(f"An error occurred in the update thread.\n\n{e}", no_ui=True)

									# Don't retry if the user cancelled
									if cancelled():
										return

									# Retry
									if ui is not None:
										ui.progress_bar['mode'] = "indeterminate"
										ui.progress_bar.start(2)
										for count in range(5):
											report(f"Update failed. Retrying in {5 - count}...")
											time.sleep(1)

						except Exception:

							# All uncaught errors in thread trigger a fatal error
							fatal_error()

					# Prepare the UI if not running in command-line mode
					if sc4mp_ui:

						# Create hidden top-level window
						sc4mp_ui = tk.Tk()
						sc4mp_ui.iconphoto(True, tk.PhotoImage(file=SC4MP_ICON))
						sc4mp_ui.withdraw()

						# Ask the user before downloading and installing the update
						close_splash()
						if not messagebox.askyesno(SC4MP_TITLE, f"A new version of the SC4MP Launcher is available ({latest_release_info['tag_name']}).\n\nWould you like to install the update now?"):
							print("Update declined.")
							sc4mp_ui.destroy()
							sc4mp_ui = True
							return

						# Create updater UI
						updater_ui = LauncherUpdaterUI(sc4mp_ui)

						# Start update thread
						update_thread = th.Thread(target=update, kwargs={"ui": updater_ui}, daemon=True)
						update_thread.start()

						# Run the UI main loop
						sc4mp_ui.mainloop()

						# Continue to the launcher if the update was cancelled
						if updater_ui.cancel:

							# Wait for the update thread to let go of the Tk root, it must be freed on this thread
							update_thread.join()

							# Stop the progress bar's timer so it doesn't fire after the Tk root is destroyed
							updater_ui.progress_bar.stop()
							updater_ui.destroy()

							# Free the old Tk root now, on this thread (Tcl aborts if another thread's garbage collection frees it)
							updater_ui = None
							sc4mp_ui = True
							gc.collect()

							return

						# Exit when complete
						sys.exit()

					else:

						# Run update thread directly
						update()

		except Exception as e:

			# Show error silently and continue as usual
			show_error(f"An error occurred while updating.\n\n{e}", no_ui=True)


def get_release_info(repo=SC4MP_GITHUB_REPO, version="latest", timeout=10) -> dict:

	if version == "latest":
		github_api_call = f"https://api.github.com/repos/{repo}/releases/latest"
	else:
		github_api_call = f"https://api.github.com/repos/{repo}/releases/tags/v{version}"

	try:
		with open_url(github_api_call, timeout=timeout) as url:
			return json.load(url)
	except urllib.error.URLError as e:
		raise ClientException(f"Unable to reach GitHub ({e.reason}).") from e


def update_config_constants(config):
	"""For backwards compatibility. Updates the global config constants that are sometimes used internally."""

	global SC4MP_LAUNCHPATH
	global SC4MP_LAUNCHRESW
	global SC4MP_LAUNCHRESH
	global SC4MP_CUSTOMPATH

	SC4MP_LAUNCHPATH = Path(os.path.abspath(config['STORAGE']['storage_path']))
	SC4MP_LAUNCHRESW = config['SC4']['resw']
	SC4MP_LAUNCHRESH = config['SC4']['resh']
	SC4MP_CUSTOMPATH = config['SC4']['game_path']


def create_subdirectories() -> None:
	"""Creates the required subdirectories in the launch directory if they do not yet exist."""

	print("Creating subdirectories...")

	directories = [
		Path("_Cache"),
		Path("_Configs"),
		Path("_Database"),
		Path("_Salvage"),
		Path("_Offline"),
		Path("_Temp"),
		Path("_Temp") / "ServerList",
		Path("Plugins"),
		Path("Plugins") / "client",
		#Path("Plugins") / "default",
		Path("Plugins") / "server",
		Path("Regions")
	] #"SC4MPBackups", os.path.join("_Cache","Plugins"), os.path.join("_Cache","Regions")]

	# Create new directories
	launchdir = Path(SC4MP_LAUNCHPATH)
	launchdir.mkdir(exist_ok=True, parents=True)
	for directory in directories:
		new_directory = launchdir / directory
		try:
			new_directory.mkdir(exist_ok=True, parents=True)
		except Exception as e:
			raise ClientException("Failed to create SC4MP subdirectories.\n\n" + str(e)) from e

	# Create notice files
	with open(launchdir / "_Cache" / "_README.txt", "w") as file:
		file.write("This folder holds copies of the files the launcher downloaded from servers, so it doesn't have to download them again.\n\nIt's safe to delete these files if you want to save disk space. You can also clear the cache in the launcher's storage settings.")
	with open(launchdir / "_Configs" / "_README.txt", "w") as file:
		file.write("This folder holds the SimCity 4 settings you use on each server, which the launcher puts back when you join it.\n\nIt's safe to delete these files, but some of your in-game settings may change if you do.")
	with open(launchdir / "_Temp" / "_README.txt", "w") as file:
		file.write("This folder holds temporary files.\n\nIt's safe to delete these files if you want to save disk space, but not while the launcher is running.")
	with open(launchdir / "_Database" / "_README.txt", "w") as file:
		file.write("This folder holds what the launcher knows about the servers you've joined, including the login details that show those servers it's you.\n\nIt's not safe to delete. Without these files, you can lose access to the cities you've claimed on those servers.\n\nDon't share these files with anyone. They would let that person log in as you and change your cities.")
	with open(launchdir / "_Salvage" / "_README.txt", "w") as file:
		file.write("This folder holds copies of the cities you saved on servers. Each copy is deleted as soon as the server accepts the save, so the ones left here are from saves that failed. The next time you join that server, the latest of them is put in the Downloads region, so you can get your city back.\n\nIt's safe to delete these files if you don't need those cities anymore.")
	with open(launchdir / "_Offline" / "_README.txt", "w") as file:
		file.write("This folder holds copies of the regions of each server you've played on or exported regions from, so you can export them from the server browser, even after a server goes offline.\n\nIt's safe to delete these files, but then you won't be able to export those regions.")

	# Replaced by the readme files above
	(launchdir / "_Cache" / "___DELETE THESE FILES IF YOU WANT___").unlink(missing_ok=True)
	(launchdir / "_Configs" / "___DELETE THESE FILES IF YOU WANT___").unlink(missing_ok=True)
	(launchdir / "_Temp" / "___DELETE THESE FILES IF YOU WANT___").unlink(missing_ok=True)
	(launchdir / "_Database" / "___DO NOT DELETE OR SHARE THESE FILES___").unlink(missing_ok=True)
	(launchdir / "_Salvage" / "___DO NOT DELETE THESE FILES___").unlink(missing_ok=True)


def load_database():


	print("Loading database...")

	global sc4mp_servers_database
	sc4mp_servers_database = DatabaseManager(Path(SC4MP_LAUNCHPATH) / "_Database" / "servers.json")
	sc4mp_servers_database.start()


def get_sc4_path() -> Optional[Path]:
	"""Returns the path to the SimCity 4 executable if found."""

	# The path specified by the user
	config_path = Path(sc4mp_config['SC4']['game_path'])

	# On Windows, create a list of possible SC4 installation paths, otherwise just use the config path
	if is_windows():

		# Common SC4 dirs (alternate path used by GOG and Origin)
		sc4_dirs = Path("SimCity 4 Deluxe") / "Apps" / "SimCity 4.exe"
		sc4_dirs_alt = Path("SimCity 4 Deluxe Edition") / "Apps" / "SimCity 4.exe"

		# Common Steam dirs
		steam_dirs = Path("Steam") / "steamapps" / "common"

		# Drive letters
		drives: list[Path] = []
		for l in range(65, 91):
			try:
				letter: str = chr(l)
				drive = Path(f"{letter}:\\")
				if drive.exists():
					drives += [drive]
			except Exception as e:
				show_error(e, no_ui=True)

		# List of common SC4 install dirs, highest priority at the top
		possible_paths: list[Path] = [

			# Custom (specified by the user)
			config_path,
			config_path / "SimCity 4.exe",
			config_path / "Apps" / "SimCity 4.exe",

		]

		# Expand list for common SC4 install dirs using different drive letters
		for drive in drives:

			possible_paths += [

				# GOG (patched, no DRM, launches without issue)
				drive / "Program Files" / "GOG Galaxy" / "Games" / sc4_dirs,
				drive / "Program Files" / "GOG Galaxy" / "Games" / sc4_dirs_alt,
				drive / "Program Files (x86)" / "GOG Galaxy" / "Games" / sc4_dirs,
				drive / "Program Files (x86)" / "GOG Galaxy" / "Games" / sc4_dirs_alt,
				drive / "Games" / "GOG Galaxy" / "Games" / sc4_dirs,
				drive / "Games" / "GOG Galaxy" / "Games" / sc4_dirs_alt,
				drive / "GOG Galaxy" / "Games" / sc4_dirs,
				drive / "GOG Galaxy" / "Games" / sc4_dirs_alt,
				drive / "Games" / "GOG Games" / sc4_dirs,
				drive / "Games" / "GOG Games" / sc4_dirs_alt,
				drive / "GOG Games" / sc4_dirs,
				drive / "GOG Games" / sc4_dirs_alt,

				# Origin (holy crap Lois, they finally patched it!)
				drive / "Program Files" / "Origin Games" / sc4_dirs,
				drive / "Program Files" / "Origin Games" / sc4_dirs_alt,
				drive / "Program Files (x86)" / "Origin Games" / sc4_dirs,
				drive / "Program Files (x86)" / "Origin Games" / sc4_dirs_alt,
				drive / "Games" / "Origin Games" / sc4_dirs,
				drive / "Games" / "Origin Games" / sc4_dirs_alt,
				drive / "Origin Games" / sc4_dirs,
				drive / "Origin Games" / sc4_dirs_alt,

				# EA (apparently this is a thing now?)
				drive / "Program Files" / "EA Games" / sc4_dirs,
				drive / "Program Files" / "EA Games" / sc4_dirs_alt,
				drive / "Program Files (x86)" / "EA Games" / sc4_dirs,
				drive / "Program Files (x86)" / "EA Games" / sc4_dirs_alt,
				drive / "Games" / "EA Games" / sc4_dirs,
				drive / "Games" / "EA Games" / sc4_dirs_alt,
				drive / "EA Games" / sc4_dirs,
				drive / "EA Games" / sc4_dirs_alt,

				# Steam (patched, but has annoying DRM)
				drive / "Program Files" / steam_dirs / sc4_dirs,
				drive / "Program Files" / steam_dirs / sc4_dirs_alt,
				drive / "Program Files (x86)" / steam_dirs / sc4_dirs,
				drive / "Program Files (x86)" / steam_dirs / sc4_dirs_alt,
				drive / "Games" / "SteamLibrary" / steam_dirs / sc4_dirs,
				drive / "Games" / "SteamLibrary" / steam_dirs / sc4_dirs_alt,
				drive / "SteamLibrary" / steam_dirs / sc4_dirs,
				drive / "SteamLibrary" / steam_dirs / sc4_dirs_alt,

				# Maxis (probably not patched)
				drive / "Program Files" / "Maxis" / sc4_dirs,
				drive / "Program Files (x86)" / "Maxis" / sc4_dirs,
				drive / "Games" / "Maxis" / sc4_dirs,

				# Generic (probably pirated copies lol)
				drive / sc4_dirs,
				drive / sc4_dirs_alt,
				drive / "Games" / sc4_dirs,
				drive / "Games" / sc4_dirs_alt,
				drive / "My Games" / sc4_dirs,
				drive / "My Games" / sc4_dirs_alt,
				drive / "Game Library" / sc4_dirs,
				drive / "Game Library" / sc4_dirs_alt,
				drive / "Program Files" / sc4_dirs,
				drive / "Program Files" / sc4_dirs_alt,
				drive / "Program Files (x86)" / sc4_dirs,
				drive / "Program Files (x86)" / sc4_dirs_alt,

			]

	else:

		# This list could be expanded if Linux/MacOS users want to put what paths they use
		possible_paths: list[Path] = [

			# Custom (specified by the user)
			config_path,

			# Steam on Linux (runs through Proton)
			Path("~/.local/share/Steam/steamapps/common/SimCity 4 Deluxe/Apps/SimCity 4.exe").expanduser(),

		]

	# Return the FIRST path that exists in the list
	for possible_path in possible_paths:
		if possible_path.is_file():
			return possible_path

	# Return `None` if none of the paths exist
	return None


def start_sc4(bridge_port=None):
	"""Attempts to find the install path of SimCity 4 and launches the game with custom launch parameters if found. `bridge_port` is passed to the SC4MP DLL, so it can connect to the game monitor (see `GameBridge`)."""

	print("Starting SimCity 4...")

	# Variables related to game monitor exit, etc. etc.
	global sc4mp_allow_game_monitor_exit_if_error, sc4mp_game_exit_ovveride
	sc4mp_allow_game_monitor_exit_if_error = False
	sc4mp_game_exit_ovveride = False

	# Check if SC4 is already running
	#  -> unless more than one launcher is allowed
	if not sc4mp_allow_multiple:
		try:
			if process_exists("simcity 4.exe"):
				show_error("SimCity 4 is already running!")
				return
		except Exception as e:
			show_error(e, no_ui=True)

	# Get path to SC4 using a list of possible paths
	path = get_sc4_path()

	# Cancel launch if path to SC4 not found
	if not path:
		show_error("Path to SimCity 4 not found. Specify the correct path in settings.")
		return

	resw = sc4mp_config["SC4"]["resw"]
	resh = sc4mp_config["SC4"]["resh"]

	if 0 in (resw, resh):
		if sc4mp_ui:
			resw = sc4mp_ui.winfo_screenwidth()
			resh = sc4mp_ui.winfo_screenheight()
		else:
			resw = 1280
			resh = 800


	# Arguments set based on config settings
	arguments = [str(path.absolute()),  # absolute, since the game is started from its own folder
			  f'-UserDir:"{SC4MP_LAUNCHPATH}{os.sep}"', # add trailing slash here because SC4 expects it
			  '-intro:off',
			  '-CustomResolution:enabled',
			  f'-r{resw}x{resh}x32',
			  f'-CPUCount:{sc4mp_config["SC4"]["cpu_count"]}',
			  f'-CPUPriority:{sc4mp_config["SC4"]["cpu_priority"]}'
			  ]
	if sc4mp_config["SC4"]["fullscreen"]:
		arguments.append('-f')
	else:
		arguments.append('-w')
	if sc4mp_allow_multiple:
		arguments.append('-AllowMultipleInstances')  # otherwise the game quits if another copy is running
	arguments.extend(sc4mp_config["SC4"]["additional_properties"].split())  # assumes that properties do not have spaces

	# `True` if the game is installed using Steam
	steam_sc4 = is_steam_sc4(path)

	# Set to `True` once the game is launched successfully with the Steam browser protocol
	steam_launch = False

	# If SC4 is installed through Steam, try to launch it using the Steam browser protocol
	if sc4mp_config["SC4"]["use_steam_browser_protocol"] == 2  or (sc4mp_config["SC4"]["use_steam_browser_protocol"] == 1 and steam_sc4):

		# Steam browser protocol command
		command = "steam://run/24780//" + ' '.join(arguments[1:]).replace("\\", "\\\\").replace('"', '\\"') + "/"

		# Notify the user about the Steam dialog box that will popup
		#messagebox.showinfo(title=SC4MP_TITLE, message="Steam will now ask your permission to launch SC4 with custom arguments.\n\nClick \"Continue\" on the Steam dialog box to launch SC4.\n\nConnection will be cancelled in 30 seconds if the game does not launch.")

		# Launch the game
		print(f"- using Steam browser protocol ('{command}').")
		if bridge_port is not None:
			print("[WARNING] The game can't be passed environment variables through Steam, so the SC4MP DLL won't connect to the launcher.")
		try:
			steam_launch = webbrowser.open(command)
			if not steam_launch:
				print("[WARNING] Unable to launch SimCity 4 using the Steam browser protocol (`webbrowser.open` returned `False`).")
		except Exception as e:
			show_error(f"Unable to launch SimCity 4 using the Steam browser protocol.\n\n{e}", no_ui=True)

	# If SC4 isn't installed through Steam, or if launching it through the Steam browser protocol didn't work, launch the SC4 exe directly
	if not steam_launch:

		# Regular command
		command = ' '.join(arguments)

		# Tell the SC4MP DLL where to connect
		env = None
		if bridge_port is not None:
			env = dict(os.environ, SC4MP_BRIDGE_PORT=str(bridge_port))

		# Launch the game from its own folder, like its shortcut does (some DLL plugins use relative paths, e.g. SC4Fix writes "SC4Fix.log" to the working directory)
		print(f"- launching directly ('{command}').")
		try:
			if is_windows():
				subprocess.run(command, executable=arguments[0], cwd=path.parent, env=env) 			# `subprocess.run(arguments)` won't work on Windows for some unknowable reason; `executable` stops Windows guessing where the exe path ends
			else:
				subprocess.run(arguments, cwd=path.parent, env=env)  			# on Linux, the first String passed as argument must be a file that exists
		except PermissionError as e:
			show_error(f"The launcher does not have the necessary privileges to launch SimCity 4. Try running the SC4MP Launcher as administrator.")

	else:

		# Using Steam SC4 otherwise
		steam_sc4 = True

	# Wait an extra 30 seconds if running the Steam version of SC4 (needed for Steam browser protocol, also sometimes Steam isn't started yet)
	if steam_sc4:
		try:
			time.sleep(1)
			count = 0
			while process_exists("Steam.exe") and not process_exists("simcity 4.exe") and count < 30:
				time.sleep(1)
				count += 1
		except Exception as e:
			show_error(e, no_ui=True)
			time.sleep(30)

	# Wait for SC4 to close if running the Steam version of SC4 (the Steam version of SC4 spawns a separate process)
	if steam_sc4:
		sc4mp_allow_game_monitor_exit_if_error = True
		time.sleep(5)
		while True:
			if sc4mp_game_exit_ovveride:
				print("Exiting without checking whether SC4 is still running...")
				return
			try:
				while process_exists("simcity 4.exe"):
					time.sleep(1)
				break
			except Exception as e:
				show_error("An error occurred while checking if SC4 had exited yet.", no_ui=True)
				time.sleep(10)

	# SimCity 4 has closed
	print("SimCity 4 closed.")


def uses_steam_browser_protocol() -> bool:
	"""Whether `start_sc4` will start the game through Steam's browser protocol."""

	setting = sc4mp_config["SC4"]["use_steam_browser_protocol"]
	if setting == 2:
		return True
	if setting == 1:
		path = get_sc4_path()
		return path is not None and is_steam_sc4(path)
	return False


def uses_legacy_game_monitor() -> bool:
	"""Whether the legacy game monitor is used instead of the SC4MP DLL: when the player chose it, or when the game is started through Steam, which can't pass the DLL the launcher's port."""

	return sc4mp_config["GENERAL"]["legacy_game_monitor"] or uses_steam_browser_protocol()


def is_steam_sc4(path: Path):

	#COMMON_STEAM_FILES = ["Steam.dll", "steam_api.dll", "steam_api64.dll", "steam_appid.txt", "steamclient.dll", "steamclient64.dll"]

	#exec_dir = path.parent.parent
	#exec_dir_filenames = os.listdir(exec_dir)

	#for steam_filename in COMMON_STEAM_FILES:
	#	if steam_filename in exec_dir_filenames:
	#		return True

	return "steamapps" in [directory.name.lower() for directory in path.parents]


def process_exists(process_name): #TODO add MacOS compatability / deprecate in favor of `process_count`?

	if is_windows():
		call = 'TASKLIST', '/FI', 'imagename eq %s' % process_name
		output = subprocess.check_output(call, shell=True).decode()
		last_line = output.strip().split('\r\n')[-1]
		return last_line.lower().startswith(process_name.lower())
	else:
		return None


def get_sc4mp_path(filename: str) -> Path:
	"""Returns the path to a given file in the SC4MP "resources" subdirectory"""
	return Path(SC4MP_RESOURCES_PATH) / filename


def random_string(length):
	"""Returns a random string of ascii letters of the specified length."""
	return ''.join(random.SystemRandom().choice(string.ascii_letters + string.digits) for i in range(length))


def purge_directory(directory: Path, recursive=True) -> None:
	"""Deletes all files and subdirectories of a directory. Files something else deletes meanwhile (eg. a loader that was cancelled but is still finishing) are skipped."""

	def ignore_missing(function, path, exc_info):
		if not issubclass(exc_info[0], FileNotFoundError):
			raise exc_info[1]

	for path in directory.iterdir():
		for attempt in range(5):	# retry, since another process (e.g. OneDrive or antivirus) may only be using the file briefly
			try:
				if path.is_file():
					path.unlink(missing_ok=True)
				elif path.is_dir():
					if recursive:
						shutil.rmtree(path, onerror=ignore_missing)
				break
			except PermissionError as e:
				if attempt == 4:
					raise ClientException(f'Failed to delete "{path}" because the file is being used by another process.') from e #\n\n' + str(e)
				time.sleep(.5)


def directory_size(directory: Path) -> int:
	"""Returns the size of a directory recursively."""

	size = 0

	with os.scandir(directory) as items:
		for item in items:
			if item.is_file():
				size += item.stat().st_size
			elif item.is_dir():
				size += directory_size(item.path)

	return size


def load_json(filename):
	"""Returns data from a json file as a dictionary."""
	try:
		with open(filename, 'r') as file:
			data = json.load(file)
			if data == None:
				return dict()
			else:
				return data
	except FileNotFoundError:
		return dict()


def update_json(filename, data):
	"""Writes data as a dictionary to a json file."""
	# Write to a temporary file first so a crash or error mid-write can't truncate the original
	temp_filename = f"{filename}.tmp"
	with open(temp_filename, 'w') as file:
		json.dump(data, file, indent=4)
		file.flush()
		os.fsync(file.fileno())
	try:
		os.replace(temp_filename, filename)
	except PermissionError:
		# On Windows, the replace fails while another process (antivirus, OneDrive, etc.) has the file open, so fall back to writing in place
		with open(filename, 'w') as file:
			json.dump(data, file, indent=4)
		os.unlink(temp_filename)


def show_error(e, no_ui=False):
	"""Shows an error message in the console and optionally in the UI."""
	message = None
	if isinstance(e, str):
		message = e
	else:
		message = str(e)

	print(f"[ERROR] {message}\n\n{traceback.format_exc()}")

	if not no_ui:
		if sc4mp_ui != None:
			if sc4mp_ui == True:
				tk.Tk().withdraw()
				close_splash()
			messagebox.showerror(SC4MP_TITLE, message)


def startfile(filename):
	syst = platform.system()
	if syst == "Windows":
		os.startfile(filename)
	else:
		opener = "open" if syst == "Darwin" else "xdg-open"  # Linux
		subprocess.call([opener, filename])


def find_server_installation() -> Optional[Path]:
	"""Finds the SC4MP Server installation, from the `server_path` setting or else from where its installer recorded it."""

	server_path = sc4mp_config["HOSTING"]["server_path"]
	if server_path and (Path(server_path) / "sc4mpserver.exe").exists():
		return Path(server_path)

	try:
		import winreg
	except ImportError:
		return None	# not on Windows

	# The installer installs per user (HKCU), but check HKLM too in case it was installed for all users
	for hive in [winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE]:
		try:
			with winreg.OpenKey(hive, SC4MP_SERVER_UNINSTALL_KEY) as key:
				install_location = Path(winreg.QueryValueEx(key, "InstallLocation")[0])
		except OSError:
			continue	# not installed in this hive
		if (install_location / "sc4mpserver.exe").exists():
			sc4mp_config["HOSTING"]["server_path"] = str(install_location)
			sc4mp_config.update()
			return install_location

	return None


def open_logs():
	if has_powershell():
		subprocess.Popen([
			"cmd.exe", "/c", "start", "cmd.exe", "/k",
			f"@echo off && powershell -NoProfile -ExecutionPolicy Bypass -Command $Host.UI.RawUI.WindowTitle = \"{SC4MP_TITLE}\"; gc sc4mpclient.log -Encoding UTF8 -Wait -Tail 1000"
		])
	else:
		startfile(SC4MP_LOG_PATH)


def fatal_error():
	"""Shows a fatal error message in the console and the UI. Exits the program."""

	message = f"A fatal error occurred.\n\n{traceback.format_exc()}"

	print(f"[FATAL] {message}")

	if sc4mp_ui != None:
		if sc4mp_ui == True:
			tk.Tk().withdraw()
			close_splash()
		messagebox.showerror(SC4MP_TITLE, message)
		open_logs()

	try:
		cleanup()
	except Exception as e:
		show_error(e, no_ui=True)

	sys.exit()


def show_warning(e):
	"""Shows a warning in the console and the UI."""
	message = None
	if isinstance(e, str):
		message = e
	else:
		message = str(e)

	print(f"[WARNING] {message}")

	if sc4mp_ui != None:
		if sc4mp_ui == True:
			tk.Tk().withdraw()
			close_splash()
		messagebox.showwarning(SC4MP_TITLE, message)


def center_window(window):
	"""Centers a tkinter window."""
	win = window
	win.update_idletasks()
	width = win.winfo_width()
	frm_width = win.winfo_rootx() - win.winfo_x()
	win_width = width + 2 * frm_width
	height = win.winfo_height()
	titlebar_height = win.winfo_rooty() - win.winfo_y()
	win_height = height + titlebar_height + frm_width
	x = win.winfo_screenwidth() // 2 - win_width // 2
	y = win.winfo_screenheight() // 2 - win_height // 2
	win.geometry(f'{width}x{height}+{x}+{y}')
	win.deiconify()


def prep_server(path: Path) -> None:
	"""Runs the server executable in prep mode. Takes the server path as an argument."""
	subprocess.Popen(f"sc4mpserver.exe -prep --server-path {path}")


def start_server(path: Path) -> None:
	"""Runs the server executable. Takes the server path as an argument."""
	subprocess.Popen(f"sc4mpserver.exe --server-path {path}", creationflags=subprocess.CREATE_NEW_CONSOLE)

	#th.Thread(target=lambda: subprocess.Popen("sc4mpserver.exe --server-path " + str(path))).start()


def update_config_value(section, item, value):
	"""Updates a value in the config, attempting to convert it to the proper data type."""
	try:
		t = type(sc4mp_config[section][item])
		sc4mp_config[section][item] = t(value)
	except Exception:
		show_error(f'Invalid config value for "{item}" in section "{section}"', no_ui=True)


def get_fullpaths_recursively(dir: Path) -> list[Path]:
	"""Returns full paths of all files in a directory recursively."""
	return [path for path in dir.rglob("*") if path.is_file()]


def get_relpaths_recursively(dir: Path) -> list[Path]:
	"""Returns relative paths of all files in a directory recursively."""
	return [path.relative_to(dir) for path in dir.rglob("*") if path.is_file()]


def set_server_data(entry, server):
	"""Updates the json entry for a given server with the appropriate values."""
	entry["host"] = server.host
	entry["port"] = server.port
	entry["server_name"] = server.server_name
	entry["server_description"] = server.server_description
	entry["server_url"] = server.server_url
	entry["server_version"] = server.server_version
	entry["password_enabled"] = server.password_enabled
	entry["user_plugins"] = server.user_plugins_enabled
	entry.setdefault("first_contact", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
	entry["last_contact"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_sc4_cfg_path() -> Path: #TODO can this find the cfg for the origin version?
	"""Returns the path to the `SimCity 4.cfg` file"""
	return Path(SC4MP_LAUNCHPATH) / "SimCity 4.cfg"


def get_sc4_cfg() -> dict:
	"""Returns data parsed from the SimCity 4.cfg file"""
	return SC4Config(get_sc4_cfg_path(), error_callback=show_error).get_simcity_4_cfg()


def get_last_region_name() -> str:
	"""Returns the last open region stored in the `SimCity 4.cfg` file."""
	return get_sc4_cfg()["LastRegionName"]


def region_open(region) -> bool:
	"""Checks if a given region is open in SC4."""
	return region == get_last_region_name()


def refresh_region_open() -> bool:
	"""Checks if the refresh region is open in SC4"""
	return region_open("Refresh...")


def prep_region_config(path):

	try:

		REGION_NAME_PREFIX = "[SC4MP] "

		config = configparser.RawConfigParser()
		config.read(path)

		region_name = config.get("Regional Settings", "Name")

		if not region_name.startswith(REGION_NAME_PREFIX):

			config.set("Regional Settings", "Name", REGION_NAME_PREFIX + region_name)

			with open(path, 'wt') as config_file:
				config.write(config_file)

	except Exception as e:

		raise ClientException(f"Failed to prepare region config at {path}.") from e


def get_offline_regions_path(server_id: str) -> Path:
	"""Returns the path to the local copy of a server's regions (see `update_offline_regions`)."""
	return Path(SC4MP_LAUNCHPATH) / "_Offline" / sanitize_directory_name(server_id)


def load_offline_regions_info(server_id: str) -> dict:
	"""Returns the note kept with the local copy of a server's regions (server name, address, when it was last synced and its files), or an empty dictionary if there's no copy."""
	return load_json(get_offline_regions_path(server_id) / "offline.json")


def has_offline_regions(server_id: str) -> bool:
	"""Whether there's a local copy of a server's regions that can be exported."""
	return (get_offline_regions_path(server_id) / "offline.json").exists()


def get_offline_regions_lock(server_id: str) -> th.RLock:
	"""Returns the lock for the local copy of a server's regions (see `update_offline_regions`)."""

	with sc4mp_offline_regions_locks_lock:
		return sc4mp_offline_regions_locks.setdefault(server_id, th.RLock())


def can_sync_offline_regions(server: Server) -> bool:
	"""Whether the player can download a server's regions to export them: it's online, and if it's private, they've joined it (and have its password, if it has one)."""

	if "Offline" in server.categories:
		return False

	if not server.private:
		return True

	if "user_id" not in sc4mp_servers_database.get(server.server_id, {}):
		return False

	if server.password_enabled and not server.password:
		return False

	return True


def can_export_regions(server: Server) -> bool:
	"""Whether the Export button is enabled for a server: its regions can be synced, or there's a copy of them."""
	return can_sync_offline_regions(server) or has_offline_regions(server.server_id)


def update_offline_regions(server: Server, file_table: list, complete=False, force=False, progress=None) -> bool:
	"""Updates the local copy of the regions of a server the player plays on, so they can still be exported if the server goes offline. `file_table` lists files (md5, size, relative path) as they are now in the `Regions` folder of the launch directory. If `complete` (after joining or refreshing), files that aren't listed are deleted from the copy, except for regions the server doesn't have anymore, which are kept. If `force` (when exporting), the copy is updated even if the setting is off or the player is a guest. `progress` is called with the bytes linked or copied so far. Errors are only logged, since a failed copy shouldn't stop the player from playing. Returns whether the copy was updated."""

	if not force:

		if not sc4mp_config["STORAGE"]["offline_regions"]:
			return False

		# Not for guests, whose cities aren't saved (the same check as the game monitor's)
		if bool(server.guest) or server.password == "":
			return False

	# One at a time. Exporting waits, but joining and the game monitor don't, since the export's sync downloads their files anyway
	lock = get_offline_regions_lock(server.server_id)
	if not lock.acquire(blocking=force):
		print("[WARNING] Not updating the offline regions, since they're being updated already.")
		return False

	print("Updating the offline regions...")

	offline_path = get_offline_regions_path(server.server_id)
	offline_regions_path = offline_path / "Regions"
	regions_path = Path(SC4MP_LAUNCHPATH) / "Regions"
	cache_path = Path(SC4MP_LAUNCHPATH) / "_Cache"

	info = load_offline_regions_info(server.server_id)
	files = info.get("files", {})
	regions = info.get("regions", {})
	failed = False
	stopped = False	# by `progress` (an export window closed), so what was copied is kept for the next try

	try:

		# Only the files that changed since the copy was last updated
		updates = []
		copy_size = 0
		for checksum, filesize, relpath in file_table:
			if files.get(relpath) == {"hashcode": checksum, "size": filesize} and (offline_regions_path / relpath).exists():
				continue
			updates.append((checksum, filesize, relpath))
			cached_path = cache_path / sanitize_directory_name(checksum)
			if not (cached_path.exists() and cached_path.stat().st_size == filesize):
				copy_size += filesize

		# Don't fill up the disk (files linked from the cache take no space)
		free_space = shutil.disk_usage(SC4MP_LAUNCHPATH).free
		if copy_size > 0 and copy_size + SC4MP_OFFLINE_REGIONS_FREE_SPACE > free_space:
			print(f"[WARNING] Not enough disk space to update the offline regions ({format_filesize(copy_size)} needed, {format_filesize(free_space)} free).")
			failed = True
			return False

		offline_regions_path.mkdir(parents=True, exist_ok=True)

		size_updated = 0
		for checksum, filesize, relpath in updates:

			source = sanitize_relpath(regions_path, relpath)
			destination = sanitize_relpath(offline_regions_path, relpath)
			cached_path = cache_path / sanitize_directory_name(checksum)

			# Write to a temporary file first, so a failed copy doesn't leave a broken file in the copy
			destination.parent.mkdir(parents=True, exist_ok=True)
			temp_path = destination.with_name(destination.name + ".tmp")
			temp_path.unlink(missing_ok=True)

			try:

				# Hard link the cached file if there is one, so the copy takes no extra disk space. Cached files are never changed, only replaced, so this is safe.
				# Only files SC4 never opens are linked (the copies in the launch directory, which SC4 writes to, are always copied)
				linked = False
				if cached_path.exists() and cached_path.stat().st_size == filesize:
					try:
						os.link(cached_path, temp_path)
						linked = True
					except OSError:
						source = cached_path	# eg. the file system doesn't support hard links, so copy the cached file instead, since the launcher changes some files in the launch directory (eg. `region.ini`)

				# Otherwise copy the file from the launch directory, checking it's still the version listed (SC4 may have changed it meanwhile)
				if not linked:
					if not source.exists():
						continue	# eg. a file the player chose not to download
					hash_md5 = hashlib.md5()
					with source.open("rb") as rfile, temp_path.open("wb") as wfile:
						for chunk in iter(lambda: rfile.read(SC4MP_BUFFER_SIZE * 256), b""):
							hash_md5.update(chunk)
							wfile.write(chunk)
					if hash_md5.hexdigest() != checksum:
						print(f'[WARNING] Not saving "{relpath}", since it changed while it was being copied.')
						temp_path.unlink()
						failed = True
						continue

				os.replace(temp_path, destination)

			except Exception:
				temp_path.unlink(missing_ok=True)
				raise

			files[relpath] = {"hashcode": checksum, "size": filesize}

			size_updated += filesize
			if progress is not None:
				try:
					progress(size_updated)
				except Exception:
					stopped = True
					raise

		# Delete files the server doesn't have anymore, and empty folders. Keep the regions the server removed, so they can still be exported, and note when they were removed
		if complete:
			relpaths = [entry[2] for entry in file_table]
			server_regions = [relpath.split("/")[0] for relpath in relpaths if "/" in relpath]
			for region in server_regions:
				regions.setdefault(region, {}).pop("removed", None)
			for path in get_fullpaths_recursively(offline_regions_path):
				relpath = path.relative_to(offline_regions_path).as_posix()
				if relpath in relpaths:
					continue
				if "/" in relpath and relpath.split("/")[0] not in server_regions:
					regions.setdefault(relpath.split("/")[0], {}).setdefault("removed", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
					continue
				path.unlink()
				files.pop(relpath, None)
			for path in sorted(offline_regions_path.rglob("*"), reverse=True):
				if path.is_dir() and not any(path.iterdir()):
					path.rmdir()

	except Exception as e:

		failed = True
		print(f"[WARNING] Unable to update the offline regions. {e}")

	finally:

		# Keep the note up to date with the files that were saved, even if some failed. If the first copy failed, delete what was copied, since it can't be exported anyway (unless it was stopped, so the next try goes on from there)
		try:
			if failed and "last_synced" not in info and not stopped:
				shutil.rmtree(offline_path, ignore_errors=True)
			elif offline_regions_path.exists():
				info["server_id"] = server.server_id
				info["server_name"] = server.server_name
				info["host"] = server.host
				info["port"] = server.port
				if not failed:
					info["last_synced"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
				info["files"] = files
				info["regions"] = regions
				update_json(offline_path / "offline.json", info)
		except Exception as e:
			print(f"[WARNING] Unable to update the offline regions. {e}")

		lock.release()

	return not failed


def sync_offline_regions(server: Server, progress=None, waiting=None) -> None:
	"""Brings the local copy of a server's regions up to date with the server before exporting them, downloading only the files that changed. Raises an exception if it couldn't. `progress` is called with the bytes of the files that changed downloaded or copied so far, and in all. `waiting` is called if it has to wait for another update of the copy to finish first."""

	# One at a time, also with the game monitor's updates
	lock = get_offline_regions_lock(server.server_id)
	if lock.acquire(blocking=False):
		lock.release()
	else:
		print("Waiting for the offline regions to finish updating...")
		if waiting is not None:
			waiting()
	with lock:

		print("Synchronizing the offline regions...")

		# Private servers only send their regions to their mayors
		if server.private:
			server.authenticate()

		with server.socket() as s:
			file_table = s.regions_table()

		offline_path = get_offline_regions_path(server.server_id)
		offline_regions_path = offline_path / "Regions"
		cache_path = Path(SC4MP_LAUNCHPATH) / "_Cache"

		info = load_offline_regions_info(server.server_id)
		files = info.get("files", {})

		# Only the files that changed and aren't cached (`update_offline_regions` links the cached ones)
		downloads = []
		total_size = 0	# of the files that changed, downloaded or cached, for the progress bar
		for checksum, filesize, relpath in file_table:
			if files.get(relpath) == {"hashcode": checksum, "size": filesize} and (offline_regions_path / relpath).exists():
				continue
			total_size += filesize
			cached_path = cache_path / sanitize_directory_name(checksum)
			if cached_path.exists() and cached_path.stat().st_size == filesize:
				continue
			downloads.append([checksum, filesize, relpath])

		# Report the start, which also stops here if the export window was closed while this waited for the lock or the file table
		if progress is not None:
			progress(0, total_size)

		# Don't fill up the disk
		download_size = sum(entry[1] for entry in downloads)
		free_space = shutil.disk_usage(SC4MP_LAUNCHPATH).free
		if download_size > 0 and download_size + SC4MP_OFFLINE_REGIONS_FREE_SPACE > free_space:
			raise ClientException(f"Not enough disk space to sync the regions ({format_filesize(download_size)} needed, {format_filesize(free_space)} free).")

		# Download them into the cache, as joining does, so the next join doesn't download them again, and link each one into the copy right away (before the cache can evict it). Written to temporary files first, so a failed download doesn't leave a broken file
		size_downloaded = 0
		try:
			if downloads:
				cache_size = directory_size(cache_path)	# measured once, as joining does
				with server.socket() as s:
					for checksum, filesize, relpath, chunks in s.regions_data(downloads):

						cached_path = cache_path / sanitize_directory_name(checksum)
						cached_temp_path = cached_path.with_name(cached_path.name + ".tmp")
						destination = sanitize_relpath(offline_regions_path, relpath)
						destination.parent.mkdir(parents=True, exist_ok=True)
						temp_path = destination.with_name(destination.name + ".tmp")

						# Make room in the cache, as joining does
						if cached_path.exists():
							cache_size -= cached_path.stat().st_size
						cached_path.unlink(missing_ok=True)
						while any(cache_path.iterdir()) and cache_size > (1000000 * int(sc4mp_config["STORAGE"]["cache_size"])) - filesize:
							random_cache = random.choice(list(cache_path.iterdir()))
							cache_size -= random_cache.stat().st_size
							random_cache.unlink()
						cache_size += filesize

						try:
							with cached_temp_path.open("wb") as file:
								for chunk in chunks:
									file.write(chunk)
									size_downloaded += len(chunk)
									if progress is not None:
										progress(size_downloaded, total_size)
							cached_temp_path.replace(cached_path)	# only cache the file once its checksum has been verified
							temp_path.unlink(missing_ok=True)
							try:
								os.link(cached_path, temp_path)
							except OSError:
								shutil.copyfile(cached_path, temp_path)	# eg. the file system doesn't support hard links
							os.replace(temp_path, destination)
						except Exception:
							cached_temp_path.unlink(missing_ok=True)
							temp_path.unlink(missing_ok=True)
							raise

						files[relpath] = {"hashcode": checksum, "size": filesize}
		finally:
			if downloads and offline_regions_path.exists():
				info["files"] = files
				update_json(offline_path / "offline.json", info)

		# Link the cached files, delete the files the server doesn't have anymore, and note when the copy was synced
		update_progress = None
		if progress is not None:
			update_progress = lambda size_updated: progress(size_downloaded + size_updated, total_size)
		if not update_offline_regions(server, file_table, complete=True, force=True, progress=update_progress):
			raise ClientException("Unable to update the offline regions. See the log for details.")


def format_download_size(size):
	if size == 0:
		return "..."
	else:
		return format_filesize(size)


def get_bitmap_dimensions(filename):


	with open(filename, "rb") as file:
		data = bytearray(file.read())

	width = struct.unpack_from('<i', data, 18)
	height = struct.unpack_from('<i', data, 22)

	return width[0], height[0]


def arp():
	if is_windows():
		call = 'arp', '-a'
		output = subprocess.check_output(call, shell=True).decode()
		return [line for line in re.findall('([-.0-9]+)\s+([-0-9a-f]{17})\s+(\w+)', output)]
	else: #TODO make this work on other platforms besides Windows
		return []


def format_url(url: str) -> str:
	if not (url.startswith("http://") or url.startswith("https://")):
		return f"http://{url}"
	else:
		return url


def sync_simcity_4_cfg(to_mp=False):

	try:

		# Get paths to singleplayer and multiplayer `SimCity 4.cfg` files
		sp_config_path = Path("~/Documents/SimCity 4/SimCity 4.cfg").expanduser()
		mp_config_path = SC4MP_LAUNCHPATH / "SimCity 4.cfg"

		# Pick the source and destination based on whether the transfer is to or from multiplayer
		source = sp_config_path if to_mp else mp_config_path
		destination = mp_config_path if to_mp else sp_config_path

		# Copy the files
		print(f"\"{source}\" -> \"{destination}\"")
		if source.exists():
			if destination.exists():
				backup = destination.with_suffix(destination.suffix + ".bak")
				if not backup.exists():
					shutil.copy(destination, backup)
				os.unlink(destination)
			shutil.copy(source, destination)

	except Exception as e:

		show_error(f"An error occurred while transfering the SimCity 4 config.\n\n{e}", no_ui=True)


def copy_to_clipboard(text: str):

	sc4mp_ui.clipboard_clear()
	sc4mp_ui.clipboard_append(text)


def get_image_pids(image_name) -> list[int] | None:
	"""
	Find the PIDs of processes with the given image name on Windows.

	Args:
		image_name (str): The name of the process image (e.g., "notepad.exe").

	Returns:
	    list: A list of PIDs for processes matching the given image name.
	"""

	if is_windows():

		pids = []

		try:

			# Use tasklist to get the list of processes
			result = subprocess.run(["tasklist"], capture_output=True, text=True, check=True, shell=True)
			lines = result.stdout.splitlines()

			# Regex pattern to match process name followed by its PID
			pattern = re.compile(rf"^{re.escape(image_name)}\s+(\d+)", re.IGNORECASE)

			for line in lines:
				match = pattern.match(line)
				if match:
					try:
						pids.append(int(match.group(1)))  # Extract PID
					except ValueError:
						pass

			return pids if pids else None

		except subprocess.CalledProcessError as e:
			print(f"An error occurred while getting image PIDs.\n\n{e}")
			return None

	else:

		return None


def close_splash():

	try:
		import pyi_splash
		pyi_splash.close()
	except ImportError:
		pass


def window_open(image_name):
    """
    Check if a process with the given image name has an open, visible window.

    Args:
        image_name (str): The name of the process image (e.g., "notepad.exe").

    Returns:
        bool: True if at least one instance of the process has a visible window, False otherwise.
    """

    pids = get_image_pids(image_name)

    if not pids:
        return False  # No matching processes found

    EnumWindows = ctypes.windll.user32.EnumWindows
    IsWindowVisible = ctypes.windll.user32.IsWindowVisible
    GetWindowThreadProcessId = ctypes.windll.user32.GetWindowThreadProcessId

    # Properly define the callback function with ctypes
    def callback(hwnd, lParam):
        """Callback function to check if a window belongs to the given PID and is visible."""
        window_pid = ctypes.c_ulong()
        GetWindowThreadProcessId(hwnd, ctypes.byref(window_pid))

        if window_pid.value in pids and IsWindowVisible(hwnd):
            ctypes.cast(lParam, ctypes.POINTER(ctypes.c_bool)).contents.value = True
            return False  # Stop enumeration

        return True  # Continue searching

    # Create a ctypes boolean variable to store result
    found = ctypes.c_bool(False)

    # Convert callback to proper function pointer type
    CALLBACK_TYPE = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_int, ctypes.c_void_p)
    EnumWindows(CALLBACK_TYPE(callback), ctypes.byref(found))

    return found.value


# Objects

class Server:
	"""An interface for interaction with a server."""


	def __init__(self, host, port):

		self.host = host
		self.port = port

		self.fetched = False
		#self.stats = False
		self.password = None
		self.user_id = None
		self.guest = None
		self.chat_enabled = False
		self.guest_chat = False

		self.categories = ["All"]
		if self.host == SC4MP_SERVERS_DOMAIN:
			self.categories.append("Official")

		self.regions: list[Path] = []


	def fetch(self):
		"""Retreives basic information from a server and saves them as instance variables. Updates the json entry for the server if possible."""

		# Mark server as fetched
		self.fetched = True

		# Request server info
		try:
			with self.socket() as s:
				server_info = s.info()
		except Exception as e:
			raise ClientException("Unable to find server. Check the IP address and port, then try again.") from e

		#server_info = self.request("info")
		#if server_info is not None:
		#	try:
		#		server_info = json.loads("{"+ "{".join(server_info.split("{")[1:]))
		#		#print(server_info)
		#	except Exception:
		#		raise ClientException("Unable to fetch server info.")
		#else:
		#	raise ClientException("Unable to find server. Check the IP address and port, then try again.")

		self.server_id = sanitize_directory_name(server_info["server_id"]) #self.request("server_id")
		self.server_name = server_info["server_name"] #self.request("server_name")
		self.server_description = server_info["server_description"] #self.request("server_description")
		self.server_url = server_info["server_url"] #self.request("server_url")
		self.server_version = server_info["server_version"] #self.request("server_version")
		self.password_enabled = server_info["password_enabled"] #self.request("password_enabled") == "y"
		self.private = server_info["private"] #self.request("private") == "y"
		self.user_plugins_enabled = server_info["user_plugins_enabled"] #self.request("user_plugins_enabled") == "y"
		self.chat_enabled = server_info.get("chat_enabled", False)	# servers without chat don't send it
		self.guest_chat = server_info.get("guest_chat", False)	# whether guests can chat, which older servers don't send
		try:
			self.claim_duration = server_info["claim_duration"]
			self.max_region_claims = server_info["max_region_claims"]
			self.godmode_filter = server_info["godmode_filter"]
		except KeyError:
			pass

		if self.server_id in sc4mp_servers_database.keys():
			self.password = sc4mp_servers_database[self.server_id].get("password", None) # Needed for stat fetching private servers

		if self.password_enabled:
			self.categories.append("Private")
		else:
			self.categories.append("Public")

		#if (self.server_version != None):
		#	self.server_version = unformat_version(self.server_version)

		if self.fetched == True:
			try:
				self.update_database()
			except Exception as e:
				show_error("An error occurred while updating the server database.", no_ui = True)


	def fetch_stats(self):


		if not sc4mp_config["DEBUG"]["random_server_stats"]:

			download = self.fetch_temp()

			regions_path: Path = Path(SC4MP_LAUNCHPATH) / "_Temp" / "ServerList" / self.server_id / "Regions"

			server_time = self.time()

			mayors = []
			mayors_online = []
			claimed_area = 0
			total_area = 0
			for region in os.listdir(regions_path):
				try:
					region_path = regions_path / region
					region_config_path = region_path / "config.bmp"
					region_dimensions = get_bitmap_dimensions(region_config_path)
					region_database_path = region_path / "_Database" / "region.json"
					region_database = load_json(region_database_path)
					for coords in region_database.keys():
						city_entry = region_database[coords]
						if city_entry != None:
							owner = city_entry["owner"]
							locked = city_entry.get("locked", False)
							area = city_entry["size"] ** 2
							if locked:
								total_area -= area
							if owner != None:
								if not locked:
									claimed_area += area
								if owner not in mayors:
									mayors.append(owner)
								modified = city_entry["modified"]
								if modified != None:
									modified = datetime.strptime(modified, "%Y-%m-%d %H:%M:%S")
									if modified > server_time - timedelta(minutes=sc4mp_config["GENERAL"]["stat_mayors_online_cutoff"]) and owner not in mayors_online:
										mayors_online.append(owner)
					total_area += region_dimensions[0] * region_dimensions[1]
				except Exception as e:
					show_error(f"An error occurred while calculating region statistics for \"{region}\".", no_ui=True)

			self.stat_mayors = len(mayors) #(random.randint(0,1000))

			self.stat_mayors_online = len(mayors_online) #int(self.stat_mayors * (float(random.randint(0, 100)) / 100))

			try:
				self.stat_claimed = (float(claimed_area) / float(total_area)) #(float(random.randint(0, 100)) / 100)
			except ZeroDivisionError:
				self.stat_claimed = 1

			self.stat_download, self.stat_actual_download = download #(random.randint(0, 10 ** 11))

		ping = self.ping()
		if ping != None:
			self.stat_ping = ping

		sc4mp_servers_database[self.server_id]["stat_mayors"] = self.stat_mayors
		sc4mp_servers_database[self.server_id]["stat_mayors_online"] = self.stat_mayors_online
		sc4mp_servers_database[self.server_id]["stat_claimed"] = self.stat_claimed
		sc4mp_servers_database[self.server_id]["stat_download"] = self.stat_download
		sc4mp_servers_database[self.server_id]["stat_actual_download"] = self.stat_actual_download
		sc4mp_servers_database[self.server_id]["stat_ping"] = self.stat_ping


	def fetch_temp(self):


		REQUESTS = ["plugins", "regions"]
		DIRECTORIES = ["Plugins", "Regions"]

		total_size = 0
		download_size = 0

		cache_files = os.listdir(os.path.join(SC4MP_LAUNCHPATH, "_Cache"))

		for type_, directory in zip(REQUESTS, DIRECTORIES):

			# Set destination
			destination = Path(SC4MP_LAUNCHPATH) / "_Temp" / "ServerList" / self.server_id / directory

			# Receive file table
			with self.socket() as s:
				file_table = s.file_table(type_)

			# Get total and download size
			for entry in file_table:
				total_size += entry[1]
				if not entry[0] in cache_files:
					download_size += entry[1]

			# Prune file table as necessary
			ft = []
			for entry in file_table:
				filename = Path(entry[2]).name
				if filename in ["region.json", "config.bmp"]:
					ft.append(entry)
			file_table = ft

			# Receive files
			with self.socket() as s:

				for entry in s.file_table_data(type_, file_table):

					# Get necessary values from entry
					filesize = entry[1]
					relpath = Path(entry[2])
					chunks = entry[3]

					# Set the destination
					d = sanitize_relpath(Path(destination), relpath)

					# Create the destination directory if necessary
					d.parent.mkdir(parents=True, exist_ok=True)

					# Delete the destination file if it exists
					d.unlink(missing_ok=True)

					# Receive the file
					with d.open("wb") as dest:
						for chunk in chunks:
							dest.write(chunk)

		return (total_size, download_size)


	def update_database(self):
		"""Updates the json entry for the server."""

		# Get database entry for server
		key = self.server_id
		entry = sc4mp_servers_database.get(key, dict())
		sc4mp_servers_database[key] = entry

		# Set server categories
		if "user_id" in entry.keys():
			self.categories.append("History")
		if entry.get("bookmarked", False):
			self.categories.append("Bookmarked")

		# Set values in database entry
		set_server_data(entry, self)


	def authenticate(self):


		# Get database entry for server
		key = self.server_id
		entry = sc4mp_servers_database.get(key, dict())
		sc4mp_servers_database[key] = entry

		# Get user_id
		user_id = None
		try:
			user_id = entry["user_id"]
		except Exception:
			user_id = random_string(32)

		# Get token
		token = None
		try:
			token = entry["token"]
		except Exception:
			pass

		# Verify server can produce the user_id from the hash of the user_id and token combined
		if token != None:
			hash = hashlib.sha256(((hashlib.sha256(user_id.encode()).hexdigest()[:32]) + token).encode()).hexdigest()
			with self.socket() as s:
				if s.user_id(hash) == hashlib.sha256(user_id.encode()).hexdigest()[:32]:
					self.user_id = user_id
				else:
					if not sc4mp_config["GENERAL"]["ignore_token_errors"]:
						if sc4mp_ui:
							if messagebox.askokcancel(title=SC4MP_TITLE, message="The server failed to authenticate.\n\nThe user ID corresponding to your last login could not be produced by the server. A recent rollback of the server, or a recent failed authentication attempt may be to blame.\n\nIf you proceed, your user ID may become compromised.", icon="warning"):
								self.user_id = user_id
							else:
								raise ClientException("Connection cancelled.")
						else:
							raise ClientException("Invalid token.") #"Authentication error."
					else:
						self.user_id = user_id	# as if the warning was accepted
		else:
			self.user_id = user_id

		# Get the new token
		with self.socket() as s:
			token = s.token(
				user_id=self.user_id, version=SC4MP_VERSION,
				password=self.password
			)

		# Raise exception if no token is received
		# if len(token) < 1:
		# 	raise ClientException("Authentication failed.\n\nThe reason could be any of the following:\n(1)   You are banned from this server.\n(2)   You have too many different user accounts on this server.\n(3)   There is a problem with your internet connection.")

		# Set user_id and token in the database entry
		entry["user_id"] = user_id
		entry["token"] = token
		entry.setdefault("first_logon", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
		entry["last_logon"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")


	def ping(self):

		try:
			with self.socket() as s:
				self.server_ping, _ = calculate_latency(s.ping)
				return self.server_ping
		except (NetworkException, socket.error):
			return None


	def time(self):


		try:

			with self.socket() as s:
				return s.time()

		except Exception as e:

			show_error("Unable to get server time, using local time instead.", no_ui=True)

			return datetime.now()


	def socket(self, **options) -> ClientSocket:

		s = ClientSocket((self.host, self.port), **options)

		s.set_headers(
			version=SC4MP_VERSION,
			user_id=self.user_id,
			password=self.password
		)

		return s


# Workers

class ServerList(th.Thread):



	def __init__(self, ui, kill=None):


		th.Thread.__init__(self)

		self.ui: ServerListUI = ui

		if self.ui is not None and kill is None:
			self.ui.label["text"] = 'Getting server list...'

		self.setDaemon(True)

		self.end = False
		self.ended = False
		self.pause = False

		self.servers: dict[str:Server] = {}

		self.unfetched_servers: list[tuple] = SC4MP_SERVERS.copy()

		self.saved_servers: dict[tuple:str] = {}

		self.fetched_servers: list[tuple] = []
		self.tried_servers: list[tuple] = []
		self.hidden_servers: list[tuple] = []

		self.offline_server_count = 0

		self.server_fetchers = 0

		self.stat_mayors = dict()
		self.stat_mayors_online = dict()
		self.stat_claimed = dict()
		self.stat_actual_download = dict()
		self.stat_ping = dict()

		if self.ui:

			self.blank_icon = tk.PhotoImage(file=get_sc4mp_path("blank-icon.png"))
			self.lock_icon = tk.PhotoImage(file=get_sc4mp_path("lock-icon.png"))
			self.official_icon = tk.PhotoImage(file=get_sc4mp_path("official-icon.png"))
			self.error_icon = tk.PhotoImage(file=get_sc4mp_path("error-icon.png"))

			self.rank_bars = {}
			self.rank_bar_images = [tk.PhotoImage(file=get_sc4mp_path(f"rank-{i}.png")) for i in range(6)]
			self.ui.tree.bind("<<TreeviewSelect>>", self.update_rank_bars)
			self.ui.tree.bind("<MouseWheel>", self.update_rank_bars)

		self.temp_path = Path(SC4MP_LAUNCHPATH) / "_Temp" / "ServerList"

		self.kill = kill

		self.sort_mode_changed = False


	def run(self):


		try:

			set_thread_name("SLThread", enumerate=False)

			self.lan_servers = []
			if sc4mp_config["GENERAL"]["scan_lan"]:
				try:
					self.lan_servers = [(row[0], port) for port in range(7240, 7250) for row in [("localhost", None, None)] + arp()]
				except Exception as e:
					show_error("An error occurred while scanning for LAN servers, only internet servers will be shown.", no_ui=True)

			delete_server_ids = []
			for server_id in reversed(sc4mp_servers_database.keys()):
				server_entry = sc4mp_servers_database[server_id]
				if (server_entry.get("user_id", None) != None) or ("last_contact" not in server_entry.keys()) or (datetime.strptime(server_entry["last_contact"], "%Y-%m-%d %H:%M:%S") + timedelta(days=30) > datetime.now()):
					host = server_entry["host"]
					port = server_entry["port"]
					self.unfetched_servers.append((host, port))
					if sc4mp_config["GENERAL"]["show_offline_servers"]:
						self.saved_servers.setdefault((host, port), server_id)
				else:
					delete_server_ids.append(server_id)
			for delete_server_id in delete_server_ids:
				sc4mp_servers_database.pop(delete_server_id)

			# Fetch the servers the player joined first, the most recent first (servers joined before this was recorded come after)
			joined_servers = []
			for server_entry in list(sc4mp_servers_database.values()):
				if "last_connected" in server_entry or server_entry.get("user_id", None) != None:
					joined_servers.append((server_entry.get("last_connected", ""), (server_entry["host"], server_entry["port"])))
			joined_servers.sort(reverse=True)
			self.unfetched_servers = [server for last_connected, server in joined_servers] + self.unfetched_servers

			# But the official servers before them, by their hostname, so they're listed (and shown) as official even if the player joined them by IP address
			official_servers = [server for server in SC4MP_SERVERS if server[0] == SC4MP_SERVERS_DOMAIN]
			self.unfetched_servers = official_servers + [server for server in self.unfetched_servers if server not in official_servers]

			if self.kill != None:
				self.kill.end = True
				while not self.kill.ended:
					time.sleep(SC4MP_DELAY)
				self.clear_tree()

			#try: #TODO is this needed?
			#	purge_directory(self.temp_path)
			#except Exception as e:
			#	show_error("Error deleting temporary server list files.", no_ui=True)

			print("Fetching servers...")

			while self.end == False:

				if self.pause == False:

					# Enable or disable buttons and update labels
					server_id = self.ui.tree.focus()
					if server_id == "" or server_id not in self.servers.keys():
						self.ui.connect_button['state'] = tk.DISABLED
						self.ui.details_button['state'] = tk.DISABLED
						self.ui.export_button['state'] = tk.DISABLED
						self.ui.address_label["text"] = ""
						self.ui.description_label["text"] = ""
						self.ui.url_label["text"] = ""
					else:
						self.ui.connect_button['state'] = tk.NORMAL
						if "Offline" in self.servers[server_id].categories:
							self.ui.address_label["text"] = "Offline"
							self.ui.address_label["fg"] = "red"
							self.ui.details_button['state'] = tk.DISABLED
						else:
							self.ui.address_label["text"] = self.servers[server_id].host + ":" + str(self.servers[server_id].port)
							self.ui.address_label["fg"] = "gray"
							self.ui.details_button['state'] = tk.NORMAL
						# Online servers are synced before exporting, offline ones need a copy
						if can_export_regions(self.servers[server_id]):
							self.ui.export_button['state'] = tk.NORMAL
						else:
							self.ui.export_button['state'] = tk.DISABLED
						self.ui.description_label["text"] = self.servers[server_id].server_description
						self.ui.url_label["text"] = self.servers[server_id].server_url

					# Add all fetched servers to the server dictionary if not already present
					while len(self.fetched_servers) > 0:
						fetched_server = self.fetched_servers.pop(0)
						if fetched_server.server_id not in self.servers.keys() or not self.servers[fetched_server.server_id].fetched:
							self.servers[fetched_server.server_id] = fetched_server

					# Fetch the next unfetched server
					for unfetched_servers in [self.unfetched_servers, self.lan_servers]:
						if self.server_fetchers < 25: #100 #TODO make configurable?
							if len(unfetched_servers) > 0:
								unfetched_server = unfetched_servers.pop(0)
								if unfetched_server not in self.tried_servers:
									self.tried_servers.append(unfetched_server)
									self.server_fetchers += 1
									ServerFetcher(self, Server(unfetched_server[0], unfetched_server[1])).start()

					# Clear the tree if sort mode changed
					if self.sort_mode_changed:
						self.sort_mode_changed = False
						self.clear_tree()

					# Update stats
					server_ids = self.servers.keys()
					for server_id in server_ids:
						try:
							update_server = self.servers[server_id]
							self.stat_mayors[server_id] = update_server.stat_mayors
							self.stat_mayors_online[server_id] = update_server.stat_mayors_online
							self.stat_actual_download[server_id] = update_server.stat_actual_download
							self.stat_claimed[server_id] = update_server.stat_claimed
							self.stat_ping[server_id] = update_server.stat_ping
							self.calculate_rating(update_server)
						except Exception: #Exception as e:
							#show_error(e)
							try:
								self.stat_ping[server_id] = update_server.stat_ping
								self.calculate_rating(update_server)
							except Exception:
								pass

					# Add missing rows to the tree
					server_ids = self.servers.keys()
					filter = self.ui.combo_box.get()
					if filter == self.ui.combo_box.PLACEHOLDER_TEXT:
						filter = ""
					for server_id in server_ids:
						if (not self.ui.tree.exists(server_id)) and (not self.filter(self.servers[server_id], self.filters(filter))): #(len(filter) < 1 or (not self.filter(self.servers[server_id], self.filters(filter)))):
							#while len(self.ui.tree.get_children()) >= 50:
							#	self.ui.tree.delete(self.ui.tree.get_children()[-1])
							server = self.servers[server_id]
							tags = []
							if "Offline" in server.categories:
								image = self.error_icon
								tags.append("red")
							elif server.password_enabled:
								image = self.lock_icon
							elif "Official" in server.categories:
								image = self.official_icon
							else:
								image = self.blank_icon
							values = self.format_server(server)
							self.ui.tree.insert("", self.in_order_index(server), server_id, text=server.server_name, values=values, image=image, tags=tuple(tags))

					# Filter the tree
					filter = self.ui.combo_box.get()
					if filter == self.ui.combo_box.PLACEHOLDER_TEXT:
						filter = ""
					#if len(filter) > 0:
					try:
						category, search_terms = self.filters(filter)
						if category == "History":
							self.ui.tree['displaycolumns'] = ("#1", "#2", "#3", "#4", "#6")
							#self.ui.tree.column("#5", width=0)
							#self.ui.tree.column("#6", width=93)
							if self.ui.tree.sort == "Rank":
								self.ui.tree.sort = "Joined"
								self.clear_tree()
						else:
							self.ui.tree['displaycolumns'] = ("#1", "#2", "#3", "#4", "#5")
							#self.ui.tree.column("#5", width=93)
							#self.ui.tree.column("#6", width=0)
							if self.ui.tree.sort == "Joined":
								self.ui.tree.sort = "Rank"
								self.clear_tree()
						server_ids = self.ui.tree.get_children()
						for server_id in server_ids:
							hide = self.filter(self.servers[server_id], (category, search_terms))
							if hide and (server_id in self.ui.tree.get_children()) and (server_id not in self.hidden_servers):
								self.hidden_servers.append(server_id)
								self.ui.tree.delete(server_id)
							elif (not hide) and (server_id in self.hidden_servers):
								self.hidden_servers.remove(server_id)
								#self.ui.tree.reattach(server_id, self.ui.tree.parent(server_id), self.in_order_index(self.servers[server_id]))
					except Exception as e:
						show_error("An error occurred while filtering the server list.", no_ui=True)

					# Sort the tree
					if not self.sorted():
						server_ids = self.ui.tree.get_children()
						for index in range(len(server_ids) - 1):
							server_a_id = server_ids[index]
							server_b_id = server_ids[index + 1]
							server_a = self.servers[server_a_id]
							server_b = self.servers[server_b_id]
							if not self.in_order(server_a, server_b):
								self.ui.tree.move(server_b_id, self.ui.tree.parent(server_b_id), index)

					# Update the tree
					server_ids = self.ui.tree.get_children()
					for server_id in server_ids:
						server = self.servers[server_id]
						self.ui.tree.item(server_id, values=self.format_server(server))

					# Update primary label
					if len(self.servers) > self.offline_server_count:
						#if len(self.hidden_servers) < len(self.servers):
						self.ui.label["text"] = 'To get started, select a server below and click "Connect"'
						#else:
						#	self.ui.label["text"] = 'No servers found'
					else:
						self.ui.address_label["text"] = ""
						self.ui.description_label["text"] = ""
						self.ui.url_label["text"] = ""
						if self.server_fetchers > 0:
							self.ui.label["text"] = 'Getting server list...'
						else:
							self.ui.label["text"] = 'No servers found' #Select "Servers" then "Connect..." in the menu bar to connect to a server.'

					# Update rank bars
					self.update_rank_bars()

				# Delay
				time.sleep(SC4MP_DELAY)

			for canvas in self.rank_bars.values():
				canvas.destroy()

			self.ended = True

		except Exception as e:

			try:
				self.ended = True
			except Exception:
				pass

			# The launcher is closing, so its window is gone
			if sc4mp_shutting_down:
				return

			show_error(f"An error occurred while fetching servers.\n\n{e}") #, no_ui=True)


	def clear_tree(self):

		self.ui.tree.delete(*self.ui.tree.get_children())


	def filters(self, filter):

		if len(filter) > 0:
			search_terms = filter.split(" ")
			category = "All"
			if len(search_terms) > 0:
				if search_terms[0] == "category:":
					if len(search_terms) > 1:
						category = search_terms[1].lower().capitalize()
						for count in range(2):
							search_terms.pop(0)
					else:
						search_terms.pop(0)
			for index in range(len(search_terms)):
				if search_terms[index] == "":
					search_terms.pop(index)
			return category, search_terms
		else:
			return "All", []


	def filter(self, server: Server, filters: list[str]):

		category = filters[0]
		search_terms = filters[1]
		search_fields = [server.server_name, server.server_description, server.server_url, server.server_id, server.host]
		if len(search_terms) > 0:
			for search_field in search_fields:
				search_field = search_field.lower()
				for search_term in search_terms:
					search_term = search_term.lower()
					if search_term in search_field and category in server.categories:
						return False
		elif category in server.categories:
			return False
		return True


	def sorted(self):

		server_ids = self.ui.tree.get_children()
		if len(server_ids) < 2:
			return True
		else:
			for index in range(len(server_ids) - 1):
				server_a_id = server_ids[index]
				server_b_id = server_ids[index + 1]
				server_a = self.servers[server_a_id]
				server_b = self.servers[server_b_id]
				if not self.in_order(server_a, server_b):
					return False
			return True


	def sort(self, server_indices): #TODO doesnt work in one pass!
		"""deprecated"""
		server_ids = list(server_indices.keys())
		index_a = 0
		while index_a < len(server_ids):
			server_a_id = server_ids[index_a]
			server_a = self.servers[server_a_id]
			index_b = 0
			while index_b < index_a:
				server_b_id = server_ids[index_b]
				server_b = self.servers[server_b_id]
				if not self.in_order(server_b, server_a):
					break
				index_b += 1
			server_ids[index_a], server_ids[index_b] = server_ids[index_b], server_ids[index_a]
			index_a += 1
		for index in range(len(server_ids)):
			server_id = server_ids[index]
			server_indices[server_id] = index


	def in_order(self, server_a, server_b):

		server_a_sort_value = self.get_sort_value(server_a)
		server_b_sort_value = self.get_sort_value(server_b)
		if server_a_sort_value is None and server_b_sort_value is None:
			return True
		elif server_a_sort_value is None:
			return False
		elif server_b_sort_value is None:
			return True
		else:
			if not self.ui.tree.reverse_sort:
				return server_a_sort_value >= server_b_sort_value
			else:
				return server_a_sort_value <= server_b_sort_value


	def in_order_index(self, server):

		if self.get_sort_value(server) is not None:
			existing_server_ids = self.ui.tree.get_children()
			for index in range(len(existing_server_ids)):
				existing_server_id = existing_server_ids[index]
				existing_server = self.servers[existing_server_id]
				if self.in_order(server, existing_server):
					return index
		return "end"


	def get_sort_value(self, server):

		sort_mode = self.ui.tree.sort
		try:
			if sort_mode == "Name":
				return server.server_name
			elif sort_mode == "Mayors":
				return server.stat_mayors
			elif sort_mode == "Claimed":
				return server.stat_claimed
			elif sort_mode == "Download":
				return server.stat_actual_download if sc4mp_config["GENERAL"]["show_actual_download"] else server.stat_download
			elif sort_mode == "Ping":
				return server.stat_ping
			elif sort_mode == "Joined":
				return server.last_logon
			else:
				return server.rating
		except Exception:
			return None


	def format_server(self, server):

		functions = [
			lambda: str(server.stat_mayors) + " (" + str(server.stat_mayors_online) + ")" if server.stat_mayors_online > 0 else str(server.stat_mayors),
	    	lambda: str(int(server.stat_claimed * 100)) + "%",
		    lambda: format_download_size(server.stat_actual_download) if sc4mp_config["GENERAL"]["show_actual_download"] else format_filesize(server.stat_download),
		    lambda: str(server.stat_ping) + "ms",
		    lambda: str(round(server.rating, 1)), # (lambda: "" if sc4mp_config["GENERAL"]["show_rank_bars"] else lambda: str(round(server.rating, 1))), # + " ⭐️",
			lambda: self.format_server_join_time(server)
		]
		if sc4mp_config["GENERAL"]["show_rank_bars"]:
			functions[4] = lambda: ""
		cells = []
		for function in functions:
			try:
				cells.append(function())
			except Exception as e: #Exception as e:
				#show_error(e)
				cells.append("...") #cells.append("")
		return cells


	def format_server_join_time(self, server: Server):

		try:
			last_logon = server.last_logon
		except AttributeError:
			last_logon = sc4mp_servers_database.get(server.server_id, {}).get("last_logon", None)

		server.last_logon = last_logon

		if last_logon:
			last_logon = datetime.strptime(last_logon, "%Y-%m-%d %H:%M:%S")

		return format_time_ago(last_logon)


	def calculate_rating(self, server):

		try:

			try:
				categories = [
					.5 * (self.max_category(server.stat_mayors, self.stat_mayors.values())) * (self.max_category(server.stat_mayors_online, self.stat_mayors_online.values()) + 1),
					self.min_category(server.stat_claimed, self.stat_claimed.values()),
					self.min_category(server.stat_actual_download, self.stat_actual_download.values()),
					self.min_category(server.stat_ping, self.stat_ping.values()),
				]
				rating = 1 + sum(categories)
			except Exception:
				rating = 1 + self.min_category(server.stat_ping, self.stat_ping.values())

			try:
				server.rating = ((99 * server.rating) + rating) / 100
			except Exception:
				server.rating = rating

		except Exception:
			pass


	def max_category(self, item, array):

		item = float(item)
		try:
			return (item - min(array)) / (max(array) - min(array))
		except Exception:
			return 1.0


	def min_category(self, item, array):

		item = float(item)
		try:
			return 1.0 - ((item - min(array)) / (max(array) - min(array)))
		except Exception:
			return 1.0


	def update_rank_bars(self, event=None):

		RANK_COLUMN_ID = "#5"

		CUTOFF_Y = 260

		OFFSET_X = 18
		OFFSET_Y = 154

		IMAGE_W = 29
		IMAGE_H = 12

		CELL_W = 93
		CELL_H = 20

		# For passing clicks from the canvas to the underlying row in the tree
		def handle_click(event):

			# Get the `server_id` associated with the canvas
			canvas = event.widget
			server_id = canvas.server_id

			# Select the row which the canvas is placed on
			self.ui.tree.selection_set([server_id])
			self.ui.tree.focus(server_id)

			# Call the event handler for a single click in `ServerListUI`
			self.ui.handle_single_click(event)


		def scheduled_update():

			# Allow the function to be scheduled again
			self.ui.rank_bar_update_scheduled = False

			# Keep the old rank bars so they can be deleted after the new ones are created
			r = self.rank_bars

			# Reset the list for new rank bars
			self.rank_bars = {}

			# If "Rank" column is being displayed
			if RANK_COLUMN_ID in self.ui.tree["displaycolumns"]:

				# Loop through rows in the tree by their `server_id`
				for server_id in self.ui.tree.get_children():

					try:

						# Try to get the server rank, if it blows up (no stats, probably), use `0`
						try:
							rank = round(self.servers[server_id].rating)
						except Exception:
							rank = 0

						# Needed to choose canvas bgcolor
						selected = server_id in self.ui.tree.selection()

						# Get the bounding box of the cell in the "Rank" column
						x, y, w, h = self.ui.tree.bbox(server_id, column=RANK_COLUMN_ID)

						# If row is visible
						if y < CUTOFF_Y:

							# Unique identifier for the canvas
							key = (x, y, w, h, rank, selected)

							# If the canvas doesn't need to be updated, use the old one
							if key in r.keys():

								self.rank_bars[key] = r.pop(key)

							# Otherwise, create a new one
							else:

								canvas = tk.Canvas(
									width=IMAGE_W,
									height=IMAGE_H,
									bd=0,
									bg=("#0078D7" if selected else "white"),
									highlightthickness=0,
									relief='flat'
								)

								# For click passthrough to the underlying row
								canvas.server_id = server_id
								canvas.bind("<Button-1>", handle_click)

								# Create the rank bar image associated with the rank value
								canvas.image = self.rank_bar_images[rank]
								canvas.create_image(0, 0, anchor="nw", image=canvas.image)
								canvas.place(
									x = x + OFFSET_X + ((CELL_W - IMAGE_W) / 2),
									y = y + OFFSET_Y + ((CELL_H - IMAGE_H) / 2),
								)

								# Store the canvas so it can be deleted later, when needed
								self.rank_bars[key] = canvas

					# Can't remember why I put this here. I guess we don't care about `ValueErrors`
					except ValueError:
						pass

					# Quietly report all errors
					except Exception as e:
						show_error(e, no_ui=True)

			# Delete all old rank bars
			for canvas in r.values():
				canvas.destroy()

		# Running the function from this thread seems to cause CTDs with 0x0000005 access violations, so we use the `after` method instead
		if self.ui and sc4mp_config["GENERAL"]["show_rank_bars"]:
			if not hasattr(self.ui, "rank_bar_update_scheduled") or not self.ui.rank_bar_update_scheduled:
				self.ui.rank_bar_update_scheduled = True
				self.ui.after(0, scheduled_update)


class ServerFetcher(th.Thread):


	def __init__(self, parent: ServerList, server: Server):

		th.Thread.__init__(self)

		self.parent = parent
		self.server = server

		self.setDaemon(True)


	def run(self):

		try:

			try:

				set_thread_name("SfThread")

				print(f"Fetching {self.server.host}:{self.server.port}...")

				#print("- fetching server info...")

				try:

					self.server.fetch()

					if not self.server.fetched:
						raise ClientException("Server is not fetched.")

				except Exception as e:

					if (self.server.host, self.server.port) in self.parent.saved_servers.keys():

						self.server.server_id = self.parent.saved_servers.pop((self.server.host, self.server.port))

						server_entry: dict = sc4mp_servers_database[self.server.server_id]

						if "user_id" in server_entry.keys():

							self.server.categories = ["Offline", "History"] # "All"

							self.server.server_name = server_entry.get("server_name", f"{self.server.host}:{self.server.port}")
							self.server.server_description = server_entry.get("server_description", "")
							self.server.server_url = server_entry.get("server_url", "")

							self.parent.fetched_servers.append(self.server)

							self.parent.offline_server_count += 1

					raise ClientException("Server not found.") from e

				if self.parent.end:
					raise ClientException("The parent thread was signaled to end.")

				self.server.categories.append("Online")

				#print("- populating server statistics")

				if sc4mp_config["DEBUG"]["random_server_stats"]:

					self.server.stat_mayors = random.randint(0,1000)
					self.server.stat_mayors_online = int(self.server.stat_mayors * (float(random.randint(0, 100)) / 100))
					self.server.stat_claimed = float(random.randint(0, 100)) / 100
					self.server.stat_download = random.randint(0, 10 ** 11)
					self.server.stat_actual_download = int(self.server.stat_download * (float(random.randint(0, 100)) / 100))
					self.server.stat_ping = random.randint(0, 300)

				else:

					#if not self.server.private:
					try:
						self.server.stat_ping = sc4mp_servers_database[self.server.server_id]["stat_ping"]
						self.server.stat_mayors = sc4mp_servers_database[self.server.server_id]["stat_mayors"]
						self.server.stat_mayors_online = sc4mp_servers_database[self.server.server_id]["stat_mayors_online"]
						self.server.stat_claimed = sc4mp_servers_database[self.server.server_id]["stat_claimed"]
						self.server.stat_download = sc4mp_servers_database[self.server.server_id]["stat_download"]
						self.server.stat_actual_download = sc4mp_servers_database[self.server.server_id]["stat_actual_download"]
					except Exception:
						pass

				#print("- adding server to server list...")

				try:
					self.parent.fetched_servers.append(self.server)
				except Exception as e:
					raise ClientException("Unable to add server to server list.") from e

				#print("- starting server pinger...")

				try:
					ServerPinger(self.parent, self.server).start()
				except Exception as e:
					raise ClientException("Unable to start server pinger.") from e

				#print("- fetching server list...")

				try:
					self.server_list()
				except Exception as e:
					raise ClientException("Unable to fetch server list.") from e

				#if not self.server.private:

					#print("- fetching server stats...")

				try:
					self.fetch_stats()
				except Exception as e:
					print(f"[WARNING] Unable to fetch server stats for {self.server.host}:{self.server.port}! " + str(e))

				#print("- done.")

			except Exception as e:

				print(f"[WARNING] Failed to fetch {self.server.host}:{self.server.port}! " + str(e))

			self.parent.server_fetchers -= 1

		except Exception as e:

			show_error(f"A server fetcher thread encountered an unexpected error.\n\n{e}")


	def fetch_stats(self):

		self.server.fetch_stats()


	def server_list(self):

		with self.server.socket() as s:
			for host, port in s.server_list():
				self.parent.unfetched_servers.append((host, port))


class ServerPinger(th.Thread):


	def __init__(self, parent, server):

		th.Thread.__init__(self)

		self.parent = parent
		self.server = server

		self.setDaemon(True)


	def run(self):

		try:

			set_thread_name("SpThread")

			while not self.parent.end:
				time.sleep(len(self.parent.servers) + 1)
				if not self.parent.pause:
					ping = self.server.ping()
					if ping != None:
						self.server.stat_ping = ping #int((self.server.stat_ping + ping) / 2)
						sc4mp_servers_database[self.server.server_id]["stat_ping"] = ping

		except Exception as e:

			show_error(f"A server pinger thread encountered an unexpected error\n\n{e}", no_ui=True)


class ServerLoader(th.Thread):



	def __init__(self, ui, server):


		th.Thread.__init__(self)

		self.ui = ui
		self.server: Server = server

		self.cancelled = False	# the player closed the loading window
		self.loaded = False	# done loading and launching the game, which closing the window no longer stops

		self.setDaemon(True)

		if sc4mp_ui != None:
			sc4mp_ui.withdraw()


	def run(self):


		try:

			set_thread_name("SldThread", enumerate=False)

			if self.ui != None:

				# Prompt the SC4 intallation directory while not found
				while get_sc4_path() is None:
					if not messagebox.askokcancel(SC4MP_TITLE, 'No SimCity 4 installation found. \n\nPlease provide the correct installation path.'):
						self.ui.destroy()
						if sc4mp_exit_after:
							sc4mp_ui.destroy()
						else:
							sc4mp_ui.deiconify()
						return
					path = filedialog.askdirectory(parent=self.ui)
					if len(path) > 0:
						sc4mp_config["SC4"]["game_path"] = path
						if sc4mp_config["SC4"]["use_steam_browser_protocol"] in [0, 1]:
							sc4mp_config["SC4"]["use_steam_browser_protocol"] = (1 if is_steam_sc4(Path(path)) else 0)
						sc4mp_config.update()
					else:
						self.ui.destroy()
						if sc4mp_exit_after:
							sc4mp_ui.destroy()
						else:
							sc4mp_ui.deiconify()
						return

				# Prompt to apply the 4gb patch if not yet applied
				if is_windows():
					try:
						sc4_exe_path = get_sc4_path()
						if not os.path.exists(sc4_exe_path.parent / (sc4_exe_path.name + ".Backup")):
							choice = messagebox.askyesnocancel(SC4MP_TITLE, "It appears the 4GB patch has not been applied to SimCity 4.\n\nLoading certain plugins may cause SimCity 4 to crash if the patch has not been applied.\n\nWould you like to apply the patch now?", icon="warning")
							if choice is None:
								self.ui.destroy()
								if sc4mp_exit_after:
									sc4mp_ui.destroy()
								else:
									sc4mp_ui.deiconify()
								return
							elif choice is True:
								exit_code = ctypes.windll.shell32.ShellExecuteW(None, "runas", f"{get_sc4mp_path('4gb-patch.exe').absolute()}", f"\"{sc4_exe_path}\"", None, 1)
								if exit_code not in [0, 42]:
									raise ClientException(f"Patcher exited with code {exit_code}.")
					except Exception as e:
						show_error(f"An error occurred while applying the 4GB patch.\n\n{e}")

			host = self.server.host
			port = self.server.port

			try:

				loading_start = time.time()

				self.report("", f'Connecting to server at {host}:{port}...')
				self.fetch_server()

				self.report("", 'Authenticating...')
				self.authenticate()

				self.report("", "Synchronizing plugins...")
				self.load("plugins")

				self.report("", "Synchronizing regions...")
				self.load("regions")

				self.report("", "Preparing plugins...")
				self.prep_plugins()

				self.report("", "Preparing regions...")
				self.prep_regions()

				if sc4mp_config["GENERAL"]["sync_simcity_4_cfg"]:
					self.report("", "Preparing config...")
					self.prep_config()

				self.report("", "Launching SC4...")
				self.loaded = True

				loading_end = time.time()

				print(f"- {round(loading_end - loading_start)} seconds")

				global sc4mp_current_server
				sc4mp_current_server = self.server

			except tk.TclError as e:

				pass

			except Exception as e:

				# pylint: disable-next=no-member
				if (self.ui is not None) and (self.ui.winfo_exists() == 1) and not (type(e) is ClientException and e.message == "Connection cancelled."):
					show_error(f"An error occurred while connecting to the server.\n\n{e}")
				else:
					show_error(e, no_ui=True)

			if sc4mp_current_server:

				sc4mp_config["GENERAL"]["default_host"] = self.server.host
				sc4mp_config["GENERAL"]["default_port"] = self.server.port
				sc4mp_config.update()

				self.server.categories.append("History")

				# Remember when the player joined, so the server browser fetches this server first
				if self.server.server_id in sc4mp_servers_database:
					sc4mp_servers_database[self.server.server_id]["last_connected"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

				game_monitor = GameMonitor(self.server)
				game_monitor.start()

				if self.ui:

					if self.ui.background and self.ui.background.winfo_exists():
						self.ui.background.lift()
					self.ui.lift()

					try:
						if is_windows():
							while self.ui.winfo_exists() and not sc4mp_ui.winfo_viewable() and not window_open("simcity 4.exe"):
								time.sleep(SC4MP_DELAY)
					except Exception as e:
						show_error(e, no_ui=True)

					if sc4mp_config["SC4"]["fullscreen"] and not sc4mp_ui.winfo_viewable():
						time.sleep(10)

					self.ui.destroy()

					if sc4mp_ui.winfo_viewable():
						if messagebox.askokcancel(title=SC4MP_TITLE, icon="error", message="SimCity 4 may not have launched correctly due to invalid settings.\n\nAdjust your settings in the SC4 settings menu before connecting to the server again.\n\nTIP: You can click the \"Preview\" button in the SC4 settings menu to test your settings without connecting to a server."):
							SC4SettingsUI()

				if game_monitor.ui and game_monitor.ui.winfo_exists() and game_monitor.ui.winfo_viewable():
					game_monitor.ui.grab_set()

				return

			if sc4mp_ui:
				if sc4mp_exit_after:
					sc4mp_ui.destroy()
				else:
					sc4mp_ui.deiconify()
			if self.ui:
				self.ui.destroy()

		except Exception as e:

			show_error(f"An unexpected error occurred in the server loader thread.\n\n{e}")


	def check_cancelled(self):
		"""Stops loading if the player closed the loading window."""

		if self.cancelled:
			raise ClientException("Connection cancelled.")


	def report(self, prefix, text):

		self.check_cancelled()

		if self.ui != None:
			self.ui.label['text'] = text
			self.ui.progress_bar.start(2)
			self.ui.progress_bar['mode'] = "indeterminate"
			self.ui.progress_bar['maximum'] = 100
			self.ui.progress_label["text"] = ""
			self.ui.duration_label["text"] = ""
		print(prefix + text)
		#time.sleep(1) # for testing


	def report_progress(self, text, value, maximum):

		self.check_cancelled()

		if self.ui != None:
			self.ui.label['text'] = text
			self.ui.progress_bar.stop()
			self.ui.progress_bar['mode'] = "determinate"
			self.ui.progress_bar['value'] = value
			self.ui.progress_bar['maximum'] = maximum
		print(text)


	def fetch_server(self):

		if self.server.fetched == False:
			self.server.fetch()
			if self.server.fetched == False:
				raise ClientException("Unable to find server. Check the IP address and port, then try again.")
		if not sc4mp_config["DEBUG"]["ignore_incompatable_versions"]:
			if unformat_version(self.server.server_version)[:2] < unformat_version(SC4MP_VERSION)[:2]:
				if sc4mp_beta is False:
					raise ClientException(f"The server requires an outdated version (v{self.server.server_version[:3]}) of the SC4MP Launcher. Please contact the server administrators.")
			if unformat_version(self.server.server_version)[:2] > unformat_version(SC4MP_VERSION)[:2]:
				raise ClientException(f"The server requires a newer version (v{self.server.server_version[:3]}) of the SC4MP Launcher. Please update the launcher to connect to this server.")
		if self.ui != None:
			self.ui.title(self.server.server_name)


	def authenticate(self):

		while True:
			try:
				tries = 0
				while not self.check_password():
					if sc4mp_ui:
						if tries >= 5:
							raise ClientException("Too many password attempts.")
						if tries > 0:
							print("[WARNING] Incorrect password.")
						PasswordDialogUI(self, tries)
						tries += 1
					else:
						raise ClientException("Incorrect password.")
				if self.server.password != "":
					self.server.authenticate()
				break
			except RefusedException as e:
				raise ClientException(str(e)) from e	# eg. banned, or too many accounts on one IP address
			except (NetworkException, socket.error, socket.timeout) as e:
				self.connection_failed_retrying(e)


	def check_password(self):

		if self.server.password_enabled:
			if self.server.password is None:
				if sc4mp_config["GENERAL"]["save_server_passwords"]:
					try:
						self.server.password = sc4mp_servers_database[self.server.server_id]["password"]
					except Exception:
						return False
			if self.server.password == "":
				return True
			if self.ui is not None:
				self.ui.label['text'] = "Authenticating..."
			with self.server.socket() as s:
				if s.check_password(password=self.server.password):
					if sc4mp_config["GENERAL"]["save_server_passwords"]:
						try:
							sc4mp_servers_database[self.server.server_id]["password"] = self.server.password
						except Exception as e:
							show_error(e, no_ui=True)
					return True
				else:
					return False
		else:
			return True


	def load(self, target: str) -> None:


		# Select the destination directory according to the parameter
		destination = None
		if target == "plugins":
			destination = Path(SC4MP_LAUNCHPATH) / "Plugins" / "server"
		elif target == "regions":
			destination = Path(SC4MP_LAUNCHPATH) / "Regions"

		# Create destination if necessary
		if not destination.exists():
			destination.mkdir(parents=True, exist_ok=True)

		# Load or clear custom plugins (the code is organized like hell here, but it works)
		if target == "plugins":

			# For keeping track of DLL plugins
			self.dll_plugin_paths = []

			# Set source and destination for custom plugins
			client_plugins_source = Path(sc4mp_config["GENERAL"]["custom_plugins_path"])
			client_plugins_destination = Path(SC4MP_LAUNCHPATH) / "Plugins" / "client"

			# Synchronize custom plugins if the server permits custom plugins and the user wants to load them
			if self.server.user_plugins_enabled and sc4mp_config["GENERAL"]["custom_plugins"]:

				# Report for the loading sequence
				self.report("", "Synchronizing custom plugins...")
				#self.ui.duration_label["text"] = "(verifying)" # doesn't work :(

				# Get the paths to all files in the destination directory
				destination_relpaths = get_fullpaths_recursively(client_plugins_destination)

				# Delete all files in the destination directory that are not present in the source directory
				for relpath in destination_relpaths:
					if not Path(client_plugins_source, relpath).exists():
						filename = Path(client_plugins_destination) / relpath
						print(f'- removing "{filename}"')
						filename.unlink()

				# Get the paths to all files in the source directory
				source_relpaths = get_relpaths_recursively(client_plugins_source)

				# Get the size of the source directory
				source_size = directory_size(client_plugins_source)

				# These variables will be used to calculate the percentage for the progress bar
				destination_size = 0
				percent = -1

				# True if symlinks are allowed
				linking = False

				# Loop through the file paths in the source directory, and copy them to the destination if necessary
				for relpath in source_relpaths:

					# Progress bar stuff
					old_percent = percent
					percent = math.floor(100 * (destination_size / source_size))
					if percent > old_percent:
						self.report_progress(f'Synchronizing custom plugins... ({percent}%)', percent, 100)
					try:
						self.ui.progress_label["text"] = relpath.name
						if linking:
							self.ui.duration_label["text"] = f"Link {SC4MP_ARROW} SC4" #"(linking)"
						else:
							self.ui.duration_label["text"] = f"Disk {SC4MP_ARROW} SC4" #"(copying)"
					except Exception:
						pass

					# Set the source and destination paths for the file
					src = client_plugins_source / relpath
					dest = client_plugins_destination / relpath

					# For DLL plugins
					if relpath.suffix == ".dll":
						self.dll_plugin_paths.append((dest, "client"))

					# More progress bar stuff
					destination_size += src.stat().st_size

					# If the destination file exists, check the md5's to see if they match
					if dest.exists():

						# If the destination file is a link, or the md5's match, continue to the next iteration of the loop
						if os.path.islink(dest) or md5(src) == md5(dest):
							continue

						# If the md5's don't match, delete the destination file
						else:
							print(f'- removing "{dest}"')
							dest.unlink()

					# Make the destination directory if necessary, then try to make a symbolic link (fast), and if the required priveleges are not held, copy the file (slower)
					dest.parent.mkdir(parents=True, exist_ok=True)
					try:
						os.symlink(src, dest)
						print(f'- linked "{src}"')
						linking = True
					except OSError:
						print(f'- copying "{src}"')
						shutil.copy(src, dest)
						linking = False

			# Clear custom plugins
			else:
				try:
					self.report("", "Clearing custom plugins...")
					purge_directory(client_plugins_destination)
				except Exception as e:
					show_error(f"Unable to delete \"{e}\"!", no_ui=True)


		# For keeping track of number of times the download is attempter
		tries = 0

		# Loop broken when the loading is successful, an unexpected error occurs, or the amount of tries is exceeded
		while True:

			try:

				# Purge the destination directory
				self.report("", f"Synchronizing {target}...") #"", "Purging " + type + " directory...")
				try:
					purge_directory(destination)
				except ClientException as e:
					if process_exists("simcity 4.exe"):
						raise ClientException("SimCity 4 is already running!") from e
					raise

				# Report
				self.report("", f"Synchronizing {target}...")

				# Request the type of data
				with self.server.socket() as s:
					file_table = s.file_table(target)

				# For the local copy of the regions (see `update_offline_regions`)
				if target == "regions":
					self.regions_file_table = file_table

				# Get total download size
				size = sum([entry[1] for entry in file_table])

				# Total size downloaded
				size_downloaded = 0

				# Download percent
				percent = 0

				# Set loading bar at 0%
				self.report_progress(f"Synchronizing {target}... (0%)", 0, 100)

				# Prune file table as necessary
				ft = []
				for entry in file_table:

					self.check_cancelled()

					# Get necessary values from entry
					checksum = sanitize_directory_name(entry[0])
					filesize = entry[1]
					relpath = Path(entry[2])

					# Handle risky file types
					if not sc4mp_config["GENERAL"]["ignore_risky_file_warnings"]:
						if sc4mp_ui:
							if (relpath.suffix.lower() in SC4MP_RISKY_FILE_EXTENSIONS) and (sc4mp_servers_database[self.server.server_id].get("allowed_files", {}).get(checksum, "") != relpath.name.lower()):
								choice = messagebox.askyesnocancel(title=SC4MP_TITLE, message=f"You are about to download \"{relpath.name}\". This file could potentially harm your computer.\n\nWould you like to download it anyway?", icon="warning")
								if choice is True:
									sc4mp_servers_database[self.server.server_id].setdefault("allowed_files", {})
									sc4mp_servers_database[self.server.server_id]["allowed_files"][checksum] = relpath.name.lower()
								elif choice is False:
									size_downloaded += filesize
									continue
								else:
									raise ClientException("Connection cancelled.")
						elif relpath.suffix.lower() in SC4MP_RISKY_FILE_EXTENSIONS:
							print(f"[WARNING] Downloading risky file: \"{relpath.name}\"")

					# For DLL plugins
					if relpath.suffix == ".dll":
						self.dll_plugin_paths.append((Path(destination) / relpath, "server"))

					# Get path of cached file
					t = Path(SC4MP_LAUNCHPATH) / "_Cache" / checksum

					# Use the cached file if it exists and has the same size, otherwise append the entry to the new file table
					if t.exists() and t.stat().st_size == filesize:

						# Report
						print(f'- using cached "{checksum}"')

						# Set the destination
						d = sanitize_relpath(Path(destination), relpath)

						# Display current file in UI
						try:
							self.ui.progress_label["text"] = d.name #.relative_to(destination)
							self.ui.duration_label["text"] = f"Cache {SC4MP_ARROW} SC4" #"(cached)"
						except Exception:
							pass

						# Create the destination directory if necessary
						d.parent.mkdir(parents=True, exist_ok=True)

						# Delete the destination file if it exists
						d.unlink(missing_ok=True)

						# Copy the cached file to the destination
						shutil.copy(t, d)

						# Update progress bar
						size_downloaded += filesize
						old_percent = percent
						percent = math.floor(100 * (size_downloaded / (size + 1)))
						if percent > old_percent:
							self.report_progress(f"Synchronizing {target}... ({percent}%)", percent, 100)

					else:

						# Append to new file table
						ft.append(entry)

				file_table = ft

				if sc4mp_ui:
					self.ui.duration_label["text"] = f"Server {SC4MP_ARROW} SC4" #"(downloading)"

				download_start_time = time.time() + 2

				total_size_to_download = sum([entry[1] for entry in file_table])
				total_size_already_downloaded = 0.0

				old_eta = None
				old_eta_display_time = download_start_time + 2

				# Measure the cache once, rather than before every file, since it can hold thousands of files
				cache_directory = Path(SC4MP_LAUNCHPATH) / "_Cache"
				cache_size = directory_size(cache_directory)

				# Receive files
				with self.server.socket() as s:

					for entry in s.file_table_data(target, file_table):

						self.check_cancelled()

						# Get necessary values from entry
						checksum = sanitize_directory_name(entry[0])
						filesize = entry[1]
						relpath = Path(entry[2])
						chunks = entry[3]

						# Report
						print(f'- caching "{checksum}"...')

						# Set the destination
						d = sanitize_relpath(Path(destination), relpath)

						# Display current file in UI
						try:
							self.ui.progress_label["text"] = d.name #.relative_to(destination)
						except Exception:
							pass

						# Set path of cached file
						t = Path(SC4MP_LAUNCHPATH) / "_Cache" / checksum

						# Create the destination directory if necessary
						d.parent.mkdir(parents=True, exist_ok=True)

						# Delete the destination file if it exists
						d.unlink(missing_ok=True)

						# Delete the cache file if it exists
						if t.exists():
							cache_size -= t.stat().st_size
						t.unlink(missing_ok=True)

						# Delete cache files if cache too large to accomadate the new cache file
						while any(cache_directory.iterdir()) and cache_size > (1000000 * int(sc4mp_config["STORAGE"]["cache_size"])) - filesize:
							random_cache = random.choice(list(cache_directory.iterdir()))
							cache_size -= random_cache.stat().st_size
							random_cache.unlink()
						cache_size += filesize

						# Receive the file. Write to both the destination and cache
						filesize_read = 0
						with d.open("wb") as dest, t.with_name(t.name + ".tmp").open("wb") as cache:
							for chunk in chunks:
								self.check_cancelled()
								for file in [dest, cache]:
									file.write(chunk)
								filesize_read += len(chunk)
								total_size_already_downloaded += len(chunk)
								size_downloaded += len(chunk)
								old_percent = percent
								percent = math.floor(100 * (size_downloaded / (size + 1)))
								if percent > old_percent:
									self.report_progress(f"Synchronizing {target}... ({percent}%)", percent, 100)
								if sc4mp_ui is not None:
									try:
										now = time.time()
										eta = int((total_size_to_download - total_size_already_downloaded) / (total_size_already_downloaded / float(now - download_start_time)))
										if (eta < 86400) and (old_eta is None or (old_eta > eta or int(now - old_eta_display_time) > 5)) and float(now - old_eta_display_time) >= .8:
											old_eta = eta
											old_eta_display_time = now
											hours = math.floor(eta / 3600)
											eta -= hours * 3600
											minutes = math.floor(eta / 60)
											eta -= minutes * 60
											seconds = eta
											if hours > 0:
												self.ui.duration_label["text"] = f"{hours}:{minutes:0>{2}}:{seconds:0>{2}}"
											else:
												self.ui.duration_label["text"] = f"{minutes}:{seconds:0>{2}}"
									except ZeroDivisionError as e:
										show_error(e, no_ui=True) # Lazy solution
						t.with_name(t.name + ".tmp").replace(t)	# only cache the file once its checksum has been verified

				self.report_progress(f"Synchronizing {target}... (100%)", 100, 100)

				break

			except RefusedException as e:

				raise ClientException(str(e)) from e	# eg. the password is needed on a private server

			except (NetworkException, socket.error, socket.timeout) as e:

				#tries += 1

				#if tries < 5:

				self.connection_failed_retrying(e)

				#else:

					#raise ClientException("Maximum connection attemps exceeded. Check your internet connection and firewall settings, then try again.\n\n" + str(e))


	def prep_plugins(self):

		# Get checksums of plugins installed to the top-level of the program files plugins folder (to avoid dobule-loading DLLs)
		toplevel_plugins_checksums = []
		try:
			installation_plugins_path = get_sc4_path().parent.parent / "Plugins"
			for file_name in os.listdir(installation_plugins_path):
				file_path = installation_plugins_path / file_name
				if file_path.is_file():
					toplevel_plugins_checksums.append(md5(file_path))
		except Exception as e:
			show_error(e, no_ui=True)

		# Set source and destination for default plugins
		default_plugins_source = Path("resources")
		default_plugins_destination = Path(SC4MP_LAUNCHPATH) / "Plugins" #/ "default"

		# Clear default plugins directory
		try:
			purge_directory(default_plugins_destination, recursive=False)
		except Exception as e:
			if process_exists("simcity 4.exe"):
				raise ClientException("SimCity 4 is already running!") from e
			raise

		resw = sc4mp_config['SC4']['resw']
		resh = sc4mp_config['SC4']['resh']
		if 0 in (resw, resh) and sc4mp_ui:
			resw = sc4mp_ui.winfo_screenwidth()
			resh = sc4mp_ui.winfo_screenheight()

		# Load default plugins
		for default_plugin_file_name in [
			"sc4-fix.dll",
			"sc4-fix-license.txt",
			"sc4mp.dll",
			"sc4mp-dll-ui.dat",
			"sc4mp-third-party-notices.txt",
			"sc4-thumbnail-fix.dll",
			"sc4-thumbnail-fix-license.txt",
			"sc4-thumbnail-fix-third-party-notices.txt",
			f"sc4mp-intro-{resw}-{resh}.dat",
			"sc4mp-local.dat",
			"sc4mp-ui.dat",
		]:
			# The SC4MP DLL isn't used with the legacy game monitor
			if default_plugin_file_name in ("sc4mp.dll", "sc4mp-dll-ui.dat", "sc4mp-third-party-notices.txt") and uses_legacy_game_monitor():
				continue
			try:
				default_plugin_file_path = default_plugins_source / default_plugin_file_name
				default_plugin_checksum = md5(default_plugin_file_path)
				if not default_plugin_checksum in toplevel_plugins_checksums:
					shutil.copy(default_plugin_file_path, default_plugins_destination / f"default-{default_plugin_file_name}")
					toplevel_plugins_checksums.append(default_plugin_checksum)
			except Exception as e:
				show_error(f"Failed to load default plugin \"{default_plugin_file_name}\".\n\n{e}", no_ui=True)

		# Copy DLLs from subfolders (DLL plugins do not load in subfolders)
		for path, basename in self.dll_plugin_paths:
			checksum = md5(path)
			if not checksum in toplevel_plugins_checksums:
				shutil.copy(path, default_plugins_destination / f"{basename}-{checksum}.dll")
				toplevel_plugins_checksums.append(checksum)

		# Write server URL local plugin file
		# with open(get_sc4mp_path("sc4mp-local-server-url.dat"), "rb") as rfile:
		# 	data = rfile.read().replace(b"{\x00{\x00U\x00R\x00L\x00}\x00}", bytes(self.server.server_url, encoding="utf-8"))
		# 	with open(default_plugins_destination / "server-url.dat", "wb") as wfile:
		# 		wfile.write(data)


	def prep_regions(self):

		# Path to regions directory
		regions_directory = Path(SC4MP_LAUNCHPATH) / "Regions"

		# Update the local copy of the regions first, so it gets the region configs as the server has them, before the "[SC4MP]" prefix is added below
		update_offline_regions(self.server, self.regions_file_table, complete=True)

		# Loop through the server regions, add them to the server regions instance variable and add prefixes to the region names in the region config files
		for child in regions_directory.iterdir():
			if child.is_dir():
				self.server.regions.append(child)
				config_path = child / "region.ini"
				prep_region_config(config_path)

		# Create `Downloads` directory in the `Regions` folder
		downloads_path = regions_directory / "Downloads"
		downloads_path.mkdir(exist_ok=True, parents=True)

		# Copy the latest failed save push into the `Downloads` directory
		try:

			# Pick the salvage subdirectory corresponding to the current server
			salvage_directory = Path(SC4MP_LAUNCHPATH) / "_Salvage" / self.server.server_id

			# Pick the directory corresponding to the latest failed save push
			save_directory = os.path.join(salvage_directory, os.listdir(salvage_directory)[-1])

			# Pick the directory corresponding to the first region in the failed save push (there should only be one anyway)
			region_directory = os.path.join(save_directory, os.listdir(save_directory)[0])

			# Copy each file from the region directory to the `Downloads` directory
			for filename in os.listdir(region_directory):
				shutil.copy(os.path.join(region_directory, filename), os.path.join(downloads_path, filename))

		except Exception as e:

			pass #show_error(e, no_ui=True)

		# Create the auxiliary regions for launcher functions (eg. refreshing)
		AUXILIARY_REGIONS = ["Refresh"] #["Backups", "Export", "Refresh"]
		for auxiliary_region in AUXILIARY_REGIONS:

			# Create the auxiliary region directory
			auxiliary_region_path = regions_directory / f"_{auxiliary_region}" #TODO possible directory name conflicts?
			auxiliary_region_path.mkdir(parents=True)

			# Copy the blank `config.bmp` file to the auxiliary region directory
			shutil.copy(get_sc4mp_path("config.bmp"), auxiliary_region_path / "config.bmp")

			# Create a `region.ini` file for the auxiliary region
			with open(get_sc4mp_path("region.ini"), "r") as template_config_file:

				# Read the contents of the template `region.ini`
				config_file_contents: str = template_config_file.read()

				# Replace the region name
				config_file_contents = config_file_contents.replace("New Region", f"{auxiliary_region}...")

				# Write the file
				with open(auxiliary_region_path / "region.ini", "w") as config_file:
					config_file.write(config_file_contents)


	def prep_config(self):

		try:

			# Get the path to the SimCity 4 config last used on this server
			server_config_path = SC4MP_LAUNCHPATH / "_Configs" / f"{self.server.server_id}.cfg"

			# Get the path to the multiplayer config
			mp_config_path = SC4MP_LAUNCHPATH / "SimCity 4.cfg"

			# If the server's config exists
			if server_config_path.exists():

				# Delete the old multiplayer config if it exists
				if mp_config_path.exists():
					os.unlink(mp_config_path)

				# Copy the last used config to be the multiplayer config
				shutil.copy(server_config_path, mp_config_path)

				# Copy the multiplayer config to singleplayer
				sync_simcity_4_cfg()

			else:

				# Copy the singleplayer config to multiplayer if it does not exist
				if not mp_config_path.exists():
					sync_simcity_4_cfg(to_mp=True)

		except Exception as e:

			show_error(f"An error occurred while preparing the config.\n\n{e}", no_ui=True)


	def connection_failed_retrying(self, e, duration=5):

		show_error(e, no_ui=True)

		for count in range(duration):
			self.report("[WARNING] ", f"Connection failed. Retrying in {duration - count}...")
			time.sleep(1)


class DealChanges(NamedTuple):
	"""
	The deals a neighbour made with the open city or cancelled (see `GameMonitor.get_deal_changes`).
	"""

	added: list[int]	# the types of the new deals, from the open city's side
	removed: list[int]	# the types of the cancelled deals, from the open city's side
	city_coords: tuple	# the open city's top left tile
	city_size: int	# the open city's size in tiles (1, 2 or 4 across)
	neighbor_size: int	# the neighbour's size in tiles


class GameMonitor(th.Thread):


	PING_INTERVAL = 15			# seconds between pings
	CONNECTED_PING_INTERVAL = 60	# seconds between pings while the event listener is connected (so the server is reachable)
	DOWNLOAD_RETRY_DELAY = 10	# seconds to wait before trying again when downloading cities saved by other mayors fails
	SAVE_TIMEOUT = 60			# seconds to wait for SC4 to finish writing a save before pushing what it wrote
	NEIGHBOR_REWRITE_TIME = 60	# seconds after a push in which SC4 may still be rewriting the neighbours of the city that was saved
	DATE_SUBFILE = "2990c1e5"	# the savegame subfile with the simulation date, which only changes in the city the player saved
	DATE_SUBFILE_DAY_FROM_END = 4	# where the day number is in it, counted from its end (it's the last 4 bytes)
	SAVED_CITY_WAIT = 3			# seconds without SC4 writing a savegame after which it's taken to be done saving, when it has only written neighbours


	def __init__(self, server):

		super().__init__()

		self.server: Server = server

		# Guests join with an empty password (`server.guest` is only set by the password dialog)
		self.guest = bool(self.server.guest) or self.server.password == ""

		# Guests get a user ID for the session on servers that let them chat, so the server can tell them apart and their own messages show as theirs
		self.guest_chat = self.guest and self.server.chat_enabled and self.server.guest_chat
		if self.guest_chat and self.server.user_id is None:
			self.server.user_id = random_string(32)

		# Cached md5's of savegames, by path, with the size and modification time they were computed for
		self.city_hashcode_cache = {}

		# The md5's of the savegames in the server's regions, by path
		self.cities: dict[Path, str] = self.get_cities()

		# Savegames the player changed that couldn't be pushed (eg. the server was unreachable), so they aren't overwritten by downloads
		self.unpushed_cities: set[Path] = set()

		# The simulation dates of savegames when they last changed, by path, and the cities last pushed and when, to tell saved cities from neighbours SC4 rewrote
		self.city_dates: dict[Path, bytes] = {}
		self.pushed_dates: dict[Path, bytes] = {}	# the simulation dates of the player's saves the server took, by path, so a download never goes back in game time
		self.last_pushed_cities: list[Path] = []
		self.last_push_time = None
		self.pushed_saved_path = None	# the savegame the SC4MP DLL last said the game saved, once it's been pushed

		# Which copy of each city the game has, so the server knows what a push started from.
		#
		# Neighbours change each other's cities on the server (eg. a deal one makes is written into the other's savegame).
		# Each push says which copy of the city the game had, by its md5. If that's the server's copy, the game has
		# everything the server has, so whatever is missing from the push (eg. a deal) was removed by the mayor on purpose.
		# If it's an older copy, the server keeps what the neighbours changed since, so nothing they did is lost.
		#
		#  -> loaded: the md5 of the copy the game has of each city, by `get_city_key`. It's the savegame the game loaded,
		#   or the one the player last pushed, or the server's copy once the game confirmed it has it (see below).
		#  -> synced: the md5 of the server's copy of the open city, after a neighbour changed it,
		#   until the SC4MP DLL confirms the game has those changes too. Then it becomes the loaded one.
		#  -> save base: the loaded ones when the game started saving, which the push of that save starts from,
		#   since a confirmation can come while the push is under way.
		self.loaded_hashcodes = {}
		self.open_city_key = None	# the key (see `get_city_key`) of the city open in game
		self.synced_hashcodes = {}
		self.save_base_hashcodes = None
		self.sent_synced_hashcode = None	# the last synced one the SC4MP DLL was asked to confirm, so it's only asked once
		self.hashcodes_lock = th.Lock()	# the bridge thread changes these while a push may be finishing on this one
		self.unsynced_regions = set()	# regions (in lower case) where a download failed since the game loaded the open city (see `is_open_region_downloaded`)

		# Cities saved by other mayors that still need to be downloaded (`save` events), and whether to compare all savegames with the server's
		self.pending_downloads: list[dict] = []
		self.resync = False
		self.download_retry_time = None
		self.deferred_downloads: list[dict] = []	# downloads of the open city, held back until the game closes it (see `download_cities`)
		self.save_start_time = None	# when the game last started saving

		# The savegame of the city the game just loaded, until the player has been told what its neighbours did since it was saved
		self.loaded_city_path = None

		# Deals added to the open city live, by its region (in lower case), its tile and the neighbour's tile, as types from its side
		self.live_deals: dict[tuple, set[int]] = {}

		# The region view of each of the player's own cities as they last pushed or loaded it, by region (in lower case) and tile.
		# The server writes what neighbours change into the player's cities, and auto-refresh downloads them,
		# so the savegame on disk may already have deals the player hasn't been told about.
		# Comparing with these tells which deals are news. Their deals are kept between launches (see `load_own_city_deals`).
		self.own_city_views: dict[tuple, dict] = self.load_own_city_deals()

		# Ping
		self.ping = None
		self.last_ping_time = None
		self.disconnected = False	# whether the game was told the server is unreachable

		# Used to detect when the player opens the refresh region (`cfg_hashcode` is the md5 of `SimCity 4.cfg`)
		self.cfg_hashcode = None
		self.refresh_region_open = False

		# For backwards compatability
		self.PREFIX = ""

		# For status window and overlay window
		self.ui = None
		self.overlay_ui = None
		self.overlay_state = None

		# If UI enabled (not commandline mode)
		if sc4mp_ui is not None:

			# If launcher map enabled, use the map UI for the status window
			if SC4MP_LAUNCHERMAP_ENABLED:
				self.ui = GameMonitorMapUI()

			# Otherwise, use the legacy status window
			else:
				self.ui = GameMonitorUI(self)

			# The SC4MP DLL shows the chat and the save status in game, unless the player chose the legacy game monitor (and overlay) instead
			if not uses_legacy_game_monitor():
				self.ui.withdraw()

			# Create game overlay window if the game overlay is enabled (`1` is fullscreen-mode only; `2` is always enabled)
			elif (sc4mp_config["GENERAL"]["use_game_overlay"] == 1 and sc4mp_config["SC4"]["fullscreen"]) or sc4mp_config["GENERAL"]["use_game_overlay"] == 2:
				self.overlay_ui = GameOverlayUI(self.ui, guest=self.guest)
				if sc4mp_game_monitor_x > 0:
					self.ui.withdraw()
			else:
				self.ui.deiconify()

			# Set window title to server name
			self.ui.title(server.server_name)

		# Listen for the SC4MP DLL before the game starts, so the game can be told where to connect (not with the legacy game monitor)
		self.bridge = GameBridge(self)
		bridge_port = None
		if not uses_legacy_game_monitor():
			self.bridge.start()
			bridge_port = self.bridge.port

		# Start the game launcher thread (starts the game)
		self.game_launcher = GameLauncher(bridge_port)
		self.game_launcher.start()

		# Chat messages already shown (recent messages are sent again when the event listener reconnects)
		self.chat_messages = set()
		self.chat_welcomed = False	# whether "You joined" and the message of the day were shown
		self.chat_motd_last = False	# whether the last line in chat is the message of the day

		# Start the event listener (listens for events on the server, eg. saves and chat messages)
		self.event_listener = EventListener(self.server)
		if not self.guest or self.guest_chat:
			self.event_listener.start()

		# Thread shutsdown when this is set to `True`
		self.end = False


	def run(self):

		# Catch all errors and show an error message
		try:

			# Thead name for logging
			set_thread_name("GmThread", enumerate=False)

			# Set initial status in UI
			self.welcome()

			# Loop until the game closes (runs an extra time after it closes, so the last saves are pushed)
			game_closed = False
			while True:

				# Catch all errors and show an error message in the console
				try:

					self.update_ping()

					# Push the player's saves before downloading other mayors' cities, so the player's changes are never overwritten before being pushed
					if not self.guest:
						self.push_cities()

					# Before downloading, since a deal downloaded in the same pass is told about as it's downloaded, and would be told about again as one the loaded city's neighbour has
					self.show_loaded_neighbor_changes()

					self.download_cities()

					self.update_chat()

					# Break the loop the iteration after the game closes
					if game_closed:
						break
					game_closed = not self.game_launcher.game_running

					# Wait, but check the savegames right away if the game says it saved
					if self.bridge.saved.wait(1):
						self.bridge.saved.clear()

					self.check_refresh()

				except Exception as e:
					if self.end:
						break
					else:
						show_error("An unexpected error occurred in the game monitor loop.", no_ui=True)
						time.sleep(5)

			self.save_simcity_4_cfg()
			self.close()

		except Exception as e:

			show_error(f"An unexpected error occurred in the game monitor thread.\n\n{e}")

		finally:

			self.event_listener.stop()
			self.bridge.stop()


	def welcome(self):

		if self.guest:
			self.report_quietly("Welcome, you've joined as a guest.")
		else:
			self.report_quietly("Welcome, start a city and save to claim a tile.")
		self.set_connected_state()

		# Show server description in UI (only for the legacy status window)
		if sc4mp_ui and not SC4MP_LAUNCHERMAP_ENABLED:
			self.ui.ping_frame.left["text"] = f"{self.server.host}:{self.server.port}"
			self.ui.description_label["text"] = self.server.server_description
			self.ui.url_label["text"] = self.server.server_url


	def update_ping(self):
		"""Pings the server every `PING_INTERVAL` seconds (every loop while disconnected, and every `CONNECTED_PING_INTERVAL` seconds while the event listener is connected, since each ping counts toward the server's request limit) and shows the ping in the UI."""

		interval = self.PING_INTERVAL
		if self.event_listener.connected():
			interval = self.CONNECTED_PING_INTERVAL

		if self.last_ping_time is not None and time.time() - self.last_ping_time < interval:
			return

		self.ping = self.server.ping()

		# If the server is unresponsive, print a warning in the console and update the ui accordingly
		if self.ping is None:
			print("[WARNING] Disconnected.")
			if self.ui != None:
				self.ui.ping_frame.right['text'] = "Disconnected"
				self.ui.ping_frame.right['fg'] = "red"
			if not self.disconnected:
				self.disconnected = True
				self.bridge.status("disconnected")

		# If the server is responsive, display the ping in the ui
		else:
			if self.ui != None:
				self.ui.ping_frame.right['text'] = f"{self.ping}ms"
				self.ui.ping_frame.right['fg'] = "gray"
			self.last_ping_time = time.time()
			if self.disconnected:
				self.disconnected = False
				self.set_connected_state()


	def push_cities(self):
		"""Pushes new and modified savegames to the server."""

		previous_cities = dict(self.cities)
		check_time = time.time()

		# The save status before "Saving...", to show again if SC4 only rewrote neighbours
		previous_status = self.get_status()

		save_city_paths = self.get_modified_cities()

		if not save_city_paths:
			return

		# SC4 also rewrites the neighbouring cities, so only push the ones whose simulation date changed
		save_city_paths = self.get_saved_cities(previous_cities, check_time, save_city_paths)

		if not save_city_paths:
			self.bridge.progress("")	# nothing to push after all, so the "Saving..." line in the game's chat goes again
			self.set_status(previous_status)
			return

		# Push them. If errors occur, log them in the console and display a warning
		self.unpushed_cities.update(save_city_paths)
		tries = 0
		while True:
			try:
				self.report("", "Saving...")
				self.bridge.progress("Saving...")	# the last line of the game's chat while the push lasts, followed by the result
				self.set_overlay_state('saving')
				self.save(save_city_paths)
				self.unpushed_cities.difference_update(save_city_paths)	# pushed (or rejected by the server, in which case they're salvaged)
				break
			except (NetworkException, socket.timeout, socket.error) as e: # Is `ConnectionResetError` a `socket.error`?
				show_error(e, no_ui=True)
			except Exception as e:
				show_error(e, no_ui=True)
				self.report("[WARNING] ", "Save push failed! Unexpected client-side error.", color="red")
				self.set_overlay_state("not-saved")
				break
			tries += 1
			for count in range(5):
				self.report("[WARNING] ", f"Connection failed. Retrying {5 - count}...")
				self.bridge.progress(f"Connection failed. Retrying {5 - count}...")
				time.sleep(1)
			if tries >= 3:
				self.report("[WARNING] ", "Save push failed! Server unreachable.", color="red")
				self.set_overlay_state("not-saved")
				break
		self.bridge.progress("")	# however the push ended, so the line doesn't stay

		time.sleep(5)


	def get_saved_cities(self, previous_cities: dict[Path, str], check_time: float, save_city_paths: list[Path]) -> list[Path]:
		"""Returns the modified savegames the player saved: new ones, and the ones whose simulation date changed. The neighbours SC4 rewrites keep their date, and pushing one would claim it. When it can't tell, `save_city_paths` (the savegames picked by `get_modified_cities`) are returned as before."""

		read_dates = {}	# the date of each version of a savegame, by path and md5, so each is only read once
		previous_dates = {}
		wait_start = time.time()
		last_change_time = wait_start
		cities = self.cities

		while True:

			modified_paths = [path for path, hashcode in self.cities.items() if previous_cities.get(path) != hashcode]

			# The SC4MP DLL says which savegame the game saved, so only that one is pushed, never the neighbours it rewrote
			saved_path = self.bridge.saved_path
			if self.bridge.connected() and not self.bridge.saving and saved_path:
				saved_parts = [part for part in saved_path.replace("/", "\\").lower().split("\\") if part]
				matches = [path for path in modified_paths if [path.parent.name.lower(), path.name.lower()] == saved_parts[-2:]]
				if matches:
					for path in matches:
						date = self.get_date(path)
						if date is not None:
							self.city_dates[path] = date
					self.pushed_saved_path = saved_path
					self.last_pushed_cities = matches
					self.last_push_time = time.time()
					return matches
				if saved_path == self.pushed_saved_path:
					print(f"Not pushing {', '.join(path.name for path in modified_paths)}, rewritten by SC4 as neighbours of the city saved last.")
					return []

			saved_paths = []
			unchanged_paths = []
			unknown_paths = []
			dates = {}
			for path in modified_paths:
				key = (path, self.cities[path])
				if key not in read_dates:
					read_dates[key] = self.get_date(path)
				if read_dates[key] is None:
					unknown_paths.append(path)
					continue
				dates[path] = read_dates[key]
				if path not in previous_dates:
					previous_dates[path] = self.get_previous_date(path, previous_cities.get(path))
				if path not in previous_cities:
					saved_paths.append(path)
				elif previous_dates[path] is None:
					unknown_paths.append(path)
				elif previous_dates[path] != dates[path]:
					saved_paths.append(path)
				else:
					unchanged_paths.append(path)

			if saved_paths:
				self.city_dates.update(dates)
				self.last_pushed_cities = saved_paths
				self.last_push_time = time.time()
				return saved_paths

			# SC4 rewrites some neighbours after the saved city, so these are expected for a while after a push
			recently_pushed = self.last_push_time is not None and check_time - self.last_push_time < self.NEIGHBOR_REWRITE_TIME
			if recently_pushed and not unknown_paths and not set(unchanged_paths) & set(self.last_pushed_cities) and all(self.borders(path, self.last_pushed_cities) for path in unchanged_paths):
				self.city_dates.update(dates)
				print(f"Not pushing {', '.join(path.name for path in unchanged_paths)}, rewritten by SC4 as neighbours of the city saved last.")
				return []

			# The SC4MP DLL says when the game is done saving, so then there's nothing more to wait for
			if self.bridge.connected() and not self.bridge.saving:
				break

			# SC4 may write the neighbours before the saved city, so wait while it's still writing savegames
			if unknown_paths or time.time() - last_change_time >= self.SAVED_CITY_WAIT or time.time() - wait_start >= self.SAVE_TIMEOUT:
				break
			time.sleep(1)
			self.cities = self.get_cities()
			if self.cities != cities:
				cities = self.cities
				last_change_time = time.time()

		# The game was saved while paused, or the savegames' previous dates aren't known, so the saved city can't be told apart
		self.city_dates.update(dates)
		print(f"Couldn't tell the saved city from its neighbours by their dates, so pushing {', '.join(path.name for path in save_city_paths)} as before.")
		return save_city_paths


	def borders(self, path: Path, other_paths: list[Path]) -> bool:
		"""Whether the savegame at `path` is next to any of the others (eg. the cities pushed last), since SC4 only rewrites the neighbours of the city it saves. `True` if it can't be told."""

		def get_tiles(path):
			with SC4Savegame(path, error_callback=None) as savegame:
				city = savegame.get_SC4ReadRegionalCity()
				return city["tileXLocation"], city["tileYLocation"], city["citySizeX"], city["citySizeY"]

		try:
			x, y, size_x, size_y = get_tiles(path)
			for other_path in other_paths:
				other_x, other_y, other_size_x, other_size_y = get_tiles(other_path)
				# Touching along an edge or at a corner
				if x <= other_x + other_size_x and other_x <= x + size_x and y <= other_y + other_size_y and other_y <= y + size_y:
					return True
		except Exception as e:
			show_error(e, no_ui=True)
			return True

		return False


	def get_date(self, path: Path) -> Optional[bytes]:
		"""Returns a savegame's simulation date subfile, or `None` if it can't be read."""

		try:
			with SC4Savegame(path, error_callback=None) as savegame:
				# Reading a subfile also reads a few bytes past its end (see `SC4Savegame.decompress`),
				# and those bytes differ from one savegame to the next.
				# So only as many bytes as the subfile's header says it has are kept,
				# or the day number wouldn't be found and the same date could look different.
				size = savegame.get_subfile_header(self.DATE_SUBFILE)[2]
				return savegame.decompress_subfile(self.DATE_SUBFILE).getvalue()[:size]
		except Exception as e:
			show_error(e, no_ui=True)
			return None


	def get_day_from_date(self, date: bytes) -> int:
		"""
		Returns the day number in a savegame's simulation date subfile.
		It counts the days since a fixed day long ago, so a later date always has a bigger number.
		"""

		return struct.unpack_from("<L", date, len(date) - self.DATE_SUBFILE_DAY_FROM_END)[0]


	def get_day(self, path: Path) -> Optional[int]:
		"""
		Returns the day number a savegame's simulation is on (see `get_day_from_date`), or `None` if it can't be read.
		"""

		date = self.get_date(path)
		if date is None or len(date) < self.DATE_SUBFILE_DAY_FROM_END:
			return None
		return self.get_day_from_date(date)


	def get_previous_date(self, path: Path, previous_hashcode: Optional[str]) -> Optional[bytes]:
		"""Returns the simulation date of a savegame's previous version, from the cache (downloaded from the server) or from when it last changed. `None` if it isn't known."""

		if previous_hashcode is not None:
			previous_path = Path(SC4MP_LAUNCHPATH) / "_Cache" / previous_hashcode
			if previous_path.exists():
				date = self.get_date(previous_path)	# read the same way as the new version's date, so the two can be compared
				if date is not None:
					return date

		return self.city_dates.get(path)


	def get_modified_cities(self) -> list[Path]:
		"""Returns the paths of new and modified savegames, waiting until SC4 stops writing savegames so a save isn't pushed in pieces."""

		save_city_paths = []
		start_time = time.time()

		# Loop until SC4 stops writing savegames (meant to prevent fragmented save pushes, not the best solution because it relies somewhat on the loop delay)
		changed = True
		incomplete = False
		while changed or (incomplete and time.time() - start_time < self.SAVE_TIMEOUT):

			# If the SC4MP DLL says the game is writing a save, wait until it's done, so the save isn't read in pieces
			while self.bridge.saving and time.time() - start_time < self.SAVE_TIMEOUT:
				time.sleep(0.2)

			# Compare the savegames in the regions with the ones from the last loop
			changed = False
			cities = self.get_cities()
			for path, hashcode in cities.items():
				if self.cities.get(path) != hashcode:
					changed = True
					if path not in save_city_paths:
						save_city_paths.append(path)
			self.cities = cities

			# If new/modified savegames were found, wait to see if SC4 writes more
			if save_city_paths:

				self.report("", "Saving...")
				self.set_overlay_state("saving")
				self.bridge.progress("Saving...")	# in the game's chat, from when the game saves until the push ends

				time.sleep(1) #TODO make configurable?

				# SC4 also rewrites neighbouring cities when saving, so filter the savegames if more than one is found
				if changed and len(save_city_paths) > 1:
					savegames = []
					try:
						for save_city_path in save_city_paths:
							savegame = SC4Savegame(save_city_path, error_callback=None)
							savegames.append(savegame)
							savegame.get_SC4ReadRegionalCity()
						filtered_savegames = self.filter_bordering_tiles(savegames)
						if len(filtered_savegames) == 1:
							save_city_paths = [savegame.filename for savegame in filtered_savegames]
							break
						# If none of them borders all the others, SC4 has only written the neighbours so far, so wait for the saved city.
						# Not if the SC4MP DLL says the game is done saving: then they're neighbours it rewrote after the save
						incomplete = not filtered_savegames and not (self.bridge.connected() and not self.bridge.saving)
					except Exception as e:
						show_error(e, no_ui=True)
					finally:
						for savegame in savegames:
							savegame.close()	# an open savegame can't be saved by SC4

		return save_city_paths


	def check_refresh(self):
		"""Refreshes the regions when the player opens the refresh region in SC4."""

		try:

			# Nothing to compare until SC4 writes its config
			#  -> without `sync_simcity_4_cfg`, there's none until the player first switches regions
			cfg_path = get_sc4_cfg_path()
			if not cfg_path.exists():
				return

			new_cfg_hashcode = md5(cfg_path)

			# The config changes when the player switches regions
			if self.cfg_hashcode is not None and new_cfg_hashcode != self.cfg_hashcode:

				# Only with "sync_simcity_4_cfg" on, as when joining and when the game closes
				#  -> with it off, the singleplayer config would be replaced and never put back, since `save_simcity_4_cfg` does nothing then
				if sc4mp_config["GENERAL"]["sync_simcity_4_cfg"]:
					sync_simcity_4_cfg()

				new_refresh_region_open = refresh_region_open()
				if new_refresh_region_open and not self.refresh_region_open:
					self.refresh()
				self.refresh_region_open = new_refresh_region_open

			self.cfg_hashcode = new_cfg_hashcode

		except Exception as e:

			show_error(f"An unexpected error occurred while refreshing regions.\n\n{e}", no_ui=True)


	def refresh(self):

		if self.ping is None:
			self.report("[WARNING] ", "Unable to refresh regions at this time.", color="red")
			return

		self.report("", "Refreshing...")
		self.set_overlay_state("refreshing")

		# With the SC4MP DLL connected, the refresh shows in a notice in the game instead of in a window over the game
		if sc4mp_ui and not self.bridge.connected():
			regions_refresher_ui = RegionsRefresherUI(self.server)
			regions_refresher_ui.worker.run()
			try:
				regions_refresher_ui.destroy()
			except Exception:
				pass
		else:
			regions_refresher = RegionsRefresher(None, self.server, bridge=self.bridge)
			regions_refresher.run()
			self.bridge.refresh("")	# the notice goes, and the chat says the regions were refreshed

		# All savegames now match the server's
		self.cities = self.get_cities()
		self.unpushed_cities.clear()
		# The dates are the server's now too, so a tile that was reset (or founded again from an earlier day) isn't refused
		self.city_dates.clear()
		self.pushed_dates.clear()
		self.bridge.push_claims()	# claims may have changed too

		if sc4mp_game_launcher.game_running:
			self.report("", "Regions refreshed at " + datetime.now().strftime("%H:%M") + ".", color="green")
			self.set_overlay_state("refreshed")


	def download_cities(self):
		"""Downloads cities saved by other mayors and puts them in the regions."""

		# Collect `save` events, and compare all savegames with the server's after (re)subscribing, since events may have been missed while not subscribed
		while event := self.event_listener.pop('save'):
			self.pending_downloads.append(event[1])
		while self.event_listener.pop('subscribed'):
			self.resync = True

		# Guests' own cities aren't pushed, so downloads could overwrite them
		if self.guest or not sc4mp_config["GENERAL"]["auto_refresh"]:
			self.pending_downloads.clear()
			self.resync = False
			return

		# A download of the open city is held back until the game closes it (see below), then it goes through
		for event in list(self.deferred_downloads):
			if self.open_city_key != (event['region'].lower(), tuple(event['coords'])):
				self.deferred_downloads.remove(event)
				self.pending_downloads.append(event)

		# Not while the game is saving: the open city's savegame may not be there yet, since SC4 renames it when it first saves it.
		# What was saved is read once the save is done. Only for as long as a save can take, in case its end is never reported.
		if self.bridge.connected() and self.bridge.saving and self.save_start_time is not None and time.time() - self.save_start_time < self.SAVE_TIMEOUT:
			return

		if not (self.pending_downloads or self.resync):
			return
		if self.download_retry_time is not None and time.time() < self.download_retry_time:
			return

		pending_downloads = self.pending_downloads
		resync = self.resync
		self.pending_downloads = []
		self.resync = False
		self.download_retry_time = None

		try:

			regions_path = Path(SC4MP_LAUNCHPATH) / "Regions"
			region_names = [region.name for region in self.server.regions]

			# One request for the file table and one for the savegames, so many saves don't use up the server's request limit
			with self.server.socket() as s:
				file_table = s.regions_table()
			entries = {entry[2]: entry for entry in file_table}

			# Savegames to download: (region, coordinates or `None` if unknown, file table entry)
			downloads = []
			for event in pending_downloads:
				region = sanitize_directory_name(event['region'])
				entry = entries.get(f"{region}/{event['filename']}")
				if region not in region_names or entry is None:
					continue	# not one of the player's regions, or the savegame was replaced again since (another event will follow)
				if any(download[2] == entry for download in downloads):
					continue	# the city was saved more than once since the last download, and only its latest savegame is needed
				downloads.append((region, tuple(event['coords']), entry))
			if resync:
				for relpath, entry in entries.items():
					region, _, filename = relpath.partition("/")
					if region not in region_names or "/" in filename or not filename.endswith(".sc4"):
						continue
					if entry[0] not in [hashcode for path, hashcode in self.cities.items() if path.parent.name == region] and not any(download[2] == entry for download in downloads):
						downloads.append((region, None, entry))

			if not downloads:
				return

			# Download the savegames that aren't cached yet
			cache_directory = Path(SC4MP_LAUNCHPATH) / "_Cache"
			uncached = []
			for _, _, entry in downloads:
				cache_path = cache_directory / sanitize_directory_name(entry[0])
				if not (cache_path.exists() and cache_path.stat().st_size == entry[1]) and entry not in uncached:
					uncached.append(entry)
			if uncached:
				size = sum(entry[1] for entry in uncached)
				needed = [cache_directory / sanitize_directory_name(entry[0]) for _, _, entry in downloads]	# don't evict the cached savegames about to be used
				evictable = [path for path in cache_directory.iterdir() if path not in needed]
				while evictable and directory_size(cache_directory) > (1000000 * int(sc4mp_config["STORAGE"]["cache_size"])) - size:
					random_cache = random.choice(evictable)
					evictable.remove(random_cache)
					random_cache.unlink()
				with self.server.socket() as s:
					for checksum, _, _, chunks in s.regions_data(uncached):
						cache_path = cache_directory / sanitize_directory_name(checksum)
						print(f'- caching "{cache_path.name}"...')
						temp_path = cache_path.with_name(cache_path.name + ".tmp")	# so a failed download doesn't leave a corrupted file in the cache
						try:
							with temp_path.open("wb") as file:
								for chunk in chunks:
									file.write(chunk)
						except Exception:
							temp_path.unlink(missing_ok=True)
							raise
						os.replace(temp_path, cache_path)

		except (NetworkException, socket.error) as e:

			# Try again later
			show_error(f"Unable to download cities saved by other mayors, trying again later.\n\n{e}", no_ui=True)
			self.pending_downloads = pending_downloads + self.pending_downloads
			self.resync = self.resync or resync
			self.download_retry_time = time.time() + self.DOWNLOAD_RETRY_DELAY
			return

		# Put the savegames in the regions
		for region, coords, entry in downloads:
			cache_path = cache_directory / sanitize_directory_name(entry[0])
			try:
				if coords is None:
					with SC4Savegame(cache_path, error_callback=None) as savegame:
						SC4ReadRegionalCity = savegame.get_SC4ReadRegionalCity()
					coords = (SC4ReadRegionalCity["tileXLocation"], SC4ReadRegionalCity["tileYLocation"])

				# A new server copy of the open city. Its savegame can't be replaced while SC4 has it open,
				# and trying again and again would read every savegame in the region each time.
				# So it's noted here, and the download is held back until the game closes the city.
				# The game gets what changed in it from the neighbours' downloads, and confirms it once it has (see `confirm_synced`).
				# If the player saves the city first, their save is pushed, and the guards in `replace_city` keep it.
				open_city_key = self.open_city_key	# read once, since the bridge thread changes it when the game loads or exits a city
				if open_city_key == (region.lower(), tuple(coords)):
					if self.loaded_hashcodes.get(open_city_key) != cache_path.name:
						self.synced_hashcodes[open_city_key] = cache_path.name
					self.defer_download({'region': region, 'coords': tuple(coords), 'filename': entry[2].partition("/")[2]})
					continue

				# The open city's savegame is read to tell what a neighbour changed in it,
				# and it isn't there for a moment while SC4 saves it under a new name, so it's tried again later
				open_path = self.bridge.open_city_path
				if open_path and PureWindowsPath(open_path).parent.name.lower() == region.lower() and not (regions_path / region / PureWindowsPath(open_path).name).exists():
					raise PermissionError(f'"{PureWindowsPath(open_path).name}", the savegame of the city open in game, isn\'t there (eg. the game is saving it).')

				connections = self.get_new_connections(regions_path / region, coords, cache_path)
				removed_connections = self.get_removed_connections(regions_path / region, coords, cache_path)
				deal_changes = self.get_deal_changes(regions_path / region, coords, cache_path)
				if not self.replace_city(regions_path / region, coords, cache_path, entry[2]):
					continue	# kept the local savegame (eg. it has changes that couldn't be pushed), so the game and the player don't get what the download changed
				if not self.is_open_city(region, coords):
					self.bridge.neighbor_saved(region, coords)	# never the open city itself, which the game can't reload while it's open
				if connections:
					self.show_new_connections(coords, cache_path, connections)
				if removed_connections:
					self.show_removed_connections(coords, cache_path, removed_connections)
				if deal_changes:
					self.show_deal_changes(coords, cache_path, *deal_changes)
			except PermissionError as e:
				# eg. SC4 has the savegame open, so try again later
				print(f"[WARNING] Unable to replace the savegame yet, trying again later. {e}")
				self.pending_downloads.append({'region': region, 'coords': coords, 'filename': entry[2].partition("/")[2]})
				self.download_retry_time = time.time() + self.DOWNLOAD_RETRY_DELAY
			except Exception as e:
				show_error(f"An error occurred while downloading a city saved by another mayor.\n\n{e}", no_ui=True)
				if self.open_city_key != (region.lower(), coords):
					self.unsynced_regions.add(region.lower())	# the game may not have got what this neighbour changed, and it isn't tried again

		# Ask the SC4MP DLL to confirm the open city's new server copy.
		# It's asked after what was sent for the neighbours above, so it answers once the game has all of it.
		# Only once per copy, not again each time replacing the open city's savegame is retried.
		open_city_key = self.open_city_key	# read once, since the bridge thread changes it when the game loads or exits a city
		synced_hashcode = self.synced_hashcodes.get(open_city_key)
		if synced_hashcode is not None and synced_hashcode != self.sent_synced_hashcode and self.is_open_region_downloaded(open_city_key[0], entries, synced_hashcode):
			self.sent_synced_hashcode = synced_hashcode
			self.bridge.synced(synced_hashcode)


	def defer_download(self, event: dict) -> None:
		"""
		Holds back the download of the open city (`event`, like a `save` event) until the game closes it.
		Only the last one per tile is kept, since the server's latest copy is downloaded then anyway.
		"""

		for other in list(self.deferred_downloads):
			if (other['region'].lower(), tuple(other['coords'])) == (event['region'].lower(), tuple(event['coords'])):
				self.deferred_downloads.remove(other)
		self.deferred_downloads.append(event)


	def is_open_city(self, region: str, coords: tuple) -> bool:
		"""
		Whether the city at `coords` in `region` is the one open in game.
		When the open city's tile isn't known yet (eg. its savegame couldn't be read when the game loaded it),
		it's read from the savegame the game has open. If that fails too, any city in the open city's region counts,
		since telling the game to reload the open city itself must never happen.
		"""

		key = self.open_city_key
		if key is None:
			open_city_path = self.bridge.open_city_path
			if not open_city_path:
				return False
			key = self.get_city_key(Path(SC4MP_LAUNCHPATH) / "Regions" / PureWindowsPath(open_city_path).parent.name / PureWindowsPath(open_city_path).name)
			if key is None:
				return PureWindowsPath(open_city_path).parent.name.lower() == region.lower()
		return key == (region.lower(), tuple(coords))


	def is_open_region_downloaded(self, region: str, entries: dict, synced_hashcode: str) -> bool:
		"""
		Whether every savegame of the open city's `region` (in lower case) in the server's file table (`entries`, by path) is also on disk,
		other than the server's copy of the open city itself (`synced_hashcode`), which SC4 keeps open so it can't be replaced.

		When a neighbour saves, the server changes the open city's copy too (eg. a deal the neighbour made with it),
		but the game only gets that change once the neighbour's savegame is in place.
		If the server's copy were confirmed before then, the next push would start from it,
		and the server would drop the neighbour's change that the game never got.
		So a neighbour download that is waiting to be tried again, or was kept as it is on disk
		(eg. it has changes that couldn't be pushed) holds back the confirmation until a later download.
		One that failed in another way isn't tried again, so it holds it back until the game loads a city again.
		"""

		if region in self.unsynced_regions:
			return False

		local_hashcodes = [hashcode for path, hashcode in self.cities.items() if path.parent.name.lower() == region]

		for relpath, entry in entries.items():
			entry_region, _, filename = relpath.partition("/")
			if entry_region.lower() != region or "/" in filename or not filename.endswith(".sc4"):
				continue
			if entry[0] != synced_hashcode and entry[0] not in local_hashcodes:
				return False

		return True


	def update_chat(self):
		"""Shows new chat messages, and players joining and leaving, in the game monitor and the game overlay. A message that can't be shown is skipped and logged, never shown as an error."""

		# Gather the lines, so everything that arrived together (eg. the chat history when joining) is added to the Chat tab at once
		if isinstance(self.ui, GameMonitorUI):
			self.ui.chat_batch_start()

		while event := self.event_listener.pop(('chat', 'user_join', 'user_leave', 'city_founded', 'welcome', 'motd')):
			try:
				self.show_chat_event(*event)
			except Exception as e:
				show_error(f"Unable to show a chat message.\n\n{e}", no_ui=True)

		if isinstance(self.ui, GameMonitorUI):
			self.ui.chat_batch_end()


	def show_chat_event(self, event_type: str, event: dict):

		def text(value, default=""):
			if isinstance(value, str):
				return value
			return default

		name = text(event.get('name')) or "Defacto"
		user_id = text(event.get('user_id')) or None

		# Joining, and the server's message of the day (once, not again when the event listener reconnects)
		if event_type == 'welcome':
			if self.chat_welcomed:
				return
			self.chat_welcomed = True
			lines = [f"You joined {text(event.get('server_name'), self.server.server_name)}."]
			motd = text(event.get('motd')).strip()
			if motd:
				lines.append(motd)
				if self.overlay_ui is not None:
					self.overlay_ui.show_message(motd)
			if isinstance(self.ui, GameMonitorUI):
				for line in lines:
					self.ui.add_chat_info(line)
			for line in lines:
				self.bridge.notify(line)	# the game's chat panel too, so it also says where the chat history ends
			self.chat_motd_last = bool(motd)
			return

		# The message of the day again (servers can repeat it every so often), unless it's already the last line in chat
		if event_type == 'motd':
			motd = text(event.get('motd')).strip()
			if not motd or self.chat_motd_last:
				return
			self.chat_motd_last = True
			if isinstance(self.ui, GameMonitorUI):
				self.ui.add_chat_info(motd)
			if self.overlay_ui is not None:
				self.overlay_ui.show_message(motd)
			self.bridge.notify(motd)
			return

		# Players joining and leaving
		if event_type in ('user_join', 'user_leave'):
			if event_type == 'user_join':
				line = f"{name} joined the server."
			else:
				line = f"{name} left the server."
			print(line)
			if isinstance(self.ui, GameMonitorUI):
				self.ui.add_chat_info(line)
			self.bridge.notify(line)	# only to the game's chat panel, not the overlay, since these would pop up a lot
			self.chat_motd_last = False
			return

		# New cities
		if event_type == 'city_founded':
			city = text(event.get('city')) or "a city"
			region = text(event.get('region'))
			if event.get('reclaimed') is True:
				line = f"{name} took over {city}"
			else:
				line = f"{name} founded {city}"
			if region:
				line += f" in {region}."
			else:
				line += "."
			key = (str(event.get('time')), user_id, line)	# skip the ones already shown (recent ones are sent again when the event listener reconnects)
			if key in self.chat_messages:
				return
			self.chat_messages.add(key)
			self.chat_motd_last = False
			if not event.get('history'):
				print(line)	# not the recent ones sent when joining, which would fill the log
			if isinstance(self.ui, GameMonitorUI):
				self.ui.add_chat_info(line)
			if self.overlay_ui is not None and not event.get('history'):
				self.overlay_ui.show_message(line)
			self.bridge.notify(line, history=bool(event.get('history')))
			return

		message = text(event.get('message'))
		if not message:
			return
		try:
			timestamp = float(event.get('time'))
			datetime.fromtimestamp(timestamp)	# out of range, nan, etc. raise an error
		except Exception:
			timestamp = None

		# Skip messages already shown (recent messages are sent again when the event listener reconnects)
		key = (timestamp, user_id, message)
		if key in self.chat_messages:
			return
		self.chat_messages.add(key)
		self.chat_motd_last = False

		# Not the recent messages sent when joining, which would fill the log
		if not event.get('history'):
			print(f"<{name}> {message}")

		if isinstance(self.ui, GameMonitorUI):
			self.ui.add_chat_message(name, message, timestamp, user_id, text(event.get('city')) or None, own=self.is_own(user_id))

		# Only pop up new messages, not the recent ones sent when joining
		if self.overlay_ui is not None and not event.get('history'):
			self.overlay_ui.show_message(f"{name}: {message}")
		# The name's color is picked from the name as the Chat tab gets it (with characters Tk can't show replaced), so it's the same in both
		color = GameMonitorUI.CHAT_NAME_COLORS[chat_name_color(tk_safe(name), user_id)]
		self.bridge.notify(f"{name}: {message}", history=bool(event.get('history')), name=name, color=color, own=self.is_own(user_id), time=timestamp)


	def send_chat(self, message: str) -> None:
		"""Sends a chat message to the server, from the Chat tab or the `say` cheat code in game. Raises an error if it can't."""

		with self.server.socket() as s:
			s.chat(message)


	def get_city_owner(self, path: str) -> str | None:
		"""Returns the name of the mayor who owns the city saved at `path` (the savegame open in game, reported by the SC4MP DLL) if the player can't save it, since another mayor's claim on it hasn't expired. Otherwise returns `None`, eg. for the player's own, unclaimed and expired tiles.

		The rules are the server's, which rejects such saves with "City already claimed." The region's database is downloaded again, so claims made since the player joined count."""

		return self.get_tile_owner(self.get_city_entry(path))


	def get_city_entry(self, path: str) -> dict | None:
		"""Returns the entry in the region's database (downloaded again) of the tile of the city saved at `path`, or `None` if it has none or isn't in the server's regions."""

		# SC4 reports a Windows path (also through Wine), which `PureWindowsPath` splits on either slash
		region = PureWindowsPath(path).parent.name
		if region not in [region_path.name for region_path in self.server.regions]:
			return None

		with SC4Savegame(Path(SC4MP_LAUNCHPATH) / "Regions" / region / PureWindowsPath(path).name, error_callback=None) as savegame:
			SC4ReadRegionalCity = savegame.get_SC4ReadRegionalCity()
		coords = f'{SC4ReadRegionalCity["tileXLocation"]}_{SC4ReadRegionalCity["tileYLocation"]}'

		return self.get_region_database(region).get(coords)


	def get_tile_owner(self, entry: dict | None, now: datetime | None = None) -> str | None:
		"""Returns the name of the mayor whose claim on a tile (its `entry` in the region's database) keeps the player from saving it, or `None` if the player can save it. `now` is the server's time, asked for if it's needed and not given."""

		if not entry:
			return None

		owner = entry.get("owner")
		if owner is None or self.is_own(owner):
			return None

		# Claims expire if the owner doesn't save for `claim_duration` days, and then the tile can be taken over
		if self.server.claim_duration is not None and entry.get("modified"):
			expires = datetime.strptime(entry["modified"], "%Y-%m-%d %H:%M:%S") + timedelta(days=self.server.claim_duration)
			if now is None:
				now = self.server.time()
			if expires <= now:
				return None

		return entry.get("mayor_name") or "another mayor"


	def is_takeover(self, entry: dict | None) -> bool:
		"""Whether the player is taking over a tile (its `entry` in the region's database) that `get_tile_owner` says they can save: one founded before by another mayor, whose claim expired or who never claimed it, so the city still has their mayor name."""

		if self.guest:
			return False	# guests' saves aren't kept

		# Empty tiles get the player's name when they found the city
		if not entry or not entry.get("mayor_name"):
			return False

		return not self.is_own(entry.get("owner"))


	def get_mayor_name(self) -> str | None:
		"""Returns the player's mayor name: the one of their most recently saved city on this server, which the server also calls them by in chat, or else the one SC4 puts in new cities. `None` if there's neither.

		The server's `mayor_name` is the one in the savegame, so a city saved by the player has the name they use. The regions' databases are the copies from the last time the regions were refreshed, since the server blocks clients that connect too often."""

		mayor_name = None
		modified = ""
		for region in self.server.regions:
			database = load_json(Path(SC4MP_LAUNCHPATH) / "Regions" / PureWindowsPath(str(region)).name / "_Database" / "region.json")
			for entry in database.values():
				if not entry or not entry.get("mayor_name") or not self.is_own(entry.get("owner")):
					continue
				if (entry.get("modified") or "") >= modified:
					mayor_name = entry["mayor_name"]
					modified = entry.get("modified") or ""
		if mayor_name:
			return mayor_name

		# The name typed when founding a city, which SC4 keeps for the next one (and copies from singleplayer with `sync_simcity_4_cfg`)
		try:
			with SC4Config(get_sc4_cfg_path(), error_callback=None) as config:
				return config.get_simcity_4_cfg()["LastMayorName"] or None
		except Exception:
			return None


	def is_own(self, user_id: str | None) -> bool:
		"""Whether a user ID from the server (a tile's owner, or a chat message's sender) is the player's. The server keeps the first 32 characters of the hash of the user ID."""

		return user_id is not None and self.server.user_id is not None and user_id == hashlib.sha256(self.server.user_id.encode()).hexdigest()[:32]


	def get_claims(self) -> list[dict]:
		"""Returns the cities in the server's regions that belong to other mayors, as `path` (the savegame), `owner` and `city` (its name), by the same rule as `get_city_owner`. They're sent to the DLL, which can then warn the moment one of them opens, before the game's own prompts."""

		# The server's time and the regions' databases are asked for once, since the server blocks clients that connect too often
		claims = []
		now = self.server.time()
		region_names = [PureWindowsPath(str(region)).name for region in self.server.regions]
		databases = self.get_region_databases(region_names)
		for region_name in region_names:
			database = databases.get(region_name) or {}
			# The database has each tile's savegame and city name, so the savegames aren't parsed (which would keep the game from saving them meanwhile)
			for entry in database.values():
				if not entry or not entry.get("filename"):
					continue
				owner = self.get_tile_owner(entry, now)
				if owner is not None:
					city_path = Path(SC4MP_LAUNCHPATH) / "Regions" / region_name / PureWindowsPath(entry["filename"]).name
					claims.append({'path': str(city_path), 'owner': owner, 'city': entry.get("city_name") or city_path.stem})
		return claims


	def get_region_databases(self, regions: list[str]) -> dict[str, dict]:
		"""Returns the server's databases of these regions, by region name, like `get_region_database` but with one request for the file table and one for the data, however many regions there are."""

		databases = {}

		try:
			relpaths = {f"{region}/_Database/region.json": region for region in regions}
			with self.server.socket() as s:
				file_table = s.regions_table()
			entries = [entry for entry in file_table if entry[2] in relpaths]
			if entries:
				with self.server.socket() as s:
					for _, _, relpath, chunks in s.regions_data(entries):
						databases[relpaths[relpath]] = json.loads(b"".join(chunks).decode())
		except Exception as e:
			show_error(f"Unable to download the region databases, using the local copies instead.\n\n{e}", no_ui=True)

		for region in regions:
			if region not in databases:
				databases[region] = load_json(Path(SC4MP_LAUNCHPATH) / "Regions" / region / "_Database" / "region.json")

		return databases


	def is_claim_limit_reached(self, path: str, entry: dict | None) -> bool:
		"""
		Whether the player already has as many cities as the server allows in the region of the city saved at `path` (its
		`entry` in the region's database), so a city they found or take over there won't be saved. By the same rule as the
		server's: the player's claims in the region, not counting this tile if it's theirs.
		"""

		max_region_claims = getattr(self.server, "max_region_claims", None)
		if max_region_claims is None:
			return False
		if entry and self.is_own(entry.get("owner")):
			return False

		region = PureWindowsPath(path).parent.name
		if region not in [region_path.name for region_path in self.server.regions]:
			return False

		claims = [other for other in self.get_region_database(region).values() if other is not None and self.is_own(other.get("owner"))]
		return len(claims) >= max_region_claims


	def get_region_database(self, region: str) -> dict:
		"""Returns the server's database of a region (who owns each tile), downloaded again, or the copy from the last time the regions were refreshed if that fails."""

		relpath = f"{region}/_Database/region.json"

		try:
			with self.server.socket() as s:
				file_table = s.regions_table()
			entries = [entry for entry in file_table if entry[2] == relpath]
			if entries:
				data = b""
				with self.server.socket() as s:
					for _, _, _, chunks in s.regions_data(entries):
						for chunk in chunks:
							data += chunk
				return json.loads(data.decode())
		except Exception as e:
			show_error(f"Unable to download the region database, using the local copy instead.\n\n{e}", no_ui=True)

		return load_json(Path(SC4MP_LAUNCHPATH) / "Regions" / region / "_Database" / "region.json")


	def set_loaded_hashcode(self, path: str) -> None:
		"""
		Remembers the md5 of the savegame the game loaded (at `path`, reported by the SC4MP DLL), which the city's next push starts from.
		"""

		if not path:
			return	# an older DLL, which doesn't send the savegame's path

		# SC4 reports a Windows path (also through Wine), which `PureWindowsPath` splits on either slash
		city_path = Path(SC4MP_LAUNCHPATH) / "Regions" / PureWindowsPath(path).parent.name / PureWindowsPath(path).name
		key = self.get_city_key(city_path)
		hashcode = None
		if key is not None:
			hashcode = self.get_city_hashcode(city_path)
		with self.hashcodes_lock:
			self.open_city_key = key
			self.synced_hashcodes.pop(key, None)
			self.unsynced_regions.clear()	# the game has what's on disk now
			if key is not None:
				self.loaded_hashcodes[key] = hashcode


	def update_open_city_key(self, path: str) -> None:
		"""
		Notes the tile of the open city again once the game saved it (at `path`),
		since it isn't known when the game loaded the city without a savegame it could read (eg. a city founded on an empty tile).
		"""

		key = self.get_city_key(Path(SC4MP_LAUNCHPATH) / "Regions" / PureWindowsPath(path).parent.name / PureWindowsPath(path).name)
		if key is None:
			return
		with self.hashcodes_lock:
			self.open_city_key = key


	def confirm_synced(self, hashcode: str) -> None:
		"""
		Called when the SC4MP DLL says the game has what the neighbours changed in the server's copy of the open city
		with md5 `hashcode` (eg. their connections and deals).

		The city's next push then starts from that copy. So the server takes what the mayor removes or cancels after this
		as removed on purpose, and doesn't bring back what they already removed.
		"""

		with self.hashcodes_lock:
			key = self.open_city_key
			if key is not None and self.synced_hashcodes.get(key) == hashcode:
				self.synced_hashcodes.pop(key)
				self.loaded_hashcodes[key] = hashcode


	def start_saving(self) -> None:
		"""
		Keeps what the game has when it starts saving, since the SC4MP DLL may say it has more while the push is under way.
		"""

		with self.hashcodes_lock:
			self.save_base_hashcodes = dict(self.loaded_hashcodes)
		self.save_start_time = time.time()


	def show_city(self, name: str | None) -> None:
		"""Shows the city open in game (reported by the SC4MP DLL) in the title of the status window, or just the server name in the region view."""

		if self.ui is None:
			return

		title = self.server.server_name
		if name:
			title = f"{name} - {title}"
		self.ui.title(title)


	def replace_city(self, region_path: Path, coords: tuple, cache_path: Path, relpath: str) -> bool:
		"""
		Replaces the savegame at the given coordinates with a downloaded one. Returns whether it did, since what the neighbour changed is only news to the game and the player once its savegame has it.
		"""

		hashcode = cache_path.name

		# Find the savegames at the same coordinates (the local savegame may have a different file name than the server's)
		city_paths = []
		for city_path in region_path.glob('*.sc4'):
			try:
				with SC4Savegame(city_path, error_callback=None) as savegame:
					SC4ReadRegionalCity = savegame.get_SC4ReadRegionalCity()
			except Exception as e:
				show_error(e, no_ui=True)
				continue
			if (SC4ReadRegionalCity["tileXLocation"], SC4ReadRegionalCity["tileYLocation"]) == coords:
				city_paths.append(city_path)

		# Don't overwrite the player's changes that couldn't be pushed (eg. if the server was unreachable). They'll be replaced by the next refresh
		for city_path in city_paths:
			if city_path in self.unpushed_cities:
				print(f'[WARNING] Not replacing "{city_path.name}", since it has changes that couldn\'t be pushed.')
				return False

		# Don't overwrite a savegame that changed since the last check, which may be a save that isn't pushed yet. Retried like a locked file, after it's been pushed
		for city_path in city_paths:
			if city_path in self.cities and self.get_city_hashcode(city_path) != self.cities[city_path]:
				raise PermissionError(f'"{city_path.name}" changed since it was last checked, so it may be a save that isn\'t pushed yet.')

		# Already up to date
		if city_paths and all(self.cities.get(city_path) == hashcode for city_path in city_paths):
			return False

		# Never go back in a city's game time: a savegame the player saved and the server took is only replaced by one from the same day or later,
		# so an older copy from the server can't undo what the player built since.
		# Only saves the server took count, so a save it refused (eg. of another mayor's city) doesn't keep that mayor's next save out.
		day = self.get_day(cache_path)
		for city_path in city_paths:
			pushed_date = self.pushed_dates.get(city_path)
			if day is not None and pushed_date is not None and self.get_day_from_date(pushed_date) > day:
				print(f'[WARNING] Not replacing "{city_path.name}" with an older savegame of that city from the server.')
				return False

		# Overwrite the savegame at those coordinates, keeping its file name, since SC4 only reloads the savegames it already
		# knows about. If there's more than one, it's the one changed last, which is the one SC4 uses. Use the server's file
		# name if there isn't one
		if city_paths:
			city_paths.sort(key=lambda city_path: city_path.stat().st_mtime)
			destination = city_paths.pop()
		else:
			destination = sanitize_relpath(region_path.parent, relpath)

		# Copy to a temporary file first, so a crash can't leave a half-written savegame (not named `*.sc4`, so it isn't picked up as a savegame)
		temp_path = destination.with_name(destination.name + ".tmp")
		try:
			shutil.copy(cache_path, temp_path)
			os.replace(temp_path, destination)
		except Exception:
			temp_path.unlink(missing_ok=True)	# eg. SC4 has the savegame open (`PermissionError`), so it's retried later
			raise

		for city_path in city_paths:
			city_path.unlink()
			self.cities.pop(city_path, None)
			self.city_dates.pop(city_path, None)
			self.pushed_dates.pop(city_path, None)

		# Update the savegames the game monitor knows about, so the downloaded savegame isn't pushed back to the server
		#  -> its cached hash is dropped first, since the download often has the same size as the savegame it replaced, and
		#     Windows updates file times only every 15 ms or so, so the cache could still give the replaced savegame's hash
		self.city_hashcode_cache.pop(destination, None)
		self.cities[destination] = self.get_city_hashcode(destination)

		# And its date, which tells whether the player saved it next time it changes (see `get_saved_cities`)
		date = self.get_date(destination)
		if date is not None:
			self.city_dates[destination] = date

		self.save_offline_regions([destination])

		# Only in the console, since the status should only show the player's own saves
		print(f'- downloaded "{relpath}" at {coords} to "{destination.name}"')

		return True


	def save_simcity_4_cfg(self):
		"""Saves the config used on the server to the `_Configs` directory and restores the singleplayer config."""

		if not sc4mp_config["GENERAL"]["sync_simcity_4_cfg"]:
			return

		try:
			source = SC4MP_LAUNCHPATH / "SimCity 4.cfg"
			destination = SC4MP_LAUNCHPATH / "_Configs" / f"{self.server.server_id}.cfg"
			if destination.exists():
				destination.unlink()
			shutil.copy(source, destination)
		except Exception as e:
			show_error(f"An error occurred while saving the SimCity 4 config.\n\n{e}", no_ui=True)

		# Restore the singleplayer config backup
		try:
			sp_config_path = Path("~/Documents/SimCity 4/SimCity 4.cfg").expanduser()
			sp_config_backup_path = Path("~/Documents/SimCity 4/SimCity 4.cfg.bak").expanduser()
			if sp_config_backup_path.exists():
				if sp_config_path.exists():
					os.unlink(sp_config_path)
				shutil.copy(sp_config_backup_path, sp_config_path)
				os.unlink(sp_config_backup_path)
		except Exception as e:
			show_error(f"An error occurred while restoring the SimCity 4 config backup.\n\n{e}", no_ui=True)


	def close(self):
		"""Destroys the game monitor UIs and shows the main UI again (or exits if requested)."""

		if self.ui:
			self.ui.destroy()

		if self.overlay_ui:
			self.overlay_ui.destroy()

		if sc4mp_ui is not None:
			if sc4mp_exit_after:
				sc4mp_ui.destroy()
			else:
				sc4mp_ui.deiconify()
				sc4mp_ui.lift()
				sc4mp_ui.focus_set()
				sc4mp_ui.grab_set()


	def get_cities(self) -> dict[Path, str]:
		"""Returns the md5's of the savegames in the server's regions, by path."""

		cities = {}
		regions_path = Path(SC4MP_LAUNCHPATH) / "Regions"
		for region in self.server.regions:
			region_path: Path = regions_path / region
			region_path.mkdir(parents=True, exist_ok=True)
			if region_path.is_file(): # is this necessary?
				continue
			for city in region_path.glob('*.sc4'):
				city_path = region_path / city
				try:
					cities[city_path] = self.get_city_hashcode(city_path)
				except FileNotFoundError:
					continue	# the game may rename or delete a savegame while we're looping
		return cities


	# The connection types that are networks SC4 builds at the border, as the server's sync reads them
	#  -> 9 is left out: SC4 adds it wherever water meets the border, so it isn't a network
	#  -> 10 is the NAM's RHW (on the dirt road network it took over), named a highway since that's what it is in game
	#  -> streets and one-way roads make no connections, so they have no type here
	CONNECTION_NAMES = {1: "rail", 2: "road", 3: "highway", 4: "power line", 5: "water pipe", 6: "subway", 7: "light rail", 8: "avenue", 10: "highway", 11: "monorail", 12: "ground highway"}

	# The advice that tells the player about a new connection in game, by type: the transportation advisor's for each
	# kind of network, and the utilities advisor's for power and water (the transportation advisor's general one for the
	# rest)
	CONNECTION_ADVISORS = {1: "rail", 2: "road", 3: "highway", 4: "power", 5: "water", 6: "subway", 7: "rail", 8: "road", 10: "highway", 11: "monorail", 12: "highway"}


	def get_new_connections(self, region_path: Path, coords: tuple, cache_path: Path) -> list[tuple[int, int, int]]:
		"""
		The connections in a downloaded savegame (at `cache_path`) that its local copy at `coords` doesn't have and that go
		into the city open in game, as `(type, x, z)`, where `x` and `z` are the open city's cell they come in at.
		Connections the open city made itself don't count (the neighbour's end of them is saved when the neighbour next
		saves). Empty if no city in that region is open, or if anything can't be read.
		"""

		open_path = self.bridge.open_city_path
		if not open_path or PureWindowsPath(open_path).parent.name.lower() != region_path.name.lower():
			return []

		try:

			# The open city's tile and size, in cells
			with SC4Savegame(region_path / PureWindowsPath(open_path).name, error_callback=None) as savegame:
				open_city = savegame.get_SC4ReadRegionalCity()
			open_x = open_city["tileXLocation"] * 64
			open_z = open_city["tileYLocation"] * 64
			open_size = open_city["citySizeX"] * 64

			# The cells just outside the open city's edge where its own connections go out, by type
			own_cells = set()
			for connection_type, x, z in open_city["neighborConnections"] or []:
				own_cells.add((connection_type, open_x + x, open_z + z))

			# The downloaded city's connections, and those of its local copy (found by its tile, since the local file name may differ)
			with SC4Savegame(cache_path, error_callback=None) as savegame:
				new_region_view = savegame.get_SC4ReadRegionalCity()
			if new_region_view["neighborConnections"] is None:
				return []
			old_connections = set()
			for city_path in region_path.glob('*.sc4'):
				with SC4Savegame(city_path, error_callback=None) as savegame:
					city = savegame.get_SC4ReadRegionalCity()
					if (city["tileXLocation"], city["tileYLocation"]) != tuple(coords):
						continue
				if city["neighborConnections"] is not None:
					old_connections.update(city["neighborConnections"])

		except Exception as e:
			show_error(f"Unable to read the connections of a downloaded city.\n\n{e}", no_ui=True)
			return []

		# The cell just outside the downloaded city's edge, which is inside the open city if the connection goes to it
		tile_x, tile_z = new_region_view["tileXLocation"], new_region_view["tileYLocation"]
		connections = []
		for connection in new_region_view["neighborConnections"]:
			connection_type, x, z = connection
			if connection in old_connections or connection_type not in self.CONNECTION_NAMES:
				continue
			cell_x = tile_x * 64 + x
			cell_z = tile_z * 64 + z

			# The open city's own connection across the same border, whose cell outside it is next to this one's
			own = False
			for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
				if (connection_type, cell_x + dx, cell_z + dz) in own_cells:
					own = True
			if own:
				continue

			if open_x <= cell_x < open_x + open_size and open_z <= cell_z < open_z + open_size:
				connections.append((connection_type, cell_x - open_x, cell_z - open_z))
		return connections


	def get_removed_connections(self, region_path: Path, coords: tuple, cache_path: Path) -> list[tuple[int, int, int]]:
		"""
		The connections into the city open in game that the local copy of a city at `coords` has and its downloaded
		savegame (at `cache_path`) doesn't, as the open city's own end of them: `(type, x, z)` as in its region view, with
		the cell just outside its edge. Empty if no city in that region is open, or if anything can't be read.
		"""

		open_path = self.bridge.open_city_path
		if not open_path or PureWindowsPath(open_path).parent.name.lower() != region_path.name.lower():
			return []

		try:
			with SC4Savegame(region_path / PureWindowsPath(open_path).name, error_callback=None) as savegame:
				open_city = savegame.get_SC4ReadRegionalCity()
			with SC4Savegame(cache_path, error_callback=None) as savegame:
				new_region_view = savegame.get_SC4ReadRegionalCity()
			if new_region_view["neighborConnections"] is None or open_city["neighborConnections"] is None:
				return []
			old_connections = set()
			for city_path in region_path.glob('*.sc4'):
				with SC4Savegame(city_path, error_callback=None) as savegame:
					city = savegame.get_SC4ReadRegionalCity()
				if (city["tileXLocation"], city["tileYLocation"]) == tuple(coords) and city["neighborConnections"] is not None:
					old_connections.update(city["neighborConnections"])
		except Exception as e:
			show_error(f"Unable to read the connections of a downloaded city.\n\n{e}", no_ui=True)
			return []

		# The open city's own connections, by the cell just outside its edge (inside the neighbour)
		open_x = open_city["tileXLocation"] * 64
		open_z = open_city["tileYLocation"] * 64
		own_connections = {}
		for connection_type, x, z in open_city["neighborConnections"]:
			own_connections[(connection_type, open_x + x, open_z + z)] = (connection_type, x, z)

		# The neighbour's connections that are gone, and the open city's end of each: its connection across the same border, whose cell outside it is next to the neighbour's
		tile_x, tile_z = new_region_view["tileXLocation"], new_region_view["tileYLocation"]
		removed = []
		for connection in old_connections - set(new_region_view["neighborConnections"]):
			connection_type, x, z = connection
			if connection_type not in self.CONNECTION_NAMES:
				continue
			cell_x = tile_x * 64 + x
			cell_z = tile_z * 64 + z
			for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
				own = own_connections.get((connection_type, cell_x + dx, cell_z + dz))
				if own is not None and own not in removed:
					removed.append(own)
		return removed


	def show_removed_connections(self, coords: tuple, cache_path: Path, connections: list[tuple[int, int, int]]) -> None:
		"""
		Tells the player that the downloaded city removed its end of connections to the open one, and the SC4MP DLL, which removes the open city's end of them.
		"""

		city_name = ""
		mayor_name = ""
		try:
			with SC4Savegame(cache_path, error_callback=None) as savegame:
				city = savegame.get_SC4ReadRegionalCity()
			city_name = city["cityName"]
			mayor_name = city["mayorName"]
		except Exception as e:
			show_error(e, no_ui=True)

		text = f"Mayor {mayor_name} of {city_name} has removed {self.describe_connections(connections)} to your city."
		print(f"- {text}")

		if self.bridge.connected():
			self.bridge.neighbor_connections_removed(coords, text, connections)
		elif isinstance(self.ui, GameMonitorUI):
			self.ui.add_chat_info(text)


	def show_new_connections(self, coords: tuple, cache_path: Path, connections: list[tuple[int, int, int]], loaded: bool = False) -> None:
		"""
		Tells the player about new connections from a downloaded city to the open one, and the SC4MP DLL, which builds the
		open city's end of them. With `loaded`, the city was loaded with them (from the neighbour's savegame at
		`cache_path`), so they're already built.
		"""

		city_name = ""
		mayor_name = ""
		try:
			with SC4Savegame(cache_path, error_callback=None) as savegame:
				city = savegame.get_SC4ReadRegionalCity()
			city_name = city["cityName"]
			mayor_name = city["mayorName"]
		except Exception as e:
			show_error(e, no_ui=True)

		# Shown in game by the advisors (or a notice like the game's own, with an older DLL), and in chat
		title = "Neighbor Connection"
		text = f"Mayor {mayor_name} of {city_name} has connected {self.describe_connections(connections)} to your city."
		print(f"- {text}")

		if self.bridge.connected():

			# One message per advisor, about the connections they look after, at the cell where the first of them comes in
			advisor_connections = {}
			for connection in connections:
				advisor = self.CONNECTION_ADVISORS.get(connection[0], "transportation")
				advisor_connections.setdefault(advisor, []).append(connection)
			for advisor, advised in advisor_connections.items():
				_, cell_x, cell_z = advised[0]
				self.bridge.neighbor_connections(coords, title, text, advisor, mayor_name, city_name, self.describe_connections(advised), cell_x, cell_z, loaded)
				text = ""	# the notice and chat line come with the first message

		elif isinstance(self.ui, GameMonitorUI):
			self.ui.add_chat_info(text)


	def describe_connections(self, connections: list[tuple[int, int, int]]) -> str:
		"""
		Eg. "a road" or "2 roads and a power line".
		"""

		counts = {}
		for connection_type, _, _ in connections:
			name = self.CONNECTION_NAMES[connection_type]
			counts[name] = counts.get(name, 0) + 1
		parts = []
		for name, count in counts.items():
			if count == 1 and name[0] in "aeiou":
				parts.append(f"an {name}")
			elif count == 1:
				parts.append(f"a {name}")
			else:
				parts.append(f"{count} {name}s")
		described = parts[-1]
		if len(parts) > 1:
			described = ", ".join(parts[:-1]) + " and " + parts[-1]
		return described


	# Neighbour deal types, from a city's side, as SC4's advice scripts name them (`neighbor_deal_types`), and how the advisor describes
	# them: from the neighbour's side when it makes one ("sell us power"), from the city's side when it's cancelled ("buy power from them")
	DEAL_TYPES = {
		0x4773FFE0: ("sell us power", "buy power from them"),	# buy power
		0x4773FFE1: ("buy power from us", "sell them power"),	# sell power
		0x4773FFE2: ("sell us water", "buy water from them"),	# buy water
		0x4773FFE3: ("buy water from us", "sell them water"),	# sell water
		0x4773FFE4: ("take our garbage", "send them our garbage"),	# export garbage
		0x4773FFE5: ("send us their garbage", "take their garbage"),	# import garbage
	}

	# The same, with the deal's amount, in the units the game shows (eg. "sell us 1,000 MWh of power")
	DEAL_AMOUNT_TEXTS = {
		0x4773FFE0: "sell us {:,} MWh of power",
		0x4773FFE1: "buy {:,} MWh of power from us",
		0x4773FFE2: "sell us {:,} gallons of water",
		0x4773FFE3: "buy {:,} gallons of water from us",
		0x4773FFE4: "take {:,} tons of our garbage",
		0x4773FFE5: "send us {:,} tons of their garbage",
	}

	# The same deal from the other city's side
	DEAL_OPPOSITES = {0x4773FFE0: 0x4773FFE1, 0x4773FFE1: 0x4773FFE0, 0x4773FFE2: 0x4773FFE3, 0x4773FFE3: 0x4773FFE2, 0x4773FFE4: 0x4773FFE5, 0x4773FFE5: 0x4773FFE4}

	# The flags the game sets on a deal that was cancelled or ran out, which it removes at the end of the month.
	# Either one means the deal is over. Which of the two bits is "cancelled" and which is "ran out" isn't known.
	DEAL_ENDED_FLAGS = 0x4 | 0x40


	def get_deals_with(self, region_view: dict, city_coords: tuple, neighbor_coords: tuple, city_size: int, neighbor_size: int) -> set[int]:
		"""
		The types of the deals between the cities at `city_coords` and `neighbor_coords` (their top left tiles, with their
		sizes in tiles) in a savegame's region view, from the first city's side. A deal has the tile of the cell at each
		end of its connection, which may be any tile of a large city.
		"""

		return set(self.get_deal_terms(region_view, city_coords, neighbor_coords, city_size, neighbor_size))


	def get_deal_terms(self, region_view: dict, city_coords: tuple, neighbor_coords: tuple, city_size: int, neighbor_size: int) -> dict[int, tuple[int, int]]:
		"""
		The same deals as `get_deals_with`, with each one's amount (eg. MWh of power) and monthly price in simoleons, as `(amount, price)`.
		"""

		def in_city(x, z, coords, size):
			return coords[0] <= x < coords[0] + size and coords[1] <= z < coords[1] + size

		deals = {}
		for deals_list in region_view["neighborDeals"] or []:
			for deal in deals_list:
				deal_type, other_x, other_z = struct.unpack_from("<Lii", deal, 2)
				amount = struct.unpack_from("<i", deal, 14)[0]
				price = struct.unpack_from("<q", deal, 22)[0]
				flags, city_x, city_z = struct.unpack_from("<Lii", deal, 30)
				if deal_type not in self.DEAL_TYPES or flags & self.DEAL_ENDED_FLAGS:
					continue
				if in_city(city_x, city_z, city_coords, city_size) and in_city(other_x, other_z, neighbor_coords, neighbor_size):
					deals[deal_type] = (amount, price)
				elif in_city(city_x, city_z, neighbor_coords, neighbor_size) and in_city(other_x, other_z, city_coords, city_size):
					deals[self.DEAL_OPPOSITES[deal_type]] = (amount, price)
		return deals


	def get_deal_changes(self, region_path: Path, coords: tuple, cache_path: Path) -> Optional[DealChanges]:
		"""
		The deals a neighbour made with the city open in game, or cancelled.

		The neighbour is the downloaded savegame at `cache_path`, whose local copy is at `coords`.
		Added deals are the ones the download has and the local copy doesn't. Removed deals are the other way round.
		A deal the open city already had when it was loaded or last pushed (eg. one its mayor made),
		or that was added to it live, isn't new.
		A deal the open city doesn't have (eg. one its mayor cancelled) can't be cancelled.
		Returns `None` if nothing changed, no city in that region is open, or a savegame can't be read.
		"""

		open_path = self.bridge.open_city_path
		if not open_path or PureWindowsPath(open_path).parent.name.lower() != region_path.name.lower():
			return None

		try:
			with SC4Savegame(region_path / PureWindowsPath(open_path).name, error_callback=None) as savegame:
				open_city = savegame.get_SC4ReadRegionalCity()
			city_coords = (open_city["tileXLocation"], open_city["tileYLocation"])
			city_size = open_city["citySizeX"]
			with SC4Savegame(cache_path, error_callback=None) as savegame:
				new_region_view = savegame.get_SC4ReadRegionalCity()
			if new_region_view["neighborDeals"] is None or open_city["neighborDeals"] is None:
				return None
			old_deals = set()
			for city_path in region_path.glob('*.sc4'):
				with SC4Savegame(city_path, error_callback=None) as savegame:
					city = savegame.get_SC4ReadRegionalCity()
				if (city["tileXLocation"], city["tileYLocation"]) == tuple(coords) and city["neighborDeals"] is not None:
					old_deals.update(self.get_deals_with(city, city_coords, coords, city_size, city["citySizeX"]))
		except Exception as e:
			show_error(f"Unable to read the deals of a downloaded city.\n\n{e}", no_ui=True)
			return None

		neighbor_size = new_region_view["citySizeX"]
		new_deals = self.get_deals_with(new_region_view, city_coords, coords, city_size, neighbor_size)
		own_city = self.own_city_views.get((region_path.name.lower(), city_coords), open_city)
		own_deals = self.get_deals_with(own_city, city_coords, coords, city_size, neighbor_size) | self.live_deals.get((region_path.name.lower(), city_coords, tuple(coords)), set())
		added = sorted(new_deals - old_deals - own_deals)
		removed = sorted((old_deals - new_deals) & own_deals)
		if not added and not removed:
			return None
		return DealChanges(added, removed, city_coords, city_size, neighbor_size)


	def show_deal_changes(self, coords: tuple, neighbor_path: Path, added: list[int], removed: list[int], city_coords: tuple, city_size: int, neighbor_size: int, loaded: bool = False) -> None:
		"""
		Tells the player about deals the neighbour (whose savegame is at `neighbor_path`) made with the open city or
		cancelled, and the SC4MP DLL, which adds or cancels them. With `loaded`, the city was loaded with them, so the game
		already has them.
		"""

		city_name = ""
		mayor_name = ""
		terms = {}
		try:
			with SC4Savegame(neighbor_path, error_callback=None) as savegame:
				city = savegame.get_SC4ReadRegionalCity()
			city_name = city["cityName"]
			mayor_name = city["mayorName"]
			terms = self.get_deal_terms(city, city_coords, coords, city_size, neighbor_size)
		except Exception as e:
			show_error(e, no_ui=True)

		added_texts = []
		for deal_type in added:
			amount, price = terms.get(deal_type, (0, 0))
			if amount > 0:
				added_text = self.DEAL_AMOUNT_TEXTS[deal_type].format(amount)
				if price > 0:
					added_text += f" for §{price:,} a month"
				added_texts.append(added_text)
			else:
				added_texts.append(self.DEAL_TYPES[deal_type][0])
		added_text = " and ".join(added_texts)
		removed_text = " and ".join(self.DEAL_TYPES[deal_type][1] for deal_type in removed)

		# Shown in game by the utilities advisor (or a notice like the game's own, with an older DLL), and in chat
		title = "Neighbor Deal"
		lines = []
		if added:
			lines.append(f"Mayor {mayor_name} of {city_name} has offered to {added_text}.")
		if removed:
			lines.append(f"Mayor {mayor_name} of {city_name} has called off your deal to {removed_text}.")
		text = " ".join(lines)
		print(f"- {text}")

		# Deals added live aren't in the open city's savegame until it's saved, so remember them, so they can be cancelled live too.
		# By region and tiles, not by the savegame's name, which SC4 changes when it first saves a city.
		open_path = self.bridge.open_city_path
		if open_path:
			live_deals = self.live_deals.setdefault((PureWindowsPath(open_path).parent.name.lower(), tuple(city_coords), tuple(coords)), set())
			live_deals.update(added)
			live_deals.difference_update(removed)

		if self.bridge.connected():
			self.bridge.neighbor_deals(coords, title, text, mayor_name, city_name, added, removed, added_text, removed_text, city_coords, city_size, neighbor_size, loaded)
		elif isinstance(self.ui, GameMonitorUI):
			self.ui.add_chat_info(text)


	def show_loaded_neighbor_changes(self) -> None:
		"""
		When the game has loaded a city, tells the player about the connections and deals its neighbours made with it since it was last saved, which SC4 built or added when it loaded the city.
		"""

		path = self.loaded_city_path
		self.loaded_city_path = None
		if not path or not self.bridge.connected():
			return

		try:

			region_path = Path(SC4MP_LAUNCHPATH) / "Regions" / PureWindowsPath(path).parent.name
			with SC4Savegame(region_path / PureWindowsPath(path).name, error_callback=None) as savegame:
				open_city = savegame.get_SC4ReadRegionalCity()
			city_coords = (open_city["tileXLocation"], open_city["tileYLocation"])
			open_x = city_coords[0] * 64
			open_z = city_coords[1] * 64
			open_size = open_city["citySizeX"] * 64

			# Its deals as the player last pushed or loaded it, since the savegame may already have the ones the server wrote
			# into it since. From now on, it's as it was loaded. Only if it's the player's city: what another mayor did with
			# theirs since the player last looked at it isn't news to the player, not even once they take it over
			key = (region_path.name.lower(), city_coords)
			own_city = open_city
			entry = self.get_city_entry(path)
			if entry and self.is_own(entry.get("owner")):
				own_city = self.own_city_views.get(key, open_city)
				self.own_city_views[key] = open_city
				self.save_own_city_deals()

			# The connections neighbours made to the city, which wait for it in its savegame until SC4 builds them when it loads it: the last change at each cell, if it's an addition
			changes = {}
			for pending in open_city["pendingConnections"] or []:
				connection_type, x, z, added = struct.unpack("<LllB", pending)
				changes[(connection_type, x, z)] = added
			pending_connections = [connection for connection, added in changes.items() if added and connection[0] in self.CONNECTION_NAMES]

			for city_path in region_path.glob('*.sc4'):
				if city_path.name.lower() == PureWindowsPath(path).name.lower():
					continue
				with SC4Savegame(city_path, error_callback=None) as savegame:
					neighbor = savegame.get_SC4ReadRegionalCity()
				neighbor_coords = (neighbor["tileXLocation"], neighbor["tileYLocation"])
				neighbor_x = neighbor_coords[0] * 64
				neighbor_z = neighbor_coords[1] * 64
				neighbor_size = neighbor["citySizeX"] * 64

				# Its connections among them (the cell just outside the city is in the neighbour), at the city's cell they come in at
				connections = []
				for connection_type, x, z in pending_connections:
					cell_x = open_x + x
					cell_z = open_z + z
					if neighbor_x <= cell_x < neighbor_x + neighbor_size and neighbor_z <= cell_z < neighbor_z + neighbor_size:
						connections.append((connection_type, min(max(x, 0), open_size - 1), min(max(z, 0), open_size - 1)))
				if connections:
					self.show_new_connections(neighbor_coords, city_path, connections, loaded=True)

				# Its deals with the city that the city's savegame doesn't have yet, and those it has that the neighbour cancelled
				if neighbor["neighborDeals"] is not None and own_city["neighborDeals"] is not None:
					neighbor_deals = self.get_deals_with(neighbor, city_coords, neighbor_coords, open_city["citySizeX"], neighbor["citySizeX"])
					own_deals = self.get_deals_with(own_city, city_coords, neighbor_coords, open_city["citySizeX"], neighbor["citySizeX"])
					added = sorted(neighbor_deals - own_deals)
					removed = sorted(own_deals - neighbor_deals)
					if added or removed:
						self.show_deal_changes(neighbor_coords, city_path, added, removed, city_coords, open_city["citySizeX"], neighbor["citySizeX"], loaded=True)

		except Exception as e:
			show_error(f"Unable to read the connections and deals of the loaded city's neighbours.\n\n{e}", no_ui=True)


	def remember_own_cities(self, city_paths: list[Path]) -> None:
		"""
		Keeps the region views of the cities the server just took from the player (see `own_city_views`). They have the
		deals added live too, as the player kept or cancelled them, so those aren't remembered apart anymore: a deal the
		player cancelled isn't one a neighbour can call off.
		"""

		self.live_deals.clear()	# only the open city has any, and it's the one pushed
		for city_path in city_paths:
			try:
				with SC4Savegame(city_path, error_callback=None) as savegame:
					city = savegame.get_SC4ReadRegionalCity()
				self.own_city_views[(city_path.parent.name.lower(), (city["tileXLocation"], city["tileYLocation"]))] = city
			except Exception as e:
				show_error(e, no_ui=True)
		self.save_own_city_deals()


	def load_own_city_deals(self) -> dict[tuple, dict]:
		"""
		The deals of the player's own cities on this server as they last pushed or loaded them (see `own_city_views`), as
		region views with only their deals. They're kept between launches, so a deal a neighbour made while the launcher
		was closed is still news when the player loads the city.
		"""

		views = {}
		try:
			cities = load_json(Path(SC4MP_LAUNCHPATH) / "_Database" / "own_city_deals.json").get(self.server.server_id, {})
			for key, deals_lists in cities.items():
				region, x, z = key.rsplit("/", 2)
				views[(region, (int(x), int(z)))] = {"neighborDeals": [[bytes.fromhex(deal) for deal in deals_list] for deals_list in deals_lists]}
		except Exception as e:
			show_error(f"Unable to load the deals of your cities.\n\n{e}", no_ui=True)
		return views


	def save_own_city_deals(self) -> None:
		"""
		Keeps the deals of `own_city_views` for the next launch (see `load_own_city_deals`).
		"""

		try:
			path = Path(SC4MP_LAUNCHPATH) / "_Database" / "own_city_deals.json"
			data = load_json(path)
			cities = {}
			for (region, coords), view in self.own_city_views.items():
				if view["neighborDeals"] is not None:
					cities[f"{region}/{coords[0]}/{coords[1]}"] = [[deal.hex() for deal in deals_list] for deals_list in view["neighborDeals"]]
			data[self.server.server_id] = cities
			update_json(path, data)
		except Exception as e:
			show_error(f"Unable to save the deals of your cities.\n\n{e}", no_ui=True)


	def get_city_key(self, city_path: Path):
		"""
		The region (in lower case) and tile of the city in a savegame, or `None` if it can't be read. It keys
		`loaded_hashcodes` instead of the file name, since SC4 renames a city's savegame when it first saves it.
		"""

		try:
			with SC4Savegame(city_path, error_callback=None) as savegame:
				city = savegame.get_SC4ReadRegionalCity()
			return city_path.parent.name.lower(), (city["tileXLocation"], city["tileYLocation"])
		except Exception:
			return None


	def get_city_hashcode(self, city_path: Path) -> str:

		# Only rehash savegames that changed, since reading a savegame while SC4 overwrites it causes "Error saving city"
		stat = city_path.stat()
		key = (stat.st_size, stat.st_mtime_ns)
		cached = self.city_hashcode_cache.get(city_path)
		if cached is None or cached[0] != key:
			cached = (key, md5(city_path))
			self.city_hashcode_cache[city_path] = cached
		return cached[1]


	def filter_bordering_tiles(self, savegames):

		#report("Savegame filter 1", self)

		filtered_savegames = []

		for savegame in savegames:

			add = True

			savegameX = savegame.SC4ReadRegionalCity["tileXLocation"]
			savegameY = savegame.SC4ReadRegionalCity["tileYLocation"]

			savegameSizeX = savegame.SC4ReadRegionalCity["citySizeX"]
			savegameSizeY = savegame.SC4ReadRegionalCity["citySizeY"]

			for neighbor in savegames:

				if neighbor == savegame:
					continue

				neighborX = neighbor.SC4ReadRegionalCity["tileXLocation"]
				neighborY = neighbor.SC4ReadRegionalCity["tileYLocation"]

				neighborSizeX = neighbor.SC4ReadRegionalCity["citySizeX"]
				neighborSizeY = neighbor.SC4ReadRegionalCity["citySizeY"]

				conditionX1 = (neighborX == savegameX - neighborSizeX)
				conditionX2 = (neighborX == savegameX + savegameSizeX)
				conditionY1 = (neighborY == savegameY - neighborSizeY)
				conditionY2 = (neighborY == savegameY + savegameSizeY)

				conditionX = xor(conditionX1, conditionX2) and ((neighborY + neighborSizeY > savegameY) or (neighborY < savegameY + savegameSizeY))
				conditionY = xor(conditionY1, conditionY2) and ((neighborX + neighborSizeX > savegameX) or (neighborX < savegameX + savegameSizeX))

				condition = xor(conditionX, conditionY)

				if not condition:
					add = False

			if add:

				filtered_savegames.append(savegame)

				#report("YES (" + str(savegameX) + ", " + str(savegameY) + ")", self)

			#else:

				#report("NO (" + str(savegameX) + ", " + str(savegameY) + ")", self)

		return filtered_savegames


	def save(self, save_city_paths: list[Path]) -> None:

		# Update overlay
		self.set_overlay_state("saving")

		# Salvage
		salvage_directory = Path(SC4MP_LAUNCHPATH) / "_Salvage" / self.server.server_id / datetime.now().strftime("%Y%m%d%H%M%S")
		salvage_paths = []
		for path in save_city_paths:
			relpath = path.relative_to(Path(SC4MP_LAUNCHPATH) / "Regions")
			filename = salvage_directory / relpath
			directory = filename.parent
			directory.mkdir(exist_ok=True, parents=True)
			shutil.copy(path, filename)
			salvage_paths.append(filename)

		# The salvage copies are what's read, hashed and sent from here on, not the savegames in the region.
		# The game may save again (eg. an autosave) while a big push is under way,
		# and reading a savegame for that long could send half of one save and half of the next,
		# or make SC4 fail to write it ("Error saving city").

		# Verify that all saves come from the same region
		regions = set([save_city_path.parent.name for save_city_path in save_city_paths])
		if len(regions) > 1:
			self.report(self.PREFIX, 'Save push failed! Too many regions.', color="red")
			self.set_overlay_state("not-saved")
			return
		else:
			region = list(regions)[0]

		with self.server.socket() as s:

			# Send save request, with the md5's of the savegames the pushed ones started from (`None` if not known, which the server handles like a push from an older launcher)
			keys = [self.get_city_key(path) for path in salvage_paths]	# the same as the region's savegames', since the copies are in a folder named after the region
			base_hashcodes = self.save_base_hashcodes
			if base_hashcodes is None:
				base_hashcodes = self.loaded_hashcodes	# an older DLL, which doesn't say when the game saves
			s.save(base_hashcodes=[base_hashcodes.get(key) for key in keys])
			pushed_hashcodes = [md5(path) for path in salvage_paths]
			pushed_dates = [self.get_date(path) for path in salvage_paths]

			# Send region name and file sizes
			s.send_json([
				region,
				[os.path.getsize(salvage_path) for salvage_path in salvage_paths]
			])

			# Send file contents
			total_filesize = sum([salvage_path.stat().st_size for salvage_path in salvage_paths])
			filesize_sent = 0
			filesize_reported = None
			for salvage_path in salvage_paths:
				with open(salvage_path, "rb") as file:
					while True:
						data = file.read(SC4MP_BUFFER_SIZE)
						if not data:
							break
						s.sendall(data)
						filesize_sent += len(data)
						if filesize_sent == total_filesize or filesize_reported is None or filesize_sent > filesize_reported + 100000:
							filesize_reported = filesize_sent
							self.report_quietly(f'Saving... ({round(filesize_sent / 1000):,}/{round(total_filesize / 1000):,}KB)')
							self.bridge.progress(f'Saving... ({round(filesize_sent / 1000):,}/{round(total_filesize / 1000):,}KB)')

			# Handle response from server
			response = s.save_result()
			if response == "ok":
				self.report(self.PREFIX, f'Saved successfully at {datetime.now().strftime("%H:%M")}.', color="green") #TODO keep track locally of the client's claims
				with self.hashcodes_lock:
					for key, hashcode in zip(keys, pushed_hashcodes):
						if key is None:
							continue
						self.loaded_hashcodes[key] = hashcode	# what the game has now
						# A server copy the SC4MP DLL hasn't confirmed yet is older than this push,
						# so a late confirmation mustn't make it the base again.
						self.synced_hashcodes.pop(key, None)
						# The game may have started saving again during this push.
						# That save has what was pushed, so its push starts from it,
						# unless the game got a newer server copy in between.
						newer_base_hashcodes = self.save_base_hashcodes
						if newer_base_hashcodes is not None and newer_base_hashcodes is not base_hashcodes and newer_base_hashcodes.get(key) == base_hashcodes.get(key):
							newer_base_hashcodes[key] = hashcode
					# Only forget the snapshot this push used, not a newer one the next push needs
					if self.save_base_hashcodes is base_hashcodes:
						self.save_base_hashcodes = None
				for path, date in zip(save_city_paths, pushed_dates):
					if date is not None:
						self.pushed_dates[path] = date
				self.set_overlay_state("saved")
				shutil.rmtree(salvage_directory) #TODO make configurable
				self.save_offline_regions(save_city_paths)
				self.remember_own_cities(save_city_paths)	# only once the server took them, since then they're the player's

				# The open city is the player's now (eg. one they took over), so it's autosaved from now on
				saved_path = self.bridge.saved_path
				if saved_path and PureWindowsPath(saved_path).name.lower() in [path.name.lower() for path in save_city_paths]:
					self.bridge.autosave(saved_path)
			else:
				self.report(self.PREFIX + "[WARNING] ", f"Save push failed! {response}", color="red")
				self.set_overlay_state("not-saved")


	def save_offline_regions(self, city_paths: list[Path]) -> None:
		"""Updates the local copy of the regions with savegames the player saved or downloaded (see `update_offline_regions`)."""

		if not sc4mp_config["STORAGE"]["offline_regions"]:
			return

		try:
			regions_path = Path(SC4MP_LAUNCHPATH) / "Regions"
			file_table = [(self.cities[path], path.stat().st_size, path.relative_to(regions_path).as_posix()) for path in city_paths]
		except Exception as e:
			print(f"[WARNING] Unable to update the offline regions. {e}")
			return

		update_offline_regions(self.server, file_table)


	def backup_city(self, city_path: Path) -> None:

		region = city_path.parent.name
		city = city_path.name
		backup_directory: Path = Path(SC4MP_LAUNCHPATH) / "SC4MPBackups" / self.server.server_id / region / city
		backup_directory.mkdir(exist_ok=True, parents=True)
		destination = backup_directory / datetime.now().strftime("%Y%m%d%H%M%S")
		shutil.copy(city_path, destination.with_suffix(".sc4"))


	def report(self, prefix, text, color="black"):

		if self.ui != None:
			self.ui.label['text'] = text
			self.ui.label.config(fg=color)
		print(prefix + text)

		# Results (green) are also sent to the game, and failures (red) pop up there, since the player needs to know their city wasn't saved
		if color == "red":
			title, body = self.get_alert(text)
			self.bridge.alert(text, title, body, color=GameBridge.RESULT_COLORS[color])
		elif color == "green":
			self.bridge.notify(text, color=GameBridge.RESULT_COLORS[color])


	def get_alert(self, text: str) -> tuple[str, str]:
		"""Returns the title and text of the dialog the game shows for a failure reported as `text`, saying what happened to the player's city. Every push first copies the cities to the `_Salvage` folder, which is only cleared when the server takes them."""

		if text == "Save push failed! Server unreachable.":
			return "Server unreachable", "Your city failed to save because the server is currently unreachable.\n\nNo progress has been lost. You can continue playing normally. Try saving again once you reconnect to the server.\n\nIf you need to leave the server, you can also salvage your save when you rejoin by importing the city."
		if text == "Save push failed! Unexpected client-side error.":
			return "Save failed", "Something went wrong sending your city to the server.\nIt's still saved on your computer, so save again to retry."
		if text == "Save push failed! Too many regions.":
			return "Save failed", "Cities from more than one region were saved at once, which the server doesn't take.\nA copy of them is kept in SC4MP's _Salvage folder."
		if text.startswith("Save push failed! "):
			return "Save failed", text[len('Save push failed! '):]	# as the server said it
		return "SC4MP", text


	def report_quietly(self, text):

		if self.ui != None:
			self.ui.label['text'] = text


	def set_overlay_state(self, state):
		self.overlay_state = state
		if self.overlay_ui is not None:
			self.overlay_ui.set_state(state)
		self.bridge.status(state)	# the save status in the game's chat panel too


	def get_status(self):
		"""Returns the save status shown in the game monitor, the game overlay and the game's chat panel, to show again with `set_status`."""

		label = None
		if self.ui is not None:
			label = (self.ui.label['text'], self.ui.label['fg'])
		return label, self.overlay_state, self.bridge.last_status


	def set_status(self, status):
		"""Shows a save status from `get_status` again, as it was (eg. "Saved" with the time it was saved)."""

		label, overlay_state, bridge_status = status
		if label is not None and self.ui is not None:
			self.ui.label['text'] = label[0]
			self.ui.label.config(fg=label[1])
		self.overlay_state = overlay_state
		if overlay_state is not None and self.overlay_ui is not None:
			self.overlay_ui.set_state(overlay_state)
		if bridge_status is not None:
			with self.bridge._send_lock:
				self.bridge.last_status = bridge_status
			self.bridge.send(bridge_status)


	def set_connected_state(self):

		if self.guest:
			self.bridge.status("guest")
		else:
			self.bridge.status("connected")


class EventListener(th.Thread):


	MAX_EVENTS = 10000	# more than a server's chat history
	RETRY_DELAY = 5			# seconds to wait before reconnecting
	MAX_RETRY_DELAY = 300	# the delay doubles up to this while reconnecting fails (eg. servers without the `Subscr` command)


	def __init__(self, server):

		super().__init__(daemon=True)

		self.server: Server = server

		self._socket = None

		self._events: list[dict] = []
		self._lock = th.Lock()

		self._stopping = th.Event()


	def run(self):

		try:

			set_thread_name("EvntThread", enumerate=False)

			delay = self.RETRY_DELAY

			while not self._stopping.is_set():
				try:
					if not self._connected():
						self._connect()
						delay = self.RETRY_DELAY
					events = self._socket.events()
					with self._lock:
						for event in events:
							if not isinstance(event, dict):
								continue	# malformed
							self._events.append(event)
							while len(self._events) > self.MAX_EVENTS:
								self._events.pop(0)
				except NetworkException:	# includes timeouts, since the server sends events (or an empty list) every 5 seconds
					self._disconnect()
					self._stopping.wait(delay)
					delay = min(delay * 2, self.MAX_RETRY_DELAY)
				except Exception as e:
					show_error(f"An unexpected error occurred in the event listener.\n\n{e}", no_ui=True)
					self._disconnect()
					self._stopping.wait(delay)
					delay = min(delay * 2, self.MAX_RETRY_DELAY)

		except Exception as e:

			show_error(f"An unexpected error occurred in the event listener thread.\n\n{e}", no_ui=True)	# never show a popup because of an event

		finally:

			self._disconnect()


	def _connect(self):

		self._socket = self.server.socket()
		self._socket.subscribe()

		# Events may have been missed while not subscribed
		with self._lock:
			self._events.append({'event': 'subscribed'})


	def _connected(self):

		return self._socket is not None


	def connected(self):
		"""Whether the listener is subscribed to the server (the server sends something every 5 seconds, so a lost connection is noticed within the socket's timeout)."""

		return self._connected()


	def _disconnect(self):

		if self._connected():
			self._socket.close()

		self._socket = None


	def stop(self):

		self._stopping.set()
		self._disconnect()


	def pop(self, target_event_type=None) -> tuple[str, dict] | None:
		"""Returns the oldest event of the given type (or one of the given types, if a tuple), or any type if `None`."""

		if isinstance(target_event_type, str):
			target_event_type = (target_event_type,)

		with self._lock:
			for index in range(len(self._events)):
				event: dict = self._events[index]
				event_type: str = event.get('event') or ''
				if not target_event_type or event_type in target_event_type:
					self._events.pop(index)
					return event_type, event

		return None


class GameBridge(th.Thread):
	"""Talks to the SC4MP DLL (`sc4mp.dll`) running inside SimCity 4.

	The DLL connects to the port passed in the `SC4MP_BRIDGE_PORT` environment variable, and both sides send JSON objects, one per line, each with a `type`. The DLL reports what happens in game (eg. `saved`) and sends chat messages typed in its chat panel or with the `say` cheat code, and the launcher sends back `notify` (chat, with the player's `name`, its `color` as [red, green, blue] and `self` on the player's own, and save results, shown in the chat panel in their `color` if they have one), `alert` (shown in a dialog, with a `title` and `body`, and put in chat, in its `color` if it has one), `status` (the save status, shown in the chat panel's title bar), `progress` (how far a save push is, shown as the chat panel's last line until it's cleared), `server` (the server's name, the chat panel's title), `guard` (the open city belongs to another mayor, shown as a warning with a button to go back to the region), `claims_reset` and `claim` (every city that belongs to another mayor, with its savegame's `path`, its `owner` and `city`, so the warning shows the moment one opens) and `takeover` (the player is taking over the open city, saved at `path`, which the DLL gives the player's `mayor` name).

	The game starts after the player joins, so when the DLL connects it's sent the server's name, the last status and the last few lines again, with `history` set, to fill its chat panel.

	Everything keeps working without the DLL (eg. when the game is started through Steam), since the game monitor still watches the savegame files.
	"""


	MAX_LINE_LENGTH = 65536

	# How long a push of the claims waits for more to be asked for, which it then covers
	CLAIMS_DELAY = 2

	# As many rows as the DLL's chat panel keeps to scroll back through (kMaxLines), so joining fills its history
	RECENT_LINES = 200

	# The colors of save results in the game's chat, the DLL's green and red status icons' (GREEN and RED in its tools/make-ui-images.py)
	RESULT_COLORS = {"green": "#2ea043", "red": "#ce3434"}

	# The states the DLL has icons for, with the labels it shows for them
	STATUS_STATES = ("saving", "saved", "failed", "not_saved", "connected", "disconnected", "refreshing", "refreshed", "guest")
	STATUS_TEXTS = {
		"saving": "Saving...",
		"saved": "Saved",
		"not_saved": "Not saved",
		"failed": "Save failed",
		"connected": "Connected",
		"disconnected": "Disconnected",
		"refreshing": "Refreshing...",
		"refreshed": "Refreshed",
		"guest": "Guest",
	}


	def __init__(self, game_monitor):

		super().__init__(daemon=True)

		self.game_monitor: GameMonitor = game_monitor

		# Only accept connections from this computer, on any free port
		self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
		self.listener.bind(("127.0.0.1", 0))
		self.listener.listen(1)
		self.listener.settimeout(1)	# so `stop()` is noticed while waiting
		self.port = self.listener.getsockname()[1]

		self._socket = None
		self._send_lock = th.Lock()
		self._claims_lock = th.Lock()	# so two pushes of the claims don't interleave
		self._claims_pending_lock = th.Lock()
		self._claims_pending = False	# a push of the claims is about to start, which covers more asked for meanwhile
		self._stopping = th.Event()

		# Set when the game finishes saving a city, so the game monitor checks the savegames right away
		self.saved = th.Event()

		# Whether the game is writing a save right now (between `pre_save` and `saved`)
		self.saving = False

		# The savegame the game last saved, if the DLL says (older DLLs don't)
		self.saved_path = None

		# The city open in game, or `None` in the region view
		self.city = None
		self.open_city_path = None	# the savegame of the city open in game, as the SC4MP DLL reported it

		# The last lines for the game, including the ones from before it connected, to send again when it connects
		self.recent = deque(maxlen=self.RECENT_LINES)

		# The last save status, also sent again when the game connects
		self.last_status = None

		# Whether the last save failed (see `status`)
		self.save_failed = False


	def run(self):

		try:

			set_thread_name("BrdgThread", enumerate=False)

			print(f"- waiting for the SC4MP DLL on port {self.port}")

			while not self._stopping.is_set():

				try:
					connection, _ = self.listener.accept()
				except socket.timeout:
					continue
				except OSError:
					break	# stopped

				connection.settimeout(None)

				with self._send_lock:
					self._socket = connection

				try:
					self.receive(connection)
				except OSError as e:
					print(f"[WARNING] Lost the connection to the SC4MP DLL. {e}")
				finally:
					with self._send_lock:
						self._socket = None
					connection.close()
					self.saving = False	# a save that was in progress won't be reported anymore
					print("- the SC4MP DLL disconnected")

		except Exception as e:

			show_error(f"An unexpected error occurred in the SC4MP DLL bridge.\n\n{e}", no_ui=True)


	def receive(self, connection):

		with connection.makefile("rb") as file:
			while True:

				line = file.readline(self.MAX_LINE_LENGTH)
				if not line:
					return	# the game closed

				try:
					message = json.loads(line.decode("utf-8", errors="replace"))
				except ValueError:
					print(f"[WARNING] Ignored a message from the SC4MP DLL that isn't JSON: {line[:200]}")
					continue

				if not isinstance(message, dict):
					continue

				# A bad message is logged, never shown as an error
				try:
					self.handle(message)
				except Exception as e:
					show_error(f"Unable to handle a message from the SC4MP DLL.\n\n{e}", no_ui=True)


	def handle(self, message: dict) -> None:

		def text(key):
			value = message.get(key)
			if isinstance(value, str):
				return value
			return ""

		message_type = text('type')
		name = text('name')

		if message_type == 'hello':
			print(f"- the SC4MP DLL {text('version')} connected")
			self.send_recent()
			self.push_claims()

		elif message_type == 'region_loaded':
			print(f'- the game loaded the region "{name}"')
			self.city = None
			self.open_city_path = None
			self.game_monitor.show_city(None)
			self.push_claims()

		elif message_type == 'city_loaded':
			print(f'- the game loaded the city "{name}"')
			self.city = name
			self.open_city_path = text('path') or None
			self.game_monitor.show_city(name)
			# On its own, so the warnings below still come if the savegame can't be read
			try:
				self.game_monitor.set_loaded_hashcode(text('path'))
			except Exception as e:
				show_error(f"Unable to read the savegame the game loaded.\n\n{e}", no_ui=True)
			self.game_monitor.live_deals.clear()	# they were the city open before
			self.game_monitor.sent_synced_hashcode = None	# so the same server copy can be confirmed again if the city gets it once more (eg. after reloading it)
			self.game_monitor.loaded_city_path = text('path') or None	# the game monitor tells the player what the neighbours did since the city was saved
			self.guard(text('path'), name)

		elif message_type == 'city_established':
			print(f'- the player established the city "{name}"')
			self.city = name
			self.game_monitor.show_city(name)
			self.claim_established(text('path'), name)

		elif message_type == 'city_exited':
			print(f'- the game is exiting the city "{name}"')
			self.city = None
			self.open_city_path = None
			self.game_monitor.open_city_key = None
			self.game_monitor.live_deals.clear()	# they were this city's, which is closed now
			self.game_monitor.show_city(None)

		elif message_type == 'pre_save':
			print(f'- the game is saving "{name}"')
			self.saved_path = None
			self.saving = True
			self.game_monitor.start_saving()

		elif message_type == 'saved':
			self.saved_path = text('path') or None
			if self.saved_path:
				self.open_city_path = self.saved_path	# SC4 renames a city's savegame when it first saves it
				self.game_monitor.update_open_city_key(self.saved_path)
			print(f'- the game saved "{name}" ({self.saved_path})')
			self.saving = False
			self.saved.set()

		elif message_type == 'synced':
			self.game_monitor.confirm_synced(text('hashcode'))

		elif message_type == 'chat':
			self.chat(text('message').strip())

		elif message_type == 'command':
			self.command(text('command').strip())

		else:
			print(f'[WARNING] Ignored a message from the SC4MP DLL with type "{message_type}"')


	def chat(self, message: str) -> None:
		"""Sends a chat message typed in game, in the background so the bridge keeps reading."""

		if not message:
			return

		def send():
			try:
				self.game_monitor.send_chat(message)
			except Exception as e:
				show_error(e, no_ui=True)
				self.notify(f"Your message wasn't sent. {e}")	# in the chat, where the player is looking, rather than a dialog

		th.Thread(target=send, daemon=True).start()


	def command(self, command: str) -> None:
		"""Answers a `sc4mp <command>` cheat code."""

		print(f'- the player ran "sc4mp {command}" in game')

		if command == 'status':
			lines = [f"Server: {self.game_monitor.server.server_name}"]
			if self.game_monitor.ping is None:
				lines.append("Disconnected")
			else:
				lines.append(f"Ping: {self.game_monitor.ping}ms")
			if self.city:
				lines.append(f"City: {self.city}")
			if self.game_monitor.ui is not None:
				lines.append(f"Status: {self.game_monitor.ui.label['text']}")
			self.alert("\n".join(lines))
		elif command == 'help':
			self.alert("Press Enter in game to chat. Messages starting with / run these commands, eg. /status.\n\nSC4MP cheat codes:\n\nsay <message>: send a chat message\nsc4mp status: show the server and save status")
		else:
			self.alert(f'Unknown command "{command}". Type "sc4mp help" for help.')


	def push_claims(self) -> None:
		"""Sends the DLL the cities that belong to other mayors (see `GameMonitor.get_claims`), so it warns the moment one opens, before the game asks to reconcile the edges. A `claims_reset` is followed by one `claim` per city, since the DLL reads only flat JSON objects. In the background, since it asks the server. `guard` still checks each city as it opens, for claims made since."""

		# Pushes asked for close together (eg. when the DLL connects and then loads a region) are done once
		with self._claims_pending_lock:
			if self._claims_pending:
				return
			self._claims_pending = True

		def push():
			time.sleep(self.CLAIMS_DELAY)
			with self._claims_lock:
				with self._claims_pending_lock:
					self._claims_pending = False
				try:
					claims = self.game_monitor.get_claims()
				except Exception as e:
					show_error(f"Unable to list the cities that belong to other mayors.\n\n{e}", no_ui=True)
					return
				self.send({'type': 'claims_reset'})
				for claim in claims:
					self.send(dict(claim, type='claim'))
			print(f"- sent the DLL {len(claims)} cities that belong to other mayors")

		th.Thread(target=push, daemon=True).start()


	def guard(self, path: str, name: str) -> None:
		"""Warns the player in game if the city they opened (saved at `path`) belongs to another mayor, so they know before playing that their saves won't be kept. Checked in the background, since it asks the server, so the bridge keeps reading.

		If instead the player is taking the city over (see `GameMonitor.is_takeover`), the DLL is sent a `takeover` with the player's `mayor` name, which it gives the city, so the next save has it."""

		if not path:
			return	# an older DLL, which doesn't send the savegame's path

		def check():
			try:
				entry = self.game_monitor.get_city_entry(path)
				owner = self.game_monitor.get_tile_owner(entry)
			except Exception as e:
				show_error(f"Unable to check who owns the city the game opened.\n\n{e}", no_ui=True)
				return
			if owner is None:
				try:
					limit_reached = self.game_monitor.is_claim_limit_reached(path, entry)
				except Exception as e:
					show_error(f"Unable to check the claim limit of the city the game opened.\n\n{e}", no_ui=True)
					limit_reached = False
				if self.game_monitor.is_takeover(entry):
					self.take_over(path, name, entry["mayor_name"])
					if limit_reached:
						self.warn_claim_limit(name)	# not asked to claim it, since the save would be refused
					else:
						self.ask_to_claim(path, name, entry)
				elif entry and self.game_monitor.is_own(entry.get("owner")):
					self.autosave(path)	# the player's own city
				elif limit_reached:
					self.warn_claim_limit(name)
				return
			print(f'- "{name}" belongs to {owner}, warning the player')
			self.send({'type': 'guard', 'owner': owner, 'city': name, 'path': path})	# only the warning, not a line in chat too

		th.Thread(target=check, daemon=True).start()


	def autosave(self, path: str, now: bool = False) -> None:
		"""
		Has the DLL save the open city (saved at `path`), which is the player's, every so often without the save dialog, if
		the player wants it to (see the `autosave` setting), and right away with `now`. The saves are pushed like any
		other.
		"""

		if not path or not sc4mp_config["GENERAL"]["autosave"] or self.game_monitor.guest:
			return
		print(f'- autosaving "{PureWindowsPath(path).name}" every {sc4mp_config["GENERAL"]["autosave_interval"]} minutes')
		self.send({'type': 'autosave', 'path': path, 'minutes': max(int(sc4mp_config["GENERAL"]["autosave_interval"]), 1), 'now': now})


	def ask_to_claim(self, path: str, name: str, entry: dict) -> None:
		"""
		Has the DLL ask the player whether to claim the city they opened (saved at `path`), which another mayor founded
		(its `entry` in the region's database) and whose claim expired or who never claimed it. If they do, the DLL saves
		it right away, so it's claimed without saving by hand, and then autosaves it (see `autosave`).
		"""

		if entry.get("owner") is None:
			text = f"{name} isn't claimed by anyone."
		else:
			text = f"Mayor {entry['mayor_name']}'s claim on {name} has expired."
		text += " Claim it to make it yours."
		minutes = 0
		if sc4mp_config["GENERAL"]["autosave"]:
			minutes = max(int(sc4mp_config["GENERAL"]["autosave_interval"]), 1)

		print(f'- asking the player whether to claim "{name}"')
		self.send({'type': 'claim_prompt', 'path': path, 'title': "Abandoned city", 'text': text, 'minutes': minutes})


	def claim_established(self, path: str, name: str) -> None:
		"""
		Saves a city the player just established (saved at `path`) right away, so it's claimed without saving by hand, then
		autosaves it (see `autosave`). Not one another mayor has claimed, nor one in a region where the player is at the
		claim limit, since the server would refuse every save. Checked in the background, since it asks the server.
		"""

		if not path:
			return	# an older DLL, which doesn't send the savegame's path

		def limit_reached(entry):
			try:
				return self.game_monitor.is_claim_limit_reached(path, entry)
			except Exception as e:
				show_error(f"Unable to check the claim limit of the city the player established.\n\n{e}", no_ui=True)
				return False	# like `guard`, so a failed check doesn't keep the player's city from being claimed

		def check():

			# A city established on a tile that had no savegame (eg. in a region without placeholder cities) has none until it's first saved. Then no other mayor can have claimed it
			if not (Path(SC4MP_LAUNCHPATH) / "Regions" / PureWindowsPath(path).parent.name / PureWindowsPath(path).name).exists():
				if not limit_reached(None):
					self.autosave(path, now=True)
				return

			try:
				entry = self.game_monitor.get_city_entry(path)
				owner = self.game_monitor.get_tile_owner(entry)
			except Exception as e:
				show_error(f"Unable to check who owns the city the player established.\n\n{e}", no_ui=True)
				return
			if owner is None and not limit_reached(entry):
				self.autosave(path, now=True)

		th.Thread(target=check, daemon=True).start()


	def warn_claim_limit(self, name: str) -> None:
		"""
		Tells the player in game that they're at the region's claim limit, so the city they opened (`name`), which isn't theirs, won't be saved to the server if they found or take over a city there.
		"""

		max_region_claims = self.game_monitor.server.max_region_claims
		cities = "1 city"
		if max_region_claims != 1:
			cities = f"{max_region_claims} cities"
		print(f'- the player is at the claim limit, warning them about "{name}"')
		self.alert(f"You've reached this region's claim limit ({cities}), so a city you found here won't be saved to the server.", title="Claim Limit Reached", body=f"You already have {cities} in this region, which is as many as this server allows.\nA city you found or take over here won't be saved to the server.")


	def take_over(self, path: str, name: str, old_mayor_name: str) -> None:
		"""Has the DLL give the city the player is taking over (saved at `path`) the player's mayor name instead of `old_mayor_name`."""

		try:
			mayor_name = self.game_monitor.get_mayor_name()
		except Exception as e:
			show_error(f"Unable to find the player's mayor name.\n\n{e}", no_ui=True)
			return

		if not mayor_name:
			print(f'- taking over "{name}" from {old_mayor_name}, but its mayor name is kept, since the player has no city on this server and SimCity 4.cfg has no mayor name')
			return
		if mayor_name == old_mayor_name:
			return	# eg. both are SC4's default, "Defacto"

		print(f'- taking over "{name}" from {old_mayor_name}, setting its mayor name to {mayor_name}')
		self.send({'type': 'takeover', 'path': path, 'mayor': mayor_name})


	def neighbor_connections(self, coords: tuple, title: str, text: str, advisor: str, mayor: str, city: str, networks: str, cell_x: int, cell_z: int, loaded: bool = False) -> None:
		"""
		Tells the game that a neighbour built new connections to the open city, so the SC4MP DLL builds the open city's end of them.

		- `coords`: the neighbour's tile
		- `advisor`: who tells the player: "road", "highway", "rail", "subway", "monorail", "power", "water",
		  or "transportation" for other networks. Sent once per advisor.
		- `mayor`, `city`: the neighbour's mayor and city
		- `networks`: what they built (eg. "a road")
		- `cell_x`, `cell_z`: the open city's cell where one of them comes in, which the advice links to
		- `text`: the line for chat, only with the first advisor
		- `title`: the title of the notice that shows `text` if the advisor can't say it
		- `loaded`: the city was loaded with them, so they're already built and only the advisor speaks
		"""

		if not self.open_city_path:
			return
		self.send({'type': 'neighbor_connections', 'path': self.open_city_path, 'x': coords[0], 'z': coords[1], 'title': title, 'text': text, 'advisor': advisor, 'mayor': mayor, 'city': city, 'networks': networks, 'cell_x': cell_x, 'cell_z': cell_z, 'loaded': loaded})


	def neighbor_connections_removed(self, coords: tuple, text: str, connections: list[tuple[int, int, int]]) -> None:
		"""
		Tells the game that the open city's neighbour at `coords` removed its end of `connections` to it, as the open
		city's own end of them (`(type, x, z)`), so the SC4MP DLL removes them, then shows `text` in chat.
		"""

		if not self.open_city_path:
			return
		self.send({'type': 'neighbor_connections_removed', 'path': self.open_city_path, 'x': coords[0], 'z': coords[1], 'text': text, 'connections': ";".join(f"{connection_type},{x},{z}" for connection_type, x, z in connections)})


	def synced(self, hashcode: str) -> None:
		"""
		Asks the SC4MP DLL to answer once the game has what was sent before (see `GameMonitor.confirm_synced`).
		"""

		self.send({'type': 'synced', 'hashcode': hashcode})


	def neighbor_saved(self, region: str, coords: tuple) -> None:
		"""
		Tells the game that the savegame of the city at `coords` in `region` was replaced, if a city in that region is
		open, so the SC4MP DLL reloads it and the open city sees what changed there (eg. power to spare for a deal)
		straight away.
		"""

		if not self.open_city_path or PureWindowsPath(self.open_city_path).parent.name.lower() != region.lower():
			return
		self.send({'type': 'neighbor_saved', 'path': self.open_city_path, 'x': coords[0], 'z': coords[1]})


	def neighbor_deals(self, coords: tuple, title: str, text: str, mayor: str, city: str, added: list[int], removed: list[int], added_text: str, removed_text: str, city_coords: tuple, city_size: int, neighbor_size: int, loaded: bool = False) -> None:
		"""
		Tells the game that a neighbour made new deals with the open city or cancelled some, so the SC4MP DLL adds or cancels them.

		- `coords`: the neighbour's tile
		- `added`, `removed`: the types of the new and cancelled deals, from the open city's side
		- `mayor`, `city`: the neighbour's mayor and city, whom the utilities advisor names
		- `added_text`, `removed_text`: what the advisor says they offered, or called off
		- `city_coords`, `city_size`, `neighbor_size`: the open city's tile, and both cities' sizes in tiles
		- `text`: the line for chat
		- `title`: the title of the notice that shows `text` if the advisor can't say it
		- `loaded`: the city was loaded with them, so the game already has them and only the advisor speaks
		"""

		if not self.open_city_path:
			return
		self.send({'type': 'neighbor_deals', 'path': self.open_city_path, 'x': coords[0], 'z': coords[1], 'title': title, 'text': text, 'mayor': mayor, 'city': city, 'added': ",".join(f"{deal_type:08x}" for deal_type in added), 'removed': ",".join(f"{deal_type:08x}" for deal_type in removed), 'added_text': added_text, 'removed_text': removed_text, 'city_x': city_coords[0], 'city_z': city_coords[1], 'city_size': city_size, 'neighbor_size': neighbor_size, 'loaded': loaded})


	def notify(self, text: str, history: bool = False, name: Optional[str] = None, color: Optional[str] = None, own: bool = False, time: Optional[float] = None) -> None:
		"""Sends a chat message or save result to the game, and keeps it to send again when the game connects. A save result can have a `color` (see `RESULT_COLORS`), which the game shows it in. `history` marks old lines (eg. chat from before the player joined), which the game doesn't count as new. Chat comes with the player's `name`, which starts `text`, and its `color` in the Chat tab (eg. "#2e7d32"), so the game shows the name in the same color. `own` marks the player's own messages (sent as `self`), whose name the game follows with "(You)". `time` is when a chat message was sent (seconds since the epoch), so the game shows which day it's from."""

		message = {'type': 'notify', 'text': text}
		if name is not None:
			message['name'] = name
		if color is not None:
			message['color'] = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
		if own:
			message['self'] = True
		if time is not None:
			message['time'] = int(time)

		with self._send_lock:
			self.recent.append(message)

		if history:
			message = dict(message, history=True)
		self.send(message)


	def status(self, state: str) -> None:
		"""Sends the save status (a game overlay state, or one of `STATUS_STATES`) and a short label for it (eg. "Saved 13:01") to the game, which shows them in the chat panel's title bar."""

		# The game overlay calls a failed save "not-saved", which the game shows in red
		if state == "not-saved":
			state = "failed"

		# A failed save stays shown, so the player knows their city isn't on the server, until the server is reconnected or a save gets through
		if state == "failed":
			self.save_failed = True
		elif state in ("saved", "connected", "guest"):
			self.save_failed = False
		elif self.save_failed and state != "saving":
			state = "failed"

		text = self.STATUS_TEXTS.get(state, "")
		if state in ("saved", "refreshed"):
			text = f"{text} {datetime.now().strftime('%H:%M')}"

		message = {'type': 'status', 'state': state, 'text': text}
		with self._send_lock:
			self.last_status = message
		self.send(message)


	def progress(self, text: str) -> None:
		"""Sends how far a save push is (eg. "Saving... (120/3,456KB)") to the game, which shows it as the chat panel's last line, replacing the one before, without keeping it in the chat. An empty `text` clears it. Older DLLs ignore it."""

		self.send({'type': 'progress', 'text': text})


	def refresh(self, text: str, percent: int = -1) -> None:
		"""
		Sends how far the region refresh is (eg. "Refreshing regions... (42%)", and `percent` from 0 to 100, or -1 when it
		can't tell yet) to the game, which shows it in a notice like the refresh window, in the game instead of over it. An
		empty `text` removes it. Older DLLs ignore it.
		"""

		self.send({'type': 'refresh', 'text': text, 'percent': percent})


	def send_recent(self) -> None:
		"""Sends the server's name, the last status and the last lines again, eg. when the game connects. The lines are marked as history so they aren't shown as new."""

		server = getattr(self.game_monitor, 'server', None)
		if server is not None:
			self.send({'type': 'server', 'name': server.server_name})

		with self._send_lock:
			messages = list(self.recent)
			last_status = self.last_status
		if last_status is not None:
			self.send(last_status)
		for message in messages:
			self.send(dict(message, history=True))


	def alert(self, text: str, title: Optional[str] = None, body: Optional[str] = None, color: Optional[str] = None) -> None:
		"""Sends something the player needs to see to the game, which shows it in a dialog with `title` and `body` (lines separated by "\\n"), and puts `text` in chat, in `color` if given (eg. "#ce3434"). Older DLLs show `text` in a message box."""

		message = {'type': 'alert', 'text': text}
		if title is not None:
			message['title'] = title
		if body is not None:
			message['body'] = body
		if color is not None:
			message['color'] = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
		self.send(message)


	def connected(self) -> bool:
		"""Whether the SC4MP DLL is connected."""

		with self._send_lock:
			return self._socket is not None


	def send(self, message: dict) -> None:

		with self._send_lock:
			if self._socket is None:
				return	# the DLL isn't connected, so there's no one to tell
			try:
				self._socket.sendall((json.dumps(message) + "\n").encode())
			except OSError as e:
				print(f"[WARNING] Unable to send a message to the SC4MP DLL. {e}")


	def stop(self):

		self._stopping.set()
		self.listener.close()
		with self._send_lock:
			if self._socket is not None:
				try:
					self._socket.shutdown(socket.SHUT_RDWR)	# wakes up `receive()`
				except OSError:
					pass


class GameLauncher(th.Thread):



	def __init__(self, bridge_port=None):
		
		super().__init__()

		global sc4mp_game_launcher
		sc4mp_game_launcher = self

		self.bridge_port = bridge_port

		self.game_running = True
		self.setDaemon(True)


	def run(self):

		try:

			set_thread_name("GlThread", enumerate=False)

			start_sc4(self.bridge_port)

		except Exception as e:

			show_error(f"An unexpected error occurred while launching SimCity 4.\n\n{e}")

		finally:

			self.game_running = False

			global sc4mp_current_server
			sc4mp_current_server = None


class RegionsRefresher(th.Thread):


	RETRY_DELAY = 5	# seconds to wait before trying again when refreshing fails


	def __init__(self, ui, server, bridge=None):

		th.Thread.__init__(self)

		self.ui = ui
		self.server = server
		self.bridge = bridge	# when given, the progress is also sent to the game, which shows it in a notice
		self.bridge_percent = -1	# how far the game's notice was last told the refresh is (-1 before it's known)

		self.setDaemon(True)


	def run(self):

		# The game monitor also runs this on its own thread (eg. while the game is open),
		# so that thread gets its name back after, or the log would show its lines as the refresher's
		previous_thread_name = th.current_thread().name
		try:
			self.refresh_regions()
		finally:
			th.current_thread().name = previous_thread_name


	def refresh_regions(self):


		while sc4mp_game_launcher.game_running:

			try:

				set_thread_name("RrThread", enumerate=False)

				# Report
				self.report("", "Refreshing regions...")

				# Set destination
				destination = Path(SC4MP_LAUNCHPATH) / "Regions"

				# Purge the region directories
				for region in self.server.regions:
					purge_directory(region)

				# Receive file table
				with self.server.socket() as s:
					file_table = s.regions_table()

				# For the local copy of the regions (see `update_offline_regions`)
				regions_file_table = file_table

				# Get total download size
				size = sum([entry[1] for entry in file_table])

				# Total size downloaded
				size_downloaded = 0

				# Download percent
				percent = 0

				# Set loading bar at 0%
				self.report_progress("Refreshing regions... (0%)", 0, 100)

				# Prune file table as necessary
				ft = []
				for entry in file_table:

					# Get necessary values from entry
					checksum = sanitize_directory_name(entry[0])
					filesize = entry[1]
					relpath = Path(entry[2])

					# Get path of cached file
					t = Path(SC4MP_LAUNCHPATH) / "_Cache" / checksum

					# Use the cached file if it exists and has the same size, otherwise append the entry to the new file table
					if t.exists() and t.stat().st_size == filesize:

						# Report
						print(f'- using cached "{checksum}"')

						# Set the destination
						d = sanitize_relpath(Path(destination), relpath)

						# Display current file in UI
						try:
							self.ui.progress_label["text"] = d.name #.relative_to(destination)
							self.ui.duration_label["text"] = f"Cache {SC4MP_ARROW} SC4" #"(cached)"
						except Exception:
							pass

						# Create the destination directory if necessary
						d.parent.mkdir(parents=True, exist_ok=True)

						# Delete the destination file if it exists
						d.unlink(missing_ok=True)

						# Copy the cached file to the destination
						shutil.copy(t, d)

						# Update progress bar
						size_downloaded += filesize
						old_percent = percent
						percent = math.floor(100 * (size_downloaded / (size + 1)))
						if percent > old_percent:
							self.report_progress(f"Refreshing regions... ({percent}%)", percent, 100)

					else:

						# Append to new file table
						ft.append(entry)

				file_table = ft


				# Measure the cache once, rather than before every file, since it can hold thousands of files
				cache_directory = Path(SC4MP_LAUNCHPATH) / "_Cache"
				cache_size = directory_size(cache_directory)

				# Receive files
				with self.server.socket() as s:

					for entry in s.regions_data(file_table):

						# Get necessary values from entry
						checksum = sanitize_directory_name(entry[0])
						filesize = entry[1]
						relpath = Path(entry[2])
						chunks = entry[3]

						# Report
						print(f'- caching "{checksum}"...')

						# Set the destination
						d = sanitize_relpath(Path(destination), relpath)

						# Display current file in UI
						try:
							self.ui.progress_label["text"] = d.name #.relative_to(destination)
							self.ui.duration_label["text"] = f"Server {SC4MP_ARROW} SC4" #"(downloading)"
						except Exception:
							pass

						# Set path of cached file
						t = Path(SC4MP_LAUNCHPATH) / "_Cache" / checksum

						# Create the destination directory if necessary
						d.parent.mkdir(parents=True, exist_ok=True)

						# Delete the destination file if it exists
						d.unlink(missing_ok=True)

						# Delete the cache file if it exists
						if t.exists():
							cache_size -= t.stat().st_size
						t.unlink(missing_ok=True)

						# Delete cache files if cache too large to accomadate the new cache file
						while any(cache_directory.iterdir()) and cache_size > (1000000 * int(sc4mp_config["STORAGE"]["cache_size"])) - filesize:
							random_cache = random.choice(list(cache_directory.iterdir()))
							cache_size -= random_cache.stat().st_size
							random_cache.unlink()
						cache_size += filesize

						# Receive the file. Write to both the destination and cache
						filesize_read = 0
						with d.open("wb") as dest, t.with_name(t.name + ".tmp").open("wb") as cache:
							for chunk in chunks:
								for file in [dest, cache]:
									file.write(chunk)
								filesize_read += len(chunk)
								size_downloaded += len(chunk)
								old_percent = percent
								percent = math.floor(100 * (size_downloaded / (size + 1)))
								if percent > old_percent:
									self.report_progress(f"Refreshing regions... ({percent}%)", percent, 100)
						t.with_name(t.name + ".tmp").replace(t)	# only cache the file once its checksum has been verified

				self.report_progress("Refreshing regions... (100%)", 100, 100)

				# Report
				self.report("", "Refreshing regions...")

				# Before the region configs are changed
				update_offline_regions(self.server, regions_file_table, complete=True)

				# Prep region configs
				for region in self.server.regions:
					prep_region_config(region / "region.ini")

				# Report
				self.report("", "Done.")

				break

			except Exception as e:

				#if self.ui != None:
				#	self.ui.withdraw()

				show_error("An error occurred while refreshing regions.\n\n" + str(e), no_ui=True)

				time.sleep(self.RETRY_DELAY)	# so a server that can't be reached isn't asked again and again without a pause


	def report(self, prefix, text):

		if self.ui != None:
			self.ui.label['text'] = text
			self.ui.progress_bar.start(2)
			self.ui.progress_bar['mode'] = "indeterminate"
			self.ui.progress_bar['maximum'] = 100
		# The game's bar stays where it was, so it doesn't drop back to nothing while the refresh finishes after 100%
		if self.bridge is not None:
			self.bridge.refresh(text, self.bridge_percent)
		print(prefix + text)
		#time.sleep(1) # for testing


	def report_progress(self, text, value, maximum):

		if self.ui != None:
			self.ui.label['text'] = text
			self.ui.progress_bar.stop()
			self.ui.progress_bar['mode'] = "determinate"
			self.ui.progress_bar['value'] = value
			self.ui.progress_bar['maximum'] = maximum
		if self.bridge is not None:
			self.bridge_percent = round(100 * value / maximum)
			self.bridge.refresh(text, self.bridge_percent)
		print(text)


class DatabaseManager(th.Thread, Database):


	def __init__(self, filename: Path):

		th.Thread.__init__(self)
		Database.__init__(self, filename)

		self.end = False


	def run(self):

		try:

			set_thread_name("DbThread")

			while not self.end:
				try:
					time.sleep(SC4MP_DELAY)
					self.update_json()
				except Exception as e:
					show_error(f"An unexpected error occurred in the database thread.\n\n{e}")

		except Exception as e:

			fatal_error()


# User Interfaces

class UI(tk.Tk):



	def __init__(self):



		# Init

		super().__init__()


		# Exceptions

		self.report_callback_exception = self.show_error


		# Title

		self.title(SC4MP_TITLE)


		# Icon

		self.iconphoto(True, tk.PhotoImage(file=SC4MP_ICON))


		# Geometry

		self.geometry("800x600")
		self.minsize(800, 600)
		self.maxsize(800, 600)
		self.grid()
		self.lift()
		center_window(self)


		# Key bindings

		self.bind("<F1>", lambda event:self.direct_connect())
		self.bind("<F2>", lambda event:self.refresh())
		# self.bind("<F3>", lambda event:self.host())
		self.bind("<F5>", lambda event:self.general_settings())
		self.bind("<F6>", lambda event:self.storage_settings())
		self.bind("<F7>", lambda event:self.SC4_settings())


		# Menu

		menu = Menu(self)

		launcher = Menu(menu, tearoff=0)
		settings_submenu = Menu(menu, tearoff=0)
		settings_submenu.add_command(label="General...", accelerator="F5", command=self.general_settings)
		settings_submenu.add_command(label="Storage...", accelerator="F6", command=self.storage_settings)
		settings_submenu.add_command(label="SC4...", accelerator="F7", command=self.SC4_settings)
		launcher.add_cascade(label="Settings", menu=settings_submenu)
		launcher.add_separator()
		launcher.add_command(label="Updates...", command=lambda:webbrowser.open_new_tab(SC4MP_RELEASES_URL))
		launcher.add_separator()
		launcher.add_command(label="Exit", command=self.quit)
		menu.add_cascade(label="Launcher", menu=launcher)  #TODO rename to "Launcher" and put settings in cascade?

		servers = Menu(menu, tearoff=0)

		servers.add_command(label="Connect...", accelerator="F1", command=self.direct_connect)
		servers.add_command(label="Refresh", accelerator="F2", command=self.refresh)
		# if is_windows():
		servers.add_separator()
		servers.add_command(label="Host...", accelerator="F3", command=self.host)
		menu.add_cascade(label="Servers", menu=servers)

		help = Menu(menu, tearoff=0)
		help.add_command(label="About...", command=self.about)
		help.add_command(label="Readme...", command=self.readme)
		help.add_separator()
		help.add_command(label="Logs...", command=open_logs)
		help.add_separator()
		help.add_command(label="Feedback...", command=lambda:webbrowser.open_new_tab(SC4MP_ISSUES_URL))
		menu.add_cascade(label="Help", menu=help)

		self.config(menu=menu)


		# Release notes

		th.Thread(target=self.release_notes, daemon=True).start()


		# Server browser

		if sc4mp_config["GENERAL"]["use_server_browser"]:
			self.server_list = ServerListUI(self)
			self.server_list.grid(row=0, column=0, padx=0, pady=0, sticky="w")
		else:
			self.label = tk.Label(self, text="SERVER BROWSER DISABLED") #\n\nTo get started, press <F1> and enter the IP address and port of the server you wish to connect to.")
			self.label.pack(anchor="center", pady=250)
			#self.label = tk.Label(self, justify="center", text='To get started, select "Servers" then "Connect..." in the menu bar and enter the hostname and port of the server you wish to connect to.')
			#self.label.grid(row=0, column=0, padx=10, pady=10, sticky="ew")


	def release_notes(self):

		global sc4mp_beta

		try:

			# Set version for release info
			version = SC4MP_VERSION

			# Get current release info
			release_info = get_release_info(version=version)

			# Set beta flag to `True` if pre-release
			if "prerelease" in release_info.keys():
				sc4mp_beta = release_info["prerelease"]

			# Create release notes UI
			if sc4mp_config["GENERAL"]["show_release_notes"] and sc4mp_config["GENERAL"]["release_notes_version"] != SC4MP_VERSION:
				ReleaseNotesUI(version, release_info["name"], release_info["body"])

		except Exception as e:

			show_error(f"Unable to show release notes.\n\n{e}", no_ui=True)


	def show_error(self, *args):

		fatal_error()


	def general_settings(self):
		print('"General settings..."')
		GeneralSettingsUI()


	def storage_settings(self):
		print('"Storage settings..."')
		StorageSettingsUI()


	def SC4_settings(self):

		print('"SC4 settings..."')
		SC4SettingsUI()


	def host(self):

		print('"Host..."')

		if is_windows():
			# Install the server if it isn't installed (servers update themselves when they start)
			if find_server_installation():
				HostUI()
			else:
				ServerUpdaterUI(sc4mp_ui)
		else:
			if messagebox.askyesno(SC4MP_TITLE, "Hosting a server requires the SC4MP Server application.\n\nWould you like to view the Github repository?"):
				webbrowser.open_new_tab("https://github.com/sc4multiplayer/sc4mp-server/")


	def direct_connect(self):

		print('"Direct connect..."')
		DirectConnectUI()


	def refresh(self):

		if sc4mp_config["GENERAL"]["use_server_browser"]:
			self.server_list.worker = ServerList(self.server_list, kill=self.server_list.worker)
			self.server_list.worker.start()


	def about(self):

		AboutUI()


	def readme(self):

		webbrowser.open_new_tab(SC4MP_README_PATH)


	def withdraw(self):
		super().withdraw()
		try:
			self.server_list.worker.pause = True
		except Exception as e:
			show_error("Unable to pause server list thread.", no_ui = True)


	def deiconify(self):
		super().deiconify()
		try:
			self.server_list.worker.pause = False
		except Exception as e:
			pass
			#show_error(e, no_ui = True)


class GeneralSettingsUI(tk.Toplevel):


	def __init__(self):


		# Init
		super().__init__()

		# Title
		self.title("General settings")

		# Icon
		self.iconphoto(False, tk.PhotoImage(file=SC4MP_ICON))

		# Geometry
		self.geometry('400x400')
		self.maxsize(450, 510)
		self.minsize(450, 510)
		self.grid()
		center_window(self)

		# Priority
		self.grab_set()

		# Key bindings
		self.bind("<Return>", lambda event:self.ok())
		self.bind("<Escape>", lambda event:self.destroy())

		# Config update
		self.config_update = []

		# Updates frame
		self.updates_frame = tk.LabelFrame(self, text="Updates", width=50)
		self.updates_frame.grid(row=0, column=0, columnspan=1, padx=10, pady=10, sticky="nw")

		# Updates checkbutton
		self.updates_frame.checkbutton_variable = tk.BooleanVar(value=sc4mp_config["GENERAL"]["auto_update"])
		self.updates_frame.checkbutton = ttk.Checkbutton(self.updates_frame, text="Check for updates at startup", onvalue=True, offvalue=False, variable=self.updates_frame.checkbutton_variable)
		self.updates_frame.checkbutton.grid(row=0, column=0, columnspan=1, padx=10, pady=(10,10), sticky="w")
		self.config_update.append((self.updates_frame.checkbutton_variable, "auto_update"))

		# UI frame
		self.ui_frame = tk.LabelFrame(self, text="UI")
		self.ui_frame.grid(row=1, column=0, columnspan=1, padx=10, pady=0, sticky="nw")

		# Use the legacy game monitor instead of the SC4MP DLL's chat in game
		self.ui_frame.monitor_variable = tk.BooleanVar(value=sc4mp_config["GENERAL"]["legacy_game_monitor"])
		self.ui_frame.monitor_checkbutton = ttk.Checkbutton(self.ui_frame, text="Use legacy game monitor", onvalue=True, offvalue=False, variable=self.ui_frame.monitor_variable, command=self.update_overlay_checkbutton)
		self.ui_frame.monitor_checkbutton.grid(row=0, column=0, columnspan=1, padx=(10,25), pady=(10,5), sticky="w")
		self.config_update.append((self.ui_frame.monitor_variable, "legacy_game_monitor"))

		# Use game overlay
		self.ui_frame.checkbutton_variable = tk.BooleanVar(value=sc4mp_config["GENERAL"]["use_game_overlay"])
		self.ui_frame.checkbutton = ttk.Checkbutton(self.ui_frame, text="Use legacy game overlay", onvalue=True, offvalue=False, variable=self.ui_frame.checkbutton_variable)
		self.ui_frame.checkbutton.grid(row=1, column=0, columnspan=1, padx=10, pady=(5,5), sticky="w")
		self.config_update.append((self.ui_frame.checkbutton_variable, "use_game_overlay"))
		self.ui_frame.overlay_checkbutton = self.ui_frame.checkbutton
		self.update_overlay_checkbutton()

		# Use launcher map
		#self.ui_frame.checkbutton_variable = tk.BooleanVar(value=sc4mp_config["GENERAL"]["use_launcher_map"])
		#self.ui_frame.checkbutton = ttk.Checkbutton(self.ui_frame, text="Use launcher map", onvalue=True, offvalue=False, variable=self.ui_frame.checkbutton_variable)
		#self.ui_frame.checkbutton.grid(row=1, column=0, columnspan=1, padx=10, pady=(5,5), sticky="w")
		#self.config_update.append((self.ui_frame.checkbutton_variable, "use_launcher_map"))

		# Use fullscreen background
		self.ui_frame.checkbutton_variable = tk.BooleanVar(value=sc4mp_config["GENERAL"]["use_fullscreen_background"])
		self.ui_frame.checkbutton = ttk.Checkbutton(self.ui_frame, text="Use loading background", onvalue=True, offvalue=False, variable=self.ui_frame.checkbutton_variable)
		self.ui_frame.checkbutton.grid(row=2, column=0, columnspan=1, padx=10, pady=(5,10), sticky="w")
		self.config_update.append((self.ui_frame.checkbutton_variable, "use_fullscreen_background"))

		# Autosave frame
		self.autosave_frame = tk.LabelFrame(self, text="Autosave")
		self.autosave_frame.grid(row=2, column=0, columnspan=3, padx=10, pady=(10,0), sticky="we")

		# Autosave checkbutton
		self.autosave_frame.checkbutton_variable = tk.BooleanVar(value=sc4mp_config["GENERAL"]["autosave"])
		self.autosave_frame.checkbutton = ttk.Checkbutton(self.autosave_frame, text="Autosave my cities every", onvalue=True, offvalue=False, variable=self.autosave_frame.checkbutton_variable)
		self.autosave_frame.checkbutton.grid(row=0, column=0, columnspan=1, padx=(10,5), pady=10, sticky="w")
		self.config_update.append((self.autosave_frame.checkbutton_variable, "autosave"))

		# Autosave interval spinbox
		self.autosave_frame.spinbox = ttk.Spinbox(self.autosave_frame, from_=1, to=120, width=5)
		self.autosave_frame.spinbox.set(sc4mp_config["GENERAL"]["autosave_interval"])
		self.autosave_frame.spinbox.grid(row=0, column=1, columnspan=1, padx=0, pady=10, sticky="w")
		self.config_update.append((self.autosave_frame.spinbox, "autosave_interval"))

		# Autosave label
		self.autosave_frame.label = ttk.Label(self.autosave_frame, text="minutes")
		self.autosave_frame.label.grid(row=0, column=2, columnspan=1, padx=(5,10), pady=10, sticky="w")

		# Mayors online cutoff label
		#self.ui_frame.mayors_online_cutoff_label = tk.Label(self.ui_frame, text="Show mayors online in the past")
		#self.ui_frame.mayors_online_cutoff_label.grid(row=0, column=0, padx=10, pady=(10,5))

		# Mayors online cutoff combobox
		#self.ui_frame.mayors_online_cutoff_combobox = ttk.Combobox(self.ui_frame)
		#self.ui_frame.mayors_online_cutoff_combobox.grid(row=0, column=1)

		# Security frame
		self.security_frame = tk.LabelFrame(self, text="Security")
		self.security_frame.grid(row=0, column=1, columnspan=1, rowspan=2, padx=10, pady=(10,0), sticky="nsw")

		# Save server passwords checkbutton
		self.security_frame.checkbutton_variable = tk.BooleanVar(value=sc4mp_config["GENERAL"]["save_server_passwords"])
		self.security_frame.checkbutton = ttk.Checkbutton(self.security_frame, text="Save server passwords", onvalue=True, offvalue=False, variable=self.security_frame.checkbutton_variable)
		self.security_frame.checkbutton.grid(row=0, column=0, columnspan=1, padx=10, pady=(10,5), sticky="w")
		self.config_update.append((self.security_frame.checkbutton_variable, "save_server_passwords"))

		# Ignore 3rd-party server warnings checkbutton
		self.security_frame.checkbutton_variable = tk.BooleanVar(value=sc4mp_config["GENERAL"]["ignore_third_party_server_warnings"])
		self.security_frame.checkbutton = ttk.Checkbutton(self.security_frame, text="Hide 3rd-party server warnings", onvalue=True, offvalue=False, variable=self.security_frame.checkbutton_variable)
		self.security_frame.checkbutton.grid(row=1, column=0, columnspan=1, padx=10, pady=(5,5), sticky="w")
		self.config_update.append((self.security_frame.checkbutton_variable, "ignore_third_party_server_warnings"))

		# Ignore authentication errors checkbutton
		self.security_frame.checkbutton_variable = tk.BooleanVar(value=sc4mp_config["GENERAL"]["ignore_token_errors"])
		self.security_frame.checkbutton = ttk.Checkbutton(self.security_frame, text="Hide authentication warnings", onvalue=True, offvalue=False, variable=self.security_frame.checkbutton_variable)
		self.security_frame.checkbutton.grid(row=2, column=0, columnspan=1, padx=10, pady=(5,5), sticky="w")
		self.config_update.append((self.security_frame.checkbutton_variable, "ignore_token_errors"))

		# Ignore file warnings checkbutton
		self.security_frame.checkbutton_variable = tk.BooleanVar(value=sc4mp_config["GENERAL"]["ignore_risky_file_warnings"])
		self.security_frame.checkbutton = ttk.Checkbutton(self.security_frame, text="Hide dangerous file warnings", onvalue=True, offvalue=False, variable=self.security_frame.checkbutton_variable)
		self.security_frame.checkbutton.grid(row=3, column=0, columnspan=1, padx=10, pady=(5,32), sticky="w")
		self.config_update.append((self.security_frame.checkbutton_variable, "ignore_risky_file_warnings"))

		# Path frame
		self.path_frame = tk.LabelFrame(self, text="Custom plugins")
		self.path_frame.grid(row=10, column=0, columnspan=3, padx=10, pady=10, sticky="w")

		# Path checkbutton
		self.path_frame.checkbutton_variable = tk.BooleanVar(value=sc4mp_config["GENERAL"]["custom_plugins"])
		self.path_frame.checkbutton = ttk.Checkbutton(self.path_frame, text="Enable", onvalue=True, offvalue=False, variable=self.path_frame.checkbutton_variable)
		self.path_frame.checkbutton.grid(row=0, column=0, columnspan=1, padx=10, pady=(10,5), sticky="w")
		self.config_update.append((self.path_frame.checkbutton_variable, "custom_plugins"))

		# Path entry
		self.path_frame.entry = ttk.Entry(self.path_frame, width = 50)
		self.path_frame.entry.grid(row=1, column=0, columnspan=1, padx=10, pady=10)
		self.path_frame.entry.insert(0, sc4mp_config["GENERAL"]["custom_plugins_path"])
		self.config_update.append((self.path_frame.entry, "custom_plugins_path"))

		# Path browse button
		self.path_frame.button = ttk.Button(self.path_frame, text="Browse...", command=self.browse_path)
		self.path_frame.button.grid(row=1, column=1, columnspan=1, padx=10, pady=10)

		# Path label
		self.path_frame.label = ttk.Label(self.path_frame, text='Some servers allow users to load their own plugins alongside the server \nplugins. Specify your plugins directory here so that they can be loaded \nwhen joining a server.')
		self.path_frame.label.grid(row=2, column=0, columnspan=2, padx=10, pady=(0,10), sticky="w")

		# Reset button
		self.reset_button = ttk.Button(self, text="Reset", command=self.reset)
		self.reset_button.grid(row=99, column=0, columnspan=1, padx=10, pady=10, sticky="sw")

		# Ok/Cancel frame
		self.ok_cancel = tk.Frame(self)
		self.ok_cancel.grid(row=99, column=1, columnspan=2, sticky="se")

		# Ok button
		self.ok_cancel.ok_button = ttk.Button(self.ok_cancel, text="Ok", command=self.ok, default="active")
		self.ok_cancel.ok_button.grid(row=0, column=0, columnspan=1, padx=0, pady=5, sticky="w")

		# Cancel button
		self.ok_cancel.cancel_button = ttk.Button(self.ok_cancel, text="Cancel", command=self.destroy)
		self.ok_cancel.cancel_button.grid(row=0, column=1, columnspan=1, padx=10, pady=10, sticky="e")


	def browse_path(self):

		path = filedialog.askdirectory(parent=self)
		if len(path) > 0:
			self.path_frame.entry.delete(0, 'end')
			self.path_frame.entry.insert(0, path)


	def update(self):
		for item in self.config_update:
			data = item[0].get()
			key = item[1]
			update_config_value("GENERAL", key, data)


	def update_overlay_checkbutton(self):
		"""The legacy game overlay belongs to the legacy game monitor, so it's only an option when that's used."""

		if self.ui_frame.monitor_variable.get():
			self.ui_frame.overlay_checkbutton["state"] = tk.NORMAL
		else:
			self.ui_frame.overlay_checkbutton["state"] = tk.DISABLED


	def ok(self):

		self.update()
		sc4mp_config.update()
		self.destroy()


	def reset(self):

		if messagebox.askokcancel(title=SC4MP_TITLE, message="Revert settings to the default configuration?", icon="warning"):
			self.destroy()
			sc4mp_config.data.pop("GENERAL")
			sc4mp_config.update()
			sc4mp_config.data = Config(sc4mp_config.PATH, sc4mp_config.DEFAULTS, error_callback=show_error, update_constants_callback=update_config_constants).data
			self.__init__()


class StorageSettingsUI(tk.Toplevel):


	def __init__(self):


		# Init
		super().__init__()

		# Title
		self.title("Storage settings")

		# Icon
		self.iconphoto(False, tk.PhotoImage(file=SC4MP_ICON))

		# Geometry
		self.geometry('400x400')
		self.maxsize(450, 320)
		self.minsize(450, 320)
		self.grid()
		center_window(self)

		# Priority
		self.grab_set()

		# Key bindings
		self.bind("<Return>", lambda event:self.ok())
		self.bind("<Escape>", lambda event:self.destroy())

		# Config update
		self.config_update = []

		# Path frame
		self.path_frame = tk.LabelFrame(self, text="Launch path")
		self.path_frame.grid(row=0, column=0, columnspan=3, padx=10, pady=10, sticky="w")

		# Path entry
		self.path_frame.entry = ttk.Entry(self.path_frame, width = 50)
		self.path_frame.entry.grid(row=0, column=0, columnspan=1, padx=10, pady=10)
		self.path_frame.entry.insert(0, sc4mp_config["STORAGE"]["storage_path"])
		self.config_update.append((self.path_frame.entry, "storage_path"))

		# Path browse button
		self.path_frame.button = ttk.Button(self.path_frame, text="Browse...", command=self.browse_path)
		self.path_frame.button.grid(row=0, column=1, columnspan=1, padx=10, pady=10)

		# Path label
		self.path_frame.label = ttk.Label(self.path_frame, text='Do NOT change this to your normal launch directory, or else your plugins \nand regions will be deleted!')
		self.path_frame.label.grid(row=1, column=0, columnspan=2, padx=10, pady=(0,10), sticky="w")

		# Offline regions frame
		self.offline_regions_frame = tk.LabelFrame(self, text="Offline regions")
		self.offline_regions_frame.grid(row=1, column=0, columnspan=3, padx=10, pady=0, sticky="we")

		# Offline regions checkbutton
		self.offline_regions_frame.checkbutton_variable = tk.BooleanVar(value=sc4mp_config["STORAGE"]["offline_regions"])
		self.offline_regions_frame.checkbutton = ttk.Checkbutton(self.offline_regions_frame, text="Keep offline copies", onvalue=True, offvalue=False, variable=self.offline_regions_frame.checkbutton_variable)
		self.offline_regions_frame.checkbutton.grid(row=0, column=0, columnspan=1, padx=10, pady=10, sticky="w")
		self.config_update.append((self.offline_regions_frame.checkbutton_variable, "offline_regions"))

		# Cache size frame
		self.cache_size_frame = tk.LabelFrame(self, text="Cache size")
		self.cache_size_frame.grid(row=99, column=0, columnspan=1, padx=10, pady=10, sticky="w")

		# Cache size entry
		self.cache_size_frame.entry = ttk.Entry(self.cache_size_frame, width=10)
		self.cache_size_frame.entry.insert(0, format_filesize(sc4mp_config["STORAGE"]["cache_size"] * 1000000))
		self.cache_size_frame.entry.grid(row=0, column=0, columnspan=1, padx=(10,0), pady=10, sticky="w")
		self.config_update.append((self.cache_size_frame.entry, "cache_size"))

		# Cache size label
		#self.cache_size_frame.label = ttk.Label(self.cache_size_frame, text="mb")
		#self.cache_size_frame.label.grid(row=0, column=1, columnspan=1, padx=(2,10), pady=10, sticky="w")

		# Clear cache button
		self.cache_size_frame.button = ttk.Button(self.cache_size_frame, text="Clear cache", command=self.clear_cache)
		self.cache_size_frame.button.grid(row=1, column=0, columnspan=2, padx=10, pady=(0, 10), sticky="w")

		# Reset button
		self.reset_button = ttk.Button(self, text="Reset", command=self.reset)
		self.reset_button.grid(row=99, column=1, columnspan=1, padx=10, pady=10, sticky="sw")

		# Ok/Cancel frame
		self.ok_cancel = tk.Frame(self)
		self.ok_cancel.grid(row=99, column=2, columnspan=2, sticky="se")

		# Ok button
		self.ok_cancel.ok_button = ttk.Button(self.ok_cancel, text="Ok", command=self.ok, default="active")
		self.ok_cancel.ok_button.grid(row=0, column=0, columnspan=1, padx=0, pady=5, sticky="w")

		# Cancel button
		self.ok_cancel.cancel_button = ttk.Button(self.ok_cancel, text="Cancel", command=self.destroy)
		self.ok_cancel.cancel_button.grid(row=0, column=1, columnspan=1, padx=10, pady=10, sticky="e")


	def clear_cache(self):

		#if (messagebox.askokcancel(title=SC4MP_TITLE, message="Clear the download cache?", icon="warning")): #TODO make yes/no
		purge_directory(Path(SC4MP_LAUNCHPATH) / "_Cache")


	def browse_path(self):

		path = filedialog.askdirectory(parent=self)
		if len(path) > 0:
			self.path_frame.entry.delete(0, 'end')
			self.path_frame.entry.insert(0, path)


	def update(self):
		restart = False
		for item in self.config_update:
			data = item[0].get()
			key = item[1]
			if key == "storage_path" and type(data) is str and Path(data) != Path(sc4mp_config["STORAGE"]["storage_path"]):
				if (Path(data) / 'Plugins').exists() or (Path(data) / 'Regions').exists():
					if not messagebox.askokcancel(title=SC4MP_TITLE, message=f'The directory "{data}" already contains SimCity 4 plugins and regions. \n\nProceeding will result in the IRREVERSIBLE DELETION of these files! \n\nThis is your final warning, do you wish to proceed?', icon="warning"): #TODO make message box show yes/no and not ok/cancel
						raise ClientException("Operation cancelled by user.")
				else:
					if not messagebox.askokcancel(title=SC4MP_TITLE, message="Changing the launch path will cause you to lose access to your claimed tiles on servers you play on.\n\nYou will only be able to access these claims in the future by setting the launch path back to what it's currently set to now.\n\nDo you wish to proceed?", icon="warning"):
						raise ClientException("Operation cancelled by user.")
				restart = True
			if key == "cache_size":
				try:
					data = parse_filesize(data) / 1000000
				except ValueError:
					try:
						data = int(data)
					except Exception as e:
						show_error(e, no_ui=True)
						continue
			update_config_value("STORAGE", key, data)
		if restart:
			if Path(sys.executable).name == "sc4mpclient.exe":
				subprocess.Popen([sys.executable, "--skip-update", "--allow-multiple"])
			else:
				subprocess.Popen([sys.executable, os.path.abspath(__file__)])
			sc4mp_ui.quit()
		#create_subdirectories()
		#load_database()


	def ok(self):

		try:
			self.update()
			sc4mp_config.update()
			self.destroy()
		except ClientException:
			pass


	def reset(self):

		if messagebox.askokcancel(title=SC4MP_TITLE, message="Revert settings to the default configuration?", icon="warning"): #TODO make yes/no
			self.destroy()
			sc4mp_config.data.pop("STORAGE")
			sc4mp_config.update()
			sc4mp_config.data = Config(sc4mp_config.PATH, sc4mp_config.DEFAULTS, error_callback=show_error, update_constants_callback=update_config_constants).data
			self.__init__()


class SC4SettingsUI(tk.Toplevel):


	def __init__(self):


		# Init
		super().__init__()

		# Title
		self.title("SC4 settings")

		# Icon
		self.iconphoto(False, tk.PhotoImage(file=SC4MP_ICON))

		# Geometry
		self.geometry('400x400')
		self.maxsize(385, 305)
		self.minsize(385, 305)
		self.grid()
		center_window(self)

		# Priority
		self.grab_set()

		# Key bindings
		self.bind("<Return>", lambda event:self.ok())
		self.bind("<Escape>", lambda event:self.destroy())

		# Config update
		self.config_update = []

		# Path frame
		self.path_frame = tk.LabelFrame(self, text="Custom installation path")
		self.path_frame.grid(row=0, column=0, columnspan=3, padx=10, pady=10, sticky="w")

		# Path entry
		self.path_frame.entry = ttk.Entry(self.path_frame, width = 40)
		self.path_frame.entry.grid(row=0, column=0, columnspan=1, padx=10, pady=10)
		self.path_frame.entry.insert(0, sc4mp_config["SC4"]["game_path"])
		self.config_update.append((self.path_frame.entry, "game_path"))

		# Path browse button
		self.path_frame.button = ttk.Button(self.path_frame, text="Browse...", command=self.browse_path)
		self.path_frame.button.grid(row=0, column=1, columnspan=1, padx=10, pady=10)

		# Path label
		self.path_frame.label = ttk.Label(self.path_frame, text='If the launcher fails to find SimCity 4 installed on your computer, \nspecify the path to the game installation here.')
		self.path_frame.label.grid(row=1, column=0, columnspan=2, padx=10, pady=(0,10))

		# Resolution frame
		self.resolution_frame = tk.LabelFrame(self, text="Resolution")
		self.resolution_frame.grid(row=1, column=0, columnspan=1, rowspan=2, padx=10, pady=5, sticky="w")

		# Resolution combo box
		self.resolution_frame.combo_box = ttk.Combobox(self.resolution_frame, width=15)
		if 0 in (sc4mp_config["SC4"]["resw"], sc4mp_config["SC4"]["resh"]):
			self.resolution_frame.combo_box.insert(0, "Automatic")
		else:
			self.resolution_frame.combo_box.insert(0, str(sc4mp_config["SC4"]["resw"]) + "x" + str(sc4mp_config["SC4"]["resh"]))
		self.resolution_frame.combo_box["values"] = (
			"Automatic",
			"800x600 (4:3)",
			"1024x768 (4:3)",
			"1280x800 (16:10)",
			"1280x1024 (5:4)",
			"1440x900 (16:10)",
			"1600x1200 (4:3)",
			"1680x1050 (16:10)",
			"1920x1080 (16:9)",
			"2048x1152 (16:9)"
		)
		self.resolution_frame.combo_box.grid(row=0, column=0, columnspan=1, padx=10, pady=10, sticky="w")
		self.config_update.append((self.resolution_frame.combo_box, "res"))

		# Fullscreen checkbutton
		self.resolution_frame.fullscreen_checkbutton_variable = tk.BooleanVar(value=sc4mp_config["SC4"]["fullscreen"])
		self.resolution_frame.fullscreen_checkbutton = ttk.Checkbutton(self.resolution_frame, text="Fullscreen", onvalue=True, offvalue=False, variable=self.resolution_frame.fullscreen_checkbutton_variable)
		self.resolution_frame.fullscreen_checkbutton.grid(row=1, column=0, columnspan=1, padx=10, pady=(14,25), sticky="w")
		self.config_update.append((self.resolution_frame.fullscreen_checkbutton_variable, "fullscreen"))

		# CPU count frame
		self.cpu_count_frame = tk.LabelFrame(self, text="CPU count")
		self.cpu_count_frame.grid(row=1, column=1, columnspan=1, rowspan=1, padx=10, pady=5, sticky="w")

		# CPU count entry
		self.cpu_count_frame.entry = ttk.Entry(self.cpu_count_frame, width = 10)
		self.cpu_count_frame.entry.insert(0, str(sc4mp_config["SC4"]["cpu_count"]))
		self.cpu_count_frame.entry.grid(row=0, column=0, columnspan=1, padx=10, pady=5, sticky="w")
		self.config_update.append((self.cpu_count_frame.entry, "cpu_count"))

		# CPU priority frame
		self.cpu_priority_frame = tk.LabelFrame(self, text="CPU priority")
		self.cpu_priority_frame.grid(row=1, column=2, columnspan=1, rowspan=1, padx=10, pady=5, sticky="e")

		# CPU priority entry
		self.cpu_priority_frame.combo_box = ttk.Combobox(self.cpu_priority_frame, width=8)
		self.cpu_priority_frame.combo_box.insert(0, sc4mp_config["SC4"]["cpu_priority"])
		self.cpu_priority_frame.combo_box["values"] = ("low", "normal", "high")
		self.cpu_priority_frame.combo_box.grid(row=0, column=0, columnspan=1, padx=10, pady=5, sticky="w")
		self.config_update.append((self.cpu_priority_frame.combo_box, "cpu_priority"))

		# Additional properties frame
		self.additional_properties_frame = tk.LabelFrame(self, text="Additional launch properties")
		self.additional_properties_frame.grid(row=2, column=1, columnspan=2, padx=10, pady=5, sticky="w")

		# Additional properties entry
		self.additional_properties_frame.entry = ttk.Entry(self.additional_properties_frame, width = 30)
		self.additional_properties_frame.entry.grid(row=0, column=0, columnspan=1, padx=10, pady=10, sticky="w")
		self.additional_properties_frame.entry.insert(0, sc4mp_config["SC4"]["additional_properties"])
		self.config_update.append((self.additional_properties_frame.entry, "additional_properties"))

		# Reset/Preview frame
		self.reset_preview = tk.Frame(self)
		self.reset_preview.grid(row=99, column=0, columnspan=2, sticky="w")

		# Reset button
		self.reset_preview.reset_button = ttk.Button(self.reset_preview, text="Reset", command=self.reset)
		self.reset_preview.reset_button.grid(row=0, column=0, columnspan=1, padx=10, pady=10, sticky="w")

		# Preview button
		self.reset_preview.preview_button = ttk.Button(self.reset_preview, text="Preview", command=self.preview)
		self.reset_preview.preview_button.grid(row=0, column=1, columnspan=1, padx=0, pady=10, sticky="e")

		# Ok/Cancel frame
		self.ok_cancel = tk.Frame(self)
		self.ok_cancel.grid(row=99, column=1, columnspan=2, sticky="e")

		# Ok button
		self.ok_cancel.ok_button = ttk.Button(self.ok_cancel, text="Ok", command=self.ok, default="active")
		self.ok_cancel.ok_button.grid(row=0, column=0, columnspan=1, padx=0, pady=5, sticky="w")

		# Cancel button
		self.ok_cancel.cancel_button = ttk.Button(self.ok_cancel, text="Cancel", command=self.destroy)
		self.ok_cancel.cancel_button.grid(row=0, column=1, columnspan=1, padx=10, pady=10, sticky="e")


	def browse_path(self):

		path = filedialog.askdirectory(parent=self)
		if len(path) > 0:
			self.path_frame.entry.delete(0, 'end')
			self.path_frame.entry.insert(0, path)


	def update(self):
		for item in self.config_update:
			data = item[0].get()
			key = item[1]
			if key == "game_path":
				if sc4mp_config["SC4"]["use_steam_browser_protocol"] in [0, 1]:
					update_config_value("SC4", "use_steam_browser_protocol", (1 if is_steam_sc4(Path(data)) else 0))
			if key == "res":
				try:
					if len(data) < 1 or data.lower().startswith("auto"):
						resw = 0
						resh = 0
					else:
						res = data.split(' ')[0]
						resw, resh = res.split('x')
					update_config_value("SC4", "resw", resw)
					update_config_value("SC4", "resh", resh)
				except Exception as e:
					show_error(e, no_ui=True)
			else:
				update_config_value("SC4", key, data)


	def ok(self):

		self.update()
		sc4mp_config.update()
		self.destroy()


	def reset(self):

		if messagebox.askokcancel(title=SC4MP_TITLE, message="Revert settings to the default configuration?", icon="warning"):
			self.destroy()
			sc4mp_config.data.pop("SC4")
			sc4mp_config.update()
			sc4mp_config.data = Config(sc4mp_config.PATH, sc4mp_config.DEFAULTS, error_callback=show_error, update_constants_callback=update_config_constants).data
			self.__init__()


	def preview(self):


		# Hide the settings window and main ui
		self.withdraw()
		sc4mp_ui.withdraw()

		# Backup the current config data
		config_data_backup = sc4mp_config["SC4"].copy()

		# Update the config
		self.update()

		# Load the game
		try:

			# Check if a path to SimCity 4 can be found, prompt for a custom path if needed
			while get_sc4_path() == None:
				show_warning('No SimCity 4 installation found. \n\nPlease provide the correct installation path.')
				path = filedialog.askdirectory(parent=sc4mp_ui)
				if len(path) > 0:
					sc4mp_config["SC4"]["game_path"] = path
					self.path_frame.entry.delete(0, 'end')
					self.path_frame.entry.insert(0, path)
				else:
					break

			# Load the game if a path to SimCity 4 can be found
			if get_sc4_path() != None:

				# Informational dialog
				if not messagebox.askokcancel(title=SC4MP_TITLE, message='You are about to launch SimCity 4 in preview mode.\n\nThe purpose of preview mode is to test your SC4 launch configuration before joining a server. Any cities you build in preview mode will NOT be saved.\n\nOnce the game exits, the SC4 settings window will reappear. If the game does not launch, your SC4 settings are invalid.', icon="info"):
					raise ClientException("Operation cancelled by user.")

				# Purge plugins and regions
				purge_directory(Path(SC4MP_LAUNCHPATH) / "Plugins")
				purge_directory(Path(SC4MP_LAUNCHPATH) / "Regions")

				# Run the game launcher (on the current thread)
				game_launcher = GameLauncher()
				game_launcher.run()

		# Catch ClientExceptions silently
		except ClientException as e:

			# Show a silent error
			show_error(e, no_ui=True)

		# Catch any and all errors
		except Exception as e:

			# Show an error popup
			show_error(f"An error occurred while launching the game in preview mode.\n\n{e}")

		# Restore the old config data
		sc4mp_config["SC4"] = config_data_backup

		# Show and lift the main ui and settings ui once the game has shutdown
		sc4mp_ui.deiconify()
		sc4mp_ui.lift()
		self.deiconify()
		self.lift()


class OldHostUI(tk.Toplevel):


	def __init__(self):


		#print("Initializing...")

		# Create default server configuration
		path = Path("_Servers") / "default"
		if not path.exists():
			path.mkdir(parents=True)
			prep_server(path)

		# Init
		super().__init__()

		# Title
		self.title("Host")

		# Icon
		self.iconphoto(False, tk.PhotoImage(file=SC4MP_ICON))

		# Geometry
		self.geometry('400x400')
		#self.maxsize(375, 375)
		#self.minsize(375, 375)
		self.grid()
		center_window(self)

		# Priority
		self.grab_set()

		# Key bindings
		self.bind("<Return>", lambda event:self.start_stop())
		self.bind("<Escape>", lambda event:self.destroy())

		# Label
		#self.label = ttk.Label(self, text="Select a server configuration below to start", justify="center")
		#self.label.grid(row=0, column=0, columnspan=3, padx=10, pady=(20,10))

		# Buttons frame
		self.top_buttons = tk.Frame(self)
		self.top_buttons.grid(row=1, column=0, rowspan=1, sticky="n", pady=30, padx=(10,0))

		# Start/Stop button
		self.top_buttons.button_1 = ttk.Button(self.top_buttons, text="Start", command=self.start_stop, state="disabled")
		self.top_buttons.button_1.grid(row=0, column=0, columnspan=1, padx=0, pady=5, sticky="w")

		# Logs button
		self.top_buttons.button_2 = ttk.Button(self.top_buttons, text="Logs", command=self.logs, state="disabled")
		self.top_buttons.button_2.grid(row=1, column=0, columnspan=1, padx=0, pady=5, sticky="w")

		# Edit button
		self.top_buttons.button_3 = ttk.Button(self.top_buttons, text="Edit", command=self.edit, state="disabled")
		self.top_buttons.button_3.grid(row=2, column=0, columnspan=1, padx=0, pady=5, sticky="w")

		# Rename button
		self.top_buttons.button_4 = ttk.Button(self.top_buttons, text="Rename", command=self.rename, state="disabled")
		self.top_buttons.button_4.grid(row=3, column=0, columnspan=1, padx=0, pady=5, sticky="w")

		# Delete button
		self.top_buttons.button_5 = ttk.Button(self.top_buttons, text="Delete", command=self.delete, state="disabled")
		self.top_buttons.button_5.grid(row=4, column=0, columnspan=1, padx=0, pady=5, sticky="w")

		# List box
		#self.list_box_variable = tk.Variable(value=os.listdir("_Servers"))
		#self.list_box = tk.Listbox(self, width=55, height=15, listvariable=self.list_box_variable)
		#self.list_box.select_set(0)
		#self.list_box.grid(row=2, column=0, columnspan=3, padx=10, pady=0)

		# Configuration list
		self.configs = ttk.Treeview(self)
		self.configs.grid(row=1, column=1, padx=10, pady=10)

		# New button
		self.new_button = ttk.Button(self, text="New", command=self.new)
		self.new_button.grid(row=3, column=0, columnspan=1, padx=(10,0), pady=10, sticky="w")

		# Ok/Cancel frame
		self.ok_cancel = tk.Frame(self)
		self.ok_cancel.grid(row=3, column=1, columnspan=1, sticky="e")

		# Ok button
		self.ok_cancel.ok_button = ttk.Button(self.ok_cancel, text="Ok", command=self.destroy, default="active")
		self.ok_cancel.ok_button.grid(row=0, column=0, columnspan=1, padx=10, pady=5, sticky="w")

		# Cancel button
		#self.ok_cancel.cancel_button = ttk.Button(self.ok_cancel, text="Cancel", command=self.destroy)
		#self.ok_cancel.cancel_button.grid(row=0, column=1, columnspan=1, padx=10, pady=10, sticky="e")

		#sc4mp_ui.withdraw()


	def start_stop(self):
		

		#TODO

		#path = Path("_Servers") / self.list_box_variable.get()[self.list_box.curselection()[0]]

		#start_server(path)

		#self.destroy()

		return
	

	def logs(self):
		

		#TODO

		return


	def edit(self):
		"""TODO"""

		#TODO

		return
	

	def rename(self):
		"""TODO"""

		#TODO

		return


	def delete(self):
		

		#TODO

		return


	def new(self):


		#TODO

		ServerConfigUI()

		return


	def destroy(self):
		

		super().destroy()

		#sc4mp_ui.deiconify()


class HostUI(tk.Toplevel):

	class ServerSelectionFrame(tk.Frame):

		def __init__(self, parent):

			super().__init__(parent)

			self.grid(sticky="nswe")  # Allow stretching

			def handle_click(event):
				region = event.widget.identify_region(event.x, event.y)
				if region == "separator":
					return "break"
				else:
					self.tree.last_click = time.time()
					self.tree.last_click_coords = (event.x, event.y)

			def handle_select(event):
				self.server_id = self.tree.selection()[0]  # Fixed selection method

			# Create a frame for the Treeview and scrollbar
			tree_frame = tk.Frame(self)
			tree_frame.grid(row=0, column=0, sticky="nswe", padx=10, pady=10)

			# Treeview widget
			self.tree = ttk.Treeview(tree_frame, show="tree")
			self.tree.column("#0", width=200)
			self.tree.heading("#0", text="Servers")
			self.tree.bind("<Button-1>", handle_click)
			self.tree.bind("<<TreeviewSelect>>", handle_select)

			# Scrollbar setup
			scrollbar = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
			self.tree.configure(yscrollcommand=scrollbar.set)

			# Pack tree and scrollbar inside tree_frame
			self.tree.pack(side="left", fill="both", expand=True)
			scrollbar.pack(side="right", fill="y")

			# Allow resizing
			self.columnconfigure(0, weight=1)
			self.rowconfigure(0, weight=1)

			# Load server configurations
			configs_path = sc4mp_config['HOSTING']['configs_path']
			if not configs_path:
				server_path = sc4mp_config["HOSTING"]["server_path"]
				if server_path:
					configs_path = Path(server_path) / "configs"
					sc4mp_config['HOSTING']['configs_path'] = configs_path
					sc4mp_config.update()
				else:
					raise ClientException("SC4MP Server is not installed.")
			os.makedirs(configs_path, exist_ok=True)

			self.server_names = set()

			servers = os.listdir(configs_path)
			for server in servers:
				text = server
				server_config_ini_path = Path(configs_path) / server / "serverconfig.ini"
				if server_config_ini_path.exists():
					config = configparser.ConfigParser(interpolation=None)
					config.read(server_config_ini_path)
					server_name = config.get("INFO", "server_name", fallback="")
					if server_name:
						text = server_name
						self.server_names.add(server_name)
				self.tree.insert("", "end", server, text=text)

			if len(self.tree.get_children()) > 0:
				self.tree.selection_set([self.tree.get_children()[0]])


	class ServerConfigFrame(tk.Frame):
    
		def __init__(self, parent, path):

			super().__init__(parent)

			self.path = path
			self.config_path = path / "serverconfig.ini"

			self.grid(sticky="nsew")  # Stretch both directions
			
			# Load configuration from file (without interpolation, since passwords and descriptions can contain "%")
			self.config = configparser.ConfigParser(interpolation=None)
			self.config.read(self.config_path)
			
			# Tabbed interface
			self.tabs = ttk.Notebook(self)
			self.tabs.grid(row=0, column=0, sticky="nsew", padx=5, pady=5)

			# Create tabs
			self.network_tab = ttk.Frame(self.tabs)
			self.info_tab = ttk.Frame(self.tabs)
			self.security_tab = ttk.Frame(self.tabs)
			self.rules_tab = ttk.Frame(self.tabs)
			self.plugins_tab = ttk.Frame(self.tabs)
			self.regions_tab = ttk.Frame(self.tabs)

			self.tabs.add(self.network_tab, text="Network")
			self.tabs.add(self.info_tab, text="Info")
			self.tabs.add(self.security_tab, text="Security")
			self.tabs.add(self.rules_tab, text="Rules")
			# self.tabs.add(self.plugins_tab, text="Plugins")
			# self.tabs.add(self.regions_tab, text="Regions")

			# Network tab
			self.network_frame = tk.Frame(self.network_tab)
			self.network_frame.grid(row=0, column=0, padx=10, pady=10)

			self.network_frame.port_label = ttk.Label(self.network_frame, text="Port")
			self.network_frame.port_label.grid(row=0, column=0, padx=10, pady=5, sticky="e")

			self.network_frame.port_entry = ttk.Entry(self.network_frame, width=5)
			# Load values from config
			self.network_frame.port_entry.insert(0, self.config.get('NETWORK', 'port', fallback="7240"))
			self.network_frame.port_entry.grid(row=0, column=1, padx=10, pady=5, sticky="w")

			self.network_frame.checkbutton = ttk.Checkbutton(self.network_frame, text="Discoverable")
			discoverable = self.config.getboolean('NETWORK', 'discoverable', fallback=True)
			if discoverable:
				self.network_frame.checkbutton.state(['selected', '!alternate'])
			else:
				self.network_frame.checkbutton.state(['!selected', '!alternate'])
			self.network_frame.checkbutton.grid(row=0, column=2, padx=10, pady=5, sticky="w")

			# Info tab
			self.info_frame = tk.Frame(self.info_tab)
			self.info_frame.grid(row=0, column=0, padx=10, pady=10)

			self.info_frame.name_label = ttk.Label(self.info_frame, text="Name")
			self.info_frame.name_label.grid(row=0, column=0, padx=10, pady=5, sticky="e")

			self.info_frame.name_entry = ttk.Entry(self.info_frame, width=40)
			self.info_frame.name_entry.insert(0, self.config.get('INFO', 'server_name', fallback=""))
			self.info_frame.name_entry.grid(row=0, column=1, padx=10, pady=5, sticky="w")

			self.info_frame.description_label = ttk.Label(self.info_frame, text="Description")
			self.info_frame.description_label.grid(row=1, column=0, padx=10, pady=5, sticky="ne")

			self.info_frame.description_entry = ttk.Entry(self.info_frame, width=40)
			self.info_frame.description_entry.insert(0, self.config.get('INFO', 'server_description', fallback="Join and build your city."))
			self.info_frame.description_entry.grid(row=1, column=1, padx=10, pady=5, sticky="w")

			self.info_frame.url_label = ttk.Label(self.info_frame, text="URL")
			self.info_frame.url_label.grid(row=2, column=0, padx=10, pady=5, sticky="e")

			self.info_frame.url_entry = ttk.Entry(self.info_frame, width=40)
			self.info_frame.url_entry.insert(0, self.config.get('INFO', 'server_url', fallback="www.sc4mp.org"))
			self.info_frame.url_entry.grid(row=2, column=1, padx=10, pady=5, sticky="w")

			# Security tab
			self.security_frame = tk.Frame(self.security_tab)
			self.security_frame.grid(row=0, column=0, padx=10, pady=10)

			self.security_frame.password_checkbutton = ttk.Checkbutton(self.security_frame, text="Password")
			password_enabled = self.config.getboolean('SECURITY', 'password_enabled', fallback=False)
			if password_enabled:
				self.security_frame.password_checkbutton.state(['selected', '!alternate'])
			else:
				self.security_frame.password_checkbutton.state(['!selected', '!alternate'])
			self.security_frame.password_checkbutton.grid(row=0, column=0, padx=10, pady=5, sticky="e")

			self.security_frame.password_entry = ttk.Entry(self.security_frame, width=35) #, show="*")
			self.security_frame.password_entry.insert(0, self.config.get('SECURITY', 'password', fallback=""))
			self.security_frame.password_entry.grid(row=0, column=1, padx=10, pady=5, sticky="w")

			# Guests checkbutton (guests can download the server and look around without the password, but can't claim cities)
			self.security_frame.guests_checkbutton = ttk.Checkbutton(self.security_frame, text="Allow guests without the password")
			private = self.config.getboolean('SECURITY', 'private', fallback=False)
			if private:
				self.security_frame.guests_checkbutton.state(['!selected', '!alternate'])
			else:
				self.security_frame.guests_checkbutton.state(['selected', '!alternate'])
			self.security_frame.guests_checkbutton.grid(row=1, column=1, padx=10, pady=5, sticky="w")

			# Rules tab
			self.rules_frame = tk.Frame(self.rules_tab)
			self.rules_frame.grid(row=0, column=0, padx=10, pady=10)

			self.rules_frame.claim_duration_checkbutton = ttk.Checkbutton(self.rules_frame, text="Claim duration")
			claim_duration = self.config.get('RULES', 'claim_duration', fallback="30")
			if claim_duration != "None":
				self.rules_frame.claim_duration_checkbutton.state(['selected', '!alternate'])
			else:
				self.rules_frame.claim_duration_checkbutton.state(['!selected', '!alternate'])
			self.rules_frame.claim_duration_checkbutton.grid(row=0, column=0, padx=10, pady=5, sticky="w")

			self.rules_frame.claim_duration_entry = ttk.Entry(self.rules_frame, width=5)
			self.rules_frame.claim_duration_entry.insert(0, claim_duration)
			self.rules_frame.claim_duration_entry.grid(row=0, column=1, padx=10, pady=5, sticky="w")

			self.rules_frame.claim_duration_label = ttk.Label(self.rules_frame, text="days")
			self.rules_frame.claim_duration_label.grid(row=0, column=2, padx=10, pady=5, sticky="w")

			self.rules_frame.max_region_claims_checkbutton = ttk.Checkbutton(self.rules_frame, text="Max claims")
			max_claims = self.config.get('RULES', 'max_region_claims', fallback="1")
			if max_claims != "None":
				self.rules_frame.max_region_claims_checkbutton.state(['selected', '!alternate'])
			else:
				self.rules_frame.max_region_claims_checkbutton.state(['!selected', '!alternate'])
			self.rules_frame.max_region_claims_checkbutton.grid(row=1, column=0, padx=10, pady=5, sticky="w")

			self.rules_frame.max_region_claims_entry = ttk.Entry(self.rules_frame, width=5)
			self.rules_frame.max_region_claims_entry.insert(0, max_claims)
			self.rules_frame.max_region_claims_entry.grid(row=1, column=1, padx=10, pady=5, sticky="w")

			self.rules_frame.max_region_claims_label = ttk.Label(self.rules_frame, text="per region")
			self.rules_frame.max_region_claims_label.grid(row=1, column=2, padx=10, pady=5, sticky="w")

			# Godmode filter checkbutton
			#self.updates_frame.checkbutton_variable = tk.BooleanVar(value=sc4mp_config["GENERAL"]["auto_update"])
			self.rules_frame.godmode_filter_checkbutton = ttk.Checkbutton(self.rules_frame, text="Allow claims in godmode", onvalue=False, offvalue=True) #, variable=self.updates_frame.checkbutton_variable)
			godmode_filter = self.config.getboolean('RULES', 'godmode_filter', fallback=True)
			if godmode_filter:
				self.rules_frame.godmode_filter_checkbutton.state(['!selected', '!alternate'])
			else:
				self.rules_frame.godmode_filter_checkbutton.state(['selected', '!alternate'])
			self.rules_frame.godmode_filter_checkbutton.grid(row=2, column=0, columnspan=2, padx=10, pady=5, sticky="w")
			#self.config_update.append((self.updates_frame.checkbutton_variable, "auto_update"))

			# User plugins checkbutton
			#self.updates_frame.checkbutton_variable = tk.BooleanVar(value=sc4mp_config["GENERAL"]["auto_update"])
			self.rules_frame.user_plugins_checkbutton = ttk.Checkbutton(self.rules_frame, text="Allow user plugins", onvalue=True, offvalue=False) #, variable=self.updates_frame.checkbutton_variable)
			user_plugins = self.config.getboolean('RULES', 'user_plugins', fallback=False)
			if user_plugins:
				self.rules_frame.user_plugins_checkbutton.state(['selected', '!alternate'])
			else:
				self.rules_frame.user_plugins_checkbutton.state(['!selected', '!alternate'])
			self.rules_frame.user_plugins_checkbutton.grid(row=3, column=0, columnspan=2, padx=10, pady=5, sticky="w")
			#self.config_update.append((self.updates_frame.checkbutton_variable, "auto_update"))

			# Plugins tab
			# self.plugins_frame = tk.Frame(self.plugins_tab)
			# self.plugins_frame.grid(row=0, column=0, padx=10, pady=10)

			# # Plugins tab
			# self.regions_frame = tk.Frame(self.regions_tab)
			# self.regions_frame.grid(row=0, column=0, padx=10, pady=10)

			# Whether the server is running
			self.running = False
			self.status_label = ttk.Label(self, text="Stopped")
			self.status_label.grid(row=1, column=0, sticky="we", padx=10, pady=(5, 0))
			self.status_label.bind("<Configure>", lambda event: self.status_label.configure(wraplength=event.width))	# wrap instead of being cut off

			# Buttons at bottom
			button_frame = tk.Frame(self)
			button_frame.grid(row=2, column=0, sticky="ew", padx=5, pady=5)

			self.start_button = ttk.Button(button_frame, text="Start", width=8, command=self.start)
			self.start_button.grid(row=0, column=0, padx=2)

			self.stop_button = ttk.Button(button_frame, text="Stop", width=8, command=self.stop)
			self.stop_button.grid(row=0, column=1, padx=2)

			self.connect_button = ttk.Button(button_frame, text="Connect", width=8, command=self.connect)
			self.connect_button.grid(row=0, column=2, padx=2)

			logs_button = ttk.Button(button_frame, text="Logs", width=8, command=self.logs)
			logs_button.grid(row=0, column=3, padx=2)

			folder_button = ttk.Button(button_frame, text="Folder", width=8, command=lambda: startfile(self.path))
			folder_button.grid(row=0, column=4, padx=2)

			th.Thread(target=self.check_running, daemon=True).start()

			# Configure stretching
			self.columnconfigure(0, weight=1)
			self.rowconfigure(0, weight=1)

			self.loop()


		def loop(self):
		
			CHECKBUTTON_ENTRY_MAP: list[tuple[ttk.Checkbutton, ttk.Widget]] = [
				(self.security_frame.password_checkbutton, self.security_frame.password_entry),
				(self.security_frame.password_checkbutton, self.security_frame.guests_checkbutton),	# guests only matter with a password
				(self.rules_frame.claim_duration_checkbutton, self.rules_frame.claim_duration_entry),
				(self.rules_frame.max_region_claims_checkbutton, self.rules_frame.max_region_claims_entry),
			]

			for checkbutton, entry in CHECKBUTTON_ENTRY_MAP:
				if checkbutton.instate(['selected']):
					entry.state(['!disabled'])
				else:
					entry.state(['disabled'])

			self.save()

			if self.running:
				self.status_label["text"] = f"Running on port {self.get_port()}. Changes apply when it restarts."	# the server reads its settings when it starts
				self.start_button.state(['disabled'])
				self.stop_button.state(['!disabled'])
				self.connect_button.state(['!disabled'])
			else:
				self.status_label["text"] = "Stopped"
				self.start_button.state(['!disabled'])
				self.stop_button.state(['disabled'])
				self.connect_button.state(['disabled'])

			self.after(100, self.loop)


		def save(self):
			"""Writes the settings to the server's `serverconfig.ini` when they've changed. Numbers that aren't valid yet (eg. while being typed) are left as they were."""

			values = {
				('NETWORK', 'discoverable'): str(self.network_frame.checkbutton.instate(['selected'])),
				('INFO', 'server_name'): self.info_frame.name_entry.get(),
				('INFO', 'server_description'): self.info_frame.description_entry.get(),
				('INFO', 'server_url'): self.info_frame.url_entry.get(),
				('SECURITY', 'password_enabled'): str(self.security_frame.password_checkbutton.instate(['selected'])),
				('SECURITY', 'password'): self.security_frame.password_entry.get(),
				('SECURITY', 'private'): str(not self.security_frame.guests_checkbutton.instate(['selected'])),
				('RULES', 'godmode_filter'): str(not self.rules_frame.godmode_filter_checkbutton.instate(['selected'])),
				('RULES', 'user_plugins'): str(self.rules_frame.user_plugins_checkbutton.instate(['selected'])),
			}

			port = self.network_frame.port_entry.get().strip()
			if port.isdigit() and 0 < int(port) < 65536:
				values[('NETWORK', 'port')] = port

			# Unticked is "None" (no limit)
			for key, checkbutton, entry in [
				('claim_duration', self.rules_frame.claim_duration_checkbutton, self.rules_frame.claim_duration_entry),
				('max_region_claims', self.rules_frame.max_region_claims_checkbutton, self.rules_frame.max_region_claims_entry),
			]:
				if not checkbutton.instate(['selected']):
					values[('RULES', key)] = "None"
				elif entry.get().strip().isdigit():
					values[('RULES', key)] = entry.get().strip()

			changed = [(section, key, value) for (section, key), value in values.items() if self.config.get(section, key, fallback=None) != value]
			if not changed:
				return

			# Onto the file as it is now, so settings the server has added since (eg. its other sections) are kept
			self.config = configparser.ConfigParser(interpolation=None)
			self.config.read(self.config_path)
			for section, key, value in changed:
				if not self.config.has_section(section):
					self.config.add_section(section)
				self.config.set(section, key, value)

			# Saved in the encoding the server reads it with (the system's, eg. cp1252 on Windows)
			#  -> in another encoding, letters like "é" reach the server garbled, and some (eg. "Á") stop it reading the file, so it uses the default settings
			#  -> characters that encoding doesn't have (eg. emoji) become "?", instead of cutting the file short
			with open(self.config_path, "w", errors="replace") as config_file:
				self.config.write(config_file)

			# The list shows the new name, and the set of names that `create()` and `delete()` check has it instead of the old one
			server_name = self.config.get('INFO', 'server_name', fallback="")
			if server_name:
				server_selection_frame = self.master.server_selection_frame
				server_selection_frame.server_names.discard(server_selection_frame.tree.item(self.path.name, "text"))
				server_selection_frame.server_names.add(server_name)
				server_selection_frame.tree.item(self.path.name, text=server_name)


		def get_port(self, config=None) -> int:
			"""The port in this server's settings, or in `config` (another server's settings)."""

			if config is None:
				config = self.config

			# A port that isn't a number (eg. edited by hand) is the default port, since that's the one the server uses then
			try:
				return config.getint('NETWORK', 'port', fallback=SC4MP_PORT)
			except ValueError:
				return SC4MP_PORT


		def get_server_exe(self) -> Path:

			return Path(sc4mp_config['HOSTING']['server_path']) / "sc4mpserver.exe"


		def check_running(self):
			"""Checks every few seconds whether the server is running, for as long as its settings are shown."""

			while True:
				try:
					if not self.winfo_exists():
						return
				except Exception:
					return	# the frame was destroyed
				self.running = self.is_running(self.path)
				time.sleep(2)


		@staticmethod
		def is_running(path: Path) -> bool:
			"""Whether the server in `path` is running. The server keeps its process ID and start time in `process.json`, so it's running if that process still exists."""

			try:
				process_info = load_json(path / "process.json")
				creation = datetime.strftime(get_process_creation_time(process_info["pid"]), "%Y%m%d%H%M%S")
				return creation == process_info["creation"]
			except Exception:
				return False	# no process.json, or no such process


		def start(self):

			exe = self.get_server_exe()
			if not exe.exists():
				show_error(f"The SC4MP Server isn't installed in \"{exe.parent}\".")
				return

			self.save()

			# Don't start a second server on the same port (it would keep failing to bind the port, retrying every few seconds)
			port = self.get_port()
			for other_path in self.path.parent.iterdir():
				if other_path == self.path or not self.is_running(other_path):
					continue
				other_config = configparser.ConfigParser(interpolation=None)
				other_config.read(other_path / "serverconfig.ini")
				if self.get_port(other_config) == port:
					other_name = other_config.get('INFO', 'server_name', fallback=other_path.name)
					messagebox.showerror(SC4MP_TITLE, f"\"{other_name}\" is already running on port {port}. Stop it or change this server's port first.", parent=self)
					return

			# The same as the server's own `start.bat`
			subprocess.Popen([str(exe), "-s", str(self.path)], cwd=exe.parent)


		def stop(self):

			exe = self.get_server_exe()

			# The server's `--stop` ends the server running from this path (like its `stop.bat`)
			th.Thread(target=lambda: subprocess.run([str(exe), "-s", str(self.path), "--stop"], cwd=exe.parent), daemon=True).start()


		def connect(self):

			self.winfo_toplevel().destroy()
			ServerLoaderUI(Server("localhost", self.get_port()))


		def logs(self):

			log_path = self.path / "sc4mpserver.log"
			if not log_path.exists():
				messagebox.showinfo(SC4MP_TITLE, "This server has no logs yet. They appear once it has been started.", parent=self)
			elif has_powershell():
				# Follow the log like the launcher's own logs (see `open_logs()`) and the server's `logs.bat`
				subprocess.Popen([
					"cmd.exe", "/c", "start", "cmd.exe", "/k",
					f"@echo off && powershell -NoProfile -ExecutionPolicy Bypass -Command $Host.UI.RawUI.WindowTitle = \"SC4MP Server - {self.path}\"; gc sc4mpserver.log -Encoding UTF8 -Wait -Tail 1000"
				], cwd=self.path)
			else:
				startfile(log_path)


	def __init__(self):
		super().__init__()

		# Title
		self.title("Host")

		# Icon
		self.iconphoto(False, tk.PhotoImage(file=SC4MP_ICON))

		# Set window size (grows to fit the server's settings, see `loop()`)
		self.resizable(False, False)
		self.minsize(600, 400)

		center_window(self)
		
		# Priority
		self.grab_set()

		# Key bindings
		self.bind("<Escape>", lambda event: self.destroy())

		# Layout
		self.columnconfigure(1, weight=3)
		self.rowconfigure(0, weight=1)

		self.server_selection_frame = self.ServerSelectionFrame(self)
		if len(self.server_selection_frame.tree.get_children()) < 1:
			self.create()
		self.server_selection_frame.grid(row=0, column=0, sticky="nsw")

		self.server_config_frame = None
		self.current_server = None

		actions_frame = tk.Frame(self)
		actions_frame.grid(row=1, column=0)
		
		create_button = ttk.Button(actions_frame, text="Create", command=self.create)
		create_button.grid(row=0, column=0, padx=10, pady=(0,10), sticky="w")

		delete_button = ttk.Button(actions_frame, text="Delete", command=self.delete)
		delete_button.grid(row=0, column=1, padx=10, pady=(0,10), sticky="w")

		ok_button = ttk.Button(self, text="Ok", command=self.destroy)
		ok_button.grid(row=1, column=1, padx=10, pady=(0,10), sticky="e")

		self.loop()


	def create(self):
		
		server_id = generate_server_id()
		server_name = generate_server_name()

		if server_name in self.server_selection_frame.server_names:
			n = 1
			while True:
				s_n = f"{server_name} ({n})"
				if s_n in self.server_selection_frame.server_names:
					n += 1
				else:
					server_name = s_n
					break
		self.server_selection_frame.server_names.add(server_name)

		self.server_selection_frame.tree.insert("", 0, server_id, text=server_name)
	
		server_path = Path(sc4mp_config["HOSTING"]['configs_path']) / server_id
		os.makedirs(server_path)

		serverconfig_ini_path = server_path / "serverconfig.ini"
		with open(serverconfig_ini_path, "w") as serverconfig_ini:
			serverconfig_ini.write(f"[INFO]\nserver_id = {server_id}\nserver_name = {server_name}")

		self.server_selection_frame.tree.selection_set([server_id])

	
	def delete(self):
		
		server = self.server_selection_frame.tree.selection()[0]
		server_name = self.server_selection_frame.tree.item(server, "text")
		server_path = Path(sc4mp_config['HOSTING']['configs_path']) / server

		try:

			self.withdraw()

			if not messagebox.askokcancel(SC4MP_TITLE, icon="warning", message=f"Are you sure you want to delete \"{server_name}\"?\n\nThis action cannot be undone."): return

			shutil.rmtree(server_path)

			# The name isn't always in the set: a server with no name is listed by its folder's name, and two servers can be given the same name
			self.server_selection_frame.server_names.discard(server_name)

			next = self.server_selection_frame.tree.next(server)

			if next:
				self.server_selection_frame.tree.selection_set([next])
			else:
				children = list(self.server_selection_frame.tree.get_children())
				if len(children) < 2:
					self.create()
				else:
					children.remove(server)
					self.server_selection_frame.tree.selection_set([children[-1]])

			self.server_selection_frame.tree.delete(server)

		except Exception as e:

			show_error(f"Unable to delete server.\n\n{e}")

		finally:

			self.deiconify()
			self.lift()
			self.grab_set()



	def loop(self):

		selection = self.server_selection_frame.tree.selection()
		
		if len(selection) > 0:
			
			selection = selection[0]

			if selection != self.current_server:

				if self.server_config_frame:
					tab_index = self.server_config_frame.tabs.index(self.server_config_frame.tabs.select())
					self.server_config_frame.destroy()
				else:
					tab_index = 0

				self.server_config_frame = self.ServerConfigFrame(self, path=(Path(sc4mp_config['HOSTING']['configs_path']) / selection))
				self.server_config_frame.grid(row=0, column=1, sticky="nsew")
				self.server_config_frame.tabs.select(tab_index)

				# Grow the window to fit the settings, which take more space with larger text or display scaling
				self.update_idletasks()
				width = max(600, self.winfo_reqwidth())
				height = max(400, self.winfo_reqheight())
				if width > self.winfo_width() or height > self.winfo_height():
					self.minsize(width, height)
					center_window(self)

				self.current_server = selection

		self.after(100, self.loop)


class ServerConfigUI(tk.Toplevel):


	def __init__(self):
		"""TODO"""

		#print("Initializing...")

		# Init
		super().__init__()

		# Title
		self.title("Server")

		# Icon
		self.iconphoto(False, tk.PhotoImage(file=SC4MP_ICON))

		# Geometry
		self.geometry('800x600')
		#self.maxsize(355, 375)
		#self.minsize(355, 375)
		self.grid()
		center_window(self)
		
		# Priority
		self.grab_set()

		# Key bindings
		self.bind("<Return>", lambda event:self.ok())
		self.bind("<Escape>", lambda event:self.destroy())

		# Network frame
		self.network_frame = tk.LabelFrame(self, text="Network", padx=10, pady=10)
		self.network_frame.grid(row=0, column=0, columnspan=2, sticky="w", padx=10, pady=10)

		# Port label
		self.network_frame.port_label = ttk.Label(self.network_frame, text="Port")
		self.network_frame.port_label.grid(row=0, column=0, columnspan=1, padx=(48,10), pady=0, sticky="e")

		# Port Entry
		self.network_frame.port_entry = ttk.Entry(self.network_frame, width=5)
		self.network_frame.port_entry.insert(0, 7240)
		self.network_frame.port_entry.grid(row=0, column=1, columnspan=1, padx=(10,50), pady=(10,10), sticky="w")

		# Port help label 1
		#self.network_frame.port_help_label_1 = tk.Label(self.network_frame, text="Ensure you've port forwarded.", fg="gray", justify="left")
		#self.network_frame.port_help_label_1.grid(row=0, column=2, columnspan=1, padx=10, pady=10, sticky="w")

		# Port help label 2
		#self.network_frame.port_help_label_2 = tk.Label(self.network_frame, text="More information...", fg="blue", justify="left")
		#self.network_frame.port_help_label_2.grid(row=2, column=1, columnspan=1, padx=10, pady=0, sticky="w")

		# Discoverable checkbutton
		#self.updates_frame.checkbutton_variable = tk.BooleanVar(value=sc4mp_config["GENERAL"]["auto_update"])
		self.network_frame.checkbutton = ttk.Checkbutton(self.network_frame, text="Discoverable", onvalue=True, offvalue=False) #, variable=self.updates_frame.checkbutton_variable)
		self.network_frame.checkbutton.grid(row=0, column=2, columnspan=1, padx=(10,70), pady=10, sticky="w")
		#self.config_update.append((self.updates_frame.checkbutton_variable, "auto_update"))

		# Warning label
		#self.network_frame.warning_label = tk.Label(self.network_frame, text="Ensure the port accepts incoming connections.") #, fg="red")
		#self.network_frame.warning_label.grid(row=1, column=0, columnspan=3, padx=10, pady=(10,0), sticky="n")

		# Port forwarding help label
		#self.network_frame.warning_label = tk.Label(self.network_frame, text="How do I port forward?", fg="blue")
		#self.network_frame.warning_label.grid(row=2, column=0, columnspan=3, padx=10, pady=(0,10), sticky="n")

		# Info frame
		self.info_frame = tk.LabelFrame(self, text="Info", padx=10, pady=10)
		self.info_frame.grid(row=1, column=0, columnspan=2, rowspan=2, sticky="nw", padx=10)

		# Name label
		self.info_frame.name_label = ttk.Label(self.info_frame, text="Name")
		self.info_frame.name_label.grid(row=10, column=0, columnspan=1, padx=10, pady=0, sticky="e")

		# Name entry
		self.info_frame.name_entry = ttk.Entry(self.info_frame, width=40)
		self.info_frame.name_entry.grid(row=10, column=1, columnspan=1, padx=10, pady=(10,0), sticky="w")

		# Name help label
		self.info_frame.description_help_label = tk.Label(self.info_frame, text="Choose a name for your server", fg="gray", justify="left")
		self.info_frame.description_help_label.grid(row=11, column=1, columnspan=1, padx=10, pady=0, sticky="w")

		# Description label
		self.info_frame.description_label = ttk.Label(self.info_frame, text="Description")
		self.info_frame.description_label.grid(row=20, column=0, columnspan=1, padx=10, pady=0, sticky="ne")

		# Description entry
		self.info_frame.description_entry = ttk.Entry(self.info_frame, width=40) #, height=5, font={'family': 'DejaVu Sans', 'weight': 'normal', 'slant': 'roman', 'overstrike': 0, 'underline': 0, 'size': 1}, )
		self.info_frame.description_entry.grid(row=20, column=1, columnspan=1, padx=10, pady=(10,0), sticky="w")
		
		# Description help label
		self.info_frame.description_help_label = tk.Label(self.info_frame, text="Briefly describe your server", fg="gray", justify="left")
		self.info_frame.description_help_label.grid(row=21, column=1, columnspan=1, padx=10, pady=0, sticky="w")

		# URL label
		self.info_frame.url_label = ttk.Label(self.info_frame, text="URL")
		self.info_frame.url_label.grid(row=30, column=0, columnspan=1, padx=10, pady=0, sticky="e")

		# URL entry
		self.info_frame.url_entry = ttk.Entry(self.info_frame, width=40)
		self.info_frame.url_entry.grid(row=30, column=1, columnspan=1, padx=10, pady=(10,0), sticky="w")

		# URL help label
		self.info_frame.url_help_label = tk.Label(self.info_frame, text="Link a site for communication (eg. Discord)", fg="gray", justify="left")
		self.info_frame.url_help_label.grid(row=31, column=1, columnspan=1, padx=10, pady=(0,102), sticky="w")

		# Security frame
		self.security_frame = tk.LabelFrame(self, text="Security", padx=10, pady=10)
		self.security_frame.grid(row=0, column=3, columnspan=2, sticky="w", padx=10)

		# Private checkbutton
		#self.updates_frame.checkbutton_variable = tk.BooleanVar(value=sc4mp_config["GENERAL"]["auto_update"])
		#self.security_frame.private_checkbutton = ttk.Checkbutton(self.security_frame, text="Private", onvalue=True, offvalue=False) #, variable=self.updates_frame.checkbutton_variable)
		#self.security_frame.private_checkbutton.grid(row=0, column=0, columnspan=1, padx=10, pady=10, sticky="w")
		#self.config_update.append((self.updates_frame.checkbutton_variable, "auto_update"))

		# Password checkbutton
		self.security_frame.password_checkbutton = ttk.Checkbutton(self.security_frame, text="Password")
		self.security_frame.password_checkbutton.grid(row=0, column=0, columnspan=1, padx=10, pady=0, sticky="e")

		# Password entry
		self.security_frame.password_entry = ttk.Entry(self.security_frame, width=35)
		self.security_frame.password_entry.grid(row=0, column=1, columnspan=1, padx=(20,21), pady=(10,10), sticky="w")

		# Password checkbutton
		#self.updates_frame.checkbutton_variable = tk.BooleanVar(value=sc4mp_config["GENERAL"]["auto_update"])
		#self.security_frame.password_checkbutton = ttk.Checkbutton(self.security_frame, text="Enabled", onvalue=True, offvalue=False) #, variable=self.updates_frame.checkbutton_variable)
		#self.security_frame.password_checkbutton.grid(row=1, column=1, columnspan=1, padx=20, pady=10, sticky="w")
		#self.config_update.append((self.updates_frame.checkbutton_variable, "auto_update"))

		# Rules frame
		self.rules_frame = tk.LabelFrame(self, text="Rules", padx=10, pady=10)
		self.rules_frame.grid(row=1, column=3, columnspan=2, rowspan=1, sticky="w", padx=10, pady=(0,10))

		# Claim duration checkbutton
		self.rules_frame.claim_duration_checkbutton = ttk.Checkbutton(self.rules_frame, text="Claim duration")
		self.rules_frame.claim_duration_checkbutton.grid(row=0, column=0, columnspan=1, padx=10, pady=0, sticky="w")

		# Claim duration entry
		self.rules_frame.claim_duration_entry = ttk.Entry(self.rules_frame, width=5)
		#self.cache_size_frame.entry.insert(0, str(sc4mp_config["STORAGE"]["cache_size"]))
		self.rules_frame.claim_duration_entry.grid(row=0, column=1, columnspan=1, padx=(10,0), pady=10, sticky="w")
		#self.config_update.append((self.cache_size_frame.entry, "cache_size"))

		# Claim duration label
		self.rules_frame.claim_duration_label = ttk.Label(self.rules_frame, text="days")
		self.rules_frame.claim_duration_label.grid(row=0, column=2, columnspan=1, padx=(2,132), pady=10, sticky="w")

		# Max region claims checkbutton
		self.rules_frame.max_region_claims_checkbutton = ttk.Checkbutton(self.rules_frame, text="Max claims")
		self.rules_frame.max_region_claims_checkbutton.grid(row=1, column=0, columnspan=1, padx=10, pady=0, sticky="w")

		# Max region claims entry
		self.rules_frame.max_region_claims_entry = ttk.Entry(self.rules_frame, width=5)
		#self.cache_size_frame.entry.insert(0, str(sc4mp_config["STORAGE"]["cache_size"]))
		self.rules_frame.max_region_claims_entry.grid(row=1, column=1, columnspan=1, padx=(10,0), pady=10, sticky="w")
		#self.config_update.append((self.cache_size_frame.entry, "cache_size"))

		# Max region claims label
		self.rules_frame.max_region_claims_label = ttk.Label(self.rules_frame, text="per region")
		self.rules_frame.max_region_claims_label.grid(row=1, column=2, columnspan=1, padx=(2,10), pady=10, sticky="w")

		# Godmode filter checkbutton
		#self.updates_frame.checkbutton_variable = tk.BooleanVar(value=sc4mp_config["GENERAL"]["auto_update"])
		self.rules_frame.godmode_filter_checkbutton = ttk.Checkbutton(self.rules_frame, text="Allow claims in godmode", onvalue=False, offvalue=True) #, variable=self.updates_frame.checkbutton_variable)
		self.rules_frame.godmode_filter_checkbutton.grid(row=2, column=0, columnspan=2, padx=(10,20), pady=10, sticky="w")
		#self.config_update.append((self.updates_frame.checkbutton_variable, "auto_update"))

		# User plugins checkbutton
		#self.updates_frame.checkbutton_variable = tk.BooleanVar(value=sc4mp_config["GENERAL"]["auto_update"])
		self.rules_frame.user_plugins_checkbutton = ttk.Checkbutton(self.rules_frame, text="Allow user plugins", onvalue=True, offvalue=False) #, variable=self.updates_frame.checkbutton_variable)
		self.rules_frame.user_plugins_checkbutton.grid(row=3, column=0, columnspan=2, padx=(10,20), pady=10, sticky="w")
		#self.config_update.append((self.updates_frame.checkbutton_variable, "auto_update"))

		# Plugins frame
		self.plugins_frame = tk.LabelFrame(self, text="Plugins", padx=10, pady=10)
		self.plugins_frame.grid(row=2, column=3, columnspan=2, sticky="w", padx=10)

		# Browse button
		self.plugins_frame.button = ttk.Button(self.plugins_frame, text="Browse...", command=self.browse_plugins)
		self.plugins_frame.button.grid(row=0, column=0, columnspan=1, padx=(10,67), pady=10)

		# Regions frame
		self.regions_frame = tk.LabelFrame(self, text="Regions", padx=10, pady=10)
		self.regions_frame.grid(row=2, column=4, columnspan=2, sticky="w", padx=10)

		# Browse button
		self.regions_frame.button = ttk.Button(self.regions_frame, text="Browse...", command=self.browse_regions)
		self.regions_frame.button.grid(row=0, column=0, columnspan=1, padx=(10,67), pady=10)

		# Ok/Cancel frame
		self.ok_cancel = tk.Frame(self)
		self.ok_cancel.grid(row=99, column=0, columnspan=99, sticky="se")

		# Ok button
		self.ok_cancel.ok_button = ttk.Button(self.ok_cancel, text="Ok", command=self.ok, default="active")
		self.ok_cancel.ok_button.grid(row=0, column=0, columnspan=1, padx=0, pady=5, sticky="w")

		# Cancel button
		self.ok_cancel.cancel_button = ttk.Button(self.ok_cancel, text="Cancel", command=self.destroy)
		self.ok_cancel.cancel_button.grid(row=0, column=1, columnspan=1, padx=10, pady=10, sticky="e")

		# Loop
		self.loop()


	def loop(self):
		
		CHECKBUTTON_ENTRY_MAP: list[tuple[ttk.Checkbutton, ttk.Entry]] = [
			(self.security_frame.password_checkbutton, self.security_frame.password_entry),
			(self.rules_frame.claim_duration_checkbutton, self.rules_frame.claim_duration_entry),
			(self.rules_frame.max_region_claims_checkbutton, self.rules_frame.max_region_claims_entry),
		]

		for checkbutton, entry in CHECKBUTTON_ENTRY_MAP:
			if checkbutton.instate(['selected']):
				entry.state(['!disabled'])
			else:
				entry.state(['disabled'])

		self.after(100, self.loop)


	def browse_plugins(self):

		subprocess.Popen(f"explorer.exe 'C:\\'") # TESTING

		#TODO

		return


	def browse_regions(self):

		#TODO

		return


	def ok(self):
		"""TODO"""

		#TODO

		self.destroy()


class DirectConnectUI(tk.Toplevel):


	def __init__(self):

		#print("Initializing...")

		# Init
		super().__init__()

		# Title
		self.title('Direct connect')

		# Icon
		self.iconphoto(False, tk.PhotoImage(file=SC4MP_ICON))

		# Geometry
		self.geometry('350x110')
		self.maxsize(350, 110)
		self.minsize(350, 110)
		self.grid()
		center_window(self)

		# Priority
		self.grab_set()

		# Key bindings
		self.bind("<Return>", lambda event:self.connect())
		self.bind("<Escape>", lambda event:self.destroy())
		self.bind("<Up>", lambda event:self.host_entry.focus())
		self.bind("<Down>", lambda event:self.port_entry.focus())

		# Host Label
		self.host_label = ttk.Label(self, text="Host")
		self.host_label.grid(row=0, column=0, columnspan=1, padx=10, pady=20)

		# Host Entry
		self.host_entry = ttk.Entry(self, width=43)
		self.host_entry.insert(0, sc4mp_config["GENERAL"]["default_host"])
		self.host_entry.grid(row=0, column=1, columnspan=3, padx=10, pady=20, sticky="w")
		self.host_entry.focus()

		# Port Label
		self.port_label = ttk.Label(self, text="Port")
		self.port_label.grid(row=1, column=0, columnspan=1, padx=10, pady=0)

		# Port Entry
		self.port_entry = ttk.Entry(self, width=5)
		self.port_entry.insert(0, sc4mp_config["GENERAL"]["default_port"])
		self.port_entry.grid(row=1, column=1, columnspan=1, padx=10, pady=0, sticky="w")

		# Connect/Cancel frame
		self.connect_cancel = tk.Frame(self)
		self.connect_cancel.grid(row=1, column=3, sticky="e")

		# Connect button
		self.connect_cancel.connect_button = ttk.Button(self.connect_cancel, text="Connect", command=self.connect, default="active")
		self.connect_cancel.connect_button.grid(row=0, column=0, columnspan=1, padx=3, pady=5, sticky="w")

		# Cancel button
		self.connect_cancel.cancel_button = ttk.Button(self.connect_cancel, text="Cancel", command=self.destroy)
		self.connect_cancel.cancel_button.grid(row=0, column=1, columnspan=1, padx=7, pady=5, sticky="e")


	def connect(self):

		print('"Connect"')
		host = self.host_entry.get()
		port = self.port_entry.get()
		try:
			if len(host) < 1:
				host = SC4MP_HOST
				#raise ClientException("Invalid host")
			try:
				port = int(port)
			except Exception:
				port = SC4MP_PORT
				#raise ClientException("Invalid port")
			ServerLoaderUI(Server(host, port))
			self.destroy()
		except Exception as e:
			show_error(f"An unexpected error occurred while starting the server loader thread.\n\n{e}")


class PasswordDialogUI(tk.Toplevel):


	def __init__(self, server_loader, tries):

		print("Initializing...")

		# Parameters
		self.server_loader: ServerLoader = server_loader
		self.tries = tries

		# Hide server loader
		self.server_loader.ui.withdraw()

		# Init
		super().__init__()

		# Title
		self.title("" + self.server_loader.server.server_name + "")

		# Icon
		self.iconphoto(False, tk.PhotoImage(file=SC4MP_ICON))

		# Geometry
		self.geometry('350x110')
		self.maxsize(350, 110)
		self.minsize(350, 110)
		self.grid()
		center_window(self)

		# Priority
		self.lift()
		self.grab_set()

		# Key bindings
		self.bind("<Return>", lambda event:self.ok())
		self.bind("<Escape>", lambda event:self.cancel())

		# Password label
		self.password_label = ttk.Label(self, text="Password")
		self.password_label.grid(row=0, column=0, columnspan=1, padx=10, pady=20)

		# Password entry
		self.password_entry = ttk.Entry(self, width=38)
		#self.password_entry.insert(0, sc4mp_config["GENERAL"]["default_host"])
		self.password_entry.grid(row=0, column=1, columnspan=3, padx=10, pady=20, sticky="w")
		self.password_entry.config(show="*")
		self.password_entry.focus()
		#try:
		#	self.password_entry.insert(0, sc4mp_servers_database[self.server_loader.server.server_id]["password"])
		#except Exception:
		#	pass

		# OK/Cancel frame
		self.ok_cancel = tk.Frame(self)
		self.ok_cancel.grid(row=1, column=3, sticky="e")

		# OK button
		self.ok_cancel.ok_button = ttk.Button(self.ok_cancel, text="Ok", command=self.ok, default="active")
		self.ok_cancel.ok_button.grid(row=0, column=0, columnspan=1, padx=(3,0), pady=5, sticky="w")

		# Guest button
		#if True:
		#	self.ok_cancel.guest_button = ttk.Button(self.ok_cancel, text="Guest", command=self.ok)
		#	self.ok_cancel.guest_button.grid(row=0, column=0, columnspan=1, padx=(10,0), pady=5, sticky="w")

		# Cancel button
		self.ok_cancel.cancel_button = ttk.Button(self.ok_cancel, text="Cancel", command=self.cancel)
		self.ok_cancel.cancel_button.grid(row=0, column=2, columnspan=1, padx=(10,7), pady=5, sticky="e")

		# Update loop
		self.wait = True
		while self.wait:
			if len(self.password_entry.get()) < 1:
				if self.server_loader.server.private:
					self.ok_cancel.ok_button['state'] = tk.DISABLED
				else:
					self.ok_cancel.ok_button['state'] = tk.NORMAL
					self.ok_cancel.ok_button["text"] = "Guest"
			else:
				self.ok_cancel.ok_button['state'] = tk.NORMAL
				self.ok_cancel.ok_button["text"] = "Ok"
			time.sleep(SC4MP_DELAY)


	def ok(self):


		password = self.password_entry.get()

		if len(password) < 1:
			if self.server_loader.server.private:
				return
			else:
				self.withdraw()
				if self.server_loader.ui.background:
					self.server_loader.ui.background.lift()
				if not messagebox.askokcancel(self.server_loader.server.server_name, "You are about to join the server as a guest.\n\nAny cities you build will NOT be saved.", icon="info"):
					self.deiconify()
					return
				self.server_loader.server.guest = True

		self.server_loader.server.password = password
		self.wait = False

		self.destroy()

		self.server_loader.ui.deiconify()
		if self.server_loader.ui.background:
			self.server_loader.ui.background.lift()
		self.server_loader.ui.lift()
		self.server_loader.ui.grab_set()


	def cancel(self):

		self.server_loader.ui.destroy()
		self.wait = False
		self.destroy()


class AboutUI(tk.Toplevel):


	def __init__(self):


		# Init
		super().__init__()

		# Title
		self.title("About")

		# Icon
		self.iconphoto(False, tk.PhotoImage(file=SC4MP_ICON))

		# Geometry
		self.geometry('400x400')
		self.maxsize(550, 286)
		self.minsize(550, 286)
		self.grid()
		center_window(self)

		# Priority
		self.grab_set()

		# Key bindings
		self.bind("<Return>", lambda event:self.ok())
		self.bind("<Escape>", lambda event:self.destroy())

		# Image
		self.canvas = tk.Canvas(self, width=256, height=256)
		self.canvas.image = tk.PhotoImage(file=get_sc4mp_path("icon.png"))
		self.canvas.create_image(128, 128, anchor="center", image=self.canvas.image)
		self.canvas.grid(row=0, column=0, rowspan=5, columnspan=1, padx=10, pady=(20,0), sticky="n")

		# Title label 1
		self.title_label_1 = ttk.Label(self, text="Title:")
		self.title_label_1.grid(row=0, column=1, columnspan=1, padx=10, pady=(20,5), sticky="e")

		# Title label 2
		self.title_label_2 = ttk.Label(self, text=SC4MP_TITLE)
		self.title_label_2.grid(row=0, column=2, columnspan=1, padx=10, pady=(20,5), sticky="w")

		# Author label 1
		self.author_label_1 = ttk.Label(self, text="Author:")
		self.author_label_1.grid(row=1, column=1, columnspan=1, padx=10, pady=5, sticky="e")

		# Author label 2
		self.author_label_2 = tk.Label(self, text=SC4MP_AUTHOR_NAME, fg="blue", cursor="hand2") #, font=font.Font(underline=True))
		self.author_label_2.grid(row=1, column=2, columnspan=1, padx=10, pady=5, sticky="w")
		self.author_label_2.bind("<Button-1>", lambda e:webbrowser.open_new_tab(SC4MP_CONTRIBUTORS_URL))

		# Website label 1
		self.website_label_1 = ttk.Label(self, text="Website:")
		self.website_label_1.grid(row=2, column=1, columnspan=1, padx=10, pady=5, sticky="e")

		# Website label 2
		self.website_label_2 = tk.Label(self, text=SC4MP_WEBSITE_NAME, fg="blue", cursor="hand2")
		self.website_label_2.grid(row=2, column=2, columnspan=1, padx=10, pady=5, sticky="w")
		self.website_label_2.bind("<Button-1>", lambda e:webbrowser.open_new_tab(SC4MP_URL))

		# License label 1
		self.license_label_1 = ttk.Label(self, text="License:")
		self.license_label_1.grid(row=3, column=1, columnspan=1, padx=10, pady=(5,80), sticky="e")

		# License label 2
		self.license_label_2 = tk.Label(self, text=SC4MP_LICENSE_NAME, fg="blue", cursor="hand2")
		self.license_label_2.grid(row=3, column=2, columnspan=1, padx=10, pady=(5,80), sticky="w")
		self.license_label_2.bind("<Button-1>", lambda e:startfile("License.txt"))

		# Ok button
		self.ok_button = ttk.Button(self, text="Ok", command=self.ok, default="active")
		self.ok_button.grid(row=4, column=2, columnspan=1, padx=0, pady=5, sticky="se")


	def ok(self):

		self.destroy()


class ServerListUI(tk.Frame):
	"""ServerList UI wrapper.

	Arguments:
		TODO

	Returns:
		TODO
	"""


	def __init__(self, root):



		# Parameters

		self.root = root


		# Init

		super().__init__(self.root)


		# Geometry

		self.grid()


		# Key bindings

		self.root.bind("<Return>", lambda event: self.connect())
		self.root.bind("<Up>", lambda event:self.focus_tree())
		self.root.bind("<Down>", lambda event:self.focus_tree())


		# Banner

		self.canvas = tk.Canvas(self, width=800, height=100)
		self.canvas.image = tk.PhotoImage(file=get_sc4mp_path("banner.png"))
		self.canvas.create_image(400, 50, image=self.canvas.image)
		self.canvas["borderwidth"] = 0
		self.canvas["highlightthickness"] = 0
		self.canvas.grid(row=0, column=0, rowspan=1, columnspan=3, padx=0, pady=0)


		# Label

		self.label = ttk.Label(self)
		self.label.grid(row=1, column=0, rowspan=1, columnspan=3, padx=10, pady=(15, 10))
		#self.label['text'] = 'Loading...' #'To get started, select a server below and click "Connect."' #"Loading server list..."


		# Frame

		self.frame = tk.Frame(self)
		self.frame.grid(row=2, column=0, rowspan=1, columnspan=3, padx=15, pady=10, sticky="n")


		# Tree

		NORMAL_COLUMN_WIDTH = 93
		COLUMNS = [
			(
				"#0",
				"Name",
				3 * NORMAL_COLUMN_WIDTH,
				"w"
    		),
		    (
				"#1",
				"Mayors",
				NORMAL_COLUMN_WIDTH,
				"center"
    		),
			(
				"#2",
				"Claimed",
				NORMAL_COLUMN_WIDTH,
				"center"
    		),
			(
				"#3",
				"Download",
				NORMAL_COLUMN_WIDTH,
				"center"
    		),
			(
				"#4",
				"Ping",
				NORMAL_COLUMN_WIDTH,
				"center"
    		),
			(
				"#5",
				"Rank",
				NORMAL_COLUMN_WIDTH,
				"center"
    		),
			(
				"#6",
				"Joined",
				NORMAL_COLUMN_WIDTH,
				"center"
    		)
		]

		column_ids = []
		for column in COLUMNS:
			column_ids.append(column[0])
		column_ids = tuple(column_ids[1:])

		self.tree = ttk.Treeview(self.frame, columns=column_ids, selectmode="browse", height=12)

		for column in COLUMNS:
			column_id = column[0]
			column_name = column[1]
			column_width = column[2]
			column_anchor = column[3]
			self.tree.column(column_id, width=column_width, anchor=column_anchor, stretch=False)
			self.tree.heading(column_id, text=column_name, command=lambda column_name=column_name: self.handle_header_click(column_name))

		#self.tree['show'] = 'headings'
		self.tree['displaycolumns'] = ("#1", "#2", "#3", "#4", "#5")

		# self.tree.bind("<Double-1>", self.handle_double_click) #lambda event: self.connect())
		self.tree.bind("<Button-1>", self.handle_single_click)
		self.tree.bind("<Button-2>", self.handle_right_click)
		self.tree.bind("<Button-3>", self.handle_right_click)

		self.tree.sort = "Rank"
		self.tree.reverse_sort = False

		self.tree.tag_configure("strike", font=tkfont.Font(family="Segoe UI", size=9, weight="normal", overstrike=1))
		self.tree.tag_configure("red", foreground="red")

		self.tree.focus_set()

		self.tree.pack(side="left")

		self.tree.last_click = 0
		self.tree.last_click_coords = (0,0)


		# Scrollbar

		def yview(*args, **kwargs):
			self.worker.update_rank_bars()
			self.tree.yview(*args, **kwargs)

		self.scrollbar = ttk.Scrollbar(self.frame, orient="vertical", command=yview)
		self.scrollbar.pack(side="right", fill="y")
		self.tree.configure(yscrollcommand=self.scrollbar.set)


		# Server info frame

		self.server_info = tk.Frame(self, width=540, height=120)
		self.server_info.grid(row=3, column=0, columnspan=2, padx=20, pady=0, sticky="nw")
		self.server_info.grid_propagate(0)

		#TODO add right click context menu


		# Description label

		self.description_label = ttk.Label(self.server_info, wraplength=self.server_info["width"])
		self.description_label.grid(row=0, column=0, rowspan=1, columnspan=1, padx=0, pady=0, sticky="nw")
		self.description_label['text'] = ""


		# URL label

		self.url_label = tk.Label(self.server_info, fg="blue", cursor="hand2")
		self.url_label.grid(row=1, column=0, columnspan=1, padx=0, pady=5, sticky="nw")
		self.url_label['text'] = ""
		self.url_label.bind("<Button-1>", lambda e:self.open_server_url())


		# Combo box

		self.combo_box = ttk.Combobox(self, width=23)
		self.combo_box["values"] = ("category: All", "category: Official", "category: Public", "category: Private", "category: History") #"category: Bookmarked" "category: Online"

		self.combo_box.PLACEHOLDER_TEXT = "Search/Filter servers"

		def on_focus_in(event):
			if self.combo_box.get() == self.combo_box.PLACEHOLDER_TEXT:
				self.combo_box.delete(0, tk.END)  # Clear placeholder when clicked
				self.combo_box.configure(foreground="black")

		def on_focus_out(event):
			if self.combo_box.get() == "":
				self.combo_box.set(self.combo_box.PLACEHOLDER_TEXT)  # Restore placeholder if nothing is typed
				self.combo_box.configure(foreground="gray")

		def on_key_release(event):
			if self.combo_box.get() == self.combo_box.PLACEHOLDER_TEXT:
				self.combo_box.delete(0, tk.END)
				self.combo_box.configure(foreground="black")

		self.combo_box.bind("<FocusIn>", on_focus_in)
		self.combo_box.bind("<FocusOut>", on_focus_out)
		self.combo_box.bind("<KeyRelease>", on_key_release)

		if sc4mp_config["GENERAL"]["server_browser_filter"]:
			self.combo_box.insert(0, sc4mp_config["GENERAL"]["server_browser_filter"])
			self.combo_box.configure(foreground="black")
		else:
			self.combo_box.insert(0, self.combo_box.PLACEHOLDER_TEXT)
			self.combo_box.configure(foreground="gray")

		self.combo_box.grid(row=3, column=2, rowspan=1, columnspan=1, padx=(0,16), pady=(5,10), sticky="ne")


		# Address label

		self.address_label = tk.Label(self, fg="gray")
		self.address_label.grid(row=4, column=0, columnspan=1, padx=20, pady=10, sticky="sw")
		self.address_label['text'] = ""


		# Server options frame

		self.server_options = tk.Frame(self)
		self.server_options.grid(row=4, column=1, rowspan=1, columnspan=1, padx=0, pady=0, sticky="se")


		# Details button

		self.details_button = ttk.Button(self.server_options, text="Details", command=self.details)
		self.details_button['state'] = tk.DISABLED
		self.details_button.grid(row=0, column=99, columnspan=1, padx=(15,20), pady=10, sticky="se")


		# Export button (exports the local copy of the regions, also for servers that went offline)

		self.export_button = ttk.Button(self.server_options, text="Export", command=self.export)
		self.export_button['state'] = tk.DISABLED
		self.export_button.grid(row=0, column=98, columnspan=1, padx=(15,0), pady=10, sticky="se")


		# Refresh / connect frame

		self.refresh_connect = tk.Frame(self)
		self.refresh_connect.grid(row=4, column=2, rowspan=1, columnspan=1, padx=0, pady=0, sticky="se")


		# Refresh button

		self.refresh_button = ttk.Button(self.refresh_connect, text="Refresh", command=self.root.refresh)
		self.refresh_button.grid(row=0, column=0, columnspan=1, padx=11, pady=10, sticky="se")


		# Connect button

		self.connect_button = ttk.Button(self.refresh_connect, text="Connect", command=self.connect, default="active")
		self.connect_button['state'] = tk.DISABLED
		self.connect_button.grid(row=0, column=1, columnspan=1, padx=(0,15), pady=10, sticky="se")


		# Worker
		self.worker = ServerList(self)
		self.worker.start()


	def handle_double_click(self, event):

		region = self.tree.identify_region(event.x, event.y)
		if region == "separator":
			return "break"
		elif region == "tree" or region == "cell":
			self.connect()
		self.tree.last_click = 0
		self.tree.last_click_coords = (0, 0)


	def handle_single_click(self, event):

		if time.time() - self.tree.last_click < 500 and math.dist((event.x, event.y), self.tree.last_click_coords) < 1:
			self.handle_double_click(event)
		else:
			region = self.tree.identify_region(event.x, event.y)
			if region == "separator":
				return "break"
			else:
				self.tree.last_click = time.time()
				self.tree.last_click_coords = (event.x, event.y)


	def handle_right_click(self, event):

		server_id = self.tree.identify('item', event.x, event.y)

		menu = tk.Menu(self, tearoff=0)

		if not server_id: return

		self.tree.selection_set(server_id)
		self.tree.focus(server_id)

		# Create the context menu
		menu.add_command(label="Connect", command=self.connect, font=("Segoe UI", 9, "bold"))
		menu.add_command(label="Refresh", command=self.root.refresh)
		online = "Offline" not in self.worker.servers[server_id].categories
		if online or can_export_regions(self.worker.servers[server_id]):
			menu.add_separator()
		if can_export_regions(self.worker.servers[server_id]):
			menu.add_command(label="Export...", command=self.export)
		if online:
			menu.add_command(label="Details...", command=self.details)
		#TODO add "View..." submenu
		#TODO add "Sort by..." submenu

		# Show the context menu at the cursor's location
		menu.post(event.x_root, event.y_root)


	def handle_header_click(self, name):

		print("Sort by \"" + name + "\"")
		DEFAULT_REVERSED = ("Name", "Claimed", "Download", "Ping")
		if self.tree.sort == name:
			self.tree.reverse_sort = not self.tree.reverse_sort
		else:
			self.tree.sort = name
			self.tree.reverse_sort = name in DEFAULT_REVERSED
		if self.tree.reverse_sort:
			print("- (reversed)")
		self.worker.sort_mode_changed = True
		#self.worker.sort = True


	def focus_tree(self):

		try:
			self.tree.focus_set()
			children = self.tree.get_children()
			if self.tree.focus() == "" and len(children) > 0:
				self.tree.focus(children[0])
				self.tree.selection_add([children[0]])
		except Exception as e:
			show_error("Error setting focus on server list UI.", no_ui=True) # Method not all that important so we'll just toss an error in the console and call it a day


	def details(self):

		ServerDetailsUI(self.worker.servers[self.tree.focus()])


	def export(self):

		server_id = self.tree.focus()
		if server_id == "":
			return
		server = self.worker.servers[server_id]
		if not can_export_regions(server):
			return
		sync = can_sync_offline_regions(server)
		if not sync and "last_synced" not in load_offline_regions_info(server_id):
			show_error("The regions of this server were never completely synchronized, so they can't be exported.")
			return
		RegionsExportUI(server, sync)


	def connect(self):

		print('"Connect"')
		server_id = self.tree.focus()
		if server_id == "":
			return
		server = self.worker.servers[server_id]
		if not ("Official" in server.categories or "History" in server.categories or sc4mp_config["GENERAL"]["ignore_third_party_server_warnings"]):
			if not messagebox.askokcancel(title=SC4MP_TITLE, message="You are about to join a third-party server.\n\nThe SimCity 4 Multiplayer Project is not responsible for content downloaded from third-party servers. Only join third-party servers you trust.", icon="warning"):
				return
		host = server.host
		port = server.port
		try:
			if len(host) < 1:
				host = SC4MP_HOST
			try:
				port = int(port)
			except Exception:
				port = SC4MP_PORT
			ServerLoaderUI(Server(host, port))
			self.tree.focus_set()
		except Exception as e:
			show_error(f"An error occurred before the server loader thread could start.\n\n{e}")


	def open_server_url(self):

		server_id = self.tree.focus()
		url = self.url_label["text"]
		if server_id == "" or not url:
			return
		server = self.worker.servers[server_id]
		url = format_url(url)

		# The URL is set by the server owner, so ask first in the same cases as joining a third-party server
		if not ("Official" in server.categories or "History" in server.categories or sc4mp_config["GENERAL"]["ignore_third_party_server_warnings"]):
			if not messagebox.askyesno(SC4MP_TITLE, f"Do you wish to proceed to {url}?", icon="warning"):
				return

		webbrowser.open_new_tab(url)


	def destroy(self):

		server_browser_filter = self.combo_box.get()

		if server_browser_filter == self.combo_box.PLACEHOLDER_TEXT:
			server_browser_filter = ""

		if sc4mp_config["GENERAL"]["server_browser_filter"] != server_browser_filter:
			sc4mp_config["GENERAL"]["server_browser_filter"] = server_browser_filter
			sc4mp_config.update()

		return super().destroy()


class RegionsExportUI(tk.Toplevel):
	"""Exports one region from the local copy of a server's regions (see `update_offline_regions`) as a normal SimCity 4 region, to be played single-player. If the server is online, the copy is synced first."""


	def __init__(self, server: Server, sync: bool):

		#print("Initializing...")

		# Init
		super().__init__()

		# Server
		self.server = server
		self.server_id = server.server_id
		self.server_name = server.server_name
		self.sync_error = None
		self.syncing = False
		self.synced = False	# whether it was synchronized just now, in this window
		self.waiting = False
		self.exporting = False
		self.export_error = None
		self.wait_for_export_id = None
		self.cancelled = False
		self.wait_for_sync_id = None
		self.reset_entrybox_id = None
		self.size_downloaded = 0
		self.download_size = 0

		# Title
		self.title(self.server_name)

		# Icon
		self.iconphoto(False, tk.PhotoImage(file=SC4MP_ICON))

		# Geometry (sized to fit, since a fixed size cuts off the buttons with some fonts and display scales)
		self.resizable(False, False)
		self.grid()

		# Priority
		self.grab_set()

		# Key bindings
		self.bind("<Return>", lambda event:self.ok())
		self.bind("<Escape>", lambda event:self.destroy())

		# Last synchronized label
		self.last_synced_label = ttk.Label(self, text="", wraplength=420)
		self.last_synced_label.grid(row=1, column=0, columnspan=3, padx=10, pady=(10,0), sticky="w")

		# Progress bar (while synchronizing and exporting, always shown so the window doesn't change size)
		self.progress_bar = ttk.Progressbar(self, orient='horizontal', mode='determinate', maximum=100)
		self.progress_bar.grid(row=2, column=0, columnspan=3, padx=10, pady=(10,0), sticky="we")

		# Region frame
		self.region_frame = tk.LabelFrame(self, text="Region")
		self.region_frame.grid(row=3, column=0, columnspan=3, padx=10, pady=(10,0), sticky="we")

		# Region combo box
		self.region_frame.combo_box = ttk.Combobox(self.region_frame, width=30, state="readonly")
		self.region_frame.combo_box.grid(row=0, column=0, columnspan=1, padx=10, pady=10, sticky="w")

		# Region size label
		self.region_frame.size_label = ttk.Label(self.region_frame, text="")
		self.region_frame.size_label.grid(row=0, column=1, columnspan=1, padx=10, pady=10, sticky="w")
		self.region_frame.combo_box.bind("<<ComboboxSelected>>", lambda event:self.update_folder_label())

		# Destination frame
		self.destination_frame = tk.LabelFrame(self, text="Destination")
		self.destination_frame.grid(row=4, column=0, columnspan=3, padx=10, pady=10, sticky="we")

		# Folder entry (the full path of the folder the region is exported to, which can't be edited, like the invite link). SimCity 4's own regions folder by default, so the region shows up in single-player
		self.destination = Path("~/Documents/SimCity 4/Regions").expanduser()
		self.folder_text = ""
		self.destination_frame.entry = ttk.Entry(self.destination_frame, width=50)
		self.reset_entrybox_id = self.after(100, lambda: self.reset_entrybox(self.destination_frame.entry))
		self.destination_frame.entry.grid(row=0, column=0, columnspan=1, padx=10, pady=10)

		# Browse button
		self.destination_frame.button = ttk.Button(self.destination_frame, text="Browse...", command=self.choose_destination)
		self.destination_frame.button.grid(row=0, column=1, columnspan=1, padx=10, pady=10)

		# Ok/Cancel frame
		self.ok_cancel = tk.Frame(self)
		self.ok_cancel.grid(row=99, column=0, columnspan=3, sticky="e")

		# Ok button
		self.ok_cancel.ok_button = ttk.Button(self.ok_cancel, text="Export", command=self.ok, default="active")
		self.ok_cancel.ok_button.grid(row=0, column=0, columnspan=1, padx=0, pady=5, sticky="w")

		# Close button
		self.ok_cancel.cancel_button = ttk.Button(self.ok_cancel, text="Close", command=self.destroy)
		self.ok_cancel.cancel_button.grid(row=0, column=1, columnspan=1, padx=10, pady=10, sticky="e")

		# Sync the copy first if the server is online (and the player can get its regions), otherwise export the copy as it is
		if sync:
			self.syncing = True
			self.last_synced_label["text"] = "Synchronizing regions..."
			self.region_frame.combo_box["state"] = tk.DISABLED
			self.destination_frame.entry["state"] = tk.DISABLED
			self.destination_frame.button["state"] = tk.DISABLED
			self.ok_cancel.ok_button["state"] = tk.DISABLED
			self.progress_bar["mode"] = "indeterminate"
			self.progress_bar.start(2)
			th.Thread(target=self.sync, daemon=True).start()
			self.wait_for_sync_id = self.after(100, self.wait_for_sync)
		else:
			self.load()

		center_window(self)


	def sync(self):

		try:
			sync_offline_regions(self.server, progress=self.report_progress, waiting=self.report_waiting)
		except Exception as e:
			self.sync_error = e
			if self.cancelled:
				print("Stopped synchronizing the offline regions, since the export window was closed.")
		self.syncing = False


	def report_waiting(self):
		"""Called by the sync thread when it waits for another update of the copy (eg. an export window that was just closed) to stop. Shown in `wait_for_sync`."""

		self.waiting = True


	def report_progress(self, size_downloaded, download_size):
		"""Called by the sync thread. The window shows it in `wait_for_sync`, since only the main thread can change the window. Stops the sync if the window was closed."""

		if self.cancelled:
			raise ClientException("Export cancelled.")

		self.size_downloaded = size_downloaded
		self.download_size = download_size


	def wait_for_sync(self):

		if self.cancelled:
			return

		if self.syncing:
			if self.waiting and self.download_size == 0:
				self.last_synced_label["text"] = "Waiting for the previous synchronization to stop..."
			if self.download_size > 0:
				percent = math.floor(100 * (self.size_downloaded / self.download_size))
				if self.progress_bar["mode"] != "determinate":
					self.progress_bar.stop()
					self.progress_bar["mode"] = "determinate"
				self.progress_bar["value"] = percent
				self.last_synced_label["text"] = f"Synchronizing regions... ({percent}%)"
			self.wait_for_sync_id = self.after(100, self.wait_for_sync)
			return

		# Close with an error if it couldn't be synced
		if self.sync_error is not None:
			self.destroy()
			show_error(f"An error occurred while synchronizing the regions.\n\n{self.sync_error}")
			return

		self.synced = True

		# Left full rather than hidden, so the window doesn't change size
		self.progress_bar.stop()
		self.progress_bar["mode"] = "determinate"
		self.progress_bar["value"] = 100

		self.region_frame.combo_box["state"] = "readonly"
		self.destination_frame.entry["state"] = tk.NORMAL
		self.destination_frame.button["state"] = tk.NORMAL
		self.ok_cancel.ok_button["state"] = tk.NORMAL

		self.load()


	def load(self):
		"""Shows the regions in the copy and when it was last synced."""

		self.info = load_offline_regions_info(self.server_id)
		self.server_name = self.info.get("server_name", self.server_name)

		# Regions
		self.regions = []
		offline_regions_path = get_offline_regions_path(self.server_id) / "Regions"
		if offline_regions_path.exists():
			for region in sorted(offline_regions_path.iterdir()):
				if (region / "region.ini").exists():
					self.regions.append(region)
		self.region_sizes = []
		for region in self.regions:
			size = directory_size(region)
			if (region / "_Database").exists():
				size -= directory_size(region / "_Database")	# not exported
			self.region_sizes.append(size)
		self.region_frame.combo_box["values"] = [region.name for region in self.regions]
		if len(self.regions) > 0:
			self.region_frame.combo_box.current(0)
		else:
			self.ok_cancel.ok_button["state"] = tk.DISABLED

		# Last synchronized (as the server details show times)
		last_synced = self.info.get("last_synced", None)
		if last_synced is None:
			self.last_synced = format_time_ago(None)
		else:
			self.last_synced = format_time_ago(datetime.strptime(last_synced, "%Y-%m-%d %H:%M:%S"))
		if self.synced:
			self.last_synced_label["text"] = "Regions are synchronized with the server."
		else:
			self.last_synced_label["text"] = tk_safe(f"Last synchronized: {self.last_synced}")

		self.update_folder_label()


	def get_folder(self) -> Optional[Path]:
		"""Returns the folder the selected region is exported to: "<server name> - <region> - <last synced>", so each export of a newer copy gets its own folder."""

		index = self.region_frame.combo_box.current()
		if index < 0:
			return None
		region = self.regions[index]

		name = f"{self.server_name} - {region.name}"
		last_synced = self.info.get("last_synced", None)
		if last_synced is not None:
			name = f"{name} - {datetime.strptime(last_synced, '%Y-%m-%d %H:%M:%S').strftime('%Y%m%d%H%M%S')}"

		# Characters Windows doesn't allow in folder names
		name = sanitize_directory_name(name)
		for character in '<>"|?*':
			name = name.replace(character, "")
		name = " ".join(name.split())	# the spaces around a removed character (eg. "SC4MP OFFICIAL | CLASSIC II")
		name = name.strip(". ")

		return self.destination / name


	def update_folder_label(self):

		folder = self.get_folder()
		if folder is None:
			self.folder_text = ""
			self.region_frame.size_label["text"] = ""
		else:
			self.folder_text = str(folder)
			self.region_frame.size_label["text"] = f"Size: {format_filesize(self.region_sizes[self.region_frame.combo_box.current()])}"
		self.destination_frame.entry.delete(0, "end")
		self.destination_frame.entry.insert(0, self.folder_text)


	def reset_entrybox(self, entrybox: ttk.Entry):
		"""Puts the folder back if it was edited (as `ServerDetailsUI.reset_entrybox` does for the invite link)."""

		try:

			if entrybox.get() != self.folder_text:
				entrybox.delete(0, "end")
				entrybox.insert(0, self.folder_text)

			self.reset_entrybox_id = self.after(100, lambda: self.reset_entrybox(entrybox))

		except Exception:

			pass	# the window was closed


	def destroy(self):

		self.cancelled = True	# stops the sync or the export (see `report_progress` and `report_export_progress`)

		# So they don't run once the window is gone
		for after_id in (self.wait_for_sync_id, self.wait_for_export_id, self.reset_entrybox_id):
			if after_id is not None:
				self.after_cancel(after_id)

		return super().destroy()


	def choose_destination(self):

		path = filedialog.askdirectory(parent=self, initialdir=self.destination)
		if len(path) > 0:
			self.destination = Path(path)
			self.update_folder_label()


	def ok(self):

		if self.syncing or self.exporting:
			return

		folder = self.get_folder()
		if folder is None:
			return
		region = self.regions[self.region_frame.combo_box.current()]

		# Don't overwrite a region without asking
		if folder.exists():
			if not messagebox.askyesno(title=SC4MP_TITLE, message=f'"{folder}" already exists.\n\nDo you want to replace it?', icon="warning", parent=self):
				return

		# Copy in a thread, since large regions take a while, showing the progress like the sync
		self.export_region = region
		self.export_folder = folder
		self.exporting = True
		self.size_copied = 0
		self.copy_size = 0
		self.region_frame.combo_box["state"] = tk.DISABLED
		self.destination_frame.entry["state"] = tk.DISABLED
		self.destination_frame.button["state"] = tk.DISABLED
		self.ok_cancel.ok_button["state"] = tk.DISABLED
		self.progress_bar["mode"] = "determinate"
		self.progress_bar["value"] = 0
		self.last_synced_label["text"] = "Exporting region... (0%)"
		th.Thread(target=self.run_export, daemon=True).start()
		self.wait_for_export_id = self.after(100, self.wait_for_export)


	def run_export(self):

		try:
			self.export(self.export_region, self.export_folder, progress=self.report_export_progress)
		except Exception as e:
			self.export_error = e
			if self.cancelled:
				print("Stopped exporting the region, since the export window was closed.")
		self.exporting = False


	def report_export_progress(self, size_copied, copy_size):
		"""Called by the export thread. Shown in `wait_for_export`. Stops the export if the window was closed."""

		if self.cancelled:
			raise ClientException("Export cancelled.")

		self.size_copied = size_copied
		self.copy_size = copy_size


	def wait_for_export(self):

		if self.cancelled:
			return

		if self.exporting:
			if self.copy_size > 0:
				percent = math.floor(100 * (self.size_copied / self.copy_size))
				self.progress_bar["value"] = percent
				self.last_synced_label["text"] = f"Exporting region... ({percent}%)"
			self.wait_for_export_id = self.after(100, self.wait_for_export)
			return

		if self.export_error is not None:
			self.destroy()
			show_error(f"An error occurred while exporting the region.\n\n{self.export_error}")
			return

		# Say it's done and stay open, so another region can be exported
		self.progress_bar["value"] = 100
		self.last_synced_label["text"] = tk_safe(f'Exported "{self.export_region.name}".')
		self.region_frame.combo_box["state"] = "readonly"
		self.destination_frame.entry["state"] = tk.NORMAL
		self.destination_frame.button["state"] = tk.NORMAL
		self.ok_cancel.ok_button["state"] = tk.NORMAL


	def export(self, region: Path, folder: Path, progress=None) -> None:
		"""Copies a region from the copy into `folder`, replacing it if it exists. `progress` is called with the bytes copied so far and in all. If it fails, what was copied is deleted, so there's no half-exported region."""

		if folder.exists():
			shutil.rmtree(folder)

		folder.parent.mkdir(parents=True, exist_ok=True)

		# The launcher's own files aren't needed
		paths = []
		for path in sorted(region.rglob("*")):
			if path.is_file() and "_Database" not in path.relative_to(region).parts and path.suffix != ".tmp":
				paths.append(path)
		copy_size = sum(path.stat().st_size for path in paths)

		try:

			# Copy (never link) the files, since SC4 writes to them
			size_copied = 0
			for path in paths:
				destination = folder / path.relative_to(region)
				destination.parent.mkdir(parents=True, exist_ok=True)
				shutil.copy2(path, destination)
				size_copied += path.stat().st_size
				if progress is not None:
					progress(size_copied, copy_size)

			# Name the region after its folder, so it can be told apart from other regions with the same name in SC4
			config_path = folder / "region.ini"
			config = configparser.RawConfigParser()
			config.optionxform = str	# keep the keys as they were
			config.read(config_path)
			config.set("Regional Settings", "Name", folder.name)
			with open(config_path, 'wt') as config_file:
				config.write(config_file)

		except Exception:
			shutil.rmtree(folder, ignore_errors=True)
			raise

		print(f'- exported "{region.name}" to "{folder}"')


class ServerLoaderUI(tk.Toplevel):



	def __init__(self, server):


		# Init
		super().__init__()

		# Loading Background
		if sc4mp_has_pil and sc4mp_config["GENERAL"]["use_fullscreen_background"]:
			self.background = ServerBackgroundUI(server)
		else:
			self.background = None

		# Title
		self.title(server.host + ":" + str(server.port))

		# Icon
		self.iconphoto(False, tk.PhotoImage(file=SC4MP_ICON))

		# Geometry
		self.minsize(800, 100)
		self.maxsize(800, 100)
		self.grid()
		center_window(self)

		# Priority
		self.lift()
		self.grab_set()

		# Key bindings
		self.bind("<Escape>", lambda event:self.cancel())
		self.protocol("WM_DELETE_WINDOW", self.cancel)

		# Label
		self.label = ttk.Label(self)
		self.label['text'] = "Loading..."
		self.label.grid(column=0, row=0, columnspan=2, padx=10, pady=10)

		# Progress bar
		self.progress_bar = ttk.Progressbar(
			self,
			orient='horizontal',
			mode='indeterminate',
			length=780,
			maximum=100
		)
		self.progress_bar.grid(column=0, row=1, columnspan=2, padx=10, pady=(10,5))
		self.progress_bar.start(2)

		# Progress label
		self.progress_label = tk.Label(self, fg="gray", font=("Segoe UI", 8))
		self.progress_label['text'] = ""
		self.progress_label.grid(column=0, row=2, columnspan=1, padx=10, pady=0, sticky="w")

		# Duration label
		self.duration_label = tk.Label(self, fg="gray", font=("Segoe UI", 8))
		self.duration_label['text'] = ""
		self.duration_label.grid(column=1, row=2, columnspan=1, padx=10, pady=0, sticky="e")

		# Worker
		self.worker = ServerLoader(self, server)
		self.worker.start()


	def cancel(self):
		"""Closes the window and stops loading at the loader's next step. The main window only comes back once the loader has
		stopped, so a new one can't start while it's still changing the files."""

		if not self.worker.loaded:
			self.worker.cancelled = True

		self.destroy()


	def destroy(self):

		super().destroy()

		if self.background is not None:
			self.background.destroy()


class ServerBackgroundUI(tk.Toplevel):


	def __init__(self, server):

		# Init
		super().__init__()
		self.server = server
		self.destroyed = False

		# Title
		self.title(SC4MP_TITLE)

		# Geometry
		self.state('zoomed')
		self.wm_attributes("-toolwindow", True)
		self.attributes("-fullscreen", sc4mp_config["SC4"]["fullscreen"])

		# Load the image
		self.default_image = Image.open(get_sc4mp_path("background.png"))
		self.server_image = None

		# Canvas
		self.canvas = tk.Canvas(self, bg="black", highlightthickness=0)
		self.canvas.pack(fill=tk.BOTH, expand=True)

		# Bind resizing event
		self.bind("<Configure>", self.reload_image)

		# Fetch loading screen image
		th.Thread(target=self.fetch_background, daemon=True).start()


	def reload_image(self, event=None):

		# Get the new size of the window
		if event is None:
			new_width = self.winfo_width()
			new_height = self.winfo_height()
		else:
			new_width = event.width
			new_height = event.height

		if self.server_image is None:
			image = self.default_image
		else:
			image = self.server_image

		try:

			# Resize the image
			self.image_resized = image.resize((new_width, new_height))

			# Convert to PhotoImage and update the canvas
			self.image_resized_tk = ImageTk.PhotoImage(self.image_resized)
			self.canvas.create_image(0, 0, anchor=tk.NW, image=self.image_resized_tk)
			self.canvas.image = self.image_resized_tk

		except Exception as e:

			show_error(f"An error occurred while displaying the server background.\n\n{e}", no_ui=True)


	def fetch_background(self):

		if self.destroyed:

			return

		try:

			destination: Path = SC4MP_LAUNCHPATH / "_Temp" / "background.png"

			if destination.exists():
				os.unlink(destination)

			with self.server.socket() as s:
				with open(destination, "wb") as file:
					file.write(s.loading_background())

			if destination.stat().st_size > 0:

				self.server_image = Image.open(destination)

				self.reload_image()

			return

		except Exception as e:

			show_error(f"An error occurred while fetching server background.\n\n{e}", no_ui=True)

			self.retry_fetch_background()


	def retry_fetch_background(self):

		if self.destroyed:
			return

		self.server_image = None
		self.after(3000, lambda: th.Thread(target=self.fetch_background, daemon=True).start())


	def destroy(self):

		self.destroyed = True

		return super().destroy()


class ServerDetailsUI(tk.Toplevel):


	def __init__(self, server: Server):
		"""TODO"""


		# Init

		super().__init__()


		# Properties

		self.server = server
		self.destroyed = False
		self.folder_icon = tk.PhotoImage(file=get_sc4mp_path("folder-icon.png"))
		self.file_icon = tk.PhotoImage(file=get_sc4mp_path("file-icon.png"))


		# Title

		self.title(self.server.server_name)


		# Icon

		self.iconphoto(False, tk.PhotoImage(file=SC4MP_ICON))


		# Geometry

		self.geometry('390x441')
		self.grid()
		center_window(self)


		# Priority

		self.grab_set()


		# Key bindings

		self.bind("<Return>", lambda event:self.destroy())
		self.bind("<Escape>", lambda event:self.destroy())
		self.bind("<Up>", self.up)
		self.bind("<Down>", self.down)
		self.bind("<Left>", lambda event: self.switch_tab(left=True))
		self.bind("<Right>", lambda event: self.switch_tab())

		# Notebook

		self.notebook = ttk.Notebook(self, width=370, height=361)
		self.notebook.bind("<<NotebookTabChanged>>", self.on_notebook_tab_changed)
		self.notebook.grid(row=0, column=0, padx=10, pady=5)


		# Info frame

		self.info_frame = tk.Frame(self.notebook)

		canvas = tk.Canvas(self.info_frame, width=350, height=341, highlightthickness=0)
		canvas.grid(row=0, column=0, padx=10, pady=10, sticky="n")
		inner_frame = tk.Frame(canvas)
		canvas.create_window(0, 0, window=inner_frame, anchor="nw")

		invite_link = f"https://{SC4MP_INVITES_DOMAIN}/{self.server.server_id}"

		invite_link_label = ttk.Label(inner_frame, text="Invite link", font=("Segoe UI", 9, "bold"))
		invite_link_label.grid(row=0, column=0, columnspan=2, sticky="w", padx=10, pady=(10,0))

		invite_link_entry = ttk.Entry(inner_frame, width=40)
		invite_link_entry.insert(0, invite_link)
		invite_link_entry.after(100, lambda: self.reset_entrybox(invite_link_entry, invite_link))
		#invite_link_entry.configure(state="disabled")
		invite_link_entry.grid(row=1, column=0, columnspan=2, sticky="w", padx=10, pady=0)

		invite_link_copy_button = ttk.Button(inner_frame, text="Copy", command=lambda: copy_to_clipboard(invite_link))
		invite_link_copy_button.grid(row=1, column=2)

		#server_id_label = ttk.Label(inner_frame, text="ID", font=("Segoe UI", 9, "bold"))
		#server_id_label.grid(row=2, column=0, columnspan=2, sticky="w", padx=10, pady=(10,0))

		#server_id_entry = ttk.Entry(inner_frame, width=40)
		#server_id_entry.insert(0, self.server.server_id)
		#server_id_entry.after(100, lambda: self.reset_entrybox(server_id_entry, self.server.server_id))
		##server_id_entry.configure(state="disabled")
		#server_id_entry.grid(row=3, column=0, columnspan=2, sticky="w", padx=10, pady=0)

		#server_id_copy_button = ttk.Button(inner_frame, text="Copy", command=lambda: copy_to_clipboard(self.server.server_id))
		#server_id_copy_button.grid(row=3, column=2)

		left_frame = ttk.Frame(inner_frame)
		left_frame.grid(row=10, column=0, pady=20, sticky="nw")

		version_label_1 = ttk.Label(left_frame, text="Version", font=("Segoe UI", 9, "bold"))
		version_label_1.grid(row=1, column=0, sticky="w", padx=10, pady=(10,0))

		version_label_2 = ttk.Label(left_frame, text=self.server.server_version, foreground=("red" if unformat_version(self.server.server_version)[:2] != unformat_version(SC4MP_VERSION)[:2] else "black"))
		version_label_2.grid(row=2, column=0, sticky="w", padx=10, pady=0)

		password_enabled_label_1 = ttk.Label(left_frame, text="Public", font=("Segoe UI", 9, "bold"))
		password_enabled_label_1.grid(row=3, column=0, sticky="w", padx=10, pady=(10,0))

		password_enabled_label_2 = ttk.Label(left_frame, text=("No" if self.server.password_enabled else "Yes"), foreground=("red" if self.server.password_enabled else "green"))
		password_enabled_label_2.grid(row=4, column=0, sticky="w", padx=10, pady=0)

		if self.server.password_enabled:

			private_label_1 = ttk.Label(left_frame, text="Guests", font=("Segoe UI", 9, "bold"))
			private_label_1.grid(row=5, column=0, sticky="w", padx=10, pady=(10,0))

			private_label_2 = ttk.Label(left_frame, text=("No" if self.server.private else "Yes"), foreground=("red" if self.server.private else "green"))
			private_label_2.grid(row=6, column=0, sticky="w", padx=10, pady=0)

		right_frame = ttk.Frame(inner_frame)
		right_frame.grid(row=10, column=1, columnspan=2, pady=20, sticky="nw")

		custom_plugins_label_1 = ttk.Label(right_frame, text="Custom plugins", font=("Segoe UI", 9, "bold"))
		custom_plugins_label_1.grid(row=1, column=0, sticky="w", padx=10, pady=(10,0))

		custom_plugins_label_2 = ttk.Label(right_frame, text=("Yes" if self.server.user_plugins_enabled else "No"), foreground=("green" if self.server.user_plugins_enabled else "red"))
		custom_plugins_label_2.grid(row=2, column=0, sticky="w", padx=10, pady=0)

		try:

			claim_duration = self.server.claim_duration
			max_region_claims = self.server.max_region_claims
			godmode_filter = self.server.godmode_filter

			if claim_duration is None:
				claim_duration = "Forever"
			else:
				claim_duration = f"{claim_duration} days"

			if max_region_claims is None:
				max_region_claims = "None"
			else:
				max_region_claims = f"{max_region_claims} per region"

			claim_duration_label_1 = ttk.Label(right_frame, text="Claim duration", font=("Segoe UI", 9, "bold"))
			claim_duration_label_1.grid(row=3, column=0, sticky="w", padx=10, pady=(10,0))

			claim_duration_label_2 = ttk.Label(right_frame, text=claim_duration, foreground=("green" if claim_duration == "Forever" else "black"))
			claim_duration_label_2.grid(row=4, column=0, sticky="w", padx=10, pady=0)

			claim_limit_label_1 = ttk.Label(right_frame, text="Claim limit", font=("Segoe UI", 9, "bold"))
			claim_limit_label_1.grid(row=5, column=0, sticky="w", padx=10, pady=(10,0))

			claim_limit_label_2 = ttk.Label(right_frame, text=max_region_claims, foreground=("green" if max_region_claims == "None" else "black"))
			claim_limit_label_2.grid(row=6, column=0, sticky="w", padx=10, pady=0)

			if not godmode_filter:

				godmode_claims_label_1 = ttk.Label(right_frame, text="Godmode claims", font=("Segoe UI", 9, "bold"))
				godmode_claims_label_1.grid(row=7, column=0, sticky="w", padx=10, pady=(10,0))

				godmode_claims_label_2 = ttk.Label(right_frame, text=("No" if godmode_filter else "Yes"), foreground=("red" if godmode_filter else "green"))
				godmode_claims_label_2.grid(row=8, column=0, sticky="w", padx=10, pady=0)

		except AttributeError:

			pass

		self.notebook.add(self.info_frame, text="Info")


		# Ok button

		self.ok_button = ttk.Button(self, text="Ok", command=self.destroy, default="active")
		self.ok_button.grid(row=1, column=0, padx=10, pady=5, sticky="se")


		# Create notebook frames asynchronously

		th.Thread(target=self.create_notebook_frames).start()


		# Update window size periodically

		self.after(100, self.update_window_size)


		# Select tab from last server detail view
		self.after(200, self.select_last_tab)


	def select_last_tab(self):

		try:
			self.notebook.select(globals().get("sc4mp_server_details_ui_last_tab_index", 0))
		except Exception as e:
			pass


	def on_notebook_tab_changed(self, function: function):

		try:

			functions = [
				self.collapse_mayors_treeview,
				self.collapse_cities_treeview,
				self.collapse_files_treeview,
			]

			for index in range(len(self.notebook.tabs()) - 1):
				functions[index]()

		except Exception as e:

			show_error(e, no_ui=True)


		#function()

		#self.notebook.unbind("<<NotebookTabChanged>>")


	def up(self, event):
		self.focus_tree(move_up=True)


	def down(self, event):
		self.focus_tree(move_down=True)


	def focus_tree(self, move_up=False, move_down=False):

		try:

			tree: ttk.Treeview = self.notebook.nametowidget(self.notebook.select()).tree
			children = tree.get_children()
			if tree.focus() == "" or len(tree.selection()) < 1:
				tree.focus(children[0])
				tree.selection_add([children[0]])
			elif self.focus_get() is not tree:
				current_selection = tree.selection()[0]
				if current_selection in children:
					current_selection_index = children.index(current_selection)
					tree.selection_remove([current_selection])
					next_selection = None
					if move_up:
						next_selection = [children[current_selection_index - 1]]
					elif move_down:
						next_selection = [children[current_selection_index + 1]]
					if next_selection:
						tree.selection_add(next_selection)
						tree.focus(next_selection)
			tree.focus_set()

		except (AttributeError, ValueError, IndexError) as e:

			show_error(e, no_ui=True)


	def switch_tab(self, left=False):

		try:

			right = not left

			current_focus = self.focus_get()

			if type(current_focus) is ttk.Treeview and self.notebook.tab(self.notebook.select(), "text") == "Files":
				tree: ttk.Treeview = current_focus
				selection = tree.selection()
				if len(selection) > 0:
					selection = selection[0]
					if left and not (selection in tree.get_children("") and not tree.item(selection, "open")):
						return
					elif right and len(tree.get_children(selection)) > 0:
						return
			elif type(current_focus) is ttk.Entry:
				return

			self.notebook.focus_set()

			all_tabs = list(self.notebook.tabs())
			all_tabs.extend(all_tabs)
			current_tab = self.notebook.select()
			current_tab_index = all_tabs.index(current_tab)
			next_tab = all_tabs[current_tab_index + (-1 if left else 1)]

			self.notebook.select(next_tab)

		except IndexError as e:

			show_error(e, no_ui=True)


	def update_window_size(self):

		try:

			# Check if UI is destoyed and stop updating window size if so
			if not self.winfo_exists(): #self.destroyed:
				return

			# Update the UI to make sure `winfo` calls are correct
			sc4mp_ui.update()

			# Resize notebook
			inner_frame = self.notebook.nametowidget(self.notebook.select())
			if type(inner_frame) is tk.Frame:
				notebook_width = 370
				notebook_height = 361
			else:
				notebook_width = inner_frame.winfo_width()
				notebook_height = inner_frame.winfo_height()
			self.notebook.configure(width=notebook_width, height=notebook_height)

			# Get old window width, height, x, y
			old_window_width = self.winfo_width()
			old_window_height = self.winfo_height()
			old_window_x = self.winfo_x()
			old_window_y = self.winfo_y()

			# Set new window width, height, x, y
			new_window_width = notebook_width + 20
			new_window_height = notebook_height + 80
			new_window_x = old_window_x + int((old_window_width - new_window_width) / 2)
			new_window_y = old_window_y + int((old_window_height - new_window_height) / 2)

			# Resize the window
			self.maxsize(new_window_width, new_window_height)
			self.minsize(new_window_width, new_window_height)
			self.geometry(f"{new_window_width}x{new_window_height}+{new_window_x}+{new_window_y}")

			self.after(100, self.update_window_size)

		except Exception as e:

			show_error(e, no_ui=True)


	def reset_entrybox(self, entrybox: ttk.Entry, text: str):

		try:

			if entrybox.get() != text:
				entrybox.delete(0, "end")
				entrybox.insert(0, text)

			self.after(100, lambda: self.reset_entrybox(entrybox, text))

		except Exception as e:

			show_error(e, no_ui=True)


	def destroy(self):

		global sc4mp_server_details_ui_last_tab_index

		try:
			sc4mp_server_details_ui_last_tab_index = self.notebook.index(self.notebook.select())
		except Exception:
			pass

		self.destroyed = True

		return super().destroy()


	def chain_functions(self, functions, delay=100):

		if self.destroyed:
			return
		else:
			try:
				functions[0]()
			except Exception:
				self.after(delay, lambda: self.chain_functions(functions, delay=delay))
			else:
				functions.pop(0)
				if len(functions) > 0:
					self.after(delay, lambda: self.chain_functions(functions, delay=delay))


	def load_json(self, *args, **kwargs):

		while not self.destroyed:
			try:
				return load_json(*args, **kwargs)
			except json.decoder.JSONDecodeError:
				time.sleep(1)


	def create_notebook_frames(self):

		try:

			self.time = self.server.time()

			self.create_mayors_frame()
			self.create_cities_frame()
			# self.create_files_frame()

		except Exception as e:

			show_error(f"An error occurred while creating notebook frames.\n\n{e}", no_ui=True)


	def create_mayors_frame(self):


		regions_directory: Path = Path(SC4MP_LAUNCHPATH) / "_Temp" / "ServerList" / self.server.server_id / "Regions"

		if not regions_directory.exists():
			return

		mayors = {}
		for region in os.listdir(regions_directory):

			region_database: Union[dict, None] = self.load_json(regions_directory / region / "_Database" / "region.json")

			if not region_database:
				continue

			for entry in region_database.values():
				if entry is not None:
					user_id = entry.get("owner", None)
					if user_id is not None:

						mayors.setdefault(user_id, {})

						mayors[user_id].setdefault("name", "Defacto")

						mayors[user_id].setdefault("last_online", None)
						if mayors[user_id]["last_online"] is None or datetime.strptime(entry["modified"], "%Y-%m-%d %H:%M:%S") > datetime.strptime(mayors[user_id]["last_online"], "%Y-%m-%d %H:%M:%S"):
							if entry["mayor_name"] != entry.get("last_mayor_name", None):
								mayors[user_id]["name"] = entry["mayor_name"]
							mayors[user_id]["last_online"] = entry["modified"]

						mayors[user_id].setdefault("residential_population", 0)
						mayors[user_id]["residential_population"] += entry["residential_population"]

						mayors[user_id].setdefault("commercial_population", 0)
						mayors[user_id]["commercial_population"] += entry["commercial_population"]

						mayors[user_id].setdefault("industrial_population", 0)
						mayors[user_id]["industrial_population"] += entry["industrial_population"]

						mayors[user_id].setdefault("total_population", 0)
						mayors[user_id]["total_population"] += entry["population"]

						mayors[user_id].setdefault("mayor_rating", 0)
						mayors[user_id]["mayor_rating"] += entry["residential_population"] * entry["mayor_rating"]

						mayors[user_id].setdefault("tiles_claimed", 0)
						mayors[user_id]["tiles_claimed"] += 1

						mayors[user_id].setdefault("area_claimed", 0)
						mayors[user_id]["area_claimed"] += entry["size"] ** 2

						mayors[user_id].setdefault("funds", 0)
						mayors[user_id]["funds"] += entry.get("total_funds", 0)

		for entry in mayors.values():
			if entry["residential_population"] > 0:
				entry["mayor_rating"] = round(entry["mayor_rating"] / entry["residential_population"])
			else:
				entry["mayor_rating"] = 0

		m = {}
		for user_id, entry in mayors.items():
			m[user_id] = [
				entry["name"],
				entry["area_claimed"],
				entry["mayor_rating"],
				entry['funds'],
				entry['residential_population'],
				entry['commercial_population'],
				entry['industrial_population'],
				entry['last_online'],
			]
		mayors = m

		if len(mayors.values()) < self.server.stat_mayors:
			raise ClientException("Wrong number of mayors.")

		columns = [
			(
				"#0",
				"Name",
				250,
				"w"
			),
			(
				"#1",
				"Claimed",
				100,
				"center"
			),
			(
				"#2",
				"Rating",
				100,
				"center"
			),
			(
				"#3",
				"Funds",
				100,
				"center"
			),
			(
				"#4",
				"Residential",
				100,
				"center"
			),
			(
				"#5",
				"Commercial",
				100,
				"center"
			),
			(
				"#6",
				"Industrial",
				100,
				"center"
			),
			(
				"#7",
				"Online",
				100,
				"center"
			),
			(
				"#8",
				"⠀",
				1000,
				"center"
			)
		]

		formats = [
			lambda data: data,
			lambda data: f"{data}km²",
			lambda data: data,
			lambda data: f"§{data:,}",
			lambda data: f"{data:,}",
			lambda data: f"{data:,}",
			lambda data: f"{data:,}",
			lambda data: format_time_ago(datetime.strptime(data, "%Y-%m-%d %H:%M:%S"), now=self.time),
		]

		self.mayors_frame = StatisticsTreeUI(self.notebook, data=mayors, columns=columns, formats=formats)

		self.mayors_frame.tree["displaycolumns"] = ["#7", "#8"]
		self.mayors_frame.button.configure(command=self.expand_mayors_treeview, text="Expand")

		self.notebook.add(self.mayors_frame, text="Mayors")


	def expand_mayors_treeview(self):

		self.mayors_frame.tree["displaycolumns"] = "#all"
		self.mayors_frame.button.configure(command=self.collapse_mayors_treeview, text="Collapse")

		#self.notebook.bind("<<NotebookTabChanged>>", lambda event: self.on_notebook_tab_changed(self.collapse_mayors_treeview))

		#self.after(200, lambda: center_window(self))


	def collapse_mayors_treeview(self):

		self.mayors_frame.tree["displaycolumns"] = ["#7", "#8"]
		self.mayors_frame.button.configure(command=self.expand_mayors_treeview, text="Expand")

		#self.after(200, lambda: center_window(self))


	def create_cities_frame(self):


		regions_directory: Path = Path(SC4MP_LAUNCHPATH) / "_Temp" / "ServerList" / self.server.server_id / "Regions"

		if not regions_directory.exists():
			return

		cities = {}
		for region in os.listdir(regions_directory):

			region_database: Union[dict, None] = self.load_json(regions_directory / region / "_Database" / "region.json")

			if not region_database:
				continue

			for coords, entry in region_database.items():

				if entry is not None:

					city_id = f"{region.replace(' ', '_')}_{coords}"

					city_name = entry.get("city_name", "New City")
					mayor_name = entry.get("mayor_name", "Defacto")

					if entry.get("gamemode", 1) < 1:
						continue

					s = entry.get("size")
					if s == 1:
						size = "Small"
					elif s == 2:
						size = "Medium"
					elif s == 4:
						size = "Large"
					else:
						size = "None"

					modified = entry.get('modified', None)
					if modified:
						modified = datetime.strptime(modified, "%Y-%m-%d %H:%M:%S")
					else:
						modified = datetime.now() - timedelta(days=400000)

					cities[city_id] = [
						city_name,
						mayor_name,
						size,
						entry.get('mayor_rating', 0),
						entry.get('total_funds', 0),
						entry.get('residential_population', 0),
						entry.get('commercial_population', 0),
						entry.get('industrial_population', 0),
						modified,
					]

		columns = [
			(
				"#0",
				"Name",
				250,
				"w"
    		),
			(
				"#1",
				"Mayor",
				150,
				"w"
    		),
			(
				"#2",
				"Size",
				100,
				"center"
    		),
		    (
				"#3",
				"Rating",
				100,
				"center"
    		),
			(
				"#4",
				"Funds",
				100,
				"center"
    		),
			(
				"#5",
				"Residential",
				100,
				"center"
    		),
			(
				"#6",
				"Commercial",
				100,
				"center"
    		),
			(
				"#7",
				"Industrial",
				100,
				"center"
    		),
			(
				"#8",
				"Modified",
				100,
				"center"
    		),
			(
				"#9",
				"⠀",
				1000,
				"center"
			)
		]

		formats = [
			lambda data: data,
			lambda data: data,
			lambda data: data,
			lambda data: f"{data}",
			lambda data: f"§{data:,}",
			lambda data: f"{data:,}",
			lambda data: f"{data:,}",
			lambda data: f"{data:,}",
			lambda data: format_time_ago(data, now=self.time),
		]

		self.cities_frame = StatisticsTreeUI(self.notebook, columns=columns, formats=formats, data=cities)

		self.cities_frame.tree["displaycolumns"] = ["#8", "#9"]

		self.cities_frame.button.configure(command=self.expand_cities_treeview, text="Expand")

		self.notebook.add(self.cities_frame, text="Cities")


	def expand_cities_treeview(self):

		self.cities_frame.tree["displaycolumns"] = "#all"
		self.cities_frame.button.configure(command=self.collapse_cities_treeview, text="Collapse")


	def collapse_cities_treeview(self):

		self.cities_frame.tree["displaycolumns"] = ["#8", "#9"]
		self.cities_frame.button.configure(command=self.expand_cities_treeview, text="Expand")


	def create_files_frame(self):

		try:

			self.files_frame = StatisticsTreeUI(self.notebook, columns=[
				(
					"#0",
					"Name",
					250,
					"w"
				),
				(
					"#1",
					"Download",
					100,
					"center"
				),
				(
					"#2",
					"⠀",
					1000,
					"center"
				)
			])

			self.files_frame.tree.tag_configure('cached', foreground='green')
			#self.files_frame.tree.tag_configure('red', foreground='red')

			files = {}

			for request in ["Plugins", "Regions"]:

				s = self.server.socket()

				if not self.server.private:
					s.send(request.lower().encode())
				else:
					s.send(f"{request.lower()} {SC4MP_VERSION} {self.server.user_id} {self.server.password}".encode())

				file_table = s.recv_json()

				s.close()

				for entry in file_table:

					md5 = entry[0]
					size = entry[1]
					path = entry[2]

					path = list(Path(path).parts)
					path.insert(0, request)

					entry = files
					while len(path) > 1:
						d = path.pop(0)
						entry.setdefault(d, {})
						entry = entry[d]

					d = path.pop(0)

					download_size = size
					cached_file = SC4MP_LAUNCHPATH / "_Cache" / md5

					if cached_file.exists():
						download_size -= cached_file.stat().st_size

					entry[d] = [
						download_size
					]

			#update_json("test.json", files)

			self.populate_files_treeview(self.files_frame.tree, data=files)

			self.files_frame.button.configure(command=self.expand_files_treeview, text="Expand")

			self.notebook.add(self.files_frame, text="Files")

		except Exception as e:

			show_error(e, no_ui=True)


	def populate_files_treeview(self, tree=None, parent="", data={}):

		total_download_size = 0

		for key in sorted(data.keys()):

			value = data[key]

			download_size = 0

			if isinstance(value, dict):

				# Insert parent node
				node = tree.insert(parent, 'end', text=key, values=[""], image=self.folder_icon)

				# Recursively add children
				download_size = self.populate_files_treeview(tree, node, value)

				#tree.item(parent, values=[format_download_size(download_size)])

			elif isinstance(value, list):

				download_size = value[0]

				# Insert leaf node
				tree.insert(parent, 'end', text=key, values=[format_download_size(download_size)], image=self.file_icon)

			total_download_size += download_size

		if parent:
			tree.item(parent, values=[format_download_size(total_download_size)])

		return total_download_size


	def expand_files_treeview(self):

		self.expand_files_treeview_helper(self.files_frame.tree)

		self.files_frame.adjust_tree_column_widths()

		self.files_frame.button.configure(text="Collapse", command=self.collapse_files_treeview)


	def expand_files_treeview_helper(self, tree, parent=""):

		tree.item(parent, open=True)

		children = tree.get_children(parent)
		for child in children:
			self.expand_files_treeview_helper(tree, child)


	def collapse_files_treeview(self):

		self.collapse_files_treeview_helper(self.files_frame.tree)

		self.files_frame.tree.column("#0", width=250)

		self.files_frame.button.configure(text="Expand", command=self.expand_files_treeview)


	def collapse_files_treeview_helper(self, tree, parent=""):

		tree.item(parent, open=False)

		children = tree.get_children(parent)
		for child in children:
			self.collapse_files_treeview_helper(tree, child)


class StatisticsTreeUI(tk.Frame):


	def __init__(self, *args, columns=[], formats=[], data={}, sort=-1, reverse=True, **kwargs):


		super().__init__(*args, **kwargs)

		self.columns = columns
		self.formats = formats
		self.data = data
		self.sort = sort
		self.reverse = reverse
		self.query = ""


		# Tree frame

		self.tree_frame = tk.Frame(self)
		self.tree_frame.grid(row=0, column=0, columnspan=2)


		# Tree canvas

		self.tree_canvas = tk.Canvas(self.tree_frame, width=350, height=323, bg="white", highlightthickness=0)
		self.tree_canvas.pack(side="left")


		# Tree

		column_ids = []
		for column in columns:
			column_ids.append(column[0])
		column_ids = tuple(column_ids[1:])

		self.tree = ttk.Treeview(self.tree_canvas, columns=column_ids, selectmode="browse", height=15)
		self.tree.bind("<<TreeviewOpen>>", self.on_item_expand)
		self.tree.bind("<<TreeviewClose>>", self.on_item_expand)
		self.tree.bind("<Double-1>", self.on_click)
		self.tree.bind("<Button-1>", self.on_click)

		for column in columns:
			column_id = column[0]
			column_name = column[1]
			column_width = column[2]
			column_anchor = column[3]
			self.tree.column(column_id, width=column_width, anchor=column_anchor, stretch=False)
			self.tree.heading(column_id, text=column_name, command=lambda index=columns.index(column): self.on_header_click(index))

		self.sort_data()
		self.populate_treeview()

		#self.master.configure(width=sum([column[2] for column in columns]))
		self.tree.pack()
		self.tree_canvas.create_window(0, 0, window=self.tree, anchor="nw")

		self.after(100, self.filter_treeview)


		# Scrollbar

		self.scrollbar = ttk.Scrollbar(self.tree_frame, orient ="vertical", command=self.tree.yview)
		self.scrollbar.pack(side="right", fill="y")
		self.tree.configure(yscrollcommand=self.scrollbar.set)


		# Button

		self.button = ttk.Button(self, text="Button")
		self.button.grid(row=1, column=0, sticky="nw", padx=(0,10), pady=(10,0))


		# Entry

		self.entry = ttk.Entry(self)
		self.entry.grid(row=1, column=1, sticky="ne", padx=(10,15), pady=(12, 0))


	def sort_data(self):

		self.data = {key:entry for key, entry in sorted(self.data.items(), key=lambda item: item[1][self.sort], reverse=self.reverse)}


	def populate_treeview(self, parent=""):

		# Get all child items of the parent item
		children: list[str] = list(self.tree.get_children(parent))

		# Set index for insertion
		index = 0

		# Loop through each item, format it, and add it to the tree
		for item, entry in self.data.items():

			# Generate search field for query
			field = ""
			for value in entry:
				if type(value) is str:
					field += value

			# Format the data
			entry = entry.copy()
			for i in range(len(entry)):
				try:
					entry[i] = self.formats[i](entry[i])
				except Exception as e:
					entry[i] = f"ERROR: {e}"

			# Divide the entry into text (column #0) and values (columns #1)
			text: str = entry[0]
			values = entry[1:]

			# If item satisfies the query
			if len(self.query) < 1 or self.query.lower() in field.lower():

				# If item in tree
				if item not in children:

					# Insert the item into the tree
					self.tree.insert("", index, id=item, text=text, values=values)
					children.insert(index, item)

				# Increment the index for insertion
				index += 1

			# If item does not satisfy query
			else:

				# If item in tree
				if item in children:

					# Remove the item
					self.tree.delete(item)
					children.remove(item)


	def filter_treeview(self):

		try:

			query = self.entry.get()

			if query != self.query:

				self.query = query

				self.populate_treeview()

		except Exception as e:

			show_error(f"An error occurred while filtering.\n\n{e}", no_ui=True)

		# Continue filtering periodically
		self.after(100, self.filter_treeview)


	def on_click(self, event):

		region = self.tree.identify_region(event.x, event.y)
		if region == "separator":
			return "break"


	def on_item_expand(self, event):

		th.Thread(target=self.adjust_tree_column_widths).start()


	def on_header_click(self, index):

		# Get current selection (to be reselected after sorting)
		selection = self.tree.selection()

		# Set sort mode
		if index == self.sort:
			self.reverse = not self.reverse
		else:
			if self.columns[index][1] in ["Name", "Mayor"]:
				self.reverse = False
			else:
				self.reverse = True
		self.sort = index

		# Clear the tree
		for item in self.tree.get_children(""):
			self.tree.delete(item)

		# Sort the data
		self.sort_data()

		# Populate the tree
		self.populate_treeview()

		# Re-add the selection (if any)
		if len(selection) > 0:
			self.tree.selection_add(selection)
			self.tree.focus(selection[0])


	def adjust_tree_column_widths(self):
		"""
		Adjusts column widths on the TreeView to fit contents.

		Trash code written by Chat-GPT
		"""

		try:

			time.sleep(.2) # Give time for the item to actually expand

			tree = self.tree

			# Get the style used in the Treeview
			font_name = "TkDefaultFont"
			font = tkfont.nametofont(font_name)

			indent = 40  # Default indentation for Treeview items (can be customized)

			# Adjust the #0 column (tree column)
			max_width = tree.column("#0", option="width") #font.measure(tree.heading("#0")["text"])  # Start with header width

			def calculate_width(item, level=0):

				nonlocal max_width

				children = tree.get_children(item)

				# Calculate the width of the item's text in the #0 column
				cell_content = tree.item(item, "text")
				item_width = font.measure(cell_content) + (level * indent)
				max_width = max(max_width, item_width)

				# Recursively calculate widths for child items
				if tree.item(item, "open"):
					for child in children:
						calculate_width(child, level + 1)

			# Process root-level items and their children for #0 column
			for root_item in tree.get_children(""):
				calculate_width(root_item)

			# Set the #0 column width to the calculated maximum
			tree.column("#0", width=min(1000, max_width))

			# Adjust other columns
			#for col in tree["columns"]:

			#	max_width = tree.column(col, option="width") #font.measure(col)  # Start with column header width

			#	def calculate_column_width(item, level=0):

			#		nonlocal max_width

			#		# Calculate the width of the current item's content in this column
			#		cell_content = tree.set(item, col)
			#		item_width = font.measure(cell_content)
			#		max_width = max(max_width, item_width)

			#		# Recursively calculate widths for child items
			#		if tree.item(item, "open"):
			#			for child in tree.get_children(item):
			#				calculate_column_width(child, level + 1)

			#	# Process root-level items and their children for each column
			#	for root_item in tree.get_children(""):
			#		calculate_column_width(root_item)

			#	# Set the column width to the calculated maximum
			#	tree.column(col, width=max_width)

		except Exception as e:

			show_error(f"Failed to adjust column widths.\n\n{e}", no_ui=True)


	def get_tree_width(self):

		width = self.tree.column("#0", "width")

		for column in self.tree["columns"]:
			try:
				if self.tree.heading(column, "text") != "⠀":
					width += self.tree.column(column, option="width")
			except:
				pass

		return width


	def winfo_width(self):

		#self.scrollbar.lift()

		tree_width = self.get_tree_width()

		self.tree_canvas.configure(width=tree_width - 2)

		return tree_width + 20


	def winfo_height(self):

		return 361


def tk_safe(text: str) -> str:
	"""Replaces characters Tk can't show (eg. emoji, which are above U+FFFF) with U+FFFD, since inserting them raises an error."""

	characters = []
	for character in str(text):
		if ord(character) <= 0xFFFF:
			characters.append(character)
		else:
			characters.append("\ufffd")
	return "".join(characters)


def chat_name_color(name: str, user_id: Optional[str] = None) -> int:
	"""Returns the index in `GameMonitorUI.CHAT_NAME_COLORS` of a player's name color, which is the same in the Chat tab and the game's chat panel."""

	return int(hashlib.md5((user_id or name).encode()).hexdigest(), 16) % len(GameMonitorUI.CHAT_NAME_COLORS)


class GameMonitorUI(tk.Toplevel):


	# Colors for player names in chat, from SimCity 4's zone and data view colors (darkened to read on white)
	CHAT_NAME_COLORS = [
		"#2e7d32",	# residential
		"#1565c0",	# commercial
		"#a66300",	# industrial
		"#6a3d9a",	# civic
		"#00796b",	# utilities
		"#b23a1e",	# fire
		"#5d7a1f",	# parks
		"#0d47a1",	# water
		"#8d4f2b",	# transportation
		"#ad1457",	# health
		"#37474f",	# police
		"#7b5e00",	# farms
	]

	# Messages from the same player within this many seconds are grouped under one name
	CHAT_GROUP_SECONDS = 300


	def __init__(self, parent):


		# Parameters
		self.parent = parent

		# Init
		super().__init__()
		self.withdraw()

		# Title
		self.title(SC4MP_TITLE)

		# Icon
		self.iconphoto(False, tk.PhotoImage(file=SC4MP_ICON))

		# Geometry
		self.geometry(f"420x280+{sc4mp_game_monitor_x}+{sc4mp_game_monitor_y}")
		self.minsize(420, 280)
		self.columnconfigure(0, weight=1)
		self.rowconfigure(1, weight=1)

		# Protocol
		self.protocol("WM_DELETE_WINDOW", self.delete_window)

		# Status label
		self.label = tk.Label(self, text="", wraplength=400)	# wrap long messages to fit the narrowest window
		self.label.grid(column=0, row=0, columnspan=2, padx=10, pady=(12,8), sticky="n")

		# Tabs
		self.notebook = ttk.Notebook(self)
		self.notebook.grid(column=0, row=1, columnspan=2, padx=10, pady=0, sticky="nsew")
		self.notebook.bind("<<NotebookTabChanged>>", lambda event: self.chat_tab_changed())

		# Chat tab
		self.chat_frame = tk.Frame(self.notebook)
		self.chat_frame.columnconfigure(0, weight=1)
		self.chat_frame.rowconfigure(0, weight=1)
		self.notebook.add(self.chat_frame, text="Chat")

		# Chat messages
		font = tkfont.nametofont("TkDefaultFont")
		self.chat_fonts = {
			"name": font.copy(),
			"time": font.copy(),
			"day": font.copy(),
			"info": font.copy(),
		}
		self.chat_fonts["name"].configure(weight="bold")
		size = font.cget("size")
		if size > 0:
			self.chat_fonts["time"].configure(size=size - 1)
		else:
			self.chat_fonts["time"].configure(size=size + 1)	# negative sizes are in pixels, so this makes it smaller too
		self.chat_fonts["day"].configure(size=self.chat_fonts["time"].cget("size"))
		self.chat_fonts["info"].configure(slant="italic")
		self.chat_frame.text = tk.Text(self.chat_frame, wrap="word", state="disabled", font=font, background="white", relief="flat", borderwidth=0, highlightthickness=0, padx=12, pady=8, cursor="arrow", spacing1=0, spacing3=2)
		self.chat_frame.text.grid(column=0, row=0, sticky="nsew")
		self.chat_frame.text.tag_configure("header", spacing1=8)
		self.chat_frame.text.tag_configure("time", font=self.chat_fonts["time"], foreground="#8a8a8a")
		self.chat_frame.text.tag_configure("day", font=self.chat_fonts["day"], foreground="#8a8a8a", justify="center", spacing1=10, spacing3=2)
		self.chat_frame.text.tag_configure("info", font=self.chat_fonts["info"], foreground="#8a8a8a", spacing1=6)
		for index, color in enumerate(self.CHAT_NAME_COLORS):
			self.chat_frame.text.tag_configure(f"name{index}", font=self.chat_fonts["name"], foreground=color)

		# Chat scrollbar
		self.chat_frame.scrollbar = ttk.Scrollbar(self.chat_frame, orient="vertical", command=self.chat_frame.text.yview)
		self.chat_frame.scrollbar.grid(column=1, row=0, sticky="ns")
		self.chat_frame.text["yscrollcommand"] = self.chat_frame.scrollbar.set

		# Chat input
		self.chat_frame.input = tk.Frame(self.chat_frame, background="white", highlightbackground="#c8c8c8", highlightcolor="#7a9cc6", highlightthickness=1)
		self.chat_frame.input.grid(column=0, row=1, columnspan=2, padx=8, pady=8, sticky="ew")
		self.chat_frame.input.columnconfigure(0, weight=1)
		validate = (self.register(lambda text: len(text) <= 200), "%P")
		self.chat_frame.entry = tk.Entry(self.chat_frame.input, relief="flat", borderwidth=0, background="white", font=font, validate="key", validatecommand=validate)
		self.chat_frame.entry.grid(column=0, row=0, padx=(8,4), pady=6, sticky="ew")
		self.chat_frame.entry.bind("<Return>", lambda event: self.send_chat())
		self.chat_frame.entry.bind("<FocusIn>", lambda event: self.chat_placeholder(False))
		self.chat_frame.entry.bind("<FocusOut>", lambda event: self.chat_placeholder(True))
		self.chat_frame.button = ttk.Button(self.chat_frame.input, text="Send", width=7, command=self.send_chat)
		self.chat_frame.button.grid(column=1, row=0, padx=(0,4), pady=4, sticky="e")
		self.chat_placeholder_text = "Message other mayors"
		self.chat_placeholder_shown = False
		self.chat_placeholder(True)

		# Chat state
		self.chat_last_user_id = None
		self.chat_last_city = None
		self.chat_last_time = None
		self.chat_unread = 0
		self.chat_batch = None	# the lines gathered by `chat_batch_start`
		self.chat_lock = th.Lock()

		# Guests can't chat on servers that don't let them, and neither can players on servers with chat turned off
		if (self.parent.guest and not self.parent.guest_chat) or not getattr(self.parent.server, "chat_enabled", False):
			self.chat_placeholder(False)	# remove "Message other mayors" so the reason below is shown instead
			if self.parent.guest and not self.parent.guest_chat:
				self.chat_placeholder_text = "Guests can't chat"
			else:
				self.chat_placeholder_text = "Chat is turned off on this server"
			self.chat_placeholder(True)
			self.chat_frame.entry["state"] = tk.DISABLED
			self.chat_frame.button["state"] = tk.DISABLED

		# Server tab
		self.server_info = tk.Frame(self.notebook, background="white")
		self.server_info.columnconfigure(0, weight=1)
		self.notebook.add(self.server_info, text="Server")

		# Description label
		self.description_label = ttk.Label(self.server_info, background="white", wraplength=400)
		self.description_label.grid(row=0, column=0, rowspan=1, columnspan=1, padx=12, pady=(12,0), sticky="nw")
		self.description_label['text'] = ""

		# URL label
		self.url_label = tk.Label(self.server_info, fg="blue", cursor="hand2", background="white")
		self.url_label.grid(row=1, column=0, columnspan=1, padx=12, pady=8, sticky="nw")
		self.url_label['text'] = ""
		self.url_label.bind("<Button-1>", lambda e:webbrowser.open_new_tab(format_url(self.url_label["text"])))

		# Ping frame (address on the left, ping on the right)
		self.ping_frame = tk.Frame(self)
		self.ping_frame.grid(column=0, row=2, columnspan=2, padx=10, pady=(4,8), sticky="ew")
		self.ping_frame.columnconfigure(1, weight=1)
		self.ping_frame.left = tk.Label(self.ping_frame, text="", fg="gray")
		self.ping_frame.left.grid(column=0, row=0, sticky="w")
		self.ping_frame.right = tk.Label(self.ping_frame, text="", fg="gray")
		self.ping_frame.right.grid(column=1, row=0, sticky="e")


	def chat_placeholder(self, show):

		entry = self.chat_frame.entry
		state = entry["state"]
		entry["state"] = tk.NORMAL
		if show and not entry.get():
			entry.insert(0, self.chat_placeholder_text)
			entry["foreground"] = "#9a9a9a"
			self.chat_placeholder_shown = True
		elif not show and self.chat_placeholder_shown:
			entry.delete(0, "end")
			entry["foreground"] = "black"
			self.chat_placeholder_shown = False
		entry["state"] = state


	def chat_batch_start(self):
		"""Gathers the chat lines added from now on, until `chat_batch_end` adds them all at once."""

		with self.chat_lock:
			self.chat_batch = []


	def chat_batch_end(self):

		with self.chat_lock:
			lines = self.chat_batch
			self.chat_batch = None
		if lines:
			self.after(0, lambda: self.chat_insert_lines(lines))


	def add_chat_message(self, name, message, timestamp=None, user_id=None, city=None, own=False):
		"""Adds a chat message (see `chat_insert_message`). Can be called from any thread."""

		self.chat_add(self.chat_insert_message, name, message, timestamp, user_id, city, own)


	def add_chat_info(self, message):
		"""Adds a line about the server or chat (eg. a player joining), in italics. Can be called from any thread."""

		self.chat_add(self.chat_insert_info, message)


	def chat_add(self, function, *args):

		# Tk redraws between calls made from another thread, so the chat would visibly scroll through lines added one at a time (eg. the chat history when joining); instead, lines are added in a single callback on Tk's thread
		with self.chat_lock:
			if self.chat_batch is not None:
				self.chat_batch.append((function, args))
				return
		self.after(0, lambda: self.chat_insert_lines([(function, args)]))


	def chat_insert_lines(self, lines):
		"""Adds chat lines (functions that add a line, with their arguments) at once, and scrolls to the end once after them."""

		text = self.chat_frame.text

		# Only scroll to the new lines if the player hasn't scrolled up to read older ones
		at_bottom = text.yview()[1] >= 0.999

		for function, args in lines:
			try:
				function(*args)
			except Exception as e:
				show_error(f"Unable to show a chat message.\n\n{e}", no_ui=True)

		if at_bottom:
			text.see("end")

		# Show the unread messages on the tab once, not after each one
		if self.chat_unread:
			self.notebook.tab(self.chat_frame, text=f"Chat ({self.chat_unread})")


	def chat_insert_message(self, name, message, timestamp=None, user_id=None, city=None, own=False):
		"""Adds a chat message. Messages from the same player close together are grouped under one name (with the city they saved most recently, if any), and a line with the day is added when the day changes."""

		text = self.chat_frame.text
		if timestamp:
			sent = datetime.fromtimestamp(timestamp)
		else:
			sent = datetime.now()
		name = tk_safe(name)
		message = tk_safe(message)
		if city:
			city = tk_safe(city)
		else:
			city = None

		text["state"] = tk.NORMAL

		# Day
		if self.chat_last_time is None or sent.date() != self.chat_last_time.date():
			today = datetime.now().date()
			if sent.date() == today:
				day = "Today"
			elif sent.date() == today - timedelta(days=1):
				day = "Yesterday"
			else:
				day = f"{sent.strftime('%A, %B')} {sent.day}"
			self.chat_insert_line(day, "day")
			self.chat_last_user_id = None

		# Name and time, unless the same player sent the last message a moment ago
		if user_id is None or user_id != self.chat_last_user_id or city != self.chat_last_city or (sent - self.chat_last_time).total_seconds() > self.CHAT_GROUP_SECONDS:
			color = chat_name_color(name, user_id)
			self.chat_insert_line(name, (f"name{color}", "header"))
			if own:
				text.insert("end", " (You)", ("time", "header"))	# the player's own messages, found by user ID since names can be shared
			if city:
				text.insert("end", " of " + city, ("time", "header"))
			text.insert("end", "  " + sent.strftime("%H:%M"), ("time", "header"))

		self.chat_insert_line(message, "message")

		text["state"] = tk.DISABLED

		self.chat_last_user_id = user_id
		self.chat_last_city = city
		self.chat_last_time = sent

		# Count unread messages on the tab while another tab is open, but not the player's own
		if not own and self.notebook.select() != str(self.chat_frame):
			self.chat_unread += 1


	def chat_insert_info(self, message):

		message = tk_safe(message)
		text = self.chat_frame.text
		text["state"] = tk.NORMAL
		self.chat_insert_line(message, "info")
		text["state"] = tk.DISABLED
		self.chat_last_user_id = None


	def chat_insert_line(self, line, tags):

		text = self.chat_frame.text
		if text.index("end-1c") != "1.0":
			text.insert("end", "\n")
		text.insert("end", line, tags)


	def chat_tab_changed(self):

		if self.notebook.select() == str(self.chat_frame):
			self.chat_unread = 0
			self.notebook.tab(self.chat_frame, text="Chat")


	def send_chat(self):

		if self.chat_placeholder_shown:
			return

		message = self.chat_frame.entry.get().strip()
		if not message:
			return

		self.chat_frame.entry.delete(0, "end")

		# Send in the background, so the window doesn't freeze while connecting
		def send():
			try:
				self.parent.send_chat(message)
			except Exception as e:
				show_error(e, no_ui=True)
				try:
					self.add_chat_info(f"Your message wasn't sent. {e}")
				except Exception:
					pass

		th.Thread(target=send, daemon=True).start()


	def delete_window(self):

		if not sc4mp_config["GENERAL"]["allow_game_monitor_exit"]:
			if sc4mp_allow_game_monitor_exit_if_error:
				try:
					process_exists("simcity 4.exe")
					return
				except Exception:
					pass
		if messagebox.askokcancel(title=SC4MP_TITLE, message="Disconnect from the server?\n\nAll unsaved changes will be lost.", icon="warning"):
			global sc4mp_game_exit_ovveride
			sc4mp_game_exit_ovveride = True
			self.parent.end = True
			self.destroy()


	def destroy(self):

		global sc4mp_game_monitor_x, sc4mp_game_monitor_y

		try:
			sc4mp_game_monitor_x = self.winfo_x()
			sc4mp_game_monitor_y = self.winfo_y()
		except Exception:
			pass

		return super().destroy()


class GameMonitorMapUI(tk.Toplevel):



	def __init__(self):


		print("Initializing...")

		# Init
		super().__init__()

		# Title
		self.title(SC4MP_TITLE)

		# Icon
		self.iconphoto(False, tk.PhotoImage(file=SC4MP_ICON))

		# Geometry
		self.geometry("400x400")
		self.minsize(443, 600)
		self.maxsize(443, 600)
		self.grid()

		# Protocol
		self.protocol("WM_DELETE_WINDOW", self.disable)

		# Status label
		self.label = tk.Label(self)
		self.label.grid(row=0, column=0, padx=10, pady=20, sticky="n")
		#self.label.grid(row=0, column=0, padx=10, pady=10, sticky="ew")

		# Canvas
		self.canvas_frame = tk.Frame(self)
		self.canvas_frame.grid(row=1, column=0, padx=15, pady=0, sticky="nw") #, sticky="ewns")
		self.canvas = tk.Canvas(self.canvas_frame, width=408, height=408, bg="white", highlightthickness=0)
		self.canvas_horizontal_scrollbar = tk.Scrollbar(self.canvas_frame, orient="horizontal")
		self.canvas_horizontal_scrollbar.pack(side="bottom", fill="x")
		self.canvas_horizontal_scrollbar.config(command=self.canvas.xview)
		self.canvas_vertical_scrollbar = tk.Scrollbar(self.canvas_frame)
		self.canvas_vertical_scrollbar.pack(side="right", fill="y")
		self.canvas_vertical_scrollbar.config(command=self.canvas.yview)
		self.canvas.config(xscrollcommand=self.canvas_horizontal_scrollbar.set, yscrollcommand=self.canvas_vertical_scrollbar.set)
		self.canvas.pack(side="left", expand=True, fill="both")

		# Status frame
		#self.status_frame = tk.Frame(self)
		#self.status_frame.grid(column=0, row=0, rowspan=1, columnspan=1, padx=0, pady=0, sticky="w")

		# Status label left
		#self.status_frame.left = ttk.Label(self.status_frame, text="Status:")
		#self.status_frame.left.grid(column=0, row=0, rowspan=1, columnspan=1, padx=10, pady=10, sticky="w")

		# Status label right
		#self.status_frame.right = ttk.Label(self.status_frame, text="")
		#self.status_frame.right.grid(column=1, row=0, rowspan=1, columnspan=1, padx=0, pady=10, sticky="w")
		#self.label = self.status_frame.right

		# Ping frame
		#self.ping_frame = tk.Frame(self)
		#self.ping_frame.grid(column=0, row=1, rowspan=1, columnspan=1, padx=0, pady=0, sticky="w")

		# Ping label left
		#self.ping_frame.left = ttk.Label(self.ping_frame, text="Ping:")
		#self.ping_frame.left.grid(column=0, row=0, rowspan=1, columnspan=1, padx=10, pady=0, sticky="w")

		# Ping label right
		#self.ping_frame.right = ttk.Label(self.ping_frame, text="")
		#self.ping_frame.right.grid(column=1, row=0, rowspan=1, columnspan=1, padx=0, pady=0, sticky="w")

		self.draw_reigon()


	def disable(self):

		pass


	def draw_reigon(self):

		self.canvas.LAUNCHER_MAP_TILE_UNCLAIMED_LARGE = tk.PhotoImage(file=os.path.join("resources", "launcher-map-tile-unclaimed-large.png"))

		TILE_SIZE = 17

		self.canvas.images = {}

		REGION_WIDTH = 6 * 4
		REGION_HEIGHT = 6 * 4

		WIDTH = TILE_SIZE * REGION_WIDTH
		HEIGHT = TILE_SIZE * REGION_HEIGHT

		self.canvas.configure(scrollregion=(-.5 * WIDTH, -.5 * HEIGHT, .5 * WIDTH, .5 * HEIGHT))

		#VIEWPORT_WIDTH = 408 / WIDTH
		#VIEWPORT_HEIGHT = 408 / HEIGHT

		#if VIEWPORT_WIDTH < 1:
		#	self.canvas_horizontal_scrollbar.set((1 + VIEWPORT_WIDTH) / 2, (1 - VIEWPORT_WIDTH) / 2)

		#if VIEWPORT_HEIGHT < 1:
		#	self.canvas_vertical_scrollbar.set((1 + VIEWPORT_HEIGHT) / 2, (1 - VIEWPORT_HEIGHT) / 2)

		LARGE_TILE_COUNT_X = REGION_WIDTH / 4
		LARGE_TILE_COUNT_Y = REGION_HEIGHT / 4

		for y in range(int(-.5 * LARGE_TILE_COUNT_Y), int(.5 * LARGE_TILE_COUNT_Y)):
			for x in range(int(-.5 * LARGE_TILE_COUNT_X), int(.5 * LARGE_TILE_COUNT_X)):
				self.canvas.images[f"{x}_{y}"] = self.canvas.create_image(x*68, y*68, image=self.canvas.LAUNCHER_MAP_TILE_UNCLAIMED_LARGE, anchor="nw")


class GameOverlayUI(tk.Toplevel):



	def __init__(self, game_monitor_ui, guest=False):


		#print("Initializing...")

		# Parameters
		self.game_monitor_ui = game_monitor_ui

		# Init
		super().__init__()

		# Geometry
		self.overlay()
		self.grid()

		# Priority
		self.wm_attributes("-topmost", True)

		# Images
		self.images = {}
		for state in ["connected", "guest", "not-saved", "refreshed", "refreshing", "saved", "saving"]:
			self.images[state] = tk.PhotoImage(file=get_sc4mp_path(f"overlay-{state}.png"))

		# Canvas
		self.canvas = tk.Canvas(self, bg="black", highlightthickness=0, cursor="hand2")
		self.canvas.bind("<Button-1>", self.click)
		if guest:
			self.set_state("guest")
		else:
			self.set_state("connected")


	def overlay(self):

		try:

			if sc4mp_ui.focus_get() is self.game_monitor_ui:

				self.withdraw()

			else:

				WIDTH = 115
				HEIGHT = 20

				screen_height = self.winfo_screenheight()
				screen_width = self.winfo_screenwidth()

				self.geometry('{}x{}+{}+{}'.format(WIDTH, HEIGHT, screen_width - WIDTH, screen_height - HEIGHT))

				self.overrideredirect(True)

				self.lift()

				self.deiconify()

			self.after(100, self.overlay)

		except Exception as e:

			if type(e) is not tk.TclError or "bad window path name" not in str(e):

				show_error(f"Cannot overlay the game overlay.\n\n{e}", no_ui=True)


	def set_state(self, state):

		self.canvas.image = self.canvas.create_image(0, 0, anchor="nw", image=self.images[state])
		self.canvas.pack()


	def click(self, event):
		try:
			self.game_monitor_ui.deiconify()
			self.game_monitor_ui.focus_set()
			self.game_monitor_ui.grab_set()
		except Exception as e:
			show_error(e, no_ui=True)


	def show_message(self, text, duration=8000):
		"""Shows a message (eg. a chat message) above the overlay for a few seconds. Click it to open the game monitor."""

		try:

			if sc4mp_ui.focus_get() is self.game_monitor_ui:
				return	# the player can already see it

			popup = tk.Toplevel(self)
			popup.overrideredirect(True)
			popup.wm_attributes("-topmost", True)

			label = tk.Label(popup, text=tk_safe(text), bg="black", fg="white", wraplength=400, justify="left", padx=8, pady=4, cursor="hand2")
			label.pack()
			label.bind("<Button-1>", self.click)

			popup.update_idletasks()
			width = popup.winfo_reqwidth()
			height = popup.winfo_reqheight()
			popup.geometry(f"{width}x{height}+{self.winfo_screenwidth() - width}+{self.winfo_screenheight() - 20 - height}")

			popup.after(duration, popup.destroy)

		except Exception as e:

			show_error(f"Cannot show the message in the game overlay.\n\n{e}", no_ui=True)


class RegionsRefresherUI(tk.Toplevel):



	def __init__(self, server):


		# Init
		super().__init__()

		# Title
		self.title(server.server_name)

		# Icon
		self.iconphoto(False, tk.PhotoImage(file=SC4MP_ICON))

		# Geometry
		self.minsize(800, 100)
		self.maxsize(800, 100)
		self.grid()
		center_window(self)

		# Priority
		self.attributes("-topmost", True)
		self.overlay()

		# Label
		self.label = ttk.Label(self)
		self.label['text'] = "Loading..."
		self.label.grid(column=0, row=0, columnspan=2, padx=10, pady=10)

		# Progress bar
		self.progress_bar = ttk.Progressbar(
			self,
			orient='horizontal',
			mode='indeterminate',
			length=780,
			maximum=100
		)
		self.progress_bar.grid(column=0, row=1, columnspan=2, padx=10, pady=10)
		self.progress_bar.start(2)

		# Worker
		self.worker = RegionsRefresher(self, server)


	def overlay(self):

		try:
			self.overrideredirect(True)
			self.lift()
			self.after(100, self.overlay)
		except Exception as e:
			show_error("Unable to overlay region refresher UI.", no_ui=True)


class UpdaterUI(tk.Toplevel):



	def __init__(self, parent):


		# Init
		super().__init__()

		# Parameters
		self.parent = parent

		# Title
		self.title("SC4MP Updater") #SC4MP_TITLE

		# Icon
		self.iconphoto(False, tk.PhotoImage(file=SC4MP_ICON))

		# Background
		self.configure(background="white")

		# Priority
		self.lift()
		self.grab_set()

		# Protocol
		self.protocol("WM_DELETE_WINDOW", self.delete_window)

		# Key bindings
		self.bind("<Escape>", lambda event:self.delete_window())

		# Label
		self.label = ttk.Label(self, background="white")
		self.label['text'] = "Loading..."
		self.label.grid(column=0, row=0, columnspan=2, padx=10, pady=(10,5))

		# Progress bar
		self.progress_bar = ttk.Progressbar(
			self,
			orient='horizontal',
			mode='indeterminate',
			length=380,
			maximum=100
		)
		self.progress_bar.grid(column=0, row=1, columnspan=2, padx=10, pady=(10,5))
		self.progress_bar.start(2)

		# Cancel button
		self.cancel_button = ttk.Button(self, text="Cancel", command=self.delete_window)
		self.cancel_button.grid(column=0, row=2, columnspan=2, padx=10, pady=(5,10), sticky="e")

		# Geometry (sized to fit the widgets above, which are larger with display scaling)
		self.resizable(False, False)
		center_window(self)

		# Pause underlying thread
		self.pause = False

		# Cancel underlying thread
		self.cancel = False


class LauncherUpdaterUI(UpdaterUI):

	
	def __init__(self, parent):

		super().__init__(parent)


	def delete_window(self):

		# Already cancelled, waiting for the update thread to stop
		if self.cancel:
			return

		self.pause = True

		choice = messagebox.askyesnocancel(title=SC4MP_TITLE, icon="warning", message="Are you sure you want to continue without updating?")

		if choice is None:
			sys.exit()
		elif choice is True:
			self.cancel = True
			self.cancel_button["state"] = tk.DISABLED
			self.pause = False
		elif choice is False:
			self.pause = False


	def destroy(self):

		super().destroy()

		self.parent.destroy()


class ServerUpdaterUI(UpdaterUI):


	class ServerUpdaterThread(th.Thread):


		def __init__(self, parent):

			super().__init__()

			self.last_report = ""

			self.ui: ServerUpdaterUI = parent


		def run(self):

			set_thread_name("UpdtThread")

			try:

				self.pulse()

				self.report("Preparing to install SC4MP Server...")

				if not sc4mp_config['HOSTING']['server_path']:
					if Path("~/Documents/SimCity 4/SC4MP Launcher/sc4mpclient.exe").expanduser().exists():
						server_path = Path("~/Documents/SimCity 4/SC4MP Server").expanduser()
					else:
						if not messagebox.askokcancel(title=SC4MP_TITLE, message="Please choose a directory for SC4MP Server."):
							return
						server_path = filedialog.askdirectory(parent=self.ui)
						if not server_path:
							return
					sc4mp_config['HOSTING']['server_path'] = server_path
					sc4mp_config.update()

				self.pause()

				if not self.get_server_path("sc4mpserver.exe"):

					latest_release_info = get_release_info(repo="kegsmr/sc4mp-server")
					latest_release_version = latest_release_info["tag_name"][1:]

					self.pause()

					self.report("Downloading SC4MP Server...")

					# Get download URL
					download_url = None
					for asset in latest_release_info["assets"]:
						if asset["name"].startswith("sc4mp-server-installer-windows"):
							download_url = asset["browser_download_url"]
							destination = os.path.join("update", asset["name"])
							break

					# Raise an exception if the download URL was not found
					if download_url is None:
						raise ClientException("The correct release asset was not found.")

					self.pause()

					# Prepare destination
					os.makedirs("update", exist_ok=True)
					if os.path.exists(destination):
						os.unlink(destination)

					self.pause()

					# Download file
					download_size = int(urllib.request.urlopen(download_url).headers["Content-Length"])
					self.report("Downloading SC4MP Server... (0%)")
					self.progress(0, download_size)
					with urllib.request.urlopen(download_url) as rfile:
						with open(destination, "wb") as wfile:
							download_size_downloaded = 0
							while download_size_downloaded < download_size:
								self.pause()
								self.report(f"Downloading SC4MP Server... ({int(100 * (download_size_downloaded / download_size))}%)")
								self.progress(download_size_downloaded)
								bytes_read = rfile.read(SC4MP_BUFFER_SIZE) 
								download_size_downloaded += len(bytes_read)
								wfile.write(bytes_read)
					self.report("Downloading SC4MP Server... (100%)")
					self.progress(download_size, download_size)

					self.pause()

					self.pulse()

					self.report("Installing SC4MP Server...")

					result = subprocess.run([os.path.abspath(destination), "/verysilent", f"/dir={sc4mp_config['HOSTING']['server_path']}"])

					if result.returncode not in [0, 5]:
						raise ClientException(f"Setup returned code {result.returncode}.")

					sc4mp_config["HOSTING"]["server_version"] = latest_release_version
					sc4mp_config.update()

				self.pause()

				if self.get_server_path("sc4mpserver.exe"):

					# Open it from the UI thread, since Tk windows made from this thread can hang
					self.ui.parent.after(0, HostUI)

			except Exception as e:

				if self.ui.winfo_exists():
					show_error(f"An error occurred while installing SC4MP Server.\n\n{e}")

			finally:

				self.ui.destroy()


		def report(self, message):
			
			self.ui.label["text"] = message

			if message != self.last_report:
				print(message)
				self.last_report = message


		def pulse(self):

			self.ui.progress_bar['mode'] = "indeterminate"
			self.ui.progress_bar['maximum'] = 100
			self.ui.progress_bar.start(2)


		def progress(self, value, maximum=None):

			self.ui.progress_bar['mode'] = "determinate"
			self.ui.progress_bar['value'] = value
			
			if maximum:
				self.ui.progress_bar['maximum'] = maximum


		def pause(self):

			while self.ui.pause and self.ui.winfo_exists():
				time.sleep(SC4MP_DELAY)
			if self.ui.pause:
				raise ClientException("Operation cancelled by user.")


		def get_server_path(self, path):
			
			server_path = sc4mp_config["HOSTING"]["server_path"]

			if server_path and path:
				path = Path(server_path) / path
				if path.exists():
					return path

			return None


	def __init__(self, parent):

		super().__init__(parent)

		self.worker = self.ServerUpdaterThread(self)
		self.worker.start()


	def delete_window(self):

		# Cancel the installation (the worker stops at its next pause)
		self.pause = True
		self.destroy()


class ReleaseNotesUI(tk.Toplevel):


	MAX_BODY_HEIGHT = 400	# pixels, so the window and its Ok button fit on small screens


	def __init__(self, version: str, title: str, body: str):


		#print("Initializing...")

		# Init
		super().__init__()
		self.version = version

		# Title
		self.title(f"Version {version}")

		# Icon
		self.iconphoto(False, tk.PhotoImage(file=SC4MP_ICON))

		# Geometry
		self.geometry('400x400')
		#self.maxsize(420, 375)
		#self.minsize(420, 375)
		self.grid()

		# Priority
		self.grab_set()

		# Key bindings
		self.bind("<Return>", lambda event:self.destroy())
		self.bind("<Escape>", lambda event:self.destroy())

		try:

			# Title
			#self.title = ttk.Label(self, text=SC4MP_TITLE, font=("Arial", 16))
			#self.title.grid(row=10, column=0, padx=10, pady=10)

			# Description
			#self.description = ttk.Label(self, text="Thank you for using the SC4MP launcher.")
			#self.description.grid(row=11, column=0, sticky="n", padx=10, pady=10)

			# Release notes label
			self.subtitle = ttk.Label(self, text="Release notes")
			self.subtitle.grid(row=19, column=0, columnspan=99, sticky="w", padx=10, pady=5)

			# Body, in a canvas so that long release notes can scroll instead of making the window taller than the screen. The border goes around the canvas and its scrollbar
			self.border = tk.Frame(self, background="white", highlightbackground="gray", highlightthickness=1)
			self.border.grid(row=20, column=0, padx=(10,0), pady=0, sticky="nw")
			self.canvas = tk.Canvas(self.border, width=400, height=100, background="white", highlightthickness=0)
			self.canvas.grid(row=0, column=0, sticky="nw")
			self.body = tk.Frame(self.canvas, width=400, height=100, background="white")
			self.canvas.create_window(0, 0, window=self.body, anchor="nw")
			self.body.grid_propagate(0)

			# Body title
			self.body.title = ttk.Label(self.body, text=title, wraplength=(int(self.body["width"]) - 20), background="white", font=("Segoe UI", 8, "bold"))
			self.body.title.grid(row=0, column=0, columnspan=99, padx=10, pady=10, sticky="nw")

			# Body text
			lines = body.splitlines()
			if len(lines) > 0 and lines[-1].startswith("**Full Changelog**"):
				lines.pop(-1)
				if len(lines) > 0 and len(lines[-1]) == 0:
					lines.pop(-1)
			if len(lines) < 1:
				ttk.Label(self.body, text="No description provided.", background="white", font=("Segoe UI", 8, "italic")).grid(row=1, column=0, columnspan=99, padx=10, pady=2, sticky="nw")
			else:
				for line_number in range(len(lines)):
					line = lines[line_number]
					bulleted = line.startswith("- ")
					for sequence in ["**", "- "]:
						line = line.replace(sequence, "")
					if bulleted:
						ttk.Label(self.body, text="\u2022", background="white").grid(row=line_number + 1, column=0, columnspan=1, padx=(10,0), pady=2, sticky ="nw")
						ttk.Label(self.body, text=line, wraplength=(int(self.body["width"]) - 40), background="white").grid(row=line_number + 1, column=1, columnspan=1, padx=10, pady=2, sticky="nw")
					else:
						ttk.Label(self.body, text=line, wraplength=(int(self.body["width"]) - 20), background="white").grid(row=line_number + 1, column=0, columnspan=99, padx=10, pady=2, sticky="nw")

			# Body link
			self.body.link = ttk.Label(self.body, text="View all releases...", foreground="blue", background="white", cursor="hand2")
			self.body.link.grid(row=99, column=0, columnspan=99, padx=10, pady=10, sticky="nw")
			self.body.link.bind("<Button-1>", lambda e:webbrowser.open_new_tab(SC4MP_RELEASES_URL))

			# Resize body and window to fit content, up to a height that fits on small screens
			sc4mp_ui.update()
			body_height = self.body.link.winfo_y() + 30
			self.body.configure(height=body_height)
			canvas_height = min(body_height, self.MAX_BODY_HEIGHT)
			self.canvas.configure(height=canvas_height, scrollregion=(0, 0, 400, body_height))
			window_width = 420
			window_height = canvas_height + 75

			# Scrollbar, only when the release notes don't fit
			if body_height > self.MAX_BODY_HEIGHT:
				self.scrollbar = ttk.Scrollbar(self.border, orient="vertical", command=self.canvas.yview)
				self.scrollbar.grid(row=0, column=1, sticky="ns")
				self.canvas.configure(yscrollcommand=self.scrollbar.set)
				self.bind("<MouseWheel>", lambda event: self.canvas.yview_scroll(int(-event.delta / 120), "units"))
				sc4mp_ui.update()
				window_width += self.scrollbar.winfo_width()

			self.maxsize(window_width, window_height)
			self.minsize(window_width, window_height)

			# Ok button
			self.ok_button = ttk.Button(self, text="Ok", command=self.destroy, default="active")
			self.ok_button.grid(row=99, column=0, columnspan=99, padx=0, pady=10, sticky="s")

			# Center window
			center_window(self)

		except Exception as e:

			self.destroy()

			raise e


	def destroy(self):

		sc4mp_config["GENERAL"]["release_notes_version"] = self.version

		sc4mp_config.update()

		return super().destroy()


# Exceptions

class ClientException(Exception):



	def __init__(self, message, *args):

		super().__init__(args)
		self.message = message


	def __str__(self):

		return self.message


# Logger

class Logger:



	def __init__(self):

		self.terminal = sys.stdout
		if self.terminal is not None:
			self.terminal.reconfigure(errors="replace")	# characters the console can't show (eg. emoji on a cp1252 console) are printed as "?"
		self.log = Path(SC4MP_LOG_PATH)
		self.log.unlink(missing_ok=True)
		self.lock = th.Lock()
		self.lines = {}


	def write(self, message):


		output = message

		if message != "\n":

			# Timestamp
			timestamp = datetime.now().strftime("[%H:%M:%S] ")

			# Label
			label = "[SC4MP/" + th.current_thread().getName() + "] "
			for item in inspect.stack()[1:]:
				try:
					label += "(" + item[0].f_locals["self"].__class__.__name__ + ") "
					break
				except Exception:
					pass


			# Type and color
			type = "[INFO] "
			color = '\033[90m '
			TYPES_COLORS = [
				("[INFO] ", '\033[90m '), #'\033[94m '
				("[PROMPT]", '\033[01m '),
				("[WARNING] ", '\033[93m '),
				("[ERROR] ", '\033[91m '),
				("[FATAL] ", '\033[91m ')
			]
			for index in range(len(TYPES_COLORS)):
				current_type = TYPES_COLORS[index][0]
				current_color = TYPES_COLORS[index][1]
				if message[:len(current_type)] == current_type:
					message = message[len(current_type):]
					type = current_type
					color = current_color
					break
			if th.current_thread().getName() == "Main" and type == "[INFO] ":
				color = '\033[00m '

			# Assemble
			output = color + timestamp + label + type + message

		# Hold the text until its line ends, so lines from other threads don't run into it
		thread = th.current_thread()
		output = self.lines.pop(thread, "") + output
		if not output.endswith("\n"):
			self.lines[thread] = output
			return

		self.print(output)


	def flush(self):

		output = self.lines.pop(th.current_thread(), "")
		if len(output) > 0:
			self.print(output)

		self.terminal.flush()


	def print(self, output):

		with self.lock:
			if self.terminal is not None:
				try:
					self.terminal.write(output)
				except UnicodeEncodeError:
					# The console can't show some characters (eg. emoji in a chat message on a cp1252 console)
					encoding = getattr(self.terminal, "encoding", None) or "ascii"
					self.terminal.write(output.encode(encoding, errors="replace").decode(encoding))
			with open(self.log, "a", encoding="utf-8") as log:
				log.write(output)
				log.close()


# Main

if __name__ == '__main__':
	main()
