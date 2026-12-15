"""Windows 内置 OCR（Windows.Media.Ocr）封装。

截图后由 ``tools/ocr_windows.ps1`` 调用系统 OCR 引擎识别文字，
不依赖第三方 OCR 库；识别结果会清理中文之间多余的空格。
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import app_paths

CREATE_NO_WINDOW = 0x08000000

CJK_RANGE = r'\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff'
_CJK_SPACE_RE = re.compile(rf'(?<=[{CJK_RANGE}])\s+(?=[{CJK_RANGE}])')
_CJK_PUNCT_SPACE_RE = re.compile(
    rf'(?<=[{CJK_RANGE}])\s+(?=[，。！？；：、）】》」』])'
)
_PUNCT_CJK_SPACE_RE = re.compile(
    rf'(?<=[（【《「『，。！？；：、])\s+(?=[{CJK_RANGE}])'
)

OCR_LANGUAGES = {
    'zh': 'zh-Hans',
    'en': 'en-US',
    'jp': 'ja-JP',
    'kor': 'ko-KR',
}


class OcrError(RuntimeError):
    """OCR 不可用或识别失败。"""


def normalize_ocr_text(text: str) -> str:
    """清理 Windows OCR 在中文汉字/标点之间插入的空格。"""
    lines = []
    for line in str(text or '').replace('\r\n', '\n').replace('\r', '\n').split('\n'):
        line = line.strip()
        if not line:
            continue
        line = _CJK_SPACE_RE.sub('', line)
        line = _CJK_PUNCT_SPACE_RE.sub('', line)
        line = _PUNCT_CJK_SPACE_RE.sub('', line)
        lines.append(line)
    return '\n'.join(lines)


def script_path() -> Path:
    return app_paths.resource_dir() / 'tools' / 'ocr_windows.ps1'


def is_supported() -> bool:
    """当前环境是否具备 Windows OCR 脚本和系统能力。"""
    return os.name == 'nt' and script_path().exists()


def language_tag(code: str) -> str:
    """把界面语言代码转换成 Windows OCR 的 BCP-47 标签。"""
    code = str(code or '').strip()
    if not code or code == 'auto':
        return ''
    return OCR_LANGUAGES.get(code, code)


def recognize_image(path: str | Path, language: str = '', timeout: float = 20.0) -> str:
    """识别图片中的文字，返回按行拼接的文本。"""
    if os.name != 'nt':
        raise OcrError('截图 OCR 仅支持 Windows')

    script = script_path()
    if not script.exists():
        raise OcrError('缺少 OCR 脚本 tools/ocr_windows.ps1')

    image_path = Path(path).resolve()
    command = [
        'powershell.exe',
        '-NoProfile',
        '-NonInteractive',
        '-ExecutionPolicy',
        'Bypass',
        '-File',
        str(script.resolve()),
        '-ImagePath',
        str(image_path),
    ]
    tag = language_tag(language)
    if tag:
        command.extend(['-LanguageTag', tag])

    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise OcrError(f'OCR 执行失败: {exc}') from exc

    stdout = completed.stdout.decode('utf-8', errors='replace').strip()
    stderr = completed.stderr.decode('utf-8', errors='replace').strip()
    if completed.returncode != 0:
        if 'OCR_ENGINE_UNAVAILABLE' in stderr:
            raise OcrError('系统未安装可用的 OCR 语言包，请在 Windows 设置中安装对应语言')
        raise OcrError(f'OCR 识别失败: {stderr or completed.returncode}')

    text = normalize_ocr_text(stdout)
    if not text:
        raise OcrError('未识别到文字，请重新框选')
    return text
