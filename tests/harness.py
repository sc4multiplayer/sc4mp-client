"""Helpers for the tests: starting a real server, talking to it like the launcher does, and making savegames.

Run the tests from the repository's folder with:

	python -m unittest discover tests

Or the tests of one file, or a single test:

	python tests/<file>.py
	python tests/<file>.py <class>.<test>

Each test class starts its own `sc4mpserver.py` process on a free port of this computer, with its files in a temporary folder, and stops it afterwards. Nothing outside that folder is changed, and no other server is contacted.

The server that's started is the one in this repository if it has `sc4mpserver.py`, otherwise the one in an `sc4mp-server` folder next to the repository. Set the `SC4MP_SERVER_PATH` environment variable to use the one in another folder. The tests that need a server are skipped if there's none.
"""

import atexit
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPOSITORY_PATH = Path(__file__).resolve().parent.parent

# So the tests use the repository's own `core` modules
if str(REPOSITORY_PATH) not in sys.path:
	sys.path.insert(0, str(REPOSITORY_PATH))

from core.dbpf import SC4Savegame
from core.networking import ClientSocket, NetworkException

HOST = "127.0.0.1"

START_TIMEOUT = 60	# seconds a server gets to start
STOP_TIMEOUT = 30	# seconds a server gets to stop
LOG_LINES = 40	# lines of a log added to a failed test
LOG_HEADING = "The end of the server's log"

# The savegame subfiles the server and the launcher read
REGION_VIEW_SUBFILE = "ca027edb"
DATE_SUBFILE = "2990c1e5"
BUDGET_SUBFILE = "e990be01"

# The one of the server's default regions (`resources/Regions.zip`) that has savegames: 6 by 6 large cities, each 4 tiles wide
DEFAULT_REGION = "Hills"


def find_server_path():
	"""Returns the folder with `sc4mpserver.py` (see the top of this file), or `None` if there isn't one."""

	path = os.environ.get("SC4MP_SERVER_PATH")
	if path:
		return Path(path).resolve()	# not checked here, so a wrong path fails the tests instead of skipping them

	for path in (REPOSITORY_PATH, REPOSITORY_PATH.parent / "sc4mp-server"):
		if (path / "sc4mpserver.py").exists():
			return path

	return None


def free_port():
	"""Returns a port of this computer that nothing is listening on."""

	with socket.socket() as s:
		s.bind((HOST, 0))
		return s.getsockname()[1]


def wait_for(condition, timeout=20, interval=0.05):
	"""Calls `condition` until it returns something true, and returns that. Returns `None` if it didn't within `timeout` seconds."""

	deadline = time.time() + timeout
	while True:
		value = condition()
		if value:
			return value
		if time.time() >= deadline:
			return None
		time.sleep(interval)


def format_log(heading, text):
	"""Returns the last lines of a log under a heading, without the line printed for every savegame that's read."""

	lines = [line for line in text.splitlines() if 'Parsing "' not in line]
	text = "\n".join(lines[-LOG_LINES:])

	# So it can be printed on any console
	text = text.encode("ascii", errors="backslashreplace").decode("ascii")

	return f"\n\n----- {heading} -----\n{text}\n"


def md5(path):

	return hashlib.md5(Path(path).read_bytes()).hexdigest()


def hash_user_id(user_id):
	"""Returns the name the server knows a user by: a hash of the user ID the launcher sends."""

	return hashlib.sha256(user_id.encode()).hexdigest()[:32]


def files_on_disk(directory, skip=()):
	"""Returns the files in a folder the way the server's file tables list them: a set of (md5, size, relative path). Folders named in `skip` are left out."""

	directory = Path(directory)
	files = set()
	for path in directory.rglob("*"):
		if not path.is_file():
			continue
		relpath = path.relative_to(directory)
		if any(part in skip for part in relpath.parts):
			continue
		files.add((md5(path), path.stat().st_size, relpath.as_posix()))
	return files


