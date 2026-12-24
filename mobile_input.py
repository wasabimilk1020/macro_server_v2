from PyQt5 import sip
from PyQt5.QtCore import QObject, QElapsedTimer, QEvent, QPointF, QTimer, Qt
from PyQt5.QtGui import QMouseEvent
from PyQt5.QtWidgets import QApplication, QAbstractItemView, QPushButton, QWidget


class MobileLongPress(QObject):
  HOLD_MS = 1000

  def __init__(self, window):
    super().__init__(window)
    self.window = window
    self.enabled = False
    self.target = None
    self.menu_owner = None
    self.replaying = False
    self.timer = QElapsedTimer()
    self.hold_timer = QTimer(self)
    self.hold_timer.setSingleShot(True)
    self.hold_timer.setTimerType(Qt.PreciseTimer)
    self.hold_timer.timeout.connect(self.open_held_menu)
    self.ignore_release = False

  def set_enabled(self, enabled):
    if self.enabled == enabled:
      return
    self.enabled = enabled
    if enabled:
      QApplication.instance().installEventFilter(self)
    else:
      self.clear()
      self.ignore_release = False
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
    self.hold_timer.stop()
    self.cancelled = True
    if isinstance(self.target, QPushButton) and not sip.isdeleted(self.target):
      self.target.setDown(False)

  def clear(self):
    if self.target is not None:
      self.cancel()
    self.target = None
    self.menu_owner = None

  def open_held_menu(self):
    target, owner = self.target, self.menu_owner
    if target is None or self.cancelled:
      return
    if (sip.isdeleted(target) or sip.isdeleted(owner)
        or not target.isVisible() or not target.isEnabled()):
      self.cancel()
      return
    pos = target.mapFromGlobal(self.start_pos)
    self.clear()
    # 메뉴의 중첩 이벤트 루프에서 최초 터치의 release를 먼저 차단한다.
    self.ignore_release = True
    owner.customContextMenuRequested.emit(pos)

  def eventFilter(self, watched, event):
    if not self.enabled or self.replaying:
      return False
    kind = event.type()

    # QWindow의 원래 마우스 처리는 유지하고 위젯으로 전달된 이벤트만 처리한다.
    if kind in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick,
                QEvent.MouseButtonRelease, QEvent.MouseMove):
      if not isinstance(watched, QWidget):
        return False
      if self.ignore_release:
        if kind == QEvent.MouseMove:
          if event.buttons() & Qt.LeftButton:
            return True
        elif event.button() == Qt.LeftButton:
          self.ignore_release = False
          if kind == QEvent.MouseButtonRelease:
            return True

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
      self.hold_timer.start(self.HOLD_MS)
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
      # 타이머보다 release가 먼저 처리된 경우에도 일반 클릭으로 바뀌지 않도록 한다.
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
