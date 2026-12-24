import base64
import datetime
import json
import socket
import sqlite3
import sys
from pathlib import Path
from urllib.parse import parse_qs

import gevent
from gevent import pywsgi
from gevent.event import Event
from socketio import Server, WSGIApp

import utils
from shared import (
  DUNGEON_SLOTS, GUI_PORT, MAX_STATUS_MINUTES, PC_COUNT, STATUS_MINUTES,
  dungeon_options, load_dungeon_schedule, save_dungeon_schedule
)
from gui_server import GuiServer
from schedule_manager import Scheduler
from storage import DiamondStore, ExecutionStore, STATUS_BUTTON


class WebSocketServer:
  def __init__(self, host='127.0.0.1', port=4000, *, buttons_by_pc, data_dir=".", on_event=None):
    self.host = host
    self.port = port
    self.on_event = on_event
    self.sio = Server(async_mode='gevent', ping_interval=10, ping_timeout=20,always_connect=True)
    self.server = None
    self.pcList = {}  # 클라이언트 리스트 {"PC01": sid}
    self.sid_to_pc = {} #{"sid":"PC01"}
    self.characters_by_pc = {}  # 현재 연결에서 받은 캐릭터별 윈도우 핸들
    self.cleanup_done = False
    self.buttons_by_pc = {}
    self.bundles_by_pc = {}
    self.selected_by_pc = {}
    self.running = {pc: set() for pc in buttons_by_pc}
    for pc_id, groups in buttons_by_pc.items():
      self.set_buttons(pc_id, groups)

    self.history = ExecutionStore(Path(data_dir) / "execution_history.db")
    self.alerts = self.history.alerts_enabled()
    self.diamonds = DiamondStore(Path(data_dir) / "diamond.db")
    self.scheduler = Scheduler(self.run_scheduled, self.notify)

    self.interval_file = Path(data_dir) / "status_intervals.json"
    self.load_status_intervals()
    self.dungeon_schedule_file = Path(data_dir) / "dungeon_schedule.json"
    self.dungeon_schedule = load_dungeon_schedule(self.dungeon_schedule_file)

    # 이벤트 핸들러 등록
    self.sio.on('connect', self.connect)
    self.sio.on('disconnect', self.disconnect)
    self.sio.on("revAccount", self.revAccount)
    self.sio.on("logEvent", self.logEvent)
    self.sio.on("task_finished", self.task_finished)
    self.sio.on("captured_image", self.captured_image)
    self.sio.on("get_diamond", self.get_diamond)
    self.sio.on("execution_result", self.execution_result)

  def notify(self, event, *args):
    if self.on_event is not None:
      try:
        self.on_event(event, *args)
      except Exception:
        utils.logging.exception("서버 알림 처리 실패: %s", event)

  def set_buttons(self, pc_id, groups):
    self.buttons_by_pc[pc_id] = {
      name: config.copy()
      for group in utils.COMMAND_GROUPS
      for name, config in groups.get(group, {}).items()
    }

    self.bundles_by_pc[pc_id] = {
      name: tuple(config["commands"])
      for name, config in groups.get(utils.BUNDLE_GROUP, {}).items()
    }
    if hasattr(self, "dungeon_schedule"):
      self.notify("dungeon_schedule", self.dungeon_schedule_state())

  def set_selection(self, pc_id, names):
    if pc_id in self.characters_by_pc:
      self.selected_by_pc[pc_id] = tuple(names)

  def gui_snapshot(self):
    return {
      "errors": self.history.open_errors(),
      "alerts": self.alerts,
      "online": list(self.pcList),
      "accounts": self.characters_by_pc,
      "selected": self.selected_by_pc,
      "running": {pc: sorted(names) for pc, names in self.running.items()},
      "times": self.scheduler.times,
      "status": self.scheduler.status,
      "intervals": self.scheduler.intervals.copy(),
      "dungeon_schedule": self.dungeon_schedule_state(),
    }

  def dungeon_schedule_state(self):
    return {"options": dungeon_options(self.buttons_by_pc), "selected": self.dungeon_schedule.copy()}

  def set_dungeon_schedule(self, group, command):
    state = self.dungeon_schedule_state()
    if not isinstance(group, str) or not isinstance(command, str) or command not in state["options"].get(group, {}):
      self.notify("dungeon_schedule", state)
      self.notify("request_failed", "모든 PC에 등록된 던전만 예약할 수 있습니다.")
      return
    if self.dungeon_schedule[group] != command:
      selected = {**self.dungeon_schedule, group: command}
      try:
        save_dungeon_schedule(self.dungeon_schedule_file, selected)
      except OSError:
        utils.logging.exception("던전 예약 설정 저장 실패: %s", group)
        self.notify("dungeon_schedule", state)
        self.notify("request_failed", "던전 예약 설정을 저장하지 못했습니다.")
        return
      self.dungeon_schedule = selected
    self.notify("dungeon_schedule", self.dungeon_schedule_state())

  def load_status_intervals(self):
    try:
      saved = json.loads(self.interval_file.read_text(encoding="utf-8"))
      if not isinstance(saved, dict):
        raise ValueError("잘못된 상태 확인 설정")
    except FileNotFoundError:
      return
    except (OSError, ValueError):
      utils.logging.exception("상태 확인 주기 로드 실패. 기본값을 사용합니다.")
      return
    for pc, minutes in saved.items():
      if pc in self.buttons_by_pc and type(minutes) is int and 1 <= minutes <= MAX_STATUS_MINUTES:
        self.scheduler.intervals[pc] = minutes
      else:
        utils.logging.warning("잘못된 상태 확인 주기 pc=%s minutes=%r", pc, minutes)

  def set_status_interval(self, pc_id, minutes):
    if pc_id not in self.buttons_by_pc or type(minutes) is not int or not 1 <= minutes <= MAX_STATUS_MINUTES:
      raise ValueError("잘못된 상태 확인 주기")
    scheduler = self.scheduler
    if scheduler.intervals.get(pc_id, STATUS_MINUTES) != minutes:
      intervals = {**scheduler.intervals, pc_id: minutes}
      temp = self.interval_file.with_suffix(".tmp")
      try:
        temp.write_text(json.dumps(intervals, indent=2), encoding="utf-8")
        temp.replace(self.interval_file)
      except OSError:
        utils.logging.exception("상태 확인 주기 저장 실패 pc=%s", pc_id)
        self.notify("request_failed", "상태 확인 주기를 저장하지 못했습니다.")
        return
      scheduler.intervals = intervals
      if pc_id in scheduler.status:
        scheduler.set_status(pc_id, True)
    self.notify("status_interval", pc_id, minutes)

  def set_status(self, pc_id, enabled):
    self.scheduler.set_status(pc_id, enabled)

  def set_time(self):
    available = {name for buttons in self.buttons_by_pc.values() for name in buttons}
    available.update(name for bundles in self.bundles_by_pc.values() for name in bundles)
    options = dungeon_options(self.buttons_by_pc)
    self.scheduler.set_time(available, {group for group, commands in options.items() if commands})

  def run_scheduled(self, button, source, pc_id=None):
    dungeon = DUNGEON_SLOTS.get(button) if source == "schedule" else None
    if dungeon:
      button = self.dungeon_schedule[dungeon]
      if button not in dungeon_options(self.buttons_by_pc)[dungeon]:
        utils.logging.warning("던전 예약 실행 생략: 모든 PC에 등록되지 않은 버튼 %s", button)
        return
    targets = (pc_id,) if pc_id is not None else self.buttons_by_pc
    for pc in targets:
      if (button == "status_check_button" or button in self.buttons_by_pc[pc]
          or button in self.bundles_by_pc.get(pc, {})):
        self.send_command(pc, button, source)

  def _emit_to_client(self, computer_id, event, data, source, btn_name=None, callback=None):
    sid = self.pcList.get(computer_id)
    info = (computer_id, source, event, btn_name or "-")
    if self.cleanup_done or not sid:
      reason = "SHUTDOWN" if self.cleanup_done else "OFFLINE"
      utils.logging.warning(
        "전송 생략 pc=%s source=%s event=%s button=%s reason=%s", *info, reason
      )
      return False

    try:
      if callback is None:
        self.sio.emit(event, data, to=sid)
      else:
        self.sio.emit(event, data, to=sid, callback=callback)
    except Exception:
      utils.logging.exception("전송 실패 pc=%s source=%s event=%s button=%s", *info)
      return False

    utils.logging.info("전송 완료 pc=%s source=%s event=%s button=%s", *info)
    return True

  def request_account(self, computer_id, source="set_account"):
    return self._emit_to_client(computer_id, "reqAccount", "어카운트 정보 요청!", source)

  def send_command(self, computer_id, btn_name, source="button"):
    bundle = self.bundles_by_pc.get(computer_id, {}).get(btn_name)
    if bundle is not None:
      if self.running.get(computer_id, set()).intersection(bundle):
        utils.logging.info("묶음 전송 생략 pc=%s button=%s reason=RUNNING", computer_id, btn_name)
        return False
      sid = self.pcList.get(computer_id)
      for command in bundle:
        if self.pcList.get(computer_id) != sid or not self._send_single_command(
          computer_id, command, source, confirm_queued=True
        ):
          utils.logging.warning("묶음 전송 중단 pc=%s bundle=%s button=%s", computer_id, btn_name, command)
          return False
      return True
    return self._send_single_command(computer_id, btn_name, source)

  def _send_single_command(self, computer_id, btn_name, source, confirm_queued=False):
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
      config = self.buttons_by_pc.get(computer_id, {}).get(btn_name)
      selected_names = self.selected_by_pc.get(computer_id)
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

    # Socket.IO의 ACK는 이벤트 핸들러가 큐 등록을 끝냈다는 의미이며 루틴 결과를 기다리지 않는다.
    acknowledged = Event() if confirm_queued else None
    callback = (lambda *_: acknowledged.set()) if acknowledged is not None else None
    sent = self._emit_to_client(computer_id, event, data, source, btn_name, callback)
    if sent and event == "button_schedule":
      self.running[computer_id].add(btn_name)
      self.notify("command_sent", btn_name, computer_id)
    if sent and acknowledged is not None and not acknowledged.wait(timeout=3):
      utils.logging.warning("큐 등록 응답 시간 초과 pc=%s button=%s", computer_id, btn_name)
      return False
    return sent

  def connect(self, sid, environ):
    if self.cleanup_done:
      return False

    params = parse_qs(environ.get("QUERY_STRING", ""))
    computer_id = params.get("computer_id", [None])[0]
    if computer_id not in self.buttons_by_pc:
      utils.logging.warning("등록되지 않은 PC 연결 요청: %s", computer_id)
      return False

    previous_sid = self.pcList.get(computer_id)
    if previous_sid and previous_sid != sid:
      self.disconnect(previous_sid, "replaced")

    self.pcList[computer_id] = sid
    self.sid_to_pc[sid] = computer_id
    utils.logging.info("connect 성공: %s (sid=%s)", computer_id, sid)
    self.notify("client_status", "ON", computer_id)
    self.request_account(computer_id, source="connect")

  def disconnect(self, sid, reason=None):
    computer_id = self.sid_to_pc.pop(sid, None)
    if computer_id is None or self.pcList.get(computer_id) != sid:
      return

    del self.pcList[computer_id]
    self.characters_by_pc.pop(computer_id, None)
    self.selected_by_pc.pop(computer_id, None)
    self.running[computer_id].clear()
    utils.logging.info("연결 해제 pc=%s reason=%s", computer_id, reason)
    self.notify("client_status", "OFF", computer_id)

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
    self.selected_by_pc[computer_id] = tuple(data)
    self.notify("set_account", computer_id, data)
    try:
      self.diamonds.register_characters(computer_id, data)
    except (sqlite3.Error, TypeError, ValueError):
      utils.logging.exception("다이아 캐릭터 등록 실패: %s", computer_id)
      self.notify("diamond_error", "캐릭터 등록 실패 (로그 확인)")
      return
    self.notify("diamond_changed")

  def logEvent(self, sid, data):
    #[log_message, id, flag]
    log_message=data[0]
    character_name=data[1]
    status_msg=data[2]
    computer_id = self.sid_to_pc.get(sid)
    if computer_id is None:
      return

    if status_msg == 2:
      # 루틴에 관계없이 해당 캐릭터의 사냥 중단 오류만 해제한다.
      try:
        self.history.execute("""
          DELETE FROM open_errors WHERE pc=? AND name=?
          AND failure_id IN (SELECT id FROM execution_history WHERE message='사냥 멈춰있음')
        """, (computer_id, str(character_name)))
        self.publish_errors()
      except sqlite3.Error:
        utils.logging.exception("사냥 복구 상태 저장 실패")
        self.notify("history_error", "사냥 복구 상태 저장 실패")

    #현재 시간
    now = datetime.datetime.now()
    nowDatetime=now.strftime('%Y-%m-%d %H:%M')
    self.notify("log", log_message,character_name, nowDatetime, status_msg, computer_id)

  def task_finished(self, sid, btn_name):
    computer_id = self.sid_to_pc.get(sid)
    if computer_id is None:
      return
    self.running[computer_id].discard(btn_name)
    self.notify("task_finished", btn_name, computer_id)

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
    self.notify("captured_image", id, current_time, f"./image_files/{id}.png", computer_id)

  def get_diamond(self, sid, data):
    computer_id = self.sid_to_pc.get(sid)
    if computer_id is None:
      return
    try:
      self.diamonds.update_diamond(computer_id, data[1], data[0])
    except (sqlite3.Error, ValueError, OverflowError, TypeError, IndexError, KeyError):
      utils.logging.exception("다이아 저장 실패: %s / %r", computer_id, data)
      self.notify("diamond_error", "다이아 저장 실패 (로그 확인)")
      return
    self.notify("diamond_changed")

  def load_diamonds(self):
    try:
      records = self.diamonds.records()
    except sqlite3.Error:
      utils.logging.exception("다이아 조회 실패")
      self.notify("diamond_error", "조회 실패 (로그 확인)")
      return
    self.notify("diamond_records", records)

  def set_game_server(self, pc_id, name, game_server):
    try:
      self.diamonds.set_game_server(pc_id, name, game_server)
    except sqlite3.Error:
      utils.logging.exception("게임 서버 설정 실패: %s / %s", pc_id, name)
      self.notify("save_failed", "게임 서버 설정을 저장하지 못했습니다.")
      return
    self.notify("diamond_changed")

  def execution_result(self, sid, data):
    computer_id = self.sid_to_pc.get(sid)
    if computer_id is None:
      utils.logging.warning("등록되지 않은 SID: %s", sid)
      return
    try:
      saved, first = self.history.record_result(computer_id, data)
      self.publish_errors()
    except (sqlite3.Error, ValueError, TypeError, KeyError):
      utils.logging.exception("실행 이력 저장 실패: %s / %r", computer_id, data)
      self.notify("history_error", "실행 이력 저장 실패 (로그 확인)")
      return
    if saved:
      self.notify("history_changed")

    if first and self.alerts:
      routine = data["button_name"]
      if routine == STATUS_BUTTON:
        routine = "Status Check"
      gevent.get_hub().threadpool.spawn(
        self.show_toast, computer_id, str(data["character_name"]), routine, data.get("message") or data["result"]
      )

  @staticmethod
  def show_toast(pc, name, routine, message):
    if sys.platform != "win32":
      return

    try:
      from windows_toasts import Toast, WindowsToaster

      toast = Toast()
      toast.text_fields = [
        f"{pc} · {name} 오류",
        f"{routine} · {message}"
      ]
      WindowsToaster("Lin2M").show_toast(toast)
    except Exception:
      utils.logging.exception("Windows 알림 실패 pc=%s name=%s", pc, name)

  def set_alerts(self, enabled):
    try:
      self.history.set_alerts(enabled)
      self.alerts = enabled
    finally:
      self.notify("alerts", self.alerts)

  def publish_errors(self):
    self.notify("errors", self.history.open_errors())

  def resolve_error(self, pc, failure_id, stamp, manual):
    if type(manual) is not bool or not self.history.resolve(pc, failure_id, stamp, manual):
      self.notify("request_failed", "이미 처리되었거나 변경된 오류입니다.")
    self.publish_errors()
    self.notify("history_changed")

  def reset_errors(self, pc):
    self.history.execute("DELETE FROM open_errors WHERE pc=?", (pc,))
    self.publish_errors()

  def load_history(self, day):
    try:
      records = self.history.records(day)
    except sqlite3.Error:
      utils.logging.exception("실행 이력 조회 실패")
      self.notify("history_error", "실행 이력 조회 실패 (로그 확인)")
      return
    self.notify("history_records", day, records)

  def prune_history(self):
    try:
      self.history.prune(datetime.date.today())
      self.publish_errors()
    except sqlite3.Error:
      utils.logging.exception("실행 이력 자동 삭제 실패")
      self.notify("history_error", "자동 삭제 실패 (로그 확인)")

  def delete_history(self):
    try:
      self.history.delete_all()
      self.publish_errors()
    except sqlite3.Error:
      utils.logging.exception("실행 이력 전체 삭제 실패")
      self.notify("delete_failed", "실행 이력을 삭제하지 못했습니다.")
      return
    self.notify("history_deleted")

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
    self.prune_history()
    self.scheduler.every().day.at("00:00").do(self.prune_history)
    self.scheduler.start()
    utils.logging.info("서버 시작: %s:%s", self.host, self.server.server_port)

  def cleanup(self):
    if self.cleanup_done:
      return
    self.cleanup_done = True
    self.scheduler.stop()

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


