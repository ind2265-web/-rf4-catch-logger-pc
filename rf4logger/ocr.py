# -*- coding: utf-8 -*-
"""Windows 내장 OCR (Windows.Media.Ocr · 한국어 ko-KR) 상주 PowerShell 워커.

- Windows 10/11 에 기본 내장된 PowerShell 5.1 로 WinRT OCR 엔진을 한 번만 띄워 두고,
  이미지 경로를 한 줄씩 보내면 텍스트를 한 줄로 돌려받는다 (호출당 ~150~300ms).
- 한국어 OCR 언어 팩이 없는 PC 라도 앱은 그대로 동작한다: 클립 이미지는 저장되고,
  대시보드에 한국어 OCR 설치 안내 한 줄이 표시된다.
- 리눅스(개발·테스트 환경)에서는 WindowsOcr 를 쓸 수 없으므로 NullOcr 또는 테스트용
  MockOcr 를 사용한다.
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PS1_PATH = os.path.join(HERE, "ocr_worker.ps1")

OCR_GUIDE = (
    "Windows 한국어 OCR이 설치되어 있지 않습니다. "
    "설정 → 시간 및 언어 → 언어 및 지역 → 한국어 → 언어 옵션 → ‘OCR’ 설치 후 앱을 다시 시작하세요. "
    "(설치 전에도 조과 스냅 이미지는 그대로 저장됩니다.)"
)


class OcrBackend:
    engine = "none"

    def info(self):
        return {"available": False, "engine": self.engine, "lang": "", "reason": OCR_GUIDE, "langs": []}

    def recognize(self, image_path: str, timeout: float = 8.0):
        return {"ok": False, "text": "", "lines": [], "error": self.info()["reason"]}

    def close(self):
        pass


class NullOcr(OcrBackend):
    engine = "none"

    def __init__(self, reason: str = OCR_GUIDE):
        self.reason = reason

    def info(self):
        return {"available": False, "engine": self.engine, "lang": "", "reason": self.reason, "langs": []}


class MockOcr(OcrBackend):
    """테스트용 OCR 백엔드 — 미리 정해 둔 텍스트를 순서대로 돌려준다."""

    engine = "mock"

    def __init__(self, texts=None, delay: float = 0.0, available: bool = True, lang: str = "ko-KR"):
        self.texts = list(texts or [])
        self.delay = delay
        self.available = available
        self.lang = lang
        self.calls = []

    def info(self):
        if not self.available:
            return {"available": False, "engine": "mock", "lang": "", "reason": OCR_GUIDE, "langs": []}
        return {"available": True, "engine": "mock", "lang": self.lang, "reason": "", "langs": [self.lang]}

    def recognize(self, image_path: str, timeout: float = 8.0):
        t0 = time.perf_counter()
        if self.delay:
            time.sleep(self.delay)
        self.calls.append(image_path)
        text = self.texts.pop(0) if self.texts else ""
        return {
            "ok": True, "text": text, "lines": [l for l in text.splitlines() if l.strip()],
            "lang": self.lang, "ms": int((time.perf_counter() - t0) * 1000),
        }


def _default_powershell():
    if os.name == "nt":
        cand = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
        if os.path.exists(cand):
            return cand
        return shutil.which("powershell.exe") or shutil.which("powershell")
    return shutil.which("powershell") or shutil.which("pwsh")


class WindowsOcr(OcrBackend):
    engine = "winocr"

    def __init__(self, ps1_path: str = PS1_PATH, powershell: str | None = None, start_timeout: float = 12.0):
        self.ps1_path = ps1_path
        self.powershell = powershell or _default_powershell()
        self.start_timeout = start_timeout
        self._proc = None
        self._q: "queue.Queue" = queue.Queue()
        self._lock = threading.Lock()
        self._id = 0
        self._available = False
        self._lang = ""
        self._langs = []
        self._reason = OCR_GUIDE
        self._max_dim = 0
        self._stderr_tail = []
        self._started = False
        self._unsupported_engine = False

    # -- process lifecycle ---------------------------------------------------
    def _start(self):
        self._started = True
        if not self.powershell or not os.path.exists(self.ps1_path):
            self._reason = OCR_GUIDE
            return False
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self._proc = subprocess.Popen(
                [self.powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", self.ps1_path],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs
            )
        except Exception as e:
            self._reason = f"PowerShell OCR 워커를 시작하지 못했습니다: {e}"
            return False
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()
        # ready 줄 대기
        deadline = time.time() + self.start_timeout
        while time.time() < deadline:
            try:
                line = self._q.get(timeout=0.25)
            except queue.Empty:
                if self._proc.poll() is not None:
                    break
                continue
            if line is None:
                break
            msg = self._parse(line)
            if msg and msg.get("ready"):
                langs = msg.get("langs") or []
                if isinstance(langs, str):
                    langs = [langs]
                self._langs = list(langs)
                self._max_dim = msg.get("maxDim") or 0
                if msg.get("ok"):
                    self._available = True
                    self._lang = msg.get("lang") or ""
                    self._reason = ""
                else:
                    self._available = False
                    self._unsupported_engine = True
                    self._reason = msg.get("error") or OCR_GUIDE
                return self._available
        self._available = False
        self._reason = OCR_GUIDE
        return False

    @staticmethod
    def _parse(line: str):
        line = (line or "").strip()
        if not line:
            return None
        # ready 줄은 순수 JSON
        try:
            return json.loads(line)
        except Exception:
            return None

    def _read_stdout(self):
        try:
            for raw in iter(self._proc.stdout.readline, b""):
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").strip()
                if line:
                    self._q.put(line)
        except Exception:
            pass
        finally:
            self._q.put(None)

    def _read_stderr(self):
        try:
            for raw in iter(self._proc.stderr.readline, b""):
                if not raw:
                    break
                self._stderr_tail.append(raw.decode("utf-8", errors="replace").strip())
                self._stderr_tail = self._stderr_tail[-20:]
        except Exception:
            pass

    def ensure_started(self):
        """앱 시작 시 OCR 워커를 미리 띄워 준비 상태를 확인한다."""
        with self._lock:
            return self._ensure()

    def _ensure(self):
        if self._unsupported_engine:
            return False
        if not self._started:
            self._start()
        elif self._proc is not None and self._proc.poll() is not None:
            # 죽었으면 한 번 다시 띄운다
            self._started = False
            self._proc = None
            self._q = queue.Queue()
            self._start()
        return self._available

    def info(self):
        return {
            "available": bool(self._available),
            "engine": self.engine,
            "lang": self._lang,
            "reason": "" if self._available else self._reason,
            "langs": self._langs,
        }

    def recognize(self, image_path: str, timeout: float = 8.0):
        with self._lock:
            if not self._ensure():
                return {"ok": False, "text": "", "lines": [], "error": self._reason}
            self._id += 1
            rid = self._id
            try:
                req = json.dumps({"id": rid, "path": os.path.abspath(image_path)}, ensure_ascii=False)
                self._proc.stdin.write((req + "\n").encode("utf-8"))
                self._proc.stdin.flush()
            except Exception as e:
                self._available = False
                self._reason = f"OCR 워커에 요청을 보내지 못했습니다: {e}"
                return {"ok": False, "text": "", "lines": [], "error": self._reason}
            deadline = time.time() + timeout
            while time.time() < deadline:
                try:
                    line = self._q.get(timeout=0.25)
                except queue.Empty:
                    if self._proc.poll() is not None:
                        break
                    continue
                if line is None:
                    break
                msg = self._parse(line)
                if not msg or msg.get("id") != rid:
                    continue
                if msg.get("ok"):
                    lines = msg.get("lines") or []
                    if isinstance(lines, str):
                        lines = [lines]
                    return {"ok": True, "text": msg.get("text") or "", "lines": list(lines),
                            "lang": msg.get("lang") or self._lang, "ms": msg.get("ms") or 0}
                return {"ok": False, "text": "", "lines": [], "error": msg.get("error") or "OCR 실패"}
            return {"ok": False, "text": "", "lines": [], "error": "OCR 응답 시간 초과"}

    def close(self):
        try:
            if self._proc and self._proc.poll() is None:
                try:
                    self._proc.stdin.write(b"quit\n")
                    self._proc.stdin.flush()
                except Exception:
                    pass
                try:
                    self._proc.wait(timeout=1.5)
                except Exception:
                    self._proc.kill()
        except Exception:
            pass


def make_ocr_backend(mock_texts=None, force_null: bool = False):
    """환경에 맞는 OCR 백엔드를 만든다.

    - RF4_PC_OCR_MOCK_TEXT(JSON 문자열 배열) 환경 변수가 있으면 MockOcr
    - RF4_PC_OCR_DISABLED=1 이면 NullOcr
    - Windows: WindowsOcr / 그 외: NullOcr
    """
    if mock_texts is not None:
        return MockOcr(mock_texts)
    env_mock = os.environ.get("RF4_PC_OCR_MOCK_TEXT")
    if env_mock:
        try:
            return MockOcr(json.loads(env_mock))
        except Exception:
            pass
    if force_null or os.environ.get("RF4_PC_OCR_DISABLED") == "1":
        return NullOcr()
    if os.name != "nt" and not shutil.which("powershell") and not shutil.which("pwsh"):
        return NullOcr("Windows 내장 OCR은 Windows PC에서만 사용할 수 있습니다. (조과 스냅 이미지는 그대로 저장됩니다.)")
    if not _default_powershell():
        return NullOcr()
    worker = WindowsOcr()
    try:
        worker.ensure_started()
    except Exception:
        pass
    return worker
