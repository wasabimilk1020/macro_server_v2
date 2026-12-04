import logging
import sqlite3
from datetime import datetime
from PyQt5.QtCore import Qt, pyqtSlot
from PyQt5.QtWidgets import (
  QWidget, QVBoxLayout, QHBoxLayout, QComboBox, QLabel, QPushButton,
  QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
  QInputDialog, QMessageBox
)


class DiamondStore:
  def __init__(self, db_path):
    self.db_path = db_path
    self.execute('''
      CREATE TABLE IF NOT EXISTS diamond_balance (
        pc_id TEXT NOT NULL,
        character_name TEXT NOT NULL,
        game_server TEXT NOT NULL DEFAULT '',
        diamond INTEGER,
        updated_at TEXT,
        PRIMARY KEY (pc_id, character_name)
      )
    ''')

  def execute(self, sql, params=(), many=False, read=False):
    db = sqlite3.connect(self.db_path)
    try:
      with db:
        if many:
          db.executemany(sql, params)
        else:
          cursor = db.execute(sql, params)
          if read:
            return cursor.fetchall()
    finally:
      db.close()

  def register_characters(self, pc_id, character_list):
    self.execute(
      'INSERT OR IGNORE INTO diamond_balance (pc_id, character_name) VALUES (?, ?)',
      [(pc_id, name) for name in character_list], many=True
    )

  def update_diamond(self, pc_id, name, diamond):
    # INSERT OR IGNORE + UPDATE: Python 3.7의 구버전 SQLite도 지원.
    db = sqlite3.connect(self.db_path)
    try:
      with db:
        db.execute(
          'INSERT OR IGNORE INTO diamond_balance (pc_id, character_name) VALUES (?, ?)',
          (pc_id, name)
        )
        db.execute('''
          UPDATE diamond_balance SET diamond = ?, updated_at = ?
          WHERE pc_id = ? AND character_name = ?
        ''', (diamond, datetime.now().strftime('%Y-%m-%d %H:%M:%S'), pc_id, name))
    finally:
      db.close()

  def set_game_server(self, pc_id, name, game_server):
    self.execute('''
      UPDATE diamond_balance SET game_server = ?
      WHERE pc_id = ? AND character_name = ?
    ''', (game_server, pc_id, name))

  def records(self):
    return self.execute('''
      SELECT pc_id, character_name, game_server, diamond, updated_at
      FROM diamond_balance ORDER BY pc_id, character_name
    ''', read=True)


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
  def __init__(self, pc_ids, db_path='./diamond.db'):
    super().__init__()
    font = self.font()
    font.setPointSize(11)
    self.setFont(font)
    self.pc_ids = list(pc_ids)
    self.store = DiamondStore(db_path)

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
    self.refresh()

  @pyqtSlot(object, object)
  def register_characters(self, pc_id, character_list):
    try:
      self.store.register_characters(pc_id, character_list)
      self.refresh()
    except (sqlite3.Error, TypeError, ValueError):
      logging.exception('다이아 캐릭터 등록 실패: %s', pc_id)
      self.info_label.setText('캐릭터 등록 실패 (로그 확인)')

  @pyqtSlot(object, object, object)
  def update_diamond(self, data, pc_id, name):
    print("다이아 갱신:", data, pc_id, name)
    try:
      text = str(data).strip().replace(',', '')
      if not text.isdecimal():
        raise ValueError('잘못된 다이아 값: ' + text)
      diamond = int(text)
      self.store.update_diamond(pc_id, name, diamond)
      self.refresh()
    except (sqlite3.Error, ValueError, OverflowError, TypeError):
      logging.exception('다이아 저장 실패: %s / %s', pc_id, name)
      self.info_label.setText('다이아 저장 실패 (로그 확인)')

  def selected_character(self):
    if self.view_combo.currentIndex() != 3:
      return None
    row = self.table.currentRow()
    item = self.table.item(row, 0) if row >= 0 else None
    return tuple(item.data(Qt.UserRole)) if item is not None and item.data(Qt.UserRole) else None

  def refresh(self, *args):
    mode = self.view_combo.currentIndex()
    selected = self.selected_character()
    self.server_btn.setVisible(mode == 3)

    try:
      records = self.store.records()
    except sqlite3.Error:
      logging.exception('다이아 조회 실패')
      self.info_label.setText('조회 실패 (로그 확인)')
      return

    self.table.clearContents()
    if mode == 3:
      headers = ['PC', '캐릭터', '서버', '다이아', '갱신 시간']
      rows = [(pc, name, server or '미지정', format_diamond(diamond),
               updated or '-') for pc, name, server, diamond, updated in records]
    else:
      headers, raw_rows = summary_rows(records, self.pc_ids, mode)
      rows = [(r[0],) + tuple(format_diamond(v) for v in r[1:]) for r in raw_rows]

    self.table.setColumnCount(len(headers))
    self.table.setHorizontalHeaderLabels(headers)
    self.table.setRowCount(len(rows))
    if mode in (0, 1):
      self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    else:
      self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)

    for row_idx, row in enumerate(rows):
      for col, value in enumerate(row):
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
        self.table.setCurrentCell(row_idx, 0)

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
    try:
      self.store.set_game_server(pc_id, name, game_server.strip())
      self.refresh()
    except sqlite3.Error:
      logging.exception('게임 서버 설정 실패: %s / %s', pc_id, name)
      QMessageBox.warning(self, '저장 실패', '게임 서버 설정을 저장하지 못했습니다.')
