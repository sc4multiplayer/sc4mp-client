"""What the game monitor tells the player and the SC4MP DLL about their neighbours: the deals a neighbour made or cancelled with the
open city, and which savegame the open city's next push started from. These don't need a server or the game."""

import contextlib
import hashlib
import io
import struct
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path, PureWindowsPath
from unittest import mock

import launcher

GameMonitor = launcher.sc4mpclient.GameMonitor

BUY_POWER = 0x4773ffe0
SELL_POWER = 0x4773ffe1
SELL_GARBAGE = 0x4773ffe5


def deal(deal_type, other_tile, city_tile, flags=2):
	"""A deal as SC4 saves it in a region view, from the side of the city at `city_tile`."""

	return struct.pack("<HIiiiiqiiiiiiIII", 5, deal_type, other_tile[0], other_tile[1], 1000, 1000, 151, flags, city_tile[0], city_tile[1], 1000, 0, 1000, 2451590, 2451589, 2451954) + struct.pack("<HI", 2, 0) + struct.pack("<I", 2451590)


def game_monitor(**attributes):
	"""Only the game monitor's own state and methods these tests use, so no game monitor has to run."""

	attributes.setdefault("server", types.SimpleNamespace(server_id="test-server"))
	attributes.setdefault("hashcodes_lock", threading.Lock())
	monitor = types.SimpleNamespace(DEAL_TYPES=GameMonitor.DEAL_TYPES, DEAL_OPPOSITES=GameMonitor.DEAL_OPPOSITES, DEAL_ENDED_FLAGS=GameMonitor.DEAL_ENDED_FLAGS, **attributes)
	for name in ("get_deals_with", "get_deal_terms", "remember_own_cities", "load_own_city_deals", "save_own_city_deals", "confirm_synced", "start_saving"):
		setattr(monitor, name, types.MethodType(getattr(GameMonitor, name), monitor))
	return monitor


class DealsWithTest(unittest.TestCase):
	"""A deal has the tile at each end of its connection, which may be any tile of a large city, not just its top left one."""


	def test_large_cities(self):

		# Bravo (4 tiles wide, at 20, 16) buys power from Alpha (4 tiles wide, at 20, 20), across Alpha's tile 22, 20
		bravo = {"neighborDeals": [[], [deal(BUY_POWER, (22, 20), (20, 16))]]}

		monitor = game_monitor()
		self.assertEqual(monitor.get_deals_with(bravo, (20, 20), (20, 16), 4, 4), {SELL_POWER})	# from Alpha's side
		self.assertEqual(monitor.get_deals_with(bravo, (20, 16), (20, 20), 4, 4), {BUY_POWER})	# from Bravo's side


	def test_small_cities(self):

		bravo = {"neighborDeals": [[deal(SELL_GARBAGE, (3, 2), (3, 3))], []]}

		monitor = game_monitor()
		self.assertEqual(monitor.get_deals_with(bravo, (3, 3), (3, 2), 1, 1), {SELL_GARBAGE})
		self.assertEqual(monitor.get_deals_with(bravo, (3, 3), (4, 2), 1, 1), set())	# another city


	def test_deals_with_other_cities_dont_count(self):

		# Bravo's deal with Charlie, which is next to Alpha
		bravo = {"neighborDeals": [[deal(BUY_POWER, (24, 17), (23, 17))], []]}

		self.assertEqual(game_monitor().get_deals_with(bravo, (20, 20), (20, 16), 4, 4), set())


	def test_amounts(self):

		# The amount each deal is for (eg. 1,000 MWh of power), from either city's side
		bravo = {"neighborDeals": [[], [deal(BUY_POWER, (22, 20), (20, 16))]]}

		monitor = game_monitor()
		# And its monthly price in simoleons
		self.assertEqual(monitor.get_deal_terms(bravo, (20, 20), (20, 16), 4, 4), {SELL_POWER: (1000, 151)})
		self.assertEqual(GameMonitor.DEAL_AMOUNT_TEXTS[SELL_POWER].format(1000), "buy 1,000 MWh of power from us")


	def test_ended_deals_dont_count(self):

		bravo = {"neighborDeals": [[], [deal(BUY_POWER, (22, 20), (20, 16), flags=GameMonitor.DEAL_ENDED_FLAGS)]]}

		self.assertEqual(game_monitor().get_deals_with(bravo, (20, 20), (20, 16), 4, 4), set())


