import logging
import sqlite3
from datetime import date, datetime, timedelta

from PyQt5.QtCore import QDate, QTimer, Qt, pyqtSlot
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
  QWidget, QVBoxLayout, QHBoxLayout, QDateEdit, QPushButton, QLabel,
  QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
  QDialog, QMessageBox
)


RETENTION_DAYS = 30
EXCLUDED_BUTTONS = {'status_check_button', '재시작', '게임실행', 'CODE'}
RESULT_LABELS = {
  'SUCCESS': '성공',
  'SKIPPED': '건너뜀',
  'INVALID_WINDOW': '윈도우 없음',
  'WINDOW_ACTIVATION_FAILED': '윈도우 활성화 실패',
  'WAKE_FAILED': '절전 해제/사망 체크 실패',
  'INVALID_DATA': '데이터 오류',
  'ROUTINE_FAILED': '루틴 실패',
  'SLEEP_FAILED': '절전/사냥 확인 실패',
  'EXCEPTION': '실행 예외',
  'UNKNOWN': '결과 확인 불가'
}


def retention_start(today):
  return today - timedelta(days=RETENTION_DAYS - 1)


class ExecutionStore:
  def __init__(self, db_path):
    self.db_path = db_path
    self.execute('''
      CREATE TABLE IF NOT EXISTS execution_history (
        id INTEGER PRIMARY KEY,
        pc_id TEXT NOT NULL,
        character_name TEXT NOT NULL,
        button_name TEXT NOT NULL,
        result TEXT NOT NULL,
        message TEXT NOT NULL DEFAULT '',
        executed_at TEXT NOT NULL
      )
    ''')
    self.execute('''
      CREATE INDEX IF NOT EXISTS idx_execution_date
      ON execution_history (executed_at)
    ''')

  def execute(self, sql, params=(), read=False):
    db = sqlite3.connect(self.db_path)
    try:
      with db:
        cursor = db.execute(sql, params)
        if read:
          return cursor.fetchall()
    finally:
      db.close()

  def add(self, pc_id, name, button_name, result, message, executed_at):
    self.execute('''
      INSERT INTO execution_history
        (pc_id, character_name, button_name, result, message, executed_at)
      VALUES (?, ?, ?, ?, ?, ?)
    ''', (pc_id, name, button_name, result, message, executed_at))

  def records(self, day):
    return self.execute('''
      SELECT id, pc_id, character_name, button_name, result, message, executed_at
      FROM execution_history
      WHERE executed_at >= ? AND executed_at < ?
      ORDER BY executed_at DESC, id DESC
    ''', (day.isoformat(), (day + timedelta(days=1)).isoformat()), read=True)

  def prune(self, today):
    self.execute('DELETE FROM execution_history WHERE executed_at < ?',
                 (retention_start(today).isoformat(),))

  def delete_all(self):
    self.execute('DELETE FROM execution_history')


def latest_by_character(records):
  # records() returns newest first, including multiple attempts per character.
  latest = {}
  for record in records:
    latest.setdefault(record[2], record)
  return latest


def summarize(records, roster=None):
  latest = latest_by_character(records)
  # On today's view, use the current full account list when available.
  # Retain results from characters removed from the current account list.
  targets = set(latest)
  if roster is not None:
    targets.update(roster)
  total = len(targets)
  success = sum(r[4] == 'SUCCESS' for r in latest.values())
  skipped = sum(r[4] == 'SKIPPED' for r in latest.values())
  failure = len(latest) - success - skipped
  pending = total - len(latest)
  if not latest:
    state = 'empty'
  elif failure:
    state = 'failure'
  elif pending or skipped or roster is None:
    state = 'partial'
  else:
    state = 'success'
  return success, total, failure, skipped, pending, state


