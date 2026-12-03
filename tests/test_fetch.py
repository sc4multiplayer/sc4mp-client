"""What the server list shows about a server: its info and statistics."""

import unittest

import harness
import launcher


class FetchTest(launcher.LauncherTestCase):

	server_config = {
		"INFO": {
			"server_id": "test-server-id",
			"server_name": "Test Server",
			"server_description": "A server for the tests.",
			"server_url": "example.com",
		},
	}


	def test_fetch_and_stats(self):

		# Another player's city, so there's something to count
		savegame = harness.make_savegame(self.server.savegame_path(0, 0), self.temporary_directory() / "city.sc4", city="Llamaville", mayor="Alice")
		self.assertEqual(self.server.push("alice", [savegame]), "ok")

		server = self.launcher.Server(harness.HOST, self.server.port)
		server.fetch()

		self.assertEqual(server.server_id, "test-server-id")
		self.assertEqual(server.server_name, "Test Server")
		self.assertEqual(server.server_description, "A server for the tests.")
		self.assertEqual(server.server_url, "example.com")
		self.assertEqual(server.server_version, self.server.version)
		self.assertIs(server.password_enabled, False)
		self.assertIn("Public", server.categories)

		server.fetch_stats()

		self.assertEqual(server.stat_mayors, 1)
		self.assertEqual(server.stat_mayors_online, 1)
		self.assertGreater(server.stat_claimed, 0)
		self.assertLess(server.stat_claimed, 1)
		self.assertIsInstance(server.stat_ping, int)

		# The download size is everything a player gets when joining
		with self.server.connect() as s:
			size = sum(entry[1] for entry in s.plugins_table())
		with self.server.connect() as s:
			size += sum(entry[1] for entry in s.regions_table())
		self.assertEqual(server.stat_download, size)

		# And it's kept for the next time the server list opens
		entry = self.launcher.sc4mp_servers_database["test-server-id"]
		self.assertEqual(entry["server_name"], "Test Server")
		self.assertEqual(entry["stat_mayors"], 1)


if __name__ == "__main__":
	unittest.main()
