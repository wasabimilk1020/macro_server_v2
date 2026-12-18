import logging
import sys

from gevent import sleep
from PyQt5.QtCore import QObject, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt5.QtWidgets import QApplication, QMessageBox

from gui_main import MainWindow
from schedule_manager import ROUTINES


class GuiBridge(QObject):
  """서버의 Python 콜백을 GUI 스레드의 슬롯으로 전달한다."""
  received = pyqtSignal(str, object)

  def __init__(self, window, server):
    super().__init__(window.tab)
    self.tabs = window.tab
    self.history = window.execution_history
    diamonds = window.diamond_status
    self.handlers = {
      "log": self.tabs.addLog,
      "set_account": self.set_account,
      "client_status": self.client_status,
      "command_sent": self.tabs.start_animation,
      "task_finished": self.tabs.stop_animation,
      "captured_image": self.tabs.image_layout,
      "schedule_times": window.schedule_table.set_time,
      "status_schedule": self.show_status_schedule,
      "diamond_changed": diamonds.refresh,
      "diamond_records": diamonds.show_records,
      "diamond_error": diamonds.info_label.setText,
      "history_changed": self.history.schedule_refresh,
      "history_deleted": self.history.refresh,
      "history_records": self.history.show_records,
      "history_error": self.history.info_label.setText,
      "save_failed": lambda message: QMessageBox.warning(diamonds, "저장 실패", message),
      "delete_failed": lambda message: QMessageBox.warning(self.history, "삭제 실패", message),
    }
    self.received.connect(self.dispatch)
    server.on_event = self.notify

    for tab in self.tabs.tab_contents.values():
      tab.command_requested.connect(server.send_command)
      tab.account_requested.connect(server.request_account)
      tab.buttons_changed.connect(server.set_buttons)
      tab.selection_changed.connect(server.set_selection)
      tab.status_requested.connect(server.scheduler.set_status)

    window.schedule_table.set_headers([[title for title, _ in group] for group in ROUTINES])
    window.schedule_set_btn.clicked.connect(server.set_time)
    diamonds.records_requested.connect(server.load_diamonds)
    diamonds.game_server_requested.connect(server.set_game_server)
    self.history.records_requested.connect(server.load_history)
    self.history.delete_requested.connect(server.delete_history)
    diamonds.refresh()
    self.history.refresh()

  def notify(self, event, *args):
    self.received.emit(event, args)

  @pyqtSlot(str, object)
  def dispatch(self, event, args):
    try:
      self.handlers[event](*args)
    except Exception:
      logging.exception("GUI 알림 처리 실패: %s", event)

  def client_status(self, status, pc_id):
    self.tabs.client_status_label(status, pc_id)
    if status == "OFF":
      self.tabs.stop_all_animations(pc_id)

  def set_account(self, pc_id, characters):
    self.tabs.set_account(pc_id, characters)
    self.history.schedule_refresh()

  def show_status_schedule(self, pc_id, next_time, next_button):
    self.tabs.tab_contents[pc_id].show_status_schedule(next_time, next_button)


def main(server_type=None, *, preview=False):
  if server_type is None:
    from server import WebSocketServer
    server_type = WebSocketServer

  app = QApplication(sys.argv)
  app.setEffectEnabled(Qt.UI_AnimateCombo, False)
  main_window = MainWindow()
  ws_server = None
  try:
    buttons = {pc: tab.buttonsFromJson for pc, tab in main_window.tab.tab_contents.items()}
    ws_server = server_type('192.168.50.29', 5000, buttons_by_pc=buttons)
    main_window.bridge = GuiBridge(main_window, ws_server)
    if not preview:
      ws_server.runServer()
  except Exception as e:
    logging.exception("서버 시작 실패")
    if ws_server is not None:
      ws_server.cleanup()
    QMessageBox.critical(None, "서버 시작 실패", str(e))
    return 1

  timer = QTimer()

  def process_gevent():
    sleep(0.1)
    if not ws_server.server.started:
      timer.stop()
      logging.error("서버가 예기치 않게 중지되었습니다.")
      ws_server.cleanup()
      QMessageBox.critical(
        main_window, "서버 중지", "서버가 중지되었습니다. 프로그램을 다시 실행해 주세요."
      )

  timer.timeout.connect(process_gevent)
  app.aboutToQuit.connect(timer.stop)
  app.aboutToQuit.connect(ws_server.cleanup)
  if not preview:
    timer.start(100)
  main_window.show()
  return app.exec_()


if __name__ == "__main__":
  raise SystemExit(main())
