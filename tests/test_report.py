"""Reporting a chat message or a city to the server's host, on servers that take reports: the launcher sends a "/report" chat message, which the server saves for its host instead of showing it in chat."""

import json
import types
import unittest
from unittest import mock

import harness
import launcher
from core.networking import RefusedException

sc4mpclient = launcher.sc4mpclient


def read_reports(server, user_id):
	"""Returns the reasons of the reports a player sent, as the server saved them for its host."""

	path = server.path / "_Database" / "reports.jsonl"
	if not path.exists():
		return []
	with open(path, encoding="utf-8") as file:
		reports = [json.loads(line) for line in file]
	return [report["reason"] for report in reports if report["user_id"] == harness.hash_user_id(user_id)]


def bind(instance, cls, *names):
	"""Gives a stand-in for one of the launcher's windows the window's own methods, so they can be tested without opening it (the tests open no windows)."""

	for name in names:
		setattr(instance, name, types.MethodType(getattr(cls, name), instance))
	return instance


class ReportTest(launcher.LauncherTestCase):
	"""The tests share one game session (a joined server, the game monitor and the SC4MP DLL). The server takes 3 reports an hour from each player, so most tests report with a user ID of their own."""


	@classmethod
	def setUpClass(cls):

		super().setUpClass()

		cls.joined_server = cls.join()
		if not cls.joined_server.reports_enabled:
			raise unittest.SkipTest("The server doesn't take reports (sc4multiplayer/sc4mp-server#301).")

		cls.game_monitor, cls.game = cls.start_game_monitor(cls.joined_server)

		cls.dll = launcher.FakeDLL(cls.game.bridge_port)
		cls.addClassCleanup(cls.dll.close)


	def fetch_server(self, user_id=None):
		"""Returns the server as the server list has it, before joining."""

		server = sc4mpclient.Server(harness.HOST, self.server.port)
		server.fetch()
		server.user_id = user_id
		return server


	def test_reports_enabled(self):

		self.assertIs(self.joined_server.reports_enabled, True)
		self.assertTrue(self.game_monitor.can_report())


	def test_report_before_joining(self):

		# From the server's details, where the player may not have a user ID yet
		server = self.fetch_server()
		server.report_to_host('city "Llamaville" of Alice in Region at tile 0_0', "Not my city")

		self.assertIn('city "Llamaville" of Alice in Region at tile 0_0 — Not my city', read_reports(self.server, server.user_id))


	def test_too_many_reports(self):

		server = self.fetch_server("report-limit")
		for count in range(3):
			server.report_to_host(f"message number {count}", "")

		with self.assertRaises(RefusedException) as refusal:
			server.report_to_host("one too many", "")
		self.assertEqual(str(refusal.exception), "You've sent too many reports. Try again later.")


	def test_report_message(self):

		# The Chat tab keeps what to report for each message, with a tag of its own
		ui = types.SimpleNamespace(
			chat_frame=types.SimpleNamespace(text=mock.MagicMock()),
			notebook=mock.MagicMock(),
			chat_last_user_id=None,
			chat_last_city=None,
			chat_last_time=None,
			chat_unread=0,
			chat_reports={},
			CHAT_GROUP_SECONDS=sc4mpclient.GameMonitorUI.CHAT_GROUP_SECONDS,
			get_chat_report=sc4mpclient.GameMonitorUI.get_chat_report,
			parent=self.game_monitor,
		)
		bind(ui, sc4mpclient.GameMonitorUI, "chat_insert_message", "chat_insert_line", "chat_right_click")
		ui.chat_insert_message("Bob", "something rude", 1700000000.0, "0123456789abcdef")

		self.assertEqual(ui.chat_reports, {"message0": 'message from Bob (01234567) at 2023-11-14 22:13:20 UTC: "something rude"'})
		ui.chat_frame.text.insert.assert_called_with("end", "something rude", ("message", "message0"))

		# Long messages are cut short, so the report fits in a chat message
		self.assertEqual(sc4mpclient.GameMonitorUI.get_chat_report("Bob", "a" * 300, 1700000000.0), f'message from Bob at 2023-11-14 22:13:20 UTC: "{"a" * 200}..."')

		# Right-clicking the message offers to report it
		ui.chat_frame.text.tag_names.return_value = ("message", "message0")
		event = types.SimpleNamespace(x=1, y=1, x_root=0, y_root=0)
		with mock.patch.object(sc4mpclient.tk, "Menu") as menu, mock.patch.object(sc4mpclient, "ReportUI") as report_ui:
			ui.chat_right_click(event)
			add_command = menu.return_value.add_command.call_args.kwargs
			add_command["command"]()

		self.assertEqual(add_command["label"], "Report message...")
		report_ui.assert_called_once_with(self.joined_server, ui.chat_reports["message0"])

		# But not on servers that don't take reports
		with mock.patch.object(self.joined_server, "reports_enabled", False), mock.patch.object(sc4mpclient.tk, "Menu") as menu:
			ui.chat_right_click(event)
		menu.assert_not_called()


	def test_report_city(self):

		savegame = harness.make_savegame(self.server.savegame_path(8, 8), self.temporary_directory() / "city.sc4", x=8, y=8, city="Vicunaville", mayor="Carol")
		self.assertEqual(self.server.push("report-carol", [savegame]), "ok")
		server = self.fetch_server()
		server.fetch_stats()	# downloads the regions the server's details show

		# The Cities tab of the server's details keeps what to report for each city
		details = bind(types.SimpleNamespace(server=server, notebook=mock.MagicMock(), time=None, destroyed=False), sc4mpclient.ServerDetailsUI, "create_cities_frame", "load_json", "expand_cities_treeview", "cities_right_click")
		with mock.patch.object(sc4mpclient, "StatisticsTreeUI"):
			details.create_cities_frame()

		city_id = f"{harness.DEFAULT_REGION.replace(' ', '_')}_8_8"
		self.assertEqual(details.city_reports[city_id], f'city "Vicunaville" of Carol in {harness.DEFAULT_REGION} at tile 8_8')
		details.cities_frame.tree.bind.assert_any_call("<Button-3>", details.cities_right_click)

		# Right-clicking the city offers to report it
		details.cities_frame.tree.identify.return_value = city_id
		with mock.patch.object(sc4mpclient.tk, "Menu") as menu, mock.patch.object(sc4mpclient, "ReportUI") as report_ui:
			details.cities_right_click(types.SimpleNamespace(x=1, y=1, x_root=0, y_root=0))
			add_command = menu.return_value.add_command.call_args.kwargs
			add_command["command"]()

		self.assertEqual(add_command["label"], "Report city...")
		report_ui.assert_called_once_with(server, details.city_reports[city_id])

		# But not on servers that don't take reports
		server.reports_enabled = False
		with mock.patch.object(sc4mpclient, "StatisticsTreeUI"):
			details.create_cities_frame()
		details.cities_frame.tree.bind.assert_not_called()


	def test_report_dialog(self):

		def open_dialog(server):
			"""Returns a stand-in for the dialog, with the reason "Offensive name" typed in."""

			dialog = types.SimpleNamespace(
				server=server,
				subject='city "Alpacaville" of Bob in Region at tile 4_4',
				reason_entry=types.SimpleNamespace(get=lambda: " Offensive name "),
				send_cancel=types.SimpleNamespace(send_button={"state": sc4mpclient.tk.NORMAL}),
				after=lambda delay, function: function(),
				destroy=mock.Mock(),
			)
			return bind(dialog, sc4mpclient.ReportUI, "send", "sent")

		# Sent: the player is told, and the dialog closes
		dialog = open_dialog(self.fetch_server("report-dialog"))
		with mock.patch.object(sc4mpclient.messagebox, "showinfo") as showinfo:
			dialog.send()
			self.assertTrue(harness.wait_for(lambda: showinfo.called), "The dialog didn't show the server's answer.")

		self.assertEqual(showinfo.call_args.kwargs["message"], "Your report was sent to the server's host.")
		dialog.destroy.assert_called_once_with()
		self.assertEqual(read_reports(self.server, "report-dialog"), ['city "Alpacaville" of Bob in Region at tile 4_4 — Offensive name'])

		# The server's other answers are shown as they are, and the dialog stays open to try again
		server = self.fetch_server("report-dialog-limit")
		for count in range(3):
			server.report_to_host(f"message number {count}", "")
		dialog = open_dialog(server)
		with mock.patch.object(sc4mpclient.messagebox, "showerror") as showerror:
			dialog.send()
			self.assertTrue(harness.wait_for(lambda: showerror.called), "The dialog didn't show the server's answer.")

		self.assertEqual(showerror.call_args.kwargs["message"], "Your report wasn't sent.\n\nYou've sent too many reports. Try again later.")
		dialog.destroy.assert_not_called()
		self.assertEqual(dialog.send_cancel.send_button["state"], sc4mpclient.tk.NORMAL)


	def test_cheat_code(self):

		# `sc4mp report <reason>` in game (or "/report <reason>" in the chat, which the DLL sends as the command "report <reason>") needs a reason in the region view
		self.dll.send(type="command", command="report")
		self.assertIsNotNone(self.dll.wait_for("alert", text="Say what you're reporting, eg. \"sc4mp report Bob keeps spamming\"."), self.dll.messages)
		self.dll.send(type="command", command="report Bob keeps spamming")
		self.assertIsNotNone(self.dll.wait_for("alert", text="Your report was sent to the server's host."), self.dll.messages)
		self.assertIn("Bob keeps spamming", read_reports(self.server, self.joined_server.user_id))

		# And reports the open city in a city
		with self.dll.lock:
			self.dll.messages.clear()	# so the alert below is the new one
		self.dll.send(type="city_loaded", name="Guanacoville")
		self.dll.send(type="command", command="report Offensive name")
		self.assertIsNotNone(self.dll.wait_for("alert", text="Your report was sent to the server's host."), self.dll.messages)
		self.assertIn('city "Guanacoville" — Offensive name', read_reports(self.server, self.joined_server.user_id))

		# And `sc4mp help` lists it
		self.dll.send(type="command", command="help")
		help_alert = self.dll.wait_for("alert", text_start="Press Enter in game to chat.")
		self.assertIsNotNone(help_alert, self.dll.messages)
		self.assertIn("sc4mp report <reason>", help_alert["text"])


class ReportsDisabledTest(launcher.LauncherTestCase):
	"""Reports go through the chat, so a server with chat turned off (like a released server, which doesn't say it takes reports) isn't offered them."""

	server_config = {
		"CHAT": {
			"chat_enabled": False,
		},
	}


	def test_reports_disabled(self):

		server = self.join()
		game_monitor, game = self.start_game_monitor(server)

		self.assertIs(server.reports_enabled, False)
		self.assertFalse(game_monitor.can_report())


if __name__ == "__main__":
	unittest.main()
