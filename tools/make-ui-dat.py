"""Packs the SC4MP UI in `ui` into the .dat files in `resources`, which the launcher copies to the game's Plugins folder.

- `sc4mp-ui.dat`: the UI scripts of the region view and the options dialogs, which replace the game's, and their images in `ui/images`.
- `sc4mp-local.dat`: the strings in `ui/text.json` (by group and instance), which replace the game's (eg. "Quit" becomes "Disconnect").
- `sc4mp-intro-<width>-<height>.dat`: the intro screen (`ui/intro.ui`) with the image for each screen size (`ui/images/intro-<width>-<height>.png`).

The game reads UI scripts, images and strings from any DBPF file in Plugins, and they replace the game's own with the same keys. The files are stored
uncompressed, which SimCity 4 reads fine. The .dat files are committed, so the launcher doesn't need this script. Run it after changing anything in `ui`,
and commit the .dat files with the change (the UI workflow checks they match).

Usage: python tools/make-ui-dat.py [output folder]
"""

import json
import struct
import sys
from pathlib import Path

UI_TYPE = 0x00000000
UI_GROUP = 0x96A006B0

IMAGE_TYPE = 0x856DDBAC
IMAGE_GROUP = 0x46A006B0

TEXT_TYPE = 0x2026960B

# File name in `ui` -> instance, for `sc4mp-ui.dat`. The instances are the game's, so these replace its UI
UI_FILES = {
	"region-view.ui": 0xAA920991,
	"region-city-panel.ui": 0xCA539340,
	"region-empty-tile-panel.ui": 0x0A8CD184,
	"play-options.ui": 0x0A7DF315,
	"graphics-options.ui": 0x8A7E052F,
}

# File name in `ui/images` -> instance, for `sc4mp-ui.dat`. The region view's buttons are the game's instances, and the SC4MP button and the
# splash screen are new
IMAGE_FILES = {
	"delete-city-button.png": 0x14416312,
	"grid-button.png": 0x14416314,
	"panel-delete-city-button.png": 0x14416324,
	"splash.png": 0xEA7F0EAE,
	"sc4mp-button.png": 0x14416302,
}

# The intro screen, for each screen size the launcher has an intro for (see `ServerLoader.prep_plugins` in sc4mpclient.py)
INTRO_UI_FILE = "intro.ui"
INTRO_UI_INSTANCE = 0x8AA9AA14
INTRO_IMAGE_INSTANCE = 0x23DD77B5
INTRO_SIZES = ["800-600", "1024-768", "1280-800", "1280-1024", "1440-900", "1600-1200", "1680-1050", "1920-1080", "2048-1152"]


def make_dbpf(entries):
	"""Returns a DBPF 1.0 file with index version 7.0, like the ones UIEditor and the Reader write. `entries` is a list of (type, group, instance, data).

	The dates are left at 0, so the same sources always make the same file."""

	header_size = 96
	body = b""
	index = b""
	for type_id, group, instance, data in entries:
		index += struct.pack("<5I", type_id, group, instance, header_size + len(body), len(data))
		body += data

	header = b"DBPF" + struct.pack("<2I", 1, 0) + bytes(12)
	header += struct.pack("<9I", 0, 0, 7, len(entries), header_size + len(body), len(index), 0, 0, 0)
	header += struct.pack("<I", 0) + bytes(32)	# index minor version
	assert len(header) == header_size

	return header + body + index


def read_ui(path):
	"""Returns a UI script with Windows line endings, which the game wants, like the scripts it ships with."""

	text = path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\n", "\r\n")
	return text.encode("utf-8")


def make_text(text):
	"""Returns a string as an LTEXT file: its length in characters, 0x1000, then the text in UTF-16."""

	data = text.encode("utf-16-le")
	return struct.pack("<2H", len(data) // 2, 0x1000) + data


def make_dats(root):
	"""Returns the contents of each .dat file by name, made from the sources in `root / "ui"`."""

	ui_path = root / "ui"
	images_path = ui_path / "images"

	dats = {}

	entries = []
	for name, instance in UI_FILES.items():
		entries.append((UI_TYPE, UI_GROUP, instance, read_ui(ui_path / name)))
	for name, instance in IMAGE_FILES.items():
		entries.append((IMAGE_TYPE, IMAGE_GROUP, instance, (images_path / name).read_bytes()))
	dats["sc4mp-ui.dat"] = make_dbpf(entries)

	entries = []
	with open(ui_path / "text.json", encoding="utf-8") as file:
		texts = json.load(file)
	for key, text in texts.items():
		group, instance = key.split("-")
		entries.append((TEXT_TYPE, int(group, 16), int(instance, 16), make_text(text)))
	dats["sc4mp-local.dat"] = make_dbpf(entries)

	intro_ui = read_ui(ui_path / INTRO_UI_FILE)
	for size in INTRO_SIZES:
		entries = [
			(UI_TYPE, UI_GROUP, INTRO_UI_INSTANCE, intro_ui),
			(IMAGE_TYPE, IMAGE_GROUP, INTRO_IMAGE_INSTANCE, (images_path / f"intro-{size}.png").read_bytes()),
		]
		dats[f"sc4mp-intro-{size}.dat"] = make_dbpf(entries)

	return dats


def main():
	root = Path(__file__).resolve().parent.parent
	output = root / "resources"
	if len(sys.argv) > 1:
		output = Path(sys.argv[1])

	output.mkdir(parents=True, exist_ok=True)
	for name, data in make_dats(root).items():
		(output / name).write_bytes(data)
		print(f"Wrote {output / name}")


if __name__ == "__main__":
	main()
