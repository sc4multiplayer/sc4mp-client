"""The game monitor, which runs while the player is in the game: it pushes the cities they save and downloads the ones other players save."""

import shutil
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
		game_monitor = types.SimpleNamespace(cities={path: harness.md5(path)}, unpushed_cities=set(), city_hashcode_cache={})
		for name in ("replace_city", "get_city_hashcode"):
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


class WelcomeTest(unittest.TestCase):
	"""The game monitor's welcome line in its status line, and the server's message of the day (#432). No server is needed."""


	def game_monitor(self, guest=False):
		"""Returns only the game monitor's own state that welcoming the player uses, with a status line."""

		game_monitor = types.SimpleNamespace(
			guest=guest, ui=types.SimpleNamespace(label={'text': ""}), overlay_ui=None, server=types.SimpleNamespace(server_name="Test server"),
			bridge=types.SimpleNamespace(status=lambda state: None, notify=lambda text, history=False: None),
			chat_welcomed=False, chat_motd_last=False, welcome_message=None,
		)
		for name in ("welcome", "report_quietly", "set_connected_state", "show_chat_event"):
			setattr(game_monitor, name, types.MethodType(getattr(launcher.sc4mpclient.GameMonitor, name), game_monitor))
		return game_monitor


	def test_motd_replaces_the_welcome_line(self):

		game_monitor = self.game_monitor()
		game_monitor.welcome()
		self.assertEqual(game_monitor.ui.label['text'], "Welcome, start a city and save to claim a tile.")

		# The server's default message of the day is the same text, which is shown in chat
		game_monitor.show_chat_event('welcome', {'event': 'welcome', 'server_name': "Test server", 'motd': "Welcome, start a city and save to claim a tile."})
		self.assertEqual(game_monitor.ui.label['text'], "")


	def test_welcome_line_without_motd(self):

		for guest, line in ((False, "Welcome, start a city and save to claim a tile."), (True, "Welcome, you've joined as a guest.")):
			with self.subTest(guest=guest):
				game_monitor = self.game_monitor(guest)
				game_monitor.welcome()
				game_monitor.show_chat_event('welcome', {'event': 'welcome', 'server_name': "Test server", 'motd': "  "})
				self.assertEqual(game_monitor.ui.label['text'], line)


	def test_motd_keeps_a_save_status(self):

		# The welcome event can arrive late (eg. the event listener connects after the player saved)
		game_monitor = self.game_monitor()
		game_monitor.welcome()
		game_monitor.report_quietly("Saving... (10/20KB)")
		game_monitor.show_chat_event('welcome', {'event': 'welcome', 'server_name': "Test server", 'motd': "Hello"})
		self.assertEqual(game_monitor.ui.label['text'], "Saving... (10/20KB)")


if __name__ == "__main__":
	unittest.main()
