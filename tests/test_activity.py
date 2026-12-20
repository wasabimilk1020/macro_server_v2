import os
import unittest
from datetime import date, timedelta
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QPoint, QPointF, Qt
from PyQt5.QtGui import QWheelEvent
from PyQt5.QtTest import QSignalSpy, QTest
from PyQt5.QtWidgets import QApplication

from activity import FIRST_RESULT
from gui_main import MainWindow


class ActivityTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.app = QApplication.instance() or QApplication([])

  def setUp(self):
    groups = {"던전": {}, "루틴": {"우편": {}}, "세팅": {}}
    with patch("utils.load_button_json", return_value=groups):
      self.win = MainWindow()
    self.addCleanup(self.win.deleteLater)
    self.tabs = self.win.tab
    self.tabs.set_account("PC01", {"A": 1, "B": 2}, ["B"])
    self.tab = self.tabs.tab_contents["PC01"]
    self.panel = self.tab.activity
    self.history = self.win.execution_history
    self.day = date.today()
    self.win.show()
    self.app.processEvents()

  def record(self, name, result, time, pc="PC01", button="우편"):
    return (1, pc, name, button, result, "메시지", f"{self.day} {time}:00")

  def click(self, row, col):
    tree = self.tab.tree_widget
    x = tree.columnViewportPosition(col) + tree.columnWidth(col) // 2
    y = tree.visualItemRect(row).center().y()
    QTest.mouseClick(tree.viewport(), Qt.LeftButton, pos=QPoint(x, y))

  def test_filter_without_changing_command_target(self):
    spy = QSignalSpy(self.tab.selection_changed)
    records = [
      self.record("A", "SUCCESS", "14:00"),
      self.record("A", "ROUTINE_FAILED", "10:00"),
      self.record("B", "SKIPPED", "09:00"),
      self.record("A", "SUCCESS", "08:00", "PC02")
    ]
    self.history.show_records(self.day, records)
    self.tabs.addLog("활성", "A", "14:00", 1, "PC01")
    self.tabs.addLog("대기", "B", "14:01", 1, "PC01")
    row = self.tab.rowId["A"]
    self.assertEqual(row.text(FIRST_RESULT), "성공")
    self.assertEqual(self.tab.rowId["B"].text(FIRST_RESULT), "건너뜀")
    self.click(row, FIRST_RESULT)
    self.assertEqual(self.panel.model.rows, records[:2])
    self.panel.clear_filter.click()
    self.assertEqual(self.panel.model.rows, records[:3])
    self.click(row, 1)
    self.assertEqual(self.panel.model.rows, records[:2])
    self.assertEqual(row.text(3), "활성")
    self.assertEqual(len(spy), 0)
    self.assertEqual(self.tab.selected_names(), ["B"])

  def test_date_switch_disconnect_and_stale_response(self):
    records = [self.record("A", "ROUTINE_FAILED", "10:00", button="추가")]
    self.history.show_records(self.day, records)
    self.assertEqual(self.tab.rowId["A"].text(FIRST_RESULT + 1), "실패")
    self.history.date_edit.setDate(self.history.date_edit.date().addDays(-1))
    self.history.show_records(self.day, records)
    self.assertEqual(self.panel.records, [])
    self.assertEqual(self.tab.result_columns, ["우편"])
    self.tabs.set_account("PC01", None)
    self.history.show_records(self.day - timedelta(days=1), records)
    self.assertEqual(self.panel.model.rows, records)
    self.tabs.set_account("PC01", {"A": 1})
    self.assertEqual(self.tab.rowId["A"].text(FIRST_RESULT + 1), "실패")

  def test_indicators_recovery_and_reset(self):
    records = [self.record("A", "SUCCESS", "14:00")]
    self.history.show_records(self.day, records)
    self.tabs.client_status_label("ON", "PC01")
    self.tab.show_status_schedule("12:00", "status_check_button")
    self.tabs.addLog("사냥 멈춰있음", "A", "12:00", 0, "PC01")
    self.tab.show_errors([self.record("A", "ROUTINE_FAILED", "12:00")])
    self.assertEqual(self.tab.rowId["A"].childCount(), 0)
    container = self.tabs.tab_container
    self.assertEqual(container.tabBar().tabTextColor(0).name(), "#cb3b39")
    self.assertEqual(container.tabToolTip(0), "상태 확인 ON · 접속 중 · 오류 있음")
    self.tabs.addLog("복구", "A", "12:01", 2, "PC01")
    self.tab.show_errors([])
    self.assertIn("오류 없음", container.tabToolTip(0))
    self.assertEqual(self.panel.model.rows, records)
    self.tab.reset_status_and_log()
    self.assertEqual(self.tab.rowId["A"].text(FIRST_RESULT), "성공")

  def test_status_failure_is_detail_only(self):
    record = self.record("B", "EXCEPTION", "10:00", button="status_check_button")
    self.history.show_records(self.day, [record])
    self.assertEqual(self.tab.result_columns, ["우편"])
    self.click(self.tab.rowId["B"], 1)
    model = self.panel.model
    self.assertEqual(model.data(model.index(0, 2)), "Status Check")
    self.assertEqual(model.rows, [record])
    self.assertFalse(self.tab.active_errors)

  def test_manual_action_uses_selected_failure(self):
    record = self.record("A", "ROUTINE_FAILED", "14:00")
    self.history.show_records(self.day, [record])
    self.tab.show_errors([record])
    spy = QSignalSpy(self.tab.resolve_requested)
    tree = self.tab.tree_widget
    rect = tree.visualItemRect(self.tab.rowId["A"])
    pos = QPoint(tree.columnViewportPosition(FIRST_RESULT) + 5, rect.center().y())
    with patch("activity.QMenu.exec_", lambda menu, point: menu.actions()[0]):
      self.panel.tree_menu(pos)
    self.assertEqual(list(spy), [["PC01", record[0], record[6], True]])
    self.assertEqual(self.tab.selected_names(), ["B"])

  def test_manual_after_error_cleared_in_tree_and_detail(self):
    record = self.record("A", "ROUTINE_FAILED", "14:00")
    self.history.show_records(self.day, [record])
    self.tab.show_errors([record])
    self.tab.show_errors([])
    spy = QSignalSpy(self.tab.resolve_requested)
    tree = self.tab.tree_widget
    rect = tree.visualItemRect(self.tab.rowId["A"])
    pos = QPoint(tree.columnViewportPosition(FIRST_RESULT) + 5, rect.center().y())
    self.assertEqual(self.tab.rowId["A"].text(FIRST_RESULT), "실패")

    def choose_manual(menu, point):
      self.assertEqual([a.text() for a in menu.actions()], ["우편 수동 완료 처리"])
      return menu.actions()[0]

    with patch("activity.QMenu.exec_", choose_manual):
      self.panel.tree_menu(pos)
      index = self.panel.model.index(0, 3)
      self.panel.detail_menu(self.panel.view.visualRect(index).center())
    expected = ["PC01", record[0], record[6], True]
    self.assertEqual(list(spy), [expected, expected])

  def test_history_context_only_for_failure_and_clear_only_if_open(self):
    spy = QSignalSpy(self.tab.resolve_requested)
    record = self.record("A", "ROUTINE_FAILED", "14:00")
    self.history.show_records(self.day, [record])
    self.tab.show_errors([record])

    def choose_clear(menu, point):
      self.assertEqual([a.text() for a in menu.actions()],
                       ["우편 수동 완료 처리", "우편 오류 표시만 해제"])
      return menu.actions()[1]

    index = self.panel.model.index(0, 3)
    with patch("activity.QMenu.exec_", choose_clear):
      self.panel.detail_menu(self.panel.view.visualRect(index).center())
    self.assertEqual(list(spy), [["PC01", record[0], record[6], False]])
    for result in ("SUCCESS", "MANUAL", "SKIPPED"):
      self.history.show_records(self.day, [self.record("A", result, "15:00")])
      with patch("activity.QMenu.exec_") as menu:
        self.panel.detail_menu(self.panel.view.visualRect(self.panel.model.index(0, 3)).center())
        menu.assert_not_called()

  def test_wheel_and_bottom_height(self):
    bar = self.tabs.tab_container.tabBar()
    pos = bar.tabRect(0).center()
    event = QWheelEvent(QPointF(pos), QPointF(bar.mapToGlobal(pos)), QPoint(),
                        QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    self.app.sendEvent(bar, event)
    self.assertEqual(bar.currentIndex(), 1)
    height = self.win.splitter.sizes()[1]
    self.win.main_bottom_right_tabs.setCurrentIndex(1)
    self.assertGreater(self.win.splitter.sizes()[1], height)
    self.win.main_bottom_right_tabs.setCurrentIndex(0)
    self.assertEqual(self.win.splitter.sizes()[1], height)