class ServerProcess:
	"""A real server (`sc4mpserver.py`) running on a free port of this computer, with its files in a temporary folder."""


	def __init__(self, config=None, files=None):
		"""`config` has settings for `serverconfig.ini` by section, and `files` the text of files to put in the server's folder before it starts, by name."""

		self.code_path = find_server_path()

		self.directory = Path(tempfile.mkdtemp(prefix="sc4mp-test-"))
		self.path = self.directory / "server"	# what the server calls its server path (`-s`)
		self.log_path = self.directory / "output.log"
		self.port = free_port()

		self.process = None
		self.log_file = None
		self.final_log = None	# the log, kept when the files are deleted
		self.info = None	# the server's answer to the first `Info` request
		self.version = None	# the version requests say they're from: the server's own, so they're never refused as outdated

		self.config = {
			"NETWORK": {
				"host": HOST,	# only reachable from this computer
				"port": self.port,
				"discoverable": False,	# so it never contacts the other servers
			},
			"SECURITY": {
				"max_ip_users": 1000,	# every player in the tests connects from this computer
			},
			"PERFORMANCE": {
				"request_limit": 100000,	# as above: the tests send more requests in a minute than one player would
			},
			"BACKUPS": {
				"backup_server_on_startup": False,	# so it starts faster
			},
			"UPDATES": {
				"auto_update": False,
			},
		}
		for section, settings in (config or {}).items():
			self.config.setdefault(section, {}).update(settings)

		self.path.mkdir()
		for name, text in (files or {}).items():
			(self.path / name).write_text(text, encoding="utf-8")


	def start(self):
		"""Starts the server and waits until it answers requests."""

		with open(self.path / "serverconfig.ini", "w", encoding="utf-8") as file:
			for section, settings in self.config.items():
				file.write(f"[{section}]\n")
				for name, value in settings.items():
					file.write(f"{name} = {value}\n")
				file.write("\n")

		options = {}
		if os.name == "nt":
			options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP	# so Ctrl+C in the tests' console doesn't reach the server too

		atexit.register(self.cleanup)	# in case the tests are interrupted

		# `-u` so the output is in the log right away, and `-k` to skip the update check
		self.log_file = open(self.log_path, "wb")
		self.process = subprocess.Popen(
			[sys.executable, "-u", "sc4mpserver.py", "-s", str(self.path), "-k"],
			cwd=str(self.code_path), stdout=self.log_file, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **options
		)

		deadline = time.time() + START_TIMEOUT
		while self.info is None:
			if self.process.poll() is not None:
				raise AssertionError(f"The server stopped while starting (exit code {self.process.returncode}).{self.log_tail()}")
			if time.time() > deadline:
				raise AssertionError(f"The server didn't start within {START_TIMEOUT} seconds.{self.log_tail()}")
			try:
				with self.connect(timeout=5) as s:
					self.info = s.info()
			except (OSError, NetworkException):
				time.sleep(0.05)	# not listening yet

		self.version = self.info["server_version"]


	def connect(self, user_id=None, password=None, timeout=20):
		"""Returns a connection to the server that sends the same headers as the launcher's."""

		s = ClientSocket(timeout=timeout)
		try:
			s.connect((HOST, self.port))
		except OSError:
			s.close()
			raise
		s.set_headers(version=self.version, user_id=user_id, password=password)
		return s


	def wait(self, timeout=STOP_TIMEOUT):
		"""Waits for the server to stop by itself, and returns its exit code."""

		try:
			return self.process.wait(timeout)
		except subprocess.TimeoutExpired:
			raise AssertionError(f"The server didn't stop within {timeout} seconds.{self.log_tail()}") from None


	def cleanup(self):
		"""Ends the server if it's still running, and deletes its files."""

		if self.process is not None and self.process.poll() is None:
			self.process.kill()
			self.process.wait()
		if self.log_file is not None:
			self.log_file.close()
		self.final_log = self.log()
		shutil.rmtree(self.directory, ignore_errors=True)


	def log(self):
		"""Returns what the server printed so far, without the color codes."""

		if self.final_log is not None:
			return self.final_log

		try:
			text = self.log_path.read_text(encoding="utf-8", errors="replace")
		except OSError:
			return ""
		return re.sub(r"\x1b\[[0-9;]*m ?", "", text)


	def log_tail(self):
		"""Returns the end of the server's log, to add to the message of a failed test."""

		return format_log(LOG_HEADING, self.log())


	def requests(self, command):
		"""Returns the lines of the server's log about requests with a command (eg. "Status")."""

		return [line for line in self.log().splitlines() if line.endswith(f" - {command}")]


	def json(self, *relpath):
		"""Returns the contents of a JSON file in the server's folder, eg. `json("_Database", "users.json")`. Tries again for a moment if it can't be read, since the server may be writing it."""

		deadline = time.time() + 5
		while True:
			try:
				with open(self.path.joinpath(*relpath), encoding="utf-8") as file:
					return json.load(file)
			except (OSError, ValueError):
				if time.time() > deadline:
					raise
				time.sleep(0.05)


	def region_database(self, region=DEFAULT_REGION):

		return self.json("Regions", region, "_Database", "region.json")


	def tile(self, x, y, region=DEFAULT_REGION):
		"""Returns the server's entry for the city at a tile."""

		return self.region_database(region)[f"{x}_{y}"]


	def savegame_path(self, x, y, region=DEFAULT_REGION):
		"""Returns the server's savegame of the city at a tile."""

		return self.path / "Regions" / region / self.tile(x, y, region)["filename"]


	def push(self, user_id, savegame_paths, region=DEFAULT_REGION, password=None):
		"""Pushes savegames like the launcher does when the player saves, and returns the server's result ("ok" or why it refused)."""

		sizes = [os.path.getsize(path) for path in savegame_paths]
		with self.connect(user_id, password) as s:
			s.save()
			s.send_json([region, sizes])
			for path in savegame_paths:
				s.sendall(Path(path).read_bytes())
			return s.save_result()


	def chat(self, user_id, message, password=None):

		with self.connect(user_id, password) as s:
			s.chat(message)


	def status(self, user_id, password=None, **status):
		"""Tells the server what a player is doing now, like the launcher does when it changes (eg. `mayor`, and `region` and `coords` for the open city)."""

		with self.connect(user_id, password) as s:
			s.status(**status)


	def subscribe(self, user_id, password=None):

		return Subscription(self, user_id, password)


