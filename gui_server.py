import json
import logging
import secrets
import socket
from datetime import date

import gevent
from gevent.queue import Full, Queue
from gevent.server import StreamServer

from shared import GUI_HOST, GUI_PORT, encode, token_file
from utils import normalize_button_data


class GuiServer:
  """같은 PC의 관리 화면 한 개만 연결한다. 게임 클라이언트와 포트를 공유하지 않는다."""

  def __init__(self, server, port=GUI_PORT):
    self.server = server
    self.port = port
    self.listener = None
    self.token = secrets.token_hex(32)
    self.path = None
    self.peer = None
    self.outbox = None
    self.actions = {
      "set_alerts": server.set_alerts,
      "resolve_error": server.resolve_error,
      "reset_errors": server.reset_errors,
      "request_account": server.request_account,
      "send_command": server.send_command,
      "set_buttons": self.set_buttons,
      "set_selection": server.set_selection,
      "set_time": server.set_time,
      "set_dungeon_schedule": server.set_dungeon_schedule,
      "set_status_interval": server.set_status_interval,
      "set_status": server.set_status,
      "load_diamonds": server.load_diamonds,
      "set_game_server": server.set_game_server,
      "load_history": lambda day: server.load_history(date.fromisoformat(day)),
      "delete_history": server.delete_history,
    }

  def start(self):
    sock = socket.create_server((GUI_HOST, self.port))
    try:
      sock.setblocking(False)
      self.listener = StreamServer(sock, self.handle)
      self.listener.start()
    except Exception:
      sock.close()
      raise
    path = token_file(self.listener.server_port)
    path.unlink(missing_ok=True)
    path.touch(mode=0o600, exist_ok=False)
    self.path = path
    path.write_text(self.token, encoding="ascii")
    self.server.on_event = self.notify

  def stop(self):
    self.server.on_event = None
    self.drop_peer()
    if self.listener is not None:
      self.listener.stop()
    if self.path is not None:
      self.path.unlink(missing_ok=True)
      self.path = None

  def set_buttons(self, pc, groups):
    self.server.set_buttons(pc, normalize_button_data(groups))

  def dispatch(self, line):
    action, args = json.loads(line)
    if not isinstance(args, list) or action not in self.actions:
      raise ValueError("지원하지 않는 GUI 요청")
    if action not in ("set_alerts", "set_time", "set_dungeon_schedule", "load_diamonds", "load_history", "delete_history"):
      if not args or args[0] not in self.server.buttons_by_pc:
        raise ValueError("등록되지 않은 PC")
    self.actions[action](*args)

  def drop_peer(self):
    if self.peer is not None:
      try:
        self.peer.shutdown(socket.SHUT_RDWR)
      except OSError:
        logging.debug("이미 닫힌 GUI 연결")
      self.peer = None
      self.outbox = None

  def notify(self, event, *args):
    if self.outbox is None:
      return
    if event == "history_records":
      args = (args[0].isoformat(), args[1])
    try:
      self.outbox.put_nowait(encode(event, *args))
    except Full:
      # 느린 GUI 때문에 클라이언트 처리와 스케줄러가 대기하지 않도록 한다.
      logging.warning("GUI 전송 대기열 초과. 연결을 해제합니다.")
      self.drop_peer()

  def write_events(self, peer, outbox):
    try:
      while True:
        peer.sendall(outbox.get())
    except OSError:
      if self.peer is peer:
        self.drop_peer()

  def handle(self, peer, address):
    writer = None
    try:
      with peer.makefile("rb") as stream:
        peer.settimeout(5)
        if not secrets.compare_digest(stream.readline(80), (self.token + "\n").encode()):
          return
        if self.peer is not None:
          peer.sendall(encode("busy"))
          return
        peer.settimeout(None)
        self.peer = peer
        self.outbox = Queue(maxsize=256)
        self.notify("snapshot", self.server.gui_snapshot())
        writer = gevent.spawn(self.write_events, peer, self.outbox)
        logging.info("GUI 연결")
        while self.peer is peer:
          line = stream.readline(1024 * 1024)
          if not line or not line.endswith(b"\n"):
            break
          try:
            self.dispatch(line)
          except Exception:
            logging.exception("GUI 요청 처리 실패")
            self.notify("request_failed", "요청 처리 실패. server.log를 확인해 주세요.")
    except OSError as exc:
      logging.info("GUI 통신 종료: %s", exc)
    finally:
      if writer is not None:
        writer.kill(block=False)
      if self.peer is peer:
        self.drop_peer()
        logging.info("GUI 연결 해제")
