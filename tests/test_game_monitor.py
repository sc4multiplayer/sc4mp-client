"""The game monitor, which runs while the player is in the game: it pushes the cities they save and downloads the ones other players save."""

import shutil
import time
import types
import unittest

import harness
import launcher
from core.networking import RefusedException


class GameMonitorTest(launcher.LauncherTestCase):
	"""The tests share one game session (a joined server, the game monitor and the SC4MP DLL), and use different tiles."""


	@classmethod
	def setUpClass(cls):

		super().setUpClass()

		cls.joined_server = cls.join()
		cls.game_monitor, cls.game = cls.start_game_monitor(cls.joined_server)

		cls.dll = launcher.FakeDLL(cls.game.bridge_port)
		cls.addClassCleanup(cls.dll.close)


	def meltdowns_supported(self):
		"""Whether the server relays in-game events like nuclear meltdowns (older servers drop the connection on the request)."""

		try:
			with self.server.connect("meltdown-probe") as s:
				s.game_event("nuclear_meltdown", "Nowhere")
		except RefusedException:
			return True	# "That isn't one of your cities."
		except Exception:
			return False
		return True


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

		# A nuclear power plant exploding there reaches the other players
		if not self.meltdowns_supported():
			return
		listener = self.server.subscribe("meltdown-listener")
		self.addCleanup(listener.close)
		self.dll.send(type="nuclear_meltdown", name="Llamaville", path=str(path))
		event = listener.wait_for("nuclear_meltdown", timeout=30, city="Llamaville")
		self.assertEqual(event["user_id"], harness.hash_user_id(self.joined_server.user_id))


	def test_established_city_is_saved_to_claim_it(self):

		# The game's savegame of the empty tile, as the player found it (unchanged, so the launcher doesn't push it as a save)
		path = launcher.local_savegame_path(16, 4)

		self.dll.send(type="city_established", name="Newville", path=str(path))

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


	def test_meltdown_elsewhere_brings_the_advisor(self):

		if not self.meltdowns_supported():
			self.skipTest("The server doesn't relay nuclear meltdowns.")

		savegame = harness.make_savegame(self.server.savegame_path(20, 12), self.temporary_directory() / "city.sc4", city="Fallout", mayor="Dora", date=2)
		self.assertEqual(self.server.push("dora", [savegame]), "ok")

		with self.server.connect("dora") as s:
			s.game_event("nuclear_meltdown", "Fallout")

		# The DLL brings up the environment advisor
		self.assertIsNotNone(self.dll.wait_for("neighbor_meltdown", mayor="Dora", city="Fallout"), self.dll.messages)


	def test_disaster_elsewhere_brings_the_advisor(self):

		if not self.meltdowns_supported():
			self.skipTest("The server doesn't relay in-game events.")

		savegame = harness.make_savegame(self.server.savegame_path(20, 16), self.temporary_directory() / "city.sc4", city="Twisterton", mayor="Eve", date=2)
		self.assertEqual(self.server.push("eve", [savegame]), "ok")

		# Only for a city open in the same region
		self.dll.send(type="city_loaded", name="Homeville", path=str(launcher.local_savegame_path(0, 20)))
		try:
			with self.server.connect("eve") as s:
				s.game_event("disaster_tornado", "Twisterton")
		except RefusedException:
			self.skipTest("The server doesn't relay disasters.")

		# The DLL brings up the safety advisor
		self.assertIsNotNone(self.dll.wait_for("neighbor_disaster", mayor="Eve", city="Twisterton", disaster="tornado", text="a tornado"), self.dll.messages)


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
		game_monitor = types.SimpleNamespace(cities={path: harness.md5(path)}, unpushed_cities=set(), city_hashcode_cache={}, city_dates={}, DATE_SUBFILE=launcher.sc4mpclient.GameMonitor.DATE_SUBFILE, DATE_SUBFILE_DAY_FROM_END=launcher.sc4mpclient.GameMonitor.DATE_SUBFILE_DAY_FROM_END)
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
		game_monitor.replace_city(region_path, (16, 16), cache_path, f"{harness.DEFAULT_REGION}/{path.name}")
		self.assertEqual(harness.md5(path), harness.md5(server_copy))


class ClaimLimitTest(launcher.LauncherTestCase):
	"""With its own server, since the player's claims count against the region's limit (one city by default)."""


	@classmethod
	def setUpClass(cls):

		super().setUpClass()

		cls.joined_server = cls.join()
		cls.game_monitor, cls.game = cls.start_game_monitor(cls.joined_server)

		cls.dll = launcher.FakeDLL(cls.game.bridge_port)
		cls.addClassCleanup(cls.dll.close)


	def test_warned_at_the_claim_limit(self):

		# The player's one city in the region
		savegame = harness.make_savegame(self.server.savegame_path(0, 0), self.temporary_directory() / "city.sc4", city="Firstville", mayor="Alice", date=2)
		self.assertEqual(self.server.push(self.joined_server.user_id, [savegame]), "ok")
		shutil.copy(savegame, launcher.local_savegame_path(0, 0))	# as the player saved it

		# Their own city isn't warned about
		self.dll.send(type="city_loaded", name="Firstville", path=str(launcher.local_savegame_path(0, 0)))
		self.assertIsNone(self.dll.wait_for("alert", timeout=5), self.dll.messages)

		# An empty tile is, since a city founded there won't be saved
		self.dll.send(type="city_loaded", name="New City", path=str(launcher.local_savegame_path(8, 8)))
		alert = self.dll.wait_for("alert", title="Claim Limit Reached")
		self.assertIsNotNone(alert, self.dll.messages)
		self.assertIn("(1 city)", alert["text"])


if __name__ == "__main__":
	unittest.main()
