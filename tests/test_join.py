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

		# The same files as on the server (except the savegame backups, which stay there, and the placeholder file next to the regions, which isn't a region file)
		server_plugins = harness.files_on_disk(self.server.path / "Plugins")
		server_regions = harness.files_on_disk(self.server.path / "Regions", skip=["_Backups"])
		server_regions = {entry for entry in server_regions if "/" in entry[2]}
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


class RegionFilesTest(launcher.LauncherTestCase):


	def test_region_files(self):

		file_table = [
			["a", 1, "Hills/region.ini"],
			["b", 2, "Hills/config.bmp"],
			["c", 3, "Hills/City - New City (1).sc4"],
			["d", 4, "Hills/CITY.SC4"],
			["e", 5, "Hills/_Database/region.json"],
			["f", 6, "Hills\\_Database\\region.json"],	# from a server on Windows
			["g", 7, "___PUT YOUR REGIONS HERE___"],
			["h", 8, "Hills/readme.txt"],
			["i", 9, "Hills/Thumbs.db"],
			["j", 10, "Hills/Old cities/city.sc4"],
			["k", 11, "Hills/region.ini.bak"],
		]

		self.assertEqual([entry[0] for entry in self.launcher.get_region_files(file_table)], ["a", "b", "c", "d", "e", "f"])


	def test_join_skips_other_files(self):

		# Files a host left in the regions folder, which older servers still send
		regions = self.server.path / "Regions"
		stray_files = [
			regions / "readme.txt",
			regions / harness.DEFAULT_REGION / "readme.txt",
			regions / harness.DEFAULT_REGION / "Old cities" / "city.sc4",
		]
		for path in stray_files:
			path.parent.mkdir(parents=True, exist_ok=True)
			path.write_text("not for players", encoding="utf-8")

		# Saving a city exports the regions again
		savegame = harness.make_savegame(self.server.savegame_path(0, 0), self.temporary_directory() / "city.sc4", city="Strayville")
		self.assertEqual(self.server.push("stray-user", [savegame]), "ok")
		def exported():
			with self.server.connect() as s:
				return harness.md5(savegame) in [entry[0] for entry in s.regions_table()]
		self.assertTrue(harness.wait_for(exported))

		server = self.launcher.Server(harness.HOST, self.server.port)
		loader = self.launcher.ServerLoader(None, server)
		loader.fetch_server()
		loader.authenticate()
		loader.load("regions")

		storage_regions = Path(self.launcher.SC4MP_LAUNCHPATH) / "Regions"

		# The region files are there, but not the others
		self.assertEqual(harness.md5(storage_regions / harness.DEFAULT_REGION / self.server.tile(0, 0)["filename"]), harness.md5(savegame))
		self.assertTrue((storage_regions / harness.DEFAULT_REGION / "_Database" / "region.json").exists())
		for path in stray_files:
			self.assertFalse((storage_regions / path.relative_to(regions)).exists(), path)
		self.assertEqual(list(storage_regions.glob("___*")), [])

		# Or in the local copy of the regions for exporting, which is made from the same list
		relpaths = [entry[2] for entry in loader.regions_file_table]
		for path in stray_files:
			self.assertNotIn(path.relative_to(regions).as_posix(), relpaths)


if __name__ == "__main__":
	unittest.main()
