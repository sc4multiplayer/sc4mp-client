import io
import struct


class DBPF:
	"""
	Reads the DBPF files SimCity 4 saves (savegames, `SimCity 4.cfg`), and writes copies of savegames with a subfile replaced.

	Only what SC4MP needs is read: the header and index when the file is opened, and single subfiles when they're asked for. The
	decompression follows the PHP DBPF reader SC4MP was first written from.
	"""


	MAX_DECOMPRESSED_SIZE = 4_000_000	# bytes. The subfiles read here are a few KB, so more means the file is broken or malicious
	MAX_COMPRESSED_SIZE = 50_000_000	# bytes. The largest real savegame seen is 45 MB and the largest real compressed subfile 6.2 MB (both on the megaregion), so no real subfile comes near this. Every byte takes a loop to decompress, so this also bounds how long a broken or crafted subfile can take
	MAX_INDEX_COUNT = 100_000	# The most subfiles seen in a real savegame is 168 (on the megaregion), so this is far above any real save. Every one takes a dictionary

	# A compressed subfile starts with its compressed size (4 bytes), the compression ID 0xFB10 (2 bytes) and its decompressed size (3 bytes), before the compressed data
	NONSENSE_BYTE_OFFSET = 9


	def __init__(self, filename, offset=0, error_callback=None, require_identifier=True):
		"""
		Opens `filename` and reads its header and index. `error_callback(text)`, if given, is told about subfiles that can't be read, instead of
		raising, since a city with one broken subfile can still be used. `offset` is where the DBPF data starts in the file.
		"""

		print(f'Parsing "{filename}"...')

		self.filename = filename
		self.offset = offset
		self.show_error = error_callback
		self.require_identifier = require_identifier

		self.file = open(self.filename, 'rb')

		# The file is closed if the header or index can't be read, since an open file can't be replaced on Windows (eg. by SC4)
		try:

			if self.offset > 0:
				self.file.seek(self.offset)

			# A file that doesn't start with "DBPF" isn't one SC4 wrote, so nothing in it can be trusted
			self.identifier = self.file.read(4).decode()
			if self.require_identifier and self.identifier != "DBPF":
				raise ValueError(f"\"{self.filename}\" isn't a DBPF file.")

			# The header, kept whole for `write_subfile`, which writes it again with the new index's place and size
			self.majorVersion = self.read_UL4()					# always 1
			self.minorVersion = self.read_UL4()					# always 0
			self.reserved = self.file.read(12)
			self.dateCreated = self.read_UL4()
			self.dateModified = self.read_UL4()
			self.indexMajorVersion = self.read_UL4()
			self.indexCount = self.read_UL4()
			self.indexOffset = self.read_UL4()
			self.indexSize = self.read_UL4()
			self.holesCount = self.read_UL4()
			self.holesOffset = self.read_UL4()
			self.holesSize = self.read_UL4()
			self.indexMinorVersion = self.read_UL4() - 1
			self.reserved2 = self.file.read(32)
			self.header_end = self.file.tell()

			# Refuse an index that doesn't fit in the file or is too big, so a broken or malicious file can't make us read millions of entries
			self.file.seek(0, io.SEEK_END)
			self.file_size = self.file.tell()
			if (self.indexMajorVersion == 7) and (self.indexMinorVersion == 1):
				index_entry_size = 24
			else:
				index_entry_size = 20
			if self.indexCount > self.MAX_INDEX_COUNT or self.indexCount * index_entry_size > self.indexSize or offset + self.indexOffset + self.indexSize > self.file_size:
				raise ValueError(f"The index of \"{self.filename}\" is too big or doesn't fit in the file.")

			# The index: where each subfile is and how big it is, by its type, group and instance IDs. Version 7.1 has a second instance ID.
			self.file.seek(offset + self.indexOffset)
			self.indexData = []
			for index in range(0, self.indexCount):
				self.indexData.append({})
				self.indexData[index]['typeID'] = self.read_ID()
				self.indexData[index]['groupID'] = self.read_ID()
				self.indexData[index]['instanceID'] = self.read_ID()
				if (self.indexMajorVersion == 7) and (self.indexMinorVersion == 1):
					self.indexData[index]['instanceID2'] = self.read_ID()
				self.indexData[index]['offset'] = self.read_UL4()
				self.indexData[index]['filesize'] = self.read_UL4()
				# A subfile can't go past the end of the file
				if self.indexData[index]['offset'] + self.indexData[index]['filesize'] > self.file_size:
					self.indexData[index]['filesize'] = max(self.file_size - self.indexData[index]['offset'], 0)

		except Exception:
			self.file.close()
			raise


	def __enter__(self):

		return self


	def __exit__(self, exc_type, exc_value, traceback):

		self.close()
		return False


	def close(self):

		self.file.close()


	def decompress(self, length):
		"""
		Decompresses `length` bytes from where the file is (the data of a compressed subfile, after its 9 header bytes), and returns the
		data as a stream to read the subfile's fields from.

		SC4 compresses subfiles with QFS (RefPack): a series of control characters, each followed by some bytes to copy as they are
		("plain"), and saying how many bytes to copy from what's already been decompressed, and from how far back.

		`length` is the subfile's size from the index, which includes the 9 header bytes, so this reads a few bytes past the end of the
		subfile. Hashes of decompressed subfiles that the server stores (eg. `date_subfile_hashes`) and the launcher compares were made
		this way, so it stays like this: `get_SC4ReadRegionalCity` and `write_subfile` take the extra bytes into account.
		"""

		answer = bytearray()	# a bytearray, since adding to bytes copies them each time

		# Only read what's left of the file, and not more than a real compressed subfile could have
		length = min(length, self.file_size - self.file.tell())
		if length > self.MAX_COMPRESSED_SIZE:
			raise ValueError(f"\"{self.filename}\" has a compressed subfile of more than {self.MAX_COMPRESSED_SIZE} bytes.")

		try:

			while length > 0 and len(answer) <= self.MAX_DECOMPRESSED_SIZE:

				# How many plain bytes follow, how many to copy from what's decompressed, and from how far back, depending on the control character's range
				cc = self.read_UL1(self.file)
				length -= 1

				if cc >= 0xFC:

					# The last control character: up to 3 plain bytes, nothing to copy
					numplain = cc & 0x03
					if numplain > length:
						numplain = length
					numcopy = 0
					offset = 0

				elif cc >= 0xE0:

					# Plain bytes only, 4 to 112 of them
					numplain = (cc - 0xDF) << 2
					numcopy = 0
					offset = 0

				elif cc >= 0xC0:

					# Long copy, with three more bytes
					length -= 3
					byte1 = self.read_UL1(self.file)
					byte2 = self.read_UL1(self.file)
					byte3 = self.read_UL1(self.file)
					numplain = cc & 0x03
					numcopy = ((cc & 0x0C) << 6) + 5 + byte3
					offset = ((cc & 0x10) << 12) + (byte1 << 8) + byte2

				elif cc >= 0x80:

					# Medium copy, with two more bytes
					length -= 2
					byte1 = self.read_UL1(self.file)
					byte2 = self.read_UL1(self.file)
					numplain = (byte1 & 0xC0) >> 6
					numcopy = (cc & 0x3F) + 4
					offset = ((byte1 & 0x3F) << 8) + byte2

				else:

					# Short copy, with one more byte
					length -= 1
					byte1 = self.read_UL1(self.file)
					numplain = cc & 0x03
					numcopy = ((cc & 0x1C) >> 2) + 3
					offset = ((cc & 0x60) << 3) + byte1

				length -= numplain
				if numplain > 0:
					answer += self.file.read(numplain)

				# Copied one byte at a time, since a copy can overlap the bytes it adds (eg. one byte repeated)
				fromoffset = len(answer) - (offset + 1)
				for index in range(numcopy):
					try:
						answer.append(answer[fromoffset + index])
					except IndexError:
						# A copy from before the start of the data, which happens in the bytes read past the end of the subfile (see above). What was decompressed until then is the whole subfile.
						return io.BytesIO(answer)

				# A control char of 252 or more ends the data, so what's after it (eg. the next subfile) isn't read
				if cc >= 252:
					break

		except Exception:

			if self.show_error is not None:
				self.show_error(f"An error occurred while decompressing \"{self.filename}\" with {length} bytes remaining.")

		if len(answer) > self.MAX_DECOMPRESSED_SIZE:
			raise ValueError(f"\"{self.filename}\" decompresses to more than {self.MAX_DECOMPRESSED_SIZE} bytes.")

		return io.BytesIO(answer)


	# Readers of the little-endian values DBPF files are made of. They read from the file, or from `file` (eg. a decompressed subfile).

	def read_UL1(self, file=None):
		"""
		Reads an unsigned byte.
		"""
		if file is None:
			file = self.file
		return struct.unpack('<B', file.read(1))[0]


	def read_UL2(self, file=None):
		"""
		Reads an unsigned 2-byte integer.
		"""
		if file is None:
			file = self.file
		return struct.unpack('<H', file.read(2))[0]


	def read_UL4(self, file=None):
		"""
		Reads an unsigned 4-byte integer.
		"""
		if file is None:
			file = self.file
		return struct.unpack('<L', file.read(4))[0]


	def read_unistr(self, file=None, length=None):
		"""
		Reads a string that starts with its length in bytes (unless `length` is given).
		"""
		if file is None:
			file = self.file
		if length is None:
			length = struct.unpack("<L", file.read(4))[0]
		return file.read(length).decode()


	def read_nullstring(self, file=None):
		"""
		Reads a string that ends with a null byte, as in `SimCity 4.cfg`.
		"""
		if file is None:
			file = self.file
		text = ""
		while True:
			byte = file.read(1)
			if byte == b"\x00":
				return text
			else:
				text += byte.decode()


	def read_ID(self, file=None):
		"""
		Reads a type, group or instance ID, as the lowercase hex SC4 tools show them (eg. "ca027edb").
		"""
		if file is None:
			file = self.file
		return file.read(4)[::-1].hex()


	def get_indexData_entry_by_type_ID(self, type_id):
		"""
		Returns the index entry of the first subfile of type `type_id`, or `None`. The subfiles read here are the only one of their type in
		a savegame, so the type is enough to find them.
		"""
		for entry in self.indexData:
			if entry['typeID'] == type_id:
				return entry


	def goto_subfile(self, type_id):
		"""
		Moves to the start of the subfile of type `type_id`, to read it.
		"""
		entry = self.get_indexData_entry_by_type_ID(type_id)
		self.file.seek(entry['offset'])


	def get_subfile_size(self, type_id):
		"""
		Returns the size of the subfile of type `type_id` in the file (compressed, with its header).
		"""
		entry = self.get_indexData_entry_by_type_ID(type_id)
		return entry['filesize']


	def get_subfile_header(self, type_id):
		"""
		Returns the header of a compressed subfile: its compressed size, the compression ID (`0xfb10`) and its decompressed size.
		"""
		self.goto_subfile(type_id)
		header = self.file.read(self.NONSENSE_BYTE_OFFSET)
		return (struct.unpack("<L", header[0:4])[0], struct.unpack("<H", header[4:6])[0], int.from_bytes(header[6:9], "big"))


	def decompress_subfile(self, type_id):
		"""
		Returns the decompressed data of the subfile of type `type_id` as a stream (see `decompress`).
		"""
		self.goto_subfile(type_id)
		self.file.read(self.NONSENSE_BYTE_OFFSET)
		return self.decompress(self.get_subfile_size(type_id))


	@staticmethod
	def compress(data):
		"""
		Returns `data` as a compressed subfile, in the simplest way (plain bytes only): a valid compressed subfile, just not a smaller one.
		The server only rewrites small subfiles, so being simple and easy to check matters more than size.
		"""

		compressed = bytearray()
		position = 0
		while len(data) - position >= 4:
			count = min(112, (len(data) - position) // 4 * 4)
			compressed.append(0xE0 + count // 4 - 1)
			compressed += data[position:position + count]
			position += count
		compressed.append(0xFC + len(data) - position)
		compressed += data[position:]

		return struct.pack("<L", len(compressed) + 9) + b"\x10\xfb" + len(data).to_bytes(3, "big") + bytes(compressed)


	def write_subfile(self, type_id, data, filename):
		"""
		Writes a copy of the file to `filename`, with the compressed subfile `type_id` replaced by `data`. Only that subfile and the directory (which has its decompressed size) change. They're written after the rest of the file, followed by a new index, so every other subfile keeps its bytes and where it is.
		"""

		self.file.seek(0)
		original = self.file.read()

		if (self.indexMajorVersion == 7) and (self.indexMinorVersion == 1):
			id_count = 4
		else:
			id_count = 3

		def get_key(entry):
			return b"".join(bytes.fromhex(entry[name])[::-1] for name in ['typeID', 'groupID', 'instanceID', 'instanceID2'][:id_count])

		subfile_entry = self.get_indexData_entry_by_type_ID(type_id)
		directory_entry = self.get_indexData_entry_by_type_ID("e86b1eef")
		if directory_entry is None:
			raise ValueError(f"\"{self.filename}\" has no directory.")

		# The directory lists the decompressed size of every compressed subfile
		directory = bytearray(original[directory_entry['offset']:directory_entry['offset'] + directory_entry['filesize']])
		directory_entry_size = id_count * 4 + 4
		found = False
		for position in range(0, len(directory) - directory_entry_size + 1, directory_entry_size):
			if directory[position:position + id_count * 4] == get_key(subfile_entry):
				directory[position + id_count * 4:position + directory_entry_size] = struct.pack("<L", len(data))
				found = True
		if not found:
			raise ValueError(f"The directory of \"{self.filename}\" doesn't have the subfile.")

		# The decompression reads a few bytes past a subfile, so the subfile at the end of the file is moved to the new end, where it's followed by nothing again
		last_entry = None
		for entry in self.indexData:
			if entry is not subfile_entry and entry is not directory_entry and entry['filesize'] > 0 and entry['offset'] + entry['filesize'] == len(original):
				last_entry = entry
		last = b""
		index_end = len(original)
		if last_entry is not None:
			last = original[last_entry['offset']:len(original)]
			index_end = last_entry['offset']

		# If the file was written like this before, replace what was written then instead of adding more
		end = len(original)
		if subfile_entry['offset'] + subfile_entry['filesize'] == directory_entry['offset'] and directory_entry['offset'] + directory_entry['filesize'] == self.indexOffset and self.indexOffset + self.indexSize == index_end:
			end = subfile_entry['offset']

		compressed = self.compress(data)
		subfile_offset = end
		directory_offset = subfile_offset + len(compressed)
		index_offset = directory_offset + len(directory)
		last_offset = index_offset + len(self.indexData) * (id_count * 4 + 8)

		index = b""
		for entry in self.indexData:
			entry_offset = entry['offset']
			entry_size = entry['filesize']
			if entry is subfile_entry:
				entry_offset = subfile_offset
				entry_size = len(compressed)
			elif entry is directory_entry:
				entry_offset = directory_offset
				entry_size = len(directory)
			elif entry is last_entry:
				entry_offset = last_offset
			index += get_key(entry) + struct.pack("<LL", entry_offset, entry_size)

		header = bytearray(original[:self.header_end])
		header[40:48] = struct.pack("<LL", index_offset, len(index))

		with open(filename, "wb") as file:
			file.write(header + original[len(header):end] + compressed + directory + index + last)


class SC4Config(DBPF):
	"""
	`SimCity 4.cfg`, where the game keeps the last city, mayor and region the player used. The launcher reads it to tell which city
	the player was in.
	"""


	def get_simcity_4_cfg(self):
		"""
		Returns the last city, mayor and region names, which are at fixed places in the settings subfile.
		"""

		data = self.decompress_subfile("a9dd6e06")

		self.simcity_4_cfg = {}

		data.seek(0x06E)
		self.simcity_4_cfg["LastCityName"] = self.read_nullstring(data)

		data.seek(0x26E)
		self.simcity_4_cfg["LastMayorName"] = self.read_nullstring(data)

		data.seek(0xEBE)
		self.simcity_4_cfg["LastRegionName"] = self.read_nullstring(data)

		return self.simcity_4_cfg


class SC4Savegame(DBPF):
	"""
	A city's savegame. The region view subfile is what the region view shows of the city (where it is, its size, population, names), and
	what its neighbours are loaded with (connections and deals), which is what SC4MP needs to know and to keep in step.
	"""


	def get_SC4ReadRegionalCity(self):
		"""
		Reads the region view subfile ("ca027edb") into `SC4ReadRegionalCity` and returns it. A field that can't be read is `None` (or 0
		for the mayor rating), so a city with an unusual subfile can still be listed.
		"""

		data = self.decompress_subfile("ca027edb")

		self.SC4ReadRegionalCity = {}

		try:

			# Older versions have fewer fields, below
			self.SC4ReadRegionalCity['majorVersion'] = self.read_UL2(data)
			self.SC4ReadRegionalCity['minorVersion'] = self.read_UL2(data)
			version = (self.SC4ReadRegionalCity['majorVersion'], self.SC4ReadRegionalCity['minorVersion'])

			# Where the city is in the region, in tiles, and its size (1, 2 or 4 tiles across)
			self.SC4ReadRegionalCity['tileXLocation'] = self.read_UL4(data)
			self.SC4ReadRegionalCity['tileYLocation'] = self.read_UL4(data)
			self.SC4ReadRegionalCity['citySizeX'] = self.read_UL4(data)
			self.SC4ReadRegionalCity['citySizeY'] = self.read_UL4(data)

			self.SC4ReadRegionalCity['residentialPopulation'] = self.read_UL4(data)
			self.SC4ReadRegionalCity['commercialPopulation'] = self.read_UL4(data)
			self.SC4ReadRegionalCity['industrialPopulation'] = self.read_UL4(data)

			# A float SC4MP doesn't use
			if version > (1, 9):
				data.read(4)

			# Mayor rating, difficulty and tutorial mode flag
			if version > (1, 10):
				self.SC4ReadRegionalCity['mayorRating'] = self.read_UL1(data)
			self.SC4ReadRegionalCity['starCount'] = self.read_UL1(data)
			self.SC4ReadRegionalCity['tutorialFlag'] = self.read_UL1(data)

			self.SC4ReadRegionalCity['cityGUID'] = self.read_UL4(data)

			# Fields SC4MP doesn't use
			data.read(20)

			# Whether the city is established (mayor mode) or not (god mode)
			self.SC4ReadRegionalCity['modeFlag'] = self.read_UL1(data)

			self.SC4ReadRegionalCity['cityName'] = self.read_unistr(data)
			self.SC4ReadRegionalCity['formerCityName'] = self.read_unistr(data)
			self.SC4ReadRegionalCity['mayorName'] = self.read_unistr(data)

			# Neighbour connections and deals (eg. selling power). Only read in the version SC4 writes, and `None` if the rest isn't laid out as expected, so nothing is misread
			self.SC4ReadRegionalCity['neighborConnections'] = None
			self.SC4ReadRegionalCity['pendingConnections'] = None
			self.SC4ReadRegionalCity['neighborDeals'] = None
			if version == (1, 13):
				try:

					# The data as it is, without what the decompression read past the subfile, for `write_SC4ReadRegionalCity`
					self.region_view_data = data.getvalue()[:self.get_subfile_header("ca027edb")[2]]

					# City description and so on
					for _ in range(4):
						data.read(self.read_UL4(data))
					data.read(16)

					# Three lists of populations, and the tax rates
					for _ in range(3):
						data.read(self.read_UL4(data) * 8)
					data.read(self.read_UL4(data) * 4)

					# Connections to the neighbours, as `(type, x, z)`: the cell just outside the city's edge
					neighbor_connections = []
					for _ in range(self.read_count(data)):
						if self.read_UL2(data) != 1:
							raise ValueError("Unknown connection version.")
						neighbor_connections.append(struct.unpack("<Lll", data.read(12)))
						data.read(9)
						self.skip_properties(data)

					# Connection changes waiting for the city, 13 bytes each (type, `x`, `z`, added or removed). SC4 adds one to a neighbour when a connection to it is made or removed, and builds or removes the neighbour's end when that city is loaded
					pending_connections = []
					pending_start = data.tell()
					for _ in range(self.read_count(data)):
						pending_connections.append(data.read(13))
					pending_end = data.tell()

					# Budget and income, then what the city produces, imports and so on
					data.read(16)
					data.read(self.read_UL4(data) * 44)

					# Neighbour deals: two lists of records (see `get_neighbor_deal_tiles`). When SC4 saves a city, it writes a neighbour's deals with other cities in the neighbour's first list and its deals with the saved city in the second
					neighbor_deals = [[], []]
					start = data.tell()
					for deals in neighbor_deals:
						for _ in range(self.read_count(data)):
							deal_start = data.tell()
							if self.read_UL2(data) != 5:
								raise ValueError("Unknown deal version.")
							data.read(64)
							self.skip_properties(data)
							data.read(4)
							deals.append(self.region_view_data[deal_start:data.tell()])
					end = data.tell()

					# Airports and seaports. SC4 can leave old bytes after them, which stay as they are
					for _ in range(self.read_count(data)):
						data.read(4)
						data.read(self.read_UL4(data) * 12)
					if data.tell() > len(self.region_view_data):
						raise ValueError("Unexpected end of data.")

					self.SC4ReadRegionalCity['neighborConnections'] = neighbor_connections
					self.SC4ReadRegionalCity['pendingConnections'] = pending_connections
					self.SC4ReadRegionalCity['neighborDeals'] = neighbor_deals
					self.pending_connections_range = (pending_start, pending_end)
					self.neighbor_deals_range = (start, end)

				except Exception:

					pass	# eg. a broken or unknown subfile

		except Exception:

			if self.show_error is not None:
				self.show_error(f"An error occurred while parsing the region view subfile (v{self.SC4ReadRegionalCity['majorVersion']}.{self.SC4ReadRegionalCity['minorVersion']}) of \"{self.filename}\".")

		# So callers can use these without checking whether they were read
		self.SC4ReadRegionalCity.setdefault("mayorRating", 0)
		self.SC4ReadRegionalCity.setdefault("cityName", None)
		self.SC4ReadRegionalCity.setdefault("mayorName", None)
		self.SC4ReadRegionalCity.setdefault("neighborConnections", None)
		self.SC4ReadRegionalCity.setdefault("pendingConnections", None)
		self.SC4ReadRegionalCity.setdefault("neighborDeals", None)

		return self.SC4ReadRegionalCity


	def write_SC4ReadRegionalCity(self, filename):
		"""
		Writes a copy of the savegame to `filename` with the `pendingConnections` and `neighborDeals` of `SC4ReadRegionalCity` (see `get_SC4ReadRegionalCity` and `write_subfile`).
		"""

		pending = struct.pack("<L", len(self.SC4ReadRegionalCity['pendingConnections'])) + b"".join(self.SC4ReadRegionalCity['pendingConnections'])
		deals = b""
		for deals_list in self.SC4ReadRegionalCity['neighborDeals']:
			deals += struct.pack("<L", len(deals_list)) + b"".join(deals_list)

		data = self.region_view_data
		pending_start, pending_end = self.pending_connections_range
		deals_start, deals_end = self.neighbor_deals_range
		self.write_subfile("ca027edb", data[:pending_start] + pending + data[pending_end:deals_start] + deals + data[deals_end:], filename)


	def read_count(self, data):
		"""
		Reads the count of a list in the region view subfile, or raises an error if it's more than real cities have (a few dozen).
		"""

		count = self.read_UL4(data)
		if count > 4096:
			raise ValueError("Too many items.")
		return count


	def skip_properties(self, data):
		"""
		Skips the list of properties of a neighbour connection or deal in the region view subfile, or raises an error if it has a value type that isn't known.
		"""

		VALUE_SIZES = {1: 1, 2: 2, 3: 4, 7: 4, 8: 8, 9: 4, 11: 1}	# bytes, by value type

		if self.read_UL2(data) != 2:
			raise ValueError("Unknown property list version.")
		for _ in range(self.read_count(data)):
			data.read(12)
			value_type = self.read_UL1(data)
			key_type = self.read_UL1(data)
			data.read(2)
			if value_type == 12:
				data.read(self.read_UL4(data))
			elif key_type == 0x80:
				data.read(self.read_UL4(data) * VALUE_SIZES[value_type])
			else:
				data.read(VALUE_SIZES[value_type])


	@staticmethod
	def get_neighbor_deal_tiles(deal):
		"""
		Returns the two tiles of a neighbour deal record: the other city's, and this city's.
		"""

		return struct.unpack_from("<ii", deal, 6), struct.unpack_from("<ii", deal, 34)


	def get_cSC4BudgetSimulator(self):
		"""
		Reads the city's funds from the budget subfile ("e990be01") into `cSC4BudgetSimulator` and returns it.
		"""

		data = self.decompress_subfile("e990be01")

		self.cSC4BudgetSimulator = {}

		# Fields SC4MP doesn't use
		data.read(14)

		self.cSC4BudgetSimulator["totalFunds"] = struct.unpack("<q", data.read(8))[0]

		return self.cSC4BudgetSimulator


def main():

	# For looking into a savegame or `SimCity 4.cfg` by hand: prints what's read, and writes a savegame's region view and budget subfiles decompressed, next to where it's run, to look at in a hex editor

	import sys

	def error(e):
		print(f"{e}")

	filename = sys.argv[1]

	if filename.endswith(".sc4"):

		savegame = SC4Savegame(filename, 0, error)

		print(savegame.indexData)
		print(savegame.indexOffset)

		with open("SC4ReadRegionalCity.sc4", "wb") as file:
			file.write(savegame.decompress_subfile("ca027edb").read())

		with open("cSC4BudgetSimulator.sc4", "wb") as file:
			file.write(savegame.decompress_subfile("e990be01").read())

		print(savegame.get_SC4ReadRegionalCity())
		print(savegame.get_cSC4BudgetSimulator())

	elif filename.endswith(".cfg"):

		cfg = SC4Config(filename, 0, error)

		print(cfg.get_simcity_4_cfg())


if __name__ == "__main__":
	main()
