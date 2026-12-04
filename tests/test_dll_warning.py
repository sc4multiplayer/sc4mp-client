"""The warning for DLL plugins a server sends, and the known files that don't get it (#369)."""

import hashlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import harness
import launcher

sc4mpclient = launcher.sc4mpclient

KNOWN_DLL = b"a well-known DLL mod"
UNKNOWN_DLL = b"a DLL nobody knows"


class KnownFileTest(unittest.TestCase):


	def setUp(self):

		self.directory = Path(tempfile.mkdtemp(prefix="sc4mp-test-"))
		self.addCleanup(shutil.rmtree, self.directory, ignore_errors=True)


	def test_dlls_the_launcher_ships_are_known_whatever_their_name(self):

		shipped_path = sorted(Path(sc4mpclient.SC4MP_RESOURCES_PATH).glob("*.dll"))[0]
		path = self.directory / "renamed.dll"
		shutil.copy(shipped_path, path)

		self.assertTrue(sc4mpclient.is_known_file(path))


	def test_listed_files_are_known(self):

		path = self.directory / "mod.dll"
		path.write_bytes(KNOWN_DLL)
		self.assertFalse(sc4mpclient.is_known_file(path))

		known_files = [("mod.dll", "https://example.com/mod", hashlib.sha256(KNOWN_DLL).hexdigest().upper())]
		with mock.patch.object(sc4mpclient, "SC4MP_KNOWN_FILES", known_files):
			self.assertTrue(sc4mpclient.is_known_file(path))


class DLLWarningTest(launcher.LauncherTestCase):
	"""Joins a server that sends DLLs, with the loading window (and its questions) replaced by mocks."""

	new_server_for_each_test = True


	def setUp(self):

		# A server with only these plugins
		self.server = harness.ServerProcess()
		self.addCleanup(self.server.cleanup)
		plugins_path = self.server.path / "Plugins"
		plugins_path.mkdir()
		(plugins_path / "known.dll").write_bytes(KNOWN_DLL)
		(plugins_path / "unknown.dll").write_bytes(UNKNOWN_DLL)
		self.server.start()

		self.joined_server = self.launcher.Server(harness.HOST, self.server.port)
		self.loader = self.launcher.ServerLoader(None, self.joined_server)
		self.loader.fetch_server()
		self.loader.authenticate()

		self.plugins_path = Path(self.launcher.SC4MP_LAUNCHPATH) / "Plugins" / "server"


	def load_plugins(self, answer):
		"""Loads the server's plugins like the loading window does, answering `answer` to the warning. Returns the mock of the warning."""

		known_files = [("known.dll", "https://example.com/known", hashlib.sha256(KNOWN_DLL).hexdigest())]
		self.loader.ui = mock.MagicMock()

		with mock.patch.object(sc4mpclient, "sc4mp_ui", mock.MagicMock()), mock.patch.object(sc4mpclient, "messagebox") as messagebox, mock.patch.object(sc4mpclient, "SC4MP_KNOWN_FILES", known_files):
			messagebox.askyesnocancel.return_value = answer
			self.loader.load("plugins")

		return messagebox


	def test_unknown_dll_is_only_put_in_place_if_allowed(self):

		# "No": the unknown DLL is downloaded into the cache, but not put in the plugins, and the known one doesn't get the warning
		messagebox = self.load_plugins(False)
		messagebox.askyesnocancel.assert_called_once()
		message = messagebox.askyesnocancel.call_args.kwargs["message"]
		self.assertIn("unknown.dll", message)
		self.assertIn(self.joined_server.server_name, message)
		self.assertIn(f"{harness.HOST}:{self.server.port}", message)
		self.assertEqual(messagebox.askyesnocancel.call_args.kwargs["default"], messagebox.NO)
		self.assertTrue((self.plugins_path / "known.dll").exists())
		self.assertFalse((self.plugins_path / "unknown.dll").exists())
		self.assertTrue((Path(self.launcher.SC4MP_LAUNCHPATH) / "_Cache" / hashlib.md5(UNKNOWN_DLL).hexdigest()).exists())
		self.assertEqual([path.name for path, _ in self.loader.dll_plugin_paths], ["known.dll"])

		# "Yes" (now from the cache): it's put in place and remembered
		self.load_plugins(True)
		self.assertEqual((self.plugins_path / "unknown.dll").read_bytes(), UNKNOWN_DLL)
		self.assertEqual(sorted(path.name for path, _ in self.loader.dll_plugin_paths), ["known.dll", "unknown.dll"])

		# So it isn't asked about again
		messagebox = self.load_plugins(None)
		messagebox.askyesnocancel.assert_not_called()
		self.assertTrue((self.plugins_path / "unknown.dll").exists())


	def test_dll_waiting_to_be_checked_isnt_evicted_from_the_cache(self):

		self.load_plugins(False)

		# The known DLL is downloaded again with no room in the cache, which evicts everything else from it
		cache_path = Path(self.launcher.SC4MP_LAUNCHPATH) / "_Cache"
		(cache_path / hashlib.md5(KNOWN_DLL).hexdigest()).unlink()
		with mock.patch.dict(sc4mpclient.sc4mp_config["STORAGE"], {"cache_size": 0}):
			self.load_plugins(True)

		self.assertEqual((self.plugins_path / "unknown.dll").read_bytes(), UNKNOWN_DLL)


	def test_cancel_stops_joining(self):

		with self.assertRaises(sc4mpclient.ClientException):
			self.load_plugins(None)
		self.assertFalse((self.plugins_path / "unknown.dll").exists())


if __name__ == "__main__":
	unittest.main()
