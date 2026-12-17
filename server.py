from gevent import pywsgi, sleep
from PyQt5.QtCore import QTimer,pyqtSignal,QObject,Qt
from PyQt5.QtWidgets import QApplication, QMessageBox
from socketio import Server, WSGIApp
import datetime
from urllib.parse import parse_qs
import socket
import sys
from gui_main import MainWindow
import json
import base64
import os
import utils

class SignalGenerator(QObject):
  log = pyqtSignal(object, object, object, object, object)
  set_account = pyqtSignal(object,object)
  user_signal_client_status_label = pyqtSignal(object,object)
  user_signal_start_animation = pyqtSignal(object, object)
  user_signal_stop_animation = pyqtSignal(object,object)
  user_signal_stop_all_animation = pyqtSignal(object)
  user_signal_captured_img = pyqtSignal(object,object,object,object)
  user_signal_diamond = pyqtSignal(object, object, object)
  user_signal_execution_result = pyqtSignal(object, object)
  # user_signal_statusChk = pyqtSignal(object)


class WebSocketServer:
  def __init__(self, host='127.0.0.1', port=4000, main_window=None):
    self.host=host
    self.port=port
    self.sio = Server(async_mode='gevent', ping_interval=10, ping_timeout=20)
    self.server = None
    self.pcList = {}  # 클라이언트 리스트 {"PC01": sid}
    self.sid_to_pc = {} #{"sid":"PC01"}
    self.characters_by_pc = {}  # 현재 연결에서 받은 캐릭터별 윈도우 핸들
    self.cleanup_done = False
    self.pc_ids = set(main_window.tab.tab_contents)
    self.signal_generator = SignalGenerator()  # SignalGenerator를 속성으로 생성 
    self.signal_generator.set_account.connect(main_window.tab.set_account)
    self.signal_generator.set_account.connect(main_window.diamond_status.register_characters)
    self.signal_generator.log.connect(main_window.tab.addLog)
    self.signal_generator.user_signal_client_status_label.connect(main_window.tab.client_status_label)
    self.signal_generator.user_signal_start_animation.connect(main_window.tab.start_animation)
    self.signal_generator.user_signal_stop_animation.connect(main_window.tab.stop_animation)
    self.signal_generator.user_signal_stop_all_animation.connect(main_window.tab.stop_all_animations)
    self.signal_generator.user_signal_captured_img.connect(main_window.tab.image_layout)
    self.signal_generator.user_signal_diamond.connect(main_window.diamond_status.update_diamond)
    self.signal_generator.user_signal_execution_result.connect(main_window.execution_history.record_result)
    self.signal_generator.set_account.connect(main_window.execution_history.account_changed)

    for tab in main_window.tab.tab_contents.values():
      tab.command_requested.connect(self.send_command)
      tab.account_requested.connect(self.request_account)

    # 이벤트 핸들러 등록
    self.sio.on('connect', self.connect)
    self.sio.on('disconnect', self.disconnect)
    self.sio.on("revAccount", self.revAccount)
    self.sio.on("logEvent", self.logEvent)
    self.sio.on("task_finished", self.task_finished)
    self.sio.on("captured_image", self.captured_image)
    self.sio.on("get_diamond", self.get_diamond)
    self.sio.on("execution_result", self.execution_result)
  
  def _emit_to_client(self, computer_id, event, data, source, btn_name=None):
    sid = self.pcList.get(computer_id)
    info = (computer_id, source, event, btn_name or "-")
    if self.cleanup_done or not sid:
      reason = "SHUTDOWN" if self.cleanup_done else "OFFLINE"
      utils.logging.warning(
        "전송 생략 pc=%s source=%s event=%s button=%s reason=%s", *info, reason
      )
      return False

    try:
      self.sio.emit(event, data, to=sid)
    except Exception:
      utils.logging.exception("전송 실패 pc=%s source=%s event=%s button=%s", *info)
      return False

    utils.logging.info("전송 완료 pc=%s source=%s event=%s button=%s", *info)
    return True

  def request_account(self, computer_id, source="set_account"):
    return self._emit_to_client(computer_id, "reqAccount", "어카운트 정보 요청!", source)

  def send_command(self, computer_id, btn_name, config, selected_names, source):
    if btn_name == "재시작":
      event, data = "reboot_computer", {"days": "WED", "time": "07:00"}
    elif btn_name == "게임실행":
      event, data = "game_start", {}
    elif btn_name == "CODE":
      event, data = "update_code", {}
    elif btn_name == "로그삭제":
      event, data = "delete_screenshots", {}
    elif btn_name == "status_check_button":
      event = "button_schedule"
      data = {btn_name: [1, 1, 1, 1, 1], "character_list": {}}
    else:
      characters = self.characters_by_pc.get(computer_id)
      if not selected_names or not characters:
        reason = "NO_ACCOUNT" if not characters else "NO_SELECTION"
        utils.logging.info(
          "전송 생략 pc=%s source=%s button=%s reason=%s",
          computer_id, source, btn_name, reason
        )
        return False
      if any(name not in characters for name in selected_names):
        utils.logging.warning("캐릭터 정보 불일치 pc=%s button=%s", computer_id, btn_name)
        return False
      try:
        values = [config[key] for key in ("x", "y", "xRange", "yRange", "charging")]
      except (KeyError, TypeError):
        utils.logging.exception("잘못된 버튼 설정 pc=%s button=%s", computer_id, btn_name)
        return False
      event = "button_schedule"
      data = {
        btn_name: values,
        "character_list": {name: characters[name] for name in selected_names}
      }

    sent = self._emit_to_client(computer_id, event, data, source, btn_name)
    if sent and event == "button_schedule":
      self.signal_generator.user_signal_start_animation.emit(btn_name, computer_id)
    return sent

  def connect(self, sid, environ):
    if self.cleanup_done:
      return False

    params = parse_qs(environ.get("QUERY_STRING", ""))
    computer_id = params.get("computer_id", [None])[0]
    if computer_id not in self.pc_ids:
      utils.logging.warning("등록되지 않은 PC 연결 요청: %s", computer_id)
      return False

    previous_sid = self.pcList.get(computer_id)
    if previous_sid and previous_sid != sid:
      self.disconnect(previous_sid, "replaced")

    self.pcList[computer_id] = sid
    self.sid_to_pc[sid] = computer_id
    utils.logging.info("connect 성공: %s (sid=%s)", computer_id, sid)
    self.signal_generator.user_signal_client_status_label.emit("ON", computer_id)
    self.request_account(computer_id, source="connect")

  def disconnect(self, sid, reason=None):
    computer_id = self.sid_to_pc.pop(sid, None)
    if computer_id is None or self.pcList.get(computer_id) != sid:
      return

    del self.pcList[computer_id]
    self.characters_by_pc.pop(computer_id, None)
    utils.logging.info("연결 해제 pc=%s reason=%s", computer_id, reason)
    self.signal_generator.user_signal_client_status_label.emit("OFF", computer_id)
    self.signal_generator.user_signal_stop_all_animation.emit(computer_id)

  #Set Account 버튼으로 캐릭터리스트를 갱신함
  def revAccount(self, sid, data):
    computer_id = self.sid_to_pc.get(sid)
    if computer_id is None:
      utils.logging.warning("등록되지 않은 SID: %s", sid)
      return
    if not isinstance(data, dict):
      utils.logging.warning("잘못된 캐릭터 정보 pc=%s", computer_id)
      return
    self.characters_by_pc[computer_id] = data
    self.signal_generator.set_account.emit(computer_id, data)
    
  def logEvent(self, sid, data):
    #[log_message, id, flag]
    log_message=data[0]
    character_name=data[1]
    status_msg=data[2]
    computer_id = self.sid_to_pc.get(sid)
    if computer_id is None:
      return
    
    #현재 시간
    now = datetime.datetime.now()
    nowDatetime=now.strftime('%Y-%m-%d %H:%M')
    self.signal_generator.log.emit(log_message,character_name, nowDatetime, status_msg, computer_id)

  def task_finished(self, sid, btn_name):
    computer_id = self.sid_to_pc.get(sid)
    if computer_id is None:
      return
    self.signal_generator.user_signal_stop_animation.emit(
      btn_name, computer_id
    )
  
  def captured_image(self, sid, data):
    id=data[0]
    current_time=data[1]
    img=data[2]
    computer_id = self.sid_to_pc.get(sid)
    if computer_id is None:
      return
    image_data = base64.b64decode(img)
    # 파일로 저장
    with open(f"./image_files/{id}.png", "wb") as f:
      f.write(image_data)
    self.signal_generator.user_signal_captured_img.emit(id, current_time, f"./image_files/{id}.png", computer_id)
    
  def get_diamond(self, sid, data):
    diamond=data[0]
    character_name=data[1]
    computer_id = self.sid_to_pc.get(sid)
    if computer_id is None:
      return
    print(computer_id, character_name, diamond)
    self.signal_generator.user_signal_diamond.emit(
      diamond, computer_id, character_name
    )

  def execution_result(self, sid, data):
    computer_id = self.sid_to_pc.get(sid)

    if computer_id is None:
      utils.logging.warning("등록되지 않은 SID: %s", sid)
      return

    self.signal_generator.user_signal_execution_result.emit(
      computer_id, data
    )
  
  def runServer(self):
    # 포트 바인딩에 실패하면 create_server가 소켓을 닫는다.
    listener = socket.create_server((self.host, self.port))
    try:
      listener.setblocking(False)
      self.server = pywsgi.WSGIServer(listener, WSGIApp(self.sio))
      self.server.start()
    except Exception:
      listener.close()
      raise
    utils.logging.info("서버 시작: %s:%s", self.host, self.server.server_port)

  def cleanup(self):
    if self.cleanup_done:
      return
    self.cleanup_done = True

    for pc, sid in list(self.pcList.items()):
      try:
        self.sio.disconnect(sid)
      except Exception:
        utils.logging.exception("클라이언트 연결 해제 실패: %s (sid=%s)", pc, sid)

    try:
      # 구버전 python-socketio에는 shutdown()이 없다.
      if hasattr(self.sio, "shutdown"):
        self.sio.shutdown()
    except Exception:
      utils.logging.exception("Socket.IO 백그라운드 작업 종료 실패")

    if self.server is not None and self.server.started:
      try:
        self.server.stop()
        utils.logging.info("서버 중지 완료")
      except Exception:
        utils.logging.exception("서버 중지 실패")


