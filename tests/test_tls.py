"""Connections are encrypted with TLS when the server offers it, its certificate is remembered when joining (trust on first use), and servers from before TLS still work without it."""

import hashlib
import ssl
import unittest

import harness
import launcher


class TLSTest(launcher.LauncherTestCase):


	def setUp(self):

		super().setUp()

		self.certificate_path = self.server.path / "_Database" / "tls_certificate.pem"
		if not self.certificate_path.exists():
			self.skipTest("The server is from before TLS.")


	def fingerprint(self):
		"""The fingerprint of the certificate the server made for itself."""

		return hashlib.sha256(ssl.PEM_cert_to_DER_cert(self.certificate_path.read_text())).hexdigest()


	def test_join_remembers_certificate(self):

		server = self.join()

		self.assertIs(server.tls, True)
		self.assertEqual(server.tls_fingerprint, self.fingerprint())

		entry = self.launcher.sc4mp_servers_database[server.server_id]
		self.assertEqual(entry["tls_fingerprint"], self.fingerprint())
		self.assertIs(entry["tls"], True)


	def test_changed_certificate(self):

		server = self.launcher.Server(harness.HOST, self.server.port)
		server.fetch()

		# Remembered from joining before, but not the one the server has now
		entry = self.launcher.sc4mp_servers_database[server.server_id]
		entry["tls_fingerprint"] = "0" * 64
		self.addCleanup(entry.pop, "tls_fingerprint")

		# Without the launcher's windows to ask the player, joining stops
		loader = self.launcher.ServerLoader(None, server)
		with self.assertRaises(self.launcher.ClientException):
			loader.fetch_server()
		self.assertEqual(entry["tls_fingerprint"], "0" * 64)

		# And a certificate that changes after the first connection is refused too
		server.tls_fingerprint = "0" * 64
		with self.assertRaises(self.launcher.ClientException):
			server.socket()


class PlainServerTest(launcher.LauncherTestCase):
	"""A server that doesn't offer TLS, like the ones from before it."""

	new_server_for_each_test = True


	def setUp(self):

		# A certificate the server can't load, so it doesn't offer TLS
		self.server = harness.ServerProcess(self.server_config, self.server_files)
		self.addCleanup(self.server.cleanup)
		(self.server.path / "_Database").mkdir()
		(self.server.path / "_Database" / "tls_certificate.pem").write_text("not a certificate")
		(self.server.path / "_Database" / "tls_key.pem").write_text("not a key")
		self.server.start()


	def test_join_without_tls(self):

		server = self.launcher.Server(harness.HOST, self.server.port)
		loader = self.launcher.ServerLoader(None, server)
		loader.fetch_server()
		loader.authenticate()
		loader.load("plugins")

		self.assertIs(server.tls, False)
		self.assertIsNone(server.tls_fingerprint)
		self.assertIs(self.launcher.sc4mp_servers_database[server.server_id]["tls"], False)

		# Once a server used TLS, it isn't trusted without it
		entry = self.launcher.sc4mp_servers_database[server.server_id]
		entry["tls_fingerprint"] = "0" * 64
		self.addCleanup(entry.pop, "tls_fingerprint")
		loader = self.launcher.ServerLoader(None, self.launcher.Server(harness.HOST, self.server.port))
		with self.assertRaises(self.launcher.ClientException):
			loader.fetch_server()


if __name__ == "__main__":
	unittest.main()
