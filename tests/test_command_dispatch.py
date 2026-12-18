import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, call, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QMessageBox

import utils
from main import GuiBridge
from server import WebSocketServer
from tab import Tab


class CommandDispatchTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.app = QApplication.instance() or QApplication([])

  def setUp(self):
    config = {"x": 10, "y": 20, "xRange": 3, "yRange": 4, "charging": 5}
    buttons = {
      "루틴": {"우편": config, "아이템분해": config},
      "세팅": {name: {} for name in ("재시작", "게임실행", "CODE", "로그삭제")}
    }
    with patch.object(utils, "load_button_json", return_value=buttons):
      self.tabs = Tab(tab_count=2)
    self.addCleanup(self.tabs.deleteLater)
    self.window = Mock(tab=self.tabs)
    tmp = tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    self.server = WebSocketServer(
      buttons_by_pc={pc: buttons for pc in self.tabs.tab_contents}, data_dir=tmp.name
    )
    self.bridge = GuiBridge(self.window, self.server)
    self.addCleanup(self.server.cleanup)
    self.emit = self.server.sio.emit = Mock()
    self.tab = self.tabs.tab_contents["PC01"]
    self.server.connect("sid1", {"QUERY_STRING": "computer_id=PC01"})
    self.server.revAccount("sid1", {"A": 101, "B": 102})
    self.tab.rowId["B"].setCheckState(0, Qt.Unchecked)
    self.emit.reset_mock()

  def test_selection_and_task_finished(self):
    self.tab.button_widgets["우편"].click()
    self.emit.assert_called_once_with(
      "button_schedule", {"우편": [10, 20, 3, 4, 5], "character_list": {"A": 101}}, to="sid1"
    )
    self.assertIn("우편", self.tab.animations)
    self.server.task_finished("sid1", "우편")
    self.assertNotIn("우편", self.tab.animations)
    self.tab.rowId["A"].setCheckState(0, Qt.Unchecked)
    self.tab.button_widgets["우편"].click()
    self.assertEqual(self.emit.call_count, 1)
    self.assertFalse(self.tab.animations)

  def test_special_buttons_and_account_request(self):
    self.tab.rowId["A"].setCheckState(0, Qt.Unchecked)
    for name in ("게임실행", "CODE", "로그삭제"):
      self.tab.button_widgets[name].click()
    self.tab.set_account_btn.click()
    self.assertEqual(self.emit.call_args_list, [
      call("game_start", {}, to="sid1"),
      call("update_code", {}, to="sid1"),
      call("delete_screenshots", {}, to="sid1"),
      call("reqAccount", "어카운트 정보 요청!", to="sid1")
    ])
    self.assertFalse(self.tab.animations)

  def test_reboot_confirmation(self):
    for answer in (QMessageBox.No, QMessageBox.Yes):
      self.tab.button_widgets["재시작"].click()
      box = next(b for b in self.tab.findChildren(QMessageBox) if b.isVisible())
      self.emit.assert_not_called()
      box.button(answer).click()
    self.emit.assert_called_once_with("reboot_computer", {"days": "WED", "time": "07:00"}, to="sid1")
    self.assertFalse(self.tab.animations)

  def test_reconnect_cancels_pending_reboot(self):
    self.tab.button_widgets["재시작"].click()
    self.assertIsNotNone(self.tab.restart_dialog)
    self.server.connect("new", {"QUERY_STRING": "computer_id=PC01"})
    self.assertIsNone(self.tab.restart_dialog)
    self.emit.assert_called_once_with("reqAccount", "어카운트 정보 요청!", to="new")

  def test_disconnected_or_stopping_does_not_broadcast(self):
    self.server.disconnect("sid1")
    self.assertNotIn("PC01", self.server.pcList)
    self.assertNotIn("sid1", self.server.sid_to_pc)
    self.assertNotIn("PC01", self.server.characters_by_pc)
    self.assertEqual(self.tab.character_list, {"A": 101, "B": 102})
    self.tab.set_account_btn.click()
    self.tab.button_widgets["게임실행"].click()
    self.tab.send_command_to_client("status_check_button", "status_check")
    self.server.connect("sid2", {"QUERY_STRING": "computer_id=PC01"})
    self.emit.assert_called_once_with("reqAccount", "어카운트 정보 요청!", to="sid2")
    self.server.cleanup()
    self.tab.set_account_btn.click()
    self.assertEqual(self.emit.call_count, 1)
    self.assertFalse(self.tab.animations)

  def test_reconnect_and_late_old_events(self):
    self.server.connect("new", {"QUERY_STRING": "computer_id=PC01"})
    self.tab.button_widgets["우편"].click()
    self.assertEqual(self.emit.call_count, 1)  # 새 캐릭터 정보 대기
    self.server.revAccount("new", {"A": 103})
    self.server.revAccount("sid1", {"A": 101})
    self.emit.reset_mock()
    self.tab.button_widgets["우편"].click()
    self.server.disconnect("sid1")
    self.server.task_finished("sid1", "우편")
    self.assertEqual(self.server.pcList, {"PC01": "new"})
    self.assertIn("우편", self.tab.animations)
    self.emit.assert_called_once_with(
      "button_schedule", {"우편": [10, 20, 3, 4, 5], "character_list": {"A": 103}}, to="new"
    )

  def test_send_error_does_not_start_animation(self):
    self.emit.side_effect = OSError("send failed")
    with self.assertLogs(level="ERROR") as logs:
      self.tab.button_widgets["우편"].click()
    self.assertIn("source=button", logs.output[0])
    self.assertFalse(self.tab.animations)
    self.assertTrue(self.tab.button_widgets["우편"].isEnabled())

  def test_scheduled_command_per_pc(self):
    self.server.connect("sid2", {"QUERY_STRING": "computer_id=PC02"})
    self.server.revAccount("sid2", {"C": 103})
    self.emit.reset_mock()
    self.server.set_time()
    job = self.server.scheduler.get_jobs("routine")[0]
    with self.assertLogs(level="INFO") as logs:
      job.run()
    self.assertTrue(any("source=schedule" in line for line in logs.output))
    self.assertEqual(self.emit.call_args_list, [
      call("button_schedule", {"우편": [10, 20, 3, 4, 5], "character_list": {"A": 101}}, to="sid1"),
      call("button_schedule", {"우편": [10, 20, 3, 4, 5], "character_list": {"C": 103}}, to="sid2")
    ])

  def test_cross_thread_notification_runs_on_gui_thread(self):
    threads = []
    self.bridge.handlers["log"] = lambda *args: threads.append(threading.get_ident())
    with ThreadPoolExecutor(1) as worker:
      worker.submit(self.server.logEvent, "sid1", ["ok", "A", 1]).result()
    self.assertEqual(threads, [])
    self.app.processEvents()
    self.assertEqual(threads, [threading.get_ident()])

  def test_status_cycle_on_server(self):
    self.tab.checkStatusRun(True)
    scheduler = self.server.scheduler
    job = scheduler.get_jobs("chkStatusSchedule_PC01")[0]
    self.assertTrue(self.tab.run_btn.isChecked())
    for i in range(3):
      job.run()
      if i == 1:
        self.assertIn("아이템분해", self.tab.next_status_label.text())
    status = {"status_check_button": [1, 1, 1, 1, 1], "character_list": {}}
    item = {"아이템분해": [10, 20, 3, 4, 5], "character_list": {"A": 101}}
    self.assertEqual(self.emit.call_args_list, [
      call("button_schedule", status, to="sid1"),
      call("button_schedule", status, to="sid1"),
      call("button_schedule", item, to="sid1")
    ])
    self.assertEqual(scheduler.status_counts["PC01"], 0)
    self.tab.checkStatusRun(False)
    self.assertFalse(scheduler.get_jobs("chkStatusSchedule_PC01"))
    self.assertFalse(self.tab.run_btn.isChecked())
    self.assertEqual(self.tab.next_status_label.text(), "")


if __name__ == "__main__":
  unittest.main()
