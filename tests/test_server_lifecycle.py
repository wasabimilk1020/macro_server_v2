import os
import socket
import tempfile
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QApplication, QMainWindow, QMessageBox

import gui_main
import main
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
    window.tab = MagicMock()
    self.addCleanup(window.deleteLater)
    results = []

    def close_window():
      results.append((window.close(), self.ws.server.started))
      results.append((window.close(), self.ws.server.started))

    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(lambda: self.app.exit(2))
    with patch.object(main, "QApplication", return_value=self.app), \
         patch.object(main, "MainWindow", return_value=window), \
         patch.object(main, "GuiBridge"), \
         patch.object(QMessageBox, "question", side_effect=[QMessageBox.No, QMessageBox.Yes]), \
         patch.object(QMessageBox, "critical") as critical, \
         patch.object(self.ws.sio, "shutdown", create=True) as shutdown:
      timer.start(3000)
      QTimer.singleShot(0, close_window)
      self.assertEqual(main.main(MagicMock(return_value=self.ws)), 0)
      timer.stop()
      self.assertEqual(results, [(False, True), (True, True)])
      self.assertFalse(self.ws.server.started)
      self.ws.cleanup()
      shutdown.assert_called_once()
      critical.assert_not_called()

  def test_port_in_use(self):
    with socket.socket() as occupied:
      occupied.bind(("127.0.0.1", 0))
      occupied.listen()
      ws = server.WebSocketServer(*occupied.getsockname(), buttons_by_pc={}, data_dir=self.temp.name)
      self.addCleanup(ws.cleanup)
      with patch.object(main, "QApplication", return_value=self.app), \
           patch.object(main, "MainWindow") as window, \
           patch.object(main, "GuiBridge"), \
           patch.object(QMessageBox, "critical") as critical, \
           self.assertLogs(level="ERROR"):
        self.assertEqual(main.main(MagicMock(return_value=ws)), 1)
        critical.assert_called_once()
        window.return_value.show.assert_not_called()
        self.assertIsNone(ws.server)

  def test_start_failure_closes_listener(self):
    with patch.object(server.pywsgi.WSGIServer, "start", side_effect=OSError("start")):
      with self.assertRaises(OSError):
        self.ws.runServer()
    self.assertEqual(self.ws.server.socket.fileno(), -1)

  def test_server_stops_first(self):
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(lambda: self.app.exit(2))
    with patch.object(main, "QApplication", return_value=self.app), \
         patch.object(main, "MainWindow"), \
         patch.object(main, "GuiBridge"), \
         patch.object(QMessageBox, "critical", side_effect=lambda *_: self.app.quit()) as critical, \
         patch.object(self.ws.sio, "shutdown", create=True) as shutdown, \
         self.assertLogs(level="ERROR"):
      timer.start(3000)
      QTimer.singleShot(0, lambda: self.ws.server.stop())
      self.assertEqual(main.main(MagicMock(return_value=self.ws)), 0)
      timer.stop()
      critical.assert_called_once()
      shutdown.assert_called_once()
      self.assertTrue(self.ws.cleanup_done)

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