class OwnDealsTest(unittest.TestCase):


	def test_push_forgets_deals_added_live(self):
		"""A deal added live (the neighbour made it) that the player then cancelled and saved isn't one the neighbour can call off
		later, so it isn't remembered apart once the city is pushed."""

		monitor = game_monitor(live_deals={("plains", (20, 20), (20, 16)): {SELL_POWER}}, own_city_views={})
		with tempfile.TemporaryDirectory() as directory, mock.patch.object(launcher.sc4mpclient, "SC4MP_LAUNCHPATH", directory):
			(Path(directory) / "_Database").mkdir()
			monitor.remember_own_cities([])

		self.assertEqual(monitor.live_deals, {})


	def test_deals_are_kept_between_launches(self):
		"""The deals of the player's own cities as they last pushed or loaded them are still known the next time the launcher starts, so
		a deal a neighbour made while it was closed is news when the player loads the city (sc4multiplayer/sc4mp-dll#64)."""

		views = {("plains", (20, 16)): {"neighborDeals": [[deal(SELL_POWER, (24, 16), (20, 16))]], "citySizeX": 4}}
		with tempfile.TemporaryDirectory() as directory, mock.patch.object(launcher.sc4mpclient, "SC4MP_LAUNCHPATH", directory):
			(Path(directory) / "_Database").mkdir()
			game_monitor(own_city_views=views).save_own_city_deals()
			game_monitor(own_city_views={}, server=types.SimpleNamespace(server_id="other-server")).save_own_city_deals()

			loaded = game_monitor().load_own_city_deals()
			other = game_monitor(server=types.SimpleNamespace(server_id="other-server")).load_own_city_deals()

		self.assertEqual(loaded, {("plains", (20, 16)): {"neighborDeals": [[deal(SELL_POWER, (24, 16), (20, 16))]]}})
		self.assertEqual(other, {})	# each server's cities are its own


	def test_only_own_cities_are_remembered(self):
		"""Loading another mayor's city doesn't keep its deals as the player's, so taking it over later doesn't make every deal its old
		mayor made since news to the player."""

		alpha = {"tileXLocation": 20, "tileYLocation": 16, "citySizeX": 4, "neighborDeals": [[deal(SELL_POWER, (24, 16), (20, 16))]], "pendingConnections": None}
		owners = {"City - Alpha.sc4": hashlib.sha256(b"alice").hexdigest()[:32], "City - Bravo.sc4": hashlib.sha256(b"bob").hexdigest()[:32]}

		monitor = game_monitor(own_city_views={}, server=types.SimpleNamespace(server_id="test-server", user_id="alice", regions=[]), bridge=types.SimpleNamespace(connected=lambda: True))
		monitor.get_city_entry = lambda path: {"owner": owners[PureWindowsPath(path).name]}
		for name in ("show_loaded_neighbor_changes", "is_own"):
			setattr(monitor, name, types.MethodType(getattr(GameMonitor, name), monitor))

		with tempfile.TemporaryDirectory() as directory, mock.patch.object(launcher.sc4mpclient, "SC4MP_LAUNCHPATH", directory), mock.patch.object(launcher.sc4mpclient, "SC4Savegame") as savegame:
			(Path(directory) / "_Database").mkdir()
			(Path(directory) / "Regions" / "Plains").mkdir(parents=True)	# no neighbours, so nothing is told
			savegame.return_value.__enter__.return_value.get_SC4ReadRegionalCity.return_value = alpha

			# Bob's city
			monitor.loaded_city_path = "C:\\Regions\\Plains\\City - Bravo.sc4"
			monitor.show_loaded_neighbor_changes()
			self.assertEqual(monitor.own_city_views, {})

			# The player's own
			monitor.loaded_city_path = "C:\\Regions\\Plains\\City - Alpha.sc4"
			monitor.show_loaded_neighbor_changes()
			self.assertEqual(monitor.own_city_views, {("plains", (20, 16)): alpha})


