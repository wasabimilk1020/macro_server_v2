from PyQt5.QtWidgets import (
  QWidget, QLabel, QVBoxLayout, QHBoxLayout, QTreeWidget,
  QTreeWidgetItem, QTabWidget, QTabBar, QHeaderView, QMenu, QPushButton,
  QMainWindow, QGroupBox, QLineEdit, QGridLayout, QSpinBox, QSizePolicy,
  QInputDialog, QMessageBox, QButtonGroup, QWidgetAction, QScrollArea, QSplitter, QBoxLayout, QDialog, QLayout,
  QCheckBox, QDialogButtonBox
)
from PyQt5.QtCore import QAbstractAnimation, QEvent, QSize, Qt, QVariantAnimation, QSignalBlocker, pyqtSignal
from PyQt5.QtGui import QFont, QBrush, QPainter, QPen, QColor, QPixmap, QIcon, QMovie, QStandardItemModel
from activity import ActivityPanel
from shared import MAX_STATUS_MINUTES, STATUS_MINUTES
from storage import STATUS_BUTTON
from json_editor import JsonEditor
import sys
import json
import re
import time
import utils

class GifViewer(QLabel):
  def __init__(self, gif_path):
    super().__init__()
    self.movie = QMovie(gif_path)
    self.setMovie(self.movie)
    # GIF 시작
    self.movie.start()
    # 초기 크기 설정 (작게 표시)
    self.setFixedSize(50, 30)
    self.setScaledContents(True)

  def enterEvent(self, event):
    """마우스가 위로 올려졌을 때 원본 크기로 변경"""
    self.setFixedSize(100, 30)
    super().enterEvent(event)

  def leaveEvent(self, event):
    """마우스가 나갔을 때 작은 크기로 변경"""
    self.setFixedSize(40, 30)
    super().leaveEvent(event)

class ImageViewer(QLabel):
  def __init__(self, image_path):
    super().__init__()
    self.path=image_path
    self.mobile_mode = False

  def set_pixmap(self):
    self.full_pixmap = QPixmap(self.path)
    self.show_preview()

  def set_mobile_mode(self, enabled):
    self.mobile_mode = enabled
    self.show_preview()

  def show_preview(self):
    if self.mobile_mode and not self.full_pixmap.isNull():
      self.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
      self.setPixmap(self.full_pixmap.scaled(480, 200, Qt.KeepAspectRatio, Qt.SmoothTransformation))
    else:
      self.setPixmap(self.full_pixmap.copy(0, 0, 50, 30))

  def enterEvent(self, event):
    if not self.mobile_mode:
      self.setPixmap(self.full_pixmap.copy(0, 0, 100, 30))
    super().enterEvent(event)

  def leaveEvent(self, event):
    if not self.mobile_mode:
      self.setPixmap(self.full_pixmap.copy(0, 0, 50, 30))
    super().leaveEvent(event)

class AccountTree(QTreeWidget):
  status_min_width = 165

  def resizeEvent(self, event):
    super().resizeEvent(event)
    self.fit_status()

  def fit_status(self):
    if self.columnCount() >= 4:
      others = self.header().length() - self.columnWidth(3)
      self.setColumnWidth(3, max(self.status_min_width, self.viewport().width() - others))


