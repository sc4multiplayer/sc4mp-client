"""What the game monitor tells the player and the SC4MP DLL about their neighbours: the deals a neighbour made or cancelled with the
open city, and which savegame the open city's next push started from. These don't need a server or the game."""

import struct
import types
import unittest

import launcher

GameMonitor = launcher.sc4mpclient.GameMonitor

BUY_POWER = 0x4773ffe0
SELL_POWER = 0x4773ffe1
SELL_GARBAGE = 0x4773ffe5


def deal(deal_type, other_tile, city_tile, flags=2):
	"""A deal as SC4 saves it in a region view, from the side of the city at `city_tile`."""

	return struct.pack("<HIiiiiqiiiiiiIII", 5, deal_type, other_tile[0], other_tile[1], 1000, 1000, 151, flags, city_tile[0], city_tile[1], 1000, 0, 1000, 2451590, 2451589, 2451954) + struct.pack("<HI", 2, 0) + struct.pack("<I", 2451590)


def game_monitor(**attributes):
	"""Only the game monitor's own state and methods these tests use, so no game monitor has to run."""

	monitor = types.SimpleNamespace(DEAL_TYPES=GameMonitor.DEAL_TYPES, DEAL_OPPOSITES=GameMonitor.DEAL_OPPOSITES, DEAL_ENDED_FLAGS=GameMonitor.DEAL_ENDED_FLAGS, **attributes)
	for name in ("get_deals_with", "get_deal_amounts", "get_deal_terms", "remember_own_cities", "confirm_synced", "start_saving"):
		setattr(monitor, name, types.MethodType(getattr(GameMonitor, name), monitor))
	return monitor


class DealsWithTest(unittest.TestCase):
	"""A deal has the tile at each end of its connection, which may be any tile of a large city, not just its top left one."""


	def test_large_cities(self):

		# Bravo (4 tiles wide, at 20, 16) buys power from Alpha (4 tiles wide, at 20, 20), across Alpha's tile 22, 20
		bravo = {"neighborDeals": [[], [deal(BUY_POWER, (22, 20), (20, 16))]]}

		monitor = game_monitor()
		self.assertEqual(monitor.get_deals_with(bravo, (20, 20), (20, 16), 4, 4), {SELL_POWER})	# from Alpha's side
		self.assertEqual(monitor.get_deals_with(bravo, (20, 16), (20, 20), 4, 4), {BUY_POWER})	# from Bravo's side


	def test_small_cities(self):

		bravo = {"neighborDeals": [[deal(SELL_GARBAGE, (3, 2), (3, 3))], []]}

		monitor = game_monitor()
		self.assertEqual(monitor.get_deals_with(bravo, (3, 3), (3, 2), 1, 1), {SELL_GARBAGE})
		self.assertEqual(monitor.get_deals_with(bravo, (3, 3), (4, 2), 1, 1), set())	# another city


	def test_deals_with_other_cities_dont_count(self):

		# Bravo's deal with Charlie, which is next to Alpha
		bravo = {"neighborDeals": [[deal(BUY_POWER, (24, 17), (23, 17))], []]}

		self.assertEqual(game_monitor().get_deals_with(bravo, (20, 20), (20, 16), 4, 4), set())


	def test_amounts(self):

		# The amount each deal is for (eg. 1,000 MWh of power), from either city's side
		bravo = {"neighborDeals": [[], [deal(BUY_POWER, (22, 20), (20, 16))]]}

		monitor = game_monitor()
		self.assertEqual(monitor.get_deal_amounts(bravo, (20, 20), (20, 16), 4, 4), {SELL_POWER: 1000})
		self.assertEqual(GameMonitor.DEAL_AMOUNT_TEXTS[SELL_POWER].format(1000), "buy 1,000 MWh of power from us")

		# And its monthly price in simoleons
		self.assertEqual(monitor.get_deal_terms(bravo, (20, 20), (20, 16), 4, 4), {SELL_POWER: (1000, 151)})


	def test_ended_deals_dont_count(self):

		bravo = {"neighborDeals": [[], [deal(BUY_POWER, (22, 20), (20, 16), flags=GameMonitor.DEAL_ENDED_FLAGS)]]}

		self.assertEqual(game_monitor().get_deals_with(bravo, (20, 20), (20, 16), 4, 4), set())


class OwnDealsTest(unittest.TestCase):


	def test_push_forgets_deals_added_live(self):
		"""A deal added live (the neighbour made it) that the player then cancelled and saved isn't one the neighbour can call off
		later, so it isn't remembered apart once the city is pushed."""

		monitor = game_monitor(live_deals={("C:\\Regions\\Plains\\City - City A.sc4", (20, 16)): {SELL_POWER}}, own_city_views={})
		monitor.remember_own_cities([])

		self.assertEqual(monitor.live_deals, {})


class SyncedCopyTest(unittest.TestCase):
	"""When a neighbour saves, the server changes the open city's savegame too. Once the SC4MP DLL says the game has those changes,
	the city's next push starts from the server's copy, but not a push of a save the game started before that."""


	def setUp(self):

		self.key = ("plains", (20, 20))
		self.monitor = game_monitor(open_city_key=self.key, loaded_hashcodes={self.key: "loaded"}, synced_hashcodes={self.key: "synced"}, save_base_hashcodes=None)


	def test_confirmed_copy_is_the_base(self):

		self.monitor.confirm_synced("synced")

		self.assertEqual(self.monitor.loaded_hashcodes[self.key], "synced")
		self.assertNotIn(self.key, self.monitor.synced_hashcodes)


	def test_other_copy_isnt_confirmed(self):

		self.monitor.confirm_synced("older")	# eg. a copy the launcher asked about before a newer one came

		self.assertEqual(self.monitor.loaded_hashcodes[self.key], "loaded")


	def test_save_started_before_the_confirmation(self):

		self.monitor.start_saving()
		self.monitor.confirm_synced("synced")

		# The push of that save starts from what the game had when it started saving
		self.assertEqual(self.monitor.save_base_hashcodes[self.key], "loaded")
		# The next one from the server's copy
		self.assertEqual(self.monitor.loaded_hashcodes[self.key], "synced")


if __name__ == "__main__":
	unittest.main()