class Subscription:
	"""A player listening for the server's events (chat, saves, players joining and leaving), like the launcher's game monitor."""


	def __init__(self, server, user_id, password=None):

		self.server = server
		self.socket = server.connect(user_id, password)
		self.events = []	# every event received so far
		try:
			self.socket.subscribe()
		except Exception:
			self.socket.close()
			raise


	def wait_for(self, event_type, timeout=10, **values):
		"""Returns the first event of a type (and with the given values, eg. `message="hello"`), waiting for it if it wasn't received yet. Fails with the events that were received if it doesn't arrive in time."""

		deadline = time.time() + timeout
		checked = 0
		while True:
			for event in self.events[checked:]:
				if event.get("event") == event_type and all(event.get(name) == value for name, value in values.items()):
					return event
			checked = len(self.events)
			remaining = deadline - time.time()
			if remaining <= 0:
				raise AssertionError(f"No {event_type!r} event with {values} within {timeout} seconds. Received: {self.events}")
			self.socket.settimeout(remaining)
			try:
				self.events += self.socket.events()	# the server sends an empty list every few seconds when there are none
			except NetworkException:
				pass	# timed out, which the next loop reports


	def close(self):

		self.socket.close()


class ServerTestCase(unittest.TestCase):
	"""A test case with a server (`self.server`), started before the first test of the class and ended after the last one. When a test fails, the end of the server's log is added to the failure."""

	# Settings for `serverconfig.ini` by section, and the text of files to put in the server's folder, by name
	server_config = {}
	server_files = {}

	# For tests that stop the server or change what the other tests of the class rely on
	new_server_for_each_test = False


	@classmethod
	def setUpClass(cls):

		if find_server_path() is None:
			raise unittest.SkipTest("No server to test with. Put the sc4mp-server repository next to this one, or set SC4MP_SERVER_PATH to its folder.")

		if not cls.new_server_for_each_test:
			cls.server = ServerProcess(cls.server_config, cls.server_files)
			cls.addClassCleanup(cls.server.cleanup)	# also when starting fails
			cls.server.start()


	def setUp(self):

		if self.new_server_for_each_test:
			self.server = ServerProcess(self.server_config, self.server_files)
			self.addCleanup(self.server.cleanup)
			self.server.start()


	def run(self, result=None):

		result = super().run(result)

		# Add the end of the server's log to this test's failure or error, since that's usually where the reason is
		for problems in (getattr(result, "failures", []), getattr(result, "errors", [])):
			if problems and problems[-1][0] is self and LOG_HEADING not in problems[-1][1]:
				problems[-1] = (self, problems[-1][1] + self.logs())

		return result


	def logs(self):
		"""Returns what's added to the message of a failed test."""

		server = getattr(self, "server", None)
		if server is None:
			return ""
		return server.log_tail()


	def temporary_directory(self):
		"""Returns a new folder that's deleted when the test ends."""

		directory = Path(tempfile.mkdtemp(prefix="sc4mp-test-"))
		self.addCleanup(shutil.rmtree, directory, ignore_errors=True)
		return directory


