"""The Mac version of the game: keeping the player's own SimCity 4 folder safe while the game plays out of the launcher's folder through a link in its place."""

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import harness
import launcher

sc4mpclient = launcher.sc4mpclient


class GameBundle:
	"""A stand-in for "Sim City 4 Deluxe Edition.app": an app bundle whose program runs until it's stopped.

	It has to be a real program, since `ps` shows the interpreter for a script, so a C compiler is needed.
	`bin_path` has an `open` that starts the program like the real one starts the app, for a test to put first on the `PATH`.
	"""

	PROGRAM_SOURCE = "#include <unistd.h>\nint main(void) { for (;;) { sleep(1); } }\n"
	OPEN_SCRIPT = '#!/bin/sh\n"$1/Contents/MacOS/SimCity 4" >/dev/null 2>&1 &\necho $! > "$(dirname "$1")/started.pid"\n'


	def __init__(self, directory):

		compiler = shutil.which("cc")
		if compiler is None:
			raise unittest.SkipTest("No C compiler (cc) to make a stand-in for the game with.")

		self.directory = Path(directory)
		self.path = self.directory / "Sim City 4 Deluxe Edition.app"
		self.program_path = self.path / "Contents" / "MacOS" / "SimCity 4"
		self.bin_path = self.directory / "bin"
		self.processes = []

		self.program_path.parent.mkdir(parents=True)
		self.bin_path.mkdir()

		source_path = self.directory / "program.c"
		source_path.write_text(self.PROGRAM_SOURCE)
		subprocess.run([compiler, "-o", str(self.program_path), str(source_path)], check=True, capture_output=True)

		(self.bin_path / "open").write_text(self.OPEN_SCRIPT)
		(self.bin_path / "open").chmod(0o755)


	def start(self):

		self.processes.append(subprocess.Popen([str(self.program_path)]))


	def started_pid(self):
		"""Returns the process the fake `open` started, if it has."""

		try:
			return int((self.directory / "started.pid").read_text())
		except (OSError, ValueError):
			return None


	def is_running(self):

		for process in self.processes:
			if process.poll() is None:
				return True

		try:
			os.kill(self.started_pid(), 0)
		except (OSError, TypeError):
			return False
		return True


	def stop(self):

		for process in self.processes:
			process.kill()
			process.wait()

		try:
			os.kill(self.started_pid(), signal.SIGKILL)
		except (OSError, TypeError):
			return	# not started, or already closed
		harness.wait_for(lambda: not self.is_running(), timeout=10)


@unittest.skipUnless(sys.platform == "darwin", "The Mac version of the game only runs on a Mac.")
class MacTestCase(unittest.TestCase):
	"""The launcher's settings and files in a temporary folder, the player's SimCity 4 folder (`self.user_path`) in the temporary home folder `tests/launcher.py` sets, and a stand-in for the game (`self.game`)."""

	LAUNCHER_STATE = ("sc4mp_config", "SC4MP_CONFIG_PATH", "SC4MP_RESOURCES_PATH", "SC4MP_LAUNCHPATH", "SC4MP_LAUNCHRESW", "SC4MP_LAUNCHRESH", "SC4MP_CUSTOMPATH")


	def setUp(self):

		import pwd	# only on the platforms these tests run on

		# Nothing may reach the player's real SimCity 4 folder
		self.assertNotEqual(launcher.HOME_PATH, Path(pwd.getpwuid(os.getuid()).pw_dir))
		self.user_path = sc4mpclient.get_sc4_user_path()
		self.assertIn(launcher.HOME_PATH, self.user_path.parents)
		self.backup_path = sc4mpclient.get_sc4_user_backup_path(self.user_path)
		self.addCleanup(self.remove_players_folder)

		self.directory = Path(tempfile.mkdtemp(prefix="sc4mp-test-", dir=launcher.HOME_PATH))
		self.addCleanup(shutil.rmtree, self.directory, ignore_errors=True)

		stdout = sys.stdout
		sys.stdout = launcher.Output()
		self.addCleanup(setattr, sys, "stdout", stdout)

		for name in self.LAUNCHER_STATE:
			patcher = mock.patch.object(sc4mpclient, name, getattr(sc4mpclient, name, None), create=True)	# not all are set before the launcher has loaded its settings
			patcher.start()
			self.addCleanup(patcher.stop)

		self.game = GameBundle(self.directory / "game")
		self.addCleanup(self.game.stop)

		launcher.load_config(self.directory)
		sc4mpclient.sc4mp_config["SC4"]["game_path"] = str(self.game.path)
		sc4mpclient.SC4MP_LAUNCHPATH.mkdir()

		self.players_files = {
			"SimCity 4.cfg": b"settings",
			"Regions/Mine/City - Mytown.sc4": b"the player's city",
		}
		for relpath, data in self.players_files.items():
			(self.user_path / relpath).parent.mkdir(parents=True, exist_ok=True)
			(self.user_path / relpath).write_bytes(data)


	def remove_players_folder(self):

		for path in (self.user_path, self.backup_path):
			if path.is_symlink():
				path.unlink()
			shutil.rmtree(path, ignore_errors=True)


	def folder_files(self, path):

		return {relpath: (path / relpath).read_bytes() for relpath in self.players_files}


	def link_in_place(self):

		return sc4mpclient.is_sc4mp_link(self.user_path)


	def use_open(self, bin_path):
		"""Puts the `open` in `bin_path` first on the `PATH`, for the launcher to start the game with."""

		path = os.pathsep.join([str(bin_path), os.environ["PATH"]])
		for patcher in (
			mock.patch.dict(os.environ, {"PATH": path}),
			mock.patch.object(sc4mpclient, "sc4mp_game_exit_ovveride", False, create=True),	# which `start_sc4` sets before it gets here
			mock.patch.object(sc4mpclient, "sc4mp_allow_game_monitor_exit_if_error", False, create=True),
		):
			patcher.start()
			self.addCleanup(patcher.stop)


