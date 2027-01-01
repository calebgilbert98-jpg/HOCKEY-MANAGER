"""qtstub stands in for Qt where it is not installed. It must not disagree
with the real thing about the parts it has."""
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PROBE = r'''
import json, sys
from PySide6.QtCore import QEvent, QSettings, Qt
from PySide6.QtWidgets import *
out = {}
def num(v):
    return int(getattr(v, "value", v))
names = json.loads(sys.argv[1])
def enum(owner, name):
    if hasattr(owner, name):
        return num(getattr(owner, name))
out["qt"] = {n: enum(Qt, n) for n in names["qt"]}
kinds = getattr(QEvent, "Type", QEvent)
out["event"] = {n: enum(kinds, n) for n in names["event"]}
out["box"] = {n: enum(QMessageBox, n) for n in ("Ok", "Yes", "No", "Cancel")}
app = QApplication.instance() or QApplication([]) if names["real"] else None
for kind in (QCheckBox, QRadioButton):
    b, seen = kind("x"), []
    b.toggled.connect(seen.append)
    b.setChecked(True); b.setChecked(True)
    if kind is QCheckBox:
        b.setChecked(False)
    out[kind.__name__] = seen
g, a, b = QButtonGroup(), QRadioButton("a"), QRadioButton("b")
g.addButton(a, 3); g.addButton(b, 7)
b.setChecked(True)
out["group"] = [g.checkedId(), g.id(a), g.button(3) is a]
t = QTableWidget()
t.setRowCount(3); t.setColumnCount(1)
it = QTableWidgetItem("x"); it.setData(256, 42); t.setItem(2, 0, it)
out["cell"] = [it.data(256), it.data(0), it.data(257)]
t.setRowCount(2); t.setRowCount(3)
out["pruned"] = t.item(2, 0) is None
l, seen = QListWidget(), []
l.itemChanged.connect(lambda i: seen.append(i.text()))
l.addItem("one"); l.addItem(QListWidgetItem("two"))
l.item(1).setCheckState(Qt.Checked)
out["list"] = [l.count(), l.item(0).text(), seen]
m, seen = QMenu(), []
act = m.addAction("go", lambda: seen.append(1)); act.trigger()
out["menu"] = [act.text(), len(m.actions()), seen]
print(json.dumps(out))
'''


def _probe(names, path=None):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen",
               PYTHONPATH=path or "", PYTHONHASHSEED="random")
    done = subprocess.run([sys.executable, "-c", PROBE, json.dumps(names)],
                          env=env, capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0, done.stderr[-800:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def _numbers(cls):
    return [k for k, v in vars(cls).items()
            if isinstance(v, int) and not k.startswith("_")]


def test_the_stub_answers_like_qt():
    pytest.importorskip("PySide6")
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "_stub_core", os.path.join(ROOT, "qtstub", "PySide6", "QtCore.py"))
    core = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(core)
    names = {"qt": _numbers(core.Qt), "event": _numbers(core.QEvent),
             "real": True}
    real = _probe(names)
    stub = _probe(dict(names, real=False), os.path.join(ROOT, "qtstub"))
    assert stub == real


def test_queued_work_waits_until_asked():
    code = ("from PySide6.QtCore import QTimer, QThread, QSettings\n"
            "from PySide6.QtWidgets import QWidget, QLabel\n"
            "seen = []\n"
            "QTimer.singleShot(50, lambda: seen.append('late'))\n"
            "QTimer.singleShot(0, lambda: seen.append('soon'))\n"
            "assert seen == [] and QTimer.run_pending() == 2\n"
            "assert seen == ['soon', 'late'] and QTimer.run_pending() == 0\n"
            "class T(QThread):\n"
            "    def run(self): seen.append('ran')\n"
            "t = T(); t.finished.connect(lambda: seen.append('done'))\n"
            "t.start(); assert seen[2:] == ['ran', 'done']\n"
            "QSettings('a', 'b').setValue('k', 1)\n"
            "assert QSettings('a', 'b').value('k') == 1\n"
            "assert QSettings('a', 'c').value('k') is None\n"
            "box = QWidget(); kid = QLabel('x', box); box.deleteLater()\n"
            "assert kid._deleted\n")
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                          env=dict(os.environ, PYTHONPATH=os.path.join(
                              ROOT, "qtstub")), capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-800:]
