# -*- coding: utf-8 -*-
"""Entry points for the Android app's embedded Python runtime."""

import json
import threading
import traceback
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

_lock = threading.RLock()
_initialized = False
_status = {"ready": False, "running": False, "lastRun": None, "error": None, "pythonCmd": "Chaquopy"}


def _install_http_timeouts():
    """Bound AKShare/requests calls which omit a timeout on Android."""
    import requests

    session_class = requests.sessions.Session
    if getattr(session_class, "_backtide_timeout_installed", False):
        return
    original_request = session_class.request

    def request_with_timeout(self, method, url, *args, **kwargs):
        # Session.request places timeout after six optional positional args.
        if len(args) < 7 and kwargs.get("timeout") is None:
            kwargs["timeout"] = (10, 20)
        return original_request(self, method, url, *args, **kwargs)

    session_class.request = request_with_timeout
    session_class._backtide_timeout_installed = True


def initialize(data_dir):
    """Redirect writable project data into Android's private files directory."""
    global _initialized
    if _initialized:
        return
    import config

    _install_http_timeouts()

    root = Path(str(data_dir))
    root.mkdir(parents=True, exist_ok=True)
    config.BASE_DIR = root
    config.CACHE_DIR = root / "cache"
    config.OUTPUT_DIR = root / "output"
    config.OVERRIDE_PATH = root / "config_override.json"
    config.TARGETS_PATH = root / "targets.json"
    config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    config.load_targets()
    _initialized = True


