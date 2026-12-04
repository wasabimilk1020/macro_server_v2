from gevent import monkey, pywsgi, spawn, sleep,lock
# monkey.patch_all()
from PyQt5.QtCore import QTimer,pyqtSignal,QObject,Qt
from PyQt5.QtWidgets import QApplication
from socketio import Server, WSGIApp
import datetime
from urllib.parse import parse_qs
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
    socketApp = WSGIApp(self.sio)
    self.server = pywsgi.WSGIServer((self.host, self.port), socketApp)
    self.pcList = {}  # 클라이언트 리스트 {"PC01": sid}
    self.sid_to_pc = {} #{"sid":"PC01"}
    self.cleanup_done=False #정리 작업을 위한 플래그
    self.cleanup_lock=lock.Semaphore()
    self.greenlet=None  #greenlet 저장용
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
            f"tab_contents 키 확인: {computer_id in main_window.tab.tab_contents}"
        )
      main_window.tab.tab_contents[computer_id].setup_data(self.pcList, self.sio)  #TabContents pcList setup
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
    stasut_msg=data[2]
    computer_id=self.sid_to_pc[sid]
    
    #현재 시간
    now = datetime.datetime.now()
    nowDatetime=now.strftime('%Y-%m-%d %H:%M')
    self.signal_generator.log.emit(log_message,character_name, nowDatetime, stasut_msg, computer_id)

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
  
  def cleanup(self):
    with self.cleanup_lock:  # Lock으로 보호 (메인스레드와 그린렛이 동시 접근)
      if self.cleanup_done:
        return
      self.cleanup_done = True  # Cleanup 시작
      print("Cleanup 시작")
      try:
        # 클라이언트 종료 및 서버 종료 로직
        for pc, sid in list(self.pcList.items()):
          print(f"Disconnecting client: {pc}")
          try:
            self.sio.disconnect(sid)
          except Exception as e:
            print(f"Error disconnecting client {sid}: {e}")

        if self.server.started:
          try:
            self.server.stop()
            print("서버가 정상적으로 종료되었습니다.")
          except Exception as e:
            print(f"서버 종료 중 오류 발생: {e}")

        if self.greenlet and not self.greenlet.dead:
          try:
            self.greenlet.kill()
            print("Greenlet이 종료되었습니다.")
          except Exception as e:
            print(f"Greenlet 종료 중 오류 발생: {e}")
      except Exception as e:
            print(f"Cleanup 중 예외 발생: {e}")

  def runServer(self, server):  # 서버 실행을 위한 함수
    try:
      print("서버 실행")
      server.serve_forever()  # 서버 실행
    except Exception as e:
        print(f"Server error: {e}")
    finally:
      self.cleanup()  # Gevent Lock을 사용해 안전하게 Cleanup

# class GuiHandler:
#   def __init__(self, main_window):
#     self.main_window = main_window

#   def handle_cleanup(self):
#     if self.main_window.ws_server:
#       self.main_window.ws_server.cleanup()
if __name__ == "__main__":
  app = QApplication(sys.argv)
  app.setEffectEnabled(Qt.UI_AnimateCombo, False)
  main_window = MainWindow()
  ws_server=WebSocketServer('192.168.50.29', 5000, main_window)
  #웹 소켓 connet에서 발생하는 tab를 위해 main_window를 ws_server에 전달
  #즉, gui변경이 웹 소켓에서 발생해야되는 상황.


  # 서버 실행 (Greenlet 스레드:gevent wsgi에 있는 스레드)
  ws_server.greenlet = spawn(ws_server.runServer, ws_server.server)  

  main_window.setup_server(ws_server.cleanup) 
  main_window.show()

  # PyQt 타이머로 gevent 이벤트 루프 실행
  timer = QTimer()
  timer.timeout.connect(lambda: sleep(0.1))  # gevent 루프 실행
  timer.start(100)  # 100ms마다 실행

  sys.exit(app.exec_())


#--해결해야 할 것들
#1. gui와 서버를 확실히 분리하자
#2. 나머지는 어떻게 할 지 생각해보자.
#3. 클라이언트 접속은 탭에서 색으로 확인 할 수 있는대 가끔 접속은 됬는대 어카운트가 안오는 경우가 있음 어카운트 정보도 표시되게 만들자.
#4. 현재 클라이언트로 emit을 각각의 함수내에서 하니까 어떤 함수에서 어떻게 emit되는지 찾아봐야 한다. emit 하는 함수를 하나로 통합하고 어떤 함수에서의 호출로 emit이 되는지도 표시되게하자.
#5. 현재 핑퐁을 사용하고 있는대 웹 소켓이 제공하는것으로 대체하자.
#6. 연결 종료 함수 좀 정리하자.