import json
import logging

def load_json(json_file):
  with open(json_file, "r", encoding="utf-8") as f:
    return json.load(f)
 
def write_json(json_file, data):
  with open(json_file, "w", encoding="utf-8") as f:
    json.dump(data, f, indent=4, ensure_ascii=False)

COMMAND_GROUPS = ("던전", "루틴", "세팅")
BUNDLE_GROUP = "묶음"
NON_QUEUE_COMMANDS = {"재시작", "게임실행", "CODE", "로그삭제"}
RESERVED_BUNDLE_NAMES = NON_QUEUE_COMMANDS | {"ON", "OFF", "Set Account", "reset"}
MORNING_COMMANDS = ("데일리", "혈맹", "상점")
RARE_ON = "희귀분해ON"
RARE_OFF = "희귀분해OFF"
RARE_CONDITIONS = (1, 2, 4)


def rare_condition_mask(value):
  if type(value) is not int or not 1 <= value <= sum(RARE_CONDITIONS):
    raise ValueError("희귀분해ON 조건 값은 1~7이어야 합니다.")
  return value


def normalize_button_data(data):
  """버튼 설정을 그룹 -> 버튼 이름 -> 설정 딕셔너리 형태로 변환."""
  if not isinstance(data, dict):
    raise ValueError("버튼 설정은 딕셔너리여야 합니다.")

  result = {}
  seen_names = set()
  for group, items in data.items():
    if isinstance(items, list):  # 기존 JSON 형식도 읽을 수 있도록 유지
      pairs = []
      for item in items:
        if not isinstance(item, dict) or "name" not in item:
          raise ValueError(f"잘못된 버튼 설정: {group}")
        pairs.append((item["name"], {k: v for k, v in item.items() if k != "name"}))
    elif isinstance(items, dict):
      pairs = items.items()
    else:
      raise ValueError(f"잘못된 버튼 그룹: {group}")

    result[group] = {}
    for name, config in pairs:
      if not isinstance(name, str) or not name.strip():
        raise ValueError("버튼 이름이 비어 있거나 잘못되었습니다.")
      if name in seen_names or name == "status_check_button":
        raise ValueError(f"중복 또는 예약된 버튼 이름: {name}")
      if not isinstance(config, dict):
        raise ValueError(f"잘못된 버튼 설정: {name}")
      seen_names.add(name)
      result[group][name] = config.copy()
      if group in COMMAND_GROUPS and name == RARE_ON:
        value = config.get("charging", 0)
        # 기존 희귀분해ON은 별도 조건 없이 값이 0이었다. 기본 조건은 1로 설정한다.
        if type(value) is int and value == 0:
          value = 1
        result[group][name]["charging"] = rare_condition_mask(value)
      elif group in COMMAND_GROUPS and name == RARE_OFF:
        result[group][name]["charging"] = 0
      if "subgroup" in config:
        if not isinstance(config["subgroup"], str):
          raise ValueError(f"잘못된 하위 그룹: {name}")
        result[group][name]["subgroup"] = config["subgroup"].strip()
      if "display_name" in config:
        if not isinstance(config["display_name"], str):
          raise ValueError(f"잘못된 표시 이름: {name}")
        result[group][name]["display_name"] = config["display_name"].strip()

    for name, config in result[group].items():
      if group == BUNDLE_GROUP or not name.endswith("ON"):
        continue
      off_config = result[group].get(name[:-2] + "OFF")
      if off_config is None:
        continue
      on_group = config.get("subgroup", "")
      off_group = off_config.get("subgroup", "")
      if on_group and off_group and on_group != off_group:
        raise ValueError(f"{name[:-2]}: ON/OFF의 하위 그룹이 서로 다릅니다.")
  # 기존 PC별 모닝 설정을 읽을 때만 분리한다. 원본 JSON은 저장 전까지 변경하지 않는다.
  routines = result.get("루틴", {})
  if "모닝" in routines:
    migrated = {}
    for name, config in routines.items():
      if name != "모닝":
        migrated[name] = config
        continue
      for member in MORNING_COMMANDS:
        if member not in seen_names:
          migrated[member] = config.copy()
    result["루틴"] = migrated
    bundles = result.setdefault(BUNDLE_GROUP, {})
    for config in bundles.values():
      members = config.get("commands")
      if (isinstance(members, list) and "모닝" in members
          and all(isinstance(member, str) for member in members)):
        config["commands"] = list(dict.fromkeys(
          item for member in members
          for item in (MORNING_COMMANDS if member == "모닝" else (member,))
        ))
    bundles["모닝"] = {"commands": list(MORNING_COMMANDS)}

  commands = {
    name: config
    for group in COMMAND_GROUPS
    for name, config in result.get(group, {}).items()
  }
  for name, config in result.get(BUNDLE_GROUP, {}).items():
    if name in RESERVED_BUNDLE_NAMES:
      raise ValueError(f"예약된 묶음 버튼 이름: {name}")
    members = config.get("commands")
    if not isinstance(members, list) or len(members) < 2:
      raise ValueError(f"{name}: 묶음에는 버튼을 두 개 이상 지정해야 합니다.")
    seen = set()
    for member in members:
      if not isinstance(member, str) or member not in commands or member in NON_QUEUE_COMMANDS:
        raise ValueError(f"{name}: 묶음에서 실행할 수 없는 버튼: {member}")
      if member in seen:
        raise ValueError(f"{name}: 묶음에 중복된 버튼: {member}")
      if (member.endswith("ON") and member[:-2] + "OFF" in seen) or (
        member.endswith("OFF") and member[:-3] + "ON" in seen
      ):
        raise ValueError(f"{name}: 같은 버튼의 ON/OFF를 함께 지정할 수 없습니다.")
      seen.add(member)
    result[BUNDLE_GROUP][name] = {"commands": members.copy()}
  return result


def load_button_json(json_file):
  return normalize_button_data(load_json(json_file))


def toggle_button_style(enabled, border=None):
  color = "#278447" if enabled else "#c43d3d"
  return (
    f"QPushButton {{ background-color: {color}; color: white; "
    f"border: 2px solid {border or color}; border-radius: 3px; padding: 0 6px; }} "
    "QPushButton:pressed { border-color: #303030; }"
  )


# 로그 설정 (프로그램 시작 시 한 번만 실행)
logging.basicConfig(
  filename="server.log",
  level=logging.INFO,
  format="%(asctime)s [%(levelname)s] %(message)s",
  encoding="utf-8"
)

 