def _read_json(name, default=None):
    import config

    try:
        return json.loads((config.OUTPUT_DIR / name).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _refresh_status():
    import config

    kline_path = config.OUTPUT_DIR / "kline.json"
    _status["ready"] = kline_path.exists()
    if kline_path.exists():
        try:
            from datetime import datetime
            _status["lastRun"] = datetime.fromtimestamp(kline_path.stat().st_mtime).astimezone().isoformat()
        except OSError:
            pass


def _run_backtest(args=None):
    import contextlib
    import io
    import sys
    import main

    previous = sys.argv
    sys.argv = ["main.py", *(args or [])]
    errors = io.StringIO()
    try:
        with contextlib.redirect_stderr(errors):
            result = main.main()
        if result:
            _status["error"] = errors.getvalue().strip() or f"回测退出码 {result}"
        return result
    finally:
        sys.argv = previous


def _background_run(label, callback):
    if _status["running"]:
        return False
    _status.update(running=True, error=None)

    def worker():
        try:
            with _lock:
                result = callback()
            if isinstance(result, int) and result != 0:
                raise RuntimeError(_status.get("error") or f"{label}退出码 {result}")
            if result not in (None, 0, True) and not isinstance(result, dict):
                raise RuntimeError(f"{label} 未成功完成")
        except Exception as exc:  # noqa: BLE001
            _status["error"] = f"{label}失败：{exc}"
            traceback.print_exc()
        finally:
            _refresh_status()
            _status["running"] = False

    threading.Thread(target=worker, name="backtide-python", daemon=True).start()
    return True


def _run_sync(label, callback):
    if _status["running"]:
        raise RuntimeError("已有计算或扫描任务在进行中，请稍候再试")
    _status.update(running=True, error=None)
    try:
        with _lock:
            result = callback()
        if isinstance(result, int) and result != 0:
            raise RuntimeError(_status.get("error") or f"{label}退出码 {result}")
        _refresh_status()
        return result
    except Exception as exc:  # noqa: BLE001
        _status["error"] = f"{label}失败：{exc}"
        raise
    finally:
        _status["running"] = False


def _ensure_initial_run():
    import config

    _refresh_status()
    if not _status["ready"] and not _status["running"]:
        _background_run("首次回测", lambda: _run_backtest())


def _json_response(data, status=200):
    return {"status": status, "data": data}


def dispatch(request_json):
    """Handle one frontend API request and return an Axios-compatible envelope."""
    if not _initialized:
        return _json_response({"error": "Python 运行环境尚未初始化"}, 500)
    try:
        request = json.loads(request_json or "{}")
        method = str(request.get("method", "GET")).upper()
        parsed = urlsplit(str(request.get("path", "/")))
        path = parsed.path.removeprefix("/api") or "/"
        body = request.get("body") or {}
        _ensure_initial_run()

        if method == "GET" and path == "/status":
            _refresh_status()
            return _json_response(dict(_status))

        if method == "GET" and path == "/config":
            from export_config import build_config
            return _json_response(build_config())

        if method == "GET" and path.startswith("/data/"):
            name = path.removeprefix("/data/") + ".json"
            if name not in ("kline.json", "signals.json", "equity.json", "trades.json"):
                return _json_response({"error": "未知数据文件"}, 404)
            data = _read_json(name)
            if data is None:
                return _json_response({"error": "数据文件不存在，请稍后重试"}, 404)
            return _json_response(data)

        if method == "POST" and path == "/rerun":
            if _status["running"]:
                return _json_response({"ok": False, "error": "已有计算或扫描任务在进行中，请稍候再试", **_status}, 409)
            import config
            code = str(body.get("code") or config.default_target_code())
            saved = {"targets": {}}
            try:
                saved = json.loads(config.OVERRIDE_PATH.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                pass
            targets = dict(saved.get("targets", {}))
            override = {}
            if body.get("strategy"):
                override["strategy"] = body["strategy"]
            if body.get("params"):
                override["params"] = body["params"]
            if code and override:
                targets[code] = override
            else:
                targets.pop(code, None)
            config.atomic_write_json(config.OVERRIDE_PATH, {"targets": targets})
            args = (["--force"] if body.get("force") else [])
            if body.get("code"):
                args += ["--code", code]
            started = _background_run("回测", lambda: _run_backtest(args))
            if not started:
                return _json_response({"ok": False, "error": "已有计算或扫描任务在进行中，请稍候再试", **_status}, 409)
            return _json_response({"ok": True, **_status}, 202)

        if method == "GET" and path == "/scan":
            return _json_response(_read_json("scan.json", {"generated_at": None, "favorite_count": 0, "buy_count": 0, "results": []}))

        if path == "/scan" and method == "POST":
            if _status["running"]:
                return _json_response({"error": "已有计算或扫描任务在进行中，请稍候再试"}, 409)
            import scan
            _run_sync("自选扫描", scan.main)
            return _json_response(_read_json("scan.json", {"generated_at": None, "favorite_count": 0, "buy_count": 0, "results": []}))

        if method == "GET" and path == "/portfolio":
            data = _read_json("portfolio.json")
            return _json_response(data if data is not None else {"error": "组合回测结果不存在，请先运行组合回测"}, 200 if data is not None else 404)

        if path == "/portfolio" and method == "POST":
            if _status["running"]:
                return _json_response({"error": "已有计算或扫描任务在进行中，请稍候再试"}, 409)

            def run_portfolio():
                import config
                import portfolio
                targets = [target for target in config.load_targets() if target.get("favorite")]
                result = portfolio.run_portfolio(targets, force_refresh=True)
                config.atomic_write_json(config.OUTPUT_DIR / "portfolio.json", result)
                return result

            return _json_response(_run_sync("组合回测", run_portfolio))

        if method == "POST" and path == "/targets":
            import config
            targets = body if isinstance(body, list) else body.get("targets") if isinstance(body, dict) else None
            if not isinstance(targets, list):
                return _json_response({"ok": False, "error": "无效的标的数据"}, 400)
            config.save_targets(targets)
            config.atomic_write_json(config.OVERRIDE_PATH, {"targets": {}})
            return _json_response({"ok": True, "count": len(targets)})

        if method == "GET" and path == "/lookup":
            code = parse_qs(parsed.query).get("code", [""])[0].strip()
            if len(code) != 6 or not code.isdigit():
                return _json_response({"error": "代码应为 6 位数字"}, 400)
            import lookup
            found = lookup.lookup(code)
            if not found:
                return _json_response({"error": "未找到对应证券"}, 404)
            name, target_type = found
            return _json_response({"code": code, "name": name, "type": target_type})

        return _json_response({"error": "未知接口"}, 404)
    except Exception as exc:  # noqa: BLE001
        return _json_response({"error": str(exc) or exc.__class__.__name__}, 500)


def dispatch_json(request_json):
    return json.dumps(dispatch(request_json), ensure_ascii=False, allow_nan=False)
