"""The game monitor, which runs while the player is in the game: it pushes the cities they save and downloads the ones other players save."""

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


if __name__ == "__main__":
	unittest.main()
