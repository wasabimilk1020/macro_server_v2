import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QPoint
from PyQt5.QtTest import QSignalSpy
from PyQt5.QtWidgets import QApplication, QCheckBox, QPushButton

import utils
from tab import Tab


class RareConditionsTest(unittest.TestCase):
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
    config = {"x": 1, "y": 2, "xRange": 3, "yRange": 4, "charging": 0}
    for pc, mask in (("PC01", 1), ("PC02", 2)):
      utils.write_json(self.path / f"{pc}_btn.json", {
        "던전": {}, "루틴": {"우편": config}, "세팅": {
          utils.RARE_ON: dict(config, charging=mask), utils.RARE_OFF: config,
          "고급분해ON": config, "고급분해OFF": config
        }
      })
    self.container = Tab(tab_count=2)
    self.addCleanup(self.container.deleteLater)
    self.first = self.container.tab_contents["PC01"]
    self.second = self.container.tab_contents["PC02"]
    self.button = self.first.button_widgets[utils.RARE_ON]

  def saved(self, pc):
    return utils.load_json(self.path / f"{pc}_btn.json")

  def choose(self, selected, scope):
    def dialog_choice(dialog):
      for i, check in enumerate(dialog.findChildren(QCheckBox), 1):
        check.setChecked(i in selected)
      buttons = {b.text(): b for b in dialog.findChildren(QPushButton)}
      if scope is None:
        self.assertFalse(buttons["현재 PC 저장"].isEnabled())
        self.assertFalse(buttons["전체 PC 저장"].isEnabled())
        return 0
      buttons[scope].click()
      return dialog.result()

    with patch("tab.QMenu.exec_", lambda menu, point: menu.actions()[1]), \
         patch("tab.QDialog.exec_", dialog_choice):
      self.button.customContextMenuRequested.emit(QPoint())

  def test_current_save_preserves_other_pcs_and_unsaved_editor_changes(self):
    table = self.first.json_editor.tables[("PC01", "루틴")]
    table.item(0, 1).setText("99")
    updated = QSignalSpy(self.first.buttons_changed)
    commands = QSignalSpy(self.first.command_requested)
    self.choose([1, 3], "현재 PC 저장")
    self.assertEqual(self.first.rare_mask(), 5)
    self.assertEqual(self.second.rare_mask(), 2)
    self.assertEqual(self.saved("PC01")["세팅"][utils.RARE_ON]["charging"], 5)
    self.assertEqual(self.saved("PC02")["세팅"][utils.RARE_ON]["charging"], 2)
    self.assertEqual(self.saved("PC01")["루틴"]["우편"]["x"], 1)
    self.assertEqual(table.item(0, 1).text(), "99")
    self.assertIn("red", self.first.json_editor.save_button.styleSheet())
    rare_table = self.first.json_editor.tables[("PC01", "세팅")]
    self.assertEqual(rare_table.item(0, 5).text(), "5")
    self.assertIs(self.button, self.first.button_widgets[utils.RARE_ON])
    self.assertIn("1, 3", self.button.toolTip())
    self.assertEqual(len(updated), 1)
    self.assertEqual(updated[0][1]["세팅"][utils.RARE_ON]["charging"], 5)
    self.assertEqual(len(commands), 0)

  def test_all_save_and_existing_all_pc_execution(self):
    first = QSignalSpy(self.first.command_requested)
    second = QSignalSpy(self.second.command_requested)
    self.choose([3], "전체 PC 저장")
    for pc, tab in (("PC01", self.first), ("PC02", self.second)):
      self.assertEqual(tab.rare_mask(), 4)
      self.assertEqual(self.saved(pc)["세팅"][utils.RARE_ON]["charging"], 4)
      self.assertEqual(self.saved(pc)["세팅"][utils.RARE_OFF]["charging"], 0)
    self.assertEqual(len(first) + len(second), 0)
    with patch("tab.QMenu.exec_", lambda menu, point: menu.actions()[0]):
      self.button.customContextMenuRequested.emit(QPoint())
    self.assertEqual(first[0], ["PC01", utils.RARE_ON, "all_pcs"])
    self.assertEqual(second[0], ["PC02", utils.RARE_ON, "all_pcs"])
    off = next(b for b in self.button.parentWidget().findChildren(QPushButton) if b.text() == "OFF")
    off.click()
    self.button.click()
    self.assertEqual(first[1], ["PC01", utils.RARE_OFF, "button"])
    self.assertEqual(self.first.rare_mask(), 4)
    self.choose([2], "현재 PC 저장")
    self.assertEqual(self.first.rare_mask(), 2)
    self.assertEqual(self.second.rare_mask(), 4)

  def test_no_selection_cannot_save_and_cancel_does_not_change_value(self):
    self.choose([], None)
    self.assertEqual(self.first.rare_mask(), 1)
    self.assertEqual(self.saved("PC01")["세팅"][utils.RARE_ON]["charging"], 1)

  def test_legacy_mask_and_invalid_values(self):
    data = {"세팅": {utils.RARE_ON: {"charging": 0}, utils.RARE_OFF: {"charging": 7}}}
    normalized = utils.normalize_button_data(data)
    self.assertEqual(normalized["세팅"][utils.RARE_ON]["charging"], 1)
    self.assertEqual(normalized["세팅"][utils.RARE_OFF]["charging"], 0)
    for value in (0, -1, 8, True, "1"):
      with self.subTest(value=value), self.assertRaises(ValueError):
        utils.rare_condition_mask(value)

  def test_json_editor_save_and_reload(self):
    table = self.first.json_editor.tables[("PC01", "세팅")]
    table.item(0, 5).setText("7")
    self.first.json_editor.save_json()
    self.assertEqual(self.first.rare_mask(), 7)
    self.assertEqual(self.saved("PC01")["세팅"][utils.RARE_ON]["charging"], 7)
    table.item(0, 5).setText("0")
    with patch("json_editor.QMessageBox.warning") as warning:
      self.first.json_editor.save_json()
    warning.assert_called_once()
    self.assertEqual(self.saved("PC01")["세팅"][utils.RARE_ON]["charging"], 7)

  def test_server_dispatch_preserves_existing_payload_and_per_pc_values(self):
    try:
      from server import WebSocketServer
    except ModuleNotFoundError as e:
      if e.name not in ("gevent", "socketio", "schedule"):
        raise
      self.skipTest(f"서버 테스트 의존성 없음: {e.name}")
    tabs = self.container.tab_contents
    server = WebSocketServer(buttons_by_pc={pc: tab.buttonsFromJson for pc, tab in tabs.items()})
    self.addCleanup(server.cleanup)
    emit = server.sio.emit = Mock()
    for pc, tab in tabs.items():
      tab.buttons_changed.connect(server.set_buttons)
      tab.command_requested.connect(server.send_command)
      server.connect(pc, {"QUERY_STRING": f"computer_id={pc}"})
      server.revAccount(pc, {"A": 1})
    emit.reset_mock()
    self.choose([1, 3], "현재 PC 저장")
    with patch("tab.QMenu.exec_", lambda menu, point: menu.actions()[0]):
      self.button.customContextMenuRequested.emit(QPoint())
    self.assertEqual(emit.call_args_list, [
      call("button_schedule", {utils.RARE_ON: [1, 2, 3, 4, 5], "character_list": {"A": 1}}, to="PC01"),
      call("button_schedule", {utils.RARE_ON: [1, 2, 3, 4, 2], "character_list": {"A": 1}}, to="PC02")
    ])
    emit.reset_mock()
    off = next(b for b in self.button.parentWidget().findChildren(QPushButton) if b.text() == "OFF")
    off.click()
    self.button.click()
    emit.assert_called_once_with("button_schedule", {
      utils.RARE_OFF: [1, 2, 3, 4, 0], "character_list": {"A": 1}
    }, to="PC01")


if __name__ == "__main__":
  unittest.main()
