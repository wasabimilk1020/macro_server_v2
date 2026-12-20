import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import gevent
from PyQt5.QtCore import QPoint, Qt, QTimer
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QMessageBox, QTableWidgetItem

import utils
from gui_main import MainWindow
from main import GuiBridge
from server import WebSocketServer


class BundleTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.app = QApplication.instance() or QApplication([])

  def setUp(self):
    temp = tempfile.TemporaryDirectory()
    self.addCleanup(temp.cleanup)
    self.addCleanup(os.chdir, os.getcwd())
    os.chdir(temp.name)
    self.path = Path("json_files/PC_buttons")
    self.path.mkdir(parents=True)
    self.data = {
      "던전": {},
      "루틴": {
        "우편": {"x": 10, "y": 20, "xRange": 3, "yRange": 4, "charging": 0},
        "스킬북분해": {"x": 30, "y": 40, "xRange": 5, "yRange": 6, "charging": 0, "subgroup": "분해"},
        "아이템분해": {"x": 50, "y": 60, "xRange": 7, "yRange": 8, "charging": 0},
      },
      "세팅": {"CODE": {}, "힐ON": {}, "힐OFF": {}},
      "묶음": {"일괄 정리": {"commands": ["우편", "스킬북분해", "아이템분해"]}},
    }
    for i in range(1, 9):
      utils.write_json(self.path / f"PC{i:02d}_btn.json", self.data)
    self.window = MainWindow()
    self.addCleanup(self.window.deleteLater)
    self.tabs = self.window.tab.tab_contents
    self.ws = WebSocketServer(buttons_by_pc={pc: t.buttonsFromJson for pc, t in self.tabs.items()})
    self.addCleanup(self.ws.cleanup)
    self.bridge = GuiBridge(self.window, self.ws)
    self.ws.alerts = False
    self.tab = self.tabs["PC01"]
    self.sent = []
    self.emit = self.ws.sio.emit = Mock(side_effect=self.record_emit)
    for i in (1, 2):
      self.ws.connect(f"sid{i}", {"QUERY_STRING": f"computer_id=PC{i:02d}"})
      self.ws.revAccount(f"sid{i}", {"A": i * 10, "B": i * 10 + 1})
    self.tab.rowId["B"].setCheckState(0, Qt.Unchecked)
    self.sent.clear()
    self.emit.reset_mock()

  def record_emit(self, event, data, to, callback=None):
    if event == "button_schedule":
      name = next(key for key in data if key != "character_list")
      self.sent.append((to, name, data["character_list"], data[name]))
    if callback:
      callback()

  def test_legacy_morning_migration_and_scheduled_dispatch(self):
    old = {"x": 33, "y": 10, "xRange": 30, "yRange": 30, "charging": 4}
    daily = dict(old, charging=7)
    first = {
      **self.data,
      "루틴": {"모닝": old, **self.data["루틴"]},
      "묶음": {**self.data["묶음"], "아침 정리": {"commands": ["모닝", "우편"]}},
    }
    second = {
      **self.data,
      "루틴": {"모닝": old, "데일리": daily, **self.data["루틴"]},
      "묶음": {"아침 정리": {"commands": ["데일리", "모닝", "우편"]}},
    }
    for pc, data in (("PC01", first), ("PC02", second)):
      path = self.path / f"{pc}_btn.json"
      utils.write_json(path, data)
      tab = self.tabs[pc]
      tab.load_buttons()
      normalized = tab.buttonsFromJson
      self.assertEqual(utils.load_json(path), data)
      self.assertEqual(utils.normalize_button_data(normalized), normalized)
      self.assertNotIn("모닝", tab.button_widgets)
      self.assertIn("모닝", tab.bundle_widgets)
      self.assertEqual(normalized["묶음"]["모닝"]["commands"], ["데일리", "혈맹", "상점"])
      self.assertEqual([n in tab.result_columns for n in ("데일리", "혈맹", "상점")], [True, True, True])
      self.assertEqual(normalized["루틴"]["데일리"]["charging"], 4 if pc == "PC01" else 7)
    for pc in ("PC01", "PC02"):
      self.assertEqual(self.tabs[pc].buttonsFromJson["묶음"]["아침 정리"]["commands"],
                       ["데일리", "혈맹", "상점", "우편"])
    self.ws.set_time()
    job, = [job for job in self.ws.scheduler.get_jobs("routine") if job.at_time.hour == 9]
    job.run()
    self.assertEqual([(pc, name, data[4]) for pc, name, _, data in self.sent], [
      ("sid1", "데일리", 4), ("sid1", "혈맹", 4), ("sid1", "상점", 4),
      ("sid2", "데일리", 7), ("sid2", "혈맹", 4), ("sid2", "상점", 4),
    ])

  def test_click_sends_in_order_and_keeps_history_separate(self):
    button = self.tab.bundle_widgets["일괄 정리"]
    self.assertTrue(button.isEnabled())
    self.assertEqual(button.toolTip(), "우편 → 스킬북분해 → 아이템분해")
    button.click()
    self.assertEqual(self.sent, [
      ("sid1", "우편", {"A": 10}, [10, 20, 3, 4, 0]),
      ("sid1", "스킬북분해", {"A": 10}, [30, 40, 5, 6, 0]),
      ("sid1", "아이템분해", {"A": 10}, [50, 60, 7, 8, 0]),
    ])
    self.assertEqual(button.text(), "일괄 정리 (3)")
    self.assertFalse(button.isEnabled())
    self.assertNotIn("일괄 정리", self.ws.buttons_by_pc["PC01"])
    self.assertEqual(self.ws.running["PC01"], {"우편", "스킬북분해", "아이템분해"})
    self.assertFalse(self.ws.send_command("PC01", "일괄 정리"))
    self.assertEqual(len(self.sent), 3)

    for name, result in (("우편", "ROUTINE_FAILED"), ("스킬북분해", "SUCCESS"), ("아이템분해", "SUCCESS")):
      self.ws.execution_result("sid1", {
        "button_name": name, "character_name": "A", "result": result, "message": "결과"
      })
      self.ws.task_finished("sid1", name)
    self.assertTrue(button.isEnabled())
    self.assertEqual(button.text(), "일괄 정리")
    records = self.ws.history.records(date.today())
    self.assertEqual({(r[3], r[4]) for r in records}, {
      ("우편", "ROUTINE_FAILED"), ("스킬북분해", "SUCCESS"), ("아이템분해", "SUCCESS")
    })
    self.window.execution_history.refresh()
    table = self.window.execution_history.table
    self.assertNotIn("일괄 정리", [table.item(i, 0).text() for i in range(table.rowCount())])

  def test_queue_ack_not_execution_completion(self):
    order = []

    def delayed_ack(event, data, to, callback=None):
      name = next(key for key in data if key != "character_list")
      order.append(("send", name))
      def ack():
        order.append(("ack", name))
        callback()
      gevent.spawn_later(0.01, ack)

    self.emit.side_effect = delayed_ack
    self.tab.bundle_widgets["일괄 정리"].click()
    self.assertEqual(order, [
      ("send", "우편"), ("ack", "우편"),
      ("send", "스킬북분해"), ("ack", "스킬북분해"),
      ("send", "아이템분해"), ("ack", "아이템분해"),
    ])
    self.assertEqual(len(self.ws.running["PC01"]), 3)

  def test_missing_ack_stops_transmission_without_replay(self):
    self.emit.side_effect = lambda *args, **kwargs: None
    with patch("server.Event") as event:
      event.return_value.wait.return_value = False
      with self.assertLogs(level="WARNING"):
        self.assertFalse(self.ws.send_command("PC01", "일괄 정리"))
    self.emit.assert_called_once()
    self.assertEqual(self.ws.running["PC01"], {"우편"})

  def test_context_menu_uses_each_pcs_configuration(self):
    second = self.tabs["PC02"]
    updated = {**self.data, "묶음": {"일괄 정리": {"commands": ["아이템분해", "우편"]}}}
    utils.write_json(self.path / "PC02_btn.json", updated)
    second.load_buttons()
    # One PC has an individual button with the same name, not a bundle.
    third = self.tabs["PC03"]
    updated = {**self.data, "묶음": {}, "루틴": {**self.data["루틴"], "일괄 정리": self.data["루틴"]["우편"]}}
    utils.write_json(self.path / "PC03_btn.json", updated)
    third.load_buttons()
    with patch.object(third, "send_command_to_client") as individual:
      self.window.show()
      self.app.processEvents()

      def select_all():
        menu = self.app.activePopupWidget()
        if menu:
          QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(menu.actions()[0]).center())

      QTimer.singleShot(30, select_all)
      timer = QTimer()
      timer.setSingleShot(True)
      timer.timeout.connect(lambda: self.app.activePopupWidget() and self.app.activePopupWidget().close())
      timer.start(300)
      try:
        self.tab.bundle_widgets["일괄 정리"].customContextMenuRequested.emit(QPoint(5, 5))
      finally:
        timer.stop()
      individual.assert_not_called()
    self.assertEqual([(sid, name) for sid, name, _, _ in self.sent], [
      ("sid1", "우편"), ("sid1", "스킬북분해"), ("sid1", "아이템분해"),
      ("sid2", "아이템분해"), ("sid2", "우편"),
    ])

  def test_editor_save_reload_and_all_tabs(self):
    editor = self.tab.json_editor
    table = editor.tables[("PC01", "묶음")]
    editor.add_row("PC01", "묶음")
    table.setItem(1, 0, QTableWidgetItem("분해 정리"))
    table.setItem(1, 1, QTableWidgetItem("아이템분해, 스킬북분해"))
    editor.save_json()
    self.assertIn("분해 정리", self.tab.bundle_widgets)
    self.assertNotIn("분해 정리", self.tabs["PC02"].bundle_widgets)
    self.assertEqual(self.ws.bundles_by_pc["PC01"]["분해 정리"], ("아이템분해", "스킬북분해"))
    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
      editor.save_json(all_tabs=True)
    self.assertIn("분해 정리", self.tabs["PC02"].bundle_widgets)
    table.setCurrentCell(1, 0)
    editor.delete_row("PC01", "묶음")
    editor.save_json()
    self.assertNotIn("분해 정리", self.tab.bundle_widgets)
    self.assertNotIn("분해 정리", self.ws.bundles_by_pc["PC01"])
    self.assertIn("분해 정리", self.tabs["PC02"].bundle_widgets)

  def test_invalid_configuration(self):
    for members in (["우편"], ["우편", "없는버튼"], ["우편", "일괄 정리"],
                    ["우편", "우편"], ["우편", "CODE"], ["힐ON", "힐OFF"], "우편"):
      with self.subTest(members=members), self.assertRaises(ValueError):
        utils.normalize_button_data({**self.data, "묶음": {"일괄 정리": {"commands": members}}})
    editor = self.tab.json_editor
    table = editor.tables[("PC01", "묶음")]
    table.item(0, 1).setText("우편, 없는버튼")
    with patch.object(QMessageBox, "warning") as warning:
      editor.save_json()
      warning.assert_called_once()
    self.assertEqual(utils.load_button_json(self.path / "PC01_btn.json"), self.data)

  def test_no_selection_and_offline(self):
    self.tab.rowId["A"].setCheckState(0, Qt.Unchecked)
    self.tab.bundle_widgets["일괄 정리"].click()
    self.emit.assert_not_called()
    self.assertFalse(self.tab.animations)
    self.ws.disconnect("sid1")
    self.tab.bundle_widgets["일괄 정리"].click()
    self.emit.assert_not_called()
    self.assertFalse(self.tab.animations)


if __name__ == "__main__":
  unittest.main()
