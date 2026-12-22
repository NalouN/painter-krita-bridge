"""Fenêtre « Nettoyer » : libère la place prise par les sessions, sans toucher à celles qui servent."""
import os
import time

from PySide6.QtCore import QFile, Qt
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
                               QVBoxLayout)

import substance_painter as sp

from . import storage, uv_paintover
from .texts import tr

DEFAULT_DAYS = 30
RECENT_S = 600  # session peut-être en cours d'utilisation : Krita l'ouvre, ou Painter importe ses images


def _in_use(session_id):
    """Ouverte dans Krita, en cours d'ouverture, ou utilisée il y a quelques minutes."""
    folder = storage.session_dir(session_id)
    return (uv_paintover.is_open(session_id, folder) is not None or
            time.time() - storage.last_used(folder) < RECENT_S)


def size_text(size):
    """« 3.0 Go », ou « 19 Mo » sous 1 Go : arrondi en Go, un petit document afficherait 0."""
    megabytes = round(size / 1e6)
    return tr("{} MB").format(megabytes) if megabytes < 1000 else tr("{} GB").format(round(size / 1e9, 1))


class CleanupDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Krita Bridge")
        linked = uv_paintover.linked_sessions()
        self._work = {}  # session -> taille de ses fichiers de travail
        self._unused = set()  # documents où rien n'a été peint
        self._documents = {}  # session sans calque dans le projet ouvert -> (dernière utilisation, taille)
        for session_id in storage.list_sessions():
            if _in_use(session_id):
                continue
            folder = storage.session_dir(session_id)
            if session_id not in linked and storage.is_unused(folder):
                self._unused.add(session_id)
                continue
            self._work[session_id] = sum(map(os.path.getsize, storage.work_files(folder)))
            if session_id not in linked:
                self._documents[session_id] = storage.last_used(folder), storage.folder_size(folder)

        self.work_check = QCheckBox(tr("Working files ({})").format(size_text(
            sum(self._work.values()) + sum(storage.folder_size(storage.session_dir(name)) for name in self._unused))))
        self.work_check.setChecked(True)
        work_help = self._help(tr("Previews and images already sent to Painter, Krita's backup copies (.ora~), and "
                                  "documents you opened without painting. "
                                  "Your other Krita documents stay intact, and so do files less than 10 minutes old."))
        self.old_check = QCheckBox()
        self.age = QComboBox()
        for text, days in ((tr("over 7 days old"), 7), (tr("over 30 days old"), 30), (tr("over 90 days old"), 90),
                           (tr("of any age"), 0)):
            self.age.addItem(text, days)
        self.age.setCurrentIndex(self.age.findData(DEFAULT_DAYS))
        old_row = QHBoxLayout()
        old_row.addWidget(self.old_check, 1)
        old_row.addWidget(self.age)
        old_help = self._help(tr("Moved to the Recycle Bin, so you can restore them. Documents open in Krita, or used by "
                                 "a layer of the open Painter project, are always kept. Those of your other projects "
                                 "are not: they could no longer be reopened."))
        buttons = QDialogButtonBox()
        self.clean = buttons.addButton(tr("Clean up"), QDialogButtonBox.ButtonRole.AcceptRole)
        cancel = buttons.addButton(tr("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        self.clean.setAutoDefault(False)
        cancel.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.work_check)
        layout.addWidget(work_help)
        layout.addSpacing(8)
        layout.addLayout(old_row)
        layout.addWidget(old_help)
        layout.addSpacing(8)
        layout.addWidget(buttons)
        self.age.currentIndexChanged.connect(self._refresh)
        self.work_check.toggled.connect(self._refresh)
        self.old_check.toggled.connect(self._refresh)
        self._refresh()

    @staticmethod
    def _help(text):
        label = QLabel(text)
        label.setWordWrap(True)
        label.setMinimumWidth(400)
        label.setStyleSheet("color: #a5a5a5; margin-left: 22px;")
        return label

    def _old_documents(self):
        limit = time.time() - self.age.currentData() * 86400
        return [session_id for session_id, (used, _) in self._documents.items() if used <= limit]

    def _refresh(self):
        old = self._old_documents()
        self.old_check.setText(tr("{} Krita document(s) ({})").format(
            len(old), size_text(sum(self._documents[session_id][1] for session_id in old))))
        self.clean.setEnabled(self.work_check.isChecked() or (self.old_check.isChecked() and bool(old)))

    def run(self):
        """Nettoie selon les choix. Renvoie (octets supprimés, documents mis à la Corbeille, échecs)."""
        freed = recycled = failed = 0
        linked = uv_paintover.linked_sessions()  # a pu changer pendant la question
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            unused = self._unused if self.work_check.isChecked() else set()
            for session_id in sorted(unused) + (self._old_documents() if self.old_check.isChecked() else []):
                if session_id in linked or _in_use(session_id):
                    continue
                if session_id in unused and not storage.is_unused(storage.session_dir(session_id)):
                    continue  # utilisé pendant la question
                if _recycle(storage.session_dir(session_id)):
                    recycled += 1
                else:
                    failed += 1
            for session_id in (self._work if self.work_check.isChecked() else []):
                folder = storage.session_dir(session_id)
                if not os.path.isdir(folder) or _in_use(session_id):
                    continue
                for path in storage.work_files(folder):
                    try:
                        size = os.path.getsize(path)
                        os.remove(path)
                        freed += size
                    except OSError:
                        failed += 1
        finally:
            QApplication.restoreOverrideCursor()
        sp.logging.info("[Krita Bridge] Cleanup: {} MB of working files deleted, {} document(s) moved to the Recycle "
                        "Bin, {} failure(s).".format(round(freed / 1e6), recycled, failed))
        return freed, recycled, failed


def _recycle(folder):
    result = QFile.moveToTrash(folder)
    return bool(result[0] if isinstance(result, tuple) else result)
