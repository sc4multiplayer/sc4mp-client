"""The launcher's automatic updates on Windows: downloading the installer of the latest release. Tested on the launcher's code directly, without its windows, against a web server on this computer instead of GitHub. Nothing is installed."""

import http.server
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

import harness
import launcher

DOWNLOAD_TIMEOUT = 10	# seconds a download gets before the test counts it as hung


class DownloadCutShortHandler(http.server.BaseHTTPRequestHandler):
	"""Sends half of a file and closes the connection, though it says the file is twice as big, like a download that's cut short."""

	DATA = b"installer" * 1000


	def do_GET(self):

		self.send_response(200)
		self.send_header("Content-Length", str(2 * len(self.DATA)))
		self.end_headers()
		self.wfile.write(self.DATA)


	def log_message(self, format, *args):

		pass	# keeps the tests' output clean


class UpdateDownloadTest(unittest.TestCase):


	def setUp(self):

		self.web_server = http.server.ThreadingHTTPServer((harness.HOST, 0), DownloadCutShortHandler)
		threading.Thread(target=self.web_server.serve_forever, daemon=True).start()
		self.addCleanup(self.web_server.server_close)
		self.addCleanup(self.web_server.shutdown)

		self.directory = Path(tempfile.mkdtemp(prefix="sc4mp-test-"))
		self.addCleanup(shutil.rmtree, self.directory, ignore_errors=True)


	def test_download_cut_short_fails(self):
		"""Guards against the updater hanging forever when the connection closes before the whole installer has arrived."""

		url = f"http://{harness.HOST}:{self.web_server.server_port}/installer.exe"
		errors = []

		def download():
			try:
				launcher.sc4mpclient.download_update(url, str(self.directory / "installer.exe"), None, lambda: None)
			except Exception as e:
				errors.append(e)

		# In a thread, so a download that hangs fails the test instead of stopping the tests
		thread = threading.Thread(target=download, daemon=True)
		thread.start()
		thread.join(DOWNLOAD_TIMEOUT)

		self.assertFalse(thread.is_alive(), "The download hung.")
		self.assertEqual([type(e) for e in errors], [launcher.sc4mpclient.ClientException])


if __name__ == "__main__":
	unittest.main()