class UserFolderTest(MacTestCase):


	def test_players_folder_comes_back_with_their_cities(self):
		"""Playing multiplayer must never leave the player without the cities in their own folder."""

		sc4mpclient.redirect_sc4_user_path(self.user_path)
		self.assertTrue(self.link_in_place())
		self.assertEqual(self.folder_files(self.backup_path), self.players_files)

		sc4mpclient.restore_sc4_user_path(self.user_path)
		self.assertFalse(self.user_path.is_symlink())
		self.assertEqual(self.folder_files(self.user_path), self.players_files)
		self.assertFalse(self.backup_path.exists())


	def test_folder_and_backup_are_both_left_alone_when_both_exist(self):
		"""Guessing which of two folders to keep would lose cities from the other."""

		(self.backup_path / "Regions" / "Old").mkdir(parents=True)
		(self.backup_path / "Regions" / "Old" / "City - Oldtown.sc4").write_bytes(b"from an earlier session")

		with self.assertRaises(sc4mpclient.ClientException):
			sc4mpclient.redirect_sc4_user_path(self.user_path)

		self.assertFalse(self.user_path.is_symlink())
		self.assertEqual(self.folder_files(self.user_path), self.players_files)
		self.assertEqual((self.backup_path / "Regions" / "Old" / "City - Oldtown.sc4").read_bytes(), b"from an earlier session")


	def test_launcher_folder_inside_the_players_folder_is_refused(self):
		"""The launcher's folder would be moved into the backup with the player's, leaving a link that points into itself, which the launcher then can't even start with."""

		sc4mpclient.SC4MP_LAUNCHPATH = self.user_path / "_SC4MP"	# the old default storage path
		sc4mpclient.SC4MP_LAUNCHPATH.mkdir()

		with self.assertRaises(sc4mpclient.ClientException):
			sc4mpclient.redirect_sc4_user_path(self.user_path)

		self.assertFalse(self.user_path.is_symlink())
		self.assertEqual(self.folder_files(self.user_path), self.players_files)
		self.assertFalse(os.path.lexists(self.backup_path))


	def test_launcher_puts_the_folder_back_when_it_starts_after_a_crash(self):
		"""If the launcher dies while the game plays, the player's folder must not stay hidden at the next start."""

		sc4mpclient.redirect_sc4_user_path(self.user_path)	# and the launcher is gone before restoring it

		sc4mpclient.recover_sc4_user_path()

		self.assertFalse(self.user_path.is_symlink())
		self.assertEqual(self.folder_files(self.user_path), self.players_files)
		self.assertFalse(self.backup_path.exists())


	def test_launcher_leaves_the_folders_while_the_game_runs(self):
		"""Putting the folder back under a running game would make it save cities into the player's own folder."""

		sc4mpclient.redirect_sc4_user_path(self.user_path)
		self.game.start()

		sc4mpclient.recover_sc4_user_path()

		self.assertTrue(self.link_in_place())
		self.assertEqual(self.folder_files(self.backup_path), self.players_files)

		self.game.stop()
		sc4mpclient.recover_sc4_user_path()
		self.assertEqual(self.folder_files(self.user_path), self.players_files)


class StartGameTest(MacTestCase):


	def test_start_waits_until_the_game_has_closed(self):
		"""The launcher takes the return of `start_sc4_app` as the game having closed, and puts the player's folder back."""

		self.use_open(self.game.bin_path)
		sc4mpclient.sc4mp_config["SC4"]["macos_close_time"] = 1

		start = threading.Thread(target=sc4mpclient.start_sc4_app, args=(self.game.path, []), daemon=True)
		start.start()
		self.addCleanup(start.join, 30)

		self.assertTrue(harness.wait_for(self.game.is_running, timeout=10), "The game didn't start.")

		start.join(3)
		self.assertTrue(start.is_alive(), "It returned while the game was running.")
		self.assertTrue(self.link_in_place())

		self.game.stop()
		start.join(20)
		self.assertFalse(start.is_alive(), "It didn't return after the game closed.")
		self.assertFalse(self.user_path.is_symlink())
		self.assertEqual(self.folder_files(self.user_path), self.players_files)


	def test_folder_stays_linked_when_the_game_is_never_seen(self):
		"""A game the launcher doesn't recognise may still be running, and putting the folder back under it would make it save into the player's own folder."""

		(self.directory / "bin").mkdir()	# an `open` that starts something the launcher can't see
		(self.directory / "bin" / "open").write_text("#!/bin/sh\nexit 0\n")
		(self.directory / "bin" / "open").chmod(0o755)
		self.use_open(self.directory / "bin")
		sc4mpclient.sc4mp_config["SC4"]["macos_start_timeout"] = 2

		sc4mpclient.start_sc4_app(self.game.path, [])

		self.assertTrue(self.link_in_place())
		self.assertEqual(self.folder_files(self.backup_path), self.players_files)


if __name__ == "__main__":
	unittest.main()
