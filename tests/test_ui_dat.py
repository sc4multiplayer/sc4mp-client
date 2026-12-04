"""The UI .dat files in `resources` are the ones `tools/make-ui-dat.py` makes from the sources in `ui`."""

import hashlib
import importlib.util
import struct
import unittest

import harness

RESOURCES_PATH = harness.REPOSITORY_PATH / "resources"


def load_tool():
	"""Returns `tools/make-ui-dat.py` as a module (it can't be imported by name, since the name has dashes)."""

	path = harness.REPOSITORY_PATH / "tools" / "make-ui-dat.py"
	spec = importlib.util.spec_from_file_location("make_ui_dat", path)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


def read_entries(data):
	"""Returns the entries of a DBPF file with index version 7.0 and nothing compressed, as {"type-group-instance": md5 of the data}."""

	count, index_offset = struct.unpack_from("<2I", data, 36)
	entries = {}
	for number in range(count):
		type_id, group, instance, offset, size = struct.unpack_from("<5I", data, index_offset + 20 * number)
		entries[f"{type_id:08x}-{group:08x}-{instance:08x}"] = hashlib.md5(data[offset:offset + size]).hexdigest()
	return entries


class UIDatTest(unittest.TestCase):


	def test_dats_match_their_sources(self):

		dats = load_tool().make_dats(harness.REPOSITORY_PATH)

		for name, data in dats.items():
			with self.subTest(name):
				committed = (RESOURCES_PATH / name).read_bytes()
				message = f"resources/{name} doesn't match its sources in ui. Run `python tools/make-ui-dat.py` and commit the .dat files."
				self.assertEqual(sorted(read_entries(committed)), sorted(read_entries(data)), message)	# the same keys
				self.assertEqual(read_entries(committed), read_entries(data), message)	# and the same contents
				self.assertTrue(committed == data, message)	# and in the same order, so the files are the same


	def test_every_intro_is_built(self):

		# The launcher copies the intro for the player's screen size, so one without sources would never be updated
		dats = load_tool().make_dats(harness.REPOSITORY_PATH)

		for path in RESOURCES_PATH.glob("sc4mp-intro-*.dat"):
			self.assertIn(path.name, dats)


if __name__ == "__main__":
	unittest.main()
