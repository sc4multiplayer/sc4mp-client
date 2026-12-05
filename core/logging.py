from __future__ import annotations

import inspect
import sys
import threading as th
from datetime import datetime
from pathlib import Path


class Logger:
	"""
	Replaces `sys.stdout`, so everything printed goes to the console and to the log file at `log_path`, with the time, the thread, the
	class that printed it and its type (eg. "[WARNING] ") in front.
	"""


	def __init__(self, log_path):

		self.terminal = sys.stdout
		if self.terminal is not None:
			self.terminal.reconfigure(errors="replace")	# characters the console can't show (eg. emoji on a cp1252 console) are printed as "?"
		self.log = Path(log_path)
		self.log.unlink(missing_ok=True)
		self.lock = th.Lock()
		self.lines = {}


	def write(self, message):


		output = message

		if message != "\n":

			# Timestamp
			timestamp = datetime.now().strftime("[%H:%M:%S] ")

			# Label: the class of the first caller up the stack that has a `self`
			#  -> walked one frame at a time, since `inspect.stack()` reads the source file of every frame on the stack, which made each line
			#     cost a few hundred microseconds, and much more on busy servers, where threads wait on each other for it
			label = "[SC4MP/" + th.current_thread().getName() + "] "
			frame = inspect.currentframe().f_back
			while frame is not None:
				if "self" in frame.f_locals:
					label += "(" + frame.f_locals["self"].__class__.__name__ + ") "
					break
				frame = frame.f_back


			# Type and color
			msg_type = "[INFO] "
			color = '\033[90m '
			TYPES_COLORS = [
				("[INFO] ", '\033[90m '), #'\033[94m '
				("[PROMPT]", '\033[01m '),
				("[WARNING] ", '\033[93m '),
				("[ERROR] ", '\033[91m '),
				("[FATAL] ", '\033[91m ')
			]
			for index in range(len(TYPES_COLORS)):
				current_type = TYPES_COLORS[index][0]
				current_color = TYPES_COLORS[index][1]
				if message[:len(current_type)] == current_type:
					message = message[len(current_type):]
					msg_type = current_type
					color = current_color
					break
			if th.current_thread().getName() == "Main" and msg_type == "[INFO] ":
				color = '\033[00m '

			# Assemble
			output = color + timestamp + label + msg_type + message

		# Hold the text until its line ends, so lines from other threads don't run into it (`print()` writes the message and the "\n" separately)
		thread = th.current_thread()
		output = self.lines.pop(thread, "") + output
		if not output.endswith("\n"):
			self.lines[thread] = output
			return

		self.print(output)


	def flush(self):

		output = self.lines.pop(th.current_thread(), "")
		if len(output) > 0:
			self.print(output)

		if self.terminal is not None:
			self.terminal.flush()


	def print(self, output):

		with self.lock:
			if self.terminal is not None:
				try:
					self.terminal.write(output)
				except UnicodeEncodeError:
					# The console can't show some characters (eg. emoji in a chat message on a cp1252 console)
					encoding = getattr(self.terminal, "encoding", None) or "ascii"
					self.terminal.write(output.encode(encoding, errors="replace").decode(encoding))
			with open(self.log, "a", encoding="utf-8") as log:
				log.write(output)
				log.close()
