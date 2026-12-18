from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
  QHBoxLayout, QMainWindow, QMessageBox, QPushButton, QSplitter, QTabWidget,
  QVBoxLayout, QWidget
)

from diamond_status import DiamondStatus
from execution_history import ExecutionHistory
from schedule_table import ScheduleTable
from shared import PC_COUNT
from tab import Tab


class MainWindow(QMainWindow):
  def __init__(self):
    super().__init__()
    self.setWindowTitle("Lineage2M")
    self.setGeometry(1920, 880, 1080, 1000)

    self.tab = Tab(tab_count=PC_COUNT)
    self.execution_history = ExecutionHistory(self.tab.tab_contents)

    self.main_bottom_right_tabs = QTabWidget()
    schedule_page = QWidget()
    self.schedule_layout = QHBoxLayout(schedule_page)
    self.schedule_table = ScheduleTable()
    self.schedule_set_btn = QPushButton("스케줄 설정")
    self.schedule_layout.addWidget(self.schedule_table, 1)
    self.schedule_layout.addWidget(self.schedule_set_btn)
    self.diamond_status = DiamondStatus(self.tab.tab_contents.keys())
    self.main_bottom_right_tabs.addTab(schedule_page, "스케줄")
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
    self.setCentralWidget(self.main_widget)

  def resize_bottom(self, index):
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
