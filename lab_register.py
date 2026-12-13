#!/usr/bin/env python3
"""Lab Register - clinic reception desk.

Setup:   pip install PySide6 cryptography
Run:     python lab_register.py
Package: pyinstaller --onefile --windowed --name "Lab Register" lab_register.py

Records live in the folder "Lab Register" in your home directory.
Backups are *.lrbak files, encrypted with the login password.
"""
import base64, hashlib, hmac, re, secrets, shutil, sqlite3, sys
import datetime as dt
from html import escape as esc
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from PySide6.QtCore import Qt
from PySide6.QtCharts import QChart, QChartView, QLineSeries, QPieSeries
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit,
    QPushButton, QScrollArea, QStackedWidget, QTableWidget, QTextBrowser, QVBoxLayout, QWidget)

APP = "Lab Register"
THEMES = {
    "light": dict(bg="#EAF3FF", card="#FFFFFF", ink="#0B2545", muted="#5B6F8F", line="#CFE0F7", accent="#1565C0"),
    "dark": dict(bg="#0B1A33", card="#12284A", ink="#E8F1FF", muted="#9DB7DA", line="#1E3A63", accent="#4DA3FF"),
}
PILL = {"Good": "#1E9E5A", "Watch": "#E0A100", "Concern": "#D6453D", "No data": "#8A93B8"}


def make_style(t):
    return f"""
QWidget {{ font-family: "Segoe UI", Arial; font-size: 14px; color: {t['ink']}; background: {t['bg']}; }}
QWidget#sidebar {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0D47A1, stop:1 #1E88E5); }}
QWidget#sidebar QLabel {{ color: #FFFFFF; background: transparent; }}
QWidget#sidebar QPushButton {{ background: rgba(255, 255, 255, 0.16); color: #FFFFFF; text-align: left; padding: 10px 14px; }}
QWidget#sidebar QPushButton:hover {{ background: rgba(255, 255, 255, 0.30); }}
QPushButton {{ background: {t['accent']}; color: #FFFFFF; border: none; border-radius: 10px; padding: 9px 16px; font-weight: bold; }}
QLineEdit, QComboBox, QPlainTextEdit, QTextBrowser, QListWidget, QTableWidget {{ background: {t['card']}; border: 1px solid {t['line']}; border-radius: 10px; padding: 8px; }}
QTextBrowser#feed {{ background: {t['bg']}; border: none; padding: 0px; }}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {{ border: 2px solid {t['accent']}; }}
QListWidget::item {{ padding: 8px; border-radius: 8px; }}
QListWidget::item:selected {{ background: {t['accent']}; color: #FFFFFF; }}
"""

DATA = Path.home() / "Lab Register"
DB = DATA / "lab_register.db"
BACKUPS = DATA / "backups"
DEPTS = ["General Medicine", "Pediatrics", "Obstetrics & Gynaecology", "Orthopaedics", "Cardiology",
         "ENT", "Dermatology", "Ophthalmology", "Dentistry", "Psychiatry", "Gastroenterology",
         "Neurology", "Pulmonology", "Urology", "Endocrinology"]
BLOOD = ["", "A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"]
# (column name, label, choices; None means free text)
REG = [("name", "Full name *", None), ("dob", "Date of birth * (YYYY-MM-DD)", None),
       ("gender", "Gender *", ["", "Female", "Male", "Other"]),
       ("phone", "Mobile number * (10 digits)", None), ("address", "Address *", None),
       ("pin", "PIN code * (6 digits)", None), ("blood", "Blood group", BLOOD),
       ("allergies", "Known allergies", None), ("conditions", "Existing conditions", None),
       ("occ", "Occupation", None), ("ecn", "Emergency contact name", None),
       ("ecp", "Emergency contact number", None)]
SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS patients (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
    dob TEXT NOT NULL, gender TEXT, phone TEXT, address TEXT, pin TEXT, blood TEXT, allergies TEXT,
    conditions TEXT, occ TEXT, ecn TEXT, ecp TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS doctors (id INTEGER PRIMARY KEY AUTOINCREMENT, dept TEXT NOT NULL,
    name TEXT NOT NULL, UNIQUE (dept, name));
CREATE TABLE IF NOT EXISTS visits (id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL REFERENCES patients(id), date TEXT, dept TEXT, doctor TEXT,
    ht REAL, wt REAL, bmi REAL, sys INTEGER, dia INTEGER, pulse INTEGER,
    complaint TEXT, diagnosis TEXT);
CREATE TABLE IF NOT EXISTS prescriptions (id INTEGER PRIMARY KEY AUTOINCREMENT,
    visit_id INTEGER NOT NULL REFERENCES visits(id), medicine TEXT, dose TEXT,
    frequency TEXT, days TEXT);
CREATE INDEX IF NOT EXISTS idx_patients_phone ON patients(phone);
"""


# ---------- helpers ----------
def pcode(pid): return f"P{pid:05d}"
def digits(s): return re.sub(r"\D", "", s or "")
def last10(s): return digits(s)[-10:]
def fmt(x): return "–" if x is None else f"{x:g}"


def resource(name):
    # Files packed inside the .exe are unpacked to a temporary folder (sys._MEIPASS)
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / name


def valid_date(s):
    try:
        return dt.date.fromisoformat(s) <= dt.date.today()
    except ValueError:
        return False


def age(dob):
    d, t = dt.date.fromisoformat(dob), dt.date.today()
    return t.year - d.year - ((t.month, t.day) < (d.month, d.day))


def label(html):
    w = QLabel(html)
    w.setTextFormat(Qt.TextFormat.RichText)
    w.setWordWrap(True)
    return w


def num(w, cast):
    t = w.text().strip()
    return cast(t) if t else None


def rx_line(medicine, dose, freq, days):
    parts = [esc(medicine)] + [esc(x) for x in (dose, freq) if x]
    if days:
        parts.append(f"{esc(days)} days")
    return "<li>" + ", ".join(parts) + "</li>"


# Screening guide only. Thresholds follow common adult guidelines (blood pressure: AHA; BMI: WHO).
# The doctor always makes the final decision.
def assess(sys_, dia, bmi, pulse):
    if sys_ is None and bmi is None and pulse is None:
        return "No data", []
    concern, watch = [], []
    if sys_ is not None:
        if sys_ >= 140 or (dia or 0) >= 90:
            concern.append("high blood pressure")
        elif sys_ >= 120 or (dia or 0) >= 80:
            watch.append("blood pressure slightly raised")
    if bmi is not None:
        if bmi >= 30 or bmi < 16:
            concern.append("weight far from the healthy range")
        elif bmi >= 25 or bmi < 18.5:
            watch.append("weight outside the healthy range")
    if pulse is not None:
        if pulse > 120 or pulse < 50:
            concern.append("pulse far from the usual range")
        elif pulse > 100 or pulse < 60:
            watch.append("pulse slightly outside the usual range")
    if concern:
        return "Concern", concern
    if watch:
        return "Watch", watch
    return "Good", []


# ---------- passwords and encrypted backups ----------
def kdf(pw, salt):
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 390_000, dklen=32)


def hash_pw(pw):
    salt = secrets.token_bytes(16)
    return salt.hex() + ":" + kdf(pw, salt).hex()


def check_pw(pw, stored):
    salt, digest = stored.split(":")
    return hmac.compare_digest(kdf(pw, bytes.fromhex(salt)).hex(), digest)


def seal(data, pw):
    salt = secrets.token_bytes(16)
    return salt + Fernet(base64.urlsafe_b64encode(kdf(pw, salt))).encrypt(data)


def unseal(blob, pw):
    salt, token = blob[:16], blob[16:]
    data = Fernet(base64.urlsafe_b64encode(kdf(pw, salt))).decrypt(token)
    if not data.startswith(b"SQLite format 3"):
        raise ValueError("not a database")
    return data


def prune(keep=30):
    for old in sorted(BACKUPS.glob("LabRegister_*.lrbak"))[:-keep]:
        old.unlink()


def connect():
    DATA.mkdir(parents=True, exist_ok=True)
    BACKUPS.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


# ---------- login ----------
class Login(QDialog):
    def __init__(self, conn):
        super().__init__()
        self.conn, self.pw = conn, None
        row = conn.execute("SELECT v FROM settings WHERE k = 'pw'").fetchone()
        self.stored = row[0] if row else None
        self.setWindowTitle(f"{APP} - Log in")
        self.setMinimumWidth(380)
        v = QVBoxLayout(self)
        v.addWidget(label("<b>Create a password</b> for this computer. Use at least 8 characters."
                          if not self.stored else "<b>Enter your password</b> to open the records."))
        self.p1 = QLineEdit()
        self.p1.setEchoMode(QLineEdit.EchoMode.Password)
        self.p1.setPlaceholderText("Password")
        self.p2 = QLineEdit()
        self.p2.setEchoMode(QLineEdit.EchoMode.Password)
        self.p2.setPlaceholderText("Type it again")
        self.p2.setVisible(not self.stored)
        self.msg = QLabel()
        button = QPushButton("Open" if self.stored else "Create password")
        button.clicked.connect(self.submit)
        self.p1.returnPressed.connect(self.submit)
        for w in (self.p1, self.p2, self.msg, button):
            v.addWidget(w)
        self.p1.setFocus()

    def submit(self):
        pw = self.p1.text()
        if not self.stored:
            if len(pw) < 8:
                return self.msg.setText("Use at least 8 characters.")
            if pw != self.p2.text():
                return self.msg.setText("The two passwords do not match.")
            self.conn.execute("INSERT INTO settings (k, v) VALUES ('pw', ?)", (hash_pw(pw),))
            self.conn.commit()
        elif not check_pw(pw, self.stored):
            self.p1.clear()
            return self.msg.setText("Wrong password. Try again.")
        self.pw = pw
        self.accept()


# ---------- main window ----------
class Main(QMainWindow):
    def __init__(self, conn, pw):
        super().__init__()
        self.conn, self.pw, self.cur_pid, self.restored = conn, pw, None, False
        self.dark = False
        self.setWindowTitle(APP)
        self.resize(1180, 760)
        root = QWidget()
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)

        side = QVBoxLayout()
        side.addWidget(label("<h2>🧪 Lab Register</h2>"))
        side.addWidget(QLabel("Find a patient"))
        self.q = QLineEdit()
        self.q.setPlaceholderText("Type a mobile number, name or patient ID")
        self.q.textChanged.connect(self.search)
        self.q.returnPressed.connect(self.open_first)
        self.results = QListWidget()
        self.results.itemClicked.connect(self.on_result)
        side.addWidget(self.q)
        side.addWidget(self.results, 1)
        for text, slot in [("🏠  Home feed", self.show_home),
                           ("➕  New patient", self.new_patient),
                           ("📊  Clinic overview", self.show_overview),
                           ("🩺  Doctors by department", self.show_doctors),
                           ("💾  Back up now", self.backup_now),
                           ("🔄  Restore from backup", self.restore),
                           ("🌙  Dark mode on / off", self.toggle_theme)]:
            button = QPushButton(text)
            button.clicked.connect(slot)
            side.addWidget(button)
        panel = QWidget()
        panel.setObjectName("sidebar")
        panel.setLayout(side)
        panel.setFixedWidth(300)
        outer.addWidget(panel)

        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.home = QTextBrowser()
        self.home.setObjectName("feed")
        self.home.setOpenLinks(False)
        self.home.anchorClicked.connect(self.on_feed_link)
        self.reg = self.build_register()
        self.pat = self.build_patient()
        self.docs = self.build_doctors()
        self.overview = self.build_overview()
        for page in (self.home, self.reg, self.pat, self.docs, self.overview):
            self.stack.addWidget(page)
        self.stack.setCurrentWidget(self.home)
        self.refresh_home()
        self.search()

    # ----- search and navigation -----
    def search(self, *_):
        t = self.q.text().strip()
        dg = digits(t)
        d = dg if len(dg) >= 3 else ""
        if not t:
            rows = self.conn.execute("SELECT id, name, phone FROM patients ORDER BY id DESC LIMIT 10").fetchall()
        elif t.upper().startswith("P") and t[1:].isdigit():
            rows = self.conn.execute("SELECT id, name, phone FROM patients WHERE id = ?", (int(t[1:]),)).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT id, name, phone FROM patients WHERE name LIKE ? OR (? <> '' AND phone LIKE ?) "
                "ORDER BY name LIMIT 50", (f"%{t}%", d, f"%{d}%")).fetchall()
        self.results.clear()
        for pid, name, phone in rows:
            item = QListWidgetItem(f"{name}\n{pcode(pid)}   {phone}")
            item.setData(Qt.ItemDataRole.UserRole, pid)
            self.results.addItem(item)

    def on_result(self, item):
        self.open_patient(item.data(Qt.ItemDataRole.UserRole))

    def open_first(self):
        if self.results.count():
            self.open_patient(self.results.item(0).data(Qt.ItemDataRole.UserRole))

    def new_patient(self):
        pre = self.q.text().strip()
        for w in self.r.values():
            if isinstance(w, QComboBox):
                w.setCurrentIndex(0)
            else:
                w.clear()
        if pre:
            self.r["phone" if re.fullmatch(r"[\d\s+()-]+", pre) else "name"].setText(pre)
        self.stack.setCurrentWidget(self.reg)

    # ----- registration -----
    def build_register(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.addWidget(label("<h2>New patient</h2><p>The same mobile number, or the same name and date "
                          "of birth, cannot be entered twice. If the patient is on file, their record opens instead.</p>"))
        grid = QGridLayout()
        self.r = {}
        for i, (key, text, choices) in enumerate(REG):
            row, col = divmod(i, 2)
            grid.addWidget(QLabel(text), row * 2, col)
            if choices:
                self.r[key] = QComboBox()
                self.r[key].addItems(choices)
            else:
                self.r[key] = QLineEdit()
            grid.addWidget(self.r[key], row * 2 + 1, col)
        v.addLayout(grid)
        save = QPushButton("Save patient")
        save.clicked.connect(self.save_patient)
        v.addWidget(save, 0, Qt.AlignmentFlag.AlignLeft)
        v.addStretch()
        return page

    def save_patient(self):
        p = {k: (w.currentText() if isinstance(w, QComboBox) else w.text().strip()) for k, w in self.r.items()}
        p["name"] = " ".join(p["name"].split())
        p["phone"] = last10(p["phone"])
        problems = [(not p["name"], "Enter the full name."),
                    (not valid_date(p["dob"]), "Enter a valid date of birth (YYYY-MM-DD)."),
                    (not p["gender"], "Select the gender."),
                    (len(p["phone"]) != 10, "Enter a 10-digit mobile number."),
                    (not p["address"], "Enter the address."),
                    (not re.fullmatch(r"\d{6}", p["pin"]), "PIN code must be 6 digits.")]
        problem = next((msg for failed, msg in problems if failed), None)
        if problem:
            return QMessageBox.warning(self, APP, problem)
        dup = self.conn.execute(
            "SELECT id, name FROM patients WHERE phone = ? OR (lower(name) = lower(?) AND dob = ?)",
            (p["phone"], p["name"], p["dob"])).fetchone()
        if dup:
            QMessageBox.information(self, APP, f"{dup[1]} is already registered as {pcode(dup[0])}. Opening that record.")
            return self.open_patient(dup[0])
        cols = list(p)
        cur = self.conn.execute(
            f"INSERT INTO patients ({','.join(cols)}, created) VALUES ({','.join('?' * (len(cols) + 1))})",
            [p[c] for c in cols] + [dt.date.today().isoformat()])
        self.conn.commit()
        self.open_patient(cur.lastrowid)
        self.statusBar().showMessage(f"{p['name']} is registered as {pcode(cur.lastrowid)}. "
                                     "You can record the first visit now.", 8000)

    # ----- patient file, visits and prescriptions -----
    def build_patient(self):
        inner = QWidget()
        v = QVBoxLayout(inner)
        self.p_head = label("")
        self.p_details = label("")
        v.addWidget(self.p_head)
        v.addWidget(self.p_details)
        self.p_status = label("")
        v.addWidget(self.p_status)
        v.addWidget(label("<h3>New visit</h3>"))
        grid = QGridLayout()
        self.v = {}
        fields = [("date", "Visit date"), ("dept", "Department *"), ("doc", "Doctor *"),
                  ("ht", "Height (cm)"), ("wt", "Weight (kg)"), ("bmi", "BMI (calculated)"),
                  ("sys", "BP systolic (mmHg)"), ("dia", "BP diastolic (mmHg)"), ("pulse", "Pulse (per minute)")]
        for i, (key, text) in enumerate(fields):
            row, col = divmod(i, 3)
            grid.addWidget(QLabel(text), row * 2, col)
            self.v[key] = QComboBox() if key in ("dept", "doc") else QLineEdit()
            grid.addWidget(self.v[key], row * 2 + 1, col)
        self.v["dept"].addItems([""] + DEPTS)
        self.v["bmi"].setReadOnly(True)
        self.v["dept"].currentTextChanged.connect(self.fill_docs)
        self.v["ht"].textChanged.connect(self.update_bmi)
        self.v["wt"].textChanged.connect(self.update_bmi)
        v.addLayout(grid)
        v.addWidget(QLabel("Complaint"))
        self.cc = QPlainTextEdit()
        self.cc.setMaximumHeight(70)
        v.addWidget(self.cc)
        v.addWidget(QLabel("Diagnosis"))
        self.dx = QPlainTextEdit()
        self.dx.setMaximumHeight(70)
        v.addWidget(self.dx)
        v.addWidget(label("<h3>Prescription</h3>"))
        self.rx = QTableWidget(0, 4)
        self.rx.setHorizontalHeaderLabels(["Medicine", "Dose", "Frequency", "Days"])
        self.rx.horizontalHeader().setStretchLastSection(True)
        self.rx.setMinimumHeight(130)
        v.addWidget(self.rx)
        buttons = QHBoxLayout()
        add = QPushButton("Add medicine")
        add.clicked.connect(self.add_rx)
        drop = QPushButton("Remove selected")
        drop.clicked.connect(self.remove_rx)
        buttons.addWidget(add)
        buttons.addWidget(drop)
        buttons.addStretch()
        v.addLayout(buttons)
        save = QPushButton("Save visit")
        save.clicked.connect(self.save_visit)
        v.addWidget(save, 0, Qt.AlignmentFlag.AlignLeft)
        self.trend = QChartView()
        self.trend.setMinimumHeight(260)
        v.addWidget(self.trend)
        v.addWidget(label("<h3>Patient history</h3>"))
        self.history = QTextBrowser()
        self.history.setMinimumHeight(240)
        v.addWidget(self.history)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(inner)
        return scroll

    def open_patient(self, pid):
        row = self.conn.execute(
            "SELECT name, dob, gender, phone, address, pin, blood, allergies, conditions, occ, ecn, ecp "
            "FROM patients WHERE id = ?", (pid,)).fetchone()
        if not row:
            return
        self.cur_pid = pid
        name, dob, gender, phone, address, pin, blood, allergies, conditions, occ, ecn, ecp = row
        details = [("Patient ID", pcode(pid)), ("Date of birth", f"{dob} ({age(dob)} years)"),
                   ("Gender", gender), ("Mobile", phone), ("Address", address), ("PIN code", pin),
                   ("Blood group", blood or "Unknown"), ("Allergies", allergies or "None recorded"),
                   ("Existing conditions", conditions or "None recorded"), ("Occupation", occ or "–"),
                   ("Emergency contact", f"{ecn}, {ecp}" if ecn else "–")]
        self.p_head.setText(f"<h2>{esc(name)}</h2>")
        self.p_details.setText("<table>" + "".join(
            f'<tr><td style="color:gray;padding-right:18px">{k}</td><td>{esc(str(v))}</td></tr>'
            for k, v in details) + "</table>")
        self.reset_visit()
        self.refresh_history()
        status, reasons = self.patient_status(pid)
        shown = "No readings yet" if status == "No data" else status
        colour = {"Good": "#1E7B4B", "Watch": "#B26A00", "Concern": "#A3271F"}.get(status, "#55686B")
        note = f" &ndash; {esc(', '.join(reasons))}" if reasons else ""
        self.p_status.setText(f'<p style="font-size:16px">Current condition: '
                              f'<b style="color:{colour}">{shown}</b>{note}</p>')
        self._trend_chart = self.trend_chart(pid)
        self.trend.setChart(self._trend_chart)
        self.stack.setCurrentWidget(self.pat)

    def reset_visit(self):
        self.v["date"].setText(dt.date.today().isoformat())
        for k in ("ht", "wt", "bmi", "sys", "dia", "pulse"):
            self.v[k].clear()
        self.v["dept"].setCurrentIndex(0)
        self.fill_docs()
        self.cc.clear()
        self.dx.clear()
        self.rx.setRowCount(0)
        self.add_rx()

    def fill_docs(self, *_):
        dept = self.v["dept"].currentText()
        self.v["doc"].clear()
        if dept:
            names = [n for (n,) in self.conn.execute("SELECT name FROM doctors WHERE dept = ? ORDER BY name", (dept,))]
            self.v["doc"].addItems([""] + names)

    def update_bmi(self, *_):
        try:
            h, w = float(self.v["ht"].text()), float(self.v["wt"].text())
            self.v["bmi"].setText(f"{w / (h / 100) ** 2:.1f}")
        except (ValueError, ZeroDivisionError):
            self.v["bmi"].setText("")

    def add_rx(self):
        self.rx.insertRow(self.rx.rowCount())

    def remove_rx(self):
        if self.rx.currentRow() >= 0:
            self.rx.removeRow(self.rx.currentRow())

    def cell(self, r, c):
        item = self.rx.item(r, c)
        return item.text().strip() if item else ""

    def save_visit(self):
        if self.cur_pid is None:
            return
        date_s = self.v["date"].text().strip()
        dept, doc = self.v["dept"].currentText(), self.v["doc"].currentText()
        try:
            ht, wt = num(self.v["ht"], float), num(self.v["wt"], float)
            sys_, dia, pulse = num(self.v["sys"], int), num(self.v["dia"], int), num(self.v["pulse"], int)
        except ValueError:
            return QMessageBox.warning(self, APP, "Height, weight, BP and pulse must be numbers.")
        problems = [(not valid_date(date_s), "Enter the visit date (YYYY-MM-DD)."),
                    (not dept, "Select a department."),
                    (not doc, "Select a doctor. If the list is empty, add doctors under Doctors by department."),
                    ((sys_ is None) != (dia is None), "Enter both BP numbers, or leave both empty."),
                    (sys_ is not None and dia is not None and not (60 <= sys_ <= 260 and 30 <= dia <= 160), "Check the BP numbers.")]
        problem = next((msg for failed, msg in problems if failed), None)
        if problem:
            return QMessageBox.warning(self, APP, problem)
        bmi = round(wt / (ht / 100) ** 2, 1) if ht and wt else None
        cur = self.conn.execute(
            "INSERT INTO visits (patient_id, date, dept, doctor, ht, wt, bmi, sys, dia, pulse, complaint, diagnosis) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (self.cur_pid, date_s, dept, doc, ht, wt, bmi, sys_, dia, pulse,
             self.cc.toPlainText().strip(), self.dx.toPlainText().strip()))
        for r in range(self.rx.rowCount()):
            medicine = self.cell(r, 0)
            if medicine:
                self.conn.execute(
                    "INSERT INTO prescriptions (visit_id, medicine, dose, frequency, days) VALUES (?,?,?,?,?)",
                    (cur.lastrowid, medicine, self.cell(r, 1), self.cell(r, 2), self.cell(r, 3)))
        self.conn.commit()
        self.open_patient(self.cur_pid)
        self.statusBar().showMessage("Visit saved.", 4000)

    def refresh_history(self):
        out = []
        visits = self.conn.execute(
            "SELECT id, date, dept, doctor, ht, wt, bmi, sys, dia, pulse, complaint, diagnosis "
            "FROM visits WHERE patient_id = ? ORDER BY date DESC, id DESC", (self.cur_pid,)).fetchall()
        for vid, date_s, dept, doc, ht, wt, bmi, sys_, dia, pulse, cc, dx in visits:
            meds = self.conn.execute(
                "SELECT medicine, dose, frequency, days FROM prescriptions WHERE visit_id = ? ORDER BY id",
                (vid,)).fetchall()
            bp = "–" if sys_ is None else f"{sys_}/{dia}" + (" (high)" if sys_ >= 140 or dia >= 90 else "")
            rx = "".join(rx_line(*m) for m in meds) or "<li>No medicines</li>"
            out.append(f"<h3>{esc(date_s)}: {esc(dept)}, {esc(doc)}</h3>"
                       f"<p>Height {fmt(ht)} cm, weight {fmt(wt)} kg, BMI {fmt(bmi)}, BP {bp}, pulse {fmt(pulse)}</p>"
                       f"<p><b>Complaint:</b> {esc(cc or '–')}<br><b>Diagnosis:</b> {esc(dx or '–')}</p>"
                       f"<ul>{rx}</ul><hr>")
        self.history.setHtml("".join(out) or "<p>No visits yet.</p>")

    # ----- doctors by department -----
    def build_doctors(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.addWidget(label("<h2>Doctors by department</h2><p>Doctors added here appear in the visit form "
                          "for their department. Removing a doctor does not change past visits.</p>"))
        row = QHBoxLayout()
        self.dd = QComboBox()
        self.dd.addItems(DEPTS)
        self.dn = QLineEdit()
        self.dn.setPlaceholderText("Doctor name")
        add = QPushButton("Add doctor")
        add.clicked.connect(self.add_doc)
        row.addWidget(self.dd)
        row.addWidget(self.dn, 1)
        row.addWidget(add)
        v.addLayout(row)
        self.dlist = QListWidget()
        v.addWidget(self.dlist)
        remove = QPushButton("Remove selected doctor")
        remove.clicked.connect(self.remove_doc)
        v.addWidget(remove, 0, Qt.AlignmentFlag.AlignLeft)
        return page

    def show_doctors(self):
        self.refresh_doctors()
        self.stack.setCurrentWidget(self.docs)

    def refresh_doctors(self):
        self.dlist.clear()
        for doc_id, dept, name in self.conn.execute("SELECT id, dept, name FROM doctors ORDER BY dept, name"):
            item = QListWidgetItem(f"{dept}: {name}")
            item.setData(Qt.ItemDataRole.UserRole, doc_id)
            self.dlist.addItem(item)

    def add_doc(self):
        name = self.dn.text().strip()
        if not name:
            return
        try:
            self.conn.execute("INSERT INTO doctors (dept, name) VALUES (?, ?)", (self.dd.currentText(), name))
            self.conn.commit()
        except sqlite3.IntegrityError:
            return QMessageBox.information(self, APP, "That doctor is already listed in this department.")
        self.dn.clear()
        self.refresh_doctors()

    def remove_doc(self):
        item = self.dlist.currentItem()
        if item:
            self.conn.execute("DELETE FROM doctors WHERE id = ?", (item.data(Qt.ItemDataRole.UserRole),))
            self.conn.commit()
            self.refresh_doctors()

    # ----- home feed, theme and navigation -----
    def current_theme(self):
        return THEMES["dark" if self.dark else "light"]

    def show_home(self):
        self.refresh_home()
        self.stack.setCurrentWidget(self.home)

    def refresh_home(self):
        t = self.current_theme()
        today = dt.date.today().isoformat()
        patient_ids = [pid for (pid,) in self.conn.execute("SELECT id FROM patients").fetchall()]
        flagged = sum(1 for pid in patient_ids if self.patient_status(pid)[0] in ("Concern", "Watch"))
        visits_today = self.conn.execute("SELECT COUNT(*) FROM visits WHERE date = ?", (today,)).fetchone()[0]
        hour = dt.datetime.now().hour
        hello = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"
        stats = [(len(patient_ids), "Patients"), (visits_today, "Visits today"), (flagged, "Need attention")]
        stat_cells = "".join(
            f'<td bgcolor="{t["card"]}" align="center" width="33%" style="padding:14px">'
            f'<span style="font-size:26px;font-weight:bold;color:{t["accent"]}">{n}</span><br>'
            f'<span style="color:{t["muted"]}">{text}</span></td>'
            for n, text in stats)
        rows = self.conn.execute(
            "SELECT p.id, p.name, v.date, v.dept, v.doctor, v.sys, v.dia, v.pulse, v.bmi "
            "FROM visits v JOIN patients p ON p.id = v.patient_id "
            "ORDER BY v.date DESC, v.id DESC LIMIT 12").fetchall()
        cards = []
        for pid, name, date_s, dept, doc, sys_, dia, pulse, bmi in rows:
            status, _ = assess(sys_, dia, bmi, pulse)
            initials = "".join(w[0] for w in name.split()[:2]).upper()
            bp = "–" if sys_ is None else f"{sys_}/{dia}"
            cards.append(
                f'<table width="100%" cellspacing="0" cellpadding="12"><tr>'
                f'<td width="56" bgcolor="{t["accent"]}" align="center">'
                f'<span style="color:#FFFFFF;font-size:16px;font-weight:bold">{esc(initials)}</span></td>'
                f'<td bgcolor="{t["card"]}"><a href="patient:{pid}" style="font-size:15px;font-weight:bold">'
                f'{esc(name)}</a><br>'
                f'<span style="color:{t["muted"]}">{esc(dept)}, {esc(doc)}, {esc(date_s)}</span><br>'
                f'<span style="color:{t["muted"]}">Blood pressure {bp}, pulse {fmt(pulse)}, BMI {fmt(bmi)}</span></td>'
                f'<td width="120" bgcolor="{t["card"]}" align="center">'
                f'<span style="background-color:{PILL[status]};color:#FFFFFF;font-weight:bold">'
                f'&nbsp; {status} &nbsp;</span></td>'
                f'</tr></table><br>')
        feed = "".join(cards) or (f'<p style="color:{t["muted"]}">No visits yet. '
                                  'Register a patient and record their first visit.</p>')
        self.home.setHtml(
            f'<h2>{hello}, reception</h2>'
            f'<p style="color:{t["muted"]}">Here is what is happening at the clinic today.</p>'
            f'<table width="100%" cellspacing="8"><tr>{stat_cells}</tr></table>'
            f'<h3>Recent visits</h3>{feed}')

    def toggle_theme(self):
        self.dark = not self.dark
        QApplication.instance().setStyleSheet(make_style(self.current_theme()))
        self.refresh_home()

    def on_feed_link(self, url):
        kind, _, value = url.toString().partition(":")
        if kind == "patient" and value.isdigit():
            self.open_patient(int(value))

    # ----- condition, graphs and clinic overview -----
    def patient_status(self, pid):
        row = self.conn.execute("SELECT sys, dia, bmi, pulse FROM visits WHERE patient_id = ? "
                                "ORDER BY date DESC, id DESC LIMIT 1", (pid,)).fetchone()
        return assess(*row) if row else ("No data", [])

    def trend_chart(self, pid):
        rows = self.conn.execute("SELECT sys, dia FROM visits WHERE patient_id = ? AND sys IS NOT NULL "
                                 "ORDER BY date, id", (pid,)).fetchall()
        chart = QChart()
        if not rows:
            chart.setTitle("No blood pressure readings yet")
            return chart
        systolic, diastolic, limit = QLineSeries(), QLineSeries(), QLineSeries()
        systolic.setName("Systolic (top number)")
        diastolic.setName("Diastolic (bottom number)")
        limit.setName("High blood pressure (140)")
        limit.setColor(QColor("#A3271F"))
        for i, (s, d) in enumerate(rows, start=1):
            systolic.append(i, s)
            diastolic.append(i, d)
        limit.append(1, 140)
        limit.append(max(len(rows), 2), 140)
        for series in (systolic, diastolic, limit):
            chart.addSeries(series)
        chart.createDefaultAxes()
        chart.setTitle("Blood pressure over visits")
        for axis in chart.axes(Qt.Orientation.Horizontal):
            axis.setTitleText("Visit number")
        for axis in chart.axes(Qt.Orientation.Vertical):
            axis.setTitleText("mmHg")
        return chart

    def build_overview(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.addWidget(label("<h2>Clinic health overview</h2><p>Each patient's latest visit is shown. This is a "
                          "screening guide for staff and doctors. It does not replace a doctor's assessment.</p>"))
        self.pie_view = QChartView()
        self.pie_view.setMinimumHeight(300)
        v.addWidget(self.pie_view)
        v.addWidget(label("<h3>Patients who need attention</h3><p>Click a name to open the record.</p>"))
        self.attention = QListWidget()
        self.attention.itemClicked.connect(self.on_result)
        v.addWidget(self.attention)
        return page

    def show_overview(self):
        self.refresh_overview()
        self.stack.setCurrentWidget(self.overview)

    def refresh_overview(self):
        colours = {"Good": "#1E7B4B", "Watch": "#E0A100", "Concern": "#A3271F", "No data": "#9AA9A6"}
        counts = {status: 0 for status in colours}
        flagged = []
        for pid, name in self.conn.execute("SELECT id, name FROM patients").fetchall():
            status, reasons = self.patient_status(pid)
            counts[status] += 1
            if status in ("Concern", "Watch"):
                flagged.append((status != "Concern", name, pid, status, reasons))
        self.attention.clear()
        for _, name, pid, status, reasons in sorted(flagged, key=lambda f: f[0]):
            item = QListWidgetItem(f"{status}: {name} ({pcode(pid)})\n{', '.join(reasons)}")
            item.setData(Qt.ItemDataRole.UserRole, pid)
            self.attention.addItem(item)
        series = QPieSeries()
        for status, n in counts.items():
            if n:
                series.append(f"{status} ({n})", n).setColor(QColor(colours[status]))
        self._pie_chart = QChart()
        self._pie_chart.addSeries(series)
        self._pie_chart.setTitle("Patients by current condition" if any(counts.values()) else "No patients yet")
        self._pie_chart.legend().setAlignment(Qt.AlignmentFlag.AlignRight)
        self.pie_view.setChart(self._pie_chart)

    # ----- backup and restore -----
    def make_backup(self, folder):
        tmp = DATA / "_backup_tmp.db"
        copy = sqlite3.connect(tmp)
        self.conn.backup(copy)
        copy.close()
        blob = seal(tmp.read_bytes(), self.pw)
        tmp.unlink()
        path = folder / f"LabRegister_{dt.datetime.now():%Y%m%d_%H%M%S}.lrbak"
        path.write_bytes(blob)
        return path

    def backup_now(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder for the backup", str(BACKUPS))
        if not folder:
            return
        try:
            path = self.make_backup(Path(folder))
        except (OSError, sqlite3.Error) as e:
            return QMessageBox.critical(self, APP, f"Backup failed: {e}")
        QMessageBox.information(self, APP, f"Backup saved:\n{path}")

    def restore(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a backup", str(BACKUPS), "Lab Register backup (*.lrbak)")
        if not path:
            return
        pw, ok = QInputDialog.getText(self, APP, "Password used when this backup was made:",
                                      QLineEdit.EchoMode.Password)
        if not ok or not pw:
            return
        if QMessageBox.question(self, APP, "Restoring replaces every record on this computer with the "
                                "backup. Continue?") != QMessageBox.StandardButton.Yes:
            return
        try:
            data = unseal(Path(path).read_bytes(), pw)
        except (InvalidToken, ValueError):
            return QMessageBox.critical(self, APP, "Wrong password, or this file is not a Lab Register backup.")
        if DB.exists():
            shutil.copy2(DB, DATA / "before_restore.db")
        self.conn.close()
        DB.write_bytes(data)
        self.restored = True
        QMessageBox.information(self, APP, "Restore complete. Lab Register will now close. Open it again and "
                                "log in with the password used for this backup.")
        self.close()

    def closeEvent(self, event):
        if not self.restored:
            try:
                self.make_backup(BACKUPS)
                prune()
            except (OSError, sqlite3.Error) as e:
                QMessageBox.warning(self, APP, f"Automatic backup failed: {e}")
        self.conn.close()
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(make_style(THEMES["light"]))
    app.setWindowIcon(QIcon(str(resource("lab_register.ico"))))
    conn = connect()
    login = Login(conn)
    login.exec()
    if not login.pw:
        return 0
    window = Main(conn, login.pw)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
