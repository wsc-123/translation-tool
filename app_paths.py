"""运行路径与日志：兼容源码运行和 PyInstaller 打包后的 exe。"""

import logging
import os
import sys
from pathlib import Path

APP_NAME = "QuickTranslationTool"
APP_TITLE = "翻译助手"
APP_VERSION = "1.2.0"


def is_frozen():
    """当前是否运行在 PyInstaller 打包的 exe 里。"""
    return getattr(sys, 'frozen', False)


def base_dir():
    """程序所在目录：打包后是 exe 目录，开发时是源码目录。"""
    if is_frozen():
        return Path(sys.executable).resolve().parent

    return Path(__file__).resolve().parent


def resource_dir():
    """只读资源目录：打包后是 PyInstaller 解压目录，开发时是源码目录。"""
    if is_frozen():
        return Path(getattr(sys, '_MEIPASS', base_dir()))

    return Path(__file__).resolve().parent


def config_path():
    """config.json 放在 exe 旁边，方便做成便携版。"""
    return base_dir() / 'config.json'


def example_config_path():
    return resource_dir() / 'config.example.json'


def icon_path():
    return resource_dir() / 'assets' / 'icon.ico'


def data_dir():
    """可写数据目录：打包后用 LOCALAPPDATA，源码运行时用项目目录。"""
    if is_frozen():
        path = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / APP_NAME
    else:
        path = base_dir()

    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        return base_dir()

    return path


def log_path():
    """日志写到可写数据目录，避免 Program Files 下不可写。"""
    return data_dir() / 'app.log'


def history_path():
    """翻译历史文件；只有开启持久化时才写入。"""
    return data_dir() / 'history.json'


def setup_logging():
    """配置日志：始终写文件，源码运行时同时输出到控制台。"""
    handlers = []

    try:
        handlers.append(logging.FileHandler(log_path(), encoding='utf-8'))
    except OSError:
        pass

    if not is_frozen():
        handlers.append(logging.StreamHandler())

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s %(levelname)s %(message)s',
        handlers=handlers or [logging.NullHandler()],
        force=True,
    )
