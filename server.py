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
    self.cleanup_done = False
    self.main_window=main_window
    self.signal_generator = SignalGenerator()  # SignalGenerator를 속성으로 생성 
    self.signal_generator.set_account.connect(main_window.tab.set_account)
    self.signal_generator.set_account.connect(main_window.diamond_status.register_characters)
    self.signal_generator.log.connect(main_window.tab.addLog)
    self.signal_generator.user_signal_client_status_label.connect(main_window.tab.client_status_label)
    self.signal_generator.user_signal_stop_animation.connect(main_window.tab.stop_animation)
    self.signal_generator.user_signal_stop_all_animation.connect(main_window.tab.stop_all_animations)
    self.signal_generator.user_signal_captured_img.connect(main_window.tab.image_layout)
    self.signal_generator.user_signal_diamond.connect(main_window.diamond_status.update_diamond)
    self.signal_generator.user_signal_execution_result.connect(main_window.execution_history.record_result)
    self.signal_generator.set_account.connect(main_window.execution_history.account_changed)

    # 이벤트 핸들러 등록
    self.sio.on('connect', self.connect)
    self.sio.on('disconnect', self.disconnect)
    self.sio.on("revAccount", self.revAccount)
    self.sio.on("logEvent", self.logEvent)
    self.sio.on("task_finished", self.task_finished)
    self.sio.on("captured_image", self.captured_image)
    self.sio.on("get_diamond", self.get_diamond)
    self.sio.on("execution_result", self.execution_result)
  
  def connect(self, sid, environ):
    if self.cleanup_done:
      return False

    try:
      query_string = environ.get("QUERY_STRING")
      query_params = parse_qs(query_string)
      computer_id = query_params["computer_id"][0]  # "PC01"

      self.pcList[computer_id] = sid  #클라이언트 리스트 생성
      self.sid_to_pc[sid] = computer_id
      utils.logging.info(f"connect 성공: {computer_id} (sid={sid})")

      self.sio.emit("reqAccount","어카운트 정보 요청!",to=sid)
      utils.logging.info("reqAccount 전송 완료")

      #아래 Client Status:ON이라는게 그냥 클라이언트가 접속 했는지 안했는지를 나타내는건가? 
      #만약 그렇다면 어차피 탭에 색으로 표시되기 때문에 없애버리자.
      self.signal_generator.user_signal_client_status_label.emit("ON",computer_id)
      utils.logging.info("상태 라벨 변경 요청 완료")
      utils.logging.info(
            f"tab_contents 키 확인: {computer_id in self.main_window.tab.tab_contents}"
        )
      self.main_window.tab.tab_contents[computer_id].setup_data(self.pcList, self.sio)  #TabContents pcList setup
      utils.logging.info("setup_data 완료")
    except:
      utils.logging.exception(
          f"connect 오류: computer_id={computer_id if 'computer_id' in locals() else 'unknown'}, sid={sid}"
        )
      
  def disconnect(self, sid):
    print("클라이언트 연결 끊김")
    computer_id=self.sid_to_pc[sid]
    self.signal_generator.user_signal_client_status_label.emit("OFF",computer_id)
    self.signal_generator.user_signal_stop_all_animation.emit(computer_id)
  
  #Set Account 버튼으로 캐릭터리스트를 갱신함
  def revAccount(self, sid, data):
    computer_id=self.sid_to_pc[sid]
    if computer_id is None:
      utils.logging.warning("등록되지 않은 SID: %s", sid)
      return
    character_list=data  #{"아이디":핸들 값...}
    self.signal_generator.set_account.emit(computer_id,character_list)
    
  def logEvent(self, sid, data):
    #[log_message, id, flag]
    log_message=data[0]
    character_name=data[1]
    status_msg=data[2]
    computer_id=self.sid_to_pc[sid]
    
    #현재 시간
    now = datetime.datetime.now()
    nowDatetime=now.strftime('%Y-%m-%d %H:%M')
    self.signal_generator.log.emit(log_message,character_name, nowDatetime, status_msg, computer_id)

  def task_finished(self, sid, btn_name):
    computer_id = self.sid_to_pc[sid]
    self.signal_generator.user_signal_stop_animation.emit(
      btn_name, computer_id
    )
  
  def captured_image(self, sid, data):
    id=data[0]
    current_time=data[1]
    img=data[2]
    computer_id=self.sid_to_pc[sid]
    image_data = base64.b64decode(img)
    # 파일로 저장
    with open(f"./image_files/{id}.png", "wb") as f:
      f.write(image_data)
    self.signal_generator.user_signal_captured_img.emit(id, current_time, f"./image_files/{id}.png", computer_id)
    
  def get_diamond(self, sid, data):
    diamond=data[0]
    character_name=data[1]
    computer_id=self.sid_to_pc[sid]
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
#4. 현재 클라이언트로 emit을 각각의 함수내에서 하니까 어떤 함수에서 어떻게 emit되는지 찾아봐야 한다. emit 하는 함수를 하나로 통합하고 어떤 함수에서의 호출로 emit이 되는지도 표시되게하자.
#5. 현재 핑퐁을 사용하고 있는대 웹 소켓이 제공하는것으로 대체하자.