class ExecutionHistory(QWidget):
  def __init__(self, tab_contents, db_path='./execution_history.db'):
    super().__init__()
    self.tab_contents = tab_contents
    self.pc_ids = list(tab_contents)
    self.store = ExecutionStore(db_path)
    self.today = date.today()
    self.store.prune(self.today)
    self.day_records = {}

    self.date_edit = QDateEdit(QDate.currentDate())
    self.date_edit.setDisplayFormat('yyyy-MM-dd')
    self.date_edit.setCalendarPopup(True)
    self.set_date_range(self.today)
    self.today_btn = QPushButton('오늘')
    self.today_btn.clicked.connect(self.go_today)
    self.refresh_btn = QPushButton('갱신')
    self.refresh_btn.clicked.connect(self.refresh)
    self.delete_btn = QPushButton('전체 삭제')
    self.delete_btn.clicked.connect(self.delete_history)

    top = QHBoxLayout()
    top.setSpacing(3)
    top.addWidget(self.date_edit)
    top.addWidget(self.today_btn)
    top.addWidget(self.refresh_btn)
    top.addStretch(1)
    top.addWidget(self.delete_btn)

    self.table = QTableWidget()
    self.table.setColumnCount(len(self.pc_ids) + 1)
    self.table.setHorizontalHeaderLabels(['기능'] + self.pc_ids)
    self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    self.table.setSelectionMode(QAbstractItemView.SingleSelection)
    self.table.verticalHeader().hide()
    self.table.verticalHeader().setDefaultSectionSize(23)
    self.table.verticalHeader().setMinimumSectionSize(20)
    header = self.table.horizontalHeader()
    header.setMinimumSectionSize(35)
    header.setSectionResizeMode(QHeaderView.Stretch)
    header.setSectionResizeMode(0, QHeaderView.Fixed)
    self.table.setColumnWidth(0, 95)
    self.table.cellDoubleClicked.connect(self.show_detail)

    self.info_label = QLabel()
    self.info_label.setWordWrap(True)
    layout = QVBoxLayout(self)
    layout.setContentsMargins(5, 5, 5, 5)
    layout.setSpacing(3)
    layout.addLayout(top)
    layout.addWidget(self.table, 1)
    layout.addWidget(self.info_label)

    self.refresh_timer = QTimer(self)
    self.refresh_timer.setSingleShot(True)
    self.refresh_timer.setInterval(150)
    self.refresh_timer.timeout.connect(self.refresh)
    self.day_timer = QTimer(self)
    self.day_timer.timeout.connect(self.check_date)
    self.day_timer.start(30000)
    self.date_edit.dateChanged.connect(self.refresh)
    self.refresh()

  def selected_date(self):
    d = self.date_edit.date()
    return date(d.year(), d.month(), d.day())

  def set_date_range(self, today):
    first = retention_start(today)
    self.date_edit.setDateRange(QDate(first.year, first.month, first.day),
                                QDate(today.year, today.month, today.day))

  def go_today(self, *args):
    self.check_date()
    self.date_edit.setDate(QDate.currentDate())
    self.refresh()

  def check_date(self):
    today = date.today()
    if today == self.today:
      return
    try:
      self.store.prune(today)
    except sqlite3.Error:
      logging.exception('실행 이력 자동 삭제 실패')
      self.info_label.setText('자동 삭제 실패 (로그 확인)')
      return
    follow_today = self.selected_date() == self.today
    self.today = today
    self.date_edit.blockSignals(True)
    try:
      self.set_date_range(today)
      if follow_today:
        self.date_edit.setDate(QDate.currentDate())
    finally:
      self.date_edit.blockSignals(False)
    self.refresh()

  def showEvent(self, event):
    super().showEvent(event)
    self.check_date()
    self.refresh()

  @pyqtSlot(object, object)
  def account_changed(self, pc_id, character_list):
    self.schedule_refresh()

  def schedule_refresh(self):
    if self.isVisible() and not self.refresh_timer.isActive():
      self.refresh_timer.start()

  @pyqtSlot(object, object)
  def record_result(self, pc_id, data):
    try:
      button = str(data['button_name'])
      if button in EXCLUDED_BUTTONS:
        return
      result = str(data['result'])
      if result not in RESULT_LABELS:
        raise ValueError('알 수 없는 실행 결과: ' + result)
      now = datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')
      self.store.add(str(pc_id), str(data['character_name']), button,
                     result, str(data.get('message', '')), now)
      self.schedule_refresh()
    except (sqlite3.Error, ValueError, TypeError, KeyError):
      logging.exception('실행 이력 저장 실패: %s / %r', pc_id, data)
      self.info_label.setText('실행 이력 저장 실패 (로그 확인)')

  def refresh(self, *args):
    day = self.selected_date()
    try:
      records = self.store.records(day)
    except sqlite3.Error:
      logging.exception('실행 이력 조회 실패')
      self.info_label.setText('실행 이력 조회 실패 (로그 확인)')
      return

    self.day_records = {}
    for r in records:
      self.day_records.setdefault((r[1], r[3]), []).append(r)

    buttons = []
    configured = {}
    for pc in self.pc_ids:
      names = set()
      for group in self.tab_contents[pc].buttonsFromJson.values():
        for name in group:
          if name not in EXCLUDED_BUTTONS:
            names.add(name)
            if name not in buttons:
              buttons.append(name)
      configured[pc] = names
    for _, button in self.day_records:
      if button not in buttons:
        buttons.append(button)

    self.table.setUpdatesEnabled(False)
    try:
      self.table.clearContents()
      self.table.setRowCount(len(buttons))
      for row, button in enumerate(buttons):
        item = QTableWidgetItem(button)
        item.setToolTip(button)
        self.table.setItem(row, 0, item)
        for col, pc in enumerate(self.pc_ids, 1):
          rows = self.day_records.get((pc, button), [])
          roster = self.tab_contents[pc].character_list if day == self.today else None
          roster = set(str(name) for name in roster) if roster is not None else None
          success, total, failure, skipped, pending, state = summarize(rows, roster)
          if not rows and button not in configured[pc]:
            text = ''
          elif not rows:
            text = '-'
          elif roster is None:
            text = '{}/{}*'.format(success, total)
          else:
            text = '{}/{}'.format(success, total)
          item = QTableWidgetItem(text)
          item.setTextAlignment(Qt.AlignCenter)
          item.setData(Qt.UserRole, (pc, button))
          if rows:
            colors = {'success': ('#dcefdc', '#18572a'),
                      'failure': ('#f9dddd', '#922b2b'),
                      'partial': ('#fff0c9', '#76520d')}
            bg, fg = colors[state]
            item.setBackground(QColor(bg))
            item.setForeground(QColor(fg))
          item.setToolTip('성공 {} / 실패 {} / 건너뜀 {} / 미실행 {}\n{}'.format(
            success, failure, skipped, pending,
            '전체 캐릭터 기준' if roster is not None else '기록된 캐릭터만 집계 (*: 전체 대상 미확인)'
          ))
          self.table.setItem(row, col, item)
    finally:
      self.table.setUpdatesEnabled(True)
    self.info_label.setText('성공/대상 · 초록: 완료 · 빨강: 실패 · 노랑: 일부/미확인\n'
                            '- 미실행 · * 기록된 대상만 집계 · 더블 클릭: 상세')

  def show_detail(self, row, col):
    if col == 0:
      return
    item = self.table.item(row, col)
    if item is None:
      return
    key = item.data(Qt.UserRole)
    if not key:
      return
    pc, button = key
    records = self.day_records.get((pc, button), [])
    roster = self.tab_contents[pc].character_list if self.selected_date() == self.today else None
    missing = sorted(set(str(name) for name in roster) - set(latest_by_character(records))) if roster is not None else []
    if not records and not missing:
      return
    dialog = QDialog(self)
    dialog.setWindowTitle('{} / {} / {}'.format(pc, button, self.selected_date()))
    dialog.resize(680, 400)
    table = QTableWidget(len(records) + len(missing), 4)
    table.setHorizontalHeaderLabels(['시간', '캐릭터', '결과', '메시지'])
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.verticalHeader().hide()
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
    details = [(r[6][11:19], r[2], RESULT_LABELS.get(r[4], r[4]), r[5]) for r in records]
    details.extend(('-', name, '미실행', '') for name in missing)
    for i, detail in enumerate(details):
      for j, text in enumerate(detail):
        cell = QTableWidgetItem(text)
        cell.setToolTip(text)
        table.setItem(i, j, cell)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel('모든 실행 기록 (최신순) 및 오늘 미실행 캐릭터'))
    layout.addWidget(table)
    dialog.exec_()

  def delete_history(self, *args):
    reply = QMessageBox.question(self, '실행 이력 삭제',
      '모든 날짜의 실행 이력을 삭제하시겠습니까?\n삭제된 기록은 복구할 수 없습니다.',
      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
    if reply != QMessageBox.Yes:
      return
    try:
      self.store.delete_all()
      self.refresh()
    except sqlite3.Error:
      logging.exception('실행 이력 전체 삭제 실패')
      QMessageBox.warning(self, '삭제 실패', '실행 이력을 삭제하지 못했습니다.')
