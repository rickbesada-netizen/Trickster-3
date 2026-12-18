import struct
import unittest

from trickster import taskbar


class TaskbarIconTests(unittest.TestCase):
    def test_icon_is_a_valid_32px_ico(self):
        data = taskbar.icon_bytes(148, taskbar.colour("cloud_abc"))
        reserved, kind, count = struct.unpack("<HHH", data[:6])
        self.assertEqual((reserved, kind, count), (0, 1, 1))
        width, height = data[6], data[7]
        self.assertEqual((width, height), (32, 32))
        size, offset = struct.unpack("<II", data[14:22])
        self.assertEqual(offset + size, len(data))

    def test_colour_is_stable(self):
        self.assertEqual(taskbar.colour("cloud_x"), taskbar.colour("cloud_x"))


if __name__ == "__main__":
    unittest.main()
