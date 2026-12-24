import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QPoint, QTimer, Qt
from PyQt5.QtTest import QSignalSpy, QTest
from PyQt5.QtWidgets import QApplication, QMessageBox

import utils
from shared import ROUTINES
from tab import Tab


class DisplayNameTest(unittest.TestCase):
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
    base = {"x": 10, "y": 20, "xRange": 3, "yRange": 4, "charging": 1}
    self.data = {
      "던전": {
        "격전의섬40레벨": dict(base, subgroup="격전의섬", display_name="40레벨"),
        "파괴된성채40레벨": dict(base, x=30, subgroup="파괴된성채", display_name="40레벨"),
        "기존던전": dict(base, subgroup="던전"),
        "사냥": dict(base, display_name="표시하지 않음"),
      },
      "루틴": {"우편": base},
      "세팅": {"힐ON": dict(base, subgroup="스킬"), "힐OFF": dict(base, subgroup="스킬")},
      "묶음": {"연속실행": {"commands": ["격전의섬40레벨", "우편"]}},
    }
    for pc in ("PC01", "PC02"):
      utils.write_json(self.path / f"{pc}_btn.json", self.data)
    self.container = Tab(2)
    self.addCleanup(self.container.deleteLater)
    self.container.resize(960, 700)
    self.container.show()
    self.app.processEvents()
    self.tabs = self.container.tab_contents
    self.tab = self.tabs["PC01"]
    self.spy = QSignalSpy(self.tab.command_requested)

  def tearDown(self):
    for tab in self.tabs.values():
      tab.stop_all_animations()
    self.container.close()
    self.app.processEvents()

  def test_display_labels_do_not_change_command_identity(self):
    tab = self.tab
    first = tab.button_widgets["격전의섬40레벨"]
    second = tab.button_widgets["파괴된성채40레벨"]
    self.assertEqual(first.text(), "40레벨")
    self.assertEqual(second.text(), "40레벨")
    self.assertIsNot(first, second)
    self.assertIsNot(tab.button_group_widgets["격전의섬40레벨"],
                     tab.button_group_widgets["파괴된성채40레벨"])
    self.assertEqual(tab.button_widgets["기존던전"].text(), "기존던전")
    self.assertEqual(tab.button_widgets["사냥"].text(), "사냥")
    self.assertEqual(tab.button_widgets["우편"].text(), "우편")
    for button in (first, second, tab.button_widgets["사냥"]):
      button.click()
    self.assertEqual(list(self.spy), [
      ["PC01", "격전의섬40레벨", "button"],
      ["PC01", "파괴된성채40레벨", "button"],
      ["PC01", "사냥", "button"],
    ])

  def test_context_menu_uses_full_command_on_all_pcs(self):
    tab = self.tab
    group = tab.button_group_widgets["격전의섬40레벨"]
    button = tab.button_widgets["격전의섬40레벨"]
    other = QSignalSpy(self.tabs["PC02"].command_requested)
    group.menu().popup(group.mapToGlobal(QPoint(0, group.height())))
    self.app.processEvents()
    labels = []

    def choose():
      menu = self.app.activePopupWidget()
      if menu and menu is not group.menu():
        action = menu.actions()[0]
        labels.append(action.text())
        QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(action).center())

    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(lambda: self.app.activePopupWidget() and self.app.activePopupWidget().close())
    timer.start(300)
    QTimer.singleShot(30, choose)
    try:
      button.customContextMenuRequested.emit(QPoint(5, 5))
    finally:
      timer.stop()
      group.menu().close()
    self.assertEqual(labels, ["격전의섬40레벨 실행"])
    self.assertEqual(list(self.spy), [["PC01", "격전의섬40레벨", "all_pcs"]])
    self.assertEqual(list(other), [["PC02", "격전의섬40레벨", "all_pcs"]])

  def test_animation_bundle_and_history_use_full_command(self):
    tab = self.tab
    name = "격전의섬40레벨"
    tab.start_animation(name)
    self.assertFalse(tab.button_widgets[name].isEnabled())
    self.assertTrue(tab.button_widgets["파괴된성채40레벨"].isEnabled())
    self.assertEqual(tab.button_group_widgets[name].text(), "격전의섬 (1)")
    self.assertFalse(tab.bundle_widgets["연속실행"].isEnabled())
    tab.load_buttons()
    self.app.processEvents()
    self.assertEqual(tab.button_widgets[name].text(), "40레벨")
    self.assertFalse(tab.button_widgets[name].isEnabled())
    self.assertEqual(tab.button_group_widgets[name].text(), "격전의섬 (1)")
    tab.stop_animation(name)
    self.assertTrue(tab.bundle_widgets["연속실행"].isEnabled())
    self.assertTrue(tab.button_widgets[name].isEnabled())
    day = tab.activity.day
    self.container.set_account("PC01", {"A": 1})
    record = (1, "PC01", "A", name, "SUCCESS", "", f"{day} 12:00:00")
    tab.activity.set_records(day, [record])
    self.assertIn(name, tab.result_columns)
    self.assertEqual(tab.activity.model.rows, [record])

  def test_editor_roundtrip_move_save_all_and_clear(self):
    editor = self.tab.json_editor
    table = editor.tables[("PC01", "던전")]
    self.assertEqual(table.columnCount(), 8)
    self.assertEqual(table.horizontalHeader().visualIndex(6), 1)
    self.assertEqual(table.horizontalHeader().visualIndex(7), 2)
    self.assertEqual(table.item(0, 7).text(), "40레벨")
    table.item(0, 7).setText("새 표시")
    table.item(0, 1).setText("123")
    table.setCurrentCell(0, 7)
    editor.move_row("PC01", "던전", 1)
    self.assertEqual(table.item(1, 0).text(), "격전의섬40레벨")
    self.assertEqual(table.item(1, 7).text(), "새 표시")
    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
      editor.save_json(all_tabs=True)
    for pc, tab in self.tabs.items():
      config = utils.load_button_json(self.path / f"{pc}_btn.json")["던전"]["격전의섬40레벨"]
      self.assertEqual(config["display_name"], "새 표시")
      self.assertEqual(config["x"], 123)
      self.assertEqual(tab.button_widgets["격전의섬40레벨"].text(), "새 표시")
    table.item(1, 7).setText("")
    editor.save_json()
    config = utils.load_button_json(self.path / "PC01_btn.json")["던전"]["격전의섬40레벨"]
    self.assertNotIn("display_name", config)
    self.assertEqual(self.tab.button_widgets["격전의섬40레벨"].text(), "격전의섬40레벨")
    self.assertEqual(self.tabs["PC02"].button_widgets["격전의섬40레벨"].text(), "새 표시")

  def test_display_name_validation(self):
    with self.assertRaises(ValueError):
      utils.normalize_button_data({"던전": {"A": {"subgroup": "B", "display_name": 1}}})
    normalized = utils.normalize_button_data({"던전": {"A": {"subgroup": "B", "display_name": "  1층  "}}})
    self.assertEqual(normalized["던전"]["A"]["display_name"], "1층")


class ConfiguredDungeonsTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.app = QApplication.instance() or QApplication([])

  def test_dungeon_schedules_use_level_60_commands(self):
    self.assertEqual(ROUTINES, (
      (("모닝", "09"), ("오전 우편", "10"), ("오후 우편", "14"),
       ("저녁 우편", "18"), ("밤 우편", "22")),
      (("파괴된성채60레벨", "13"), ("격전의섬60레벨", "19"))
    ))

  def test_all_eight_pc_configs_and_dropdowns(self):
    groups = {
      "격전의섬": [f"{n}레벨" for n in (40, 50, 55, 60, 70, 78, 80)],
      "파괴된성채": [f"{n}레벨" for n in (40, 50, 55, 60, 70, 78, 80)],
      "크루마탑": [f"{n}층" for n in (1, 2, 3, 4, 5, 6)],
      "안타라스": [f"{n}층" for n in (1, 4)],
      "상아탑": [f"{n}층" for n in (1, 2, 3)],
      "여명의사원": [f"{n}레벨" for n in (40, 50, 55, 60, 70)],
    }
    expected = {group + label for group, labels in groups.items() for label in labels}
    self.assertEqual(len(expected), 30)
    root = Path(__file__).resolve().parents[1]
    for i in range(1, 9):
      with self.subTest(pc=i):
        data = utils.load_button_json(root / "json_files/PC_buttons" / f"PC{i:02d}_btn.json")
        dungeons = data["던전"]
        self.assertEqual({name for name, cfg in dungeons.items()
                          if cfg.get("subgroup") in groups}, expected)
        for group, labels in groups.items():
          for label in labels:
            cfg = dungeons[group + label]
            self.assertEqual(cfg["display_name"], label)
            self.assertEqual(cfg["subgroup"], group)
            for key in ("x", "y", "xRange", "yRange", "charging"):
              self.assertIs(type(cfg[key]), int)
        self.assertFalse({"격전의섬", "파괴된성채", "크루마탑", "안타라스",
                          "상아탑", "여명의사원"} & dungeons.keys())
        self.assertEqual(dungeons["크루마"]["subgroup"], "레이드")

    with patch.object(utils, "load_button_json", return_value=data):
      container = Tab(1)
    self.addCleanup(container.deleteLater)
    tab = container.tab_contents["PC01"]
    for group, labels in groups.items():
      button = tab.button_group_widgets[group + labels[0]]
      self.assertEqual(button.text(), group)
      self.assertEqual([action.defaultWidget().text() for action in button.menu().actions()], labels)



if __name__ == "__main__":
  unittest.main()
