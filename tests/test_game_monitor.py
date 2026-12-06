"""The game monitor, which runs while the player is in the game: it pushes the cities they save and downloads the ones other players save."""

import shutil
import time
import types
import unittest

import harness
import launcher


class GameMonitorTest(launcher.LauncherTestCase):
	"""The tests share one game session (a joined server, the game monitor and the SC4MP DLL), and use different tiles."""


	@classmethod
	def setUpClass(cls):

		super().setUpClass()

		cls.joined_server = cls.join()
		cls.game_monitor, cls.game = cls.start_game_monitor(cls.joined_server)

		cls.dll = launcher.FakeDLL(cls.game.bridge_port)
		cls.addClassCleanup(cls.dll.close)


	def test_saved_city_is_pushed(self):

		path = launcher.local_savegame_path(4, 4)

		# The game says it's saving, writes the savegame, then says which one it saved
		self.dll.send(type="pre_save", name="Llamaville")
		harness.make_savegame(path, path, city="Llamaville", mayor="Alice", date=2)
		self.dll.send(type="saved", name="Llamaville", path=str(path))

		# The player is told in game that it worked
		self.assertIsNotNone(self.dll.wait_for("notify", text_start="Saved successfully at "), self.dll.messages)
		self.assertIsNotNone(self.dll.wait_for("status", state="saved"), self.dll.messages)

		# And the city is theirs on the server
		tile = self.server.tile(4, 4)
		self.assertEqual(tile["owner"], harness.hash_user_id(self.joined_server.user_id))
		self.assertEqual(tile["city_name"], "Llamaville")
		self.assertEqual(tile["hashcode"], harness.md5(path))

		# So it's the player's, and the DLL autosaves it from now on
		message = self.dll.wait_for("autosave", path=str(path))
		self.assertIsNotNone(message, self.dll.messages)
		self.assertEqual(message["minutes"], 15)
		self.assertFalse(message["now"])

		# Its deals are kept as the player's (see `GameMonitor.own_city_views`).
		# Checked after the autosave message, which comes after they're kept,
		# while the "Saved successfully" message comes before.
		self.assertIn((harness.DEFAULT_REGION.lower(), (4, 4)), self.game_monitor.own_city_views)


	def test_established_city_is_saved_to_claim_it(self):

		# The game's savegame of the empty tile, as the player found it (unchanged, so the launcher doesn't push it as a save)
		path = launcher.local_savegame_path(16, 4)

		self.dll.send(type="city_established", name="Newville", path=str(path))

		message = self.dll.wait_for("autosave", path=str(path), now=True)
		self.assertIsNotNone(message, self.dll.messages)


	def test_city_on_a_tile_without_savegame_is_saved_to_claim_it(self):

		# A tile with no savegame (eg. in a region without placeholder cities), where the game names the city's savegame before it writes it (sc4multiplayer/sc4mp-server#361)
		path = launcher.local_savegame_path(16, 4).parent / "City - New City.sc4"
		self.assertFalse(path.exists())

		self.dll.send(type="city_established", name="New City", path=str(path))

		message = self.dll.wait_for("autosave", path=str(path), now=True)
		self.assertIsNotNone(message, self.dll.messages)


	def test_expired_city_asks_to_claim_it(self):

		# A city another mayor founded, whose claim expired
		path = launcher.local_savegame_path(20, 4)
		self.game_monitor.bridge.ask_to_claim(str(path), "Oldtown", {"owner": harness.hash_user_id("bob"), "mayor_name": "Bob"})

		# The DLL asks the player, and saves it right away if they claim it, then autosaves it
		message = self.dll.wait_for("claim_prompt", path=str(path))
		self.assertIsNotNone(message, self.dll.messages)
		self.assertEqual(message["title"], "Abandoned city")
		self.assertEqual(message["text"], "Mayor Bob's claim on Oldtown has expired. Claim it to make it yours.")
		self.assertEqual(message["minutes"], 15)


	def test_chat_reaches_the_game_with_its_time(self):

		before = time.time()
		self.server.chat("gina", "Hello from Gina")

		# The game gets when it was sent, for its chat panel's day dividers
		message = self.dll.wait_for("notify", text_start="Defacto: Hello from Gina")
		self.assertIsNotNone(message, self.dll.messages)
		self.assertGreaterEqual(message["time"], int(before) - 1)
		self.assertLessEqual(message["time"], time.time() + 1)


	def test_other_players_city_is_downloaded(self):

		path = launcher.local_savegame_path(12, 12)

		savegame = harness.make_savegame(self.server.savegame_path(12, 12), self.temporary_directory() / "city.sc4", city="Bobtown", mayor="Bob", date=2)
		self.assertEqual(self.server.push("bob", [savegame]), "ok")

		def downloaded():
			return harness.md5(path) == harness.md5(savegame)

		self.assertTrue(harness.wait_for(downloaded, timeout=40, interval=0.2), "The launcher didn't replace its savegame with the one the other player saved.")

		# Bob's city isn't pushed back as if the player had saved it
		self.assertEqual(self.server.tile(12, 12)["owner"], harness.hash_user_id("bob"))


	def test_region_view_is_told_about_downloaded_city(self):
		"""Guards against the region view showing another mayor's city as it was until the region is opened again, and against telling the game about it while a city is open."""

		# In the region view, the game is told once the other mayor's savegame is in place
		self.dll.send(type="city_exited", name="")
		self.assertTrue(harness.wait_for(lambda: self.game_monitor.bridge.open_city_path is None), "The launcher didn't see the game go back to the region view.")
		path = launcher.local_savegame_path(20, 20)
		start = len(self.dll.messages)
		savegame = harness.make_savegame(self.server.savegame_path(20, 20), self.temporary_directory() / "city.sc4", city="Erinville", mayor="Erin", date=2)
		self.assertEqual(self.server.push("erin", [savegame]), "ok")
		message = self.dll.wait_for("region_city_saved", timeout=40, since=start, x=20, z=20)
		self.assertIsNotNone(message, self.dll.messages)
		self.assertEqual(message["region"], harness.DEFAULT_REGION)
		self.assertEqual(harness.md5(path), harness.md5(savegame))

		# Not while a city is open, where `neighbor_saved` tells the game instead
		self.dll.send(type="city_loaded", name="Frankville", path=str(launcher.local_savegame_path(0, 20)))
		self.assertTrue(harness.wait_for(lambda: self.game_monitor.bridge.open_city_path is not None), "The launcher didn't see the game open the city.")
		start = len(self.dll.messages)
		savegame = harness.make_savegame(self.server.savegame_path(16, 20), self.temporary_directory() / "city.sc4", city="Gwenville", mayor="Gwen", date=2)
		self.assertEqual(self.server.push("gwen", [savegame]), "ok")
		self.assertIsNotNone(self.dll.wait_for("neighbor_saved", timeout=40, since=start, x=16, z=20), self.dll.messages)
		self.assertIsNone(self.dll.wait_for("region_city_saved", timeout=1, since=start), self.dll.messages)
		self.dll.send(type="city_exited", name="Frankville")


	def test_refused_city_isnt_remembered(self):
		"""A city the server refuses isn't the player's, so its deals aren't kept as theirs (see `GameMonitor.own_city_views`)."""

		path = launcher.local_savegame_path(8, 4)

		# Carol's city (not Bob's, who may have his one city in the region already), once the launcher has it
		savegame = harness.make_savegame(self.server.savegame_path(8, 4), self.temporary_directory() / "city.sc4", city="Carolville", mayor="Carol", date=2)
		self.assertEqual(self.server.push("carol", [savegame]), "ok")
		self.assertTrue(harness.wait_for(lambda: harness.md5(path) == harness.md5(savegame), timeout=40, interval=0.2), "The launcher didn't download the other player's city.")

		# The player saves it anyway
		self.dll.send(type="pre_save", name="Carolville")
		harness.make_savegame(path, path, city="Carolville", mayor="Alice", date=3)
		self.dll.send(type="saved", name="Carolville", path=str(path))

		self.assertIsNotNone(self.dll.wait_for("alert", text_start="Save push failed! "), self.dll.messages)
		self.assertNotIn((harness.DEFAULT_REGION.lower(), (8, 4)), self.game_monitor.own_city_views)


	def test_save_not_pushed_yet_isnt_replaced(self):
		"""A download doesn't replace a savegame that changed since the launcher last checked, which may be a save it hasn't pushed yet (#398)."""

		directory = self.temporary_directory()
		region_path = directory / "Regions" / harness.DEFAULT_REGION
		region_path.mkdir(parents=True)
		template = self.server.savegame_path(16, 16)
		path = harness.make_savegame(template, region_path / "City - Alpacaville.sc4", x=16, y=16, city="Alpacaville", mayor="Alice", date=1)

		# The server's newer copy, in the cache like a download
		server_copy = harness.make_savegame(template, directory / "server.sc4", x=16, y=16, city="Alpacaville", mayor="Alice", date=2)
		cache_path = directory / "_Cache" / harness.md5(server_copy)
		cache_path.parent.mkdir()
		shutil.copy(server_copy, cache_path)

		# Only the game monitor's own state that `replace_city` uses, so the running game monitor isn't touched
		game_monitor = types.SimpleNamespace(cities={path: harness.md5(path)}, unpushed_cities=set(), city_hashcode_cache={}, city_dates={}, pushed_dates={}, DATE_SUBFILE=launcher.sc4mpclient.GameMonitor.DATE_SUBFILE, DATE_SUBFILE_DAY_FROM_END=launcher.sc4mpclient.GameMonitor.DATE_SUBFILE_DAY_FROM_END)
		for name in ("replace_city", "get_city_hashcode", "get_day", "get_day_from_date", "get_date"):
			setattr(game_monitor, name, types.MethodType(getattr(launcher.sc4mpclient.GameMonitor, name), game_monitor))
		game_monitor.save_offline_regions = lambda city_paths: None	# not what this tests

		# The player saves again before the launcher checks the savegames
		harness.make_savegame(template, path, x=16, y=16, city="Alpacaville", mayor="Alice", date=3)
		saved = harness.md5(path)
		with self.assertRaises(PermissionError):
			game_monitor.replace_city(region_path, (16, 16), cache_path, f"{harness.DEFAULT_REGION}/{path.name}")
		self.assertEqual(harness.md5(path), saved)

		# Once the launcher has seen it (and pushed it), the download goes through
		game_monitor.cities[path] = saved
		self.assertTrue(game_monitor.replace_city(region_path, (16, 16), cache_path, f"{harness.DEFAULT_REGION}/{path.name}"))
		self.assertEqual(harness.md5(path), harness.md5(server_copy))

		# Then it's up to date, so it isn't replaced again, and what the download changed isn't told about twice
		self.assertFalse(game_monitor.replace_city(region_path, (16, 16), cache_path, f"{harness.DEFAULT_REGION}/{path.name}"))


	def test_older_copy_isnt_downloaded(self):
		"""A download never takes a city back in game time, so an older copy from the server can't undo what the player built since."""

		directory = self.temporary_directory()
		region_path = directory / "Regions" / harness.DEFAULT_REGION
		region_path.mkdir(parents=True)
		template = self.server.savegame_path(16, 16)
		path = harness.make_savegame(template, region_path / "City - Alpacaville.sc4", x=16, y=16, city="Alpacaville", mayor="Alice", date=2451600)

		def server_copy(date):
			copy = harness.make_savegame(template, directory / "server.sc4", x=16, y=16, city="Alpacaville", mayor="Alice", date=date)
			cache_path = directory / "_Cache" / harness.md5(copy)
			cache_path.parent.mkdir(exist_ok=True)
			shutil.copy(copy, cache_path)
			return cache_path

		# The player saved it on that day, and the server took it
		game_monitor = types.SimpleNamespace(cities={path: harness.md5(path)}, unpushed_cities=set(), city_hashcode_cache={}, city_dates={}, pushed_dates={}, DATE_SUBFILE=launcher.sc4mpclient.GameMonitor.DATE_SUBFILE, DATE_SUBFILE_DAY_FROM_END=launcher.sc4mpclient.GameMonitor.DATE_SUBFILE_DAY_FROM_END)
		for name in ("replace_city", "get_city_hashcode", "get_day", "get_day_from_date", "get_date"):
			setattr(game_monitor, name, types.MethodType(getattr(launcher.sc4mpclient.GameMonitor, name), game_monitor))
		game_monitor.save_offline_regions = lambda city_paths: None	# not what this tests
		game_monitor.pushed_dates[path] = game_monitor.get_date(path)
		self.assertEqual(game_monitor.get_day(path), 2451600)

		# A copy from a day before isn't downloaded
		saved = harness.md5(path)
		self.assertFalse(game_monitor.replace_city(region_path, (16, 16), server_copy(2451599), f"{harness.DEFAULT_REGION}/{path.name}"))
		self.assertEqual(harness.md5(path), saved)

		# A copy from a day after is
		newer = server_copy(2451601)
		self.assertTrue(game_monitor.replace_city(region_path, (16, 16), newer, f"{harness.DEFAULT_REGION}/{path.name}"))
		self.assertEqual(harness.md5(path), newer.name)

		# Its date is noted, to tell whether the player saved it next time it changes
		self.assertEqual(game_monitor.get_day_from_date(game_monitor.city_dates[path]), 2451601)

		# A save the server refused isn't kept from being replaced: only saves it took are (see `GameMonitor.save`)
		game_monitor.pushed_dates.clear()
		game_monitor.city_dates[path] = game_monitor.get_date(harness.make_savegame(template, directory / "refused.sc4", x=16, y=16, date=2451700))
		self.assertTrue(game_monitor.replace_city(region_path, (16, 16), server_copy(2451602), f"{harness.DEFAULT_REGION}/{path.name}"))


