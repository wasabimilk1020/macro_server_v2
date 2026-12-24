import os
import unittest
from datetime import date, timedelta
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QAbstractAnimation, Qt
from PyQt5.QtTest import QSignalSpy, QTest
from PyQt5.QtWidgets import QApplication

from gui_main import MainWindow


class GuiPerformanceTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.app = QApplication.instance() or QApplication([])

  def setUp(self):
    groups = {
      "던전": {"격전의섬60레벨": {"subgroup": "격전의섬", "display_name": "60레벨"}},
      "루틴": {"우편": {}, "아이템삭제": {}},
      "세팅": {},
      "묶음": {"모닝": {"commands": ["우편", "아이템삭제"]}},
    }
    with patch("utils.load_button_json", return_value=groups):
      self.window = MainWindow()
    self.addCleanup(self.window.deleteLater)
    self.tabs = self.window.tab
    self.first = self.tabs.tab_contents["PC01"]
    self.second = self.tabs.tab_contents["PC02"]
    self.tabs.set_account("PC01", {"A": 1, "B": 2})
    self.tabs.set_account("PC02", {"C": 3})
    self.window.show()
    self.app.processEvents()
    self.day = date.today()

  def record(self, pc, name, result="SUCCESS", stamp="12:00:00", message="완료", button="우편"):
    return (1, pc, name, button, result, message, f"{self.day} {stamp}")

  def test_repeated_logs_do_not_repaint_tab_icons(self):
    bar = self.tabs.tab_container.tabBar()
    initial = bar.tabIcon(0).cacheKey()
    with patch.object(self.tabs.tab_container, "setTabIcon", wraps=self.tabs.tab_container.setTabIcon) as set_icon:
      for i in range(10):
        self.tabs.addLog(f"작업 {i}", "A", "12:00", 1, "PC01")
      self.assertEqual(bar.tabIcon(0).cacheKey(), initial)
      set_icon.assert_not_called()
      self.tabs.client_status_label("ON", "PC01")
      self.tabs.client_status_label("ON", "PC01")
      set_icon.assert_called_once()
      self.assertNotEqual(bar.tabIcon(0).cacheKey(), initial)
      self.first.show_status_schedule("12:00", "status_check_button")
      self.first.show_status_schedule("12:30", "status_check_button")
      self.assertEqual(set_icon.call_count, 2)

    error = self.record("PC01", "A", "ROUTINE_FAILED", message="실패")
    self.first.show_errors([error])
    self.tabs.addLog("다른 캐릭터 진행", "B", "12:01", 1, "PC01")
    self.assertEqual(self.first.rowId["A"].foreground(3).color().name(), "#cb3b39")
    self.assertEqual(self.first.rowId["B"].text(3), "다른 캐릭터 진행")
    self.first.show_errors([])
    self.assertIn("오류 없음", bar.tabToolTip(0))

  def test_history_updates_only_changed_cells_and_models(self):
    history = self.window.execution_history
    a = self.record("PC01", "A", "ROUTINE_FAILED", message="실패")
    b = self.record("PC02", "C")
    history.show_records(self.day, [a, b])
    index = self.first.result_columns.index("우편") + 4
    self.assertEqual(self.first.rowId["A"].text(index), "실패")
    resets = QSignalSpy(self.second.activity.model.modelReset)
    cells = QSignalSpy(self.second.tree_widget.model().dataChanged)
    row = history.overview_buttons.index("우편")
    other_item = history.table.item(row, 2)
    first_item = history.table.item(row, 1)
    history.show_records(self.day, [a, b])
    self.assertIs(history.table.item(row, 1), first_item)
    self.assertEqual(len(resets), 0)
    self.assertEqual(len(cells), 0)

    manual = self.record("PC01", "A", "MANUAL", message="수동 완료")
    history.show_records(self.day, [manual, b])
    self.assertEqual(self.first.rowId["A"].text(index), "수동 완료")
    self.assertEqual(self.first.activity.model.rows, [manual])
    self.assertIs(history.table.item(row, 2), other_item)
    self.assertEqual(history.table.item(row, 1).text(), "1/2")
    self.assertEqual(len(resets), 0)
    self.assertEqual(len(cells), 0)

    # 계정 행을 새로 생성하거나 일자를 바꿔도 캐시가 기존 행에 묶이지 않는다.
    self.tabs.set_account("PC01", {"A": 1})
    self.assertEqual(self.first.rowId["A"].text(index), "수동 완료")
    history.show_records(self.day, [manual, b])
    self.assertEqual(history.table.item(row, 1).text(), "1/1")
    history.date_edit.setDate(history.date_edit.date().addDays(-1))
    history.show_records(self.day - timedelta(days=1), [])
    self.assertEqual(self.first.rowId["A"].text(index), "—")
    self.assertEqual(self.first.activity.model.rows, [])
    self.assertEqual(history.table.item(row, 1).text(), "-")

  def test_hidden_animations_pause_and_resume_without_enabling_buttons(self):
    tab_bar = self.tabs.tab_container
    for tab in (self.first, self.second):
      tab.start_animation("우편")
    a = self.first.animations["우편"]
    b = self.second.animations["우편"]
    self.assertEqual(a.state(), QAbstractAnimation.Running)
    self.assertEqual(b.state(), QAbstractAnimation.Paused)
    hidden_time = b.currentTime()
    QTest.qWait(120)
    self.assertEqual(b.currentTime(), hidden_time)
    self.assertFalse(self.second.button_widgets["우편"].isEnabled())
    self.assertFalse(self.second.bundle_widgets["모닝"].isEnabled())

    tab_bar.setCurrentIndex(1)
    self.app.processEvents()
    self.assertEqual(a.state(), QAbstractAnimation.Paused)
    self.assertEqual(b.state(), QAbstractAnimation.Running)
    tab_bar.setCurrentIndex(0)
    self.app.processEvents()
    self.assertEqual(a.state(), QAbstractAnimation.Running)
    self.assertIs(self.first.animations["우편"], a)
    self.second.stop_animation("우편")
    self.assertTrue(self.second.button_widgets["우편"].isEnabled())
    self.assertTrue(self.second.bundle_widgets["모닝"].isEnabled())

    # 닫힌 던전 메뉴의 실행 애니메이션도 표시할 때만 재생한다.
    tab = self.first
    name = "격전의섬60레벨"
    group = tab.button_group_widgets[name]
    tab.start_animation(name)
    animation = tab.animations[name]
    self.assertEqual(animation.state(), QAbstractAnimation.Paused)
    group.menu().popup(group.mapToGlobal(group.rect().bottomLeft()))
    self.app.processEvents()
    self.assertEqual(animation.state(), QAbstractAnimation.Running)
    group.menu().close()
    self.app.processEvents()
    self.assertEqual(animation.state(), QAbstractAnimation.Paused)
    tab.stop_all_animations()

  def test_mobile_animation_and_layout_preserve_state(self):
    screen = Mock()
    screen.geometry.return_value.width.return_value = 1080
    self.first.start_animation("우편")
    self.second.start_animation("우편")
    with patch.object(self.window, "screen", return_value=screen):
      self.window.set_mobile_mode(True)
    self.app.processEvents()
    self.assertFalse(self.first.button_widgets["우편"].isEnabled())
    self.assertEqual(self.second.animations["우편"].state(), QAbstractAnimation.Paused)
    self.tabs.tab_container.setCurrentIndex(1)
    self.app.processEvents()
    self.assertEqual(self.second.animations["우편"].state(), QAbstractAnimation.Running)
    self.window.set_mobile_mode(False)
    self.app.processEvents()
    self.assertFalse(self.second.button_widgets["우편"].isEnabled())
    self.assertEqual(self.first.animations["우편"].state(), QAbstractAnimation.Paused)
    self.first.stop_all_animations()
    self.second.stop_all_animations()

  def test_diamond_table_reuses_unchanged_cells_and_updates_character_key(self):
    view = self.window.diamond_status
    view.view_combo.setCurrentIndex(3)
    records = [("PC01", "A", "서버", 10, "12:00"), ("PC02", "C", "서버", 20, "12:00")]
    view.show_records(records)
    view.table.setCurrentCell(1, 0)
    unchanged = view.table.item(1, 3)
    view.show_records([("PC01", "B", "서버", 11, "12:01"), records[1]])
    self.assertIs(view.table.item(1, 3), unchanged)
    self.assertEqual(view.table.item(0, 0).data(Qt.UserRole), ("PC01", "B"))
    self.assertEqual(view.table.item(0, 3).text(), "11")
    self.assertEqual(view.selected_character(), ("PC02", "C"))
    self.assertEqual(view.total_label.text(), "총 다이아: 31")
    view.view_combo.setCurrentIndex(0)
    view.show_records(records)
    self.assertEqual(view.table.item(0, 1).text(), "10")
