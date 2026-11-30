"""Joining a server hard links its plugins from the download cache, instead of copying them every time (#389)."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import harness
import launcher


class LinkOrCopyTest(unittest.TestCase):
	"""The launcher's `link_or_copy`, which doesn't need a server."""


	def setUp(self):

		self.directory = Path(tempfile.mkdtemp(prefix="sc4mp-test-"))
		self.addCleanup(shutil.rmtree, self.directory, ignore_errors=True)

		self.source = self.directory / "source.dat"
		self.source.write_bytes(b"plugin data")
		self.destination = self.directory / "destination.dat"


	def test_links_the_file(self):

		self.assertTrue(launcher.sc4mpclient.link_or_copy(self.source, self.destination))
		self.assertTrue(os.path.samefile(self.source, self.destination))
		self.assertEqual(self.destination.read_bytes(), b"plugin data")


	def test_copies_the_file_if_it_cant_be_linked(self):

		# eg. the cache is on another drive, or the file system doesn't support hard links
		with mock.patch.object(launcher.sc4mpclient.os, "link", side_effect=OSError("Invalid cross-device link")):
			self.assertFalse(launcher.sc4mpclient.link_or_copy(self.source, self.destination))
		self.assertFalse(os.path.samefile(self.source, self.destination))
		self.assertEqual(self.destination.read_bytes(), b"plugin data")


class JoinLinkTest(launcher.LauncherTestCase):


	def test_cached_plugins_are_linked_and_regions_copied(self):

		# The first join downloads the files into the cache, the second one uses the cached files
		self.join()
		self.join()

		storage_path = Path(self.launcher.SC4MP_LAUNCHPATH)
		cache_path = storage_path / "_Cache"

		# The plugins are the cached files, and still the same files as on the server
		plugin_paths = [path for path in (storage_path / "Plugins" / "server").rglob("*") if path.is_file()]
		self.assertTrue(plugin_paths)
		for path in plugin_paths:
			self.assertTrue(os.path.samefile(path, cache_path / harness.md5(path)), path)
		self.assertEqual(harness.files_on_disk(storage_path / "Plugins" / "server"), harness.files_on_disk(self.server.path / "Plugins"))

		# The regions are copies, since SC4 writes to them and the launcher changes `region.ini`
		region_paths = [path for path in (storage_path / "Regions").rglob("*") if path.is_file()]
		self.assertTrue(region_paths)
		for path in region_paths:
			cached_path = cache_path / harness.md5(path)
			if cached_path.exists():
				self.assertFalse(os.path.samefile(path, cached_path), path)


if __name__ == "__main__":
	unittest.main()
