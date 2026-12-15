"""运行路径与日志：兼容源码运行和 PyInstaller 打包后的 exe。"""

import logging
import logging.handlers
import os
import re
import sys
import time
from pathlib import Path

APP_NAME = "QuickTranslationTool"
APP_TITLE = "翻译助手"
APP_VERSION = "1.7.0"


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


def temp_dir():
    """截图 OCR 等临时文件的目录，跟随可写数据目录。"""
    path = data_dir() / 'tmp'
    path.mkdir(parents=True, exist_ok=True)
    if path.is_symlink() or path.resolve() != path.parent.resolve() / 'tmp':
        raise OSError('截图目录不能指向其他目录')
    return path


def cleanup_temp_files(max_age_seconds=3600):
    """清理程序自己的临时文件，避免截图文件长期堆积。"""
    cutoff = time.time() - max_age_seconds
    try:
        directory = temp_dir()
        for item in directory.iterdir():
            if not re.fullmatch(r'screenshot-[0-9]+\.png', item.name):
                continue
            try:
                if not item.is_symlink() and item.is_file() and item.stat().st_mtime < cutoff:
                    item.unlink(missing_ok=True)
            except OSError:
                logging.warning("无法清理临时截图 %s", item.name)
    except OSError:
        logging.warning("截图目录不可用，已跳过清理")


def setup_logging():
    """配置日志：始终写文件，源码运行时同时输出到控制台。"""
    handlers: list[logging.Handler] = []

    try:
        handlers.append(
            logging.handlers.RotatingFileHandler(
                log_path(),
                maxBytes=1_000_000,
                backupCount=3,
                encoding='utf-8',
            )
        )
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
