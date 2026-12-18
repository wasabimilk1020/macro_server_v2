from datetime import date

from PyQt5.QtCore import QAbstractTableModel, QModelIndex, QSignalBlocker, Qt
from PyQt5.QtGui import QBrush, QColor
from PyQt5.QtWidgets import (
  QAbstractItemView, QHBoxLayout, QLabel, QPushButton, QTableView,
  QVBoxLayout, QWidget
)

from shared import ROUTINES
from storage import RESULT_LABELS, STATUS_BUTTON


# 같은 명령으로 저장된 여러 시간대의 우편은 한 열에서 모든 시도를 조회한다.
ROUTINE_NAMES = tuple(dict.fromkeys(title.split()[-1] for group in ROUTINES for title, _ in group))
FIRST_RESULT = 4


def result_color(result):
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
    if not index.isValid():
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
    self.day = date.today()
    self.character = None
    self.button = None
    self.scope = QLabel()
    self.clear_filter = QPushButton('전체 보기')
    self.clear_filter.clicked.connect(self.show_all)
    bar = QHBoxLayout()
    bar.addWidget(QLabel('상세 실행 이력'))
    bar.addWidget(self.scope, 1)
    bar.addWidget(self.clear_filter)

    self.view = QTableView()
    self.model = DetailModel(self.view)
    self.view.setModel(self.model)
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
    tab.tree_widget.itemClicked.connect(self.select_item)
    self.render()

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
    self.day = day
    self.records = records
    self.update_tree()
    self.render()

  def update_tree(self):
    tab = self.tab
    configured = {name for group in tab.buttonsFromJson.values() for name in group}
    buttons = [name for name in ROUTINE_NAMES if name in configured]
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
      tree.fit_status()
    with QSignalBlocker(tab.tree_widget):
      for col, button in enumerate(buttons, FIRST_RESULT):
        for name, row in tab.rowId.items():
          record = latest.get((name, button))
          if record:
            result = record[4]
            label = RESULT_LABELS.get(result, result)
            row.setText(col, {'SUCCESS': '성공', 'SKIPPED': '건너뜀'}.get(result, '실패'))
            row.setForeground(col, QBrush(result_color(result)))
            row.setToolTip(col, f'{record[6][:19]} · {label}\n{record[5]}')
          else:
            row.setText(col, '—')
            row.setForeground(col, QBrush())
            row.setToolTip(col, '선택한 날짜에 기록 없음')
          row.setTextAlignment(col, Qt.AlignCenter)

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
