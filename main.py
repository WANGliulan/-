import os

os.environ['QT_ENABLE_HIGHDPI_SCALING'] = '0'
os.environ['QT_AUTO_SCREEN_SCALE_FACTOR'] = '0'
os.environ['QT_SCALE_FACTOR'] = '1'
os.environ['QT_OPENGL'] = 'software'
import sys
import time
import json
import gzip
import hashlib
import base64
import threading
import queue
import asyncio
import websockets
from datetime import datetime, timedelta
from PyQt6.QtWidgets import *
from PyQt6.QtGui import *
from PyQt6.QtCore import *
from PyQt6.QtWebEngineWidgets import QWebEngineView

try:
    import MetaTrader5 as mt5

    MT5_OK = True
except Exception:
    MT5_OK = False
    print('⚠ MetaTrader5未安装')

try:
    import pyautogui

    PYAUTOGUI_OK = True
    pyautogui.PAUSE = 0
    pyautogui.FAILSAFE = False
except Exception:
    PYAUTOGUI_OK = False
    print('⚠ pyautogui未安装')

MT5_SYMBOL_XAU = 'XAUUSD'
MT5_SYMBOL_XAUT = 'XAUUSD'
KCEX_WS_URL = 'wss://contract.mexc.com/edge'
BROWSER_URL = 'https://www.mexc.com/zh-MY/futures/XAUT_USDT?lang=zh-MY&_from=market'
EXCHANGE_SYMBOL = 'XAUT_USDT'
COORDS_FILE = 'coords.json'
AUTH_FILE = 'auth.json'
AUTH_KEY = 'mt5_trade_assistant_v1.1'
CLICK_DELAY = 0.08
COOLDOWN_MINUTES = 3

data = {
    'mt5_bid': 0.0,
    'mt5_ask': 0.0,
    'mt5_time': 0,
    'kcex_bid': 0.0,
    'kcex_ask': 0.0,
    'kcex_time': 0,
    'spread_long': 0.0,
    'spread_short': 0.0,
    'running': False,
    'mt5_connected': False,
    'kcex_connected': False,
    'ws_reconnect_count': 0,
    'mt5_error': '',
    'kcex_error': '',
    'last_trade_time': None,
    'cooldown_active': False,
    'cooldown_remaining': 0,
    'account_login': None,
    'authorized': False,
    'auth_info': ''
}


class AuthManager:
    def __init__(self):
        self.auth_data = {}
        self.load()

    def load(self):
        try:
            if os.path.exists(AUTH_FILE):
                with open(AUTH_FILE, 'r', encoding='utf-8') as f:
                    self.auth_data = json.load(f)
        except Exception:
            self.auth_data = {}

    def verify_auth_code(self, account_login, auth_code):
        parts = auth_code.split('-')
        if len(parts) != 3:
            return False, '授权码格式错误', None
        try:
            days = int(parts[0])
        except Exception:
            return False, '授权码天数部分错误', None
        auth_hash = parts[1]
        expire_date = datetime.now() + timedelta(days=days)
        expire_date_str = expire_date.strftime('%Y%m%d')
        auth_info = f'{account_login}|{days}|{expire_date_str}|{AUTH_KEY}'
        hash_obj = hashlib.sha256(auth_info.encode('utf-8'))
        expected_hash = base64.b64encode(hash_obj.digest()).decode('utf-8')[:12]
        if auth_hash == expected_hash:
            return True, f'授权成功，有效期{days}天', days
        return False, '授权码验证失败', None

    def save_authorization(self, account_login, auth_code, days):
        expire_date = datetime.now() + timedelta(days=days)
        auth_info = {
            'account_login': str(account_login),
            'auth_code': auth_code,
            'activated_date': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'expire_date': expire_date.strftime('%Y-%m-%d %H:%M:%S'),
            'remaining_days': days
        }
        self.auth_data = auth_info
        self.save()
        return True

    def check_authorization(self):
        if not self.auth_data:
            return False, '未找到授权信息', 0
        required = ['account_login', 'auth_code', 'expire_date', 'remaining_days']
        for field in required:
            if field not in self.auth_data:
                return False, '授权文件不完整', 0
        try:
            expire_date = datetime.strptime(self.auth_data['expire_date'], '%Y-%m-%d %H:%M:%S')
            remaining_seconds = (expire_date - datetime.now()).total_seconds()
            if remaining_seconds <= 0:
                return False, '授权已过期', 0
            remaining_days = int(remaining_seconds // 86400)
            return True, f'授权有效，剩余{remaining_days}天', remaining_days
        except Exception:
            return False, '授权日期格式错误', 0

    def get_auth_info(self):
        if not self.auth_data:
            return '未授权'
        try:
            account = self.auth_data.get('account_login', '未知')
            expire_date_str = self.auth_data.get('expire_date', '未知')

            # 动态计算剩余天数
            if expire_date_str != '未知':
                expire_date = datetime.strptime(expire_date_str, '%Y-%m-%d %H:%M:%S')
                remaining_seconds = (expire_date - datetime.now()).total_seconds()
                if remaining_seconds <= 0:
                    remaining_days = 0
                else:
                    remaining_days = int(remaining_seconds // 86400)
            else:
                remaining_days = self.auth_data.get('remaining_days', 0)

            return f'账户: {account} | 剩余: {remaining_days}天 | 到期: {expire_date_str}'
        except Exception:
            return '授权信息解析错误'

    def clear_auth(self):
        try:
            if os.path.exists(AUTH_FILE):
                os.remove(AUTH_FILE)
            self.auth_data = {}
            return True
        except Exception:
            return False

    def save(self):
        try:
            with open(AUTH_FILE, 'w', encoding='utf-8') as f:
                json.dump(self.auth_data, f, indent=2, ensure_ascii=False)
            return True
        except Exception:
            return False


class Coords:
    def __init__(self):
        self.coords = {}
        self.load()

    def load(self):
        try:
            if os.path.exists(COORDS_FILE):
                with open(COORDS_FILE, 'r', encoding='utf-8') as f:
                    self.coords = json.load(f)
        except Exception:
            self.coords = {}

    def save(self):
        try:
            with open(COORDS_FILE, 'w', encoding='utf-8') as f:
                json.dump(self.coords, f, indent=2)
            return True
        except Exception:
            return False

    def get(self, key):
        return self.coords.get(key, None)

    def set(self, key, x, y):
        self.coords[key] = [x, y]
        self.save()

    def clear(self, key):
        if key in self.coords:
            del self.coords[key]
            self.save()
            return True
        return False

    def get_all(self):
        return self.coords.copy()

    def count(self):
        return len(self.coords)


class PickWindow(QWidget):
    picked = pyqtSignal(int, int)

    def __init__(self, tip_text='点击鼠标左键拾取坐标，ESC取消'):
        super().__init__()
        self.tip_text = tip_text
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        screen = QApplication.primaryScreen().geometry()
        self.setGeometry(screen)
        QApplication.instance().installEventFilter(self)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 30))
        pos = self.mapFromGlobal(QCursor.pos())
        painter.setPen(QPen(QColor(255, 0, 0, 200), 2))
        painter.drawLine(pos.x() - 40, pos.y(), pos.x() - 10, pos.y())
        painter.drawLine(pos.x() + 10, pos.y(), pos.x() + 40, pos.y())
        painter.drawLine(pos.x(), pos.y() - 40, pos.x(), pos.y() - 10)
        painter.drawLine(pos.x(), pos.y() + 10, pos.x(), pos.y() + 40)
        painter.setPen(QPen(QColor(0, 0, 0, 200), 1))
        painter.setBrush(QColor(0, 0, 0, 200))
        screen_width = self.width()
        box_width = 500
        box_x = (screen_width - box_width) // 2
        box_y = 30
        box_height = 50
        painter.drawRoundedRect(box_x, box_y, box_width, box_height, 8, 8)
        painter.setPen(QColor(255, 255, 255))
        painter.setFont(QFont('Segoe UI', 12, QFont.Weight.Bold))
        painter.drawText(box_x + 20, box_y + 32, self.tip_text)
        painter.setPen(QColor(255, 255, 255, 180))
        painter.setFont(QFont('Segoe UI', 10))
        painter.drawText(box_x + 20, box_y + 70, 'ESC 取消')

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            global_pos = QCursor.pos()
            x = global_pos.x()
            y = global_pos.y()
            self.picked.emit(x, y)
            QApplication.instance().removeEventFilter(self)
            self.close()
            return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            QApplication.instance().removeEventFilter(self)
            self.close()
            self.picked.emit(-1, -1)

    def closeEvent(self, event):
        QApplication.instance().removeEventFilter(self)
        super().closeEvent(event)


class CoordDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('坐标设置')
        self.setFixedSize(450, 500)
        self.parent = parent
        self.current_pick_key = None
        self.overlay = None
        self.setStyleSheet("""
            QDialog { background-color: #1a1a2e; }
            QLabel { color: #e0e0e0; font-family: 'Segoe UI', 'Microsoft YaHei'; font-size: 12px; }
            QPushButton { background-color: #2d2d44; color: #e0e0e0; border: 1px solid #3d3d5d; border-radius: 3px; padding: 8px 12px; font-weight: 500; font-size: 12px; min-height: 30px; }
            QPushButton:hover { background-color: #3d3d5d; }
            QPushButton:pressed { background-color: #2d2d3d; }
            QGroupBox { color: #8a8a9e; border: 1px solid #3d3d5d; border-radius: 4px; margin-top: 8px; font-weight: 500; font-size: 11px; padding-top: 10px; }
            QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px 0 4px; }
        """)
        self.init_ui()
        self.update_all_status()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(15, 15, 15, 15)
        title = QLabel('坐标设置向导')
        title.setStyleSheet("font-size: 16px; font-weight: bold; color: #1eae98; padding-bottom: 10px;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        desc = QLabel('点击按钮后直接移动鼠标到目标位置点击即可拾取坐标')
        desc.setWordWrap(True)
        desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        desc.setStyleSheet('color: #c0c0d0; padding: 5px;')
        layout.addWidget(desc)
        coord_group = QGroupBox('坐标列表')
        coord_layout = QVBoxLayout(coord_group)
        coord_layout.setSpacing(8)
        self.coord_configs = [
            ('xau_long', 'XAU做多', '设置XAU开多单坐标'),
            ('xau_short', 'XAU做空', '设置XAU开空单坐标'),
            ('xaut_long', 'XAUT做多', '设置XAUT开多单坐标'),
            ('xaut_short', 'XAUT做空', '设置XAUT开空单坐标'),
            ('xaut_close', 'XAUT平仓', '设置XAUT平仓坐标')
        ]
        self.coord_names = {item[0]: item[1] for item in self.coord_configs}
        self.coord_labels = {}
        for key, text, tip in self.coord_configs:
            item_layout = QHBoxLayout()
            status_label = QLabel('⬜')
            status_label.setFixedWidth(20)
            item_layout.addWidget(status_label)
            self.coord_labels[key] = status_label
            btn = QPushButton(text)
            btn.setProperty('coord_key', key)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda checked, k=key: self.start_pick_coord(k))
            btn.setFixedHeight(35)
            item_layout.addWidget(btn, 1)
            clear_btn = QPushButton('✕')
            clear_btn.setFixedSize(30, 35)
            clear_btn.setProperty('coord_key', key)
            clear_btn.setToolTip('清除此坐标')
            clear_btn.clicked.connect(lambda checked, k=key: self.clear_coord(k))
            clear_btn.setStyleSheet("background-color: #7a2d2d; color: white; font-weight: bold; font-size: 14px;")
            item_layout.addWidget(clear_btn)
            coord_layout.addLayout(item_layout)
        layout.addWidget(coord_group)
        self.coords_display = QTextEdit()
        self.coords_display.setReadOnly(True)
        self.coords_display.setMaximumHeight(100)
        self.coords_display.setStyleSheet(
            "background-color: #2d2d44; color: #c0c0d0; font-family: Consolas; font-size: 11px;")
        layout.addWidget(self.coords_display)
        button_layout = QHBoxLayout()
        btn_view_all = QPushButton('查看所有坐标')
        btn_view_all.clicked.connect(self.view_all_coords)
        button_layout.addWidget(btn_view_all)
        btn_clear_all = QPushButton('清除所有')
        btn_clear_all.clicked.connect(self.clear_all_coords)
        btn_clear_all.setStyleSheet("background-color: #7a2d2d; color: white;")
        button_layout.addWidget(btn_clear_all)
        btn_close = QPushButton('关闭')
        btn_close.clicked.connect(self.accept)
        btn_close.setStyleSheet("background-color: #2d447d; color: white;")
        button_layout.addWidget(btn_close)
        layout.addLayout(button_layout)

    def start_pick_coord(self, key):
        self.current_pick_key = key
        key_name = self.coord_names.get(key, '未知')
        if self.overlay:
            self.overlay.close()
        self.overlay = PickWindow(tip_text=f'请点击【{key_name}】按钮位置')
        self.overlay.picked.connect(lambda x, y: self.on_coord_picked(key, x, y))
        self.overlay.show()
        self.overlay.raise_()
        self.overlay.activateWindow()
        self.hide()
        if self.parent:
            self.parent.log(f'开始拾取坐标：{key_name}')

    def on_coord_picked(self, key, x, y):
        key_name = self.coord_names.get(key, '未知')
        if x == -1 and y == -1:
            self.show()
            self.raise_()
            self.activateWindow()
            return
        coords.set(key, x, y)
        self.update_all_status()
        if self.overlay:
            self.overlay.close()
            self.overlay = None
        self.current_pick_key = None
        self.show()
        self.raise_()
        self.activateWindow()
        if self.parent:
            self.parent.log(f'坐标已保存：{key_name} = ({x}, {y})')

    def update_all_status(self):
        for key, text, tip in self.coord_configs:
            coord = coords.get(key)
            if coord:
                self.coord_labels[key].setText('✅')
                self.coord_labels[key].setStyleSheet('color: #1eae98;')
            else:
                self.coord_labels[key].setText('⬜')
                self.coord_labels[key].setStyleSheet('color: #8a8a9e;')
        self.update_coords_display()

    def update_coords_display(self):
        all_coords = coords.get_all()
        if not all_coords:
            self.coords_display.setText('当前没有设置任何坐标')
            return
        text = '已设置的坐标：\n'
        for key, coord in all_coords.items():
            name = self.coord_names.get(key, key)
            text += f'{name}: ({coord[0]}, {coord[1]})\n'
        self.coords_display.setText(text)

    def clear_coord(self, key):
        if coords.clear(key):
            self.update_all_status()
            if self.parent:
                self.parent.log(f'坐标已清除：{key}')

    def clear_all_coords(self):
        reply = QMessageBox.question(self, '确认', '确定要清除所有坐标吗？',
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            for key, _, _ in self.coord_configs:
                coords.clear(key)
            self.update_all_status()
            if self.parent:
                self.parent.log('所有坐标已清除')

    def view_all_coords(self):
        all_coords = coords.get_all()
        if not all_coords:
            QMessageBox.information(self, '坐标信息', '当前没有保存任何坐标')
            return
        msg = '已保存的坐标:\n\n'
        for key, coord in all_coords.items():
            name = self.coord_names.get(key, key)
            msg += f'{name}: ({coord[0]}, {coord[1]})\n'
        msg += f'\n总计: {coords.count()} 个坐标'
        QMessageBox.information(self, '坐标信息', msg)

    def closeEvent(self, event):
        if self.overlay:
            self.overlay.close()
            self.overlay = None
        super().closeEvent(event)


class AuthWindow(QDialog):
    auth_success = pyqtSignal()

    def __init__(self, account_login, parent=None):
        super().__init__(parent)
        self.account_login = account_login
        self.auth_manager = AuthManager()
        self.init_ui()

    def init_ui(self):
        self.setWindowTitle('软件授权')
        self.setFixedSize(500, 400)
        self.setStyleSheet("""
            QDialog { background-color: #1a1a2e; }
            QLabel { color: #e0e0e0; font-family: 'Segoe UI', 'Microsoft YaHei'; }
            QPushButton { background-color: #2d2d44; color: #e0e0e0; border: 1px solid #3d3d5d; border-radius: 3px; padding: 8px 12px; font-weight: 500; font-size: 12px; }
            QPushButton:hover { background-color: #3d3d5d; }
            QPushButton:pressed { background-color: #2d2d3d; }
            QLineEdit { background-color: #2d2d44; color: #e0e0e0; border: 1px solid #3d3d5d; border-radius: 3px; padding: 8px; font-size: 12px; }
            QTextEdit { background-color: #2d2d44; color: #c0c0d0; border: 1px solid #3d3d5d; border-radius: 3px; font-size: 11px; }
        """)
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 20)
        title = QLabel('软件授权验证')
        title.setStyleSheet("font-size: 16px; font-weight: bold; color: #1eae98; padding-bottom: 10px;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        info_group = QGroupBox('您的MT5账户信息')
        info_layout = QVBoxLayout(info_group)
        account_text = QTextEdit()
        account_text.setReadOnly(True)
        account_text.setMaximumHeight(60)
        account_text.setText(f'账户号码: {self.account_login}\n\n请将此账户号码发送给开发者以获取授权码')
        info_layout.addWidget(account_text)
        layout.addWidget(info_group)
        auth_check, auth_msg, _ = self.auth_manager.check_authorization()
        status_group = QGroupBox('授权状态')
        status_layout = QVBoxLayout(status_group)
        self.label_status = QLabel()
        if auth_check:
            self.label_status.setText(f'✅ {auth_msg}')
            self.label_status.setStyleSheet('color: #1eae98; font-weight: bold;')
        else:
            self.label_status.setText(f'❌ {auth_msg}')
            self.label_status.setStyleSheet('color: #f95959; font-weight: bold;')
        status_layout.addWidget(self.label_status)
        layout.addWidget(status_group)
        auth_group = QGroupBox('授权码输入')
        auth_layout = QVBoxLayout(auth_group)
        self.auth_input = QLineEdit()
        self.auth_input.setPlaceholderText('请输入授权码 (格式: XXXX-XXXX-XXXX-XXXX)')
        self.auth_input.setMaximumHeight(35)
        self.auth_input.setReadOnly(False)
        self.auth_input.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.auth_input.setEnabled(True)
        auth_layout.addWidget(self.auth_input)
        layout.addWidget(auth_group)
        button_layout = QHBoxLayout()
        btn_verify = QPushButton('验证授权码')
        btn_verify.clicked.connect(self.verify_auth)
        btn_verify.setStyleSheet("background-color: #1e6f5c; color: white; font-weight: bold; min-height: 36px;")
        button_layout.addWidget(btn_verify)
        btn_clear = QPushButton('清除授权')
        btn_clear.clicked.connect(self.clear_auth)
        btn_clear.setStyleSheet("background-color: #7a2d2d; color: white; font-weight: bold; min-height: 36px;")
        button_layout.addWidget(btn_clear)
        btn_copy = QPushButton('复制账户号码')
        btn_copy.clicked.connect(self.copy_account_info)
        btn_copy.setStyleSheet("background-color: #2d447d; color: white; font-weight: bold; min-height: 36px;")
        button_layout.addWidget(btn_copy)
        layout.addLayout(button_layout)
        desc_group = QGroupBox('使用说明')
        desc_layout = QVBoxLayout(desc_group)
        desc_text = QTextEdit()
        desc_text.setReadOnly(True)
        desc_text.setMaximumHeight(120)
        desc_text.setHtml("""
        <p><b>授权流程：</b></p>
        <ol>
        <li>将上面的MT5账户号码复制发送给开发者</li>
        <li>开发者为您生成授权码</li>
        <li>在此输入授权码并点击"验证授权码"</li>
        </ol>
        <p><b>注意：</b></p>
        <ul>
        <li>授权码只与MT5账户号码绑定</li>
        <li>更换MT5账户需要重新授权</li>
        <li>授权信息保存在本地文件，可重复使用</li>
        <li>点击"清除授权"可删除当前授权信息</li>
        </ul>
        """)
        desc_layout.addWidget(desc_text)
        layout.addWidget(desc_group)

    def verify_auth(self):
        auth_code = self.auth_input.text().strip()
        if not auth_code:
            QMessageBox.warning(self, '输入错误', '请输入授权码')
            return
        is_valid, auth_msg, days = self.auth_manager.verify_auth_code(self.account_login, auth_code)
        if is_valid:
            self.auth_manager.save_authorization(self.account_login, auth_code, days)
            self.label_status.setText('✅ 授权成功！')
            self.label_status.setStyleSheet('color: #1eae98; font-weight: bold;')
            QMessageBox.information(self, '授权成功', '授权验证成功！')
            self.auth_success.emit()
            self.close()
        else:
            QMessageBox.warning(self, '授权失败', f'授权码无效！\n\n错误信息：{auth_msg}')

    def clear_auth(self):
        reply = QMessageBox.question(self, '确认', '确定要清除所有授权信息吗？\n清除后需要重新授权才能使用。',
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            if self.auth_manager.clear_auth():
                self.label_status.setText('❌ 未授权')
                self.label_status.setStyleSheet('color: #f95959; font-weight: bold;')
                QMessageBox.information(self, '成功', '授权信息已清除')
            else:
                QMessageBox.warning(self, '错误', '清除授权信息失败')

    def copy_account_info(self):
        clipboard = QApplication.clipboard()
        clipboard.setText(self.account_login)
        QMessageBox.information(self, '成功', '账户号码已复制到剪贴板')


auth_manager = AuthManager()
coords = Coords()


class KcexWebSocket(QThread):
    price_update = pyqtSignal(float, float)
    status_update = pyqtSignal(str, str)
    raw_message = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.running = True
        self.reconnect_delay = 3
        self.last_pong = 0

    def stop(self):
        self.running = False

    async def connect_websocket(self):
        try:
            async with websockets.connect(KCEX_WS_URL, ping_interval=None, close_timeout=10) as websocket:
                self.status_update.emit('connected', '✅ MEXC WebSocket连接成功')
                data['kcex_connected'] = True
                data['kcex_error'] = ''
                await websocket.send(json.dumps({
                    'method': 'sub.ticker',
                    'param': {'symbol': EXCHANGE_SYMBOL},
                    'gzip': False
                }))
                self.raw_message.emit(f'已订阅 MEXC 行情: {EXCHANGE_SYMBOL}')
                while self.running:
                    try:
                        message = await asyncio.wait_for(websocket.recv(), timeout=15.0)
                        if isinstance(message, bytes):
                            try:
                                message = gzip.decompress(message).decode('utf-8')
                            except Exception:
                                message = message.decode('utf-8', errors='ignore')
                        data_json = json.loads(message)
                        channel = data_json.get('channel', '')
                        if channel == 'push.ticker':
                            ticker = data_json.get('data') or {}
                            bid = float(ticker.get('bid1') or 0)
                            ask = float(ticker.get('ask1') or 0)
                            if bid > 0 and ask > 0:
                                self.price_update.emit(bid, ask)
                        elif channel == 'pong':
                            self.last_pong = time.time()
                    except asyncio.TimeoutError:
                        await websocket.send(json.dumps({'method': 'ping'}))
                    except json.JSONDecodeError:
                        continue
        except websockets.exceptions.ConnectionClosed:
            self.raw_message.emit('连接被关闭')
        except Exception as e:
            error_msg = f'❌ 连接错误: {str(e)[:50]}'
            self.status_update.emit('error', error_msg)
            data['kcex_connected'] = False
            data['kcex_error'] = str(e)

    def run(self):
        reconnect_count = 0
        while self.running:
            try:
                asyncio.run(self.connect_websocket())
            except Exception as e:
                reconnect_count += 1
                data['ws_reconnect_count'] = reconnect_count
                error_msg = f'⏳ 重连中... ({reconnect_count}) 错误: {str(e)[:50]}'
                self.status_update.emit('reconnecting', error_msg)
            if self.running:
                time.sleep(self.reconnect_delay)
        self.status_update.emit('stopped', 'WebSocket已停止')


class MT5Manager:
    def __init__(self):
        self.connected = False
        self.last_check = 0
        self.error_count = 0

    def connect(self):
        if not MT5_OK:
            data['mt5_error'] = 'MetaTrader5模块未安装'
            return False, 'MetaTrader5模块未安装'
        try:
            try:
                mt5.shutdown()
            except Exception:
                pass
            if not mt5.initialize():
                data['mt5_error'] = 'MT5初始化失败，请确认MT5已启动'
                return False, 'MT5初始化失败，请确认MT5已启动'
            account = mt5.account_info()
            if account is None:
                mt5.shutdown()
                data['mt5_error'] = 'MT5账户未登录'
                return False, 'MT5账户未登录'
            data['account_login'] = str(account.login)
            auth_check, auth_msg, _ = auth_manager.check_authorization()
            if not auth_check:
                data['auth_info'] = f"账户: {account.login} | 未授权"
                return False, f'账户号码: {account.login}'
            auth_data = auth_manager.auth_data
            if str(account.login) != str(auth_data.get('account_login', '')):
                data['auth_info'] = f"账户: {account.login} | 授权账户不匹配"
                return False, f"账户不匹配\n当前账户: {account.login}\n授权账户: {auth_data.get('account_login')}"
            if not mt5.symbol_select(MT5_SYMBOL_XAU, True):
                print(f'⚠ 无法选择品种 {MT5_SYMBOL_XAU}')
            if not mt5.symbol_select(MT5_SYMBOL_XAUT, True):
                print(f'⚠ 无法选择品种 {MT5_SYMBOL_XAUT}')
            self.connected = True
            self.last_check = time.time()
            self.error_count = 0
            data['mt5_error'] = ''
            data['authorized'] = True
            data['auth_info'] = auth_manager.get_auth_info()
            return True, f'✅ MT5连接成功 (账户: {account.login})'
        except Exception as e:
            error_msg = f'连接失败: {str(e)}'
            data['mt5_error'] = str(e)
            return False, error_msg

    def disconnect(self):
        if MT5_OK:
            mt5.shutdown()
        self.connected = False

    def check_connection(self):
        if not MT5_OK or not self.connected:
            return False
        try:
            current_time = time.time()
            if current_time - self.last_check > 5:
                auth_check, _, _ = auth_manager.check_authorization()
                if not auth_check:
                    self.connected = False
                    data['authorized'] = False
                    data['mt5_error'] = '授权已过期，连接断开'
                    if MT5_OK:
                        try:
                            mt5.shutdown()
                        except Exception:
                            pass
                    return False
                    
                account = mt5.account_info()
                if account is None:
                    self.connected = False
                    data['mt5_error'] = 'MT5连接已断开'
                    return False
                self.last_check = current_time
            return True
        except Exception as e:
            self.error_count += 1
            if self.error_count > 3:
                self.connected = False
                data['mt5_error'] = f'MT5检查失败: {str(e)}'
            return False

    def get_price(self, symbol):
        if not self.check_connection():
            return None
        try:
            tick = mt5.symbol_info_tick(symbol)
            if tick:
                if tick.bid > 0 and tick.ask > 0:
                    data['mt5_error'] = ''
                    return float(tick.bid), float(tick.ask)
                data['mt5_error'] = f'MT5价格无效: {tick.bid}/{tick.ask}'
            else:
                data['mt5_error'] = f'无法获取 {symbol} 的价格'
        except Exception as e:
            data['mt5_error'] = f'获取价格异常: {str(e)}'

    def close_all_positions(self):
        """关闭所有持仓（按当前账户所有品种）"""
        if not self.check_connection():
            return False, 'MT5未连接'
        try:
            positions = mt5.positions_get()
            if positions is None or len(positions) == 0:
                return True, '当前无持仓'
            results = []
            closed = 0
            failed = 0
            for p in positions:
                tick = mt5.symbol_info_tick(p.symbol)
                if not tick or tick.bid <= 0 or tick.ask <= 0:
                    failed += 1
                    results.append(f'持仓 {p.ticket}: 无法获取价格')
                    continue
                if p.type == mt5.POSITION_TYPE_BUY:
                    order_type = mt5.ORDER_TYPE_SELL
                    price = tick.bid
                    pos_type = '多'
                else:
                    order_type = mt5.ORDER_TYPE_BUY
                    price = tick.ask
                    pos_type = '空'
                req = {
                    'action': mt5.TRADE_ACTION_DEAL,
                    'symbol': p.symbol,
                    'volume': float(p.volume),
                    'type': order_type,
                    'position': int(p.ticket),
                    'price': float(price),
                    'deviation': 20,
                    'type_time': mt5.ORDER_TIME_GTC,
                    'type_filling': mt5.ORDER_FILLING_IOC,
                }
                r = mt5.order_send(req)
                if r and r.retcode == mt5.TRADE_RETCODE_DONE:
                    closed += 1
                    results.append(f'✅ 平仓成功 {p.ticket} ({pos_type} {p.volume}手 {p.symbol})')
                else:
                    failed += 1
                    err = r.retcode if r else '未知错误'
                    results.append(f'❌ 平仓失败 {p.ticket}: {err}')
            summary = f'平仓汇总: 成功 {closed}, 失败 {failed}, 总计 {len(positions)}'
            return (failed == 0), summary + "\n" + "\n".join(results)
        except Exception as e:
            return False, f'平仓异常: {str(e)}'


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('MT5价差交易助手')
        self.resize(450, 750)
        self.mt5_manager = MT5Manager()
        self.kcex_ws = None
        self.current_pick_key = None
        self.auth_window = None
        auth_check, auth_msg, remaining_days = auth_manager.check_authorization()
        # 启动：有有效 auth.json 则显示已授权；无则未授权
        data['authorized'] = bool(auth_check)
        data['auth_info'] = auth_manager.get_auth_info() if auth_check else '未授权'
        self.init_ui()
        self.init_workers()
        self.check_auth_on_startup()

    def check_auth_on_startup(self):
        auth_check, auth_msg, _ = auth_manager.check_authorization()
        if not auth_check:
            self.log('正在检查MT5连接状态...')
            success, message = self.mt5_manager.connect()
            if not success and '账户号码:' in message:
                account_login = message.replace('账户号码: ', '').strip()
                self.show_auth_window(account_login)
            else:
                self.auto_connect_mt5()
        else:
            self.auto_connect_mt5()

    def show_auth_window(self, account_login):
        self.auth_window = AuthWindow(account_login, self)
        self.auth_window.auth_success.connect(self.on_auth_success)
        self.auth_window.show()

    def on_auth_success(self):
        self.log('授权成功，正在重新连接MT5...')
        data['authorized'] = True
        data['auth_info'] = auth_manager.get_auth_info()
        self.update_ui()
        self.auto_connect_mt5()

    def init_ui(self):
        self.setStyleSheet("""
            QMainWindow { background-color: #1a1a2e; }
            QLabel { color: #e0e0e0; font-family: 'Segoe UI', 'Microsoft YaHei'; }
            QPushButton { background-color: #2d2d44; color: #e0e0e0; border: 1px solid #3d3d5d; border-radius: 3px; padding: 6px 8px; font-weight: 500; font-size: 11px; min-height: 28px; }
            QPushButton:hover { background-color: #3d3d5d; }
            QPushButton:pressed { background-color: #2d2d3d; }
            QGroupBox { color: #8a8a9e; border: 1px solid #3d3d5d; border-radius: 4px; margin-top: 6px; font-weight: 500; font-size: 11px; padding-top: 8px; }
            QGroupBox::title { subcontrol-origin: margin; left: 6px; padding: 0 4px 0 4px; }
            QTextEdit { background-color: #2d2d44; color: #c0c0d0; border: 1px solid #3d3d5d; border-radius: 3px; font-family: Consolas, 'Microsoft YaHei'; font-size: 10px; padding: 4px; }
        """)
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setSpacing(8)
        main_layout.setContentsMargins(8, 8, 8, 8)
        auth_frame = QFrame()
        auth_frame.setStyleSheet(
            "background-color: #252538; border: 1px solid #3d3d5d; border-radius: 4px; padding: 8px;")
        auth_layout = QVBoxLayout(auth_frame)
        auth_layout.setContentsMargins(8, 4, 8, 4)
        self.label_auth = QLabel('授权状态: 检测中...')
        self.label_auth.setStyleSheet("font-size: 11px; font-weight: bold; color: #ffaa00; padding-bottom: 4px;")
        auth_layout.addWidget(self.label_auth)
        self.label_auth_info = QLabel('')
        self.label_auth_info.setStyleSheet("font-size: 9px; color: #8a8a9e;")
        auth_layout.addWidget(self.label_auth_info)
        main_layout.addWidget(auth_frame)
        conn_frame = QFrame()
        conn_frame.setStyleSheet(
            "background-color: #252538; border: 1px solid #3d3d5d; border-radius: 4px; padding: 8px;")
        conn_layout = QHBoxLayout(conn_frame)
        conn_layout.setContentsMargins(8, 4, 8, 4)
        self.label_connection = QLabel('MT5: ❌ | MEXC: ❌')
        self.label_connection.setStyleSheet("font-size: 12px; font-weight: bold; color: #8a8a9e;")
        conn_layout.addWidget(self.label_connection)
        conn_layout.addStretch()
        btn_layout = QHBoxLayout()
        self.btn_mt5 = QPushButton('MT5')
        self.btn_mt5.clicked.connect(self.connect_mt5)
        self.btn_mt5.setFixedWidth(60)
        btn_layout.addWidget(self.btn_mt5)
        self.btn_kcex = QPushButton('MEXC')
        self.btn_kcex.clicked.connect(self.connect_kcex)
        self.btn_kcex.setFixedWidth(60)
        btn_layout.addWidget(self.btn_kcex)
        conn_layout.addLayout(btn_layout)
        main_layout.addWidget(conn_frame)
        spread_trade_layout = QHBoxLayout()
        spread_trade_layout.setSpacing(8)
        left_spread_frame = QFrame()
        left_spread_frame.setStyleSheet("background-color: #252538; border: 1px solid #3d3d5d; border-radius: 4px;")
        left_layout = QVBoxLayout(left_spread_frame)
        left_layout.setContentsMargins(10, 10, 10, 10)
        left_layout.setSpacing(8)
        left_title = QLabel('做空价差')
        left_title.setStyleSheet("font-size: 11px; font-weight: bold; color: #8a8a9e;")
        left_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        left_layout.addWidget(left_title)
        self.label_spread_long = QLabel('--')
        self.label_spread_long.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label_spread_long.setStyleSheet(
            "font-size: 36px; font-weight: bold; color: #1eae98; padding: 5px; background-color: rgba(30, 174, 152, 0.1); border-radius: 8px;")
        left_layout.addWidget(self.label_spread_long)
        self.btn_trade_short = QPushButton('做空')
        self.btn_trade_short.clicked.connect(lambda: self.trade('short'))
        self.btn_trade_short.setStyleSheet(
            "background-color: #7a2d2d; color: #ffffff; font-weight: bold; font-size: 14px; min-height: 40px; margin-top: 5px;")
        left_layout.addWidget(self.btn_trade_short)
        spread_trade_layout.addWidget(left_spread_frame)
        right_spread_frame = QFrame()
        right_spread_frame.setStyleSheet("background-color: #252538; border: 1px solid #3d3d5d; border-radius: 4px;")
        right_layout = QVBoxLayout(right_spread_frame)
        right_layout.setContentsMargins(10, 10, 10, 10)
        right_layout.setSpacing(8)
        right_title = QLabel('做多价差')
        right_title.setStyleSheet("font-size: 11px; font-weight: bold; color: #8a8a9e;")
        right_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right_layout.addWidget(right_title)
        self.label_spread_short = QLabel('--')
        self.label_spread_short.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label_spread_short.setStyleSheet(
            "font-size: 36px; font-weight: bold; color: #f95959; padding: 5px; background-color: rgba(249, 89, 89, 0.1); border-radius: 8px;")
        right_layout.addWidget(self.label_spread_short)
        self.btn_trade_long = QPushButton('做多')
        self.btn_trade_long.clicked.connect(lambda: self.trade('long'))
        self.btn_trade_long.setStyleSheet(
            "background-color: #1e6f5c; color: #ffffff; font-weight: bold; font-size: 14px; min-height: 40px; margin-top: 5px;")
        right_layout.addWidget(self.btn_trade_long)
        spread_trade_layout.addWidget(right_spread_frame)
        spread_trade_layout.setStretchFactor(left_spread_frame, 1)
        spread_trade_layout.setStretchFactor(right_spread_frame, 1)
        main_layout.addLayout(spread_trade_layout)
        close_coord_layout = QHBoxLayout()
        close_coord_layout.setSpacing(8)
        self.btn_close_all = QPushButton('一键平仓')
        self.btn_close_all.clicked.connect(self.close_all)
        self.btn_close_all.setStyleSheet(
            "background-color: #2d447d; color: #ffffff; font-weight: bold; font-size: 14px; min-height: 40px;")
        close_coord_layout.addWidget(self.btn_close_all, 1)
        self.btn_coord_setup = QPushButton('⚙️ 坐标设置')
        self.btn_coord_setup.clicked.connect(self.show_coord_dialog)
        self.btn_coord_setup.setStyleSheet(
            "background-color: #3d3d5d; color: #ffffff; font-weight: bold; font-size: 14px; min-height: 40px;")
        close_coord_layout.addWidget(self.btn_coord_setup, 1)
        main_layout.addLayout(close_coord_layout)
        self.browser_group = QGroupBox('MEXC交易界面')
        browser_layout = QVBoxLayout(self.browser_group)
        browser_layout.setContentsMargins(0, 10, 0, 0)
        self.browser = QWebEngineView()
        self.browser.setUrl(QUrl(BROWSER_URL))
        self.browser.setMinimumHeight(200)
        browser_layout.addWidget(self.browser)
        if not data['authorized']:
            self.browser_group.hide()
        main_layout.addWidget(self.browser_group)
        log_group = QGroupBox('系统日志')
        log_layout = QVBoxLayout(log_group)
        log_toolbar = QHBoxLayout()
        log_toolbar.addWidget(QLabel('操作日志'))
        log_toolbar.addStretch()
        btn_clear_log = QPushButton('清空')
        btn_clear_log.clicked.connect(self.clear_log)
        btn_clear_log.setFixedWidth(50)
        log_toolbar.addWidget(btn_clear_log)
        log_layout.addLayout(log_toolbar)
        self.text_log = QTextEdit()
        self.text_log.setReadOnly(True)
        self.text_log.setMaximumHeight(60)
        log_layout.addWidget(self.text_log)
        main_layout.addWidget(log_group)
        status_widget = QWidget()
        status_layout = QHBoxLayout(status_widget)
        status_layout.setContentsMargins(2, 2, 2, 2)
        self.label_cooldown = QLabel('冷却: 无')
        self.label_cooldown.setStyleSheet(
            "font-size: 9px; color: #8a8a9e; padding: 2px 6px; background-color: #252538; border-radius: 3px;")
        status_layout.addWidget(self.label_cooldown)
        self.label_coord_count = QLabel('坐标: 0/5')
        self.label_coord_count.setStyleSheet(
            "font-size: 9px; color: #8a8a9e; padding: 2px 6px; background-color: #252538; border-radius: 3px;")
        status_layout.addWidget(self.label_coord_count)
        self.label_ws_info = QLabel('WS: 0次')
        self.label_ws_info.setStyleSheet(
            "font-size: 9px; color: #8a8a9e; padding: 2px 6px; background-color: #252538; border-radius: 3px;")
        status_layout.addWidget(self.label_ws_info)
        status_layout.addStretch()
        btn_auth = QPushButton('授权')
        btn_auth.clicked.connect(self.show_auth_dialog)
        btn_auth.setFixedWidth(40)
        btn_auth.setStyleSheet("font-size: 9px; padding: 2px 6px;")
        status_layout.addWidget(btn_auth)
        main_layout.addWidget(status_widget)
        self.refresh_coord_buttons()

    def show_coord_dialog(self):
        if not data['authorized']:
            QMessageBox.warning(self, '未授权', '请先完成软件授权才能设置坐标。')
            return
        dialog = CoordDialog(self)
        dialog.exec()
        self.refresh_coord_buttons()

    def refresh_coord_buttons(self):
        count = coords.count()
        self.label_coord_count.setText(f'坐标: {count}/5')

    def show_auth_dialog(self):
        success, message = self.mt5_manager.connect()
        if success:
            QMessageBox.information(self, '已授权', '当前软件已授权，无需再次授权。')
        elif '账户号码:' in message:
            account_login = message.replace('账户号码: ', '').strip()
            self.show_auth_window(account_login)
        else:
            QMessageBox.warning(self, '错误', f'无法获取账户信息：{message}')

    def init_workers(self):
        self.mt5_thread = threading.Thread(target=self.mt5_worker, daemon=True)
        self.mt5_thread.start()
        self.spread_thread = threading.Thread(target=self.spread_worker, daemon=True)
        self.spread_thread.start()
        self.cooldown_thread = threading.Thread(target=self.cooldown_checker, daemon=True)
        self.cooldown_thread.start()
        self.timer = QTimer()
        self.timer.timeout.connect(self.update_ui)
        self.timer.start(5)

    def cooldown_checker(self):
        while True:
            try:
                if data['last_trade_time']:
                    current_time = time.time()
                    elapsed = current_time - data['last_trade_time']
                    remaining = max(0, COOLDOWN_MINUTES * 60 - elapsed)
                    data['cooldown_active'] = remaining > 0
                    data['cooldown_remaining'] = remaining
                    if not data['cooldown_active']:
                        data['last_trade_time'] = None
                time.sleep(0.5)
            except Exception as e:
                print(f'冷却时间检查异常: {e}')
                time.sleep(1)

    def can_close_all(self):
        if not data['last_trade_time']:
            return True, None
        current_time = time.time()
        elapsed = current_time - data['last_trade_time']
        if elapsed < COOLDOWN_MINUTES * 60:
            remaining = int(COOLDOWN_MINUTES * 60 - elapsed)
            minutes = remaining // 60
            seconds = remaining % 60
            return False, f'{minutes}:{seconds:02d}'
        data['last_trade_time'] = None
        data['cooldown_active'] = False
        return True, None

    def auto_connect_mt5(self):
        self.log('正在自动连接MT5...')
        success, message = self.mt5_manager.connect()
        if success:
            data['mt5_connected'] = True
            data['running'] = True
            self.btn_mt5.setText('MT5 ✓')
            self.btn_mt5.setStyleSheet("background-color: #1e6f5c; color: #ffffff; font-weight: bold;")
            self.log('MT5自动连接成功')
            self.browser_group.show()
            self.refresh_coord_buttons()
        else:
            self.log(f'MT5自动连接失败: {message}')
            self.btn_mt5.setText('MT5')

    def connect_mt5(self):
        success, message = self.mt5_manager.connect()
        if success:
            data['mt5_connected'] = True
            data['running'] = True
            self.btn_mt5.setText('MT5 ✓')
            self.btn_mt5.setStyleSheet("background-color: #1e6f5c; color: #ffffff; font-weight: bold;")
            self.log('MT5连接成功')
            self.browser_group.show()
        elif '账户号码:' in message:
            account_login = message.replace('账户号码: ', '').strip()
            self.show_auth_window(account_login)
        else:
            self.log(f'MT5连接失败: {message}')

    def connect_kcex(self):
        if self.kcex_ws and self.kcex_ws.isRunning():
            self.kcex_ws.stop()
            self.kcex_ws.wait(1000)
        self.kcex_ws = KcexWebSocket()
        self.kcex_ws.price_update.connect(self.on_kcex_price)
        self.kcex_ws.status_update.connect(self.on_kcex_status)
        self.kcex_ws.raw_message.connect(self.on_raw_message)
        self.kcex_ws.start()
        self.btn_kcex.setText('MEXC ...')
        self.btn_kcex.setStyleSheet("background-color: #7a5d2d; color: #ffffff; font-weight: bold;")

    def on_kcex_price(self, bid, ask):
        data['kcex_bid'] = bid
        data['kcex_ask'] = ask
        data['kcex_time'] = time.time()
        data['kcex_error'] = ''
        self.log(f'MEXC: {bid:.2f}/{ask:.2f}')

    def on_kcex_status(self, status, message):
        if status == 'connected':
            self.btn_kcex.setText('MEXC ✓')
            self.btn_kcex.setStyleSheet("background-color: #1e6f5c; color: #ffffff; font-weight: bold;")
            data['kcex_connected'] = True
        elif status == 'error':
            self.btn_kcex.setText('MEXC')
            self.btn_kcex.setStyleSheet('')
            data['kcex_connected'] = False
        elif status == 'reconnecting':
            self.btn_kcex.setText('MEXC ...')
            self.btn_kcex.setStyleSheet("background-color: #7a5d2d; color: #ffffff; font-weight: bold;")
            data['kcex_connected'] = False
        self.log(message)

    def on_raw_message(self, message):
        if len(message) < 100:
            pass

    def trade(self, direction):
        if not data['authorized']:
            QMessageBox.warning(self, '未授权', '请先完成软件授权才能执行交易。')
            return
        if direction == 'long':
            coord1 = coords.get('xau_long')
            coord2 = coords.get('xaut_short')
            if not coord1 or not coord2:
                self.log('缺少坐标: XAU做多 或 XAUT做空')
                return
            self.click_coord(coord1, 'XAU做多')
            time.sleep(CLICK_DELAY)
            self.click_coord(coord2, 'XAUT做空')
            self.log('执行: 开仓做多')
        else:
            coord1 = coords.get('xau_short')
            coord2 = coords.get('xaut_long')
            if not coord1 or not coord2:
                self.log('缺少坐标: XAU做空 或 XAUT做多')
                return
            self.click_coord(coord1, 'XAU做空')
            time.sleep(CLICK_DELAY)
            self.click_coord(coord2, 'XAUT做多')
            self.log('执行: 开仓做空')
        data['last_trade_time'] = time.time()
        data['cooldown_active'] = True
        self.log(f'平仓功能已锁定，请等待 {COOLDOWN_MINUTES} 分钟')

    def close_all(self):
        if not data['authorized']:
            QMessageBox.warning(self, '未授权', '请先完成软件授权才能执行平仓。')
            return
        can_close, remaining = self.can_close_all()
        if not can_close:
            minutes = COOLDOWN_MINUTES
            if remaining:
                self.log(f'冷却中，请等待 {remaining}')
                QMessageBox.warning(self, '冷却中', f'开仓后需等待 {COOLDOWN_MINUTES} 分钟才能平仓\n剩余: {remaining}')
                return
            self.log(f'冷却中，请等待 {minutes} 分钟')
            QMessageBox.warning(self, '冷却中', f'开仓后需等待 {minutes} 分钟才能平仓')
            return
        results = []
        coord = coords.get('xaut_close')
        if coord:
            if self.click_coord(coord, '网页平仓'):
                results.append('网页平仓点击成功')
                time.sleep(CLICK_DELAY)
            else:
                results.append('网页平仓点击失败')
        else:
            results.append('未设置网页平仓坐标')
        if data['mt5_connected']:
            ok, msg = self.mt5_manager.close_all_positions()
            results.append(msg)
        else:
            results.append('MT5未连接，跳过')
        self.log('\n'.join(results))
        data['last_trade_time'] = None
        data['cooldown_active'] = False
        self.log('平仓完成，冷却重置')

    def click_coord(self, coord, desc=''):
        if not PYAUTOGUI_OK:
            self.log('pyautogui不可用')
            return False
        try:
            x, y = coord
            pyautogui.moveTo(x, y, duration=0.1)
            pyautogui.click()
            self.log(f'点击: {desc} ({x},{y})')
            return True
        except Exception as e:
            self.log(f'点击失败: {str(e)}')
            return False

    def mt5_worker(self):
        while True:
            try:
                if data['running'] and data['authorized']:
                    price = self.mt5_manager.get_price(MT5_SYMBOL_XAU)
                    if price:
                        data['mt5_bid'], data['mt5_ask'] = price
                        data['mt5_time'] = time.time()
                        data['mt5_connected'] = True
                    else:
                        data['mt5_connected'] = False
            except Exception as e:
                data['mt5_error'] = f'MT5工作线程异常: {str(e)}'
            time.sleep(0.02)

    def spread_worker(self):
        while True:
            try:
                if data['running'] and data['authorized'] and (data['mt5_time'] > 0) and (data['kcex_time'] > 0):
                    data['spread_long'] = data['mt5_bid'] - data['kcex_ask']
                    data['spread_short'] = data['mt5_ask'] - data['kcex_bid']
            except Exception:
                pass
            time.sleep(0.02)

    def update_ui(self):
        try:
            if data['authorized']:
                self.label_auth.setText('✅ 已授权')
                self.label_auth.setStyleSheet(
                    "font-size: 11px; font-weight: bold; color: #1eae98; padding-bottom: 4px;")
                self.label_auth_info.setText(auth_manager.get_auth_info())
                if self.browser_group.isHidden():
                    self.browser_group.show()
            else:
                self.label_auth.setText('❌ 未授权')
                self.label_auth.setStyleSheet(
                    "font-size: 11px; font-weight: bold; color: #f95959; padding-bottom: 4px;")
                self.label_auth_info.setText("请点击状态栏'授权'按钮完成授权")
                if not self.browser_group.isHidden():
                    self.browser_group.hide()
            spread_long = data['spread_long']
            spread_short = data['spread_short']
            self.label_spread_long.setText(f'{spread_long:.2f}')
            self.label_spread_short.setText(f'{spread_short:.2f}')
            self.label_spread_long.setStyleSheet(
                "font-size: 32px; font-weight: bold; color: #1eae98; padding: 5px; background-color: rgba(30, 174, 152, 0.1); border-radius: 8px;")
            self.label_spread_short.setStyleSheet(
                "font-size: 32px; font-weight: bold; color: #f95959; padding: 5px; background-color: rgba(249, 89, 89, 0.1); border-radius: 8px;")
            mt5_status = '✓' if data['mt5_connected'] else '✗'
            kcex_status = '✓' if data['kcex_connected'] else '✗'
            self.label_connection.setText(f'MT5: {mt5_status} | MEXC: {kcex_status}')
            if data['cooldown_active']:
                remaining = data['cooldown_remaining']
                minutes = int(remaining // 60)
                seconds = int(remaining % 60)
                self.label_cooldown.setText(f'冷却: {minutes}:{seconds:02d}')
                self.label_cooldown.setStyleSheet(
                    "font-size: 9px; color: #ffaa00; font-weight: bold; padding: 2px 6px; background-color: #252538; border-radius: 3px;")
                self.btn_close_all.setEnabled(False)
                self.btn_close_all.setStyleSheet(
                    "background-color: #555555; color: #aaaaaa; font-size: 12px; min-height: 36px;")
            else:
                self.label_cooldown.setText('冷却: 无')
                self.label_cooldown.setStyleSheet(
                    "font-size: 9px; color: #8a8a9e; padding: 2px 6px; background-color: #252538; border-radius: 3px;")
                self.btn_close_all.setEnabled(True)
                self.btn_close_all.setStyleSheet(
                    "background-color: #2d447d; color: #ffffff; font-weight: bold; font-size: 12px; min-height: 36px;")
            self.label_ws_info.setText(f"WS: {data['ws_reconnect_count']}次")
        except Exception as e:
            print(f'UI更新错误: {e}')

    def log(self, message):
        time_str = datetime.now().strftime('%H:%M:%S')
        log_entry = f'[{time_str}] {message}'
        self.text_log.append(log_entry)
        self.text_log.verticalScrollBar().setValue(self.text_log.verticalScrollBar().maximum())
        if self.text_log.document().blockCount() > 30:
            cursor = self.text_log.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.Start)
            cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
            cursor.removeSelectedText()
            cursor.deleteChar()

    def clear_log(self):
        self.text_log.clear()
        self.log('日志已清空')

    def closeEvent(self, event):
        data['running'] = False
        if self.kcex_ws:
            self.kcex_ws.stop()
            self.kcex_ws.wait(2000)
        self.mt5_manager.disconnect()
        super().closeEvent(event)


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--gen-auth':
        print('\n==================================================')
        print('MT5价差交易助手 - 授权码生成工具')
        print('==================================================')
        print('请使用内置的 GUI 生成器：')
        print('运行：python gen_auth_gui.py')
        print('==================================================')
        sys.exit(0)
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    window = MainWindow()
    window.show()
    sys.exit(app.exec())
