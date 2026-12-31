"""Desktop window; the child payload and result are identical to the CLI."""

import json
from pathlib import Path
from PySide6.QtCore import QProcess, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from .catalog import TOOLS
from .cli import runner_argv


class Inputs(QListWidget):
    filesDropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setAccessibleName("Files in processing order")

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and all(
            u.isLocalFile() for u in event.mimeData().urls()
        ):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls() and all(
            u.isLocalFile() for u in event.mimeData().urls()
        ):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            urls = event.mimeData().urls()
            if all(u.isLocalFile() for u in urls):
                self.filesDropped.emit([u.toLocalFile() for u in urls])
                event.acceptProposedAction()
        else:
            super().dropEvent(event)


class Window(QMainWindow):
    finished = Signal(dict)

    def __init__(self, paths=()):
        super().__init__()
        self.setWindowTitle("Pentad Tools")
        self.resize(620, 450)
        self.setMinimumSize(335, 320)
        self.job = None
        self.closing = False
        self.results = []
        self.page = QWidget()
        self.setCentralWidget(self.page)
        layout = QVBoxLayout(self.page)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
        qr_button = QPushButton("Create &QR code…")
        qr_button.clicked.connect(self.create_qr)
        layout.addWidget(qr_button, 0, Qt.AlignmentFlag.AlignRight)
        head = QHBoxLayout()
        layout.addLayout(head)
        self.tool = QComboBox()
        self.tool.setAccessibleName("Tool")
        for spec in TOOLS.values():
            self.tool.addItem(spec.label, spec.id)
        self.tool.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        head.addWidget(self.tool, 1)
        self.option = QComboBox()
        head.addWidget(self.option)
        files = QHBoxLayout()
        layout.addLayout(files)
        self.count = QLabel("Inputs")
        files.addWidget(self.count, 1)
        self.add = QPushButton("Add files…")
        self.remove = QPushButton("Remove")
        files.addWidget(self.remove)
        files.addWidget(self.add)
        self.inputs = Inputs()
        layout.addWidget(self.inputs, 1)
        self.state = QLabel()
        self.state.setWordWrap(True)
        self.state.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.state)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.result = QPlainTextEdit()
        self.result.setReadOnly(True)
        self.result.setMaximumHeight(74)
        self.result.setAccessibleName("Result")
        self.result.hide()
        layout.addWidget(self.result)
        foot = QHBoxLayout()
        layout.addLayout(foot)
        self.openDir = QPushButton("Open output folder")
        self.openDir.hide()
        foot.addWidget(self.openDir)
        foot.addStretch()
        self.cancel = QPushButton("Cancel")
        self.cancel.hide()
        foot.addWidget(self.cancel)
        self.run = QPushButton("Run")
        self.run.setDefault(True)
        foot.addWidget(self.run)
        self.add.clicked.connect(self.pick)
        self.remove.clicked.connect(self.remove_files)
        self.inputs.filesDropped.connect(self.add_files)
        self.inputs.itemSelectionChanged.connect(self.update_buttons)
        self.run.clicked.connect(self.start)
        self.cancel.clicked.connect(self.stop)
        self.openDir.clicked.connect(self.open_folder)
        self.tool.currentIndexChanged.connect(self.choose)
        QShortcut(QKeySequence.StandardKey.Open, self, activated=self.pick)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.start)
        QShortcut(QKeySequence("Delete"), self.inputs, activated=self.remove_files)
        self.option.currentIndexChanged.connect(self.refresh)
        QShortcut(
            QKeySequence("Alt+Up"), self.inputs, activated=lambda: self.move_current(-1)
        )
        QShortcut(
            QKeySequence("Alt+Down"),
            self.inputs,
            activated=lambda: self.move_current(1),
        )
        self.inputs.model().rowsMoved.connect(self.refresh)
        self.choose()
        self.add_files(paths)

    def create_qr(self):
        from .qr_dialog import QrDialog

        dialog = QrDialog(self)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def spec(self):
        return TOOLS[self.tool.currentData()]

    def choose(self):
        spec = self.spec()
        self.option.clear()
        self.option.addItems(spec.choices)
        self.option.setVisible(bool(spec.option))
        self.option.setAccessibleName(spec.option or "Options")
        self.option.setToolTip(spec.option.capitalize())
        self.refresh()

    def refresh(self, *_):
        spec = self.spec()
        count = self.inputs.count()
        missing = spec.missing()
        self.count.setText(f"Files · {count}" if count else "Files")
        if missing:
            hint = "Requires " + ", ".join(missing) + " for this tool."
        elif not count:
            hint = "Add local files or drop them here."
        elif count < spec.minimum:
            hint = f"Add at least {spec.minimum} files. Drag to set their order."
        elif count > spec.maximum:
            hint = f"This tool accepts at most {spec.maximum} files."
        else:
            hint = (
                "Reads files without modifying them."
                if spec.id in {"checksum", "image.ocr"}
                else "Writes a new file next to the first input."
            )
        self.state.setText(hint)
        self.results = []
        self.result.hide()
        self.openDir.hide()
        self.update_buttons()

    def update_buttons(self):
        spec = self.spec()
        self.run.setEnabled(
            self.job is None
            and not spec.missing()
            and spec.minimum <= self.inputs.count() <= spec.maximum
        )
        self.remove.setEnabled(self.job is None and bool(self.inputs.selectedItems()))

    def pick(self):
        if self.job:
            return
        spec = self.spec()
        pattern = " ".join("*." + e for e in spec.extensions)
        filt = (
            ("Matching files (" + pattern + ");;All files (*)")
            if pattern
            else "All files (*)"
        )
        files, _ = QFileDialog.getOpenFileNames(self, "Add files", "", filt)
        self.add_files(files)

    def add_files(self, paths):
        if self.job or not paths:
            return
        known = {
            self.inputs.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.inputs.count())
        }
        for source in paths:
            p = Path(source).expanduser().absolute()
            if str(p) not in known and p.is_file():
                item = QListWidgetItem(p.name)
                item.setToolTip(str(p))
                item.setData(Qt.ItemDataRole.UserRole, str(p))
                self.inputs.addItem(item)
                known.add(str(p))
        self._disambiguate()
        self.refresh()

    def _disambiguate(self):
        items = [self.inputs.item(i) for i in range(self.inputs.count())]
        paths = [Path(item.data(Qt.ItemDataRole.UserRole)) for item in items]
        names = [p.name for p in paths]
        for item, p in zip(items, paths):
            item.setText(
                p.name if names.count(p.name) == 1 else f"{p.name} · {p.parent}"
            )

    def move_current(self, delta):
        if self.job:
            return
        i = self.inputs.currentRow()
        target = i + delta
        if i < 0 or not 0 <= target < self.inputs.count():
            return
        item = self.inputs.takeItem(i)
        self.inputs.insertItem(target, item)
        self.inputs.setCurrentRow(target)
        self.refresh()

    def remove_files(self):
        if self.job:
            return
        for item in self.inputs.selectedItems():
            self.inputs.takeItem(self.inputs.row(item))
        self._disambiguate()
        self.refresh()

    def set_busy(self, busy):
        for widget in (self.tool, self.option, self.add, self.inputs):
            widget.setEnabled(not busy)
        self.cancel.setVisible(busy)
        self.cancel.setEnabled(busy)
        self.progress.setVisible(busy)
        self.update_buttons()

    def start(self):
        if self.job or not self.run.isEnabled():
            return
        spec = self.spec()
        uris = [
            Path(self.inputs.item(i).data(Qt.ItemDataRole.UserRole)).as_uri()
            for i in range(self.inputs.count())
        ]
        data = json.dumps(
            {
                "operation": spec.id,
                "inputs": uris,
                "options": (
                    {spec.option: self.option.currentText()} if spec.option else {}
                ),
            },
            ensure_ascii=True,
        ).encode()
        self.result.hide()
        self.results = []
        self.openDir.hide()
        self.state.setText("Working…")
        proc = QProcess(self)
        self.job = proc

        def ready():
            proc.write(data)
            proc.closeWriteChannel()

        proc.started.connect(ready)
        proc.finished.connect(lambda code, status: self.complete(proc))
        proc.errorOccurred.connect(
            lambda error: self.complete(proc, "Could not start the file tool.")
            if error == QProcess.ProcessError.FailedToStart
            else None
        )
        self.set_busy(True)
        cmd = runner_argv()
        proc.start(cmd[0], cmd[1:])

    def stop(self):
        if self.job:
            self.state.setText("Canceling…")
            self.cancel.setEnabled(False)
            self.job.terminate()

    def complete(self, proc, error=""):
        if self.job is not proc:
            return
        try:
            answer = json.loads(bytes(proc.readAllStandardOutput()))
        except (ValueError, UnicodeError):
            answer = {
                "ok": False,
                "reason": error or "The file tool stopped before returning a result.",
            }
        self.job = None
        proc.deleteLater()
        self.set_busy(False)
        if answer.get("ok"):
            self.results = answer.get("outputs") or []
            self.state.setText(
                answer.get("summary")
                or (f"Saved {len(self.results)} file(s)." if self.results else "Done.")
            )
            display = answer.get("text") or "\n".join(
                QUrl(item["uri"]).toLocalFile() for item in self.results
            )
            self.result.setPlainText(display)
            self.result.setVisible(bool(display))
            self.openDir.setVisible(bool(self.results))
        else:
            self.state.setText(answer.get("reason") or "File operation failed")
        self.finished.emit(answer)
        if self.closing:
            self.close()

    def open_folder(self):
        if self.results:
            path = Path(QUrl(self.results[0]["uri"]).toLocalFile())
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    def closeEvent(self, event):
        if self.job:
            event.ignore()
            self.closing = True
            self.stop()
        else:
            super().closeEvent(event)


def launch(files):
    app = QApplication.instance() or QApplication(["pentad-tools"])
    app.setApplicationName("Pentad Tools")
    app.setDesktopFileName("com.github.maxxxbond.PentadTools")
    w = Window(files)
    w.show()
    return app.exec()