def make_savegame(template, destination, x=None, y=None, mode=1, city=None, mayor=None, date=1):
	"""Writes a small savegame like `template` (any savegame), with the values the server and the launcher read from it changed.

	`mode` is 1 for a city the player established and 0 for an empty tile. `date` is any number: a different one changes the simulation date subfile, as the game does when the player saves after playing on. `None` keeps a value as it is in `template`.

	Only the three subfiles the server and the launcher read are written (uncompressed), so the file is a few KB and isn't a savegame the game could open.
	"""

	# Reading a subfile also reads a few bytes past its end (see `SC4Savegame.decompress`),
	# so only as many bytes as its header says it has are kept.
	def read_subfile(savegame, type_id):
		return savegame.decompress_subfile(type_id).getvalue()[:savegame.get_subfile_header(type_id)[2]]

	# Reading a savegame prints a line, which would clutter the tests' output
	with contextlib.redirect_stdout(io.StringIO()):
		with SC4Savegame(str(template), error_callback=None) as savegame:
			region_view = read_subfile(savegame, REGION_VIEW_SUBFILE)
			date_subfile = bytearray(read_subfile(savegame, DATE_SUBFILE))
			budget = read_subfile(savegame, BUDGET_SUBFILE)

	region_view = edit_region_view(region_view, x, y, mode, city, mayor)
	# The day number is the last 4 bytes, where the game keeps it
	if date is not None:
		struct.pack_into("<L", date_subfile, len(date_subfile) - 4, date)

	subfiles = [
		(REGION_VIEW_SUBFILE, region_view),
		(DATE_SUBFILE, bytes(date_subfile)),
		(BUDGET_SUBFILE, budget),
	]

	# A DBPF file: a 96-byte header, the subfiles, then an index with the type, group, instance, offset and size of each subfile
	HEADER_SIZE = 96
	body = b""
	index = b""
	for type_id, data in subfiles:
		stored = store_uncompressed(data)
		# Each subfile starts with a 9-byte header: its size, the compression ID and its size once decompressed.
		# Like in the game's savegames, the size in the index counts the header too,
		# so reading a subfile reads a few bytes past its end, as it does with real savegames.
		stored = struct.pack("<L", len(stored) + 9) + b"\x10\xfb" + len(data).to_bytes(3, "big") + stored
		index += bytes.fromhex(type_id)[::-1] + bytes(8) + struct.pack("<LL", HEADER_SIZE + len(body), len(stored))
		body += stored

	header = b"DBPF" + struct.pack("<LL", 1, 0) + bytes(12)	# identifier, version, reserved
	header += struct.pack("<LL", 0, 0)	# dates created and modified
	header += struct.pack("<LLLL", 7, len(subfiles), HEADER_SIZE + len(body), len(index))	# index version, entries, offset and size
	header += bytes(16)	# no holes, index minor version
	header += bytes(32)	# reserved

	Path(destination).write_bytes(header + body + index)

	return Path(destination)


def edit_region_view(data, x, y, mode, city, mayor):
	"""Changes the location, mode and names in a savegame's region view subfile (see `SC4Savegame.get_SC4ReadRegionalCity` for its layout)."""

	# Where the mode flag is depends on the subfile's version
	version = struct.unpack_from("<HH", data, 0)
	offset = 4 + 28	# the version, then the location, size and population
	if version > (1, 9):
		offset += 4
	if version > (1, 10):
		offset += 1	# mayor rating
	offset += 1 + 1 + 4 + 20	# star count, tutorial flag, city GUID and 20 unknown bytes

	start = bytearray(data[:offset + 1])
	if x is not None:
		struct.pack_into("<L", start, 4, x)
	if y is not None:
		struct.pack_into("<L", start, 8, y)
	if mode is not None:
		start[offset] = mode

	# Then the city name, the former city name and the mayor name, each as its length followed by the text
	names = []
	position = offset + 1
	for _ in range(3):
		length = struct.unpack_from("<L", data, position)[0]
		names.append(data[position + 4:position + 4 + length])
		position += 4 + length
	if city is not None:
		names[0] = city.encode()
	if mayor is not None:
		names[2] = mayor.encode()

	end = data[position:]

	edited = bytes(start)
	for name in names:
		edited += struct.pack("<L", len(name)) + name
	return edited + end


def store_uncompressed(data):
	"""Returns `data` in the compression format of DBPF subfiles (QFS) without compressing it: runs of plain bytes, each after a control byte with the run's length."""

	stored = bytearray()
	position = 0

	# Runs of 4 to 112 bytes, in multiples of 4 (control bytes 224 to 251)
	while len(data) - position >= 4:
		length = min(112, (len(data) - position) // 4 * 4)
		stored.append(223 + length // 4)
		stored += data[position:position + length]
		position += length

	# The last 0 to 3 bytes (control bytes 252 to 255), which also end the data
	stored.append(252 + len(data) - position)
	stored += data[position:]

	return bytes(stored)
