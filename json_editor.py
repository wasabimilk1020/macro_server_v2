import json
from PyQt5.QtWidgets import (
  QWidget, QVBoxLayout, QTableWidget, QTableWidgetItem, QPushButton, QHBoxLayout, QLabel, QGroupBox, QMessageBox
)
from PyQt5.QtCore import Qt, QSignalBlocker, pyqtSlot
import utils

class JsonEditor(QWidget):
  def __init__(self, tab_name, tab_widget, tab_content):
    super().__init__()
    self.tab_name = tab_name  # 탭 이름
    self.tab_widget = tab_widget
    self.tab_content = tab_content  # TabContents 객체 참조
    self.json_file = f"./json_files/PC_buttons/{tab_name}_btn.json"
    self.tables = {}  # 각 카테고리 테이블
    self.json_editor_layout = QVBoxLayout()
    self.table_layout = QVBoxLayout()
    self.json_editor_layout.addLayout(self.table_layout)

    # 초기화: 모든 탭 생성
    self.setup_tabs()

    # 저장 버튼
    self.save_button = QPushButton("Save Changes")
    self.save_button.setStyleSheet("background-color: green;")
    self.save_button.clicked.connect(self.save_json)  # 현재 탭만 저장
    self.save_all_button = QPushButton("Save All Tabs")
    self.save_all_button.setStyleSheet("background-color: green;")
    self.save_all_button.clicked.connect(lambda checked=False: self.save_json(all_tabs=True))

    save_layout = QHBoxLayout()
    save_layout.addWidget(self.save_button)
    save_layout.addWidget(self.save_all_button)
    self.json_editor_layout.addLayout(save_layout)
    self.setLayout(self.json_editor_layout)
        
    # # 탭 변경 시그널 연결
    # self.tab_widget.currentChanged.connect(self.on_tab_changed)  # 탭 변경 이벤트 연결

  def setup_tabs(self):        
    try:
      tab_data = utils.load_button_json(self.json_file)
    except FileNotFoundError:
      print(f"{self.tab_name} JSON 파일이 없음")
      return
    except ValueError as e:
      print(f"{self.tab_name} JSON 파일의 형식이 잘못됨: {e}")
      return
    self.create_table(self.tab_name, tab_data)


  def create_table(self, tab_name, tab_data):
    """JSON 데이터를 기반으로 탭 생성."""
    for category, items in {**tab_data, utils.BUNDLE_GROUP: tab_data.get(utils.BUNDLE_GROUP, {})}.items():
      group_box = QGroupBox(category)
      group_layout = QVBoxLayout()

      if category == utils.BUNDLE_GROUP:
        table = QTableWidget(len(items), 2)
        table.setHorizontalHeaderLabels(["묶음 이름", "실행 순서 (쉼표 구분)"])
        table.setColumnWidth(0, 100)
        table.horizontalHeader().setStretchLastSection(True)
        table.horizontalHeaderItem(1).setToolTip("예: 우편, 스킬북분해, 아이템분해")
        for row, (name, config) in enumerate(items.items()):
          table.setItem(row, 0, QTableWidgetItem(name))
          table.setItem(row, 1, QTableWidgetItem(", ".join(config["commands"])))
      else:
        table = QTableWidget(len(items), 8)
        table.setHorizontalHeaderLabels(["Name", "X", "Y", "X 범위", "Y 범위", "충전석", "하위 그룹", "표시 이름"])
        table.horizontalHeaderItem(0).setToolTip("클라이언트로 전달되는 실제 명령 이름")
        table.horizontalHeaderItem(7).setToolTip(
          "하위 그룹의 일반 버튼에 표시할 이름입니다. 비워 두면 Name을 사용합니다."
        )
        table.horizontalHeaderItem(6).setToolTip(
          "같은 이름의 하위 그룹은 드롭다운으로 묶입니다.\n"
          "비워 두면 일반 버튼으로 표시됩니다."
        )
        self.populate_table(table, items)

        # 열 크기 조정
        table.setColumnWidth(0, 115)  # Name
        table.setColumnWidth(1, 30)   # X
        table.setColumnWidth(2, 30)   # Y
        table.setColumnWidth(3, 45)   # X Range
        table.setColumnWidth(4, 45)   # Y Range
        table.setColumnWidth(5, 40)   # Delay
        table.setColumnWidth(6, 80)   # 하위 그룹
        table.setColumnWidth(7, 80)   # 표시 이름
        table.horizontalHeader().moveSection(6, 1)
        table.horizontalHeader().moveSection(7, 2)

      self.tables[(tab_name, category)] = table

      group_layout.addWidget(table)

      btn_layout = QHBoxLayout()
      add_button = QPushButton("Add Row")
      add_button.clicked.connect(lambda _, c=category, t=tab_name: self.add_row(t, c))
      delete_button = QPushButton("Delete Row")
      delete_button.clicked.connect(lambda _, c=category, t=tab_name: self.delete_row(t, c))
      up_button = QPushButton("Up")
      up_button.clicked.connect(lambda _, c=category, t=tab_name: self.move_row(t, c, -1))
      down_button = QPushButton("Down")
      down_button.clicked.connect(lambda _, c=category, t=tab_name: self.move_row(t, c, 1))
      btn_layout.addWidget(add_button)
      btn_layout.addWidget(delete_button)
      btn_layout.addWidget(up_button)
      btn_layout.addWidget(down_button)
      group_layout.addLayout(btn_layout)

      group_box.setLayout(group_layout)
      self.table_layout.addWidget(group_box)

      # table.cellChanged.connect(self.on_cell_changed)
      table.itemChanged.connect(self.on_cell_changed)
            
  def reload_tables(self, tab_data):
    while self.table_layout.count():
      item = self.table_layout.takeAt(0)
      widget = item.widget()
      if widget is not None:
        widget.hide()
        widget.deleteLater()

    self.tables.clear()
    self.create_table(self.tab_name, tab_data)
    self.set_save_button_color("green")

  def set_save_button_color(self, color):
    self.save_button.setStyleSheet(f"background-color: {color};")
    self.save_all_button.setStyleSheet(f"background-color: {color};")

  def on_cell_changed(self):
    self.set_save_button_color("red")

  def populate_table(self, table, items):
    """테이블 데이터 채우기."""
    for row, (button_name, item) in enumerate(items.items()):
      table.setItem(row, 0, QTableWidgetItem(button_name))
      table.setItem(row, 1, QTableWidgetItem(str(item.get("x", 0))))
      table.setItem(row, 2, QTableWidgetItem(str(item.get("y", 0))))
      table.setItem(row, 3, QTableWidgetItem(str(item.get("xRange", 0))))
      table.setItem(row, 4, QTableWidgetItem(str(item.get("yRange", 0))))
      value_item = QTableWidgetItem(str(item.get("charging", 0)))
      if button_name == utils.RARE_ON:
        value_item.setToolTip("희귀분해 조건 값: 1=조건 1, 2=조건 2, 4=조건 3 (합산 가능)")
      elif button_name == utils.RARE_OFF:
        value_item.setToolTip("모든 희귀분해 조건 OFF (0)")
        value_item.setFlags(value_item.flags() & ~Qt.ItemIsEditable)
      table.setItem(row, 5, value_item)
      table.setItem(row, 6, QTableWidgetItem(item.get("subgroup", "")))
      table.setItem(row, 7, QTableWidgetItem(item.get("display_name", "")))

  def add_row(self, tab_name, category):
    self.on_cell_changed()
    """새 행 추가."""
    table = self.tables[(tab_name, category)]
    table.insertRow(table.rowCount())

  def delete_row(self, tab_name, category):
    self.on_cell_changed()
    """선택된 행 삭제."""
    table = self.tables[(tab_name, category)]
    current_row = table.currentRow()
    if current_row != -1:
      table.removeRow(current_row)

  def move_row(self, tab_name, category, direction):
    table = self.tables[(tab_name, category)]
    row = table.currentRow()
    target_row = row + direction

    if row < 0 or not 0 <= target_row < table.rowCount():
      return

    column = table.currentColumn()
    for col in range(table.columnCount()):
      item = table.takeItem(row, col)
      target_item = table.takeItem(target_row, col)

      if target_item is not None:
        table.setItem(row, col, target_item)
      if item is not None:
        table.setItem(target_row, col, item)

    table.setCurrentCell(target_row, column)
    self.on_cell_changed()

  def update_tab_buttons(self, target_tab_name):
    """특정 탭의 버튼 레이아웃을 업데이트."""
    self.tab_content
    if target_tab_name:
      self.tab_content.load_buttons()
      print(f"Updated buttons for tab: {target_tab_name}")
    else:
      print(f"Tab {target_tab_name} does not exist.")

  def save_rare_options(self, mask):
    """다른 JSON 설정 및 편집 중인 값을 저장하지 않고 조건만 변경한다."""
    mask = utils.rare_condition_mask(mask)
    saved = utils.load_button_json(self.json_file)
    group = next((g for g in utils.COMMAND_GROUPS if utils.RARE_ON in saved.get(g, {})), None)
    current = self.tab_content.buttonsFromJson
    if group is None or utils.RARE_ON not in current.get(group, {}):
      raise ValueError("희귀분해ON 버튼을 찾을 수 없습니다.")
    saved[group][utils.RARE_ON]["charging"] = mask
    utils.write_json(self.json_file, saved)

    current[group][utils.RARE_ON]["charging"] = mask
    table = self.tables.get((self.tab_name, group))
    if table is not None:
      with QSignalBlocker(table):
        for row in range(table.rowCount()):
          if table.item(row, 0) and table.item(row, 0).text() == utils.RARE_ON:
            item = table.item(row, 5)
            if item is None:
              table.setItem(row, 5, QTableWidgetItem(str(mask)))
            else:
              item.setText(str(mask))
            break
    self.tab_content.update_rare_tooltip()
    self.tab_content.buttons_changed.emit(self.tab_name, current)

  def save_json(self, all_tabs=False):
    """현재 탭 또는 전체 탭의 JSON 데이터를 저장."""
    data_to_save = {}
    seen_names = set()
    try:
      for (name, category), table in self.tables.items():
        if name != self.tab_name:
          continue
        if category == utils.BUNDLE_GROUP and not table.rowCount():
          continue
        data_to_save[category] = {}
        for row in range(table.rowCount()):
          button_name = table.item(row, 0).text() if table.item(row, 0) else ""
          if not button_name.strip():
            raise ValueError(f"{category}: 버튼 이름이 비어 있습니다.")
          if button_name in seen_names or button_name == "status_check_button":
            raise ValueError(f"중복 또는 예약된 버튼 이름: {button_name}")
          seen_names.add(button_name)
          if category == utils.BUNDLE_GROUP:
            commands = table.item(row, 1).text() if table.item(row, 1) else ""
            data_to_save[category][button_name] = {
              "commands": [command.strip() for command in commands.split(",")]
            }
            continue
          data_to_save[category][button_name] = {
            "x": int(table.item(row, 1).text()) if table.item(row, 1) else 0,
            "y": int(table.item(row, 2).text()) if table.item(row, 2) else 0,
            "xRange": int(table.item(row, 3).text()) if table.item(row, 3) else 0,
            "yRange": int(table.item(row, 4).text()) if table.item(row, 4) else 0,
            "charging": int(table.item(row, 5).text()) if table.item(row, 5) else 0,
          }
          if button_name == utils.RARE_ON:
            utils.rare_condition_mask(data_to_save[category][button_name]["charging"])
          elif button_name == utils.RARE_OFF:
            data_to_save[category][button_name]["charging"] = 0
          subgroup = table.item(row, 6).text().strip() if table.item(row, 6) else ""
          if subgroup:
            data_to_save[category][button_name]["subgroup"] = subgroup
          display_name = table.item(row, 7).text().strip() if table.item(row, 7) else ""
          if display_name:
            data_to_save[category][button_name]["display_name"] = display_name

      data_to_save = utils.normalize_button_data(data_to_save)
    except ValueError as e:
      QMessageBox.warning(self, "JSON 저장 오류", str(e))
      return

    if all_tabs:
      if not data_to_save:
        QMessageBox.warning(self, "JSON 저장 오류", "복사할 버튼 그룹이 없습니다.")
        return

      reply = QMessageBox.question(
        self, "전체 탭 저장",
        f"{self.tab_name}의 버튼 설정을 모든 탭에 복사하시겠습니까?\n"
        "다른 탭의 개별 설정과 저장하지 않은 변경 사항도 덮어씁니다.",
        QMessageBox.Yes | QMessageBox.No, QMessageBox.No
      )
      if reply != QMessageBox.Yes:
        return

      targets = list(self.tab_content.tab_contents.values())
    else:
      targets = [self.tab_content]

    failed = []
    for tab in targets:
      editor = tab.json_editor
      try:
        utils.write_json(editor.json_file, data_to_save)
      except OSError as e:
        failed.append(f"{editor.tab_name}: {e}")
        continue

      if editor is not self:
        editor.reload_tables(data_to_save)
      else:
        self.set_save_button_color("green")

      print(f"JSON file for tab {editor.tab_name} saved successfully!")
      editor.update_tab_buttons(editor.tab_name)

    if failed:
      QMessageBox.warning(
        self, "JSON 저장 오류",
        "다음 탭을 저장하지 못했습니다.\n" + "\n".join(failed)
      )
