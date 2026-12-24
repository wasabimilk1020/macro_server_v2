from datetime import date

from PyQt5.QtCore import QAbstractTableModel, QModelIndex, QSignalBlocker, Qt
from PyQt5.QtGui import QBrush, QColor
from PyQt5.QtWidgets import (
  QAbstractItemView, QHBoxLayout, QLabel, QMenu, QPushButton, QTableView,
  QVBoxLayout, QWidget
)

from shared import DUNGEON_DEFAULTS, DUNGEON_SLOTS, ROUTINES
from utils import BUNDLE_GROUP
from storage import FAILURE_RESULTS, RESULT_LABELS, STATUS_BUTTON


# 같은 명령으로 저장된 여러 시간대의 우편은 한 열에서 모든 시도를 조회한다.
ROUTINE_NAMES = tuple(dict.fromkeys(title.split()[-1] for group in ROUTINES for title, _ in group))
FIRST_RESULT = 4


def result_color(result):
  if result == 'MANUAL':
    return QColor('#2563bb')
  if result == 'SUCCESS':
    return QColor('#18744b')
  if result == 'SKIPPED':
    return QColor('#9b6000')
  return QColor('#b42931')


class DetailModel(QAbstractTableModel):
  def __init__(self, parent):
    super().__init__(parent)
    self.rows = []

  def replace(self, rows):
    if self.rows == rows:
      return
    self.beginResetModel()
    self.rows = rows
    self.endResetModel()

  def rowCount(self, parent=QModelIndex()):
    return 0 if parent.isValid() else len(self.rows)

  def columnCount(self, parent=QModelIndex()):
    return 5

  def headerData(self, section, orientation, role=Qt.DisplayRole):
    if orientation == Qt.Horizontal and role == Qt.DisplayRole:
      return ('시간', '캐릭터', '루틴', '결과', '메시지')[section]

  def data(self, index, role=Qt.DisplayRole):
    if not index.isValid() or role not in (Qt.DisplayRole, Qt.ToolTipRole, Qt.ForegroundRole):
      return None
    _, _, name, button, result, message, stamp = self.rows[index.row()]
    column = index.column()
    if role == Qt.ForegroundRole and column == 3:
      return result_color(result)
    if button == STATUS_BUTTON:
      button = 'Status Check'
    values = (stamp[11:19], name, button, RESULT_LABELS.get(result, result), message)
    if role in (Qt.DisplayRole, Qt.ToolTipRole):
      return values[column]