class SyncedCopyTest(unittest.TestCase):
	"""When a neighbour saves, the server changes the open city's savegame too. Once the SC4MP DLL says the game has those changes,
	the city's next push starts from the server's copy, but not a push of a save the game started before that."""


	def setUp(self):

		self.key = ("plains", (20, 20))
		self.monitor = game_monitor(open_city_key=self.key, loaded_hashcodes={self.key: "loaded"}, synced_hashcodes={self.key: "synced"}, save_base_hashcodes=None)


	def test_confirmed_copy_is_the_base(self):

		self.monitor.confirm_synced("synced")

		self.assertEqual(self.monitor.loaded_hashcodes[self.key], "synced")
		self.assertNotIn(self.key, self.monitor.synced_hashcodes)


	def test_other_copy_isnt_confirmed(self):

		self.monitor.confirm_synced("older")	# eg. a copy the launcher asked about before a newer one came

		self.assertEqual(self.monitor.loaded_hashcodes[self.key], "loaded")


	def test_save_started_before_the_confirmation(self):

		self.monitor.start_saving()
		self.monitor.confirm_synced("synced")

		# The push of that save starts from what the game had when it started saving
		self.assertEqual(self.monitor.save_base_hashcodes[self.key], "loaded")
		# The next one from the server's copy
		self.assertEqual(self.monitor.loaded_hashcodes[self.key], "synced")


class PushedCopyTest(unittest.TestCase):
	"""Once a push went through, the city's next push starts from what was pushed, whatever the SC4MP DLL confirms after."""


	def setUp(self):

		directory = tempfile.TemporaryDirectory()
		self.addCleanup(directory.cleanup)
		patch = mock.patch.object(launcher.sc4mpclient, "SC4MP_LAUNCHPATH", directory.name)
		patch.start()
		self.addCleanup(patch.stop)

		self.path = Path(directory.name) / "Regions" / "Plains" / "City - Alpha.sc4"
		self.path.parent.mkdir(parents=True)
		self.path.write_bytes(b"saved")
		self.key = ("plains", (20, 20))
		self.during_push = lambda: None	# what happens in the game while the push is under way
		self.result = "ok"	# the server's answer
		self.before_sending = lambda: None
		self.sent = b""

		test = self

		class Socket:
			def __enter__(self):
				return self
			def __exit__(self, *args):
				pass
			def save(self, base_hashcodes):
				test.base_hashcodes = base_hashcodes
			def send_json(self, data):
				test.before_sending()
			def sendall(self, data):
				test.sent += data
			def save_result(self):
				test.during_push()
				return test.result

		self.monitor = game_monitor(
			server=types.SimpleNamespace(server_id="test-server", socket=Socket),
			bridge=mock.Mock(saved_path=None),
			open_city_key=self.key,
			loaded_hashcodes={self.key: "loaded"},
			synced_hashcodes={self.key: "synced"},
			save_base_hashcodes=None,
			pushed_dates={},
			PREFIX="",
		)
		setattr(self.monitor, "save", types.MethodType(GameMonitor.save, self.monitor))
		self.monitor.get_city_key = lambda path: self.key
		self.pushed = hashlib.md5(b"saved").hexdigest()
		self.monitor.get_date = lambda path: b"date"
		for name in ("set_overlay_state", "report", "report_quietly", "save_offline_regions", "remember_own_cities"):
			setattr(self.monitor, name, lambda *args, **kwargs: None)


	def test_late_confirmation(self):

		self.monitor.start_saving()
		self.monitor.save([self.path])
		self.assertEqual(self.base_hashcodes, ["loaded"])

		# The SC4MP DLL confirms a server copy older than the push only after it went through
		self.monitor.confirm_synced("synced")

		self.assertEqual(self.monitor.loaded_hashcodes[self.key], self.pushed)


	def test_saved_again_during_the_push(self):

		self.during_push = self.monitor.start_saving
		self.monitor.start_saving()
		self.monitor.save([self.path])

		# The second save's push starts from what the first one pushed
		self.assertEqual(self.monitor.save_base_hashcodes, {self.key: self.pushed})

		self.during_push = lambda: None
		self.monitor.save([self.path])
		self.assertEqual(self.base_hashcodes, [self.pushed])
		self.assertIsNone(self.monitor.save_base_hashcodes)


	def test_only_dates_of_saves_the_server_took(self):
		"""A save's date keeps older copies from replacing it (see `GameMonitor.replace_city`), but not when the server refused it."""

		self.result = "You don't own this tile."
		self.monitor.save([self.path])
		self.assertEqual(self.monitor.pushed_dates, {})

		self.result = "ok"
		self.monitor.save([self.path])
		self.assertEqual(self.monitor.pushed_dates, {self.path: b"date"})


	def test_saved_again_while_sending(self):
		"""What's sent is the copy kept when the push started, so a save the game writes during a long push can't be sent half done."""

		self.before_sending = lambda: self.path.write_bytes(b"autosaved")
		self.monitor.save([self.path])

		self.assertEqual(self.sent, b"saved")
		self.assertEqual(self.monitor.loaded_hashcodes[self.key], self.pushed)


