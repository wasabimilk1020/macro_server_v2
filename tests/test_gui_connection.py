import os
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import gevent
from gevent import socket
from PyQt5.QtCore import QEvent, QPoint, Qt
from PyQt5.QtWidgets import QApplication, QTableWidgetItem

import utils
from gui_client import GuiClient
from gui_main import MainWindow
from gui_server import GuiServer
from main import GuiBridge
from server import WebSocketServer, load_buttons
from shared import GUI_HOST, encode


class GuiConnectionTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.app = QApplication.instance() or QApplication([])

  def setUp(self):
    self.app.sendPostedEvents(None, QEvent.DeferredDelete)
    tmp = tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    self.addCleanup(os.chdir, os.getcwd())
    os.chdir(tmp.name)
    home = patch.object(Path, "home", return_value=Path(tmp.name))
    home.start()
    self.addCleanup(home.stop)
    os.makedirs("json_files/PC_buttons")
    config = {"x": 10, "y": 20, "xRange": 3, "yRange": 4, "charging": 5}
    groups = {"던전": {}, "루틴": {"우편": config}, "세팅": {}}
    for i in range(1, 9):
      utils.write_json(f"json_files/PC_buttons/PC{i:02d}_btn.json", groups)
    self.ws = WebSocketServer(port=0, buttons_by_pc=load_buttons())
    self.addCleanup(self.ws.cleanup)
    self.ws.runServer()
    self.gui = GuiServer(self.ws, port=0)
    self.gui.start()
    self.addCleanup(self.gui.stop)
    self.port = self.gui.listener.server_port
    self.emit = self.ws.sio.emit = Mock()
    self.ws.connect("sid", {"QUERY_STRING": "computer_id=PC01"})
    self.ws.revAccount("sid", {"A": 11, "B": 12})
    self.emit.reset_mock()

  def wait(self, condition):
    deadline = time.monotonic() + 3
    while not condition():
      self.app.processEvents()
      gevent.sleep(0.005)
      self.assertLess(time.monotonic(), deadline, "GUI 응답 시간 초과")

  def connect_gui(self):
    win = MainWindow()
    self.addCleanup(win.deleteLater)
    client = GuiClient(win, self.port)
    self.addCleanup(client.close)
    win.bridge = GuiBridge(win, client)
    client.start()
    self.wait(lambda: client.ready)
    return win, client

  def test_error_restore_alert_toggle_and_manual(self):
    win, client = self.connect_gui()
    win.execution_history.alert_btn.click()
    self.wait(lambda: not self.ws.alerts)
    client.close()
    self.wait(lambda: self.gui.peer is None)
    self.ws.execution_result("sid", dict(button_name="우편", character_name="A",
                                         result="ROUTINE_FAILED", message="창 없음"))
    other, _ = self.connect_gui()
    tab = other.tab.tab_contents["PC01"]
    self.assertEqual(other.execution_history.alert_btn.text(), "알림 OFF")
    row = tab.rowId["A"]
    self.assertEqual(row.foreground(3).color().name(), "#cb3b39")
    r, = tab.active_errors
    tab.resolve_requested.emit("PC01", r[0], r[6], True)
    other.show()
    self.wait(lambda: not tab.active_errors and row.text(4) == "수동 완료")
    self.assertEqual(row.foreground(4).color().name(), "#2563bb")
    self.assertEqual(other.execution_history.table.item(0, 1).text(), "1/2")

  def test_manual_from_tree_after_reset_over_gui_connection(self):
    win, _ = self.connect_gui()
    win.show()
    tab = win.tab.tab_contents["PC01"]
    row = tab.rowId["A"]
    self.ws.set_alerts(False)
    self.ws.execution_result("sid", dict(button_name="우편", character_name="A",
                                         result="ROUTINE_FAILED", message="실패 메시지"))
    self.wait(lambda: tab.active_errors and row.text(4) == "실패")
    record, = self.ws.history.open_errors()
    tab.reset_button.click()
    self.wait(lambda: not tab.active_errors)
    self.assertEqual(row.text(4), "실패")
    tree = tab.tree_widget
    pos = QPoint(tree.columnViewportPosition(4) + 5, tree.visualItemRect(row).center().y())
    with patch("activity.QMenu.exec_", lambda menu, point: menu.actions()[0]):
      tab.activity.tree_menu(pos)
    self.wait(lambda: row.text(4) == "수동 완료")
    changed, = self.ws.history.records(date.today())
    self.assertEqual(changed[0], record[0])
    self.assertEqual(changed[6], record[6])
    self.assertEqual(changed[4], "MANUAL")
    self.assertIn("실패 메시지", changed[5])
    self.assertFalse(self.ws.history.open_errors())
    self.assertEqual(row.foreground(4).color().name(), "#2563bb")

  def test_interval_button_and_reconnect(self):
    win, client = self.connect_gui()
    tab = win.tab.tab_contents["PC01"]
    self.assertEqual(tab.interval_btn.text(), "30분")
    with patch("tab.QInputDialog.getInt", return_value=(15, True)):
      tab.interval_btn.click()
    self.wait(lambda: tab.interval_btn.text() == "15분")
    scheduler = self.ws.scheduler
    tag = "chkStatusSchedule_PC01"
    self.assertFalse(scheduler.get_jobs(tag))
    tab.run_btn.click()
    self.wait(lambda: tab.status_message)
    job = scheduler.get_jobs(tag)[0]
    self.assertEqual(job.interval, 15)
    scheduler.status_counts["PC01"] = 2
    client.set_status_interval("PC01", 12)
    self.wait(lambda: tab.interval_btn.text() == "12분")
    new_job, = scheduler.get_jobs(tag)
    self.assertEqual(new_job.interval, 12)
    self.assertIn(new_job.next_run.strftime("%H:%M:%S"), tab.status_message)
    self.assertIn("아이템분해", tab.status_message)
    self.assertEqual(win.tab.tab_contents["PC02"].interval_minutes, 30)
    client.close()
    self.wait(lambda: self.gui.peer is None)
    other, _ = self.connect_gui()
    self.assertEqual(other.tab.tab_contents["PC01"].interval_minutes, 12)
    self.assertEqual(scheduler.get_jobs(tag), [new_job])
    scheduler.intervals.clear()
    self.ws.load_status_intervals()
    self.assertEqual(scheduler.intervals, {"PC01": 12})

  def test_failed_interval_change_keeps_job(self):
    self.ws.set_status("PC01", True)
    scheduler = self.ws.scheduler
    tag = "chkStatusSchedule_PC01"
    job, = scheduler.get_jobs(tag)
    for value in (False, 0, -1, 1441, "15", 3.1):
      with self.assertRaises(ValueError):
        self.ws.set_status_interval("PC01", value)
    with patch.object(Path, "replace", side_effect=OSError):
      self.ws.set_status_interval("PC01", 15)
    self.assertEqual(scheduler.get_jobs(tag), [job])
    self.assertEqual(scheduler.intervals, {})

  def test_reopen_restores_state_without_reregistering_jobs(self):
    win, client = self.connect_gui()
    tab = win.tab.tab_contents["PC01"]
    tab.rowId["A"].setCheckState(0, Qt.Unchecked)
    tab.run_btn.click()
    win.schedule_set_btn.click()
    self.wait(lambda: tab.status_message and win.schedule_table.tables[0].item(0, 1))
    job = self.ws.scheduler.get_jobs("routine")[0]
    status = self.ws.scheduler.get_jobs("chkStatusSchedule_PC01")[0]
    client.close()
    self.wait(lambda: self.gui.peer is None)

    job.run()
    self.emit.assert_called_once_with("button_schedule", {
      "우편": [10, 20, 3, 4, 5], "character_list": {"B": 12}
    }, to="sid")
    self.ws.get_diamond("sid", [123, "B"])
    self.ws.execution_result("sid", dict(button_name="우편", character_name="B", result="SUCCESS"))
    new_win, _ = self.connect_gui()
    new_tab = new_win.tab.tab_contents["PC01"]
    self.wait(lambda: new_win.execution_history.day_records)
    self.assertTrue(new_tab.is_online)
    self.assertEqual(new_tab.selected_names(), ["B"])
    self.assertIn("우편", new_tab.animations)
    self.assertEqual(new_tab.status_message, tab.status_message)
    self.assertTrue(new_tab.run_btn.isChecked())
    self.assertEqual(self.ws.scheduler.get_jobs("chkStatusSchedule_PC01"), [status])
    self.assertIs(self.ws.scheduler.get_jobs("routine")[0], job)
    self.assertEqual(new_win.schedule_table.tables[0].item(0, 1).text(), job.at_time.strftime("%H:%M"))
    self.assertEqual(new_win.diamond_status.total_label.text(), "총 다이아: 123")
    self.assertEqual(self.emit.call_count, 1)
    self.ws.task_finished("sid", "우편")
    self.wait(lambda: not new_tab.animations)

  def test_live_commands_editor_and_database_requests(self):
    win, client = self.connect_gui()
    tab = win.tab.tab_contents["PC01"]
    tab.json_editor.tables[("PC01", "루틴")].item(0, 1).setText("66")
    tab.json_editor.save_json()
    tab.button_widgets["우편"].click()
    self.wait(lambda: "우편" in tab.animations)
    self.assertEqual(self.emit.call_args.args[1]["우편"][0], 66)
    self.ws.logEvent("sid", ["완료", "B", 1])
    self.wait(lambda: tab.rowId["B"].text(3) == "완료")
    client.set_game_server("PC01", "A", "서버1")
    self.wait(lambda: self.ws.diamonds.records()[0][2] == "서버1")
    self.ws.execution_result("sid", dict(button_name="우편", character_name="A", result="SUCCESS"))
    client.load_history(date.today())
    self.wait(lambda: win.execution_history.day_records)
    client.delete_history()
    self.wait(lambda: not win.execution_history.day_records)
    self.assertFalse(self.ws.history.records(date.today()))

  def test_bundle_config_and_running_state_over_gui_connection(self):
    win, client = self.connect_gui()
    tab = win.tab.tab_contents["PC01"]
    editor = tab.json_editor
    editor.add_row("PC01", "루틴")
    routines = editor.tables[("PC01", "루틴")]
    routines.setItem(1, 0, QTableWidgetItem("스킬북분해"))
    editor.add_row("PC01", "묶음")
    bundles = editor.tables[("PC01", "묶음")]
    bundles.setItem(0, 0, QTableWidgetItem("정리"))
    bundles.setItem(0, 1, QTableWidgetItem("우편, 스킬북분해"))
    editor.save_json()
    self.wait(lambda: "정리" in self.ws.bundles_by_pc["PC01"])
    sent = []
    def enqueue(event, data, to, callback):
      sent.append(next(name for name in data if name != "character_list"))
      callback()
    self.emit.side_effect = enqueue
    tab.bundle_widgets["정리"].click()
    self.wait(lambda: len(tab.animations) == 2)
    self.assertEqual(sent, ["우편", "스킬북분해"])
    self.assertFalse(tab.bundle_widgets["정리"].isEnabled())

    client.close()
    self.wait(lambda: self.gui.peer is None)
    other, _ = self.connect_gui()
    new_tab = other.tab.tab_contents["PC01"]
    self.assertEqual(new_tab.bundle_widgets["정리"].text(), "정리 (2)")
    self.ws.task_finished("sid", "우편")
    self.ws.task_finished("sid", "스킬북분해")
    self.wait(lambda: new_tab.bundle_widgets["정리"].isEnabled())
    self.assertEqual(sent, ["우편", "스킬북분해"])

  def test_reconnect_does_not_replay_offline_commands_or_stale_state(self):
    win, client = self.connect_gui()
    self.gui.drop_peer()
    self.wait(lambda: not client.ready)
    client.send_command("PC01", "재시작", "button")
    self.ws.disconnect("sid")
    client.timer.start(1)
    self.wait(lambda: client.ready)
    tab = win.tab.tab_contents["PC01"]
    self.assertFalse(tab.is_online)
    self.assertFalse(tab.rowId)
    self.assertIsNone(tab.character_list)
    self.emit.assert_not_called()

  def test_second_gui_cannot_replace_active_connection(self):
    _, first = self.connect_gui()
    second = GuiClient(None, self.port)
    self.addCleanup(second.close)
    second.start()
    self.wait(lambda: second.can_retry)
    self.assertTrue(first.ready)
    self.assertFalse(second.ready)
    self.assertFalse(second.timer.isActive())
    first.request_account("PC01")
    self.wait(lambda: self.emit.called)

  def test_reject_unauthenticated_and_unknown_actions(self):
    with socket.create_connection((GUI_HOST, self.port), timeout=1) as peer:
      peer.sendall(b"invalid\n")
      self.assertEqual(peer.recv(1), b"")
    with self.assertRaises(ValueError):
      self.gui.dispatch(encode("cleanup"))
    with self.assertRaises(ValueError):
      self.gui.dispatch(encode("set_status", "PC99", True))
    self.assertTrue(self.ws.server.started)
    self.assertFalse(self.ws.scheduler.get_jobs("chkStatusSchedule_PC99"))

  def test_failed_attempts_stop_and_allow_manual_reconnect(self):
    self.gui.stop()
    client = GuiClient(None, self.port)
    self.addCleanup(client.close)
    client.on_event = Mock()
    client.start()
    for i in range(1, client.MAX_ATTEMPTS):
      self.wait(lambda: client.timer.isActive())
      self.assertEqual(client.attempts, i)
      client.timer.start(1)
      self.wait(lambda: client.attempts > i)
    self.wait(lambda: client.can_retry)
    self.assertFalse(client.timer.isActive())
    self.gui = GuiServer(self.ws, port=self.port)
    self.gui.start()
    self.addCleanup(self.gui.stop)
    client.start()
    self.wait(lambda: client.ready)
    self.assertFalse(client.can_retry)


if __name__ == "__main__":
  unittest.main()
