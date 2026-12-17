from PyQt5.QtWidgets import (
  QApplication, QWidget, QLabel, QVBoxLayout, QHBoxLayout, QTreeWidget,
  QTreeWidgetItem, QTabWidget, QTabBar, QHeaderView, QMenu, QPushButton,
  QMainWindow, QGroupBox, QLineEdit, QGridLayout, QSpinBox, QSizePolicy,
  QMessageBox, QButtonGroup, QWidgetAction
)
from PyQt5.QtCore import Qt, QVariantAnimation, QTimer, QObject, pyqtSignal
from PyQt5.QtGui import QColor, QPixmap, QIcon, QMovie, QStandardItemModel
from json_editor import JsonEditor
import sys
import json
import schedule
import re
import time
from datetime import timedelta
import utils

class SignalGenerator(QObject):
  user_signal_send_command_to_client= pyqtSignal(object)
  user_signal_start_animation = pyqtSignal(object)
  user_signal_setText_time_for_statusChk = pyqtSignal(object,object)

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

  def set_pixmap(self):
    self.full_pixmap = QPixmap(self.path)  # 전체 이미지
    self.setPixmap(self.full_pixmap.copy(0, 0, 50, 30))  # 일부 이미지만 표시

  def enterEvent(self, event):
    """마우스가 들어왔을 때 전체 이미지를 표시"""
    self.setPixmap(self.full_pixmap.copy(0, 0, 100, 30))
    super().enterEvent(event)

  def leaveEvent(self, event):
    """마우스가 나갔을 때 이미지를 일부만 표시"""
    self.setPixmap(self.full_pixmap.copy(0, 0, 50, 30))
    super().leaveEvent(event)

