"""Who the player is on a server: their user ID and token, and the server's password."""

import hashlib
import unittest

import harness
import launcher


class UserIdTest(launcher.LauncherTestCase):


	def test_joining_again_keeps_the_same_user_id(self):
		"""Guards against the launcher logging in as a new player each time, which would cost the player their claim to their cities."""

		first = self.log_in()
		self.restart()
		second = self.log_in()

		self.assertEqual(second.user_id, first.user_id)

		# The server only knows the player by the user ID and the token it gave them last
		#  -> the second login proved who the player is with the token from the first, or it would have failed with "Invalid token."
		#  -> the token the launcher kept now has to be the one the server gave at the second login, so the next login works too
		token = self.launcher.sc4mp_servers_database[second.server_id]["token"]
		token_hash = hashlib.sha256((harness.hash_user_id(second.user_id) + token).encode()).hexdigest()
		with self.server.connect() as s:
			self.assertEqual(s.user_id(token_hash), harness.hash_user_id(second.user_id))


class ServerPasswordTest(launcher.LauncherTestCase):

	server_config = {
		"SECURITY": {
			"password_enabled": True,
			"password": "llama",
		},
	}

	# Each server has its own server ID, so each test starts without a password saved for it
	new_server_for_each_test = True


	def save_server_passwords(self, enabled):
		"""Turns the launcher's "Save server passwords" setting on or off for one test."""

		settings = self.launcher.sc4mp_config["GENERAL"]
		self.addCleanup(settings.__setitem__, "save_server_passwords", settings["save_server_passwords"])
		settings["save_server_passwords"] = enabled


	def test_saved_password_is_used_on_the_next_join(self):
		"""Guards against players being asked for a server's password every time they join, with "Save server passwords" on."""

		self.save_server_passwords(True)

		self.log_in("llama")
		self.restart()
		server = self.log_in()

		self.assertTrue(server.user_id)


	def test_password_is_not_saved_when_saving_passwords_is_off(self):
		"""Guards against a server's password being written to disk after the player turned "Save server passwords" off."""

		self.save_server_passwords(False)

		server = self.log_in("llama")
		self.restart()

		self.assertNotIn("password", self.launcher.sc4mp_servers_database[server.server_id])
		with self.assertRaisesRegex(self.launcher.ClientException, "Incorrect password"):
			self.log_in()


if __name__ == "__main__":
	unittest.main()
