import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import Mock, patch

import gevent

from server import WebSocketServer
from storage import retention_start


class ServerCoreTest(unittest.TestCase):
  def setUp(self):
    tmp = tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    self.tmp = tmp.name
    config = {"x": 10, "y": 20, "xRange": 3, "yRange": 4, "charging": 5}
    self.buttons = {
      "PC01": {"루틴": {"우편": config, "아이템분해": config}},
      "PC02": {"루틴": {"우편": dict(config, x=77)}}
    }
    self.ws = self.make_server()
    self.emit = self.ws.sio.emit = Mock()
    self.ws.connect("sid1", {"QUERY_STRING": "computer_id=PC01"})
    self.ws.revAccount("sid1", {"A": 11, "B": 12})
    self.emit.reset_mock()

  def make_server(self):
    ws = WebSocketServer("127.0.0.1", 0, buttons_by_pc=self.buttons, data_dir=self.tmp)
    self.addCleanup(ws.cleanup)
    return ws

  def test_server_jobs_without_gui(self):
    self.ws.set_time()
    self.ws.scheduler.set_status("PC01", True)
    self.ws.set_time()
    jobs = self.ws.scheduler.get_jobs("routine")
    self.assertEqual(len(jobs), 4)
    self.assertEqual(len(self.ws.scheduler.get_jobs("chkStatusSchedule_PC01")), 1)
    self.assertEqual([job.at_time.hour for job in jobs], [10, 14, 18, 22])
    self.assertTrue(all(10 <= job.at_time.minute <= 50 for job in jobs))
    self.ws.runServer()
    self.ws.set_selection("PC01", ["B"])
    jobs[0].next_run = datetime.now() - timedelta(seconds=1)
    gevent.sleep(0.05)
    self.emit.assert_called_once_with("button_schedule", {
      "우편": [10, 20, 3, 4, 5], "character_list": {"B": 12}
    }, to="sid1")
    self.assertGreater(jobs[0].next_run, datetime.now())
    worker = self.ws.scheduler.worker
    self.ws.cleanup()
    worker.join(timeout=1)
    self.assertTrue(worker.dead)
    self.assertFalse(self.ws.scheduler.jobs)

  def test_dungeon_selection_dispatches_same_command_with_each_pc_coordinates(self):
    group = "파괴된성채"
    default = group + "60레벨"
    selected = group + "70레벨"
    config = {"x": 10, "y": 20, "xRange": 3, "yRange": 4, "charging": 5, "subgroup": group}
    for pc, x in (("PC01", 10), ("PC02", 77)):
      self.ws.set_buttons(pc, {"던전": {
        default: dict(config, display_name="60레벨"),
        selected: dict(config, x=x, display_name="70레벨"),
      }})
    self.ws.connect("sid2", {"QUERY_STRING": "computer_id=PC02"})
    self.ws.revAccount("sid2", {"C": 21})
    self.ws.set_time()
    job, = [j for j in self.ws.scheduler.get_jobs("routine") if j.at_time.hour == 13]
    times = self.ws.scheduler.times
    self.ws.set_dungeon_schedule(group, selected)
    self.assertIs(self.ws.scheduler.times, times)
    self.assertIn(job, self.ws.scheduler.get_jobs("routine"))
    self.emit.reset_mock()
    job.run()
    self.assertEqual(self.emit.call_count, 2)
    self.emit.assert_any_call("button_schedule", {
      selected: [10, 20, 3, 4, 5], "character_list": {"A": 11, "B": 12}
    }, to="sid1")
    self.emit.assert_any_call("button_schedule", {
      selected: [77, 20, 3, 4, 5], "character_list": {"C": 21}
    }, to="sid2")
    restored = self.make_server()
    self.assertEqual(restored.gui_snapshot()["dungeon_schedule"]["selected"][group], selected)
    self.ws.set_dungeon_schedule(group, group + "999레벨")
    self.assertEqual(self.ws.dungeon_schedule[group], selected)
    self.ws.set_buttons("PC02", {"던전": {default: config}})
    self.emit.reset_mock()
    with self.assertLogs(level="WARNING"):
      job.run()
    self.emit.assert_not_called()

  def test_scheduled_commands_use_latest_settings_and_connected_pcs(self):
    self.ws.connect("sid2", {"QUERY_STRING": "computer_id=PC02"})
    self.ws.revAccount("sid2", {"C": 21})
    self.ws.set_time()
    job = self.ws.scheduler.get_jobs("routine")[0]
    self.ws.set_buttons("PC01", {"루틴": {}})
    self.emit.reset_mock()
    job.run()
    self.emit.assert_called_once_with("button_schedule", {
      "우편": [77, 20, 3, 4, 5], "character_list": {"C": 21}
    }, to="sid2")
    self.ws.disconnect("sid2")
    job.run()
    self.assertEqual(self.emit.call_count, 1)

  def test_failed_job_is_rescheduled_and_does_not_block_others(self):
    self.ws.set_time()
    jobs = self.ws.scheduler.get_jobs("routine")[:2]
    for job in jobs:
      job.next_run = datetime.now() - timedelta(seconds=1)
    self.ws.scheduler.dispatch = Mock(side_effect=[RuntimeError("failure"), None])
    with self.assertLogs(level="ERROR"):
      self.ws.scheduler.run_pending()
    self.assertEqual(self.ws.scheduler.dispatch.call_count, 2)
    self.assertTrue(all(job.next_run > datetime.now() for job in jobs))

  def test_first_error_per_character_and_rearm(self):
    ws = self.ws
    def send(button, result="ROUTINE_FAILED", name="A"):
      ws.execution_result("sid1", dict(button_name=button, character_name=name, result=result))
    with patch("server.gevent.get_hub") as hub:
      spawn = hub.return_value.threadpool.spawn
      send("우편")
      send("우편")
      send("모닝")
      send("우편", "SUCCESS")
      send("모닝", "SKIPPED")
      send("기타")
      self.assertEqual(spawn.call_count, 1)
      send("우편", name="B")
      self.assertEqual(spawn.call_count, 2)
      send("모닝", "SUCCESS")
      send("기타", "SUCCESS")
      send("우편")
      self.assertEqual(spawn.call_count, 3)
      ws.set_alerts(False)
      send("우편", name="C")
      ws.set_alerts(True)
      send("모닝", name="C")
      self.assertEqual(spawn.call_count, 3)
    ws.set_alerts(False)
    second = self.make_server()
    self.assertFalse(second.alerts)
    self.assertEqual(len(second.gui_snapshot()["errors"]), 4)
    second.delete_history()
    self.assertFalse(second.history.open_errors())

  def test_manual_and_stale_request(self):
    ws = self.ws
    ws.set_alerts(False)
    ws.on_event = Mock()
    data = dict(button_name="우편", character_name="A", result="ROUTINE_FAILED", message="창 없음")
    ws.execution_result("sid1", data)
    first, = ws.history.open_errors()
    ws.execution_result("sid1", data)
    current, = ws.history.open_errors()
    self.assertNotEqual(current[0], first[0])

    # 이전 실패의 표시 해제는 새 오류를 해제하지 않는다.
    self.assertFalse(ws.history.resolve("PC01", first[0], first[6], False))
    ws.resolve_error("PC01", first[0], first[6], True)
    self.assertEqual(ws.history.open_errors(), [current])
    rows = ws.history.records(date.today())
    self.assertEqual([r[4] for r in rows], ["ROUTINE_FAILED", "MANUAL"])
    self.assertEqual(rows[1][0], first[0])
    self.assertEqual(rows[1][6], first[6])
    self.assertIn("창 없음", rows[1][5])

    ws.resolve_error("PC01", current[0], current[6], True)
    self.assertFalse(ws.history.open_errors())
    rows = ws.history.records(date.today())
    self.assertEqual([r[4] for r in rows], ["MANUAL", "MANUAL"])
    ws.on_event.reset_mock()
    ws.resolve_error("PC01", current[0], current[6], True)
    self.assertIn("request_failed", [c.args[0] for c in ws.on_event.call_args_list])
    self.assertEqual(ws.history.records(date.today()), rows)

  def test_manual_after_reset_and_alert_rearm(self):
    ws = self.ws
    data = dict(button_name="우편", character_name="A", result="ROUTINE_FAILED")
    with patch("server.gevent.get_hub") as hub:
      spawn = hub.return_value.threadpool.spawn
      ws.execution_result("sid1", data)
      first, = ws.history.open_errors()
      self.assertEqual(spawn.call_count, 1)
      ws.reset_errors("PC01")
      self.assertFalse(ws.history.open_errors())
      self.assertEqual(ws.history.records(date.today()), [first])
      ws.resolve_error("PC01", first[0], first[6], True)
      self.assertEqual(ws.history.records(date.today())[0][4], "MANUAL")
      self.assertFalse(ws.history.open_errors())
      self.assertEqual(spawn.call_count, 1)
      ws.execution_result("sid1", data)
      self.assertEqual(spawn.call_count, 2)
      self.assertEqual(len(ws.history.open_errors()), 1)

  def test_manual_historical_record_and_invalid_targets(self):
    store = self.ws.history
    day = date.today() - timedelta(days=1)
    stamp = f"{day} 12:00:00"
    for result in ("SUCCESS", "SKIPPED", "WAKE_FAILED"):
      store.add("PC01", "A", "우편", result, "기존 메시지", stamp)
    records = store.records(day)
    failure, skipped, success = records
    for r in (skipped, success):
      self.assertFalse(store.resolve("PC01", r[0], r[6], True))
    self.assertFalse(store.resolve("PC02", failure[0], stamp, True))
    self.assertFalse(store.resolve("PC01", failure[0], stamp + "0", True))
    self.assertFalse(store.resolve("PC01", failure[0], stamp, False))
    self.assertTrue(store.resolve("PC01", failure[0], stamp, True))
    changed, *unchanged = store.records(day)
    self.assertEqual(changed[:4], failure[:4])
    self.assertEqual(changed[4], "MANUAL")
    self.assertIn("절전 해제/사망 체크 실패", changed[5])
    self.assertIn("기존 메시지", changed[5])
    self.assertEqual(changed[6], stamp)
    self.assertEqual(unchanged, records[1:])
    self.assertFalse(store.records(date.today()))
    self.assertFalse(store.open_errors())

  def test_recovery_does_not_clear_unrelated_error(self):
    ws = self.ws
    ws.set_alerts(False)
    ws.connect("sid2", {"QUERY_STRING": "computer_id=PC02"})
    ws.revAccount("sid2", {"A": 21})
    for sid, name, button, message in (
      ("sid1", "A", "우편", "사냥 멈춰있음"),
      ("sid1", "A", "status_check_button", "사냥 멈춰있음"),
      ("sid1", "A", "아이템분해", "절전 실패"),
      ("sid1", "B", "우편", "사냥 멈춰있음"),
      ("sid2", "A", "우편", "사냥 멈춰있음"),
    ):
      ws.execution_result(sid, dict(button_name=button, character_name=name,
                                    result="SLEEP_FAILED", message=message))
    records = ws.history.records(date.today())
    errors = ws.history.open_errors()
    ws.on_event = Mock()
    ws.logEvent("sid1", ["일반 상태", "A", 1])
    self.assertEqual(ws.history.open_errors(), errors)

    ws.logEvent("sid1", ["복구", "A", 2])
    remaining = ws.history.open_errors()
    self.assertEqual({r[1:4] for r in remaining}, {
      ("PC01", "A", "아이템분해"), ("PC01", "B", "우편"), ("PC02", "A", "우편")
    })
    ws.on_event.assert_any_call("errors", remaining)
    self.assertEqual(ws.history.records(date.today()), records)

  def test_recovery_rearms_alert_when_no_errors_remain(self):
    ws = self.ws
    data = dict(button_name="우편", character_name="A",
                result="SLEEP_FAILED", message="사냥 멈춰있음")
    with patch("server.gevent.get_hub") as hub:
      spawn = hub.return_value.threadpool.spawn
      ws.execution_result("sid1", data)
      self.assertEqual(spawn.call_count, 1)
      ws.logEvent("sid1", ["복구", "A", 2])
      self.assertFalse(ws.history.open_errors())
      ws.execution_result("sid1", data)
      self.assertEqual(spawn.call_count, 2)

  def test_status_errors_only(self):
    for result in ("SUCCESS", "SKIPPED", "INVALID_WINDOW", "ROUTINE_FAILED", "EXCEPTION"):
      self.ws.execution_result("sid1", dict(button_name="status_check_button",
                                            character_name="A", result=result, message="test"))
    rows = self.ws.history.records(date.today())
    self.assertEqual([r[4] for r in rows], ["EXCEPTION", "ROUTINE_FAILED", "INVALID_WINDOW"])

  def test_history_and_diamonds_survive_restart(self):
    result = dict(button_name="우편", character_name="A", result="SUCCESS", message="ok")
    self.ws.execution_result("sid1", result)
    self.ws.execution_result("sid1", dict(result, button_name="status_check_button"))
    self.ws.get_diamond("sid1", ["1,234", "A"])
    self.ws.set_game_server("PC01", "A", "서버1")
    self.ws.disconnect("sid1")
    self.ws.execution_result("sid1", result)
    self.ws.get_diamond("sid1", [0, "A"])
    self.ws.cleanup()

    second = self.make_server()
    second.runServer()
    rows = second.history.records(date.today())
    self.assertEqual([r[1:6] for r in rows], [("PC01", "A", "우편", "SUCCESS", "ok")])
    balances = second.diamonds.records()
    self.assertEqual([r[:4] for r in balances], [
      ("PC01", "A", "서버1", 1234), ("PC01", "B", "", None)
    ])
    second.delete_history()
    self.assertFalse(second.history.records(date.today()))
    self.assertEqual(second.diamonds.records(), balances)

  def test_history_retention_on_start_and_at_midnight(self):
    first = retention_start(date.today())
    self.assertEqual(first, date.today() - timedelta(days=29))
    old = first - timedelta(days=1)
    for day in (first, old):
      self.ws.history.add("PC01", "A", "우편", "SUCCESS", "", day.isoformat())
    self.ws.runServer()
    self.assertFalse(self.ws.history.records(old))
    self.assertEqual(len(self.ws.history.records(first)), 1)
    self.ws.history.add("PC01", "A", "우편", "SUCCESS", "", old.isoformat())
    midnight = self.ws.scheduler.get_jobs()[0]
    self.assertEqual(midnight.at_time.isoformat(), "00:00:00")
    midnight.run()
    self.assertFalse(self.ws.history.records(old))
    self.assertEqual(len(self.ws.history.records(first)), 1)

  def test_invalid_records_and_database_errors(self):
    self.ws.on_event = Mock()
    with self.assertLogs(level="ERROR"):
      self.ws.get_diamond("sid1", ["n/a", "A"])
      self.ws.execution_result("sid1", {"button_name": "우편", "result": "BAD"})
      with patch.object(self.ws.history, "delete_all", side_effect=sqlite3.Error("locked")):
        self.ws.delete_history()
    self.assertEqual([c.args[0] for c in self.ws.on_event.call_args_list],
                     ["diamond_error", "history_error", "delete_failed"])
    self.assertIsNone(self.ws.diamonds.records()[0][3])
    self.assertEqual(self.ws.history.records(date.today()), [])


if __name__ == "__main__":
  unittest.main()