class ClaimLimitTest(launcher.LauncherTestCase):
	"""With its own server, since the player's claims count against the region's limit (one city by default)."""


	@classmethod
	def setUpClass(cls):

		super().setUpClass()

		cls.joined_server = cls.join()
		cls.game_monitor, cls.game = cls.start_game_monitor(cls.joined_server)

		cls.dll = launcher.FakeDLL(cls.game.bridge_port)
		cls.addClassCleanup(cls.dll.close)


	def claim_first_city(self):
		"""The player's one city in the region, the same in every test, so it doesn't matter which runs first."""

		savegame = harness.make_savegame(self.server.savegame_path(0, 0), self.temporary_directory() / "city.sc4", city="Firstville", mayor="Alice", date=2)
		self.assertEqual(self.server.push(self.joined_server.user_id, [savegame]), "ok")
		shutil.copy(savegame, launcher.local_savegame_path(0, 0))	# as the player saved it


	def test_warned_at_the_claim_limit(self):

		self.claim_first_city()

		# Their own city isn't warned about
		self.dll.send(type="city_loaded", name="Firstville", path=str(launcher.local_savegame_path(0, 0)))
		self.assertIsNone(self.dll.wait_for("alert", timeout=5), self.dll.messages)

		# An empty tile is, since a city founded there won't be saved
		self.dll.send(type="city_loaded", name="New City", path=str(launcher.local_savegame_path(8, 8)))
		alert = self.dll.wait_for("alert", title="Claim Limit Reached")
		self.assertIsNotNone(alert, self.dll.messages)
		self.assertIn("(1 city)", alert["text"])


	def test_established_city_isnt_saved_at_the_claim_limit(self):
		"""A city the player founds at the claim limit isn't saved to claim it, since the server would refuse it, and every autosave after."""

		self.claim_first_city()

		# On an empty tile with a savegame, and on one without (see `test_city_on_a_tile_without_savegame_is_saved_to_claim_it`)
		path = launcher.local_savegame_path(16, 4)
		new_path = path.parent / "City - New City.sc4"
		self.dll.send(type="city_established", name="Newville", path=str(path))
		self.dll.send(type="city_established", name="New City", path=str(new_path))

		self.assertIsNone(self.dll.wait_for("autosave", path=str(path), timeout=5), self.dll.messages)
		self.assertIsNone(self.dll.wait_for("autosave", path=str(new_path), timeout=1), self.dll.messages)


