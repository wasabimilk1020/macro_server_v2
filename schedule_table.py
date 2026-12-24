from PyQt5.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt5.QtWidgets import (
  QAbstractItemView, QBoxLayout, QComboBox, QHeaderView, QHBoxLayout, QTableWidget,
  QTableWidgetItem, QWidget
)

from shared import DUNGEON_SLOTS


class ScheduleTable(QWidget):
  dungeon_requested = pyqtSignal(str, str)

  def __init__(self):
    super().__init__()
    self.tables = []
    self.combos = {}
    self.table_layout = QHBoxLayout(self)
    self.table_layout.setContentsMargins(0, 0, 0, 0)

  def set_headers(self, headers):
    for titles in headers:
      dungeons = [DUNGEON_SLOTS.get(title) for title in titles]
      table = QTableWidget(2 if any(dungeons) else 1, len(titles))
      table.setHorizontalHeaderLabels([group or title for group, title in zip(dungeons, titles)])
      table.setEditTriggers(QAbstractItemView.NoEditTriggers)
      table.setSelectionMode(QAbstractItemView.NoSelection)
      table.verticalHeader().hide()
      table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
      table.verticalHeader().setSectionResizeMode(QHeaderView.Stretch)
      if any(dungeons):
        for column, group in enumerate(dungeons):
          if group is None:
            continue
          combo = QComboBox(table)
          combo.setPlaceholderText("선택 필요")
          combo.setEnabled(False)
          combo.currentIndexChanged.connect(lambda index, g=group: self.select_dungeon(g, index))
          self.combos[group] = combo
          table.setCellWidget(1, column, combo)
        height = max(combo.sizeHint().height() for combo in self.combos.values())
        table.setFixedHeight(table.horizontalHeader().sizeHint().height() + 2 * (height + 3))
      else:
        table.setFixedHeight(table.horizontalHeader().sizeHint().height() + 40)
      self.tables.append(table)
      self.table_layout.addWidget(table, len(titles))

  def set_mobile_mode(self, enabled):
    self.table_layout.setDirection(QBoxLayout.TopToBottom if enabled else QBoxLayout.LeftToRight)
    if enabled:
      self.desktop_heights = [table.minimumHeight() for table in self.tables]
    for i, table in enumerate(self.tables):
      for col in range(table.columnCount()):
        combo = table.cellWidget(1, col) if table.rowCount() == 2 else None
        if combo is not None:
          combo.setMinimumHeight(44 if enabled else 0)
      height = table.horizontalHeader().sizeHint().height() + table.rowCount() * 50 + 4
      table.setFixedHeight(height if enabled else self.desktop_heights[i])

  def select_dungeon(self, group, index):
    if index >= 0:
      self.dungeon_requested.emit(group, self.combos[group].itemData(index))

  def set_dungeons(self, state):
    for group, combo in self.combos.items():
      options = state["options"].get(group, {})
      with QSignalBlocker(combo):
        combo.clear()
        for command, label in options.items():
          combo.addItem(label, command)
        combo.setCurrentIndex(combo.findData(state["selected"].get(group)))
        combo.setEnabled(bool(options))

  def set_time(self, rows):
    for table in self.tables:
      for column in range(table.columnCount()):
        table.takeItem(0, column)
    for table, times in zip(self.tables, rows):
      for column, at in enumerate(times):
        item = QTableWidgetItem(at)
        item.setTextAlignment(Qt.AlignCenter)
        table.setItem(0, column, item)
