from datetime import date

import utils

from PyQt5.QtCore import QDate, QTimer, Qt, pyqtSignal
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
  QWidget, QVBoxLayout, QHBoxLayout, QDateEdit, QPushButton, QLabel,
  QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
  QDialog, QMessageBox
)

from storage import EXCLUDED_BUTTONS, RESULT_LABELS, STATUS_BUTTON, retention_start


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
  success = sum(r[4] in ('SUCCESS', 'MANUAL') for r in latest.values())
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
    self.overview_buttons = []
    self.overview_cells = {}

    self.date_edit = QDateEdit(QDate.currentDate())
    self.date_edit.setDisplayFormat('yyyy-MM-dd')
    self.date_edit.setCalendarPopup(True)
    self.set_date_range(self.today)
    self.today_btn = QPushButton('오늘')
    self.today_btn.clicked.connect(self.go_today)
    self.refresh_btn = QPushButton('갱신')
    self.refresh_btn.clicked.connect(self.refresh)
    self.overview_btn = QPushButton('전체 PC 이력')
    self.overview_btn.clicked.connect(self.show_overview)
    self.delete_btn = QPushButton('이력 전체 삭제')
    self.delete_btn.clicked.connect(self.delete_history)

    top = QHBoxLayout()
    top.setSpacing(3)
    self.title_label = QLabel('Account & Log')
    self.title_label.setStyleSheet('font-weight: 600; font-size: 15px')
    top.addWidget(self.title_label)
    top.addSpacing(12)
    self.date_label = QLabel('실행일')
    top.addWidget(self.date_label)
    top.addWidget(self.date_edit)
    top.addWidget(self.today_btn)
    top.addWidget(self.refresh_btn)
    top.addWidget(self.overview_btn)
    self.alert_btn = QPushButton()
    self.alert_btn.setCheckable(True)
    self.alert_btn.setToolTip("전체 PC의 Windows 오류 알림")
    self.show_alerts(True)
    top.addWidget(self.alert_btn)
    self.info_label = QLabel()
    top.addWidget(self.info_label, 1)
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

    self.overview = QDialog(self)
    self.overview.resize(920, 560)
    overview_layout = QVBoxLayout(self.overview)
    overview_layout.addWidget(self.table)
    self.overview_hint = QLabel(
      '완료(수동 포함)/대상 · * 기록된 캐릭터 기준 · 더블클릭하면 상세 이력이 열립니다.'
    )
    overview_layout.addWidget(self.overview_hint)
    self.mobile_overview_controls = QWidget()
    controls = QHBoxLayout(self.mobile_overview_controls)
    controls.setContentsMargins(0, 0, 0, 0)
    detail = QPushButton("선택 상세 보기")
    detail.clicked.connect(lambda: self.show_detail(self.table.currentRow(), self.table.currentColumn()))
    close = QPushButton("닫기")
    close.clicked.connect(self.overview.reject)
    for button in (detail, close):
      button.setMinimumHeight(64)
      controls.addWidget(button)
    overview_layout.addWidget(self.mobile_overview_controls)
    self.mobile_overview_controls.hide()
    self.mobile_mode = False
    top.setContentsMargins(0, 0, 0, 0)
    self.setLayout(top)

    self.refresh_timer = QTimer(self)
    self.refresh_timer.setSingleShot(True)
    self.refresh_timer.setInterval(150)
    self.refresh_timer.timeout.connect(self.refresh)
    self.day_timer = QTimer(self)
    self.day_timer.timeout.connect(self.check_date)
    self.day_timer.start(30000)
    self.date_edit.dateChanged.connect(self.change_date)

  def show_alerts(self, enabled):
    self.alert_btn.setChecked(enabled)
    self.alert_btn.setText("알림 ON" if enabled else "알림 OFF")
    style = utils.toggle_button_style(enabled)
    if self.alert_btn.styleSheet() != style:
      self.alert_btn.setStyleSheet(style)

  def set_mobile_mode(self, enabled):
    self.mobile_mode = enabled
    for widget in (self.title_label, self.date_label, self.delete_btn):
      widget.setVisible(not enabled)
    for widget in (self.date_edit, self.today_btn, self.refresh_btn, self.overview_btn, self.alert_btn):
      widget.setMinimumHeight(64 if enabled else 0)
    if enabled:
      self.desktop_overview_size = self.overview.size()
    else:
      self.overview.resize(self.desktop_overview_size)
    self.overview_btn.setText("PC 이력" if enabled else "전체 PC 이력")
    self.info_label.setWordWrap(enabled)
    self.alert_btn.setFont(self.font())
    self.alert_btn.setMinimumWidth(145 if enabled else 0)
    self.overview.setFont(self.font())
    self.mobile_overview_controls.setVisible(enabled)
    self.overview_hint.setWordWrap(enabled)
    self.table.verticalHeader().setDefaultSectionSize(60 if enabled else 23)
    header = self.table.horizontalHeader()
    header.setMinimumSectionSize(100 if enabled else 35)
    self.table.setColumnWidth(0, 210 if enabled else 95)

  def show_overview(self):
    self.overview.setWindowTitle(f'전체 PC 실행 이력 · {self.selected_date()}')
    if self.mobile_mode:
      self.overview.resize(int(self.window().width() * 0.94), int(self.window().height() * 0.75))
    self.overview.open()

  def change_date(self):
    self.show_records(self.selected_date(), [])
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
    if self.selected_date() == self.today:
      self.refresh()
    else:
      self.date_edit.setDate(QDate.currentDate())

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
    self.change_date()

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
    self.info_label.clear()
    self.overview.setWindowTitle(f'전체 PC 실행 이력 · {day}')
    by_pc = {pc: [] for pc in self.pc_ids}
    self.day_records = {}
    for r in records:
      if r[3] != STATUS_BUTTON:
        self.day_records.setdefault((r[1], r[3]), []).append(r)
      if r[1] in by_pc:
        by_pc[r[1]].append(r)
    for pc, tab in self.tab_contents.items():
      tab.activity.set_records(day, by_pc[pc])

    buttons = []
    configured = {}
    for pc in self.pc_ids:
      names = set()
      for category, group in self.tab_contents[pc].buttonsFromJson.items():
        if category == utils.BUNDLE_GROUP:
          continue
        for name in group:
          if name != STATUS_BUTTON and name not in EXCLUDED_BUTTONS:
            names.add(name)
            if name not in buttons:
              buttons.append(name)
      configured[pc] = names
    for _, button in self.day_records:
      if button not in buttons:
        buttons.append(button)

    rosters = {}
    for pc in self.pc_ids:
      roster = self.tab_contents[pc].character_list if day == self.today else None
      rosters[pc] = set(str(name) for name in roster) if roster is not None else None

    cells = {}
    changed = []
    for row, button in enumerate(buttons):
      if row >= len(self.overview_buttons) or button != self.overview_buttons[row]:
        changed.append((row, 0, button, button, None, None))
      for col, pc in enumerate(self.pc_ids, 1):
        rows = self.day_records.get((pc, button), [])
        roster = rosters[pc]
        success, total, failure, skipped, pending, state = summarize(rows, roster)
        if not rows and button not in configured[pc]:
          text = ''
        elif not rows:
          text = '-'
        elif roster is None:
          text = '{}/{}*'.format(success, total)
        else:
          text = '{}/{}'.format(success, total)
        manual = sum(r[4] == 'MANUAL' for r in latest_by_character(rows).values())
        tooltip = '자동 {} / 수동 {} / 실패 {} / 건너뜀 {} / 미실행 {}\n{}'.format(
          success - manual, manual, failure, skipped, pending,
          '전체 캐릭터 기준' if roster is not None else '기록된 캐릭터만 집계 (*: 전체 대상 미확인)'
        )
        key = (row, col)
        cell = (text, tooltip, (pc, button), state if rows else None)
        cells[key] = cell
        if self.overview_cells.get(key) != cell:
          changed.append((row, col, *cell))

    if changed or buttons != self.overview_buttons:
      self.table.setUpdatesEnabled(False)
      try:
        if buttons != self.overview_buttons:
          self.table.clearSelection()
          self.table.setCurrentCell(-1, -1)
          self.table.setRowCount(len(buttons))
        colors = {'success': ('#dcefdc', '#18572a'),
                  'failure': ('#f9dddd', '#922b2b'),
                  'partial': ('#fff0c9', '#76520d')}
        for row, col, text, tooltip, key, state in changed:
          item = QTableWidgetItem(text)
          item.setToolTip(tooltip)
          if col:
            item.setTextAlignment(Qt.AlignCenter)
            item.setData(Qt.UserRole, key)
          if state:
            bg, fg = colors[state]
            item.setBackground(QColor(bg))
            item.setForeground(QColor(fg))
          self.table.setItem(row, col, item)
      finally:
        self.table.setUpdatesEnabled(True)
    self.overview_buttons = buttons
    self.overview_cells = cells

  def show_detail(self, row, col):
    if row < 0 or col <= 0:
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
    hint = QLabel('모든 실행 기록 (최신순) 및 오늘 미실행 캐릭터')
    hint.setWordWrap(self.mobile_mode)
    layout.addWidget(hint)
    layout.addWidget(table)
    if self.mobile_mode:
      dialog.setFont(self.font())
      dialog.resize(int(self.window().width() * 0.94), int(self.window().height() * 0.65))
      table.verticalHeader().setDefaultSectionSize(60)
      close = QPushButton("닫기")
      close.setMinimumHeight(64)
      close.clicked.connect(dialog.reject)
      layout.addWidget(close)
    dialog.exec_()

  def delete_history(self, *args):
    reply = QMessageBox.question(self, '실행 이력 삭제',
      '모든 날짜의 실행 이력과 미해결 오류를 삭제하시겠습니까?\n삭제된 기록은 복구할 수 없습니다.',
      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
    if reply != QMessageBox.Yes:
      return
    self.delete_requested.emit()