class ActivityPanel(QWidget):
  def __init__(self, tab):
    super().__init__(tab)
    self.tab = tab
    self.records = []
    self.rendered_cells = {}
    self.dungeon_schedule = DUNGEON_DEFAULTS.copy()
    self.day = date.today()
    self.character = None
    self.button = None
    self.scope = QLabel()
    self.clear_filter = QPushButton('전체 보기')
    self.clear_filter.clicked.connect(self.show_all)
    bar = QHBoxLayout()
    self.detail_title = QLabel('상세 실행 이력')
    bar.addWidget(self.detail_title)
    bar.addWidget(self.scope, 1)
    bar.addWidget(self.clear_filter)
    self.resolve_btn = QPushButton("오류 처리")
    self.resolve_btn.hide()
    self.resolve_btn.setEnabled(False)
    self.resolve_btn.clicked.connect(self.resolve_selected)
    bar.addWidget(self.resolve_btn)

    self.view = QTableView()
    self.model = DetailModel(self.view)
    self.view.setModel(self.model)
    self.view.selectionModel().currentChanged.connect(self.update_resolve_button)
    self.model.modelReset.connect(self.update_resolve_button)
    self.view.verticalHeader().hide()
    self.view.verticalHeader().setDefaultSectionSize(23)
    self.view.horizontalHeader().setStretchLastSection(True)
    self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
    self.view.setAlternatingRowColors(True)
    self.view.setWordWrap(False)
    self.view.setMinimumHeight(74)
    for index, width in enumerate((85, 145, 125, 120)):
      self.view.setColumnWidth(index, width)
    layout = QVBoxLayout(self)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    layout.addLayout(bar)
    layout.addWidget(self.view)
    for widget in (tab.tree_widget, self.view):
      widget.setContextMenuPolicy(Qt.CustomContextMenu)
    tab.tree_widget.customContextMenuRequested.connect(self.tree_menu)
    self.view.customContextMenuRequested.connect(self.detail_menu)
    tab.tree_widget.itemClicked.connect(self.select_item)
    self.render()

  def set_mobile_mode(self, enabled):
    self.scope.setWordWrap(enabled)
    self.detail_title.setVisible(not enabled)
    self.resolve_btn.setVisible(enabled)
    if enabled:
      self.desktop_view_widths = [self.view.columnWidth(i) for i in range(4)]
    for button in (self.clear_filter, self.resolve_btn):
      button.setMinimumHeight(64 if enabled else 0)
    self.view.verticalHeader().setDefaultSectionSize(60 if enabled else 23)
    for index, width in enumerate((160, 220, 240, 160) if enabled else self.desktop_view_widths):
      self.view.setColumnWidth(index, width)

  def update_resolve_button(self, *args):
    index = self.view.currentIndex()
    self.resolve_btn.setEnabled(
      index.isValid() and 0 <= index.row() < len(self.model.rows)
      and self.model.rows[index.row()][4] in FAILURE_RESULTS)

  def resolve_selected(self):
    index = self.view.currentIndex()
    if index.isValid() and 0 <= index.row() < len(self.model.rows):
      self.error_menu(self.view, self.view.visualRect(index).center(), [self.model.rows[index.row()]])

  def tree_menu(self, pos):
    tree = self.tab.tree_widget
    item = tree.itemAt(pos)
    col = tree.columnAt(pos.x())
    if item is None or col < 3:
      return
    name = item.data(1, Qt.UserRole)
    if col >= FIRST_RESULT:
      key = item.data(col, Qt.UserRole)
      records = [r for r in self.records if r[2] == name and (r[0], r[6]) == key]
    else:
      records = [r for r in self.tab.active_errors if r[2] == name]
    self.error_menu(tree, pos, records)

  def detail_menu(self, pos):
    index = self.view.indexAt(pos)
    if index.isValid():
      self.error_menu(self.view, pos, [self.model.rows[index.row()]])

  def error_menu(self, widget, pos, records):
    records = [r for r in records if r[4] in FAILURE_RESULTS]
    if not records:
      return
    active = {(r[0], r[6]) for r in self.tab.active_errors}
    menu = QMenu(self)
    if self.tab.mobile_mode:
      menu.setFont(self.font())
      menu.setStyleSheet("QMenu::item { padding: 12px 18px; }")
    actions = {}
    for r in records:
      label = "Status Check" if r[3] == STATUS_BUTTON else r[3]
      target = menu.addMenu(label) if len(records) > 1 else menu
      actions[target.addAction(f"{label} 수동 완료 처리")] = (r, True)
      if (r[0], r[6]) in active:
        actions[target.addAction(f"{label} 오류 표시만 해제")] = (r, False)
    choice = menu.exec_(widget.viewport().mapToGlobal(pos))
    if choice in actions:
      record, manual = actions[choice]
      self.tab.resolve_requested.emit(self.tab.tab_name, record[0], record[6], manual)
    menu.deleteLater()

  def show_all(self):
    self.character = self.button = None
    self.tab.tree_widget.clearSelection()
    self.render()

  def select_item(self, item, column):
    if column == 0:
      return
    self.character = item.data(1, Qt.UserRole)
    self.button = self.tab.result_columns[column - FIRST_RESULT] if column >= FIRST_RESULT else None
    self.render()

  def set_records(self, day, records):
    if self.day == day and self.records == records:
      return
    self.day = day
    self.records = records
    self.update_tree()
    self.render()

  def set_dungeon_schedule(self, selected):
    if self.dungeon_schedule == selected:
      return
    self.dungeon_schedule = selected.copy()
    self.update_tree()
    self.render()

  def update_tree(self):
    tab = self.tab
    configured = {
      name for category, group in tab.buttonsFromJson.items()
      if category != BUNDLE_GROUP for name in group
    }
    bundles = tab.buttonsFromJson.get(BUNDLE_GROUP, {})
    buttons = []
    for name in ROUTINE_NAMES:
      name = self.dungeon_schedule.get(DUNGEON_SLOTS.get(name), name)
      commands = bundles[name]["commands"] if name in bundles else (name,)
      for command in commands:
        if command in configured and command not in buttons:
          buttons.append(command)
    latest = {}
    for record in self.records:
      if record[3] == STATUS_BUTTON:
        continue
      latest.setdefault((record[2], record[3]), record)
    extra = sorted({button for _, button in latest} - set(buttons))
    buttons.extend(extra)
    if buttons != tab.result_columns:
      tab.result_columns = buttons
      tree = tab.tree_widget
      tree.setColumnCount(FIRST_RESULT + len(buttons))
      tree.setHeaderLabels(['', '캐릭터', '최근 시각', '현재 상태', *buttons])
      for col, name in enumerate(buttons, FIRST_RESULT):
        tree.setColumnWidth(col, max(78, tree.fontMetrics().horizontalAdvance(name) + 24))
        tree.headerItem().setTextAlignment(col, Qt.AlignCenter)
      tab.sync_result_columns()
    rendered = {}
    with QSignalBlocker(tab.tree_widget):
      for col, button in enumerate(buttons, FIRST_RESULT):
        for name, row in tab.rowId.items():
          record = latest.get((name, button))
          key = (name, col)
          cell = (row, button, record)
          rendered[key] = cell
          previous = self.rendered_cells.get(key)
          if previous is not None and previous[0] is row and previous[1:] == cell[1:]:
            continue
          row.setData(col, Qt.UserRole, (record[0], record[6]) if record else None)
          if record:
            result = record[4]
            label = RESULT_LABELS.get(result, result)
            row.setText(col, {'SUCCESS': '성공', 'MANUAL': '수동 완료', 'SKIPPED': '건너뜀'}.get(result, '실패'))
            row.setForeground(col, QBrush(result_color(result)))
            row.setToolTip(col, f'{record[6][:19]} · {label}\n{record[5]}')
          else:
            row.setText(col, '—')
            row.setForeground(col, QBrush())
            row.setToolTip(col, '선택한 날짜에 기록 없음')
          row.setTextAlignment(col, Qt.AlignCenter)
    self.rendered_cells = rendered

  def render(self):
    scope = [self.day.isoformat(), self.character or '전체 캐릭터']
    if self.button:
      scope.append(self.button)
    rows = [
      r for r in self.records
      if self.character in (None, r[2]) and self.button in (None, r[3])
    ]
    self.scope.setText(' · '.join(scope + [f'{len(rows)}건']))
    self.clear_filter.setEnabled(bool(self.character or self.button))
    self.model.replace(rows)