class SyncedAfterNeighboursTest(unittest.TestCase):
	"""The server's copy of the open city is only confirmed once the game has every neighbour it was downloaded with,
	since that copy has what the neighbours changed in the open city, which the game gets from the neighbours' savegames."""


	def setUp(self):

		directory = tempfile.TemporaryDirectory()
		self.addCleanup(directory.cleanup)
		patches = [
			mock.patch.object(launcher.sc4mpclient, "SC4MP_LAUNCHPATH", directory.name),
			mock.patch.object(launcher.sc4mpclient, "sc4mp_config", {"GENERAL": {"auto_refresh": True}, "STORAGE": {"cache_size": 1000}}, create=True),	# only set once the launcher loads its settings
		]
		for patch in patches:
			patch.start()
			self.addCleanup(patch.stop)

		# The open city (Alpha) and its neighbour (Bravo), on disk as they were, and the server's newer copies, already downloaded
		region_path = Path(directory.name) / "Regions" / "Plains"
		region_path.mkdir(parents=True)
		(Path(directory.name) / "_Cache").mkdir()
		self.alpha = region_path / "City - Alpha.sc4"
		self.bravo = region_path / "City - Bravo.sc4"
		self.alpha_server = hashlib.md5(b"a").hexdigest()	# cached files are named after their md5, which the launcher checks
		self.bravo_server = hashlib.md5(b"b").hexdigest()
		(Path(directory.name) / "_Cache" / self.alpha_server).write_bytes(b"a")
		(Path(directory.name) / "_Cache" / self.bravo_server).write_bytes(b"b")
		file_table = [[self.alpha_server, 1, "Plains/City - Alpha.sc4"], [self.bravo_server, 1, "Plains/City - Bravo.sc4"]]

		class Socket:
			def __enter__(self):
				return self
			def __exit__(self, *args):
				pass
			def regions_table(self):
				test.file_table_requests += 1
				return file_table

		test = self
		self.file_table_requests = 0
		for path in (self.alpha, self.bravo):
			path.write_bytes(b"x")
		self.bridge = mock.Mock(saving=False, open_city_path="C:\\SimCity 4\\Regions\\Plains\\City - Alpha.sc4")
		self.monitor = game_monitor(
			server=types.SimpleNamespace(server_id="test-server", regions=[region_path], socket=Socket),
			event_listener=types.SimpleNamespace(pop=lambda event_type: None),
			guest=False,
			bridge=self.bridge,
			cities={self.alpha: "alpha-loaded", self.bravo: "bravo-old"},
			open_city_key=("plains", (20, 20)),
			loaded_hashcodes={("plains", (20, 20)): "alpha-loaded"},
			synced_hashcodes={},
			sent_synced_hashcode=None,
			unsynced_regions=set(),
			pending_downloads=[],
			resync=False,
			download_retry_time=None,
			deferred_downloads=[],
			save_start_time=None,
			DOWNLOAD_RETRY_DELAY=0,
			SAVE_TIMEOUT=GameMonitor.SAVE_TIMEOUT,
		)
		for name in ("download_cities", "is_open_region_downloaded", "is_open_city", "defer_download"):
			setattr(self.monitor, name, types.MethodType(getattr(GameMonitor, name), self.monitor))
		self.monitor.get_new_connections = lambda *args: None
		self.monitor.get_removed_connections = lambda *args: None
		self.monitor.get_deal_changes = lambda *args: None

		# Alpha is open in the game, so its savegame can't be replaced
		self.bravo_result = True
		self.replaced = []
		def replace_city(region_path, coords, cache_path, relpath):
			self.replaced.append(coords)
			if coords == (20, 20):
				if self.monitor.open_city_key == ("plains", (20, 20)):
					raise PermissionError("open in the game")
				self.monitor.cities[self.alpha] = cache_path.name
				return True
			if isinstance(self.bravo_result, Exception):
				raise self.bravo_result
			if self.bravo_result:
				self.monitor.cities[self.bravo] = cache_path.name
			return self.bravo_result
		self.monitor.replace_city = replace_city


	def download(self):
		"""What the launcher does when Bravo saves and the server changes Alpha's copy with it."""

		self.monitor.pending_downloads += [
			{"region": "Plains", "coords": [20, 20], "filename": "City - Alpha.sc4"},
			{"region": "Plains", "coords": [24, 20], "filename": "City - Bravo.sc4"},
		]
		self.monitor.download_cities()


	def synced(self):
		"""The copies the SC4MP DLL was asked to confirm."""

		return [call.args[0] for call in self.bridge.synced.call_args_list]


	def test_confirmed_when_the_neighbour_is_in_place(self):

		self.download()

		self.assertEqual(self.synced(), [self.alpha_server])


	def test_not_until_a_locked_neighbour_is_in_place(self):

		self.bravo_result = PermissionError("open in another program")
		self.download()
		self.assertEqual(self.synced(), [])

		# Tried again, and it goes through
		self.bravo_result = True
		self.monitor.download_cities()
		self.assertEqual(self.synced(), [self.alpha_server])


	def test_not_when_the_neighbour_was_kept(self):

		self.bravo_result = False	# eg. it has changes that couldn't be pushed
		self.download()

		self.assertEqual(self.synced(), [])


	def test_not_after_a_neighbour_failed(self):

		self.bravo_result = ValueError("unreadable")
		self.download()
		self.assertEqual(self.synced(), [])

		# It isn't tried again, so even once it's on disk the game may not have what it changed
		self.monitor.cities[self.bravo] = self.bravo_server
		self.monitor.pending_downloads.append({"region": "Plains", "coords": [20, 20], "filename": "City - Alpha.sc4"})
		self.monitor.download_cities()
		self.assertEqual(self.synced(), [])


	def test_open_city_isnt_reloaded_when_its_tile_isnt_known(self):
		"""The game is only told to reload the neighbours, never the open city, even when its tile wasn't known when it was loaded."""

		self.monitor.open_city_key = None	# eg. its savegame couldn't be read then
		self.bridge.open_city_path = "C:\\SimCity 4\\Regions\\Plains\\City - Alpha.sc4"
		def get_city_key(path):
			if path.name == "City - Alpha.sc4":
				return ("plains", (20, 20))
			return None
		self.monitor.get_city_key = get_city_key
		self.monitor.replace_city = lambda region_path, coords, cache_path, relpath: True	# eg. on Linux, where an open file can be replaced
		self.download()
		self.assertEqual([call.args for call in self.bridge.neighbor_saved.call_args_list], [("Plains", (24, 20))])

		# And when its savegame can't be read now either, no city in its region is reloaded
		self.bridge.neighbor_saved.reset_mock()
		self.monitor.get_city_key = lambda path: None
		self.download()
		self.assertEqual(self.bridge.neighbor_saved.call_args_list, [])


	def test_open_city_tile_is_known_once_saved(self):
		"""A city founded on a tile without a savegame the launcher could read gets its tile noted when the game saves it."""

		self.monitor.open_city_key = None
		self.monitor.get_city_key = lambda path: ("plains", (20, 20))
		setattr(self.monitor, "update_open_city_key", types.MethodType(GameMonitor.update_open_city_key, self.monitor))
		self.monitor.update_open_city_key("C:\\SimCity 4\\Regions\\Plains\\City - Alpha.sc4")
		self.assertEqual(self.monitor.open_city_key, ("plains", (20, 20)))


	def test_open_city_is_replaced_once_closed(self):
		"""The open city's savegame isn't replaced while SC4 has it open, nor tried again and again, only once the game closes it."""

		self.download()
		self.assertEqual(self.replaced, [(24, 20)])
		self.assertEqual(self.synced(), [self.alpha_server])	# the game still confirms it has what the neighbours changed

		# Nothing is tried again while the city stays open, so no savegame is read again
		requests = self.file_table_requests
		self.monitor.download_cities()
		self.assertEqual(self.file_table_requests, requests)
		self.assertEqual(self.replaced, [(24, 20)])

		# Once the game closes it, it's replaced
		self.monitor.open_city_key = None
		self.monitor.download_cities()
		self.assertEqual(self.replaced, [(24, 20), (20, 20)])
		self.assertEqual(self.monitor.cities[self.alpha], self.alpha_server)
		self.assertEqual(self.monitor.deferred_downloads, [])


	def test_not_while_saving(self):
		"""Downloads wait while the game saves, since SC4 may be writing the open city's savegame under a new name."""

		self.bridge.saving = True
		self.monitor.save_start_time = time.time()
		self.download()
		self.assertEqual(self.replaced, [])
		self.assertEqual(len(self.monitor.pending_downloads), 2)

		# Once the save is done, they go through
		self.bridge.saving = False
		self.monitor.download_cities()
		self.assertIn((24, 20), self.replaced)


	def test_open_city_savegame_missing(self):
		"""When the open city's savegame isn't there (eg. SC4 is saving it under a new name), a neighbour is tried again later,
		quietly, instead of being put in place without the game being told what it changed."""

		self.alpha.unlink()
		with mock.patch.object(launcher.sc4mpclient, "show_error") as show_error:
			self.download()
		show_error.assert_not_called()
		self.assertEqual(self.replaced, [])
		self.assertEqual(self.synced(), [])
		self.assertIn((24, 20), [event["coords"] for event in self.monitor.pending_downloads])

		# Once it's there again, the neighbour goes through
		self.alpha.write_bytes(b"saved")
		self.monitor.download_cities()
		self.assertIn((24, 20), self.replaced)
		self.assertEqual(self.synced(), [self.alpha_server])