# 탭 내부 위젯 및 레이아웃
class TabContents(QWidget):
  command_requested = pyqtSignal(str, str, str)
  buttons_changed = pyqtSignal(str, object)
  selection_changed = pyqtSignal(str, object)
  resolve_requested = pyqtSignal(str, int, str, bool)
  reset_requested = pyqtSignal(str)
  interval_requested = pyqtSignal(str, int)
  status_requested = pyqtSignal(str, bool)
  account_requested = pyqtSignal(str)

  def __init__(self,tab_name, tab_container, tab_contents):
    super().__init__()
    self.tab_name = tab_name  # 탭 이름 설정
    self.tab_container = tab_container
    self.rowId={} #{"아이디":rowId}
    self.tab_contents=tab_contents  # 전체 PC 명령 및 탭 접근에 사용
    
    self.mobile_mode = False
    self.button_columns = 8
    self.result_columns = []
    self.tree_widget = AccountTree()
    self.tree_widget.setHeaderLabels(["", "캐릭터", "최근 시각", "현재 상태"])
    self.tree_widget.setAlternatingRowColors(True)
    self.tree_widget.setUniformRowHeights(True)
    self.tree_widget.setMinimumHeight(108)
    self.tree_widget.setRootIsDecorated(False)
    self.tree_widget.setItemsExpandable(False)
    self.tree_widget.setExpandsOnDoubleClick(False)
    header = self.tree_widget.header()
    header.setStretchLastSection(False)
    header.setSectionResizeMode(0, QHeaderView.Fixed)
    header.resizeSection(0, 44)
    header.resizeSection(1, 120)
    header.resizeSection(2, 145)
    header.setSectionResizeMode(3, QHeaderView.Fixed)
    self.tree_widget.itemChanged.connect(self.on_check_allOrnot)

    self.setup_buttons()
    self.activity = ActivityPanel(self)
    self.activity.update_tree()
    self.buttons_changed.connect(self.activity.update_tree)
    self.json_editor = JsonEditor(self.tab_name, self.tab_container, self)
    self.json_editor.setFixedWidth(350)

    self.button_scroll = QScrollArea()
    self.button_scroll.setFrameShape(QScrollArea.NoFrame)
    self.button_scroll.setWidgetResizable(True)
    self.button_scroll.setWidget(self.button_panel)
    self.button_scroll.setMinimumHeight(135)
    self.sections = QSplitter(Qt.Vertical)
    self.sections.setChildrenCollapsible(False)
    self.sections.addWidget(self.tree_widget)
    self.sections.addWidget(self.activity)
    self.sections.addWidget(self.button_scroll)
    self.sections.setSizes([184, 142, 442])
    self.tab_layout = QHBoxLayout(self)
    self.tab_layout.setContentsMargins(6, 6, 6, 4)
    self.mobile_toolbar = QWidget()
    toolbar = QHBoxLayout(self.mobile_toolbar)
    toolbar.setContentsMargins(0, 0, 0, 0)
    self.mobile_history_btn = QPushButton("상세 실행 이력")
    self.mobile_history_btn.clicked.connect(self.open_activity)
    self.mobile_results_btn = QPushButton("루틴 결과")
    self.mobile_results_btn.setCheckable(True)
    self.mobile_results_btn.toggled.connect(self.sync_result_columns)
    self.mobile_images_btn = QPushButton("스크린샷 보기")
    self.mobile_images_btn.clicked.connect(self.open_images)
    for button in (self.mobile_history_btn, self.mobile_results_btn, self.mobile_images_btn):
      button.setMinimumHeight(64)
      toolbar.addWidget(button, 1)
    self.mobile_toolbar.hide()

    body = QWidget()
    body_layout = QVBoxLayout(body)
    body_layout.setContentsMargins(0, 0, 0, 0)
    body_layout.setSpacing(4)
    body_layout.addWidget(self.mobile_toolbar)
    body_layout.addWidget(self.sections, 1)
    self.tab_layout.addWidget(body, 1)
    self.tab_layout.addWidget(self.json_editor)

    self.activity_dialog, self.activity_dialog_layout = self.mobile_dialog("상세 실행 이력")
    self.image_dialog, image_dialog_layout = self.mobile_dialog("스크린샷")
    self.image_scroll = QScrollArea()
    self.image_scroll.setWidgetResizable(True)
    image_dialog_layout.insertWidget(0, self.image_scroll, 1)
    self.image_empty_label = QLabel("수신된 스크린샷 없음")
    image_dialog_layout.insertWidget(0, self.image_empty_label)
    self.image_empty_label.hide()

  def mobile_dialog(self, title):
    dialog = QDialog(self)
    dialog.setWindowTitle(f"{self.tab_name} · {title}")
    layout = QVBoxLayout(dialog)
    close = QPushButton("닫기")
    close.setMinimumHeight(64)
    close.clicked.connect(dialog.reject)
    layout.addWidget(close)
    return dialog, layout

  def open_mobile_dialog(self, dialog):
    window = self.window()
    dialog.resize(int(window.width() * 0.94), int(window.height() * 0.75))
    dialog.open()

  def open_activity(self):
    self.open_mobile_dialog(self.activity_dialog)

  def open_images(self):
    self.image_empty_label.setVisible(self.image_main_layout.count() == 0)
    self.open_mobile_dialog(self.image_dialog)

  def sync_result_columns(self, *args):
    hidden = self.mobile_mode and not self.mobile_results_btn.isChecked()
    if self.mobile_mode:
      self.mobile_results_btn.setText("루틴 결과 보기" if hidden else "루틴 결과 숨기기")
    for col in range(4, self.tree_widget.columnCount()):
      self.tree_widget.setColumnHidden(col, hidden)
    self.tree_widget.fit_status()

  def set_mobile_mode(self, enabled, columns=4):
    if self.mobile_mode == enabled:
      return
    self.mobile_mode = enabled
    self.button_columns = columns if enabled else 8
    tree = self.tree_widget
    if enabled:
      # 숨겨진 탭의 실제 높이 대신 QSplitter의 저장된 배치 상태를 보존한다.
      self.desktop_section_state = self.sections.saveState()
      self.desktop_columns = {
        tree.headerItem().text(c): tree.columnWidth(c) for c in range(tree.columnCount())
      }
      self.desktop_tree_style = tree.styleSheet()
      self.activity_dialog.setFont(self.font())
      self.image_dialog.setFont(self.font())
      self.activity_dialog_layout.insertWidget(0, self.activity, 1)
      self.activity.show()
      self.image_scroll.setWidget(self.image_panel)
      self.image_panel.show()
      self.image_main_layout.setDirection(QBoxLayout.TopToBottom)
      self.mobile_results_btn.setChecked(False)
      tree.setStyleSheet(self.desktop_tree_style + """
        QTreeWidget::item { height: 60px; }
        QTreeView::indicator { width: 32px; height: 32px; }
      """)
      tree.status_min_width = 280 if columns == 4 else 240
      widths = (64, 200, 180) if columns == 4 else (52, 166, 150)
      for col, width in enumerate(widths):
        tree.setColumnWidth(col, width)
      for col, name in enumerate(self.result_columns, 4):
        tree.setColumnWidth(col, max(145, tree.fontMetrics().horizontalAdvance(name) + 24))
      self.sections.setSizes([390, 610])
    else:
      self.activity_dialog.reject()
      self.image_dialog.reject()
      self.sections.insertWidget(1, self.activity)
      self.activity.show()
      self.image_scroll.takeWidget()
      self.tabContents_layout.addWidget(self.image_panel)
      self.image_panel.show()
      self.image_main_layout.setDirection(QBoxLayout.LeftToRight)
      tree.setStyleSheet(self.desktop_tree_style)
      tree.status_min_width = 165
      for col in range(tree.columnCount()):
        name = tree.headerItem().text(col)
        tree.setColumnHidden(col, False)
        tree.setColumnWidth(col, self.desktop_columns.get(
          name, max(78, tree.fontMetrics().horizontalAdvance(name) + 24)
        ))
    self.sync_result_columns()
    self.mobile_toolbar.setVisible(enabled)
    self.activity.set_mobile_mode(enabled)
    for viewer in self.image_panel.findChildren(ImageViewer):
      viewer.set_mobile_mode(enabled)
    self.status_reset_btn_layout.setDirection(
      QBoxLayout.TopToBottom if enabled else QBoxLayout.LeftToRight)
    self.next_status_label.setWordWrap(enabled)
    self.next_status_label.setSizePolicy(
      QSizePolicy.Expanding if enabled else QSizePolicy.Preferred, QSizePolicy.Preferred)
    for button in (self.set_account_btn, self.reset_button):
      button.setSizePolicy(QSizePolicy.Expanding if enabled else QSizePolicy.Fixed, QSizePolicy.Fixed)
    self.tabContents_layout.removeWidget(self.bundle_group_box)
    self.tabContents_layout.insertWidget(1 if enabled else 4, self.bundle_group_box)
    for grid in (self.dungeon_grid_layout, self.routine_grid_layout,
                 self.setting_grid_layout, self.bundle_grid_layout):
      grid_columns = self.columns_for_grid(grid)
      widgets = [grid.itemAt(i).widget() for i in range(grid.count())]
      for i, widget in enumerate(widgets):
        grid.removeWidget(widget)
        grid.addWidget(widget, i // grid_columns, i % grid_columns)
      grid.setSpacing(8 if enabled else 3)
    self.apply_button_sizes()
    if not enabled:
      self.sections.restoreState(self.desktop_section_state)

  def columns_for_grid(self, grid):
    if self.mobile_mode and self.button_columns == 3 and grid is self.setting_grid_layout:
      return 2
    return self.button_columns

  def apply_button_sizes(self):
    for button in self.button_panel.findChildren(QPushButton):
      button.setFont(self.font())
      if button is self.run_btn:
        button.setFixedSize(110 if self.mobile_mode else 100, 64 if self.mobile_mode else 22)
      else:
        button.setMinimumHeight(64 if self.mobile_mode else 0)
        if button.property("toggle_choice"):
          button.setFixedWidth(68 if self.mobile_mode else 30)
    for menu in self.button_panel.findChildren(QMenu):
      menu.setFont(self.font())

  def on_check_allOrnot(self, item, column):
    if column != 0:
      return
    if item == self.header_item:
      with QSignalBlocker(self.tree_widget):
        for row in self.rowId.values():
          row.setCheckState(0, item.checkState(0))
    elif self.header_item is not None:
      with QSignalBlocker(self.tree_widget):
        all_checked = len(self.selected_names()) == len(self.rowId)
        self.header_item.setCheckState(0, Qt.Checked if all_checked else Qt.Unchecked)
    self.selection_changed.emit(self.tab_name, self.selected_names())

  def selected_names(self):
    return [name for name, row in self.rowId.items() if row.checkState(0) == Qt.Checked]

  def setup_buttons(self):
    self.is_online = False
    self.restart_dialog = None
    self.character_list=None
    self.header_item=None
    self.status_message = ""
    self.active_errors = []
    self.buttonsFromJson={} # JSON 버튼 설정 데이터
    self.button_widgets={}  # 버튼 이름 -> QPushButton 객체
    self.button_group_widgets={}  # 버튼 이름 -> 하위 그룹 버튼
    self.bundle_widgets = {}
    self.animations = {}  #애니메이션 객체를 위한 딕트
    self.tab_icon_state = None
    
    self.run_btn = QPushButton("OFF")
    self.update_status_button_color()
    self.status_check_label = QLabel("Status Check:")
    self.run_btn.setContextMenuPolicy(Qt.CustomContextMenu) # 컨텍스트 메뉴 활성화 (우클릭 이벤트)
    self.run_btn.customContextMenuRequested.connect(self.show_context_menu)
    # self.run_btn.customContextMenuRequested.connect(self.parent_tab.show_context_menu)
    self.run_btn.setFixedSize(100, 22)
    self.run_btn.setCheckable(True)
    self.run_btn.toggled.connect(self.checkStatusRun)
  
    self.client_status_horizontal=QHBoxLayout()
    self.client_status_horizontal.setAlignment(Qt.AlignLeft)
    self.client_status_horizontal.addWidget(self.status_check_label)
    self.client_status_horizontal.addWidget(self.run_btn)
    self.interval_btn = QPushButton()
    self.interval_btn.setToolTip("이 PC의 상태 확인 주기 설정")
    self.interval_btn.clicked.connect(self.edit_interval)
    self.show_interval(STATUS_MINUTES)
    self.client_status_horizontal.addWidget(self.interval_btn)
    self.next_status_label = QLabel()
    self.client_status_horizontal.addWidget(self.next_status_label)

    #reset and Set Account buttons
    self.reset_button = QPushButton("reset")
    self.reset_button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    self.reset_button.setShortcut("F1")
    self.reset_button.setToolTip("단축키(F1)")
    self.reset_button.clicked.connect(self.reset_status_and_log)
    self.set_account_btn=QPushButton("Set Account")
    self.set_account_btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    self.set_account_btn.clicked.connect(self.set_account_fct)
    self.set_account_btn.setContextMenuPolicy(Qt.CustomContextMenu)
    self.set_account_btn.customContextMenuRequested.connect(self.show_context_menu)

    self.status_reset_btn_layout = QHBoxLayout()  #status 라벨과 reset 버튼 메인 레이아웃
    self.status_reset_btn_layout.addLayout(self.client_status_horizontal)
    account_buttons = QHBoxLayout()
    account_buttons.addWidget(self.set_account_btn)
    account_buttons.addWidget(self.reset_button)
    self.status_reset_btn_layout.addLayout(account_buttons)

    #버튼 그룹박스 위젯에 각각 grid layout 세팅
    self.dungeon_grid_layout = QGridLayout()
    self.routine_grid_layout = QGridLayout()
    self.setting_grid_layout = QGridLayout()
    self.bundle_grid_layout = QGridLayout()
    self.bundle_group_box = QGroupBox("묶음")
    self.bundle_group_box.setLayout(self.bundle_grid_layout)
    self.dungeon_group_btn_layout=QGroupBox("던전")
    self.dungeon_group_btn_layout.setLayout(self.dungeon_grid_layout)
    self.routine_group_btn_layout=QGroupBox("루틴")
    self.routine_group_btn_layout.setLayout(self.routine_grid_layout)
    self.setting_group_btn_layout=QGroupBox("세팅")
    self.setting_group_btn_layout.setLayout(self.setting_grid_layout)

    #메인 레이아웃에 세팅
    self.tabContents_layout=QVBoxLayout() #여기서는 이게 main layout이다. 이게 main gui에서 원하는 곳에 위치하면된다
    self.tabContents_layout.setContentsMargins(0, 2, 0, 0)
    self.tabContents_layout.setSpacing(3)
    self.tabContents_layout.addLayout(self.status_reset_btn_layout)
    self.tabContents_layout.addWidget(self.dungeon_group_btn_layout)
    self.tabContents_layout.addWidget(self.routine_group_btn_layout)
    self.tabContents_layout.addWidget(self.setting_group_btn_layout)
    self.tabContents_layout.addWidget(self.bundle_group_box)

    self.image_panel = QWidget()
    self.image_main_layout = QHBoxLayout(self.image_panel)
    self.image_main_layout.setContentsMargins(0, 0, 0, 0)
    self.tabContents_layout.addWidget(self.image_panel)

    self.button_panel = QWidget()
    self.button_panel.setLayout(self.tabContents_layout)
    self.load_buttons()  #default button 생성

  def show_interval(self, minutes):
    self.interval_minutes = minutes
    self.interval_btn.setText(f"{minutes}분")

  def edit_interval(self):
    minutes, ok = QInputDialog.getInt(
      self, f"{self.tab_name} 상태 확인", "실행 주기(분)",
      self.interval_minutes, 1, MAX_STATUS_MINUTES
    )
    if ok and minutes != self.interval_minutes:
      self.interval_requested.emit(self.tab_name, minutes)

  def checkStatusRun(self, checked):
    self.status_requested.emit(self.tab_name, checked)

  def show_status_schedule(self, next_time, next_button):
    checked = next_time is not None
    self.status_message = f"다음 실행 {next_time}" if checked else ""
    if checked and next_button == "아이템분해":
      self.status_message += " (아이템분해)"
    self.next_status_label.setText(self.status_message)
    with QSignalBlocker(self.run_btn):
      self.run_btn.setChecked(checked)
    self.run_btn.setText("ON" if checked else "OFF")
    self.update_status_button_color()
    self.update_tab_status()

  def update_status_button_color(self, color=None):
    if color is None:
      animation = self.animations.get("status_check_button")
      if animation is not None:
        color = animation.currentValue()
    self.set_button_style(self.run_btn, utils.toggle_button_style(
      bool(self.status_message), color.name() if color is not None else None
    ))

  @staticmethod
  def set_button_style(button, style):
    if button.styleSheet() != style:
      button.setStyleSheet(style)

  def update_tab_status(self):
    index = self.tab_container.indexOf(self)
    if index < 0:
      return
    error = bool(self.active_errors)
    checking = bool(self.status_message)
    # 접속/상태 확인이 바뀔 때만 아이콘을 갱신한다.
    bar = self.tab_container.tabBar()
    icon_state = (checking, self.is_online)
    if self.tab_icon_state != icon_state:
      self.tab_container.setTabIcon(index, bar.status_icon(*icon_state))
      self.tab_icon_state = icon_state
    color = QColor('#cb3b39') if error else bar.palette().windowText().color()
    if bar.tabTextColor(index) != color:
      bar.setTabTextColor(index, color)
    tooltip = ' · '.join([
      '상태 확인 ON' if checking else '상태 확인 OFF',
      '접속 중' if self.is_online else '미접속',
      '오류 있음' if error else '오류 없음'
    ])
    if self.tab_container.tabToolTip(index) != tooltip:
      self.tab_container.setTabToolTip(index, tooltip)

  def load_buttons(self): #json으로 저장 되어 있는 버튼 로드.
    try:
      button_data = utils.load_button_json(f"./json_files/PC_buttons/{self.tab_name}_btn.json")
    except FileNotFoundError:
      print(f"{self.tab_name} JSON 파일이 없음")
      return
    except ValueError as e:
      print(f"{self.tab_name} JSON 파일의 형식이 잘못됨: {e}")
      return

    # 실행 중인 버튼은 재생성 전에 애니메이션을 정리하고 새 위젯에 복원
    running_buttons = [name for name in self.animations if name in self.button_widgets]
    for name in running_buttons:
      animation = self.animations.pop(name)
      animation.stop()
      animation.deleteLater()

    self.buttonsFromJson = button_data
    self.buttons_changed.emit(self.tab_name, button_data)
    self.button_widgets.clear()
    self.button_group_widgets.clear()
    self.create_button(self.dungeon_grid_layout, button_data.get("던전", {}))
    self.create_button(self.routine_grid_layout, button_data.get("루틴", {}))
    self.create_button(self.setting_grid_layout, button_data.get("세팅", {}))
    self.create_bundle_buttons(button_data.get(utils.BUNDLE_GROUP, {}))
    self.update_rare_tooltip()

    # 위에서 저장해 두었던 running_buttons의 버튼이름으로 애니메이션 다시 시작.
    for name in running_buttons:
      if name in self.button_widgets:
        self.start_animation(name)
    self.update_bundle_status()
    if self.mobile_mode:
      self.apply_button_sizes()

  def create_bundle_buttons(self, bundles):
    layout = self.bundle_grid_layout
    layout.setSpacing(8 if self.mobile_mode else 3)
    layout.setContentsMargins(4, 1, 4, 2)
    while layout.count():
      layout.takeAt(0).widget().deleteLater()
    self.bundle_widgets.clear()
    for i, name in enumerate(bundles):
      button = QPushButton(name)
      button.setMinimumWidth(80)
      button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
      button.setProperty("command_name", name)
      button.setContextMenuPolicy(Qt.CustomContextMenu)
      button.customContextMenuRequested.connect(self.show_context_menu)
      button.clicked.connect(lambda checked=False, n=name: self.send_command_to_client(n))
      self.bundle_widgets[name] = button
      layout.addWidget(button, i // self.button_columns, i % self.button_columns)
    self.bundle_group_box.setVisible(bool(bundles))

  def update_bundle_status(self):
    bundles = self.buttonsFromJson.get(utils.BUNDLE_GROUP, {})
    for name, button in self.bundle_widgets.items():
      commands = bundles[name]["commands"]
      running = [command for command in commands if command in self.animations]
      button.setEnabled(not running)
      button.setText(f"{name} ({len(running)})" if running else name)
      self.set_button_style(button, "background-color: #c9ace6; color: black;" if running else "")
      tooltip = " → ".join(commands)
      if running:
        tooltip += "\n실행 중: " + ", ".join(running)
      button.setToolTip(tooltip)

  def create_button(self, grid_layout, button_configs):
    columns = self.columns_for_grid(grid_layout)
    grid_layout.setSpacing(8 if self.mobile_mode else 3)
    grid_layout.setContentsMargins(4, 1, 4, 2)

    while grid_layout.count():
      item = grid_layout.takeAt(0)
      widget = item.widget()
      if widget:
        widget.deleteLater()

    created = set()
    subgroup_menus = {}
    i = 0

    for button_name in button_configs:
      if button_name in created:
        continue

      name = None
      command_names = [button_name]

      if button_name.endswith("ON"):
        name = button_name[:-2]
      elif button_name.endswith("OFF"):
        name = button_name[:-3]

      if name and (
        name + "ON" in button_configs
        and name + "OFF" in button_configs
      ):
        on_name = name + "ON"
        off_name = name + "OFF"

        widget = self.create_on_off_button(
          name, on_name, off_name
        )

        command_names = [on_name, off_name]
        created.update(command_names)

      else:
        config = button_configs[button_name]
        display_name = config.get("display_name") if config.get("subgroup") else ""
        widget = QPushButton(display_name or button_name)
        if display_name:
          widget.setProperty("command_name", button_name)
        widget.setMinimumWidth(80)
        widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.button_widgets[button_name] = widget

        widget.setContextMenuPolicy(Qt.CustomContextMenu)
        widget.customContextMenuRequested.connect(
          self.show_context_menu
        )

        widget.clicked.connect(
          lambda checked=False, name=button_name:
            self.send_command_to_client(name)
        )

      subgroup = next(
        (button_configs[n]["subgroup"] for n in command_names
         if button_configs[n].get("subgroup")), ""
      )

      if subgroup:
        if subgroup not in subgroup_menus:
          group_btn = QPushButton(subgroup)
          group_btn.setMinimumWidth(80)
          group_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
          group_btn.setProperty("subgroup_name", subgroup)
          menu = QMenu(group_btn)
          group_btn.setMenu(menu)
          subgroup_menus[subgroup] = group_btn, menu
          grid_layout.addWidget(group_btn, i // columns, i % columns)
          i += 1

        group_btn, menu = subgroup_menus[subgroup]
        action = QWidgetAction(menu)
        action.setDefaultWidget(widget)
        menu.addAction(action)

        for command_name in command_names:
          self.button_group_widgets[command_name] = group_btn

        self.button_widgets[button_name].clicked.connect(menu.close)
      else:
        grid_layout.addWidget(widget, i // columns, i % columns)
        i += 1

  def create_on_off_button(self, name, on_name, off_name):
    widget = QWidget()
    layout = QHBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)

    command_btn = QPushButton(name)
    on_btn = QPushButton("ON")
    off_btn = QPushButton("OFF")

    on_btn.setCheckable(True)
    off_btn.setCheckable(True)

    group = QButtonGroup(widget)
    group.addButton(on_btn)
    group.addButton(off_btn)
    group.setExclusive(True)

    on_btn.setProperty("toggle_choice", True)
    off_btn.setProperty("toggle_choice", True)
    on_btn.setFixedWidth(68 if self.mobile_mode else 30)
    off_btn.setFixedWidth(68 if self.mobile_mode else 30)
    on_btn.setChecked(True)

    command_btn.setProperty("command_name", on_name)

    on_btn.toggled.connect(
      lambda checked: command_btn.setProperty(
        "command_name", on_name if checked else off_name
      )
    )

    command_btn.clicked.connect(
      lambda: self.send_command_to_client(
        command_btn.property("command_name")
      )
    )

    command_btn.setContextMenuPolicy(Qt.CustomContextMenu)
    command_btn.customContextMenuRequested.connect(
      self.show_context_menu
    )

    self.button_widgets[on_name] = command_btn
    self.button_widgets[off_name] = command_btn

    layout.addWidget(command_btn)
    layout.addWidget(on_btn)
    layout.addWidget(off_btn)

    return widget
  
  def send_command_to_client(self, btn_name, source="button"):
    widget = self.bundle_widgets.get(btn_name) or self.get_button_widget(btn_name)
    if widget is None:
      utils.logging.warning("%s: 없는 버튼 %s", self.tab_name, btn_name)
      return
    if widget.property("command_name") is not None and not widget.isEnabled():
      return

    if btn_name == "재시작":
      if not self.is_online or self.restart_dialog is not None:
        return
      msg_box = QMessageBox(self)
      self.restart_dialog = msg_box
      msg_box.setWindowTitle("확인")
      msg_box.setText(f"{self.tab_name} 컴퓨터 재시작을 예약하시겠습니까?")
      msg_box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
      msg_box.setDefaultButton(QMessageBox.No)
      msg_box.setAttribute(Qt.WA_DeleteOnClose)

      def on_messagebox_closed(result):
        self.restart_dialog = None
        if result == QMessageBox.Yes and self.is_online:
          self.command_requested.emit(self.tab_name, btn_name, source)

      msg_box.finished.connect(on_messagebox_closed)
      msg_box.open()
      return

    self.command_requested.emit(self.tab_name, btn_name, source)

#---버튼 애니메이션 기능
  def get_button_widget(self, button_name):
    if button_name == "status_check_button":
      return self.run_btn
    return self.button_widgets.get(button_name)

  def start_animation(self, button_name):
    button = self.get_button_widget(button_name)
    if button is None:
      return

    # 같은 버튼의 기존 애니메이션을 중지하고 새로 시작
    previous = self.animations.pop(button_name, None)
    if previous is not None:
      previous.stop()
      previous.deleteLater()

    # 버튼 클릭 비활성화 (중복 클릭 방지)
    button.setEnabled(False)
    
    # 애니메이션 생성
    animation = QVariantAnimation(
         self,
         startValue=QColor(255, 255, 255),  # 흰색 (원래 상태)
        endValue=QColor(128, 0, 128),  # 보라색
     )
    animation.setDuration(2000)
    animation.setLoopCount(-1)
    last_frame = None

    def update_color(color):
      nonlocal last_frame
      # 색상 변화는 유지하되 매 프레임마다 스타일을 재계산하지 않는다.
      frame = animation.currentLoopTime() // 80
      if frame == last_frame:
        return
      last_frame = frame
      if button is self.run_btn:
        self.update_status_button_color(color)
      else:
        self.set_button_style(button, f"background-color: {color.name()};")

    animation.valueChanged.connect(update_color)
    self.animations[button_name] = animation
    button.installEventFilter(self)
    animation.start()
    update_color(animation.currentValue())
    if not button.isVisible():
      animation.pause()

    self.update_subgroup_status(button_name)
    self.update_bundle_status()

  def eventFilter(self, watched, event):
    # 숨겨진 PC 탭과 닫힌 하위 메뉴의 버튼은 실행 상태만 보존한다.
    if event.type() in (QEvent.Show, QEvent.Hide):
      for name, animation in self.animations.items():
        if self.get_button_widget(name) is not watched:
          continue
        if event.type() == QEvent.Hide and animation.state() == QAbstractAnimation.Running:
          animation.pause()
        elif event.type() == QEvent.Show and animation.state() == QAbstractAnimation.Paused:
          animation.resume()
    return super().eventFilter(watched, event)

  def update_subgroup_status(self, button_name):
    group_btn = self.button_group_widgets.get(button_name)
    if group_btn is None:
      return

    running = [
      name for name in self.animations
      if self.button_group_widgets.get(name) is group_btn
    ]
    subgroup = group_btn.property("subgroup_name")
    if running:
      group_btn.setText(f"{subgroup} ({len(running)})")
      self.set_button_style(group_btn, "background-color: #c9ace6; color: black;")
      group_btn.setToolTip("실행 중: " + ", ".join(running))
    else:
      group_btn.setText(subgroup)
      self.set_button_style(group_btn, "")
      group_btn.setToolTip("")

  def stop_animation(self,btn_name):
    animation = self.animations.pop(btn_name, None)
    if animation is not None:
      animation.stop()
      animation.deleteLater()

    button = self.get_button_widget(btn_name)
    if button is not None:
      if not any(self.get_button_widget(name) is button for name in self.animations):
        button.removeEventFilter(self)
      if button is self.run_btn:
        self.update_status_button_color()
      else:
        self.set_button_style(button, "background-color: none;")
      button.setEnabled(True)
    self.update_subgroup_status(btn_name)
    self.update_bundle_status()

  def stop_all_animations(self):
    for btn_name in list(self.animations):
      self.stop_animation(btn_name)

  def update_error_row(self, row, errors, previous):
    old_messages = {r[5] or "미해결 오류" for r in previous}
    if not row.text(3) or row.text(3).removeprefix("루틴 실행 오류: ") in old_messages:
      row.setText(3, (errors[0][5] or "미해결 오류") if errors else "")
      row.setText(2, errors[0][6][:16] if errors else "")
    foreground = QBrush(QColor("#cb3b39")) if errors else QBrush()
    if row.foreground(3) != foreground:
      row.setForeground(3, foreground)
    tips = []
    for r in errors:
      routine = "Status Check" if r[3] == STATUS_BUTTON else r[3]
      tips.append(f"{routine} · {r[5]}")
    row.setToolTip(3, "\n".join(tips) or row.text(3))

  def show_errors(self, records):
    previous = {}
    for record in self.active_errors:
      previous.setdefault(record[2], []).append(record)
    current = {}
    for record in records:
      current.setdefault(record[2], []).append(record)
    self.active_errors = records
    for name, row in self.rowId.items():
      self.update_error_row(row, current.get(name, ()), previous.get(name, ()))
    self.update_tab_status()

  def reset_status_and_log(self):
    self.reset_requested.emit(self.tab_name)
    with QSignalBlocker(self.tree_widget):
      for row in self.rowId.values():
        row.setText(2, "")
        row.setText(3, "")
        row.setToolTip(3, "")
        row.setCheckState(0, Qt.Checked)
      if self.header_item is not None:
        self.header_item.setCheckState(0, Qt.Checked)
    self.selection_changed.emit(self.tab_name, self.selected_names())
    self.activity.show_all()
    self.update_tab_status()

  def set_account_fct(self):
    self.account_requested.emit(self.tab_name)

  def rare_mask(self):
    for group in utils.COMMAND_GROUPS:
      config = self.buttonsFromJson.get(group, {}).get(utils.RARE_ON)
      if config is not None:
        return config["charging"]
    return None

  def rare_condition_text(self):
    mask = self.rare_mask()
    return ", ".join(str(i) for i, bit in enumerate(utils.RARE_CONDITIONS, 1) if mask & bit)

  def update_rare_tooltip(self):
    button = self.button_widgets.get(utils.RARE_ON)
    if button is not None:
      button.setToolTip(f"희귀분해 ON 조건: {self.rare_condition_text()}\n우클릭으로 조건 선택")

  def choose_rare_conditions(self):
    dialog = QDialog(self)
    dialog.setWindowTitle("희귀분해 조건 선택")
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel(f"{self.tab_name} 기준 · 조건 선택 후 저장"))
    mask = self.rare_mask()
    checks = []
    for i, bit in enumerate(utils.RARE_CONDITIONS, 1):
      check = QCheckBox(f"조건 {i}")
      check.setChecked(bool(mask & bit))
      layout.addWidget(check)
      checks.append(check)

    buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
    current = buttons.addButton("현재 PC 저장", QDialogButtonBox.AcceptRole)
    all_pcs = buttons.addButton("전체 PC 저장", QDialogButtonBox.AcceptRole)
    current.clicked.connect(lambda: dialog.done(1))
    all_pcs.clicked.connect(lambda: dialog.done(2))
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)

    def update_enabled():
      enabled = any(check.isChecked() for check in checks)
      current.setEnabled(enabled)
      all_pcs.setEnabled(enabled)

    for check in checks:
      check.toggled.connect(update_enabled)
    update_enabled()
    choice = dialog.exec_()
    mask = sum(bit for bit, check in zip(utils.RARE_CONDITIONS, checks) if check.isChecked())
    dialog.deleteLater()
    if choice not in (1, 2):
      return
    targets = self.tab_contents.values() if choice == 2 else (self,)
    failed = []
    for target in targets:
      if target.rare_mask() is None:
        continue
      try:
        target.json_editor.save_rare_options(mask)
      except (OSError, ValueError) as e:
        failed.append(f"{target.tab_name}: {e}")
    if failed:
      QMessageBox.warning(self, "조건 저장 오류", "\n".join(failed))

  #---컨텍스트 메뉴 (버튼 오른쪽 클릭 메뉴 및 동작)
  def show_context_menu(self, position):
    clicked_button = self.sender()  # 이벤트를 보낸 버튼
    if not clicked_button:  
        return
    button_name = (
      clicked_button.property("command_name")
      or clicked_button.text()
    )
    
    # QMenu 생성
    menu = QMenu(self)
    if self.mobile_mode:
      menu.setFont(self.font())
      menu.setStyleSheet("QMenu::item { padding: 12px 18px; }")
    # 메뉴 항목 추가
    action1 = menu.addAction(f"{button_name} 실행")
    conditions = None
    if button_name in (utils.RARE_ON, utils.RARE_OFF) and self.rare_mask() is not None:
      conditions = menu.addAction(f"조건 선택... (현재: {self.rare_condition_text()})")

    # 클릭된 버튼의 위치를 전역 좌표로 변환
    global_position = clicked_button.mapToGlobal(position)  #오른쪽 클릭 했을 때 메뉴가 나오는 마우스 좌표

    # 메뉴 실행
    action = menu.exec_(global_position)
    menu.deleteLater()

    # 선택된 항목 확인
    if conditions is not None and action == conditions:
      self.choose_rare_conditions()
    elif action == action1:
      for computer_id in self.tab_contents.keys():
        if button_name in self.bundle_widgets:
          target = self.tab_contents[computer_id]
          if button_name in target.bundle_widgets:
            target.send_command_to_client(button_name, "all_pcs")
        elif button_name == "OFF":
          self.tab_contents[computer_id].checkStatusRun(True)
        elif button_name =="ON":
          self.tab_contents[computer_id].checkStatusRun(False)
        elif button_name == "Set Account":
          self.tab_contents[computer_id].set_account_fct()
        elif button_name not in self.tab_contents[computer_id].bundle_widgets:
          self.tab_contents[computer_id].send_command_to_client(button_name, "all_pcs")

class PcTabBar(QTabBar):
  def __init__(self, parent=None):
    super().__init__(parent)
    self.mobile_mode = False
    self.desktop_elide_mode = self.elideMode()
    self.status_icons = {}
    self.tab_width_key = None

  def status_icon(self, checking, online):
    key = (checking, online)
    if key not in self.status_icons:
      pixmap = QPixmap(56, 32)
      pixmap.setDevicePixelRatio(2)
      pixmap.fill(Qt.transparent)
      painter = QPainter(pixmap)
      painter.setRenderHint(QPainter.Antialiasing)
      muted = QColor('#98a2af')
      green = QColor('#158457')
      red = QColor('#cb3b39')
      painter.setPen(QPen(green if checking else muted, 2))
      if checking:
        painter.drawLine(1, 8, 5, 12)
        painter.drawLine(5, 12, 12, 4)
      else:
        painter.drawLine(2, 8, 11, 8)
      painter.setPen(Qt.NoPen)
      painter.setBrush(green if online else red)
      painter.drawEllipse(15, 3, 10, 10)
      painter.end()
      self.status_icons[key] = QIcon(pixmap)
    return self.status_icons[key]

  def set_mobile_mode(self, enabled, font):
    self.mobile_mode = enabled
    font = QFont(font)
    if enabled:
      self.desktop_elide_mode = self.elideMode()
      font.setPointSize(20)
    self.setFont(font)
    self.setStyleSheet(
      "QTabBar::tab { min-height: 60px; padding: 4px 2px; } "
      "QTabBar::scroller { width: 64px; }" if enabled else "")
    self.setElideMode(Qt.ElideNone if enabled else self.desktop_elide_mode)
    self.updateGeometry()

  def mobile_tab_width(self):
    # 모든 PC의 탭을 동일한 너비로 유지하고, 좁은 화면에서는 스크롤한다.
    labels = tuple(self.tabText(i) for i in range(self.count()))
    key = (self.font().key(), labels)
    if key != self.tab_width_key:
      metrics = self.fontMetrics()
      self.tab_text_width = max(metrics.horizontalAdvance(label) for label in labels)
      self.tab_width_key = key
    available = self.parentWidget().width() - 4
    return max(120, self.tab_text_width + self.iconSize().width() + 16,
               available // self.count())

  def sizeHint(self):
    size = super().sizeHint()
    if self.mobile_mode and self.count():
      size.setWidth(self.mobile_tab_width() * self.count())
    return size

  def tabSizeHint(self, index):
    size = super().tabSizeHint(index)
    if self.mobile_mode and self.count():
      size.setWidth(self.mobile_tab_width())
    return size

  def minimumTabSizeHint(self, index):
    if self.mobile_mode:
      return self.tabSizeHint(index)
    return super().minimumTabSizeHint(index)


class Tab(QWidget): 
  def __init__(self, tab_count):
    super().__init__()
    self.tab_container = QTabWidget()
    self.tab_container.setTabBar(PcTabBar(self.tab_container))
    self.tab_container.setIconSize(QSize(28, 16))
    self.tab_layout = QVBoxLayout()
    self.tab_layout.setContentsMargins(0, 0, 0, 0)
    self.nameList=[]
    self.character_list=None
    
    # --- 탭 추가 ---
    self.tab_contents = {}  # 탭 객체 딕트 {"PC01":탭 객체}
    self.create_tabs(tab_count, self.tab_container)

    # JSON Editor 표시/숨기기
    self.mobile_mode = False
    self.json_toggle_btn = QPushButton("JSON Editor")
    self.json_toggle_btn.setCheckable(True)
    self.json_toggle_btn.toggled.connect(self.toggle_json_editor)

    self.tab_container.setCornerWidget(
      self.json_toggle_btn, Qt.TopRightCorner
    )

    self.toggle_json_editor(False)

    self.tab_layout.addWidget(self.tab_container)
    self.setLayout(self.tab_layout)
    self.image_widgets={}

  def set_mobile_mode(self, enabled, columns=4):
    self.mobile_mode = enabled
    bar = self.tab_container.tabBar()
    bar.setUsesScrollButtons(True)
    self.tab_container.setIconSize(QSize(28, 20) if enabled else QSize(28, 16))
    self.tab_container.setCornerWidget(None if enabled else self.json_toggle_btn, Qt.TopRightCorner)
    self.json_toggle_btn.setVisible(not enabled)
    self.toggle_json_editor(self.json_toggle_btn.isChecked() and not enabled)
    font = self.font()
    self.tab_container.setFont(font)
    bar.set_mobile_mode(enabled, font)
    for tab in self.tab_contents.values():
      tab.setFont(font)
      tab.set_mobile_mode(enabled, columns)
      if not enabled:
        # 숨겨진 JSON 편집기의 확대된 레이아웃 크기를 데스크톱 복귀 전에 갱신한다.
        for layout in reversed(tab.json_editor.findChildren(QLayout)):
          layout.invalidate()
        tab.json_editor.updateGeometry()
        tab.tab_layout.invalidate()

  def create_tabs(self, tab_count, tab_container):
    for i in range(1, tab_count + 1):
      tab_name = f"PC{i:02d}"
      tab = TabContents(tab_name, tab_container, self.tab_contents)
      tab_container.addTab(tab, tab_name)
      self.tab_contents[tab_name] = tab
      tab.update_tab_status()

  def addLog(self, log, name, time, status_msg, PC_id):
    tab = self.tab_contents.get(PC_id)
    if tab is None:
      utils.logging.warning("등록되지 않은 PC 로그: %s", PC_id)
      return
    name, log = str(name), str(log)
    row = tab.rowId.get(name)
    if row is None:
      return
    row.setText(2, time)
    row.setText(3, log)
    errors = [r for r in tab.active_errors if r[2] == name]
    tab.update_error_row(row, errors, errors)

  def set_account(self, PC_id, character_list, selected=None):
    tab = self.tab_contents[PC_id]
    # 서버가 새 계정 수신 시 전체 선택을 초기화하므로 행 생성 중 중간 상태는 보내지 않는다.
    with QSignalBlocker(tab.tree_widget):
      tab.rowId.clear()
      tab.tree_widget.clear()
      tab.character_list = character_list
      tab.header_item = None
      if character_list is None:
        tab.activity.show_all()
        tab.update_tab_status()
        return
      tab.header_item = QTreeWidgetItem(["", "전체 선택"])
      tab.header_item.setFlags(tab.header_item.flags() | Qt.ItemIsUserCheckable)
      selected = set(character_list if selected is None else selected)
      all_selected = len(selected) == len(character_list)
      tab.header_item.setCheckState(0, Qt.Checked if all_selected else Qt.Unchecked)
      tab.tree_widget.addTopLevelItem(tab.header_item)
      for index, name in enumerate(character_list, 1):
        row = QTreeWidgetItem(["", f"{index}. {name}"])
        row.setData(1, Qt.UserRole, name)
        row.setFlags(row.flags() | Qt.ItemIsUserCheckable)
        row.setCheckState(0, Qt.Checked if name in selected else Qt.Unchecked)
        tab.tree_widget.addTopLevelItem(row)
        tab.rowId[name] = row

    if tab.activity.character and tab.activity.character not in tab.rowId:
      tab.activity.show_all()
    tab.activity.update_tree()
    tab.show_errors(tab.active_errors)

  def client_status_label(self, status, PC_id):
    tab = self.tab_contents[PC_id]
    tab.is_online = status == "ON"
    if not tab.is_online and tab.restart_dialog is not None:
      tab.restart_dialog.reject()

    tab.update_tab_status()

  def start_animation(self, btn_name, computer_id):
    self.tab_contents[computer_id].start_animation(btn_name)

  def stop_animation(self, btn_name, computer_id):
    self.tab_contents[computer_id].stop_animation(btn_name)

  def stop_all_animations(self, computer_id):
    self.tab_contents[computer_id].stop_all_animations()

  def image_layout(self, _character_name, time, image_path, computer_id):
    # 수직 레이아웃 생성
    image_vertical_box = QVBoxLayout()

    # 앞부분 "리니지2M l " 같은 패턴을 제거 (없어도 그대로 반환 → 안전)
    character_name = re.sub(r"^리니지2M\s*l\s*", "", _character_name).strip()

    # 혹시나 완전 빈 문자열이면 원본 그대로 사용
    if not character_name:
        character_name = _character_name

    if character_name in self.image_widgets:
        self.image_widgets[character_name][0].setText(character_name)
        self.image_widgets[character_name][1].setText(time)
        self.image_widgets[character_name][2].set_pixmap()
    else:
        self.image_widgets[character_name] = []

        # 캐릭터 이름 QLabel
        name_label = QLabel(character_name)
        image_vertical_box.addWidget(name_label)
        self.image_widgets[character_name].append(name_label)

        # 시간 QLabel
        time_label = QLabel(time)
        image_vertical_box.addWidget(time_label)
        self.image_widgets[character_name].append(time_label)

        # 이미지 뷰어
        image_viewer = ImageViewer(image_path)
        image_viewer.mobile_mode = self.tab_contents[computer_id].mobile_mode
        image_viewer.set_pixmap()
        image_vertical_box.addWidget(image_viewer)
        self.image_widgets[character_name].append(image_viewer)

        tab = self.tab_contents[computer_id]
        tab.image_main_layout.addLayout(image_vertical_box)
        tab.image_empty_label.hide()

  def toggle_json_editor(self, checked):
    for tab_content in self.tab_contents.values():
      tab_content.json_editor.setVisible(checked and not self.mobile_mode)


