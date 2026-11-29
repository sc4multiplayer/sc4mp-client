"""The `core` modules are shared with the server, and must be the same files in both repositories."""

import unittest
from pathlib import Path

import harness


class CoreTest(unittest.TestCase):


	def test_core_matches_the_servers(self):

		server_path = harness.find_server_path()
		if server_path is None:
			self.skipTest("No sc4mp-server repository to compare with. Put it next to this one, or set SC4MP_SERVER_PATH to its folder.")

		def read_files(repository_path):
			"""Returns the contents of the files in a repository's `core` folder, by name."""
			core_path = Path(repository_path) / "core"
			files = {}
			for path in core_path.rglob("*"):
				if path.is_file() and "__pycache__" not in path.parts:
					files[path.relative_to(core_path).as_posix()] = path.read_bytes()
			return files

		client_files = read_files(harness.REPOSITORY_PATH)
		server_files = read_files(server_path)

		self.assertEqual(sorted(client_files), sorted(server_files), "The repositories don't have the same files in core/.")

		different = []
		for name in sorted(client_files):
			if client_files[name] != server_files[name]:
				different.append(name)
		self.assertEqual(different, [], f"These files in core/ differ from the ones in {server_path}.")


if __name__ == "__main__":
	unittest.main()
