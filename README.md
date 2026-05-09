# 交易助手

基于 `PyQt6`、`MetaTrader5`、`WebSocket` 的 Windows 桌面交易辅助工具。

## 功能

- 实时同步 MT5 与 MEXC 行情
- 计算做多 / 做空价差
- 一键平仓
- 坐标拾取与桌面自动化点击
- 本地授权码校验与账号绑定
- 内置 MEXC 交易页面

## 文件

- `main.py` 主程序
- `gen_auth.py` 授权码生成器
- `check_mexc_api.py` 接口连通性测试
- `main.spec` 打包配置
- `激活码生成工具.spec` 授权码工具打包配置

## 运行

```bash
pip install -r requirements.txt
python main.py
```

生成授权码工具：

```bash
python gen_auth.py
```
