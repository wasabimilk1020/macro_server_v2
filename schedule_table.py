from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
  QAbstractItemView, QHeaderView, QHBoxLayout, QTableWidget, QTableWidgetItem, QWidget
)


class ScheduleTable(QWidget):
  def __init__(self):
    super().__init__()
    self.tables = []
    self.table_layout = QHBoxLayout(self)
    self.table_layout.setContentsMargins(0, 0, 0, 0)

  def set_headers(self, headers):
    for titles in headers:
      table = QTableWidget(1, len(titles))
      table.setHorizontalHeaderLabels(titles)
      table.setEditTriggers(QAbstractItemView.NoEditTriggers)
      table.setSelectionMode(QAbstractItemView.NoSelection)
      table.verticalHeader().hide()
      table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
      table.verticalHeader().setSectionResizeMode(QHeaderView.Stretch)
      table.setFixedHeight(table.horizontalHeader().sizeHint().height() + 40)
      self.tables.append(table)
      self.table_layout.addWidget(table, len(titles))

  def set_time(self, rows):
    for table, times in zip(self.tables, rows):
      for column, at in enumerate(times):
        item = QTableWidgetItem(at)
        item.setTextAlignment(Qt.AlignCenter)
        table.setItem(0, column, item)
