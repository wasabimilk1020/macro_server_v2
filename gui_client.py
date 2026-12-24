import json
import logging
from datetime import date
from functools import partialmethod

from PyQt5.QtCore import QObject, QTimer, pyqtSignal
from PyQt5.QtNetwork import QTcpSocket

from shared import GUI_HOST, GUI_PORT, encode, token_file


class GuiClient(QObject):
  """GUI 스레드의 비동기 소켓. 끊긴 동안의 명령은 재전송하지 않는다."""
  connection_changed = pyqtSignal(bool, str)
  MAX_ATTEMPTS = 5

  def __init__(self, parent, port=GUI_PORT):
    super().__init__(parent)
    self.port = port
    self.on_event = None
    self.ready = False
    self.attempts = 0
    self.closing = False
    self.socket = QTcpSocket(self)
    self.socket.connected.connect(self.authenticate)
    self.socket.readyRead.connect(self.receive)
    self.socket.stateChanged.connect(self.state_changed)
    self.timer = QTimer(self)
    self.timer.setSingleShot(True)
    self.timer.timeout.connect(self.retry)
    self.timeout = QTimer(self)
    self.timeout.setSingleShot(True)
    self.timeout.timeout.connect(self.socket.abort)
    self.can_retry = False

  def start(self):
    self.attempts = 0
    self.can_retry = False
    self.retry()

  def retry(self):
    self.attempts += 1
    self.connection_changed.emit(False, f"서버 연결 중 ({self.attempts}/{self.MAX_ATTEMPTS})")
    self.timeout.start(5000)
    self.socket.connectToHost(GUI_HOST, self.port)

  def authenticate(self):
    try:
      token = token_file(self.port).read_text(encoding="ascii")
    except (OSError, UnicodeError):
      logging.exception("GUI 인증 파일 읽기 실패")
      self.socket.abort()
      return
    self.socket.write((token + "\n").encode())

  def state_changed(self, state):
    if state != QTcpSocket.UnconnectedState:
      return
    self.ready = False
    self.timeout.stop()
    if self.closing or self.can_retry:
      return
    if self.attempts < self.MAX_ATTEMPTS:
      self.connection_changed.emit(False, "서버 연결 끊김 · 2초 후 재연결")
      self.timer.start(2000)
    else:
      self.can_retry = True
      self.connection_changed.emit(False, "서버 연결 실패 · server.py 실행 여부를 확인해 주세요.")

  def close(self):
    self.closing = True
    self.ready = False
    self.timer.stop()
    self.timeout.stop()
    self.socket.disconnectFromHost()

  def receive(self):
    while self.socket.canReadLine():
      try:
        event, args = json.loads(bytes(self.socket.readLine()))
        if event == "busy":
          self.can_retry = True
          self.socket.abort()
          self.connection_changed.emit(False, "다른 관리 화면이 이미 연결되어 있습니다.")
          return
        if event == "history_records":
          args[0] = date.fromisoformat(args[0])
        if event == "snapshot":
          self.timeout.stop()
          self.ready = True
        self.on_event(event, *args)
        if event == "snapshot":
          self.attempts = 0
          self.connection_changed.emit(True, "서버 연결됨")
      except Exception:
        logging.exception("GUI 응답 처리 실패")
        self.socket.abort()
        return

  def send(self, action, *args):
    if self.ready:
      self.socket.write(encode(action, *args))

  def load_history(self, day):
    self.send("load_history", day.isoformat())

  set_alerts = partialmethod(send, "set_alerts")
  resolve_error = partialmethod(send, "resolve_error")
  reset_errors = partialmethod(send, "reset_errors")
  request_account = partialmethod(send, "request_account")
  send_command = partialmethod(send, "send_command")
  set_buttons = partialmethod(send, "set_buttons")
  set_selection = partialmethod(send, "set_selection")
  set_status_interval = partialmethod(send, "set_status_interval")
  set_status = partialmethod(send, "set_status")
  set_time = partialmethod(send, "set_time")
  set_dungeon_schedule = partialmethod(send, "set_dungeon_schedule")
  load_diamonds = partialmethod(send, "load_diamonds")
  set_game_server = partialmethod(send, "set_game_server")
  delete_history = partialmethod(send, "delete_history")
