from datetime import date

from PyQt5.QtCore import QDate, QTimer, Qt, pyqtSignal
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
  QWidget, QVBoxLayout, QHBoxLayout, QDateEdit, QPushButton, QLabel,
  QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
  QDialog, QMessageBox
)

from storage import EXCLUDED_BUTTONS, RESULT_LABELS, retention_start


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
  records_requested = pyqtSignal(object)
  delete_requested = pyqtSignal()

  def __init__(self, tab_contents):
    super().__init__()
    self.tab_contents = tab_contents
    self.pc_ids = list(tab_contents)
    self.today = date.today()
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

  def schedule_refresh(self):
    if self.isVisible() and not self.refresh_timer.isActive():
      self.refresh_timer.start()

  def refresh(self, *args):
    self.records_requested.emit(self.selected_date())

  def show_records(self, day, records):
    if day != self.selected_date():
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
    self.delete_requested.emit()