def load_buttons():
  buttons = {}
  for index in range(1, PC_COUNT + 1):
    pc = f"PC{index:02d}"
    try:
      buttons[pc] = utils.load_button_json(f"json_files/PC_buttons/{pc}_btn.json")
    except (OSError, ValueError):
      utils.logging.exception("%s 버튼 설정을 읽지 못했습니다.", pc)
      buttons[pc] = {}
  return buttons


def main(host="192.168.50.29", port=5000, gui_port=GUI_PORT):
  server = gui = None
  try:
    server = WebSocketServer(host, port, buttons_by_pc=load_buttons())
    server.runServer()
    gui = GuiServer(server, gui_port)
    gui.start()
    print(f"서버 실행 중 {host}:{server.server.server_port} / GUI 포트 {gui.listener.server_port}"
          " (종료 Ctrl+C)", flush=True)
    while server.server.started and gui.listener.started:
      gevent.sleep(1)
    utils.logging.error("서버가 예기치 않게 중지되었습니다.")
    return 1
  except KeyboardInterrupt:
    return 0
  except Exception as exc:
    utils.logging.exception("서버 실행 실패")
    print(f"서버 실행 실패: {exc}", file=sys.stderr)
    return 1
  finally:
    try:
      if gui is not None:
        gui.stop()
    finally:
      if server is not None:
        server.cleanup()


if __name__ == "__main__":
  raise SystemExit(main())
