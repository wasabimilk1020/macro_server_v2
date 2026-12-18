import os
import tempfile
import unittest
from datetime import date
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QInputDialog, QMessageBox

import utils
from gui_main import MainWindow
from main import GuiBridge
from server import WebSocketServer


class GuiBridgeTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.app = QApplication.instance() or QApplication([])

  def setUp(self):
    tmp = tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    self.addCleanup(os.chdir, os.getcwd())
    os.chdir(tmp.name)
    os.makedirs("json_files/PC_buttons")
    config = {"x": 10, "y": 20, "xRange": 3, "yRange": 4, "charging": 5}
    groups = {"던전": {}, "루틴": {"우편": config}, "세팅": {}}
    for i in range(1, 9):
      utils.write_json(f"json_files/PC_buttons/PC{i:02d}_btn.json", groups)
    self.win = MainWindow()
    self.addCleanup(self.win.deleteLater)
    self.assertFalse(os.path.exists("diamond.db"))
    self.assertFalse(os.path.exists("execution_history.db"))
    tabs = self.win.tab.tab_contents
    self.tab = tabs["PC01"]
    self.ws = WebSocketServer(buttons_by_pc={pc: t.buttonsFromJson for pc, t in tabs.items()})
    self.addCleanup(self.ws.cleanup)
    self.bridge = GuiBridge(self.win, self.ws)
    self.ws.sio.emit = Mock()
    self.ws.connect("sid", {"QUERY_STRING": "computer_id=PC01"})
    self.ws.revAccount("sid", {"A": 11, "B": 12})
    self.ws.sio.emit.reset_mock()

  def test_schedule_button_and_editor_updates(self):
    self.win.schedule_set_btn.click()
    table = self.win.schedule_table.tables[0]
    job = self.ws.scheduler.get_jobs("routine")[0]
    self.assertEqual(table.item(0, 1).text(), job.at_time.strftime("%H:%M"))
    self.tab.header_item.setCheckState(0, Qt.Unchecked)
    job.run()
    self.ws.sio.emit.assert_not_called()
    self.tab.rowId["B"].setCheckState(0, Qt.Checked)
    editor = self.tab.json_editor
    editor.tables[("PC01", "루틴")].item(0, 1).setText("66")
    editor.save_json()
    job.run()
    self.ws.sio.emit.assert_called_once_with("button_schedule", {
      "우편": [66, 20, 3, 4, 5], "character_list": {"B": 12}
    }, to="sid")
    self.tab.reset_status_and_log()
    self.assertEqual(self.ws.selected_by_pc["PC01"], ("A", "B"))

  def test_history_refresh_and_confirmed_delete(self):
    history = self.win.execution_history
    self.ws.execution_result("sid", dict(button_name="우편", character_name="A", result="SUCCESS"))
    history.refresh_btn.click()
    self.assertEqual(history.table.item(0, 1).text(), "1/2")
    with patch.object(QMessageBox, "question", side_effect=[QMessageBox.No, QMessageBox.Yes]):
      history.delete_btn.click()
      self.assertEqual(len(self.ws.history.records(date.today())), 1)
      history.delete_btn.click()
    self.assertFalse(self.ws.history.records(date.today()))
    self.assertEqual(history.table.item(0, 1).text(), "-")

  def test_diamond_updates_and_server_selection(self):
    view = self.win.diamond_status
    self.ws.get_diamond("sid", ["1,000", "A"])
    self.assertEqual(view.total_label.text(), "총 다이아: 1,000")
    view.view_combo.setCurrentIndex(3)
    view.table.setCurrentCell(0, 0)
    with patch.object(QInputDialog, "getText", return_value=("게임서버", True)):
      view.server_btn.click()
    self.ws.get_diamond("sid", [55, "A"])
    self.assertEqual(view.table.item(0, 2).text(), "게임서버")
    self.assertEqual(self.ws.diamonds.records()[0][2:4], ("게임서버", 55))
    self.assertEqual(view.total_label.text(), "총 다이아: 55")

  def test_status_schedule_survives_account_refresh(self):
    self.tab.run_btn.click()
    when = self.tab.next_status_label.text()
    self.assertTrue(when)
    self.assertEqual(self.tab.header_item.text(2), "")
    self.assertEqual(self.tab.header_item.text(3), "")
    self.ws.disconnect("sid")
    self.ws.connect("new", {"QUERY_STRING": "computer_id=PC01"})
    self.ws.revAccount("new", {"B": 14})
    self.assertEqual(self.tab.next_status_label.text(), when)
    self.assertEqual(self.ws.selected_by_pc["PC01"], ("B",))
    self.assertEqual(len(self.ws.scheduler.get_jobs("chkStatusSchedule_PC01")), 1)
    self.tab.run_btn.click()
    self.assertFalse(self.ws.scheduler.get_jobs("chkStatusSchedule_PC01"))


if __name__ == "__main__":
  unittest.main()