class OtherMayorsCityTest(launcher.LauncherTestCase):
	"""Cities claimed by other mayors, which the player can play in but not save to the server. With its own server, since a mayor can only claim one city in a region, and the other classes' tests claim cities for some of the same mayors (eg. Bob)."""


	@classmethod
	def setUpClass(cls):

		super().setUpClass()

		cls.joined_server = cls.join()
		cls.game_monitor, cls.game = cls.start_game_monitor(cls.joined_server)

		cls.dll = launcher.FakeDLL(cls.game.bridge_port)
		cls.addClassCleanup(cls.dll.close)


	def save_other_mayors_city(self, user_id, x, y, city, mayor, date):
		"""Another mayor saves their city at a tile. Returns their savegame, once the launcher has downloaded it."""

		path = launcher.local_savegame_path(x, y)
		savegame = harness.make_savegame(self.server.savegame_path(x, y), self.temporary_directory() / "city.sc4", city=city, mayor=mayor, date=date)
		self.assertEqual(self.server.push(user_id, [savegame]), "ok")
		self.assertTrue(harness.wait_for(lambda: harness.md5(path) == harness.md5(savegame), timeout=40, interval=0.2), f"The launcher didn't replace its savegame with {mayor}'s.")

		return savegame


	def save_refused(self, path, city, date):
		"""The player saves the city at `path` in game, after playing on to another day, and the server refuses it. Returns once the launcher has told the player."""

		start = len(self.dll.messages)
		self.dll.send(type="pre_save", name=city)
		harness.make_savegame(path, path, city=city, date=date)
		self.dll.send(type="saved", name=city, path=str(path))

		# Only an alert sent after this save counts, since the tests share the game session and every refused save gets the same alert
		self.assertIsNotNone(self.dll.wait_for("alert", text_start="Save push failed! ", since=start), self.dll.messages)


	def test_other_mayors_city_isnt_pushed_as_the_players(self):
		"""Guards against the player's save of a city another mayor claimed being taken as the player's, which would take the city from that mayor."""

		path = launcher.local_savegame_path(4, 4)
		bobs_savegame = self.save_other_mayors_city("bob", 4, 4, city="Bobtown", mayor="Bob", date=2)

		# Opening it warns the player that their saves there won't be kept
		self.dll.send(type="city_loaded", name="Bobtown", path=str(path))
		guard = self.dll.wait_for("guard", path=str(path))
		self.assertIsNotNone(guard, self.dll.messages)
		self.assertEqual(guard["owner"], "Bob")

		# They save it anyway
		self.save_refused(path, "Bobtown", date=3)

		# So the city is still Bob's on the server, as he saved it
		tile = self.server.tile(4, 4)
		self.assertEqual(tile["owner"], harness.hash_user_id("bob"))
		self.assertEqual(tile["hashcode"], harness.md5(bobs_savegame))

		# And the launcher doesn't treat it as the player's: it's never autosaved, which would only bring up a failed save every few minutes
		self.assertIsNone(self.dll.wait_for("autosave", path=str(path), timeout=5), self.dll.messages)


	def test_changes_to_other_mayors_city_are_replaced_by_their_next_save(self):
		"""Guards against the player's refused save of another mayor's city keeping that mayor's later saves out, which would leave the player with a copy of the city nobody else has."""

		path = launcher.local_savegame_path(12, 12)
		self.save_other_mayors_city("dave", 12, 12, city="Davetown", mayor="Dave", date=2)

		# The player plays on in Dave's city to a later day than Dave will, saves it, and goes back to the region
		self.dll.send(type="city_loaded", name="Davetown", path=str(path))
		self.save_refused(path, "Davetown", date=10)
		self.dll.send(type="city_exited", name="Davetown")

		# Dave's next save replaces the player's changes
		self.save_other_mayors_city("dave", 12, 12, city="Davetown", mayor="Dave", date=3)


