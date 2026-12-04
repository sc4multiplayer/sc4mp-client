"""What the server list shows about a server: its info and statistics."""

import threading
import time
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


	def test_one_pinger_for_all_servers(self):

		server_list = self.launcher.ServerList(None)
		self.addCleanup(self.stop_server_list, server_list)

		# Three servers in the list, as the server list adds them after fetching (they're the same server here, under different IDs)
		servers = []
		for index in range(3):
			server = self.launcher.Server(harness.HOST, self.server.port)
			server.fetch()
			server.categories.append("Online")
			server.server_id = f"pinger-test-{index}"
			server.stat_ping = None
			self.launcher.sc4mp_servers_database[server.server_id] = {}
			self.addCleanup(self.launcher.sc4mp_servers_database.pop, server.server_id)
			server_list.servers[server.server_id] = server
			servers.append(server)

		threads = threading.active_count()
		server_list.pause = True	# like while the game is running
		self.launcher.ServerPinger(server_list).start()

		# One thread pings them all, but not while paused
		self.assertEqual(threading.active_count(), threads + 1)
		time.sleep(3)
		self.assertEqual([server.stat_ping for server in servers], [None, None, None])

		server_list.pause = False
		self.assertTrue(harness.wait_for(lambda: all(server.stat_ping is not None for server in servers), timeout=15))
		self.assertEqual(threading.active_count(), threads + 1)

		# And the pings are kept for the next time the server list opens
		for server in servers:
			self.assertIsInstance(server.stat_ping, int)
			self.assertEqual(self.launcher.sc4mp_servers_database[server.server_id]["stat_ping"], server.stat_ping)


	@staticmethod
	def stop_server_list(server_list):

		server_list.end = True

		# The pinger stops within about a second
		harness.wait_for(lambda: not [thread for thread in threading.enumerate() if isinstance(thread, launcher.sc4mpclient.ServerPinger)], timeout=10)


if __name__ == "__main__":
	unittest.main()
