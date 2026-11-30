"""Exporting and importing the player's identities (the user ID and token of each server they joined), eg. to move to another PC (#370)."""

import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import harness
import launcher

sc4mpclient = launcher.sc4mpclient


def server_entry(user_id, token="token", **values):
	"""Returns a servers database entry, like the launcher keeps for a server it joined."""

	entry = {"host": "example.com", "port": 7240, "server_name": "Example", "user_id": user_id, "token": token, "password": "secret", "allowed_files": {"abc": "mod.dll"}, "stat_ping": 20}
	entry.update(values)
	return entry


class IdentitiesTest(unittest.TestCase):
	"""With plain dictionaries for the servers database."""


	def setUp(self):

		self.directory = Path(tempfile.mkdtemp(prefix="sc4mp-test-"))
		self.addCleanup(shutil.rmtree, self.directory, ignore_errors=True)
		self.path = self.directory / "identities.json"


	def test_export_writes_only_identities(self):

		database = {
			"server-a": server_entry("alice-a"),
			"server-b": server_entry("alice-b", host="b.example.com", port=7241, server_name="B"),
			"server-c": {"host": "c.example.com", "port": 7240, "server_name": "Never joined"},	# no identity
		}

		self.assertEqual(sc4mpclient.export_identities(self.path, database), 2)

		data = json.loads(self.path.read_text())
		self.assertEqual(data["format"], "SC4MP identities")
		self.assertEqual(data["version"], 1)
		self.assertIn("log in as you", data["warning"])
		self.assertEqual(data["identities"], [
			{"server_id": "server-a", "host": "example.com", "port": 7240, "server_name": "Example", "user_id": "alice-a", "token": "token"},
			{"server_id": "server-b", "host": "b.example.com", "port": 7241, "server_name": "B", "user_id": "alice-b", "token": "token"},
		])

		# Not the saved password, allowed files or stats
		self.assertNotIn("secret", self.path.read_text())
		self.assertNotIn("mod.dll", self.path.read_text())


	def test_import_adds_new_identities_and_asks_before_replacing(self):

		sc4mpclient.export_identities(self.path, {
			"new": server_entry("file-new"),
			"same": server_entry("player-same", token="file-token"),
			"other": server_entry("file-other", token="file-token"),
			"refused": server_entry("file-refused"),
		})
		database = {
			"same": server_entry("player-same", token="player-token"),
			"other": server_entry("player-other", token="player-token"),
			"refused": server_entry("player-refused"),
			"unrelated": server_entry("player-unrelated"),
		}

		asked = []
		def replace(identity, entry):
			asked.append((identity["server_id"], entry["user_id"]))
			return identity["server_id"] == "other"

		identities = sc4mpclient.load_identities(self.path)
		self.assertEqual(sc4mpclient.import_identities(identities, replace, database), (1, 1, 2))

		# Asked only about the servers with another identity
		self.assertEqual(asked, [("other", "player-other"), ("refused", "player-refused")])

		# A new server is added with what the server list needs to show it
		self.assertEqual(database["new"], {"host": "example.com", "port": 7240, "server_name": "Example", "user_id": "file-new", "token": "token"})

		# The same identity keeps the token of the last login here
		self.assertEqual(database["same"]["token"], "player-token")

		# Replaced only if the player said so, keeping the rest of the entry
		self.assertEqual((database["other"]["user_id"], database["other"]["token"]), ("file-other", "file-token"))
		self.assertEqual(database["other"]["password"], "secret")
		self.assertEqual(database["refused"]["user_id"], "player-refused")
		self.assertEqual(database["unrelated"]["user_id"], "player-unrelated")


	def test_import_adds_identity_to_a_server_listed_without_one(self):

		database = {"listed": {"host": "listed.example.com", "port": 7250, "server_name": "Listed", "last_contact": "2026-01-01 00:00:00"}}
		sc4mpclient.export_identities(self.path, {"listed": server_entry("file-listed")})

		replace = mock.Mock()
		self.assertEqual(sc4mpclient.import_identities(sc4mpclient.load_identities(self.path), replace, database), (1, 0, 0))

		replace.assert_not_called()
		self.assertEqual(database["listed"]["user_id"], "file-listed")
		self.assertEqual(database["listed"]["host"], "listed.example.com")	# what the launcher knows now


	def test_files_that_cant_be_imported(self):

		cases = {
			"not JSON": "{",
			"another file": json.dumps({"servers": []}),
			"from a newer launcher": json.dumps({"format": "SC4MP identities", "version": 2, "identities": []}),
			"missing a user ID": json.dumps({"format": "SC4MP identities", "version": 1, "identities": [{"server_id": "a", "host": "example.com", "port": 7240}]}),
		}
		for name, text in cases.items():
			with self.subTest(name):
				self.path.write_text(text)
				with self.assertRaises(sc4mpclient.ClientException):
					sc4mpclient.load_identities(self.path)


