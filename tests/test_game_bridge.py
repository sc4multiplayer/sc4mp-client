"""The game bridge, which the SC4MP DLL connects to from inside the game, only talks to the DLL the launcher started (#344)."""

import json
import socket
import threading
import types
import unittest

import harness
import launcher


class GameBridgeTest(launcher.LauncherTestCase):
	"""Each test has its own bridge, with a stand-in for the game monitor."""


	def setUp(self):

		super().setUp()

		self.chat = []	# the chat messages the bridge had the game monitor send
		game_monitor = types.SimpleNamespace(server=types.SimpleNamespace(server_name="Llama Server"), get_claims=lambda: [], send_chat=self.chat.append)

		self.bridge = launcher.sc4mpclient.GameBridge(game_monitor)
		self.bridge.HELLO_TIMEOUT = 2
		self.bridge.start()
		self.addCleanup(self.bridge.stop)

		# A line from before the game connected, which the DLL is sent when it connects
		self.bridge.notify("Alice: hi")


	def connect(self, token=None):

		dll = launcher.FakeDLL(self.bridge.port, token)
		self.addCleanup(dll.close)
		return dll


	def connect_raw(self, *lines):
		"""Connects and sends `lines` as they are, returning the socket."""

		connection = socket.create_connection((harness.HOST, self.bridge.port), timeout=10)
		self.addCleanup(connection.close)
		for line in lines:
			connection.sendall(line.encode() + b"\n")
		return connection


	def assertDropped(self, connection):
		"""Asserts that the launcher closed the connection without sending anything."""

		try:
			data = connection.recv(65536)
		except (ConnectionResetError, ConnectionAbortedError):	# Windows aborts the connection when lines were sent after the launcher closed it
			data = b""
		self.assertEqual(data, b"")


	def assertConnects(self):
		"""Asserts that the DLL the launcher started can still connect."""

		dll = self.connect(self.bridge.token)
		self.assertIsNotNone(dll.wait_for("server", name="Llama Server"), dll.messages)
		self.assertTrue(self.bridge.connected())


	def test_dll_with_token_connects(self):

		dll = self.connect(self.bridge.token)

		self.assertIsNotNone(dll.wait_for("server", name="Llama Server"), dll.messages)
		self.assertIsNotNone(dll.wait_for("notify", text="Alice: hi", history=True), dll.messages)
		self.assertTrue(self.bridge.connected())

		dll.send(type="chat", message="hello everyone")
		self.assertTrue(harness.wait_for(lambda: self.chat), "The chat message from the game wasn't sent.")
		self.assertEqual(self.chat, ["hello everyone"])


	def test_older_dll_without_token_is_dropped(self):

		dll = self.connect()

		self.assertTrue(dll.closed.wait(10), "The launcher didn't drop the connection.")
		self.assertEqual(dll.messages, [])
		self.assertTrue(self.bridge.refused)
		self.assertConnects()


	def test_wrong_token_is_dropped(self):

		hello = json.dumps({"type": "hello", "version": "test", "token": "0" * len(self.bridge.token)})
		chat = json.dumps({"type": "chat", "message": "hello everyone"})

		self.assertDropped(self.connect_raw(hello, chat))
		self.assertFalse(self.bridge.connected())
		self.assertEqual(self.chat, [])
		self.assertConnects()


	def test_message_before_hello_is_dropped(self):

		chat = json.dumps({"type": "chat", "message": "hello everyone"})
		hello = json.dumps({"type": "hello", "version": "test", "token": self.bridge.token})

		self.assertDropped(self.connect_raw(chat, hello))
		self.assertDropped(self.connect_raw("not JSON", hello))
		self.assertFalse(self.bridge.connected())
		self.assertEqual(self.chat, [])
		self.assertConnects()


	def test_hello_that_makes_an_error_doesnt_stop_the_bridge(self):
		"""A first line that raises an error while it's checked is dropped like any other, so another program can't keep the DLL out for the rest of the game."""

		unencodable_token = json.dumps({"type": "hello", "version": "test", "token": "\ud800"})	# half of a surrogate pair, which JSON allows
		too_deep = "[" * 1000	# raises a RecursionError, not a ValueError

		self.assertDropped(self.connect_raw(unencodable_token))
		self.assertDropped(self.connect_raw(too_deep))
		self.assertConnects()


	def test_silent_connection_doesnt_keep_the_dll_out(self):

		silent = self.connect_raw()

		# The DLL waits behind it until it's dropped, after `HELLO_TIMEOUT`
		self.assertConnects()
		self.assertDropped(silent)


	def test_slow_hello_doesnt_keep_the_dll_out(self):
		"""The whole hello has to come within `HELLO_TIMEOUT`, so a connection that sends a byte every so often can't keep the DLL out for hours."""

		slow = self.connect_raw()
		stopped = threading.Event()
		self.addCleanup(stopped.set)

		def send_slowly():
			while not stopped.wait(0.5):
				try:
					slow.sendall(b" ")
				except OSError:
					return	# dropped

		threading.Thread(target=send_slowly, daemon=True).start()

		self.assertConnects()


if __name__ == "__main__":
	unittest.main()