class CityLoadedTest(unittest.TestCase):
	"""What the launcher does when the SC4MP DLL says the game loaded a city."""


	def setUp(self):

		self.game_monitor = mock.Mock()
		self.bridge = types.SimpleNamespace(game_monitor=self.game_monitor, guard=mock.Mock())
		self.bridge.handle = types.MethodType(launcher.sc4mpclient.GameBridge.handle, self.bridge)


	def load(self, path="C:\\SimCity 4\\Regions\\Plains\\City - Alpha.sc4"):

		with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
			self.bridge.handle({"type": "city_loaded", "name": "Alpha", "path": path})


	def test_warned_when_the_savegame_cant_be_read(self):
		"""The player is still warned that the city belongs to another mayor."""

		self.game_monitor.set_loaded_hashcode.side_effect = OSError("unreadable")
		self.load()

		self.bridge.guard.assert_called_once_with("C:\\SimCity 4\\Regions\\Plains\\City - Alpha.sc4", "Alpha")


	def test_live_deals_are_forgotten(self):
		"""Deals added live were the city open before, so they're forgotten when the game loads or exits a city."""

		self.game_monitor.live_deals = {("plains", (20, 20), (24, 20)): {SELL_POWER}}
		self.load()
		self.assertEqual(self.game_monitor.live_deals, {})

		self.game_monitor.live_deals = {("plains", (20, 20), (24, 20)): {SELL_POWER}}
		with contextlib.redirect_stdout(io.StringIO()):
			self.bridge.handle({"type": "city_exited", "name": "Alpha"})
		self.assertEqual(self.game_monitor.live_deals, {})


	def test_confirmation_can_be_asked_again(self):
		"""The server copy the SC4MP DLL was last asked to confirm is forgotten, so it's asked again for the city loaded now."""

		self.game_monitor.sent_synced_hashcode = "synced"
		self.load()
		self.assertIsNone(self.game_monitor.sent_synced_hashcode)