# 탭 내부 위젯 및 레이아웃
class TabContents(QWidget):
  def __init__(self,tab_name, tab_container, tab_contents):
    super().__init__()
    self.tab_name = tab_name  # 탭 이름 설정
    self.tab_container = tab_container
    self.sio = None
    self.rowId={} #{"아이디":rowId}
    self.tab_contents=tab_contents  # 전체 PC 명령 및 탭 접근에 사용
    
  # QTreeWidget 생성
    self.tree_widget = QTreeWidget()
    self.tree_widget.setMaximumHeight(180)
    self.tree_widget.setColumnCount(4)
    self.tree_widget.setHeaderLabels(["", "Name", "Status", "Log"])
    self.tree_widget.setAlternatingRowColors(True)
    
    # 컬럼별 폭 수동 설정
    self.tree_widget.header().setSectionResizeMode(0, QHeaderView.Fixed)  # 첫 번째 컬럼 고정
    self.tree_widget.header().resizeSection(0, 40)
    self.tree_widget.header().resizeSection(1, 120)
    self.tree_widget.header().resizeSection(2, 115)
    self.tree_widget.header().resizeSection(3, 170)
    # 체크박스 상태 변경 이벤트 연결
    self.tree_widget.itemChanged.connect(self.on_check_allOrnot)
    
  # 버튼 및 이미지 레이아웃
    self.setup_buttons()
    self.json_editor = JsonEditor(self.tab_name, self.tab_container, self)
    self.json_editor.setFixedWidth(350)

  # 레이아웃 설정
    #탭 영역은 왼쪽 트리뷰+버튼과 오른쪽 json_editor로 나뉘어짐
    self.tab_layout = QHBoxLayout()
    self.left_tab_layout = QVBoxLayout()  #트리뷰, sum_label, 버튼(안에 이미지 레이아웃)
    self.left_tab_layout.addWidget(self.tree_widget)
    self.left_tab_layout.addWidget(self.button_panel)
    #이 레프트 탭 레이아웃도 어떤 클래스로 감싸서 하나의 위젯으로 만들 수 있을 것 같은데...
    self.tab_layout.addLayout(self.left_tab_layout, 1)
    self.tab_layout.addWidget(self.json_editor, 0)
      
    self.setLayout(self.tab_layout)

  def on_check_allOrnot(self, item, column):
    if column == 0:  # 체크박스 열만 처리
      total_items = self.tree_widget.topLevelItemCount()
      
      # 첫 번째 행 체크박스 상태 변경 시 전체 항목 체크/해제
      if item == self.tree_widget.topLevelItem(0):
        state = item.checkState(0)
        for i in range(1, total_items):
          child_item = self.tree_widget.topLevelItem(i)
          child_item.setCheckState(0, state)

  
  def setup_buttons(self):
    self.pcList=None
    self.character_list=None
    self.header_item=None
    self.run_btn_cnt=0
    self.signal_generator = SignalGenerator()
    self.signal_generator.user_signal_start_animation.connect(self.start_animation)
    self.signal_generator.user_signal_send_command_to_client.connect(self.send_command_to_client)
    self.signal_generator.user_signal_setText_time_for_statusChk.connect(self.setText_time_for_statusChk)
    self.buttonsFromJson={} # JSON 버튼 설정 데이터
    self.button_widgets={}  # 버튼 이름 -> QPushButton 객체
    self.button_group_widgets={}  # 버튼 이름 -> 하위 그룹 버튼
    self.animations = {}  #애니메이션 객체를 위한 딕트
    
    self.run_btn = QPushButton("OFF")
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

    #reset and Set Account buttons
    self.reset_button = QPushButton("reset")
    self.reset_button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    self.reset_button.setShortcut("F1")
    self.reset_button.setToolTip("단축키(F1)")
    self.reset_button.clicked.connect(self.reset_status_and_log)
    self.set_account_btn=QPushButton("Set Account")
    self.set_account_btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    self.set_account_btn.clicked.connect(self.set_account_fct)

    self.status_reset_btn_layout = QHBoxLayout()  #status 라벨과 reset 버튼 메인 레이아웃
    self.status_reset_btn_layout.addLayout(self.client_status_horizontal)
    self.status_reset_btn_layout.addWidget(self.set_account_btn)
    self.status_reset_btn_layout.addWidget(self.reset_button)

    #버튼 그룹박스 위젯에 각각 grid layout 세팅
    self.dungeon_grid_layout = QGridLayout()
    self.routine_grid_layout = QGridLayout()
    self.setting_grid_layout = QGridLayout()
    self.dungeon_group_btn_layout=QGroupBox("던전")
    self.dungeon_group_btn_layout.setLayout(self.dungeon_grid_layout)
    self.routine_group_btn_layout=QGroupBox("루틴")
    self.routine_group_btn_layout.setLayout(self.routine_grid_layout)
    self.setting_group_btn_layout=QGroupBox("세팅")
    self.setting_group_btn_layout.setLayout(self.setting_grid_layout)

    #메인 레이아웃에 세팅
    self.tabContents_layout=QVBoxLayout() #여기서는 이게 main layout이다. 이게 main gui에서 원하는 곳에 위치하면된다
    self.tabContents_layout.addLayout(self.status_reset_btn_layout)
    self.tabContents_layout.addWidget(self.dungeon_group_btn_layout)
    self.tabContents_layout.addWidget(self.routine_group_btn_layout)
    self.tabContents_layout.addWidget(self.setting_group_btn_layout)

    self.image_main_layout=QHBoxLayout()  #이미지 레이아웃
    self.tabContents_layout.addLayout(self.image_main_layout)

    self.button_panel = QWidget()
    self.button_panel.setLayout(self.tabContents_layout)
    self.load_buttons()  #default button 생성

  def setup_data(self, pcList, sio):
    self.pcList=pcList
    self.sio=sio
  
  def setText_time_for_statusChk(self,row,message):
    if self.header_item is None:
      print("header_item이 None입니다. setText 실행 불가")
      return

    self.header_item.setText(row,message)
    self.header_item.setTextAlignment(row,Qt.AlignHCenter)

  def checkStatusRun(self, checked):
    button_name="status_check_button"
    client_tag= f"chkStatusSchedule_{self.tab_name}"
    tab_index = self.tab_container.indexOf(self.tab_contents[self.tab_name])  # 현재 탭의 인덱스 가져오기
    # tab_index = self.tab_container.indexOf(self.tab_content)  # 현재 탭의 인덱스 가져오기
    schedule_min=30

    if checked:
      self.run_btn.setText("ON")
      if tab_index != -1:  # 유효한 인덱스라면
        self.tab_container.setTabText(tab_index, f"✅ {self.tab_name}")
      schedule.clear(client_tag)
      schedule.every(schedule_min).minutes.do(self.set_schedule_chkStatus, button_name, client_tag, schedule_min).tag(client_tag)
      job=schedule.get_jobs(client_tag)
      self.setText_time_for_statusChk(2,"statusChk time:")
      self.setText_time_for_statusChk(3,job[0].next_run.strftime('%H:%M:%S'))
    else:
      self.run_btn.setText("OFF")
      if tab_index != -1:  # 유효한 인덱스라면
        self.tab_container.setTabText(tab_index, f"❌ {self.tab_name}")
      schedule.clear(client_tag)
      self.setText_time_for_statusChk(2,"")
      self.setText_time_for_statusChk(3,"")

  def set_schedule_chkStatus(self, button_name, client_tag, schedule_min):
      self.run_btn_cnt+=1
      sid=self.pcList[self.tab_name]
  
      job=schedule.get_jobs(client_tag)
      new_time = job[0].next_run + timedelta(minutes=schedule_min)
  
      if self.run_btn_cnt==3:
        self.signal_generator.user_signal_setText_time_for_statusChk.emit(3, new_time.strftime('%H:%M:%S'))
        self.signal_generator.user_signal_send_command_to_client.emit("아이템분해")
        self.run_btn_cnt=0
      elif self.run_btn_cnt==2:
        self.signal_generator.user_signal_setText_time_for_statusChk.emit(3, f"아이템분해: {new_time.strftime('%H:%M:%S')}")
        self.sio.emit('button_schedule', {"status_check_button":[1,1,1,1,1],"character_list":{}}, to=sid)
        self.signal_generator.user_signal_start_animation.emit(button_name)  #(button_name="OFF")
      else:
        self.signal_generator.user_signal_setText_time_for_statusChk.emit(3, new_time.strftime('%H:%M:%S'))
        self.sio.emit('button_schedule', {"status_check_button":[1,1,1,1,1],"character_list":{}}, to=sid)
        self.signal_generator.user_signal_start_animation.emit(button_name)  #(button_name="OFF")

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
    self.button_widgets.clear()
    self.button_group_widgets.clear()
    self.create_button(self.dungeon_grid_layout, button_data.get("던전", {}))
    self.create_button(self.routine_grid_layout, button_data.get("루틴", {}))
    self.create_button(self.setting_grid_layout, button_data.get("세팅", {}))

    # 위에서 저장해 두었던 running_buttons의 버튼이름으로 애니메이션 다시 시작.
    for name in running_buttons:
      if name in self.button_widgets:
        self.start_animation(name)
 
  def create_button(self, grid_layout, button_configs):
    grid_layout.setSpacing(3)
    grid_layout.setContentsMargins(5, 5, 5, 5)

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
        widget = QPushButton(button_name)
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
          grid_layout.addWidget(group_btn, i // 6, i % 6)
          i += 1

        group_btn, menu = subgroup_menus[subgroup]
        action = QWidgetAction(menu)
        action.setDefaultWidget(widget)
        menu.addAction(action)

        for command_name in command_names:
          self.button_group_widgets[command_name] = group_btn

        self.button_widgets[button_name].clicked.connect(menu.close)
      else:
        grid_layout.addWidget(widget, i // 6, i % 6)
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

    on_btn.setFixedWidth(30)
    off_btn.setFixedWidth(30)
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
  
  #왼쪽 버튼 클릭 시 이벤트 핸들러  
  def send_command_to_client(self, btn_name):
    if btn_name not in self.button_widgets:
      print(f"{self.tab_name}: 없는 버튼 {btn_name}")
      return

    widget = self.button_widgets[btn_name]

    if widget.property("command_name") is not None and not widget.isEnabled():
      return
    #이게 현재는 재시작 윈도우즈 스케쥴러에 예약하는거네
    #이것도 시간 설정을 하드 코딩 하지 말고 gui에서 예약 할 수 있게 바꿔야 하는대...
    if btn_name == "재시작": 
      sid = self.pcList.get(self.tab_name)
      if not sid:
          print("에러: 해당 클라이언트의 sid를 찾을 수 없습니다.")
          return
      # 부모를 명확히 지정 (현재 활성화된 윈도우)
      parent_window = QApplication.instance().activeWindow()
      # 비동기 메시지 박스를 안전하게 실행
      msg_box = QMessageBox(parent_window)
      msg_box.setWindowTitle("확인")
      msg_box.setText("컴퓨터 재시작 예약 하시겠습니까?")
      msg_box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
      msg_box.setDefaultButton(QMessageBox.No)
      # 메시지 박스가 닫힐 때 후속 동작 실행
      def on_messagebox_closed(result):
        if result == QMessageBox.Yes:
          try:
            self.sio.emit('reboot_computer', {"days":"WED","time":"07:00"}, to=sid) #"days":"WED","time":"07:00" 이렇게 하드코딩하면 안된다. 임시
          except Exception as e:
            print(f"소켓 오류 발생: {e}")  # 네트워크 오류 발생 시 로그 출력
      msg_box.buttonClicked.connect(lambda btn_widget: on_messagebox_closed(msg_box.standardButton(btn_widget)))
      msg_box.open()  # exec_() 대신 open() 사용 (비동기 실행)
      return
    elif btn_name == "게임실행":
      sid = self.pcList.get(self.tab_name)
      if not sid:
          print("에러: 해당 클라이언트의 sid를 찾을 수 없습니다.")
          return
      self.sio.emit('game_start', {}, to=sid)
      return
    elif btn_name == "CODE":
      sid = self.pcList.get(self.tab_name)
      if not sid:
          print("에러: 해당 클라이언트의 sid를 찾을 수 없습니다.")
          return
      self.sio.emit('update_code', {}, to=sid)
      return
    elif btn_name == "로그삭제":
      sid = self.pcList.get(self.tab_name)
      if not sid:
          print("에러: 해당 클라이언트의 sid를 찾을 수 없습니다.")
          return
      self.sio.emit("delete_screenshots", {}, to=sid)
      return
    else:
      emit_data=self.generate_button_data(btn_name)


      if emit_data is not None:
        if self.pcList is not None and self.sio is not None:
          sid=self.pcList[self.tab_name]
          #emit_data={"버튼이름":[데이터],"character_list":[{"아이디1":핸들 값1,"아이디2":핸들 값2}]}
          self.sio.emit('button_schedule', emit_data, to=sid)
          self.start_animation(btn_name) #애니메이션 추가
        else:
          print("set account 필요함")
    #버튼 이름에 따라 뭔가 역할을 나누지 말고 여기서는 그냥 버튼 데이터만 보내면 수행처리는 클라이언트에서 
    #하도록 하는게 뭔가 더 일관성 있어 보이긴하네...

  def generate_button_data(self, button_name):
    emit_data={}
    selected_characters={}
    for group_configs in self.buttonsFromJson.values():
      if button_name in group_configs:
        config = group_configs[button_name]
        break
    else:
      print(f"{self.tab_name}: 없는 버튼 설정 {button_name}")
      return

    emit_data[button_name] = [
      config["x"],
      config["y"],
      config["xRange"],
      config["yRange"],
      config["charging"]
    ]
    
    if self.rowId !={}:
      for name,rowid in self.rowId.items():  #수행할 캐릭터 데이터
        check_state=rowid.checkState(0) #컬럼 0을 가리킴 즉, 체크박스 상태
        if check_state== Qt.Checked:  #체크 된 아이디만 실행
          handle=self.character_list[name]
          selected_characters[name]=handle
      if not selected_characters:
        return None

      emit_data["character_list"] = selected_characters
      return emit_data  #emit_data={"버튼이름":[데이터],"character_list":{"아이디1":핸들 값1,"아이디2":핸들 값2}}
    else:
      print("어카운트 접속하지 않음")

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
    animation.setDuration(2000)  # 1초 동안 실행
    animation.valueChanged.connect(lambda color: button.setStyleSheet(f"background-color: {color.name()};")) 
    animation.setLoopCount(-1)  # 무한 반복
    animation.start()
   
    self.animations[button_name] = animation # 애니메이션 저장
    self.update_subgroup_status(button_name)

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
      group_btn.setStyleSheet("background-color: #c9ace6; color: black;")
      group_btn.setToolTip("실행 중: " + ", ".join(running))
    else:
      group_btn.setText(subgroup)
      group_btn.setStyleSheet("")
      group_btn.setToolTip("")

  def stop_animation(self,btn_name):
    animation = self.animations.pop(btn_name, None)
    if animation is not None:
      animation.stop()
      animation.deleteLater()

    button = self.get_button_widget(btn_name)
    if button is not None:
      button.setStyleSheet("background-color: none;")
      button.setEnabled(True)
    self.update_subgroup_status(btn_name)

  def stop_all_animations(self):
    for btn_name in list(self.animations):
      self.stop_animation(btn_name)

  #트리뷰 Status and Log 초기화 핸들러
  def reset_status_and_log(self):
    for row_id in self.rowId.values():
      row_id.setText(2,"")
      row_id.setText(3,"")
      row_id.takeChildren()
      # 특정 탭 이름만 빨간색으로 변경
      tab_index = self.tab_container.indexOf(self.tab_contents[self.tab_name])  # 현재 탭의 인덱스 가져오기
      # tab_index = self.tab_container.indexOf(self.tab_content)  # 현재 탭의 인덱스 가져오기
      row_id.setCheckState(0,Qt.Checked)
      if tab_index != -1:  # 유효한 인덱스라면
        self.tab_container.tabBar().setTabTextColor(tab_index, QColor("black"))
  
  def set_account_fct(self):
    pc_name=self.tab_name
    if self.pcList is not None:
      sid=self.pcList.get(pc_name)
      self.sio.emit("reqAccount","어카운트 정보 요청!",to=sid)
    else:
      print("클라이언트가 연결되지 않았습니다.")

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
    # 메뉴 항목 추가
    action1 = menu.addAction(f"{button_name} 실행")

    # 클릭된 버튼의 위치를 전역 좌표로 변환
    global_position = clicked_button.mapToGlobal(position)  #오른쪽 클릭 했을 때 메뉴가 나오는 마우스 좌표

    # 메뉴 실행
    action = menu.exec_(global_position)

    # 선택된 항목 확인
    if action == action1:
      for computer_id in self.tab_contents.keys():
        if button_name == "OFF":
          self.tab_contents[computer_id].checkStatusRun(True)
        elif button_name =="ON":
          self.tab_contents[computer_id].checkStatusRun(False)
        else:
          self.tab_contents[computer_id].send_command_to_client(button_name)

class Tab(QWidget): 
  def __init__(self, tab_count):
    super().__init__()
    self.tab_container = QTabWidget()
    self.tab_layout = QVBoxLayout()
    self.sio = None
    self.nameList=[]
    self.character_list=None
    
    # --- 탭 추가 ---
    self.tab_contents = {}  # 탭 객체 딕트 {"PC01":탭 객체}
    self.create_tabs(tab_count, self.tab_container)

    # JSON Editor 표시/숨기기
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

  def setup_character_list(self, PC_id):
    pass
    # self.character_list=character_list
    # self.tab_contents[PC_id].setup_character_list(character_list)  #버튼 클래스 초기화

  def create_tabs(self, tab_count, tab_container):  
    for i in range(1, tab_count + 1):
      tab_name = f"PC{i:02d}"
      tab = TabContents(tab_name, tab_container, self.tab_contents) #TabContents를 생성 하면서 self.tab_contents를 넘겨주는게 대게 이상한대 형태가..
      #왜 self.tab_contents를 넘겨 줘야 하는지 정확히 알았음 안에서 모든 클라언트에게 명령을 내리는 부분이 있음 show_context_menu
      tab_container.addTab(tab, QIcon("./emoji/red_circle.png"), tab_name)
      self.tab_contents[tab_name] = tab
      print("tab_contents: ", self.tab_contents)
  
  def addLog(self, log, name, time, status_msg, PC_id):
    if PC_id not in self.tab_contents:
      print(f"없는 PC_id: {PC_id}")
      return
    #self.tab_contents[PC_id].rowId[name] 이 부분이 반복되니까 변수 담아서 처리하자 
    #플래그가 0이면 에러 1이면 상태 메세지로 처리하자
    if status_msg==0:
      if(name in self.tab_contents[PC_id].rowId):  
        self.tab_contents[PC_id].rowId[name].setText(3,"O")
        self.tab_contents[PC_id].rowId[name].setTextAlignment(2,Qt.AlignHCenter)
        self.tab_contents[PC_id].rowId[name].addChild(QTreeWidgetItem(self.tab_contents[PC_id].rowId[name],["","",time,log]))  
        # 특정 탭 이름만 빨간색으로 변경
        tab_index = self.tab_container.indexOf(self.tab_contents[PC_id])  # 현재 탭의 인덱스 가져오기
        if tab_index != -1:  # 유효한 인덱스라면
          self.tab_container.tabBar().setTabTextColor(tab_index, QColor("red"))
      else:
        print("없는 아이디")
    elif status_msg in (1, 2):
      if name in self.tab_contents[PC_id].rowId:
        row = self.tab_contents[PC_id].rowId[name]

        row.setText(2, time)
        row.setText(3, log)
        row.setTextAlignment(2, Qt.AlignHCenter)

        if status_msg == 2:
          for i in reversed(range(row.childCount())):
            if row.child(i).text(3) == "사냥 멈춰있음":
              row.takeChild(i)

          # 해당 PC에 남아 있는 오류 확인
          if not any(
            item.childCount()
            for item in self.tab_contents[PC_id].rowId.values()
          ):
            tab_index = self.tab_container.indexOf(self.tab_contents[PC_id])

            if tab_index != -1:
              self.tab_container.tabBar().setTabTextColor(
                tab_index, QColor("black")
              )
      else:
        print("없는 아이디")

  def set_account(self, PC_id,character_list):
    self.name_list=character_list.keys()
    
    # 기존 rowId 데이터를 모두 제거
    self.tab_contents[PC_id].rowId.clear()
    self.tab_contents[PC_id].tree_widget.clear()  

    if self.name_list==[]:  # 빈 딕셔너리일 경우
      print("name_list가 비어 있음")
    else:
      # 첫 번째 열 첫 번째 행에 전체 체크박스 추가
      header_item = QTreeWidgetItem([""])
      header_item.setFlags(header_item.flags() | Qt.ItemIsUserCheckable)
      header_item.setCheckState(0, Qt.Checked)
      self.tab_contents[PC_id].tree_widget.addTopLevelItem(header_item)
      # 데이터 추가
      for index, name in enumerate(self.name_list):
        self.tab_contents[PC_id].rowId[name] = QTreeWidgetItem(["", f"{index+1}. {name}"])
        self.tab_contents[PC_id].rowId[name].setFlags(self.tab_contents[PC_id].rowId[name].flags() | Qt.ItemIsUserCheckable)
        self.tab_contents[PC_id].rowId[name].setCheckState(0, Qt.Checked)
        self.tab_contents[PC_id].tree_widget.addTopLevelItem(self.tab_contents[PC_id].rowId[name])

    tab_index = self.tab_container.indexOf(self.tab_contents[PC_id])  # 현재 탭의 인덱스 가져오기
    if tab_index != -1:  # 유효한 인덱스라면
      self.tab_container.tabBar().setTabTextColor(tab_index, QColor("black"))

    self.tab_contents[PC_id].character_list = character_list
    self.tab_contents[PC_id].header_item = header_item
  
  def client_status_label(self, status, PC_id):
    tab_index = self.tab_container.indexOf(self.tab_contents[PC_id])  # 현재 탭의 인덱스 가져오기

    if status=="ON":
      if tab_index != -1:  # 유효한 인덱스라면
        self.tab_container.setTabIcon(tab_index, QIcon("./emoji/green_circle.png"))
    else:
      if tab_index != -1:  # 유효한 인덱스라면
        self.tab_container.setTabIcon(tab_index, QIcon("./emoji/red_circle.png"))
  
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
        image_viewer.set_pixmap()
        image_vertical_box.addWidget(image_viewer)
        self.image_widgets[character_name].append(image_viewer)

        self.tab_contents[computer_id].image_main_layout.addLayout(image_vertical_box)

  def toggle_json_editor(self, checked):
    for tab_content in self.tab_contents.values():
      tab_content.json_editor.setVisible(checked)


