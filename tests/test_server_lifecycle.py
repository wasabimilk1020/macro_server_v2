import os
import socket
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication, QMainWindow, QMessageBox

import gui_main
import server


class CloseTestWindow(QMainWindow):
  # 스케줄러와 운영 DB를 열지 않고 실제 종료 핸들러만 사용한다.
  closeEvent = gui_main.MainWindow.closeEvent


class ServerLifecycleTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.app = QApplication.instance() or QApplication([])

  def setUp(self):
    self.temp = tempfile.TemporaryDirectory()
    self.addCleanup(self.temp.cleanup)
    self.ws = server.WebSocketServer("127.0.0.1", 0, buttons_by_pc={}, data_dir=self.temp.name)
    self.addCleanup(self.ws.cleanup)

  def test_close_cancel_then_accept(self):
    window = CloseTestWindow()
    self.addCleanup(window.deleteLater)
    self.ws.runServer()
    with patch.object(QMessageBox, "question", side_effect=[QMessageBox.No, QMessageBox.Yes]):
      self.assertFalse(window.close())
      self.assertTrue(window.close())
    self.assertTrue(self.ws.server.started)
    self.assertIsNotNone(self.ws.scheduler.worker)
    with patch.object(self.ws.sio, "shutdown", create=True) as shutdown:
      self.ws.cleanup()
      self.ws.cleanup()
      shutdown.assert_called_once()

  def test_port_in_use(self):
    with socket.socket() as occupied:
      occupied.bind(("127.0.0.1", 0))
      occupied.listen()
      self.ws.port = occupied.getsockname()[1]
      with self.assertRaises(OSError):
        self.ws.runServer()
      self.assertIsNone(self.ws.server)

  def test_gui_port_in_use_releases_game_port(self):
    with socket.socket() as occupied:
      occupied.bind(("127.0.0.1", 0))
      occupied.listen()
      with patch.object(server, "WebSocketServer", return_value=self.ws), \
           patch.object(server, "load_buttons", return_value={}), \
           self.assertLogs(level="ERROR"):
        self.assertEqual(server.main(gui_port=occupied.getsockname()[1]), 1)
      self.assertFalse(self.ws.server.started)
      self.assertIsNone(self.ws.scheduler.worker)

  def test_start_failure_closes_listener(self):
    with patch.object(server.pywsgi.WSGIServer, "start", side_effect=OSError("start")):
      with self.assertRaises(OSError):
        self.ws.runServer()
    self.assertEqual(self.ws.server.socket.fileno(), -1)

  def test_server_stops_first(self):
    with patch.object(server, "WebSocketServer", return_value=self.ws), \
         patch.object(server, "load_buttons", return_value={}), \
         patch.object(server, "GuiServer"), \
         patch.object(server.gevent, "sleep", side_effect=lambda _: self.ws.server.stop()), \
         self.assertLogs(level="ERROR"):
      self.assertEqual(server.main(gui_port=0), 1)
    self.assertTrue(self.ws.cleanup_done)
    self.assertIsNone(self.ws.scheduler.worker)

  def test_cleanup_continues_after_errors(self):
    self.ws.runServer()
    self.ws.pcList.update(PC01="sid1", PC02="sid2")
    with patch.object(self.ws.sio, "disconnect", side_effect=[OSError("PC01"), None]) as disconnect, \
         patch.object(self.ws.sio, "shutdown", create=True, side_effect=RuntimeError("shutdown")), \
         self.assertLogs(level="ERROR") as logs:
      self.ws.cleanup()
      self.assertEqual([call.args[0] for call in disconnect.call_args_list], ["sid1", "sid2"])
      self.assertEqual(len(logs.records), 2)
      self.assertFalse(self.ws.server.started)
      self.assertFalse(self.ws.connect("sid3", {"QUERY_STRING": "computer_id=PC03"}))


if __name__ == "__main__":
  unittest.main()
