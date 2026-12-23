import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import Qt, QPoint, QTimer
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QMessageBox, QPushButton

import utils
from main import GuiBridge
from server import WebSocketServer
from tab import Tab


def config(subgroup=None):
  data = {"x": 10, "y": 20, "xRange": 5, "yRange": 5, "charging": 1}
  if subgroup is not None:
    data["subgroup"] = subgroup
  return data


class SubgroupTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.app = QApplication.instance() or QApplication([])

  def setUp(self):
    self.temp = tempfile.TemporaryDirectory()
    self.old_cwd = os.getcwd()
    os.chdir(self.temp.name)
    self.path = Path("json_files/PC_buttons")
    self.path.mkdir(parents=True)
    self.data = {
      "던전": {
        "사냥": config(),
        "파티A": config("파티 던전"),
        "일반A": config("일반 던전"),
        "파티B": config("파티 던전")
      },
      "루틴": {"우편": config()},
      "세팅": {
        "힐OFF": config("스킬"),
        "힐ON": config(),
        "귀환": config()
      }
    }
    for pc in ("PC01", "PC02"):
      utils.write_json(self.path / f"{pc}_btn.json", self.data)
    self.container = Tab(tab_count=2)
    self.tabs = self.container.tab_contents
    self.window = Mock(tab=self.container)
    self.ws = WebSocketServer(buttons_by_pc={pc: t.buttonsFromJson for pc, t in self.tabs.items()})
    self.bridge = GuiBridge(self.window, self.ws)
    self.socket = self.ws.sio
    self.socket.emit = Mock()
    for pc, sid in (("PC01", "sid1"), ("PC02", "sid2")):
      self.ws.connect(sid, {"QUERY_STRING": f"computer_id={pc}"})
      self.ws.revAccount(sid, {"캐릭터": 123})
    self.socket.emit.reset_mock()
    self.tab = self.tabs["PC01"]
    self.container.resize(960, 700)
    self.container.show()
    self.app.processEvents()

  def tearDown(self):
    self.ws.cleanup()
    for tab in self.tabs.values():
      tab.stop_all_animations()
    self.container.close()
    self.container.deleteLater()
    self.app.processEvents()
    os.chdir(self.old_cwd)
    self.temp.cleanup()

  def open_subgroup(self, name):
    parent = self.tab.button_group_widgets[name]
    parent.menu().popup(parent.mapToGlobal(QPoint(0, parent.height())))
    self.app.processEvents()
    return parent

  def test_existing_json_and_group_order(self):
    direct = config()
    old = {"던전": {"사냥": direct}}
    self.assertEqual(utils.normalize_button_data(old), old)
    self.assertEqual(utils.normalize_button_data({"던전": [{"name": "사냥", **direct}]}), old)
    grid = self.tab.dungeon_grid_layout
    self.assertEqual([grid.itemAt(i).widget().text() for i in range(grid.count())],
                     ["사냥", "파티 던전", "일반 던전"])
    group = self.tab.button_group_widgets["파티A"]
    self.assertIs(group, self.tab.button_group_widgets["파티B"])
    self.assertEqual([a.defaultWidget().text() for a in group.menu().actions()], ["파티A", "파티B"])
    self.assertNotIn("파티 던전", self.tab.button_widgets)

  def test_click_menu_dispatches_original_command(self):
    group = self.tab.button_group_widgets["파티B"]
    button = self.tab.button_widgets["파티B"]
    opened = []

    def select_button():
      opened.append(button.isVisible())
      QTest.mouseClick(button, Qt.LeftButton)

    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(group.menu().close)
    timer.start(300)
    QTimer.singleShot(30, select_button)
    try:
      QTest.mouseClick(group, Qt.LeftButton)
      self.app.processEvents()
    finally:
      timer.stop()
    self.assertEqual(opened, [True])
    self.socket.emit.assert_called_once_with("button_schedule", {
      "파티B": [10, 20, 5, 5, 1], "character_list": {"캐릭터": 123}
    }, to="sid1")
    self.assertFalse(group.menu().isVisible())
    self.assertFalse(button.isEnabled())
    self.assertTrue(group.isEnabled())
    self.assertEqual(group.text(), "파티 던전 (1)")
    self.tab.stop_animation("파티B")
    self.assertTrue(button.isEnabled())
    self.assertEqual(group.text(), "파티 던전")

  def test_display_name_sends_original_command_and_coordinates(self):
    for pc, tab in self.tabs.items():
      data = utils.load_button_json(self.path / f"{pc}_btn.json")
      data["던전"]["격전의섬40레벨"] = dict(
        config("격전의섬"), display_name="40레벨", x=123, y=456
      )
      utils.write_json(self.path / f"{pc}_btn.json", data)
      tab.load_buttons()
    self.app.processEvents()
    button = self.tab.button_widgets["격전의섬40레벨"]
    self.assertEqual(button.text(), "40레벨")
    button.click()
    self.socket.emit.assert_called_once_with("button_schedule", {
      "격전의섬40레벨": [123, 456, 5, 5, 1], "character_list": {"캐릭터": 123}
    }, to="sid1")
    self.assertEqual(self.tab.button_group_widgets["격전의섬40레벨"].text(), "격전의섬 (1)")

  def test_running_count_and_reload(self):
    self.tab.start_animation("파티A")
    self.tab.start_animation("파티B")
    self.assertEqual(self.tab.button_group_widgets["파티A"].text(), "파티 던전 (2)")
    self.tab.load_buttons()
    self.app.processEvents()
    group = self.tab.button_group_widgets["파티A"]
    self.assertEqual(group.text(), "파티 던전 (2)")
    self.assertFalse(self.tab.button_widgets["파티A"].isEnabled())
    self.tab.stop_animation("파티A")
    self.assertEqual(group.text(), "파티 던전 (1)")
    self.tab.stop_all_animations()
    self.assertEqual(group.text(), "파티 던전")

  def test_on_off_composite_menu(self):
    group = self.open_subgroup("힐OFF")
    self.assertIs(self.tab.button_widgets["힐ON"], self.tab.button_widgets["힐OFF"])
    self.assertEqual(len(group.menu().actions()), 1)
    composite = group.menu().actions()[0].defaultWidget()
    off = next(b for b in composite.findChildren(QPushButton) if b.text() == "OFF")
    QTest.mouseClick(off, Qt.LeftButton)
    self.assertTrue(group.menu().isVisible())
    self.socket.emit.assert_not_called()
    QTest.mouseClick(self.tab.button_widgets["힐ON"], Qt.LeftButton)
    self.socket.emit.assert_called_once_with("button_schedule", {
      "힐OFF": [10, 20, 5, 5, 1], "character_list": {"캐릭터": 123}
    }, to="sid1")
    self.assertFalse(group.menu().isVisible())
    self.assertEqual(group.text(), "스킬 (1)")
    self.tab.stop_animation("힐OFF")
    self.assertEqual(group.text(), "스킬")

  def test_context_menu_runs_all_pcs(self):
    group = self.open_subgroup("파티A")
    button = self.tab.button_widgets["파티A"]

    labels = []

    def select_all():
      menu = self.app.activePopupWidget()
      if menu is None or menu is group.menu():
        return
      labels.append(menu.actions()[0].text())
      QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(menu.actions()[0]).center())

    QTimer.singleShot(30, select_all)
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(lambda: self.app.activePopupWidget() and self.app.activePopupWidget().close())
    timer.start(300)
    try:
      button.customContextMenuRequested.emit(QPoint(5, 5))
    finally:
      timer.stop()
    self.assertEqual(labels, ["파티A 실행"])
    self.assertEqual(self.socket.emit.call_count, 2)
    self.assertEqual([c.kwargs["to"] for c in self.socket.emit.call_args_list], ["sid1", "sid2"])
    self.assertEqual(self.tab.button_group_widgets["파티A"].text(), "파티 던전 (1)")
    self.assertEqual(self.tabs["PC02"].button_group_widgets["파티A"].text(), "파티 던전 (1)")

  def test_editor_save_move_all_tabs_and_clear(self):
    editor = self.tab.json_editor
    table = editor.tables[("PC01", "던전")]
    self.assertEqual(table.columnCount(), 8)
    self.assertEqual(table.horizontalHeader().visualIndex(6), 1)
    self.assertEqual(table.horizontalHeader().visualIndex(7), 2)
    table.item(0, 6).setText("일반 던전")
    table.setCurrentCell(0, 6)
    editor.move_row("PC01", "던전", 1)
    self.assertEqual(table.item(1, 0).text(), "사냥")
    self.assertEqual(table.item(1, 6).text(), "일반 던전")
    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
      editor.save_json(all_tabs=True)
    for pc, tab in self.tabs.items():
      saved = utils.load_button_json(self.path / f"{pc}_btn.json")
      self.assertEqual(saved["던전"]["사냥"]["subgroup"], "일반 던전")
      self.assertEqual(self.ws.buttons_by_pc[pc]["사냥"], saved["던전"]["사냥"])
      self.assertIs(tab.button_group_widgets["사냥"], tab.button_group_widgets["일반A"])
    table.item(1, 6).setText("")
    editor.save_json()
    self.assertNotIn("subgroup", utils.load_button_json(self.path / "PC01_btn.json")["던전"]["사냥"])
    self.assertNotIn("사냥", self.tab.button_group_widgets)
    self.assertIn("사냥", self.tabs["PC02"].button_group_widgets)

  def test_conflicting_on_off_subgroups_rejected(self):
    with self.assertRaises(ValueError):
      utils.normalize_button_data({"세팅": {"힐ON": config("A"), "힐OFF": config("B")}})
    with self.assertRaises(ValueError):
      utils.normalize_button_data({"세팅": {"힐ON": config(123)}})
    editor = self.tab.json_editor
    table = editor.tables[("PC01", "세팅")]
    table.item(1, 6).setText("다른 그룹")
    with patch.object(QMessageBox, "warning") as warning:
      editor.save_json()
      warning.assert_called_once()
    self.assertEqual(utils.load_button_json(self.path / "PC01_btn.json"), self.data)


if __name__ == "__main__":
  unittest.main()
