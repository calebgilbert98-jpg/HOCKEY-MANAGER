"""Functional-minimal QtWidgets stub for headless UI logic tests.

Widgets record their state so tests can assert on the rendered tree
(labels' text, combo items, table cells). Signals fire synchronously.
"""
from .QtCore import _Signal


class QWidget:
    def __init__(self, parent=None):
        self._parent = parent
        self._kids = []
        if isinstance(parent, QWidget):
            parent._kids.append(self)
        self._layout = None
        self._visible = True
        self._deleted = False
        self._object_name = ""
        self._stylesheet = ""
        self._min_height = 0

    def setLayout(self, layout):
        self._layout = layout

    def layout(self):
        return self._layout

    def setVisible(self, v):
        self._visible = bool(v)

    def isVisible(self):
        return self._visible

    def deleteLater(self):
        """Takes its children with it, as Qt does."""
        self._deleted = True
        for kid in self._kids:
            if not kid._deleted:
                kid.deleteLater()

    def setObjectName(self, n):
        self._object_name = n

    def objectName(self):
        return self._object_name

    def setStyleSheet(self, s):
        self._stylesheet = s

    def styleSheet(self):
        return getattr(self, "_stylesheet", "")

    def setMinimumHeight(self, h):
        self._min_height = h

    def setMinimumSize(self, w, h):
        self._min_size = (w, h)

    def width(self):
        return 640

    def height(self):
        return 320

    def update(self):
        pass

    def setFixedWidth(self, w):
        self._fixed_width = w

    def setFixedHeight(self, h):
        self._fixed_height = h

    def font(self):
        from .QtGui import QFont
        return QFont()

    def setFont(self, f):
        self._font = f

    def setProperty(self, name, value):
        if not hasattr(self, "_props"):
            self._props = {}
        self._props[name] = value
        return True

    def property(self, name):
        return getattr(self, "_props", {}).get(name)

    # Beta11 integration: common QWidget surface current screens use.
    def setToolTip(self, t):
        self._tooltip = str(t)

    def setAccessibleName(self, n):
        self._accessible_name = str(n)

    def accessibleName(self):
        return getattr(self, "_accessible_name", "")

    def setAccessibleDescription(self, d):
        self._accessible_desc = str(d)

    def toolTip(self):
        return getattr(self, "_tooltip", "")

    def setEnabled(self, b):
        self._enabled = bool(b)

    def isEnabled(self):
        return getattr(self, "_enabled", True)

    def show(self):
        self._visible = True

    def hide(self):
        self._visible = False

    def setWindowTitle(self, t):
        self._window_title = str(t)

    def windowTitle(self):
        return getattr(self, "_window_title", "")

    def resize(self, *a):
        pass

    def setFixedSize(self, *a):
        pass

    def setMinimumWidth(self, w):
        self._min_width = w

    def setMaximumWidth(self, w):
        self._max_width = w

    def setMaximumHeight(self, h):
        self._max_height = h

    def setSizePolicy(self, *a):
        pass

    def setCursor(self, *a):
        pass

    def setIconSize(self, *a):
        pass

    def setHorizontalScrollBarPolicy(self, *a):
        pass

    def setVerticalScrollBarPolicy(self, *a):
        pass

    def setFocus(self, *a):
        pass

    def raise_(self):
        pass

    def lower(self):
        pass

    def close(self):
        return True

    def parentWidget(self):
        return self._parent

    def window(self):
        return self

    def viewport(self):
        return self

    def installEventFilter(self, f):
        pass

    def removeEventFilter(self, f):
        pass


class _BoxLayout:
    def __init__(self, parent=None):
        self._items = []
        if parent is not None and hasattr(parent, "setLayout"):
            parent.setLayout(self)

    def addWidget(self, w, *args):
        self._items.append(("widget", w))

    def addLayout(self, l, *args):
        self._items.append(("layout", l))

    def addStretch(self, *a):
        self._items.append(("stretch", None))

    def setContentsMargins(self, *a):
        pass

    def setSpacing(self, *a):
        pass

    def setAlignment(self, *a):
        pass

    def count(self):
        return len(self._items)

    def takeAt(self, i):
        kind, obj = self._items.pop(i)
        return _LayoutItem(obj)

    def widgets(self):
        return [o for k, o in self._items if k == "widget"]


class QVBoxLayout(_BoxLayout):
    pass


class QHBoxLayout(_BoxLayout):
    pass


class _LayoutItem:
    def __init__(self, obj):
        self._obj = obj

    def widget(self):
        return self._obj if isinstance(self._obj, QWidget) else None


class QLabel(QWidget):
    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._text = str(text)
        self._word_wrap = False

    def setText(self, t):
        self._text = str(t)

    def text(self):
        return self._text

    def setWordWrap(self, b):
        self._word_wrap = b

    def setAlignment(self, a):
        pass


