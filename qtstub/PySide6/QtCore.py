"""Minimal QtCore stub: Qt enum namespace + QTimer placeholder."""


class QPoint:
    def __init__(self, x=0, y=0):
        self._x = int(x)
        self._y = int(y)

    def x(self):
        return self._x

    def y(self):
        return self._y


class QSize:
    def __init__(self, w=0, h=0):
        self._w = int(w)
        self._h = int(h)

    def width(self):
        return self._w

    def height(self):
        return self._h


class QRect:
    def __init__(self, x=0, y=0, w=0, h=0):
        if isinstance(x, QPoint):
            self._x, self._y = x.x(), x.y()
            self._w = y.width() if isinstance(y, QSize) else int(y or 0)
            self._h = y.height() if isinstance(y, QSize) else int(w or 0)
        else:
            self._x, self._y, self._w, self._h = int(x), int(y), int(w), int(h)

    def x(self):
        return self._x

    def y(self):
        return self._y

    def width(self):
        return self._w

    def height(self):
        return self._h

    def right(self):
        return self._x + self._w - 1

    def bottom(self):
        return self._y + self._h - 1

    def topLeft(self):
        return QPoint(self._x, self._y)

    def size(self):
        return QSize(self._w, self._h)

    def contains(self, p):
        return (self._x <= p.x() <= self.right()
                and self._y <= p.y() <= self.bottom())


class Qt:
    NoBrush = 0
    Horizontal = 1
    Vertical = 2
    AlignLeft = 0x01
    AlignRight = 0x82
    AlignHCenter = 0x04
    AlignTop = 0x20
    AlignBottom = 0x40
    AlignVCenter = 0x80
    AlignCenter = 0x84
    UserRole = 0x0100
    DisplayRole = 0x00
    PointingHandCursor = 13
    ArrowCursor = 0
    WaitCursor = 3
    Key_Escape = 0x01000000
    LeftButton = 1
    RightButton = 2
    NoButton = 0
    ScrollBarAlwaysOff = 1
    ScrollBarAlwaysOn = 2
    ScrollBarAsNeeded = 0
    Checked = 2
    Unchecked = 0
    ItemIsUserCheckable = 16
    KeepAspectRatio = 1
    NoPen = 0
    SmoothTransformation = 1
    transparent = 19


class QTimer:
    def __init__(self, parent=None):
        self._parent = parent
        self.timeout = _Signal()

    def setSingleShot(self, b):
        pass

    def setInterval(self, ms):
        self._interval = ms

    def interval(self):
        return getattr(self, "_interval", 0)

    def start(self, ms=0):
        self._active = True

    def stop(self):
        self._active = False

    def isActive(self):
        return getattr(self, "_active", False)

    @staticmethod
    def singleShot(ms, cb):
        pass


class Signal:
    """Descriptor-style signal factory (class-level use)."""

    def __init__(self, *types):
        self._types = types
        self._name = None

    def __set_name__(self, owner, name):
        self._name = name

    def __get__(self, obj, objtype=None):
        if obj is None:
            return self
        key = f"_sig_{self._name}"
        sig = obj.__dict__.get(key)
        if sig is None:
            sig = _Signal()
            obj.__dict__[key] = sig
        return sig


class _Signal:
    def __init__(self):
        self._cbs = []

    def connect(self, cb):
        self._cbs.append(cb)

    def emit(self, *a):
        for cb in list(self._cbs):
            cb(*a)


# --- Beta11 integration: classes current screens import that the stub
# lacked (test_native_team_h import chain). Minimal no-op shapes.
class QObject:
    def __init__(self, parent=None):
        self._parent = parent


class _QEventMeta(type):
    def __getattr__(cls, name):
        return hash(name) % 10000


class QEvent(metaclass=_QEventMeta):
    def __init__(self, type_=0):
        self._type = type_

    def type(self):
        return self._type


class QRectF(QRect):
    pass


class QPointF:
    def __init__(self, *args):
        self._args = args


class QSettings:
    _store = {}

    def __init__(self, *a, **k):
        pass

    def value(self, key, default=None, type=None):
        return self._store.get(key, default)

    def setValue(self, key, value):
        self._store[key] = value

    def sync(self):
        pass


class QThread(QObject):
    def start(self):
        pass

    def quit(self):
        pass

    def wait(self, *a):
        return True

    def isRunning(self):
        return False


class QEasingCurve:
    Linear = 0
    OutCubic = 1
    InOutQuad = 2


class QPropertyAnimation(QObject):
    def __init__(self, *a, **k):
        super().__init__()
        self.finished = _Signal()

    def setDuration(self, *a):
        pass

    def setStartValue(self, *a):
        pass

    def setEndValue(self, *a):
        pass

    def setEasingCurve(self, *a):
        pass

    def start(self, *a):
        pass

    def stop(self):
        pass


def Property(*a, **k):
    def deco(fn):
        return fn
    return deco


def Slot(*a, **k):
    def deco(fn):
        return fn
    return deco
