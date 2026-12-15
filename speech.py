"""译文朗读：优先使用 SAPI（win32com），失败时回退到 PowerShell System.Speech。"""

from __future__ import annotations

import logging
import os
import subprocess
import threading

CREATE_NO_WINDOW = 0x08000000

_speak_lock = threading.Lock()
_stop_event = threading.Event()
_speaking = threading.Event()
_current_process: subprocess.Popen | None = None
_generation = 0
_generation_lock = threading.Lock()


class SpeechError(RuntimeError):
    """朗读不可用或执行失败。"""


def is_supported() -> bool:
    return os.name == 'nt'


def is_speaking() -> bool:
    return _speaking.is_set()


def _clamp(value, minimum, maximum):
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = minimum
    return max(minimum, min(maximum, value))


def speak(text: str, rate: int = 0, volume: int = 100) -> None:
    """在后台朗读文本；再次调用会停止上一段。"""
    global _generation

    if os.name != 'nt':
        raise SpeechError('朗读仅支持 Windows')

    cleaned = str(text or '').strip()
    if not cleaned:
        return

    stop()
    with _generation_lock:
        _generation += 1
        generation = _generation
    _stop_event.clear()

    thread = threading.Thread(
        target=_speak_worker,
        args=(cleaned, _clamp(rate, -10, 10), _clamp(volume, 0, 100), generation),
        name='tts',
        daemon=True,
    )
    thread.start()


def stop() -> None:
    """停止当前朗读。"""
    _stop_event.set()
    process = _current_process
    if process is not None and process.poll() is None:
        try:
            process.terminate()
        except OSError:
            pass


def _speak_worker(text: str, rate: int, volume: int, generation: int) -> None:
    _speaking.set()
    try:
        if not _speak_sapi(text, rate, volume, generation):
            _speak_powershell(text, rate, volume)
    finally:
        if _is_current(generation):
            _speaking.clear()


def _is_current(generation: int) -> bool:
    with _generation_lock:
        return generation == _generation


def _speak_sapi(text: str, rate: int, volume: int, generation: int) -> bool:
    try:
        import pythoncom
        import win32com.client
    except ImportError:
        return False

    try:
        pythoncom.CoInitialize()
    except Exception:
        return False

    try:
        voice = win32com.client.Dispatch('SAPI.SpVoice')
        voice.Rate = rate
        voice.Volume = volume
        voice.Speak(text, 1)  # SVSFlagsAsync
        while not _stop_event.is_set():
            if not _is_current(generation):
                voice.Speak('', 3)  # SVSFPurgeBeforeSpeak
                return True
            if voice.WaitUntilDone(120):
                return True
        voice.Speak('', 3)
        return True
    except Exception as exc:
        logging.warning('SAPI 朗读失败，尝试 PowerShell: %s', exc)
        return False
    finally:
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass


def _power_shell_script(rate: int, volume: int) -> str:
    return (
        '[Console]::InputEncoding=[Text.Encoding]::UTF8;'
        'Add-Type -AssemblyName System.Speech;'
        '$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;'
        f'$s.Rate={rate};$s.Volume={volume};'
        '$s.Speak([Console]::In.ReadToEnd())'
    )


def _speak_powershell(text: str, rate: int, volume: int) -> None:
    global _current_process

    command = [
        'powershell.exe',
        '-NoProfile',
        '-NonInteractive',
        '-ExecutionPolicy',
        'Bypass',
        '-Command',
        _power_shell_script(rate, volume),
    ]

    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
    except OSError as exc:
        raise SpeechError(f'无法启动朗读进程: {exc}') from exc

    with _speak_lock:
        _current_process = process

    try:
        process.communicate(text.encode('utf-8'), timeout=180)
    except subprocess.TimeoutExpired:
        process.kill()
    finally:
        with _speak_lock:
            if _current_process is process:
                _current_process = None