def main():
  app = QApplication(sys.argv)
  app.setEffectEnabled(Qt.UI_AnimateCombo, False)
  main_window = MainWindow()

  try:
    ws_server = WebSocketServer('192.168.50.29', 5000, main_window)
    ws_server.runServer()
  except Exception as e:
    utils.logging.exception("서버 시작 실패")
    QMessageBox.critical(None, "서버 시작 실패", str(e))
    return 1

  timer = QTimer()

  def process_gevent():
    sleep(0.1)
    if not ws_server.server.started:
      timer.stop()
      utils.logging.error("서버가 예기치 않게 중지되었습니다.")
      ws_server.cleanup()
      QMessageBox.critical(
        main_window, "서버 중지", "서버가 중지되었습니다. 프로그램을 다시 실행해 주세요."
      )

  timer.timeout.connect(process_gevent)
  app.aboutToQuit.connect(timer.stop)
  app.aboutToQuit.connect(ws_server.cleanup)
  timer.start(100)
  main_window.show()
  return app.exec_()


if __name__ == "__main__":
  sys.exit(main())


#--해결해야 할 것들
#1. gui와 서버를 확실히 분리하자
#2. 나머지는 어떻게 할 지 생각해보자.
#3. 클라이언트 접속은 탭에서 색으로 확인 할 수 있는대 가끔 접속은 됬는대 어카운트가 안오는 경우가 있음 어카운트 정보도 표시되게 만들자.
#5. 현재 핑퐁을 사용하고 있는대 웹 소켓이 제공하는것으로 대체하자.