class IdentitiesMenuTest(unittest.TestCase):
	"""The launcher's menu commands, with the dialogs and the window mocked (no Tk)."""


	def setUp(self):

		self.directory = Path(tempfile.mkdtemp(prefix="sc4mp-test-"))
		self.addCleanup(shutil.rmtree, self.directory, ignore_errors=True)
		self.path = self.directory / "identities.json"

		self.window = mock.Mock()
		for patcher in [mock.patch.object(sc4mpclient, "messagebox"), mock.patch.object(sc4mpclient, "filedialog"), mock.patch.object(sys, "stdout", io.StringIO())]:
			patcher.start()
			self.addCleanup(patcher.stop)


	def test_export_warns_before_and_after(self):

		sc4mpclient.messagebox.askokcancel.return_value = True
		sc4mpclient.filedialog.asksaveasfilename.return_value = str(self.path)

		with mock.patch.object(sc4mpclient, "sc4mp_servers_database", {"server-a": server_entry("alice-a")}, create=True):
			sc4mpclient.UI.export_identities(self.window)

		self.assertIn("log in as you", sc4mpclient.messagebox.askokcancel.call_args.kwargs["message"])
		self.assertIn("log in as you", sc4mpclient.messagebox.showinfo.call_args.kwargs["message"])
		self.assertEqual(len(sc4mpclient.load_identities(self.path)), 1)


	def test_export_cancelled_writes_nothing(self):

		sc4mpclient.messagebox.askokcancel.return_value = False

		with mock.patch.object(sc4mpclient, "sc4mp_servers_database", {"server-a": server_entry("alice-a")}, create=True):
			sc4mpclient.UI.export_identities(self.window)

		sc4mpclient.filedialog.asksaveasfilename.assert_not_called()
		self.assertFalse(self.path.exists())


	def test_import_warns_and_asks_before_replacing(self):

		sc4mpclient.export_identities(self.path, {"server-a": server_entry("file-a")})
		sc4mpclient.filedialog.askopenfilename.return_value = str(self.path)
		sc4mpclient.messagebox.askokcancel.return_value = True
		sc4mpclient.messagebox.askyesno.return_value = False
		database = {"server-a": server_entry("player-a")}

		with mock.patch.object(sc4mpclient, "sc4mp_servers_database", database, create=True):
			sc4mpclient.UI.import_identities(self.window)

		self.assertIn("log in as you", sc4mpclient.messagebox.askokcancel.call_args.kwargs["message"])
		question = sc4mpclient.messagebox.askyesno.call_args.kwargs
		self.assertIn("lose access to the cities", question["message"])
		self.assertEqual(question["default"], sc4mpclient.messagebox.NO)
		self.assertEqual(database["server-a"]["user_id"], "player-a")
		self.window.refresh.assert_not_called()


class MoveIdentityTest(launcher.LauncherTestCase):


	def test_imported_identity_logs_in_as_the_same_player(self):

		directory = Path(tempfile.mkdtemp(prefix="sc4mp-test-"))
		self.addCleanup(shutil.rmtree, directory, ignore_errors=True)
		path = directory / "identities.json"

		def join(database):
			with mock.patch.object(sc4mpclient, "sc4mp_servers_database", database, create=True):
				server = sc4mpclient.Server(harness.HOST, self.server.port)
				server.fetch()
				server.authenticate()
			return server

		# Join on the "old PC", and export
		old_database = {}
		old_user_id = join(old_database).user_id
		self.assertEqual(sc4mpclient.export_identities(path, old_database), 1)

		# Import on the "new PC", and join as the same player, without a token error
		new_database = {}
		self.assertEqual(sc4mpclient.import_identities(sc4mpclient.load_identities(path), mock.Mock(), new_database), (1, 0, 0))
		with mock.patch.dict(sc4mpclient.sc4mp_config["GENERAL"], {"ignore_token_errors": False}):
			self.assertEqual(join(new_database).user_id, old_user_id)


if __name__ == "__main__":
	unittest.main()
