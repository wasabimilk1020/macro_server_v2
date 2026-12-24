import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtWidgets import QApplication

from gui_client import GuiClient
from gui_main import MainWindow
from main import GuiBridge
from shared import DUNGEON_DEFAULTS


class ToggleColorsTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.app = QApplication.instance() or QApplication([])

  def setUp(self):
    groups = {"던전": {}, "루틴": {"우편": {}}, "세팅": {}}
    with patch("utils.load_button_json", return_value=groups):
      self.window = MainWindow()
    self.addCleanup(self.window.deleteLater)
    self.server = Mock(spec=GuiClient)
    self.bridge = GuiBridge(self.window, self.server)
    self.tab = self.window.tab.tab_contents["PC01"]
    self.other = self.window.tab.tab_contents["PC02"]
    self.alert = self.window.execution_history.alert_btn

  def assert_color(self, button, enabled):
    color = "#278447" if enabled else "#c43d3d"
    self.assertIn(f"background-color: {color};", button.styleSheet())

  def test_initial_and_restored_states(self):
    self.assert_color(self.tab.run_btn, False)
    self.assert_color(self.alert, True)
    self.bridge.restore({
      "alerts": False, "online": [], "accounts": {}, "selected": {},
      "status": {"PC01": ("12:00", "status_check_button")}, "running": {},
      "times": [], "dungeon_schedule": {"options": {}, "selected": DUNGEON_DEFAULTS}
    })
    self.assert_color(self.tab.run_btn, True)
    self.assert_color(self.other.run_btn, False)
    self.assert_color(self.alert, False)
    self.server.set_status.assert_not_called()
    self.server.set_alerts.assert_not_called()

  def test_color_changes_only_on_server_state(self):
    self.tab.run_btn.click()
    self.server.set_status.assert_called_once_with("PC01", True)
    self.assert_color(self.tab.run_btn, False)
    self.assertEqual(self.tab.run_btn.text(), "OFF")
    self.bridge.notify("status_schedule", "PC01", "12:00", "status_check_button")
    self.assert_color(self.tab.run_btn, True)
    self.assertEqual(self.tab.run_btn.text(), "ON")
    self.assert_color(self.other.run_btn, False)
    self.tab.run_btn.click()
    self.assert_color(self.tab.run_btn, True)
    self.bridge.notify("status_schedule", "PC01", None, None)
    self.assert_color(self.tab.run_btn, False)
    self.assertEqual(self.tab.run_btn.text(), "OFF")
    self.assertEqual(self.server.set_status.call_count, 2)

    self.alert.click()
    self.server.set_alerts.assert_called_once_with(False)
    self.assert_color(self.alert, True)
    self.bridge.notify("alerts", False)
    self.assert_color(self.alert, False)
    self.assertEqual(self.alert.text(), "알림 OFF")
    self.alert.click()
    self.assert_color(self.alert, False)
    self.bridge.notify("alerts", True)
    self.assert_color(self.alert, True)
    self.assertEqual(self.alert.text(), "알림 ON")
    self.assertEqual(self.server.set_alerts.call_count, 2)

  def test_status_animation_preserves_confirmed_background(self):
    self.bridge.notify("status_schedule", "PC01", "12:00", "status_check_button")
    self.bridge.notify("command_sent", "status_check_button", "PC01")
    animation = self.tab.animations["status_check_button"]
    animation.setCurrentTime(1000)
    self.assert_color(self.tab.run_btn, True)
    self.assertIn(animation.currentValue().name(), self.tab.run_btn.styleSheet())
    self.assertFalse(self.tab.run_btn.isEnabled())
    self.bridge.notify("status_schedule", "PC01", None, None)
    self.assert_color(self.tab.run_btn, False)
    animation.setCurrentTime(1500)
    self.assert_color(self.tab.run_btn, False)
    self.bridge.notify("task_finished", "status_check_button", "PC01")
    self.assert_color(self.tab.run_btn, False)
    self.assertTrue(self.tab.run_btn.isEnabled())
    self.assertNotIn(animation.currentValue().name(), self.tab.run_btn.styleSheet())

    self.bridge.notify("status_schedule", "PC01", "12:30", "status_check_button")
    self.bridge.notify("command_sent", "status_check_button", "PC01")
    self.bridge.client_status("OFF", "PC01")
    self.assert_color(self.tab.run_btn, True)
    self.assertTrue(self.tab.run_btn.isEnabled())


if __name__ == "__main__":
  unittest.main()
