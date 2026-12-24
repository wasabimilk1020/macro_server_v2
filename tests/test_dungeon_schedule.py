import os
import tempfile
import unittest
from datetime import date
from unittest.mock import Mock, patch
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication

from shared import (
  DUNGEON_DEFAULTS, ROUTINES, dungeon_options, load_dungeon_schedule,
  save_dungeon_schedule
)
from schedule_table import ScheduleTable
from gui_client import GuiClient
from gui_main import MainWindow
from main import GuiBridge


CASTLE = "파괴된성채"
ISLAND = "격전의섬"


def configs():
  return {
    CASTLE + "60레벨": {"subgroup": CASTLE, "display_name": "60레벨", "x": 15},
    CASTLE + "70레벨": {"subgroup": CASTLE, "display_name": "70레벨", "x": 20},
    ISLAND + "60레벨": {"subgroup": ISLAND, "display_name": "60레벨"},
    ISLAND + "78레벨": {"subgroup": ISLAND, "display_name": "78레벨"},
    "파괴된성채66레벨": {"subgroup": CASTLE, "display_name": "55레벨"},
    "크루마탑1층": {"subgroup": "크루마탑", "display_name": "1층"},
  }


class DungeonScheduleTest(unittest.TestCase):
  def test_common_options_use_actual_command_and_display_name(self):
    second = configs()
    del second[ISLAND + "78레벨"]
    second[CASTLE + "70레벨"]["x"] = 99
    options = dungeon_options({"PC01": configs(), "PC02": second})
    self.assertEqual(options[CASTLE], {
      CASTLE + "60레벨": "60레벨", CASTLE + "70레벨": "70레벨",
      "파괴된성채66레벨": "55레벨"
    })
    self.assertEqual(options[ISLAND], {ISLAND + "60레벨": "60레벨"})
    self.assertEqual(dungeon_options({}), {CASTLE: {}, ISLAND: {}})

  def test_missing_or_corrupt_settings_default_to_60(self):
    with tempfile.TemporaryDirectory() as tmp:
      path = Path(tmp) / "dungeon_schedule.json"
      self.assertEqual(load_dungeon_schedule(path), DUNGEON_DEFAULTS)
      path.write_text("invalid", encoding="utf-8")
      with self.assertLogs(level="WARNING"):
        self.assertEqual(load_dungeon_schedule(path), DUNGEON_DEFAULTS)

  def test_settings_survive_restart(self):
    with tempfile.TemporaryDirectory() as tmp:
      path = Path(tmp) / "dungeon_schedule.json"
      selected = dict(DUNGEON_DEFAULTS, **{CASTLE: CASTLE + "70레벨"})
      save_dungeon_schedule(path, selected)
      self.assertEqual(load_dungeon_schedule(path), selected)
      self.assertEqual(list(Path(tmp).iterdir()), [path])


class DungeonScheduleWidgetTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.app = QApplication.instance() or QApplication([])

  def setUp(self):
    self.widget = ScheduleTable()
    self.addCleanup(self.widget.deleteLater)
    self.widget.set_headers([[title for title, _ in group] for group in ROUTINES])
    self.options = dungeon_options({"PC01": configs()})
    self.selected = DUNGEON_DEFAULTS.copy()
    self.requests = []
    self.widget.dungeon_requested.connect(lambda *args: self.requests.append(args))

  def test_show_selection_and_emit_actual_command_without_changing_time(self):
    self.widget.set_dungeons({"options": self.options, "selected": self.selected})
    combo = self.widget.combos[CASTLE]
    self.assertEqual(combo.currentText(), "60레벨")
    self.assertEqual(self.requests, [])
    self.widget.set_time([["09:15"], ["13:25", "19:30"]])
    combo.setCurrentIndex(combo.findText("55레벨"))
    self.assertEqual(self.requests, [(CASTLE, CASTLE + "66레벨")])
    self.assertEqual(self.widget.tables[1].item(0, 0).text(), "13:25")
    self.selected[CASTLE] = CASTLE + "66레벨"
    self.widget.set_dungeons({"options": self.options, "selected": self.selected})
    self.widget.set_time([])
    self.assertIsNone(self.widget.tables[1].item(0, 0))
    self.assertEqual(combo.currentData(), CASTLE + "66레벨")
    self.assertEqual(len(self.requests), 1)

  def test_bridge_restores_and_updates_history_without_losing_past_results(self):
    with patch("utils.load_button_json", return_value={"던전": configs(), "루틴": {}, "세팅": {}}):
      window = MainWindow()
    self.addCleanup(window.deleteLater)
    server = Mock(spec=GuiClient)
    bridge = GuiBridge(window, server)
    selected = dict(self.selected, **{CASTLE: CASTLE + "70레벨"})
    state = {
      "online": ["PC01"], "accounts": {"PC01": {"A": 1}},
      "selected": {"PC01": ["A"]}, "status": {}, "running": {},
      "times": [["09:15"], ["13:25", "19:30"]],
      "dungeon_schedule": {"options": self.options, "selected": selected}
    }
    bridge.restore(state)
    combo = window.schedule_table.combos[CASTLE]
    self.assertEqual(combo.currentText(), "70레벨")
    server.set_dungeon_schedule.assert_not_called()
    tab = window.tab.tab_contents["PC01"]
    self.assertIn(CASTLE + "70레벨", tab.result_columns)
    self.assertNotIn(CASTLE + "60레벨", tab.result_columns)
    record = (1, "PC01", "A", CASTLE + "60레벨", "SUCCESS", "", str(date.today()) + " 13:30:00")
    tab.activity.set_records(date.today(), [record])
    self.assertIn(CASTLE + "60레벨", tab.result_columns)
    combo.setCurrentIndex(combo.findText("60레벨"))
    server.set_dungeon_schedule.assert_called_once_with(CASTLE, CASTLE + "60레벨")
    bridge.notify("dungeon_schedule", {"options": self.options, "selected": self.selected})
    self.assertEqual(combo.currentText(), "60레벨")
    self.assertIn(CASTLE + "60레벨", tab.result_columns)
    self.assertNotIn(CASTLE + "70레벨", tab.result_columns)
    self.assertEqual(tab.activity.records, [record])
    self.assertEqual(window.schedule_table.tables[1].item(0, 0).text(), "13:25")

  def test_unavailable_selection_is_not_silently_replaced(self):
    del self.options[CASTLE][CASTLE + "60레벨"]
    self.widget.set_dungeons({"options": self.options, "selected": self.selected})
    combo = self.widget.combos[CASTLE]
    self.assertEqual(combo.currentIndex(), -1)
    self.assertTrue(combo.isEnabled())
    self.assertEqual(self.requests, [])
    self.options[CASTLE].clear()
    self.widget.set_dungeons({"options": self.options, "selected": self.selected})
    self.assertFalse(combo.isEnabled())


if __name__ == "__main__":
  unittest.main()
