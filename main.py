import logging
import sys

from PyQt5.QtCore import QObject, Qt, pyqtSignal, pyqtSlot
from PyQt5.QtWidgets import QApplication, QMessageBox, QPushButton

from gui_client import GuiClient
from gui_main import MainWindow
from shared import ROUTINES, STATUS_MINUTES


class GuiBridge(QObject):
  """서버 알림을 GUI 스레드의 슬롯으로 전달한다."""
  received = pyqtSignal(str, object)

  def __init__(self, window, server):
    super().__init__(window.tab)
    self.window = window
    self.tabs = window.tab
    self.history = window.execution_history
    diamonds = window.diamond_status
    self.handlers = {
      "request_failed": lambda message: QMessageBox.warning(window, "요청 실패", message),
      "alerts": self.history.show_alerts,
      "errors": self.show_errors,
      "log": self.tabs.addLog,
      "set_account": self.set_account,
      "client_status": self.client_status,
      "command_sent": self.tabs.start_animation,
      "task_finished": self.tabs.stop_animation,
      "captured_image": self.tabs.image_layout,
      "schedule_times": window.schedule_table.set_time,
      "dungeon_schedule": self.show_dungeon_schedule,
      "status_interval": lambda pc, minutes: self.tabs.tab_contents[pc].show_interval(minutes),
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
      tab.resolve_requested.connect(server.resolve_error)
      tab.reset_requested.connect(server.reset_errors)
      tab.command_requested.connect(server.send_command)
      tab.account_requested.connect(server.request_account)
      tab.buttons_changed.connect(server.set_buttons)
      tab.selection_changed.connect(server.set_selection)
      tab.interval_requested.connect(server.set_status_interval)
      tab.status_requested.connect(server.set_status)

    self.history.alert_btn.clicked.connect(server.set_alerts)
    window.schedule_table.set_headers([[title for title, _ in group] for group in ROUTINES])
    window.schedule_table.dungeon_requested.connect(server.set_dungeon_schedule)
    window.schedule_set_btn.clicked.connect(lambda: server.set_time())
    diamonds.records_requested.connect(server.load_diamonds)
    diamonds.game_server_requested.connect(server.set_game_server)
    self.history.records_requested.connect(server.load_history)
    self.history.delete_requested.connect(server.delete_history)

  def show_dungeon_schedule(self, state):
    self.window.schedule_table.set_dungeons(state)
    for tab in self.tabs.tab_contents.values():
      tab.activity.set_dungeon_schedule(state["selected"])

  def show_errors(self, records):
    for pc, tab in self.tabs.tab_contents.items():
      tab.show_errors([r for r in records if r[1] == pc])

  def restore(self, state):
    self.history.show_alerts(state.get("alerts", True))
    self.show_errors(state.get("errors", []))
    for pc, tab in self.tabs.tab_contents.items():
      self.client_status("ON" if pc in state["online"] else "OFF", pc)
      self.tabs.set_account(pc, state["accounts"].get(pc), state["selected"].get(pc, []))
      tab.show_interval(state.get("intervals", {}).get(pc, STATUS_MINUTES))
      tab.show_status_schedule(*state["status"].get(pc, (None, None)))
      for button in state["running"].get(pc, []):
        tab.start_animation(button)
    table = self.window.schedule_table
    table.set_time(state["times"])
    self.show_dungeon_schedule(state["dungeon_schedule"])
    self.window.diamond_status.refresh()
    self.history.refresh()

  def notify(self, event, *args):
    if event == "snapshot":
      # 초기 상태 복원에 실패하면 화면을 활성화하지 않고 다시 연결한다.
      self.restore(*args)
    else:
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


def main():
  app = QApplication(sys.argv)
  app.setEffectEnabled(Qt.UI_AnimateCombo, False)
  window = MainWindow()
  client = GuiClient(window)
  window.bridge = GuiBridge(window, client)
  reconnect = QPushButton("다시 연결")
  reconnect.clicked.connect(client.start)
  window.statusBar().addPermanentWidget(reconnect)

  def connection_changed(ready, message):
    window.centralWidget().setEnabled(ready)
    window.statusBar().showMessage(message)
    reconnect.setVisible(client.can_retry)
    if not ready:
      for pc in window.tab.tab_contents:
        window.bridge.client_status("OFF", pc)

  client.connection_changed.connect(connection_changed)
  app.aboutToQuit.connect(client.close)
  client.start()
  window.show()
  return app.exec_()


if __name__ == "__main__":
  raise SystemExit(main())
