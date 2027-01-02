#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
import contextlib
import socket
import unittest
from unittest import mock

from catalog import deadlines


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class Timed(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        patch = mock.patch.object(deadlines.time, "monotonic", self.clock)
        patch.start()
        self.addCleanup(patch.stop)


class Allowances(Timed):
    def test_without_an_allowance_a_read_waits_its_whole_timeout(self):
        self.assertEqual((deadlines.next_wait(60), deadlines.spent()), (60, False))

    def test_a_wait_never_exceeds_the_time_left(self):
        with deadlines.allowed(90) as allowance:
            self.assertEqual(deadlines.next_wait(60), 60)
            self.clock.now += 80
            self.assertEqual((deadlines.next_wait(60), allowance.left(), deadlines.spent()), (10, 10, False))

    def test_once_the_time_is_over_nothing_is_read(self):
        with deadlines.allowed(5):
            self.clock.now += 5
            self.assertTrue(deadlines.spent())
            with self.assertRaisesRegex(TimeoutError, "the time given to this publisher is over"):
                deadlines.next_wait(60)
        self.assertEqual((deadlines.next_wait(60), deadlines.spent()), (60, False))

    def test_the_time_of_an_inner_allowance_is_not_taken_from_the_outer_one(self):
        with deadlines.allowed(10) as reading:
            self.clock.now += 4
            with contextlib.suppress(OSError), deadlines.allowed(1000):
                self.clock.now += 500
                self.assertEqual(deadlines.next_wait(900), 500)
                raise OSError("download cut")
            self.assertEqual(reading.left(), 6)
            self.assertEqual(deadlines.next_wait(60), 6)


class Addresses(Timed):
    def connect(self, connect, count=3):
        resolved = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (f"192.0.2.{n}", 443)) for n in range(count)]
        with mock.patch.object(socket, "getaddrinfo", return_value=resolved), \
                mock.patch.object(socket, "create_connection", side_effect=connect):
            return deadlines.first_answering(("h.test", 443), 60)

    def test_each_address_gets_the_time_the_others_left(self):
        waits = []

        def silent(address, wait, _):
            waits.append(wait)
            self.clock.now += 20
            raise TimeoutError(f"{address[0]} silent")

        with deadlines.allowed(50), self.assertRaisesRegex(TimeoutError, "192.0.2.2 silent"):
            self.connect(silent)
        self.assertEqual(waits, [50, 30, 10])

    def test_an_address_that_answers_past_the_time_is_closed(self):
        opened = mock.Mock()

        def late(*_):
            self.clock.now += 50
            return opened

        with deadlines.allowed(50), self.assertRaisesRegex(TimeoutError, "is over"):
            self.connect(late)
        opened.close.assert_called_once_with()

    def test_a_name_without_an_address_is_a_network_error(self):
        with self.assertRaisesRegex(OSError, "h.test: no address"):
            self.connect(self.fail, count=0)


if __name__ == "__main__":
    unittest.main()
