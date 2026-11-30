"""Starting the launcher: opening an sc4mp:// link while it's already running, and clearing the server list's temporary files (#349)."""

import io
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

import launcher

sc4mpclient = launcher.sc4mpclient

URL = "sc4mp://localhost:7240"

# The globals `main()` sets, put back after each test so the other tests don't see them
MAIN_GLOBALS = ["sc4mp_ui", "sc4mp_force_update", "sc4mp_skip_update", "sc4mp_exit_after", "sc4mp_host", "sc4mp_port", "sc4mp_password"]


class URLLaunchTest(unittest.TestCase):
	"""An sc4mp:// link opened while another launcher is running (and the game isn't), without starting or closing anything for real."""


	def run_main(self, answer):
		"""Runs the launcher's `main()` for the link, with another launcher running, answering `answer` when asked to close it. Returns the mocks of the question, of closing the other launcher and of `prep()`."""

		with ExitStack() as stack:

			for name in MAIN_GLOBALS:
				stack.enter_context(mock.patch.object(sc4mpclient, name, getattr(sc4mpclient, name, None), create=True))
			stack.enter_context(mock.patch.object(sys, "argv", ["sc4mpclient.exe", URL]))
			output = stack.enter_context(mock.patch.object(sys, "stdout", io.StringIO()))	# what the launcher prints

			stack.enter_context(mock.patch.object(sc4mpclient, "process_count", return_value=2))
			stack.enter_context(mock.patch.object(sc4mpclient, "process_exists", return_value=False))
			stack.enter_context(mock.patch.object(sc4mpclient, "get_image_pids", return_value=[os.getpid(), 1234]))
			stack.enter_context(mock.patch.object(sc4mpclient.tk, "Tk"))
			stack.enter_context(mock.patch.object(sc4mpclient, "Logger", return_value=output))
			stack.enter_context(mock.patch.object(sc4mpclient, "set_thread_name"))
			stack.enter_context(mock.patch.object(sc4mpclient, "cleanup"))
			ask = stack.enter_context(mock.patch.object(sc4mpclient.messagebox, "askyesno", return_value=answer))
			call = stack.enter_context(mock.patch.object(sc4mpclient.subprocess, "call", return_value=0))
			prep = stack.enter_context(mock.patch.object(sc4mpclient, "prep", side_effect=KeyboardInterrupt))	# stops `main()` right after it would start

			sc4mpclient.main()

		return ask, call, prep


	def test_running_launcher_is_kept_if_the_player_says_no(self):

		ask, call, prep = self.run_main(False)

		ask.assert_called_once()
		self.assertIn(URL, ask.call_args.kwargs["message"])
		call.assert_not_called()
		prep.assert_not_called()


	def test_running_launcher_is_closed_if_the_player_says_yes(self):

		ask, call, prep = self.run_main(True)

		ask.assert_called_once()
		call.assert_called_once_with("TASKKILL /F /PID 1234", shell=True)	# only the other launcher
		prep.assert_called_once()


class ClearServerListTempTest(unittest.TestCase):


	def test_server_list_temp_is_cleared(self):

		launch_path = Path(tempfile.mkdtemp(prefix="sc4mp-test-"))
		self.addCleanup(shutil.rmtree, launch_path, ignore_errors=True)

		temp_path = launch_path / "_Temp"
		server_list_path = temp_path / "ServerList"
		region_path = server_list_path / "server-id" / "Regions" / "Hills"
		region_path.mkdir(parents=True)
		(region_path / "config.bmp").write_bytes(b"config")
		(temp_path / "_README.txt").write_text("readme")

		with mock.patch.object(sc4mpclient, "SC4MP_LAUNCHPATH", str(launch_path)):
			sc4mpclient.clear_server_list_temp()

		# The folder is emptied, but kept, and nothing else in `_Temp` is deleted
		self.assertTrue(server_list_path.is_dir())
		self.assertEqual(list(server_list_path.iterdir()), [])
		self.assertTrue((temp_path / "_README.txt").exists())


if __name__ == "__main__":
	unittest.main()
