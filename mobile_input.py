from PyQt5 import sip
from PyQt5.QtCore import QObject, QElapsedTimer, QEvent, QPointF, Qt
from PyQt5.QtGui import QMouseEvent
from PyQt5.QtWidgets import QApplication, QAbstractItemView, QPushButton, QWidget


class MobileLongPress(QObject):
  HOLD_MS = 600

  def __init__(self, window):
    super().__init__(window)
    self.window = window
    self.enabled = False
    self.target = None
    self.menu_owner = None
    self.replaying = False
    self.timer = QElapsedTimer()

  def set_enabled(self, enabled):
    if self.enabled == enabled:
      return
    self.enabled = enabled
    if enabled:
      QApplication.instance().installEventFilter(self)
    else:
      self.clear()
      QApplication.instance().removeEventFilter(self)

  def context_owner(self, widget):
    if isinstance(widget, QPushButton):
      owner = widget
    elif (isinstance(widget, QWidget) and
          isinstance(widget.parentWidget(), QAbstractItemView) and
          widget.parentWidget().viewport() is widget):
      owner = widget.parentWidget()
    else:
      return None
    if owner.contextMenuPolicy() != Qt.CustomContextMenu or not owner.isEnabled():
      return None
    parent = owner
    while parent is not None:
      if parent is self.window:
        return owner
      parent = parent.parentWidget()
    return None

  def cancel(self):
    self.cancelled = True
    if isinstance(self.target, QPushButton) and not sip.isdeleted(self.target):
      self.target.setDown(False)

  def clear(self):
    if self.target is not None:
      self.cancel()
    self.target = None
    self.menu_owner = None

  def eventFilter(self, watched, event):
    if not self.enabled or self.replaying:
      return False
    kind = event.type()

    if kind in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
      if event.button() != Qt.LeftButton:
        if self.target is not None:
          self.cancel()
        return False
      self.clear()
      owner = self.context_owner(watched)
      if owner is None:
        return False
      self.target = watched
      self.menu_owner = owner
      self.start_pos = event.globalPos()
      self.press_kind = kind
      self.modifiers = event.modifiers()
      self.cancelled = False
      self.timer.start()
      if isinstance(watched, QPushButton):
        watched.setDown(True)
      return True

    if self.target is None:
      return False

    if kind in (QEvent.Hide, QEvent.EnabledChange) and (
        watched is self.target or watched is self.menu_owner):
      self.cancel()
      return False

    if kind in (QEvent.ContextMenu, QEvent.WindowDeactivate):
      self.cancel()
      return False

    if kind == QEvent.MouseMove:
      if (event.globalPos() - self.start_pos).manhattanLength() >= QApplication.startDragDistance():
        self.cancel()
      return True

    if kind != QEvent.MouseButtonRelease or event.button() != Qt.LeftButton:
      return False

    target, owner = self.target, self.menu_owner
    start, end = self.start_pos, event.globalPos()
    press_kind, modifiers = self.press_kind, self.modifiers
    held = self.timer.elapsed() >= self.HOLD_MS
    cancelled = self.cancelled or (
      (end - start).manhattanLength() >= QApplication.startDragDistance())
    self.clear()
    if (cancelled or sip.isdeleted(target) or sip.isdeleted(owner)
        or not target.isVisible() or not target.isEnabled()
        or not target.rect().contains(target.mapFromGlobal(end))):
      return True

    if held:
      # 손을 뗀 뒤 메뉴를 열어 같은 터치가 메뉴 항목을 선택하지 않도록 한다.
      owner.customContextMenuRequested.emit(target.mapFromGlobal(start))
    else:
      # 짧은 터치는 Qt의 기존 클릭/선택 동작을 그대로 사용한다.
      self.replaying = True
      try:
        for event_kind, position, buttons, mods in (
          (press_kind, start, Qt.LeftButton, modifiers),
          (QEvent.MouseButtonRelease, end, Qt.NoButton, event.modifiers()),
        ):
          if sip.isdeleted(target):
            break
          mouse_event = QMouseEvent(
            event_kind, QPointF(target.mapFromGlobal(position)), QPointF(position),
            Qt.LeftButton, buttons, mods)
          QApplication.sendEvent(target, mouse_event)
      finally:
        self.replaying = False
    return True