class QComboBox(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []
        self._idx = -1
        self._blocked = False
        self.currentIndexChanged = _Signal()
        self.currentTextChanged = _Signal()

    def blockSignals(self, b):
        self._blocked = bool(b)
        return True

    def clear(self):
        self._items = []
        self._idx = -1

    def addItem(self, text, data=None):
        self._items.append((str(text), data))
        if self._idx < 0:
            # Real QComboBox selects the first item added; without
            # this currentData() read None and filters dropped all.
            self._idx = 0

    def count(self):
        return len(self._items)

    def setCurrentIndex(self, i):
        if i != self._idx:
            self._idx = i
            if not self._blocked:
                self.currentIndexChanged.emit(i)

    def currentIndex(self):
        return self._idx

    def currentData(self):
        if 0 <= self._idx < len(self._items):
            return self._items[self._idx][1]
        return None

    def currentText(self):
        if 0 <= self._idx < len(self._items):
            return self._items[self._idx][0]
        return ""

    def findData(self, d):
        for i, (_t, _d) in enumerate(self._items):
            if _d == d:
                return i
        return -1

    def findText(self, t):
        for i, (_t, _d) in enumerate(self._items):
            if _t == t:
                return i
        return -1

    def itemData(self, i):
        return self._items[i][1]

    def itemText(self, i):
        return self._items[i][0]


class QTableWidgetItem:
    def __init__(self, text=""):
        self._text = str(text)
        self._data = {}

    def text(self):
        return self._text

    def setText(self, text):
        self._text = str(text)

    def setData(self, role, value):
        self._data[int(role)] = value
        if int(role) in (0, 2):     # display and edit: the text
            self._text = str(value)

    def data(self, role):
        return self._text if int(role) in (0, 2) else self._data.get(int(role))


class _Header:
    def setVisible(self, b):
        pass

    def defaultSectionSize(self):
        return self.__dict__.get("_default_size", 30)

    def setDefaultSectionSize(self, n):
        self._default_size = int(n)

    def setStretchLastSection(self, b):
        pass

    def setSectionResizeMode(self, *a):
        pass

    def setStretchLastSection(self, b):
        pass

    def __getattr__(self, name):
        # Tolerate any other header customization in headless tests.
        return lambda *a, **k: None


class QTableWidget(QWidget):
    NoEditTriggers = 0
    SelectRows = 1

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = 0
        self._cols = 0
        self._labels = []
        self._cells = {}
        self.cellClicked = _Signal()
        self.itemSelectionChanged = _Signal()

    def resizeColumnsToContents(self):
        pass

    def setColumnCount(self, n):
        self._cols = n

    def setRowCount(self, n):
        self._rows = n
        for cell in [c for c in self._cells if c[0] >= n]:
            del self._cells[cell]

    def rowCount(self):
        return self._rows

    def columnCount(self):
        return self._cols

    def setHorizontalHeaderLabels(self, labels):
        self._labels = list(labels)

    def horizontalHeaderLabels(self):
        return self._labels

    def setEditTriggers(self, *a):
        pass

    def setSelectionBehavior(self, *a):
        pass

    def verticalHeader(self):
        return _Header()

    def horizontalHeader(self):
        return _Header()

    def setAlternatingRowColors(self, b):
        pass

    def setSortingEnabled(self, b):
        pass

    def setItemDelegate(self, d):
        self._delegate = d

    def setItemDelegateForColumn(self, c, d):
        pass

    def setSelectionMode(self, *a):
        pass

    def setWordWrap(self, b):
        pass

    def setColumnWidth(self, c, w):
        pass

    def setRowHeight(self, r, h):
        pass

    def columnWidth(self, c):
        return 100

    def setHorizontalHeaderItem(self, c, item):
        pass

    def setItem(self, r, c, item):
        self._cells[(r, c)] = item

    def item(self, r, c):
        return self._cells.get((r, c))

    def cell_text(self, r, c):
        it = self._cells.get((r, c))
        return it.text() if it is not None else ""


class QAbstractItemView:
    NoEditTriggers = 0
    SelectRows = 1


class QHeaderView:
    Interactive = 0
    Stretch = 1
    ResizeToContents = 3
    Fixed = 2


class QFrame(QWidget):
    HLine = 4
    NoFrame = 0
    Box = 1

    def setFrameShape(self, s):
        self._frame_shape = s


class QPushButton(QWidget):
    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._text = str(text)
        self.clicked = _Signal()
        self.toggled = _Signal()
        self._checkable = False
        self._checked = False
        self._enabled = True

    def setText(self, t):
        self._text = str(t)

    def text(self):
        return self._text

    def click(self):
        self.clicked.emit()

    def setEnabled(self, b):
        self._enabled = bool(b)

    def isEnabled(self):
        return self._enabled

    def setCheckable(self, b):
        self._checkable = bool(b)

    def isCheckable(self):
        return self._checkable

    def setChecked(self, b):
        b = bool(b)
        if b != self._checked:
            self._checked = b
            self.toggled.emit(b)

    def isChecked(self):
        return self._checked

    def setFlat(self, b):
        self._flat = bool(b)

    def isFlat(self):
        return getattr(self, "_flat", False)


class QTabWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._tabs = []
        self.currentChanged = _Signal()

    def addTab(self, widget, label):
        self._tabs.append((widget, label))
        return len(self._tabs) - 1

    def count(self):
        return len(self._tabs)

    def tabText(self, i):
        return self._tabs[i][1]


class QScrollArea(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._widget = None

    def setWidgetResizable(self, b):
        pass

    def setWidget(self, w):
        self._widget = w

    def widget(self):
        return self._widget


# Placeholders for names imported but never instantiated on tested paths.
class QLineEdit(QWidget):
    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._text = str(text)
        self.textChanged = _Signal()

    def setPlaceholderText(self, t):
        self._placeholder = str(t)

    def setText(self, t):
        self._text = str(t)
        self.textChanged.emit(self._text)

    def text(self):
        return self._text


class QListWidgetItem(QTableWidgetItem):
    def __init__(self, text="", parent=None):
        super().__init__(text)
        self._check = 0
        self._list = None
        if parent is not None:
            parent.addItem(self)

    def checkState(self):
        return self._check

    def setCheckState(self, state):
        if state != self._check:
            self._check = state
            if self._list is not None:
                self._list.itemChanged.emit(self)


class QListWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._items = []
        self._row = -1
        self.itemChanged = _Signal()
        self.itemClicked = _Signal()
        self.itemDoubleClicked = _Signal()
        self.currentRowChanged = _Signal()

    def addItem(self, item):
        if not isinstance(item, QListWidgetItem):
            item = QListWidgetItem(item)
        item._list = self
        self._items.append(item)

    def addItems(self, texts):
        for text in texts:
            self.addItem(text)

    def count(self):
        return len(self._items)

    def item(self, row):
        return self._items[row] if 0 <= row < len(self._items) else None

    def takeItem(self, row):
        return self._items.pop(row) if 0 <= row < len(self._items) else None

    def clear(self):
        self._items, self._row = [], -1

    def currentRow(self):
        return self._row

    def currentItem(self):
        return self.item(self._row)

    def setCurrentRow(self, row):
        if row != self._row:
            self._row = row
            self.currentRowChanged.emit(row)


class QSplitter(QWidget):
    def __init__(self, *a):
        super().__init__()
        self._widgets = []

    def addWidget(self, w):
        self._widgets.append(w)

    def setStretchFactor(self, i, f):
        pass


class QGroupBox(QWidget):
    pass


class QTextEdit(QWidget):
    pass


class QPlainTextEdit(QTextEdit):
    pass


class QLayout(_BoxLayout):
    pass


class QStackedWidget(QWidget):
    pass


class QMessageBox:
    Ok = 0x00000400
    Yes = 0x00004000
    No = 0x00010000
    Cancel = 0x00400000

    @staticmethod
    def information(*a):
        return QMessageBox.Ok

    @staticmethod
    def warning(*a):
        return QMessageBox.Ok

    @staticmethod
    def critical(*a):
        return QMessageBox.Ok

    @staticmethod
    def question(*a):
        """Nobody is there to agree; a test that wants Yes patches this."""
        return QMessageBox.No


class QDialog(QWidget):
    Accepted = 1
    Rejected = 0

    def __init__(self, parent=None):
        super().__init__(parent)
        self._result = self.Rejected
        self.finished = _Signal()

    def setWindowTitle(self, t):
        self._title = str(t)

    def setMinimumWidth(self, w):
        pass

    def setMinimumHeight(self, h):
        pass

    def accept(self):
        self._result = self.Accepted
        self.finished.emit(self._result)

    def reject(self):
        self._result = self.Rejected
        self.finished.emit(self._result)

    def exec(self):
        return self._result

    def result(self):
        return self._result


class QSpinBox(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._value = 0
        self.valueChanged = _Signal()

    def setValue(self, v):
        self._value = int(v)

    def value(self):
        return self._value

    def setRange(self, lo, hi):
        pass


class QDoubleSpinBox(QSpinBox):
    def setValue(self, v):
        self._value = float(v)


class QSlider(QWidget):
    def __init__(self, *a):
        super().__init__()
        self._value = 0
        self.valueChanged = _Signal()

    def setValue(self, v):
        self._value = int(v)
        self.valueChanged.emit(self._value)

    def value(self):
        return self._value

    def setRange(self, lo, hi):
        pass


class QCheckBox(QWidget):
    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._text = str(text)
        self._checked = False
        self.stateChanged = _Signal()
        self.toggled = _Signal()
        self.clicked = _Signal()

    def setChecked(self, b):
        if bool(b) == self._checked:
            return
        self._checked = bool(b)
        self.stateChanged.emit(2 if b else 0)
        self.toggled.emit(bool(b))

    def isChecked(self):
        return self._checked


class QRadioButton(QCheckBox):
    """Beta11 integration: screens/base.py + development.py import
    QRadioButton; the stub lacked it, breaking test_native_team_h
    at import (same class as lane H's QDialogButtonBox note)."""


class QButtonGroup:
    def __init__(self, parent=None):
        self._parent = parent
        self._buttons = []
        self._exclusive = True
        self._ids = {}
        self.buttonClicked = _Signal()
        self.idClicked = _Signal()
        self.idToggled = _Signal()

    def setExclusive(self, b):
        self._exclusive = bool(b)

    def addButton(self, b, id=-1):
        self._buttons.append(b)
        if id == -1:    # Qt numbers these from -2 down
            id = min([-1, *self._ids.values()]) - 1
        self._ids[b] = id

    def id(self, b):
        return self._ids.get(b, -1)

    def button(self, id):
        return next((b for b, i in self._ids.items() if i == id), None)

    def checkedButton(self):
        return next((b for b in self._buttons if b.isChecked()), None)

    def checkedId(self):
        return self.id(self.checkedButton())

    def buttons(self):
        return list(self._buttons)


class QGridLayout(_BoxLayout):
    def addWidget(self, w, *args):
        super().addWidget(w)


class QFormLayout(_BoxLayout):
    def addRow(self, *args):
        # QFormLayout.addRow(label, field) or addRow(widget)
        self._items.append(("row", args))

    def labelForField(self, field):
        return None


class QSizePolicy:
    Fixed = 0
    Minimum = 1
    Maximum = 4
    Preferred = 5
    Expanding = 7
    MinimumExpanding = 3
    Ignored = 13


class QStyledItemDelegate(QWidget):
    # base.py/roster.py pill delegates subclass this; headless stub
    # only needs construction + paint/sizeHint no-ops.
    def paint(self, *a, **k):
        return None

    def sizeHint(self, *a, **k):
        from PySide6.QtCore import QSize
        return QSize(0, 0)


class _MenuAction(QWidget):
    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._text = str(text)
        self.triggered = _Signal()

    def text(self):
        return self._text

    def trigger(self):
        if self.isEnabled():
            self.triggered.emit(False)


class QMenu(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._actions = []

    def addAction(self, *args):
        """addAction(action), or (text) or (text, callback)."""
        action = args[0]
        if isinstance(action, str):
            action = _MenuAction(action, self)
            if len(args) > 1 and callable(args[-1]):
                action.triggered.connect(lambda *_a: args[-1]())
        self._actions.append(action)
        return action

    def actions(self):
        return list(self._actions)

    def addMenu(self, title):
        menu = QMenu(self)
        menu._title = str(title)
        return menu

    def addSeparator(self):
        return None

    def exec(self, *a):
        return None


# --- Beta11 integration: import-chain stubs (see QtCore note).
class QAbstractButton(QPushButton):
    pass


class QToolButton(QPushButton):
    pass


class QDialogButtonBox(QWidget):
    Ok = 1
    Cancel = 2
    Yes = 4
    No = 8
    Close = 16

    def __init__(self, *a, **k):
        super().__init__()
        self.accepted = _Signal()
        self.rejected = _Signal()
        self.clicked = _Signal()

    def addButton(self, *a, **k):
        return QPushButton()


class QTextBrowser(QTextEdit):
    pass


class QProgressBar(QWidget):
    def setValue(self, v):
        self._value = v

    def value(self):
        return getattr(self, "_value", 0)

    def setRange(self, *a):
        pass

    def setFormat(self, *a):
        pass


class QTreeWidget(QWidget):
    pass


class QTreeWidgetItem:
    def __init__(self, *a, **k):
        pass


class QFileDialog:
    @staticmethod
    def getOpenFileName(*a, **k):
        return ("", "")

    @staticmethod
    def getSaveFileName(*a, **k):
        return ("", "")

    @staticmethod
    def getExistingDirectory(*a, **k):
        return ""


class QInputDialog:
    @staticmethod
    def getText(*a, **k):
        return ("", False)

    @staticmethod
    def getInt(*a, **k):
        return (0, False)
