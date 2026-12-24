import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, call, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt5.QtCore import QEvent, QPoint, QPointF, QTimer, Qt
from PyQt5.QtGui import QColor, QContextMenuEvent, QMouseEvent, QPixmap
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from gui_client import GuiClient
from gui_main import MainWindow
from main import GuiBridge


class MobileModeTest(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.app = QApplication.instance() or QApplication([])

  def setUp(self):
    config = {"x": 1, "y": 2, "xRange": 3, "yRange": 4, "charging": 5}
    groups = {
      "던전": {"사냥": config, "격전의섬60레벨": dict(config, subgroup="격전의섬", display_name="60레벨")},
      "루틴": {f"루틴{i}": config for i in range(9)} | {"우편": config},
      "세팅": {"힐ON": config, "힐OFF": config},
      "묶음": {"모닝": {"commands": ["루틴0", "루틴1"]}},
    }
    with patch("utils.load_button_json", return_value=groups):
      self.window = MainWindow()
    self.addCleanup(self.window.deleteLater)
    self.server = Mock(spec=GuiClient)
    self.bridge = GuiBridge(self.window, self.server)
    self.tabs = self.window.tab
    self.tab = self.tabs.tab_contents["PC01"]
    self.tabs.set_account("PC01", {"A": 1, "B": 2}, ["B"])
    self.window.show()
    self.app.processEvents()
    self.day = date.today()
    self.record = (1, "PC01", "A", "우편", "ROUTINE_FAILED", "실패", f"{self.day} 12:00:00")
    self.tab.activity.set_records(self.day, [self.record])
    self.server.reset_mock()

  def enter_mobile(self, width=1080):
    screen = Mock()
    screen.geometry.return_value.width.return_value = width
    with patch.object(self.window, "screen", return_value=screen):
      self.window.set_mobile_mode(True)
    self.app.processEvents()
    self.assertTrue(self.window.isFullScreen())

  def touch(self, widget, pos=None, hold=0):
    pos = widget.rect().center() if pos is None else pos
    QTest.mousePress(widget, Qt.LeftButton, pos=pos)
    if hold:
      QTest.qWait(hold)
    QTest.mouseRelease(widget, Qt.LeftButton, pos=pos)

  def prepare_touch(self):
    self.enter_mobile()
    self.window.showNormal()
    self.window.resize(1080, 1920)
    self.app.processEvents()
    self.addCleanup(self.window.long_press.set_enabled, False)

  def test_long_press_dismissal_and_short_tap(self):
    self.prepare_touch()
    button = self.tab.button_widgets["우편"]
    self.tab.button_scroll.ensureWidgetVisible(button)
    self.app.processEvents()
    self.touch(button)
    self.server.send_command.assert_called_once_with("PC01", "우편", "button")
    self.server.reset_mock()

    # 실제 메뉴가 release 이전에 열리고, 메뉴 위에서 release해도 선택되지 않는다.
    observed = {}
    self.assertEqual(self.window.long_press.HOLD_MS, 1000)
    window_handle = self.window.windowHandle()
    button_pos = window_handle.mapFromGlobal(button.mapToGlobal(button.rect().center()))

    def before_threshold():
      observed["early_popup"] = self.app.activePopupWidget()
      observed["early_commands"] = self.server.send_command.call_count

    def release_on_menu():
      popup = self.app.activePopupWidget()
      observed["labels"] = [a.text() for a in popup.actions()] if popup else []
      if popup is None:
        QTest.mouseRelease(window_handle, Qt.LeftButton, pos=button_pos)
        return
      popup_handle = popup.windowHandle()
      pos = popup.actionGeometry(popup.actions()[0]).center()
      pos = popup_handle.mapFromGlobal(popup.mapToGlobal(pos))
      QTest.mouseMove(popup_handle, pos)
      QTest.mouseRelease(popup_handle, Qt.LeftButton, pos=pos)
      observed["visible_after_release"] = popup.isVisible()
      observed["commands_after_release"] = self.server.send_command.call_count
      # 별도의 터치로만 메뉴 항목을 실행할 수 있다.
      QTest.mouseClick(popup_handle, Qt.LeftButton, pos=pos)
      if popup.isVisible():
        popup.close()

    QTest.mousePress(window_handle, Qt.LeftButton, pos=button_pos)
    QTimer.singleShot(700, before_threshold)
    QTimer.singleShot(1150, release_on_menu)
    QTest.qWait(1250)
    self.assertIsNone(observed["early_popup"])
    self.assertEqual(observed["early_commands"], 0)
    self.assertIn("우편 실행", observed["labels"])
    self.assertTrue(observed["visible_after_release"])
    self.assertEqual(observed["commands_after_release"], 0)
    self.assertFalse(button.isDown())
    self.assertEqual(self.server.send_command.call_args_list,
                     [call(pc, "우편", "all_pcs") for pc in self.tabs.tab_contents])
    self.server.reset_mock()
    self.touch(button)
    self.server.send_command.assert_called_once_with("PC01", "우편", "button")

  def test_long_press_release_outside_menu_is_ignored(self):
    self.prepare_touch()
    self.window.long_press.HOLD_MS = 50
    button = self.tab.button_widgets["우편"]
    self.tab.button_scroll.ensureWidgetVisible(button)
    self.app.processEvents()
    observed = {}

    def release_and_dismiss():
      popup = self.app.activePopupWidget()
      observed["opened"] = popup is not None
      # 메뉴 밖 위치로 움직이고 손을 떼도 원래 버튼이 실행되지 않는다.
      point = QPoint(-10, -10)
      if popup is not None:
        QTest.mouseRelease(popup, Qt.LeftButton, pos=point)
        observed["visible_after_release"] = popup.isVisible()
        popup.close()
      else:
        QTest.mouseRelease(button, Qt.LeftButton)

    QTest.mousePress(button, Qt.LeftButton)
    QTimer.singleShot(100, release_and_dismiss)
    QTest.qWait(150)
    self.assertTrue(observed["opened"])
    self.assertTrue(observed["visible_after_release"])
    self.server.send_command.assert_not_called()
    self.touch(button)
    self.server.send_command.assert_called_once_with("PC01", "우편", "button")

  def test_long_press_uses_existing_menus_for_commands_and_account(self):
    self.prepare_touch()
    self.window.long_press.HOLD_MS = 50
    def choose(menu, point):
      return menu.actions()[0]

    for button, name in ((self.tab.button_widgets["우편"], "우편"),
                         (self.tab.bundle_widgets["모닝"], "모닝"),
                         (self.tab.button_widgets["힐ON"], "힐ON")):
      with self.subTest(name=name), patch("tab.QMenu.exec_", choose):
        self.server.reset_mock()
        self.tab.button_scroll.ensureWidgetVisible(button)
        self.app.processEvents()
        self.touch(button, hold=75)
        self.assertEqual(self.server.send_command.call_args_list,
                         [call(pc, name, "all_pcs") for pc in self.tabs.tab_contents])

    self.server.reset_mock()
    with patch("tab.QMenu.exec_", choose):
      self.touch(self.tab.set_account_btn, hold=75)
    self.assertEqual(self.server.request_account.call_args_list,
                     [call(pc) for pc in self.tabs.tab_contents])
    self.server.send_command.assert_not_called()

    self.server.reset_mock()
    state = self.tab.run_btn.isChecked()
    with patch("tab.QMenu.exec_", return_value=None) as menu:
      self.touch(self.tab.run_btn, hold=75)
    menu.assert_called_once()
    self.assertEqual(self.tab.run_btn.isChecked(), state)
    self.server.set_status.assert_not_called()

  def test_long_press_move_or_disable_cancels_and_desktop_is_unchanged(self):
    self.prepare_touch()
    self.window.long_press.HOLD_MS = 50
    button = self.tab.button_widgets["사냥"]
    self.tab.button_scroll.ensureWidgetVisible(button)
    self.app.processEvents()
    center = button.rect().center()
    with patch("tab.QMenu.exec_", return_value=None) as menu:
      QTest.mousePress(button, Qt.LeftButton, pos=center)
      moved = center + QPoint(self.app.startDragDistance() + 10, 0)
      self.app.sendEvent(button, QMouseEvent(
        QEvent.MouseMove, QPointF(moved), QPointF(button.mapToGlobal(moved)),
        Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
      QTest.qWait(75)
      QTest.mouseRelease(button, Qt.LeftButton, pos=center)
      QTest.mousePress(button, Qt.LeftButton, pos=center)
      button.setEnabled(False)
      button.setEnabled(True)
      QTest.qWait(75)
      QTest.mouseRelease(button, Qt.LeftButton, pos=center)
      menu.assert_not_called()
      self.server.send_command.assert_not_called()

      # 기존 우클릭의 컨텍스트 메뉴 이벤트는 그대로 통과한다.
      self.app.sendEvent(button, QContextMenuEvent(
        QContextMenuEvent.Mouse, center, button.mapToGlobal(center)))
      menu.assert_called_once()
      self.server.send_command.assert_not_called()
      menu.reset_mock()

      self.window.set_mobile_mode(False)
      self.app.processEvents()
      self.touch(button, hold=75)
      menu.assert_not_called()
      self.server.send_command.assert_called_once_with("PC01", "사냥", "button")

  def test_long_press_error_history_uses_existing_resolution(self):
    self.prepare_touch()
    self.window.long_press.HOLD_MS = 50
    self.tab.show_errors([self.record])
    tree = self.tab.tree_widget
    pos = tree.visualItemRect(self.tab.rowId["A"]).center()
    pos.setX(tree.columnViewportPosition(3) + tree.columnWidth(3) // 2)
    with patch("activity.QMenu.exec_", lambda menu, point: menu.actions()[0]):
      self.touch(tree.viewport(), pos, hold=75)
    self.server.resolve_error.assert_called_once_with("PC01", self.record[0], self.record[6], True)
    self.server.reset_mock()

    self.tab.open_activity()
    self.app.processEvents()
    view = self.tab.activity.view
    pos = view.visualRect(self.tab.activity.model.index(0, 3)).center()
    with patch("activity.QMenu.exec_", lambda menu, point: menu.actions()[0]):
      self.touch(view.viewport(), pos, hold=75)
    self.server.resolve_error.assert_called_once_with("PC01", self.record[0], self.record[6], True)
    self.tab.activity_dialog.reject()

  def test_long_press_subgroup_command_preserves_dropdown(self):
    self.prepare_touch()
    self.window.long_press.HOLD_MS = 50
    group = self.tab.button_group_widgets["격전의섬60레벨"]
    button = self.tab.button_widgets["격전의섬60레벨"]
    self.tab.button_scroll.ensureWidgetVisible(group)
    self.app.processEvents()
    group.menu().popup(group.mapToGlobal(group.rect().bottomLeft()))
    self.app.processEvents()
    self.assertTrue(button.isVisible())
    with patch("tab.QMenu.exec_", return_value=None) as menu:
      self.touch(button, hold=75)
      menu.assert_called_once()
    self.server.send_command.assert_not_called()
    self.assertTrue(group.menu().isVisible())
    self.touch(button)
    self.server.send_command.assert_called_once_with("PC01", "격전의섬60레벨", "button")
    self.assertFalse(group.menu().isVisible())

  def test_roundtrip_preserves_widgets_selection_running_and_desktop_layout(self):
    tab = self.tab
    window = self.window
    btn = tab.button_widgets["루틴8"]
    run = tab.run_btn
    activity = tab.activity
    grid = tab.routine_grid_layout
    item = next(i for i in range(grid.count()) if grid.itemAt(i).widget() is btn)
    self.assertEqual(grid.getItemPosition(item)[:2], (1, 0))
    self.tabs.json_toggle_btn.setChecked(True)
    self.tab.show_status_schedule("12:00", "status_check_button")
    self.tab.start_animation("루틴8")
    animation = tab.animations["루틴8"]
    self.tabs.tab_container.setCurrentIndex(0)
    old_size = window.size()
    old_font = btn.font().pointSize()
    old_top_width = tab.tree_widget.columnWidth(1)
    old_detail_row_height = tab.activity.view.verticalHeader().defaultSectionSize()
    self.server.reset_mock()

    self.enter_mobile()
    self.assertIs(tab.activity, activity)
    self.assertIs(tab.button_widgets["루틴8"], btn)
    self.assertIs(tab.animations["루틴8"], animation)
    self.assertFalse(btn.isEnabled())
    self.assertEqual(tab.selected_names(), ["B"])
    self.assertEqual(tab.run_btn.text(), "ON")
    self.assertIsNone(self.tabs.tab_container.cornerWidget(Qt.TopRightCorner))
    self.assertTrue(tab.json_editor.isHidden())
    self.assertFalse(window.main_bottom_right_tabs.isVisible())
    self.assertEqual(btn.minimumHeight(), 64)
    self.assertEqual(btn.font().pointSize(), 22)
    self.assertEqual(tab.run_btn.height(), 64)
    self.assertEqual(tab.tree_widget.visualItemRect(tab.rowId["A"]).height(), 60)
    self.assertEqual(tab.activity.view.verticalHeader().defaultSectionSize(), 60)
    self.assertEqual(window.execution_history.table.verticalHeader().defaultSectionSize(), 60)
    self.assertEqual(window.diamond_status.table.verticalHeader().defaultSectionSize(), 60)
    self.assertEqual(window.mode_btn.minimumHeight(), 60)
    self.assertTrue(all(b.minimumHeight() == 64 for b in window.mobile_bottom_buttons))
    self.assertIs(tab.run_btn, run)
    item = next(i for i in range(grid.count()) if grid.itemAt(i).widget() is btn)
    self.assertEqual(grid.getItemPosition(item)[:2], (2, 0))
    self.assertEqual(tab.sections.count(), 2)
    self.assertEqual(tab.tabContents_layout.indexOf(tab.bundle_group_box), 1)

    tab.mobile_history_btn.click()
    self.app.processEvents()
    self.assertTrue(tab.activity_dialog.isVisible())
    self.assertEqual(tab.activity.records, [self.record])
    tab.activity_dialog.reject()

    window.set_mobile_mode(False)
    self.app.processEvents()
    self.assertFalse(window.isFullScreen())
    self.assertEqual(window.size(), old_size)
    self.assertEqual(btn.font().pointSize(), old_font)
    self.assertEqual(tab.activity.font().pointSize(), old_font)
    self.assertEqual(tab.run_btn.height(), 22)
    self.assertEqual(window.execution_history.overview_btn.text(), "전체 PC 이력")
    self.assertEqual(tab.activity.view.verticalHeader().defaultSectionSize(), old_detail_row_height)
    self.assertEqual(tab.tree_widget.columnWidth(1), old_top_width)
    self.assertEqual(tab.sections.indexOf(activity), 1)
    self.assertEqual(tab.tabContents_layout.indexOf(tab.bundle_group_box), 4)
    self.assertTrue(self.tabs.json_toggle_btn.isChecked())
    self.assertFalse(tab.json_editor.isHidden())
    self.assertIs(self.tabs.tab_container.cornerWidget(Qt.TopRightCorner), self.tabs.json_toggle_btn)
    self.assertEqual(tab.selected_names(), ["B"])
    self.assertIs(tab.animations["루틴8"], animation)
    item = next(i for i in range(grid.count()) if grid.itemAt(i).widget() is btn)
    self.assertEqual(grid.getItemPosition(item)[:2], (1, 0))
    self.server.send_command.assert_not_called()
    self.server.set_time.assert_not_called()
    self.server.set_status.assert_not_called()
    self.server.set_alerts.assert_not_called()
    self.server.set_selection.assert_not_called()
    tab.stop_all_animations()

  def test_desktop_sections_restore_for_unvisited_and_custom_sized_tabs(self):
    window = self.window
    container = self.tabs.tab_container

    def layout_state(tab):
      return (tab.sections.sizes(), tab.button_scroll.verticalScrollBar().maximum())

    def visit(index):
      container.setCurrentIndex(index)
      self.app.processEvents()
      self.app.processEvents()
      return container.widget(index)

    self.assertEqual(container.currentIndex(), 0)
    # 아직 한 번도 표시되지 않은 PC 탭은 실제 높이가 작지만 초기 배치는 동일하다.
    initial = layout_state(self.tab)
    initial_state = self.tab.sections.saveState()

    self.enter_mobile()
    window.showNormal()
    window.resize(1080, 1920)
    self.app.processEvents()
    for index in (1, 2, 4, 7):
      visit(index)

    window.set_mobile_mode(False)
    self.app.processEvents()
    self.assertEqual(container.currentIndex(), 7)
    for index in range(container.count()):
      tab = visit(index)
      with self.subTest(pc=tab.tab_name):
        self.assertEqual(tab.sections.saveState(), initial_state)
        self.assertEqual(layout_state(tab), initial)

    # 일반 모드에서 서로 다르게 조절한 탭별 크기도 다음 전환에서 보존한다.
    expected = {}
    for index in range(container.count()):
      tab = visit(index)
      if index in (1, 4):
        tab.sections.setSizes([210 + index * 5, 165, 360])
        self.app.processEvents()
      expected[index] = (tab.sections.saveState(), layout_state(tab))
    visit(2)
    self.enter_mobile(720)
    window.showNormal()
    window.resize(720, 1280)
    self.app.processEvents()
    for index in (7, 0, 4):
      visit(index)
    window.set_mobile_mode(False)
    self.app.processEvents()
    self.assertEqual(container.currentIndex(), 4)
    for index in range(container.count()):
      tab = visit(index)
      with self.subTest(custom_pc=tab.tab_name):
        self.assertEqual((tab.sections.saveState(), layout_state(tab)), expected[index])

  def test_pc_tabs_keep_equal_width_after_routine_status_updates(self):
    window = self.window
    container = self.tabs.tab_container
    bar = container.tabBar()
    old_font = bar.font().pointSize()
    old_elide = bar.elideMode()
    old_rects = [bar.tabRect(i) for i in range(bar.count())]

    self.enter_mobile()
    # Offscreen 화면 크기 대신 실제 모바일 모드가 사용되는 세로 해상도를 적용한다.
    window.showNormal()
    window.resize(1080, 1920)
    self.app.processEvents()

    def assert_wide_tabs():
      rects = [bar.tabRect(i) for i in range(bar.count())]
      self.assertEqual(bar.font().pointSize(), 20)
      self.assertEqual(bar.elideMode(), Qt.ElideNone)
      self.assertEqual(len(rects), 8)
      self.assertEqual(len({rect.width() for rect in rects}), 1)
      self.assertGreaterEqual(rects[0].width(), 120)
      self.assertGreaterEqual(rects[0].height(), 60)
      self.assertEqual(rects[0].left(), 0)
      self.assertLess(rects[-1].right(), bar.width())
      self.assertLessEqual(container.width() - bar.width(), bar.count() + 4)
      for i, rect in enumerate(rects):
        self.assertGreaterEqual(rect.width(), bar.fontMetrics().horizontalAdvance(
          bar.tabText(i)) + bar.iconSize().width() + 16)
      return rects

    wide_rects = assert_wide_tabs()
    for pc, tab in self.tabs.tab_contents.items():
      self.tabs.set_account(pc, {"A": 1})
      self.bridge.notify("client_status", "ON", pc)
      tab.show_status_schedule("12:00", "status_check_button")
      self.bridge.notify("command_sent", "사냥", pc)
      self.tabs.addLog("사냥 시작", "A", "12:01", 1, pc)
      self.app.processEvents()
      self.assertEqual(assert_wide_tabs(), wide_rects)
      error = (1, pc, "A", "사냥", "ROUTINE_FAILED", "실패", f"{self.day} 12:02:00")
      tab.show_errors([error])
      self.app.processEvents()
      i = container.indexOf(tab)
      self.assertEqual(bar.tabTextColor(i), QColor("#cb3b39"))
      self.assertIn("오류 있음", bar.tabToolTip(i))
      self.assertEqual(assert_wide_tabs(), wide_rects)
      self.bridge.notify("task_finished", "사냥", pc)
      tab.show_errors([])
      self.app.processEvents()
      self.assertIn("오류 없음", bar.tabToolTip(i))
      self.assertEqual(assert_wide_tabs(), wide_rects)
      tab.stop_all_animations()

    # 좁은 화면에서는 탭을 더 작게 압축하지 않고 스크롤로 마지막 PC에 접근한다.
    window.resize(720, 1280)
    self.app.processEvents()
    container.setCurrentIndex(7)
    self.app.processEvents()
    self.assertLess(bar.tabRect(0).left(), 0)
    self.assertLess(bar.tabRect(7).right(), bar.width())
    self.assertTrue(all(bar.tabRect(i).width() >= 120 for i in range(bar.count())))
    self.tabs.client_status_label("OFF", "PC08")
    self.app.processEvents()
    self.assertEqual(container.currentIndex(), 7)
    self.assertTrue(all(bar.tabRect(i).width() >= 120 for i in range(bar.count())))

    window.resize(1080, 1920)
    self.app.processEvents()
    self.assertEqual(assert_wide_tabs(), wide_rects)
    self.assertEqual(container.currentIndex(), 7)

    window.set_mobile_mode(False)
    self.app.processEvents()
    self.assertEqual(bar.font().pointSize(), old_font)
    self.assertEqual(bar.elideMode(), old_elide)
    self.assertEqual([bar.tabRect(i) for i in range(bar.count())], old_rects)

  def test_results_remain_accessible_and_new_columns_follow_mobile_visibility(self):
    self.enter_mobile(720)
    self.assertEqual(self.tab.button_columns, 3)
    self.assertEqual(self.tab.columns_for_grid(self.tab.setting_grid_layout), 2)
    self.assertEqual(self.tab.columns_for_grid(self.tab.routine_grid_layout), 3)
    tree = self.tab.tree_widget
    self.assertTrue(all(tree.isColumnHidden(c) for c in range(4, tree.columnCount())))
    extra = (2, "PC01", "B", "새 루틴", "SUCCESS", "", f"{self.day} 13:00:00")
    self.tab.activity.set_records(self.day, [extra, self.record])
    col = 4 + self.tab.result_columns.index("새 루틴")
    self.assertTrue(tree.isColumnHidden(col))
    self.tab.mobile_results_btn.click()
    self.assertFalse(tree.isColumnHidden(col))
    self.assertEqual(self.tab.rowId["B"].text(col), "성공")
    self.tab.mobile_results_btn.click()
    self.assertTrue(tree.isColumnHidden(col))

    self.tab.open_activity()
    view = self.tab.activity.view
    view.setCurrentIndex(self.tab.activity.model.index(1, 3))
    self.assertTrue(self.tab.activity.resolve_btn.isEnabled())
    with patch("activity.QMenu.exec_", lambda menu, point: menu.actions()[0]):
      self.tab.activity.resolve_btn.click()
    self.server.resolve_error.assert_called_once_with("PC01", self.record[0], self.record[6], True)
    self.tab.activity_dialog.reject()
    self.window.set_mobile_mode(False)
    self.assertFalse(tree.isColumnHidden(col))
    self.assertEqual(self.tab.activity.records, [extra, self.record])

  def test_larger_settings_buttons_fit_narrow_grid_after_reload(self):
    tab = self.tab
    config = {"x": 1, "y": 2, "xRange": 3, "yRange": 4, "charging": 5}
    groups = {"세팅": {
      "일반분해ON": config, "일반분해OFF": config,
      "고급분해ON": config, "고급분해OFF": config,
      "힐ON": config, "힐OFF": config,
    }}
    self.enter_mobile(720)
    with patch("utils.load_button_json", return_value=groups):
      tab.load_buttons()
    self.app.processEvents()
    grid = tab.setting_grid_layout
    self.assertEqual([grid.getItemPosition(i)[:2] for i in range(grid.count())],
                     [(0, 0), (0, 1), (1, 0)])
    for button in tab.button_panel.findChildren(type(tab.run_btn)):
      if button.property("toggle_choice"):
        self.assertEqual(button.width(), 68)
        self.assertEqual(button.minimumHeight(), 64)
    self.window.set_mobile_mode(False)
    self.assertEqual([grid.getItemPosition(i)[:2] for i in range(grid.count())],
                     [(0, 0), (0, 1), (0, 2)])

  def test_bottom_tabs_restore_without_changing_schedule(self):
    window = self.window
    table = window.schedule_table
    table.set_time([["09:15", "10:25"], ["13:30", "19:40"]])
    original_height = table.tables[1].height()
    window.main_bottom_right_tabs.setCurrentIndex(1)
    self.enter_mobile()
    self.assertTrue(window.main_bottom_right_tabs.isHidden())
    window.mobile_bottom_buttons[0].click()
    self.app.processEvents()
    self.assertFalse(window.main_bottom_right_tabs.isHidden())
    self.assertEqual(window.main_bottom_right_tabs.currentIndex(), 0)
    self.assertTrue(window.mobile_bottom_buttons[0].isChecked())
    self.assertEqual(table.tables[1].item(0, 0).text(), "13:30")
    self.assertGreater(table.tables[1].height(), original_height)
    self.assertTrue(all(combo.minimumHeight() == 60 for combo in table.combos.values()))
    window.mobile_bottom_buttons[1].click()
    self.assertEqual(window.main_bottom_right_tabs.currentIndex(), 1)
    self.assertTrue(window.mobile_bottom_buttons[1].isChecked())
    window.mobile_bottom_buttons[1].click()
    self.assertTrue(window.main_bottom_right_tabs.isHidden())
    window.set_mobile_mode(False)
    self.assertEqual(window.main_bottom_right_tabs.currentIndex(), 1)
    self.assertFalse(window.main_bottom_right_tabs.isHidden())
    self.assertEqual(table.tables[1].height(), original_height)
    self.server.set_time.assert_not_called()

  def test_screenshot_popup_receives_images_while_hidden_and_restores_desktop_preview(self):
    self.enter_mobile()
    tab = self.tab
    self.assertFalse(tab.image_dialog.isVisible())
    with tempfile.TemporaryDirectory() as tmp:
      path = str(Path(tmp) / "img.png")
      pixmap = QPixmap(120, 80)
      pixmap.fill(QColor("red"))
      self.assertTrue(pixmap.save(path))
      self.bridge.notify("captured_image", "A", "12:00", path, "PC01")
      viewer = self.tabs.image_widgets["A"][2]
      self.assertTrue(viewer.mobile_mode)
      self.assertFalse(tab.image_dialog.isVisible())
      self.assertGreater(viewer.pixmap().width(), 50)
      tab.mobile_images_btn.click()
      self.app.processEvents()
      self.assertTrue(tab.image_dialog.isVisible())
      self.assertFalse(tab.image_empty_label.isVisible())
      tab.image_dialog.reject()
      self.window.set_mobile_mode(False)
      self.assertIs(self.tabs.image_widgets["A"][2], viewer)
      self.assertFalse(viewer.mobile_mode)
      self.assertEqual(viewer.pixmap().width(), 50)
      self.assertIs(tab.image_panel.parentWidget(), tab.button_panel)


if __name__ == "__main__":
  unittest.main()