class PlayerStatusTest(launcher.LauncherTestCase):
	"""What players are doing: the server is sent the player's status (their mayor name and the city they have open), and the SC4MP DLL is told which cities the other players have open."""

	server_config = {
		"CHAT": {
			"status_interval": 0,	# so the tests can change the player's status several times in a row
		},
	}


	@classmethod
	def setUpClass(cls):

		super().setUpClass()

		# The server the tests run with may be older than this feature (eg. CI uses the server's `main`)
		if not cls.server.info.get("player_status"):
			raise unittest.SkipTest("The server doesn't keep the players' statuses.")

		cls.joined_server = cls.join()
		cls.game_monitor, cls.game = cls.start_game_monitor(cls.joined_server)

		cls.dll = launcher.FakeDLL(cls.game.bridge_port)
		cls.addClassCleanup(cls.dll.close)


	def open_city(self, x, y):
		"""Opens a city in game, and returns once the game monitor has sent it to the server."""

		self.dll.send(type="city_loaded", name="Openville", path=str(launcher.local_savegame_path(x, y)))
		self.assertTrue(harness.wait_for(lambda: (self.game_monitor.sent_player_status or {}).get("coords") == [x, y], timeout=30), "The game monitor didn't send the open city.")


	def watch(self, user_id):
		"""Returns a player listening for the server's events, who joins now and so gets everyone's status."""

		watcher = self.server.subscribe(user_id)
		self.addCleanup(watcher.close)
		return watcher


	def playing_in_dll(self):
		"""Returns the tiles the DLL was last told other players have open, as (region, x, y, mayor, idle)."""

		with self.dll.lock:
			messages = list(self.dll.messages)

		playing = None
		for message in messages:
			if message.get("type") == "playing_reset":
				playing = []
			elif message.get("type") == "playing" and playing is not None:
				playing.append((message["region"], message["x"], message["y"], message["mayor"], message["idle"]))
		return playing


	def test_open_city_is_shared(self):
		"""Guards against the other players not being told which city the player opened, or still being shown it after the player closed it."""

		user_id = harness.hash_user_id(self.joined_server.user_id)

		self.open_city(4, 4)
		watcher = self.watch("open-watcher")
		watcher.wait_for("status", user_id=user_id, region=harness.DEFAULT_REGION, coords=[4, 4])

		self.dll.send(type="city_exited", name="Openville")
		watcher.wait_for("status", timeout=30, user_id=user_id, region=harness.DEFAULT_REGION, coords=None)


	def test_ping_is_shown_with_status(self):
		"""Guards against the ping shown in the game monitor (and the "Disconnected" warning) no longer working once the status is sent instead of pings."""

		requests = len(self.server.requests("Status"))
		self.game_monitor.ping = None	# so it's only shown again from the status

		self.open_city(12, 12)
		self.dll.send(type="city_exited", name="Openville")

		self.assertTrue(harness.wait_for(lambda: self.game_monitor.ping is not None), "The game monitor didn't show the ping.")
		self.assertGreater(len(self.server.requests("Status")), requests)
		self.assertFalse(self.game_monitor.disconnected)


	def test_other_players_cities_reach_the_dll(self):
		"""Guards against the DLL not being told which cities the other players have open, or still being told one after that player left."""

		carol = self.server.subscribe("carol")
		self.server.status("carol", mayor="Carol", region=harness.DEFAULT_REGION, coords=[8, 8])

		self.assertTrue(harness.wait_for(lambda: self.playing_in_dll() == [(harness.DEFAULT_REGION, 8, 8, "Carol", False)], timeout=30), self.dll.messages)

		# Carol's game closes, so her connection to the server ends
		carol.close()

		self.assertTrue(harness.wait_for(lambda: self.playing_in_dll() == [], timeout=30), self.dll.messages)


