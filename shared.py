import json
from pathlib import Path


GUI_HOST = "127.0.0.1"
GUI_PORT = 5001
PC_COUNT = 8
STATUS_MINUTES = 30
MAX_STATUS_MINUTES = 1440

# 표시 이름, 실행 시각(시). 분은 스케줄 설정 시 결정한다.
ROUTINES = (
  (("모닝", "09"), ("오전 우편", "10"), ("오후 우편", "14"),
   ("저녁 우편", "18"), ("밤 우편", "22")),
  (("파괴된성채60레벨", "13"), ("격전의섬60레벨", "19"))
)


def token_file(port):
  return Path.home() / f".lin2m-gui-{port}.token"


def encode(event, *args):
  return (json.dumps([event, args], ensure_ascii=False) + "\n").encode("utf-8")
