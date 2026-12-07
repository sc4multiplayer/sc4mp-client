"""Helpers for the tests: running the launcher's own classes without its windows, SimCity 4 or the SC4MP DLL.

The launcher's settings and files go in a temporary folder, the game is replaced by a function that waits until the test "closes" it, and `FakeDLL` talks to the game monitor the way the SC4MP DLL does from inside the game.
"""

import atexit
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import harness

# The launcher reads and writes a few files in the player's home folder (eg. `Documents/SimCity 4/SimCity 4.cfg`), so give it an empty one
HOME_PATH = Path(tempfile.mkdtemp(prefix="sc4mp-test-home-"))
atexit.register(shutil.rmtree, HOME_PATH, ignore_errors=True)
os.environ["HOME"] = str(HOME_PATH)
os.environ["USERPROFILE"] = str(HOME_PATH)

import sc4mpclient

LOG_HEADING = "The end of the launcher's output"

# The token the launcher passed to the game with each bridge port (see `Game.start`), which the SC4MP DLL reads from the game's environment (`SC4MP_BRIDGE_TOKEN`)
BRIDGE_TOKENS = {}

# For `FakeDLL`: say hello with the token the launcher passed with the port, like the DLL does
PASSED_TOKEN = object()


class Output:
	"""Collects what the launcher prints, to add to the message of a failed test instead of cluttering the tests' output."""


	def __init__(self):

		self.text = ""
		self.lock = threading.Lock()


	def write(self, text):

		with self.lock:
			self.text += text


	def flush(self):

		pass


class Game:
	"""Stands in for SimCity 4: the launcher "starts" it, and it "runs" until `exit()`."""


	def __init__(self):

		self.started = threading.Event()
		self.exited = threading.Event()
		self.bridge_port = None	# the port the launcher tells the SC4MP DLL to connect to
		self.bridge_token = None	# and the token it says hello with


	def start(self, bridge_port=None, bridge_token=None):
		"""Replaces the launcher's `start_sc4`, which returns when the game closes."""

		self.bridge_port = bridge_port
		self.bridge_token = bridge_token
		BRIDGE_TOKENS[bridge_port] = bridge_token
		self.started.set()
		self.exited.wait()


	def exit(self):

		self.exited.set()


class FakeDLL:
	"""Talks to the game monitor like the SC4MP DLL does from inside the game: JSON objects, one per line (see the launcher's `GameBridge`). It says hello with `token`: by default the one the launcher passed to the game with `port`, like the DLL does, or `None` for none, like an older DLL."""


	def __init__(self, port, token=PASSED_TOKEN):

		if token is PASSED_TOKEN:
			token = BRIDGE_TOKENS.get(port)

		self.socket = socket.create_connection((harness.HOST, port), timeout=10)
		self.socket.settimeout(None)
		self.messages = []	# every message received so far
		self.lock = threading.Lock()
		self.closed = threading.Event()	# set when the launcher closes the connection

		threading.Thread(target=self.receive, daemon=True).start()

		if token is None:
			self.send(type="hello", version="test")
		else:
			self.send(type="hello", version="test", token=token)


	def receive(self):

		try:
			with self.socket.makefile("rb") as file:
				for line in file:
					with self.lock:
						self.messages.append(json.loads(line.decode("utf-8")))
		except (OSError, ValueError):
			pass	# closed
		finally:
			self.closed.set()


	def send(self, **message):

		self.socket.sendall((json.dumps(message) + "\n").encode())


	def wait_for(self, message_type, timeout=30, text_start=None, since=0, **values):
		"""Returns the first message of a type from the launcher (with the given values, and a `text` starting with `text_start` if given), waiting for it if it wasn't received yet. Returns `None` if it doesn't arrive in time.

		Only the messages after the first `since` are looked at, so a test can wait for one that comes after something it did (eg. `since=len(dll.messages)`), when an earlier test got the same message.
		"""

		def find():
			with self.lock:
				messages = self.messages[since:]
			for message in messages:
				if message.get("type") != message_type:
					continue
				if text_start is not None and not str(message.get("text", "")).startswith(text_start):
					continue
				if all(message.get(name) == value for name, value in values.items()):
					return message
			return None

		return harness.wait_for(find, timeout=timeout)


	def close(self):

		try:
			self.socket.shutdown(socket.SHUT_RDWR)
		except OSError:
			pass
		self.socket.close()


