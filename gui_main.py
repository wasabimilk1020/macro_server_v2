from PyQt5.QtCore import Qt, QSignalBlocker
from PyQt5.QtWidgets import (
  QBoxLayout, QHBoxLayout, QMainWindow, QMessageBox, QPushButton, QSplitter, QTabWidget,
  QVBoxLayout, QWidget
)

from diamond_status import DiamondStatus
from execution_history import ExecutionHistory
from mobile_input import MobileLongPress
from schedule_table import ScheduleTable
from shared import PC_COUNT
from tab import Tab


class MainWindow(QMainWindow):
  def __init__(self):
    super().__init__()
    self.setWindowTitle("Lineage2M")
    self.setGeometry(1920, 880, 1080, 1000)
    self.mobile_mode = False
    self.long_press = MobileLongPress(self)

    self.tab = Tab(tab_count=PC_COUNT)
    self.execution_history = ExecutionHistory(self.tab.tab_contents)

    self.main_bottom_right_tabs = QTabWidget()
    self.schedule_page = QWidget()
    self.schedule_layout = QHBoxLayout(self.schedule_page)
    self.schedule_table = ScheduleTable()
    self.schedule_set_btn = QPushButton("스케줄 설정")
    self.schedule_layout.addWidget(self.schedule_table, 1)
    self.schedule_layout.addWidget(self.schedule_set_btn)
    self.diamond_status = DiamondStatus(self.tab.tab_contents.keys())
    self.main_bottom_right_tabs.addTab(self.schedule_page, "스케줄")
    self.main_bottom_right_tabs.addTab(self.diamond_status, "다이아 현황")

    self.splitter = QSplitter(Qt.Vertical)
    self.splitter.setChildrenCollapsible(False)
    self.splitter.addWidget(self.tab)
    self.splitter.addWidget(self.main_bottom_right_tabs)
    self.splitter.setStretchFactor(0, 1)
    self.splitter.setStretchFactor(1, 0)
    self.main_bottom_right_tabs.setMinimumHeight(120)
    self.bottom_heights = [122, 370]
    self.splitter.setSizes([780, self.bottom_heights[0]])
    self.main_bottom_right_tabs.currentChanged.connect(self.resize_bottom)

    self.main_widget = QWidget()
    self.main_vbox = QVBoxLayout(self.main_widget)
    self.main_vbox.setContentsMargins(10, 6, 10, 6)
    self.main_vbox.addWidget(self.execution_history)
    self.main_vbox.addWidget(self.splitter, 1)

    self.mobile_tools = QWidget()
    tools = QHBoxLayout(self.mobile_tools)
    tools.setContentsMargins(0, 0, 0, 0)
    self.mobile_bottom_buttons = []
    for i, title in enumerate(("스케줄", "다이아 현황")):
      button = QPushButton(title)
      button.setCheckable(True)
      button.setMinimumHeight(64)
      button.clicked.connect(lambda checked, index=i: self.toggle_mobile_bottom(index))
      tools.addWidget(button, 1)
      self.mobile_bottom_buttons.append(button)
    self.mobile_tools.hide()
    self.main_vbox.addWidget(self.mobile_tools)
    self.setCentralWidget(self.main_widget)

    self.mode_btn = QPushButton("모바일 모드")
    self.mode_btn.setShortcut("F11")
    self.mode_btn.setToolTip("F11: 모바일 전체화면 / 일반 화면")
    self.mode_btn.clicked.connect(lambda: self.set_mobile_mode(not self.mobile_mode))
    self.statusBar().addPermanentWidget(self.mode_btn)

  def set_mobile_mode(self, enabled):
    if self.mobile_mode == enabled:
      return
    self.mobile_mode = enabled
    self.long_press.set_enabled(enabled)
    if enabled:
      self.desktop_geometry = self.saveGeometry()
      self.desktop_font = self.font()
      self.desktop_diamond_font = self.diamond_status.font()
      self.desktop_splitter_sizes = self.splitter.sizes()
      self.desktop_bottom_index = self.main_bottom_right_tabs.currentIndex()
      self.desktop_bottom_heights = self.bottom_heights.copy()
      width = self.screen().geometry().width()
      font = self.font()
      font.setPointSize(22)
      self.setFont(font)
      self.diamond_status.setFont(font)
      self.showFullScreen()
      self.tab.set_mobile_mode(True, 4 if width >= 900 else 3)
    else:
      self.setFont(self.desktop_font)
      self.diamond_status.setFont(self.desktop_diamond_font)
      self.tab.set_mobile_mode(False)

    self.execution_history.set_mobile_mode(enabled)
    self.schedule_layout.setDirection(QBoxLayout.TopToBottom if enabled else QBoxLayout.LeftToRight)
    self.schedule_table.set_mobile_mode(enabled)
    for widget in (self.schedule_set_btn, self.diamond_status.view_combo, self.diamond_status.server_btn):
      widget.setMinimumHeight(64 if enabled else 0)
    self.diamond_status.table.verticalHeader().setDefaultSectionSize(60 if enabled else 20)
    self.main_bottom_right_tabs.tabBar().setVisible(not enabled)
    self.mobile_tools.setVisible(enabled)
    self.mode_btn.setText("일반 모드" if enabled else "모바일 모드")
    self.mode_btn.setMinimumHeight(60 if enabled else 0)
    self.mode_btn.setMinimumWidth(190 if enabled else 0)

    if enabled:
      self.main_bottom_right_tabs.hide()
      for button in self.mobile_bottom_buttons:
        button.setChecked(False)
    else:
      self.showNormal()
      with QSignalBlocker(self.main_bottom_right_tabs):
        self.main_bottom_right_tabs.setCurrentIndex(self.desktop_bottom_index)
      self.main_bottom_right_tabs.show()
      self.bottom_heights = self.desktop_bottom_heights
      self.main_vbox.activate()
      self.layout().activate()
      self.restoreGeometry(self.desktop_geometry)
      self.splitter.setSizes(self.desktop_splitter_sizes)

  def toggle_mobile_bottom(self, index):
    tabs = self.main_bottom_right_tabs
    if not tabs.isHidden() and tabs.currentIndex() == index:
      tabs.hide()
    else:
      tabs.setCurrentIndex(index)
      tabs.show()
      self.resize_mobile_bottom()
    self.sync_mobile_bottom_buttons()

  def sync_mobile_bottom_buttons(self):
    tabs = self.main_bottom_right_tabs
    for i, button in enumerate(self.mobile_bottom_buttons):
      button.setChecked(not tabs.isHidden() and tabs.currentIndex() == i)

  def resize_mobile_bottom(self):
    height = self.splitter.height()
    if self.main_bottom_right_tabs.currentIndex() == 0:
      bottom = self.schedule_page.minimumSizeHint().height() + 52
    else:
      bottom = max(300, int(height * 0.4))
    self.splitter.setSizes([max(0, height - bottom), bottom])

  def resize_bottom(self, index):
    if self.mobile_mode:
      if not self.main_bottom_right_tabs.isHidden():
        self.resize_mobile_bottom()
      self.sync_mobile_bottom_buttons()
      return
    sizes = self.splitter.sizes()
    self.bottom_heights[1 - index] = sizes[1]
    height = self.bottom_heights[index]
    self.splitter.setSizes([sum(sizes) - height, height])

  def closeEvent(self, event):
    reply = QMessageBox.question(
      self, '확인', '관리 화면을 닫으시겠습니까? 서버와 예약 작업은 계속 실행됩니다.',
      QMessageBox.Yes | QMessageBox.No, QMessageBox.No
    )
    if reply == QMessageBox.Yes:
      event.accept()
    else:
      event.ignore()


if __name__ == "__main__":
  from main import main
  raise SystemExit(main())
