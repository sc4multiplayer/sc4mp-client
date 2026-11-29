"""Joining a server downloads its plugins and regions."""

import unittest
from pathlib import Path

import harness
import launcher


class JoinTest(launcher.LauncherTestCase):


	def test_join_downloads_plugins_and_regions(self):

		server = self.launcher.Server(harness.HOST, self.server.port)
		loader = self.launcher.ServerLoader(None, server)
		loader.fetch_server()
		loader.authenticate()
		loader.load("plugins")
		loader.load("regions")

		storage_path = Path(self.launcher.SC4MP_LAUNCHPATH)

		# The same files as on the server (except the savegame backups, which stay there)
		server_plugins = harness.files_on_disk(self.server.path / "Plugins")
		server_regions = harness.files_on_disk(self.server.path / "Regions", skip=["_Backups"])
		self.assertTrue(server_plugins)
		self.assertTrue([relpath for _, _, relpath in server_regions if relpath.endswith(".sc4")])
		self.assertEqual(harness.files_on_disk(storage_path / "Plugins" / "server"), server_plugins)
		self.assertEqual(harness.files_on_disk(storage_path / "Regions"), server_regions)

		# The player is logged in, so they can save cities
		self.assertTrue(server.user_id)
		self.assertIn(harness.hash_user_id(server.user_id), self.server.json("_Database", "users.json"))

		# And the regions are made ready for the game
		loader.prep_regions()
		self.assertIn(harness.DEFAULT_REGION, [region.name for region in server.regions])
		self.assertTrue((storage_path / "Regions" / "_Refresh" / "region.ini").exists())


if __name__ == "__main__":
	unittest.main()