class LauncherTestCase(harness.ServerTestCase):
	"""A test case with a server (`self.server`) and the launcher (`self.launcher`, the `sc4mpclient` module) set up as it is after starting, without its windows. When a test fails, the end of what the launcher printed is added to the failure too."""

	launcher = sc4mpclient


	@classmethod
	def setUpClass(cls):

		super().setUpClass()

		cls.output = Output()
		stdout = sys.stdout
		sys.stdout = cls.output
		cls.addClassCleanup(setattr, sys, "stdout", stdout)

		cls.storage_path = Path(tempfile.mkdtemp(prefix="sc4mp-test-"))
		cls.addClassCleanup(shutil.rmtree, cls.storage_path, ignore_errors=True)

		# Like the launcher's `prep()`, but with its settings and files in the temporary folder, wherever the tests are run from
		sc4mpclient.SC4MP_CONFIG_PATH = str(cls.storage_path / "config.ini")
		sc4mpclient.SC4MP_RESOURCES_PATH = str(harness.REPOSITORY_PATH / "resources")
		sc4mpclient.load_config()
		sc4mpclient.sc4mp_config["STORAGE"]["storage_path"] = cls.storage_path / "_SC4MP"
		sc4mpclient.sc4mp_config["GENERAL"]["sync_simcity_4_cfg"] = False	# there's no singleplayer config to sync with
		sc4mpclient.sc4mp_config.update()
		sc4mpclient.create_subdirectories()
		sc4mpclient.load_database()
		cls.addClassCleanup(cls.stop_database)

		# The game monitor checks the game's config for the region the player opened
		(cls.storage_path / "_SC4MP" / "SimCity 4.cfg").write_bytes(b"")


	@classmethod
	def stop_database(cls):

		database = sc4mpclient.sc4mp_servers_database
		database.end = True	# as the launcher's `cleanup()` does, or its thread keeps the tests from exiting
		database.join(10)


	@classmethod
	def restart(cls):
		"""Stops the launcher's database and loads it again from its file, as when the player closes and opens the launcher again. Only what the launcher saved to disk is kept."""

		cls.stop_database()
		sc4mpclient.load_database()


	def logs(self):

		return self.launcher_log() + super().logs()


	@classmethod
	def launcher_log(cls):
		"""Returns the end of what the launcher printed, to add to the message of a failed test."""

		with cls.output.lock:
			text = cls.output.text

		# Without the lines printed for every setting of a new config file, and for every file and percent while joining
		lines = []
		for line in text.splitlines():
			if line.startswith(("[WARNING] Option ", "Synchronizing ", "- caching ", "- using cached ", "[WARNING] Downloading risky file")):
				continue
			lines.append(line)

		return harness.format_log(LOG_HEADING, "\n".join(lines))


	@classmethod
	def join(cls):
		"""Joins the server like the launcher's loading window does (`ServerLoader.run`), up to where it starts the game. Returns the launcher's `Server`."""

		try:
			server = sc4mpclient.Server(harness.HOST, cls.server.port)
			loader = sc4mpclient.ServerLoader(None, server)
			loader.fetch_server()
			loader.authenticate()
			loader.load("plugins")
			loader.load("regions")
			loader.prep_regions()
		except Exception as e:
			raise AssertionError(f"Joining the server failed: {e}{cls.launcher_log()}{cls.server.log_tail()}") from e

		return server


	def log_in(self, password=None):
		"""Logs in to the server like the launcher's loading window does when joining (`ServerLoader.fetch_server` and `authenticate`), with `password` as if the player typed it in. Returns the launcher's `Server`.

		Without the launcher's windows, a password the server needs and doesn't get fails with "Incorrect password." where the launcher would ask for it.
		"""

		server = sc4mpclient.Server(harness.HOST, self.server.port)
		loader = sc4mpclient.ServerLoader(None, server)
		loader.fetch_server()
		if password is not None:
			server.password = password
		loader.authenticate()

		return server


	@classmethod
	def start_game_monitor(cls, server):
		"""Starts the game monitor with a stand-in for the game, as after joining. Returns the game monitor and the game, both ended when the tests of the class are done."""

		game = Game()
		sc4mpclient.start_sc4 = game.start

		game_monitor = sc4mpclient.GameMonitor(server)
		cls.addClassCleanup(cls.stop_game_monitor, game_monitor, game)
		game_monitor.start()

		if not game.started.wait(10):
			raise AssertionError("The launcher didn't start the game.")

		return game_monitor, game


	@classmethod
	def stop_game_monitor(cls, game_monitor, game):

		game.exit()

		# The game monitor checks the savegames once more after the game closes
		game_monitor.join(30)


def local_savegame_path(x, y, region=harness.DEFAULT_REGION):
	"""Returns the launcher's savegame of the city at a tile."""

	region_path = Path(sc4mpclient.SC4MP_LAUNCHPATH) / "Regions" / region
	for path in sorted(region_path.glob("*.sc4")):
		with sc4mpclient.SC4Savegame(path, error_callback=None) as savegame:
			city = savegame.get_SC4ReadRegionalCity()
		if (city["tileXLocation"], city["tileYLocation"]) == (x, y):
			return path

	raise AssertionError(f"The launcher has no savegame at ({x}, {y}) in {region}.")
