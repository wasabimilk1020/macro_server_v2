import sqlite3
from datetime import datetime, timedelta


RETENTION_DAYS = 30
STATUS_BUTTON = 'status_check_button'
EXCLUDED_BUTTONS = {'재시작', '게임실행', 'CODE'}
RESULT_LABELS = {
  'SUCCESS': '성공',
  'SKIPPED': '건너뜀',
  'INVALID_WINDOW': '윈도우 없음',
  'WINDOW_ACTIVATION_FAILED': '윈도우 활성화 실패',
  'WAKE_FAILED': '절전 해제/사망 체크 실패',
  'INVALID_DATA': '데이터 오류',
  'ROUTINE_FAILED': '루틴 실패',
  'SLEEP_FAILED': '절전/사냥 확인 실패',
  'EXCEPTION': '실행 예외',
  'UNKNOWN': '결과 확인 불가'
}


def retention_start(today):
  return today - timedelta(days=RETENTION_DAYS - 1)


class ExecutionStore:
  def __init__(self, db_path):
    self.db_path = db_path
    self.execute('''
      CREATE TABLE IF NOT EXISTS execution_history (
        id INTEGER PRIMARY KEY,
        pc_id TEXT NOT NULL,
        character_name TEXT NOT NULL,
        button_name TEXT NOT NULL,
        result TEXT NOT NULL,
        message TEXT NOT NULL DEFAULT '',
        executed_at TEXT NOT NULL
      )
    ''')
    self.execute('''
      CREATE INDEX IF NOT EXISTS idx_execution_date
      ON execution_history (executed_at)
    ''')

  def execute(self, sql, params=(), read=False):
    db = sqlite3.connect(self.db_path)
    try:
      with db:
        cursor = db.execute(sql, params)
        if read:
          return cursor.fetchall()
    finally:
      db.close()

  def add(self, pc_id, name, button_name, result, message, executed_at):
    self.execute('''
      INSERT INTO execution_history
        (pc_id, character_name, button_name, result, message, executed_at)
      VALUES (?, ?, ?, ?, ?, ?)
    ''', (pc_id, name, button_name, result, message, executed_at))

  def records(self, day):
    return self.execute('''
      SELECT id, pc_id, character_name, button_name, result, message, executed_at
      FROM execution_history
      WHERE executed_at >= ? AND executed_at < ?
      ORDER BY executed_at DESC, id DESC
    ''', (day.isoformat(), (day + timedelta(days=1)).isoformat()), read=True)

  def prune(self, today):
    self.execute('DELETE FROM execution_history WHERE executed_at < ?',
                 (retention_start(today).isoformat(),))

  def delete_all(self):
    self.execute('DELETE FROM execution_history')

  def record_result(self, pc_id, data):
    button = str(data['button_name'])
    if button in EXCLUDED_BUTTONS:
      return False
    result = str(data['result'])
    if button == STATUS_BUTTON and result in ('SUCCESS', 'SKIPPED'):
      return False
    if result not in RESULT_LABELS:
      raise ValueError('알 수 없는 실행 결과: ' + result)
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')
    self.add(str(pc_id), str(data['character_name']), button,
             result, str(data.get('message', '')), now)
    return True


class DiamondStore:
  def __init__(self, db_path):
    self.db_path = db_path
    self.execute('''
      CREATE TABLE IF NOT EXISTS diamond_balance (
        pc_id TEXT NOT NULL,
        character_name TEXT NOT NULL,
        game_server TEXT NOT NULL DEFAULT '',
        diamond INTEGER,
        updated_at TEXT,
        PRIMARY KEY (pc_id, character_name)
      )
    ''')

  def execute(self, sql, params=(), many=False, read=False):
    db = sqlite3.connect(self.db_path)
    try:
      with db:
        if many:
          db.executemany(sql, params)
        else:
          cursor = db.execute(sql, params)
          if read:
            return cursor.fetchall()
    finally:
      db.close()

  def register_characters(self, pc_id, character_list):
    self.execute(
      'INSERT OR IGNORE INTO diamond_balance (pc_id, character_name) VALUES (?, ?)',
      [(pc_id, name) for name in character_list], many=True
    )

  def update_diamond(self, pc_id, name, diamond):
    text = str(diamond).strip().replace(',', '')
    if not text.isdecimal():
      raise ValueError('잘못된 다이아 값: ' + text)
    diamond = int(text)
    db = sqlite3.connect(self.db_path)
    try:
      with db:
        db.execute(
          'INSERT OR IGNORE INTO diamond_balance (pc_id, character_name) VALUES (?, ?)',
          (pc_id, name)
        )
        db.execute('''
          UPDATE diamond_balance SET diamond = ?, updated_at = ?
          WHERE pc_id = ? AND character_name = ?
        ''', (diamond, datetime.now().strftime('%Y-%m-%d %H:%M:%S'), pc_id, name))
    finally:
      db.close()

  def set_game_server(self, pc_id, name, game_server):
    self.execute('''
      UPDATE diamond_balance SET game_server = ?
      WHERE pc_id = ? AND character_name = ?
    ''', (game_server, pc_id, name))

  def records(self):
    return self.execute('''
      SELECT pc_id, character_name, game_server, diamond, updated_at
      FROM diamond_balance ORDER BY pc_id, character_name
    ''', read=True)
