import json
import logging

def load_json(json_file):
  with open(json_file, "r", encoding="utf-8") as f:
    return json.load(f)
 
def write_json(json_file, data):
  with open(json_file, "w", encoding="utf-8") as f:
    json.dump(data, f, indent=4, ensure_ascii=False)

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
      if "subgroup" in config:
        if not isinstance(config["subgroup"], str):
          raise ValueError(f"잘못된 하위 그룹: {name}")
        result[group][name]["subgroup"] = config["subgroup"].strip()

    for name, config in result[group].items():
      if not name.endswith("ON"):
        continue
      off_config = result[group].get(name[:-2] + "OFF")
      if off_config is None:
        continue
      on_group = config.get("subgroup", "")
      off_group = off_config.get("subgroup", "")
      if on_group and off_group and on_group != off_group:
        raise ValueError(f"{name[:-2]}: ON/OFF의 하위 그룹이 서로 다릅니다.")
  return result


def load_button_json(json_file):
  return normalize_button_data(load_json(json_file))


# 로그 설정 (프로그램 시작 시 한 번만 실행)
logging.basicConfig(
  filename="server.log",
  level=logging.INFO,
  format="%(asctime)s [%(levelname)s] %(message)s",
  encoding="utf-8"
)

 