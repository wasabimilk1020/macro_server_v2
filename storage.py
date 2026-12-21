import sqlite3
from contextlib import closing
from datetime import datetime, timedelta


RETENTION_DAYS = 30
STATUS_BUTTON = 'status_check_button'
EXCLUDED_BUTTONS = {'재시작', '게임실행', 'CODE'}
RESULT_LABELS = {
  'MANUAL': '수동 완료',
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
FAILURE_RESULTS = frozenset(RESULT_LABELS) - {'SUCCESS', 'MANUAL', 'SKIPPED'}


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

    self.execute('''
      CREATE TABLE IF NOT EXISTS open_errors (
        pc TEXT, name TEXT, routine TEXT, failure_id INTEGER UNIQUE,
        PRIMARY KEY (pc, name, routine),
        FOREIGN KEY (failure_id) REFERENCES execution_history(id) ON DELETE CASCADE
      )
    ''')
    self.execute('CREATE TABLE IF NOT EXISTS preferences (key TEXT PRIMARY KEY, value INTEGER)')

  def execute(self, sql, params=(), read=False):
    db = sqlite3.connect(self.db_path)
    try:
      with db:
        db.execute("PRAGMA foreign_keys=ON")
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

  def open_errors(self):
    return self.execute("""
      SELECT h.id, h.pc_id, h.character_name, h.button_name, h.result, h.message, h.executed_at
      FROM open_errors e JOIN execution_history h ON h.id=e.failure_id ORDER BY h.id DESC
    """, read=True)

  def alerts_enabled(self):
    rows = self.execute("SELECT value FROM preferences WHERE key='alerts'", read=True)
    return bool(rows[0][0]) if rows else True

  def set_alerts(self, enabled):
    if type(enabled) is not bool:
      raise ValueError("잘못된 알림 설정")
    self.execute("INSERT OR REPLACE INTO preferences VALUES ('alerts', ?)", (enabled,))

  def resolve(self, pc, failure_id, stamp, manual):
    with closing(sqlite3.connect(self.db_path)) as db, db:
      db.execute("BEGIN IMMEDIATE")
      row = db.execute("""
        SELECT result, message FROM execution_history
        WHERE pc_id=? AND id=? AND executed_at=?
      """, (pc, failure_id, stamp)).fetchone()
      if not row or row[0] not in FAILURE_RESULTS:
        return False
      if manual:
        result, message = row
        original = f"기존 결과: {RESULT_LABELS[result]}"
        if message:
          original += f" · {message}"
        db.execute("""
          UPDATE execution_history SET result='MANUAL', message=?
          WHERE id=?
        """, (original, failure_id))
      deleted = db.execute("DELETE FROM open_errors WHERE pc=? AND failure_id=?",
                           (pc, failure_id)).rowcount
      return manual or bool(deleted)

  def record_result(self, pc_id, data):
    button = str(data['button_name'])
    result = str(data['result'])
    if result not in RESULT_LABELS or result == 'MANUAL':
      raise ValueError('알 수 없는 실행 결과: ' + result)
    if button in EXCLUDED_BUTTONS or (button == STATUS_BUTTON and result == 'SKIPPED'):
      return False, False
    key = (pc_id, str(data['character_name']), button)
    save = button != STATUS_BUTTON or result != 'SUCCESS'
    first = False
    with closing(sqlite3.connect(self.db_path)) as db, db:
      if save:
        cursor = db.execute("""
          INSERT INTO execution_history (pc_id, character_name, button_name, result, message, executed_at)
          VALUES (?, ?, ?, ?, ?, ?)
        """, (*key, result, str(data.get('message', '')), datetime.now().isoformat(" ", "microseconds")))
      if result == 'SUCCESS':
        db.execute("DELETE FROM open_errors WHERE pc=? AND name=? AND routine=?", key)
      elif result != 'SKIPPED':
        first = not db.execute("SELECT 1 FROM open_errors WHERE pc=? AND name=?", key[:2]).fetchone()
        db.execute("INSERT OR REPLACE INTO open_errors VALUES (?, ?, ?, ?)", (*key, cursor.lastrowid))
    return save, first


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
        active INTEGER NOT NULL DEFAULT 1,
        PRIMARY KEY (pc_id, character_name)
      )
    ''')
    columns = self.execute('PRAGMA table_info(diamond_balance)', read=True)
    if not any(row[1] == 'active' for row in columns):
      self.execute('ALTER TABLE diamond_balance ADD COLUMN active INTEGER NOT NULL DEFAULT 1')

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
    names = list(character_list)
    with closing(sqlite3.connect(self.db_path)) as db, db:
      db.execute('UPDATE diamond_balance SET active = 0 WHERE pc_id = ?', (pc_id,))
      db.executemany('''
        INSERT INTO diamond_balance (pc_id, character_name, active) VALUES (?, ?, 1)
        ON CONFLICT(pc_id, character_name) DO UPDATE SET active = 1
      ''', [(pc_id, name) for name in names])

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
      FROM diamond_balance WHERE active = 1 ORDER BY pc_id, character_name
    ''', read=True)
