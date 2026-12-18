import logging
import random
from datetime import datetime, timedelta

import gevent
import schedule


# 표시 이름, 실행 시각(시). 분은 스케줄 설정 시 결정한다.
ROUTINES = (
  (("모닝", "09"), ("오전 우편", "10"), ("오후 우편", "14"),
   ("저녁 우편", "18"), ("밤 우편", "22")),
  (("파괴된성채", "13"), ("격전의섬", "19"))
)
STATUS_MINUTES = 30


class Scheduler(schedule.Scheduler):
  def __init__(self, dispatch, notify):
    super().__init__()
    self.dispatch = dispatch
    self.notify = notify
    self.status_counts = {}
    self.worker = None

  def start(self):
    if self.worker is None:
      self.worker = gevent.spawn(self._run)

  def _run(self):
    # Socket.IO와 같은 gevent 루프에서 실행한다.
    while True:
      self.run_pending()
      gevent.sleep(1)

  def stop(self):
    self.clear()
    if self.worker is not None:
      self.worker.kill(block=False)
      self.worker = None

  def set_time(self, available_buttons):
    self.clear("routine")
    minutes = [random.randint(10, 50) for _ in range(5)]
    rows = []
    for group in ROUTINES:
      times = []
      for title, hour in group:
        at = f"{hour}:{random.choice(minutes):02d}"
        times.append(at)
        button = title.split()[-1]
        if button in available_buttons:
          self.every().day.at(at).do(self._dispatch, button, "schedule").tag("routine")
        else:
          logging.warning("스케줄 등록 제외: 없는 버튼 %s", button)
      rows.append(times)
    self.notify("schedule_times", rows)

  def _dispatch(self, button, source, pc_id=None):
    try:
      self.dispatch(button, source, pc_id)
    except Exception:
      # 실패한 예약이 매초 재시도되거나 나머지 예약을 중단하지 않도록 한다.
      logging.exception("예약 실행 실패 pc=%s source=%s button=%s", pc_id, source, button)

  def set_status(self, pc_id, enabled):
    tag = f"chkStatusSchedule_{pc_id}"
    self.clear(tag)
    if enabled:
      job = self.every(STATUS_MINUTES).minutes.do(self._check_status, pc_id).tag(tag)
      self._notify_next(pc_id, job.next_run)
    else:
      self.notify("status_schedule", pc_id, None, None)

  def _notify_next(self, pc_id, next_run):
    button = "아이템분해" if self.status_counts.get(pc_id) == 2 else "status_check_button"
    self.notify("status_schedule", pc_id, next_run.strftime("%H:%M:%S"), button)

  def _check_status(self, pc_id):
    count = (self.status_counts.get(pc_id, 0) + 1) % 3
    self.status_counts[pc_id] = count
    button = "아이템분해" if count == 0 else "status_check_button"
    self._dispatch(button, "status_check", pc_id)
    self._notify_next(pc_id, datetime.now() + timedelta(minutes=STATUS_MINUTES))