class LiveDealsTest(unittest.TestCase):


	def test_kept_by_tile(self):
		"""A deal added live is kept by the open city's region and tile, not its savegame's name,
		which SC4 changes when it first saves a city, so the deal is still known after."""

		monitor = game_monitor(live_deals={}, bridge=mock.Mock(open_city_path="C:\\SimCity 4\\Regions\\Plains\\(020-020) - Alpha - Alice.sc4"))
		setattr(monitor, "show_deal_changes", types.MethodType(GameMonitor.show_deal_changes, monitor))
		monitor.DEAL_AMOUNT_TEXTS = GameMonitor.DEAL_AMOUNT_TEXTS
		with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
			monitor.show_deal_changes((24, 20), Path("missing.sc4"), [SELL_POWER], [], (20, 20), 4, 4)

		self.assertEqual(monitor.live_deals, {("plains", (20, 20), (24, 20)): {SELL_POWER}})


class RegionsRefresherTest(unittest.TestCase):


	def test_in_game_refresh_keeps_the_thread_name(self):
		"""A refresh while the game is open runs on the game monitor's thread, which keeps its name in the log after,
		and a failed refresh waits a little before trying again."""

		launcher_state = types.SimpleNamespace(game_running=True)
		tries = []

		class Server:
			@property
			def regions(self):
				tries.append(time.time())
				if len(tries) == 2:
					launcher_state.game_running = False	# the player closed the game, so it isn't tried again
				raise OSError("the server can't be reached")

		refresher = launcher.sc4mpclient.RegionsRefresher(None, Server())
		refresher.RETRY_DELAY = 0.2
		thread = threading.current_thread()
		name = thread.name
		thread.name = "GmThread"
		try:
			with tempfile.TemporaryDirectory() as directory, mock.patch.object(launcher.sc4mpclient, "SC4MP_LAUNCHPATH", directory), mock.patch.object(launcher.sc4mpclient, "sc4mp_game_launcher", launcher_state, create=True), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
				refresher.run()
			self.assertEqual(thread.name, "GmThread")
		finally:
			thread.name = name

		self.assertEqual(len(tries), 2)
		self.assertGreaterEqual(tries[1] - tries[0], 0.2)


if __name__ == "__main__":
	unittest.main()
