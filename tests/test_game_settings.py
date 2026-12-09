"""The game's settings on a server: the `SimCity 4.cfg` the game uses there, and the folder the launcher keeps the servers' files in (the storage path)."""

import os
import shutil
import unittest
from pathlib import Path

import harness
import launcher


class SimCity4CfgTest(launcher.LauncherTestCase):
	"""With "sync_simcity_4_cfg" on, as it is by default."""


	def test_singleplayer_settings_are_put_back_when_the_game_closes(self):
		"""Guards against the player's singleplayer settings being replaced for good by the ones they use on a server."""

		self.launcher.sc4mp_config["GENERAL"]["sync_simcity_4_cfg"] = True

		# The player's own settings, from playing alone
		singleplayer_path = launcher.HOME_PATH / "Documents" / "SimCity 4" / self.launcher.get_sc4_cfg_name()
		singleplayer_path.parent.mkdir(parents=True)
		self.addCleanup(shutil.rmtree, singleplayer_path.parent, ignore_errors=True)
		singleplayer_path.write_bytes(b"singleplayer settings")

		# And the ones they used the last time they played on this server
		server = self.join()
		storage_path = Path(self.launcher.SC4MP_LAUNCHPATH)
		server_config_path = storage_path / "_Configs" / f"{server.server_id}.cfg"
		server_config_path.write_bytes(b"server settings")

		self.launcher.ServerLoader(None, server).prep_config()
		game_monitor, game = self.start_game_monitor(server)

		# While playing, both copies have the server's settings
		multiplayer_path = storage_path / self.launcher.get_sc4_cfg_name()
		self.assertEqual(multiplayer_path.read_bytes(), b"server settings")
		self.assertEqual(singleplayer_path.read_bytes(), b"server settings")

		# The game changes them (eg. when the player opens another region), and the launcher copies them over the singleplayer ones again.
		# The change is made once the launcher has seen the settings as they were, or it wouldn't know they changed.
		self.assertTrue(harness.wait_for(lambda: game_monitor.cfg_hashcode is not None), "The launcher didn't check the game's settings.")
		multiplayer_path.write_bytes(b"settings changed in game")

		def copied():
			try:
				return singleplayer_path.read_bytes() == b"settings changed in game"
			except FileNotFoundError:
				return False	# the launcher deletes the old copy just before it copies the new one

		self.assertTrue(harness.wait_for(copied), "The launcher didn't copy the changed settings.")

		self.stop_game_monitor(game_monitor, game)
		self.assertFalse(game_monitor.is_alive(), "The game monitor didn't end after the game closed.")

		# The player's own settings are back as they were, and the changed ones are kept for the next time they join the server
		self.assertEqual(singleplayer_path.read_bytes(), b"singleplayer settings")
		self.assertFalse(singleplayer_path.with_name("SimCity 4.cfg.bak").exists())
		self.assertEqual(server_config_path.read_bytes(), b"settings changed in game")


class StoragePathTest(launcher.LauncherTestCase):
	"""The storage path set to a relative path in the storage settings. The tests share one game session."""


	@classmethod
	def setUpClass(cls):

		cls.use_dll_bridge()
		super().setUpClass()

		# The launcher runs from its own folder, where its `config.ini` is (see `main`), so a relative path is in there
		cls.addClassCleanup(os.chdir, os.getcwd())
		os.chdir(cls.storage_path)

		# Set as the storage settings window does, which then restarts the launcher to use it
		cls.launcher.update_config_value("STORAGE", "storage_path", "My SC4MP")
		cls.launcher.sc4mp_config.update()
		cls.stop_database()
		cls.launcher.load_config()
		cls.launcher.create_subdirectories()
		cls.launcher.load_database()
		(Path(cls.launcher.SC4MP_LAUNCHPATH) / "SimCity 4.cfg").write_bytes(b"")

		cls.joined_server = cls.join()
		cls.game_monitor, cls.game = cls.start_game_monitor(cls.joined_server)

		cls.dll = launcher.FakeDLL(cls.game.bridge_port)
		cls.addClassCleanup(cls.dll.close)


	def test_joining_puts_the_servers_files_in_the_storage_path(self):
		"""Guards against a server's plugins and regions going somewhere other than the folder the player chose for them."""

		storage_path = self.storage_path / "My SC4MP"

		self.assertEqual(harness.files_on_disk(storage_path / "Plugins" / "server"), harness.files_on_disk(self.server.path / "Plugins"))

		# By name only, since the other test saves one of them
		server_savegames = {relpath for _, _, relpath in harness.files_on_disk(self.server.path / "Regions", skip=["_Backups"]) if relpath.endswith(".sc4")}
		local_savegames = {relpath for _, _, relpath in harness.files_on_disk(storage_path / "Regions") if relpath.endswith(".sc4")}
		self.assertTrue(server_savegames)
		self.assertLessEqual(server_savegames, local_savegames)


	def test_saved_city_is_pushed_from_the_storage_path(self):
		"""Guards against saves never being pushed with a relative storage path, as when the launcher looked for them in a folder inside it."""

		path = launcher.local_savegame_path(4, 4)

		self.dll.send(type="pre_save", name="Llamaville")
		harness.make_savegame(path, path, city="Llamaville", mayor="Alice", date=2)
		self.dll.send(type="saved", name="Llamaville", path=str(path))

		self.assertIsNotNone(self.dll.wait_for("notify", text_start="Saved successfully at "), self.dll.messages)
		self.assertEqual(self.server.tile(4, 4)["owner"], harness.hash_user_id(self.joined_server.user_id))


if __name__ == "__main__":
	unittest.main()
