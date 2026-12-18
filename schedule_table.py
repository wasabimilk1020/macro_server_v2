from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QTableWidget, QHeaderView, QVBoxLayout, QTableWidgetItem, QWidget


class ScheduleTable(QWidget):
  def __init__(self):
    super().__init__()
    self.tables = []
    self.table_layout = QVBoxLayout(self)

  def set_headers(self, headers):
    for titles in headers:
      table = QTableWidget(1, 5)
      table.setHorizontalHeaderLabels(titles)
      table.verticalHeader().hide()
      table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
      table.verticalHeader().setSectionResizeMode(QHeaderView.Stretch)
      self.tables.append(table)
      self.table_layout.addWidget(table)

  def set_time(self, rows):
    for table, times in zip(self.tables, rows):
      for column, at in enumerate(times):
        item = QTableWidgetItem(at)
        item.setTextAlignment(Qt.AlignCenter)
        table.setItem(0, column, item)