class PlayerStatusNotSharedTest(launcher.LauncherTestCase):
	"""The open city isn't shared when the player turned it off, and no status is sent to servers that don't know the request."""


	@classmethod
	def setUpClass(cls):

		super().setUpClass()

		cls.joined_server = cls.join()
		cls.game_monitor, cls.game = cls.start_game_monitor(cls.joined_server)

		cls.dll = launcher.FakeDLL(cls.game.bridge_port)
		cls.addClassCleanup(cls.dll.close)


	def open_city(self, x, y):
		"""Opens a city in game, and returns once the game monitor has had time to send it. It's closed again when the test ends, before what the test changed is put back."""

		self.assertTrue(harness.wait_for(self.game_monitor.event_listener.connected), "The event listener didn't subscribe.")

		self.dll.send(type="city_loaded", name="Hiddenville", path=str(launcher.local_savegame_path(x, y)))
		self.assertTrue(harness.wait_for(self.game_monitor.get_open_tile), "The game monitor didn't note the open city.")
		self.addCleanup(self.close_city)

		# The game monitor checks every second or so
		time.sleep(3)


	def close_city(self):

		self.dll.send(type="city_exited", name="Hiddenville")
		self.assertTrue(harness.wait_for(lambda: self.game_monitor.get_open_tile() is None), "The game monitor didn't note the closed city.")


	def test_city_not_shared_when_turned_off(self):
		"""Guards against the other players being told which city the player has open when they turned it off in the settings."""

		if not self.server.info.get("player_status"):
			self.skipTest("The server doesn't keep the players' statuses.")

		self.launcher.sc4mp_config["GENERAL"]["share_status"] = False
		self.addCleanup(self.launcher.sc4mp_config["GENERAL"].__setitem__, "share_status", True)

		self.open_city(4, 4)

		# A player who joins now gets everyone's status, followed by a chat message they send after joining
		watcher = self.server.subscribe("hidden-watcher")
		self.addCleanup(watcher.close)
		self.server.chat("hidden-watcher", "joined")
		watcher.wait_for("chat", message="joined")

		# The player's status still has their name, but not the region or city
		user_id = harness.hash_user_id(self.joined_server.user_id)
		statuses = [event for event in watcher.events if event.get("event") == "status" and event.get("user_id") == user_id]
		self.assertTrue(statuses, watcher.events)
		self.assertEqual([status for status in statuses if "region" in status or "coords" in status], [])


	def test_not_sent_to_older_servers(self):
		"""Guards against the launcher sending the request to servers that don't know it, which close the connection and log an error each time."""

		# As an older server's info, which doesn't have `player_status`
		self.joined_server.player_status = False
		self.addCleanup(setattr, self.joined_server, "player_status", self.server.info.get("player_status", False))

		requests = self.server.requests("Status")
		self.open_city(8, 8)

		self.assertEqual(self.server.requests("Status"), requests)
		self.assertIsNotNone(self.game_monitor.ping)


if __name__ == "__main__":
	unittest.main()
