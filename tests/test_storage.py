"""Managing stored data in the storage settings: how much space each folder of the launch path uses, and clearing it (#401)."""

import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import launcher

sc4mpclient = launcher.sc4mpclient


class StoredDataTest(unittest.TestCase):
	"""The folders are made in a temporary launch path, so no settings window is needed."""


	def setUp(self):

		self.launch_path = Path(tempfile.mkdtemp(prefix="sc4mp-test-"))
		self.addCleanup(shutil.rmtree, self.launch_path, ignore_errors=True)

		patcher = mock.patch.object(sc4mpclient, "SC4MP_LAUNCHPATH", str(self.launch_path))
		patcher.start()
		self.addCleanup(patcher.stop)

		for folder in ["_Cache", "_Offline", "_Salvage", "_Database"]:
			(self.launch_path / folder).mkdir()
			(self.launch_path / folder / "_README.txt").write_text("readme")


	def write(self, relpath, size):

		path = self.launch_path / relpath
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_bytes(b"x" * size)
		return path


	def test_size_without_readme(self):

		self.write("_Salvage/server/20260101000000/City.sc4", 100)
		self.write("_Salvage/server/20260102000000/City.sc4", 50)

		self.assertEqual(sc4mpclient.stored_data_size(self.launch_path / "_Salvage"), 150)


	def test_size_of_offline_copies_without_files_shared_with_the_cache(self):

		cached_path = self.write("_Cache/0123456789abcdef", 1000)
		linked_path = self.launch_path / "_Offline" / "server" / "Regions" / "Hills" / "City.sc4"
		linked_path.parent.mkdir(parents=True)
		os.link(cached_path, linked_path)
		self.write("_Offline/server/offline.json", 10)

		self.assertEqual(sc4mpclient.stored_data_size(self.launch_path / "_Offline"), 1010)
		self.assertEqual(sc4mpclient.stored_data_size(self.launch_path / "_Offline", shared=False), 10)


	def test_clearing_a_folder_keeps_its_readme(self):

		self.write("_Cache/0123456789abcdef", 10)
		self.write("_Cache/subfolder/file", 10)

		sc4mpclient.clear_storage_folder(self.launch_path / "_Cache")

		self.assertEqual([path.name for path in (self.launch_path / "_Cache").iterdir()], ["_README.txt"])
		self.assertEqual((self.launch_path / "_Cache" / "_README.txt").read_text(), "readme")


	def test_clearing_offline_copies_skips_the_ones_being_updated(self):

		self.write("_Offline/idle/offline.json", 10)
		self.write("_Offline/busy/offline.json", 10)

		# Another thread updates the copy of "busy" (eg. an export)
		locked = threading.Event()
		release = threading.Event()
		def update():
			with sc4mpclient.get_offline_regions_lock("busy"):
				locked.set()
				release.wait(10)
		thread = threading.Thread(target=update)
		thread.start()
		self.addCleanup(thread.join)
		self.addCleanup(release.set)
		self.assertTrue(locked.wait(10))

		self.assertEqual(sc4mpclient.clear_offline_regions(), 1)

		self.assertEqual(sorted(path.name for path in (self.launch_path / "_Offline").iterdir()), ["_README.txt", "busy"])


	def test_settings_ask_before_clearing(self):

		path = self.write("_Salvage/server/20260101000000/City.sc4", 100)
		window = mock.Mock(STORED_DATA=sc4mpclient.StorageSettingsUI.STORED_DATA)	# the settings window, without Tk

		# "No" keeps the cities
		with mock.patch.object(sc4mpclient.messagebox, "askyesno", return_value=False) as ask:
			sc4mpclient.StorageSettingsUI.clear_stored_data(window, "_Salvage")
		ask.assert_called_once()
		self.assertIn("can't be undone", ask.call_args.kwargs["message"])
		self.assertTrue(path.exists())

		# "Yes" deletes them, and the sizes are shown again
		with mock.patch.object(sc4mpclient.messagebox, "askyesno", return_value=True):
			sc4mpclient.StorageSettingsUI.clear_stored_data(window, "_Salvage")
		self.assertFalse(path.exists())
		window.show_stored_data_sizes.assert_called()


	def test_settings_never_clear_other_folders(self):

		path = self.write("_Database/servers.json", 10)
		window = mock.Mock(STORED_DATA=sc4mpclient.StorageSettingsUI.STORED_DATA)

		with mock.patch.object(sc4mpclient.messagebox, "askyesno", return_value=True) as ask:
			sc4mpclient.StorageSettingsUI.clear_stored_data(window, "_Database")

		ask.assert_not_called()
		self.assertTrue(path.exists())


if __name__ == "__main__":
	unittest.main()
