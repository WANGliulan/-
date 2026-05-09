import sys
import hashlib
import base64
from datetime import datetime, timedelta

from PyQt6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLineEdit,
    QLabel,
    QPushButton,
    QSpinBox,
    QMessageBox,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont


AUTH_KEY = "mt5_trade_assistant_v1.1"


def generate_auth_code(account_login: str, days: int):
    expire_date_str = (datetime.now() + timedelta(days=days)).strftime("%Y%m%d")
    auth_info = f"{account_login}|{days}|{expire_date_str}|{AUTH_KEY}"
    h = hashlib.sha256(auth_info.encode("utf-8")).digest()
    hash12 = base64.b64encode(h).decode("utf-8")[:12]
    return f"{days}-{hash12}-XXXX", expire_date_str


class AuthGenWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("授权码生成器")
        self.setMinimumWidth(420)
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(16, 16, 16, 16)

        title = QLabel("输入 MT5 账号生成授权码")
        title.setFont(QFont("Microsoft YaHei", 14, QFont.Weight.Bold))
        layout.addWidget(title)

        layout.addWidget(QLabel("MT5 账号："))
        self.account_edit = QLineEdit()
        self.account_edit.setPlaceholderText("如 231609")
        self.account_edit.setFont(QFont("Consolas", 12))
        layout.addWidget(self.account_edit)

        days_row = QHBoxLayout()
        days_row.addWidget(QLabel("授权天数："))
        self.days_spin = QSpinBox()
        self.days_spin.setRange(1, 3650)
        self.days_spin.setValue(30)
        days_row.addWidget(self.days_spin)
        days_row.addStretch()
        layout.addLayout(days_row)

        layout.addWidget(QLabel("生成的授权码："))
        self.code_edit = QLineEdit()
        self.code_edit.setReadOnly(True)
        self.code_edit.setFont(QFont("Consolas", 12))
        layout.addWidget(self.code_edit)

        btn_row = QHBoxLayout()
        self.gen_btn = QPushButton("生成")
        self.gen_btn.clicked.connect(self.on_generate)
        btn_row.addWidget(self.gen_btn)

        self.copy_btn = QPushButton("复制授权码")
        self.copy_btn.clicked.connect(self.on_copy)
        btn_row.addWidget(self.copy_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        hint = QLabel("提示：授权码仅与 MT5 账号绑定，格式为 天数-HASH-占位。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #666; font-size: 11px;")
        layout.addWidget(hint)

    def on_generate(self):
        account = self.account_edit.text().strip()
        if not account:
            QMessageBox.warning(self, "提示", "请填写 MT5 账号")
            return
        if not account.isdigit():
            QMessageBox.warning(self, "提示", "账号需为纯数字")
            return
        days = self.days_spin.value()
        code, exp = generate_auth_code(account, days)
        self.code_edit.setText(code)
        QMessageBox.information(self, "生成成功", f"授权码已生成，过期日（含当日）：{exp}")

    def on_copy(self):
        text = self.code_edit.text().strip()
        if not text:
            QMessageBox.warning(self, "提示", "请先生成授权码")
            return
        QApplication.clipboard().setText(text)
        QMessageBox.information(self, "已复制", "授权码已复制到剪贴板")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    w = AuthGenWindow()
    w.show()
    sys.exit(app.exec())
