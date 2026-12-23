"""在本地启动离线查看器，读取一个 trace 目录。

运行方式（在仓库根目录）：
    uv run python -m devtools.visual_debugger.serve "logs/debug_traces/scan_xxx"

只绑定到 127.0.0.1，供开发者在浏览器中查看；不会启动游戏操作。
"""

from __future__ import annotations

import argparse
import mimetypes
import sys
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

VIEWER_DIR = Path(__file__).resolve().parent / "viewer"


class TraceRequestHandler(BaseHTTPRequestHandler):
    """提供查看器静态文件与当前 trace 的数据。"""

    def __init__(self, *args, trace_dir: Path, **kwargs) -> None:
        self.trace_dir = trace_dir
        super().__init__(*args, **kwargs)

    def log_message(self, _format: str, *args) -> None:
        # 默认访问日志对本工具意义不大，静默处理。
        return

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        if path in ("/", "/index.html"):
            self._send_file(VIEWER_DIR / "index.html")
            return
        if path in ("/app.js", "/styles.css"):
            self._send_file(VIEWER_DIR / path.lstrip("/"))
            return
        if path == "/api/meta":
            self._send_file(
                self.trace_dir / "meta.json",
                content_type="application/json; charset=utf-8",
            )
            return
        if path == "/api/events":
            self._send_file(
                self.trace_dir / "events.jsonl",
                content_type="application/x-ndjson; charset=utf-8",
            )
            return
        if path.startswith("/frames/"):
            name = path[len("/frames/") :]
            # 只允许 frames 目录下的单层文件名，拒绝路径穿越。
            if not name or Path(name).name != name or ".." in name:
                self._send_error(404, "frame not found")
                return
            self._send_file(self.trace_dir / "frames" / name)
            return
        self._send_error(404, "not found")

    def _send_file(self, file_path: Path, content_type: str | None = None) -> None:
        try:
            data = file_path.read_bytes()
        except FileNotFoundError:
            self._send_error(404, f"file not found: {file_path.name}")
            return
        except OSError as exc:
            self._send_error(500, f"read failed: {exc}")
            return
        if content_type is None:
            guessed, _ = mimetypes.guess_type(str(file_path))
            content_type = guessed or "application/octet-stream"
        if "charset=" not in content_type and (
            content_type.startswith("text/")
            or content_type.startswith("application/json")
        ):
            content_type = f"{content_type}; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_error(self, status: int, message: str) -> None:
        payload = message.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="启动 EER 可视化调试离线查看器。")
    parser.add_argument("trace_dir", type=Path, help="capture_scan 生成的 trace 目录")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认仅本机）")
    parser.add_argument("--port", type=int, default=8765, help="监听端口（默认 8765）")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    trace_dir = args.trace_dir.expanduser().resolve()
    if not trace_dir.is_dir():
        print(f"trace 目录不存在：{trace_dir}", file=sys.stderr)
        return 2
    if not (trace_dir / "meta.json").is_file():
        print(f"缺少 meta.json：{trace_dir}", file=sys.stderr)
        return 2
    if not (trace_dir / "events.jsonl").is_file():
        print(f"缺少 events.jsonl：{trace_dir}", file=sys.stderr)
        return 2

    handler = partial(TraceRequestHandler, trace_dir=trace_dir)
    try:
        server = ThreadingHTTPServer((args.host, args.port), handler)
    except OSError as exc:
        print(f"无法启动本地服务：{exc}", file=sys.stderr)
        return 2

    actual_host, actual_port = server.server_address[:2]
    print(f"Trace: {trace_dir}", flush=True)
    print(f"Viewer: http://{actual_host}:{actual_port}/", flush=True)
    print("按 Ctrl+C 停止。", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
