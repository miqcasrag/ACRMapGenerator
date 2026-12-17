"""The wait for the page's port at the start (gui/app.py wait_for_port): an app just closed may still hold it."""

import socket
import threading
import time

import pytest

from acr_map_generator.gui.app import wait_for_port


def _listening():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen()
    return s, s.getsockname()[1]


def test_a_free_port_is_not_waited_for():
    s, port = _listening()
    s.close()
    assert wait_for_port(port, 5)


def test_it_waits_for_the_app_that_is_closing():
    s, port = _listening()
    t0 = time.monotonic()
    threading.Timer(0.5, s.close).start()
    assert wait_for_port(port, 10)
    assert time.monotonic() - t0 >= 0.4


def test_another_window_left_open_does_not_stop_the_start():
    s, port = _listening()
    with s:
        assert not wait_for_port(port, 0.3)


def test_the_port_waited_for_is_the_one_pywebview_uses():
    webview = pytest.importorskip("webview")
    assert isinstance(webview.settings["DEFAULT_HTTP_PORT"], int)  # what app.main asks for
