from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
  QWidget, QVBoxLayout, QHBoxLayout, QComboBox, QLabel, QPushButton,
  QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
  QInputDialog, QMessageBox
)


def sum_diamond(records):
  values = [row[3] for row in records if row[3] is not None]
  return sum(values) if values else None


def format_diamond(value):
  return '-' if value is None else format(value, ',')


def summary_rows(records, pc_ids, mode):
  pc_ids = sorted(set(pc_ids) | {row[0] for row in records})
  servers = sorted({row[2] for row in records if row[2]})
  if any(not row[2] for row in records):
    servers.append('')

  if mode == 0:
    headers = ['PC', '다이아']
    rows = [(pc, sum_diamond([r for r in records if r[0] == pc])) for pc in pc_ids]
  elif mode == 1:
    headers = ['게임 서버', '다이아']
    rows = [(s or '미지정', sum_diamond([r for r in records if r[2] == s])) for s in servers]
  else:
    headers = ['PC'] + [s or '미지정' for s in servers] + ['합계']
    rows = []
    for pc in pc_ids:
      pc_records = [r for r in records if r[0] == pc]
      amounts = [sum_diamond([r for r in pc_records if r[2] == s]) for s in servers]
      rows.append(tuple([pc] + amounts + [sum_diamond(pc_records)]))
    totals = [sum_diamond([r for r in records if r[2] == s]) for s in servers]
    rows.append(tuple(['합계'] + totals + [sum_diamond(records)]))
  return headers, rows


class DiamondStatus(QWidget):
  records_requested = pyqtSignal()
  game_server_requested = pyqtSignal(str, str, str)

  def __init__(self, pc_ids):
    super().__init__()
    font = self.font()
    font.setPointSize(11)
    self.setFont(font)
    self.pc_ids = list(pc_ids)
    self.rendered_mode = None
    self.rendered_headers = []
    self.rendered_rows = []

    self.view_combo = QComboBox()
    self.view_combo.addItems(['PC별 현황', '서버별 현황', 'PC × 서버', '캐릭터별 현황'])
    self.server_btn = QPushButton('서버 설정')
    self.server_btn.clicked.connect(self.edit_game_server)
    self.server_btn.hide()

    top_layout = QHBoxLayout()
    top_layout.addWidget(self.view_combo, 1)
    top_layout.addWidget(self.server_btn)

    self.table = QTableWidget()
    self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
    self.table.setSelectionMode(QAbstractItemView.SingleSelection)
    self.table.verticalHeader().hide()
    self.table.verticalHeader().setDefaultSectionSize(20)
    self.table.verticalHeader().setMinimumSectionSize(18)
    self.table.setAlternatingRowColors(True)
    self.table.cellDoubleClicked.connect(self.edit_game_server)

    self.total_label = QLabel('총 다이아: -')
    self.total_label.setAlignment(Qt.AlignRight)
    self.info_label = QLabel()
    self.info_label.setAlignment(Qt.AlignRight)

    layout = QVBoxLayout(self)
    layout.setContentsMargins(5, 5, 5, 5)
    layout.setSpacing(3)
    layout.addLayout(top_layout)
    layout.addWidget(self.table, 1)
    layout.addWidget(self.total_label)
    layout.addWidget(self.info_label)

    self.view_combo.currentIndexChanged.connect(self.refresh)

  def refresh(self, *args):
    self.records_requested.emit()

  def selected_character(self):
    if self.view_combo.currentIndex() != 3:
      return None
    row = self.table.currentRow()
    item = self.table.item(row, 0) if row >= 0 else None
    return tuple(item.data(Qt.UserRole)) if item is not None and item.data(Qt.UserRole) else None

  def show_records(self, records):
    mode = self.view_combo.currentIndex()
    selected = self.selected_character()
    self.server_btn.setVisible(mode == 3)

    if mode == 3:
      headers = ['PC', '캐릭터', '서버', '다이아', '갱신 시간']
      rows = [(pc, name, server or '미지정', format_diamond(diamond),
               updated or '-') for pc, name, server, diamond, updated in records]
    else:
      headers, raw_rows = summary_rows(records, self.pc_ids, mode)
      rows = [(r[0],) + tuple(format_diamond(v) for v in r[1:]) for r in raw_rows]

    mode_changed = mode != self.rendered_mode
    if mode_changed or headers != self.rendered_headers or rows != self.rendered_rows:
      self.table.setUpdatesEnabled(False)
      try:
        if mode_changed or headers != self.rendered_headers:
          self.table.clearContents()
          self.table.setColumnCount(len(headers))
          self.table.setHorizontalHeaderLabels(headers)
        if mode_changed:
          resize_mode = QHeaderView.Stretch if mode in (0, 1) else QHeaderView.ResizeToContents
          self.table.horizontalHeader().setSectionResizeMode(resize_mode)
        self.table.setRowCount(len(rows))
        selected_row = -1
        for row_idx, row in enumerate(rows):
          previous = None
          if not mode_changed and headers == self.rendered_headers and row_idx < len(self.rendered_rows):
            previous = self.rendered_rows[row_idx]
          for col, value in enumerate(row):
            if previous is not None and previous[col] == value:
              # 캐릭터 키와 합계 행 스타일도 동일할 때만 재사용한다.
              if (mode != 3 or col != 0 or previous[:2] == row[:2]) and (mode != 2 or previous[0] == row[0]):
                continue
            item = QTableWidgetItem(str(value))
            if (mode != 3 and col > 0) or (mode == 3 and col == 3):
              item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if mode == 3 and col == 0:
              item.setData(Qt.UserRole, (row[0], row[1]))
            if mode == 2 and row[0] == '합계':
              font = item.font()
              font.setBold(True)
              item.setFont(font)
            self.table.setItem(row_idx, col, item)
          if mode == 3 and selected == (row[0], row[1]):
            selected_row = row_idx
        if mode == 3:
          self.table.setCurrentCell(selected_row, 0 if selected_row >= 0 else -1)
      finally:
        self.table.setUpdatesEnabled(True)
      self.rendered_mode = mode
      self.rendered_headers = headers
      self.rendered_rows = rows

    measured = sum(r[3] is not None for r in records)
    unassigned = sum(not r[2] for r in records)
    self.total_label.setText('총 다이아: ' + format_diamond(sum_diamond(records)))
    self.info_label.setText('측정 {}/{} · 서버 미지정 {}'.format(measured, len(records), unassigned))

  def edit_game_server(self, *args):
    if self.view_combo.currentIndex() != 3:
      return
    selected = self.selected_character()
    if selected is None:
      QMessageBox.information(self, '서버 설정', '캐릭터를 선택해 주세요.')
      return
    pc_id, name = selected
    server_item = self.table.item(self.table.currentRow(), 2)
    old_server = server_item.text() if server_item else ''
    if old_server == '미지정':
      old_server = ''
    game_server, ok = QInputDialog.getText(
      self, '서버 설정', '{} / {}의 게임 서버'.format(pc_id, name), text=old_server
    )
    if not ok:
      return
    self.game_server_requested.emit(pc_id, name, game_server.strip())
