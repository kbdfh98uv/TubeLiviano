#!/usr/bin/env python3
"""TubeLiviano 0.6.0 bridge, for a separate, reasonably powerful computer.

Python and FFmpeg are never required on the netbook. No third-party Python
packages: yt-dlp and FFmpeg are normal executable dependencies on this host.
"""
from __future__ import annotations

import argparse
from collections import OrderedDict
import hmac
import json
import os
from pathlib import Path
import queue
import re
import select
import ssl
import signal
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

HEIGHTS = (144, 240, 360)
CACHE_TTL = 60.0


class RecentCache:
    """Bounded RAM-only cache; hits never extend signed URL lifetime."""
    def __init__(self, limit, ttl=CACHE_TTL, clock=time.monotonic):
        self.limit, self.ttl, self.clock = limit, ttl, clock
        self.entries = OrderedDict()
        self.lock = threading.Lock()

    def get(self, key):
        with self.lock:
            item = self.entries.get(key)
            if item is None:
                return None
            if self.clock() - item[0] >= self.ttl:
                del self.entries[key]
                return None
            self.entries.move_to_end(key)
            return item[1]

    def put(self, key, value, created=None):
        with self.lock:
            stamp = self.clock() if created is None else created
            if self.clock() - stamp >= self.ttl:
                return
            self.entries[key] = (stamp, value)
            self.entries.move_to_end(key)
            while len(self.entries) > self.limit:
                self.entries.popitem(last=False)

    def remove(self, key):
        with self.lock:
            self.entries.pop(key, None)

YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com",
                 "music.youtube.com", "youtu.be", "www.youtu.be"}


class BridgeError(Exception):
    pass


class BridgeDenied(BridgeError):
    """An explicit denial is not a stale-cache retry opportunity."""


def media_denied(tail):
    lower = bytes(tail).lower()
    return any(marker in lower for marker in (
        b"http error 403", b"http error 429", b"403 forbidden",
        b"429 too many requests", b"server returned 403", b"server returned 429",
    ))


def youtube_url(value: str) -> bool:
    """Reject arbitrary Internet/LAN URLs: this endpoint is not an open proxy."""
    try:
        parsed = urlsplit(value)
        return (len(value) <= 2048 and parsed.scheme in ("http", "https")
                and parsed.hostname in YOUTUBE_HOSTS
                and parsed.username is None and parsed.password is None
                and parsed.port in (None, 80, 443)
                and not any(ord(c) < 32 for c in value))
    except ValueError:
        return False


def launch(args: list[str]) -> subprocess.Popen:
    options = {"stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE,
               "stderr": subprocess.PIPE, "bufsize": 0}
    if os.name == "nt":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        options["start_new_session"] = True
    return subprocess.Popen(args, **options)


def stop_tree(process: subprocess.Popen | None) -> None:
    if process is None:
        return
    # Also terminate helper children (for example a yt-dlp JavaScript runtime).
    if os.name == "nt":
        if process.poll() is None:
            try:
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=subprocess.CREATE_NO_WINDOW, timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                # FFmpeg has no children. Preserve direct-child cleanup even if
                # an administrator removed taskkill from the powerful host.
                process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            process.kill()
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        process.wait(timeout=5)
    for pipe in (process.stdout, process.stderr):
        if pipe:
            pipe.close()


def pipe_reader(pipe, output: queue.Queue, stopped: threading.Event) -> None:
    """Small bounded queue avoids storing a video, even if VLC stops reading."""
    try:
        while not stopped.is_set():
            block = os.read(pipe.fileno(), 16384)
            if not block:
                break
            while not stopped.is_set():
                try:
                    output.put(block, timeout=0.2)
                    break
                except queue.Full:
                    pass
    except (OSError, ValueError):
        pass
    finally:
        while not stopped.is_set():
            try:
                output.put(None, timeout=0.2)
                break
            except queue.Full:
                pass


def drain_stderr(pipe, tail: bytearray) -> None:
    try:
        while True:
            chunk = os.read(pipe.fileno(), 4096)
            if not chunk:
                return
            tail.extend(chunk)
            if len(tail) > 8192:
                del tail[:-8192]
    except (OSError, ValueError):
        pass


# Ordinary media-request headers from the authorized extractor response only.
# Never pass cookies, bearer tokens, arbitrary custom headers or CR/LF to FFmpeg.
MEDIA_HEADER_NAMES = {"user-agent", "referer", "origin", "accept", "accept-language"}


def media_headers(info, item):
    result = {}
    for obj in (info, item):
        fields = obj.get("http_headers")
        if not isinstance(fields, dict):
            continue
        for name, value in fields.items():
            if (isinstance(name, str) and name.lower() in MEDIA_HEADER_NAMES
                    and isinstance(value, str) and 0 < len(value) <= 4096
                    and all(32 <= ord(c) < 127 for c in value)):
                result[name.lower()] = value
    return result


def ffmpeg_command(executable: str, sources: list[str], height: int,
                   realtime: bool = True, copy: bool = False, headers=None) -> list[str]:
    if height not in HEIGHTS or not 1 <= len(sources) <= 2:
        raise ValueError("Perfil o cantidad de entradas inválidos")
    command = [executable, "-hide_banner", "-loglevel", "error", "-nostdin"]
    if headers is not None and len(headers) != len(sources):
        raise ValueError("Cantidad de cabeceras inválida")
    for index, source in enumerate(sources):
        if realtime:
            command += ["-re"]
        if source.startswith(("http://", "https://")):
            command += ["-rw_timeout", "15000000"]
            fields = media_headers({}, {"http_headers": headers[index]}) if headers else {}
            if fields:
                command += ["-headers", "".join(f"{name}: {value}\r\n" for name, value in sorted(fields.items()))]
        if source.startswith("https://"):
            command += ["-tls_verify", "1"]
            ca = ssl.get_default_verify_paths().cafile
            if ca:
                command += ["-ca_file", ca]
        command += ["-i", source]
    command += ["-map", "0:v:0", "-map", "1:a:0?" if len(sources) == 2 else "0:a:0?"]
    if copy:
        command += ["-c", "copy"]
    else:
        command += ["-vf", f"scale=-2:trunc(min({height}\\,ih)/2)*2,fps=24",
                "-c:v", "libx264", "-profile:v", "baseline", "-level:v", "3.0",
                "-pix_fmt", "yuv420p", "-preset", "veryfast", "-tune", "zerolatency",
                "-threads", "2", "-bf", "0", "-g", "48", "-keyint_min", "24",
                "-sc_threshold", "0", "-b:v", {144: "150k", 240: "280k", 360: "500k"}[height],
                "-maxrate", {144: "200k", 240: "400k", 360: "700k"}[height],
                "-bufsize", "700k", "-c:a", "aac", "-b:a", "64k", "-ac", "2",
                "-ar", "44100"]
    command += ["-f", "mpegts", "-muxdelay", "0", "-muxpreload", "0",
                "-flush_packets", "1", "pipe:1"]
    return command


def compatible(formats, height):
    """Copy only a known, small Baseline AVC/AAC-LC combination."""
    if len(formats) not in (1, 2):
        return False
    v, a = formats[0], formats[-1]
    def within(value, limit):
        return type(value) in (int, float) and 0 < value <= limit
    rate = {144: 264, 240: 464, 360: 764}[height]
    return (re.fullmatch(r'avc1\.42[0-9a-fA-F]{2}(?:0[ab-cA-C]|1[0-9a-eA-E])', str(v.get('vcodec'))) is not None
            and a.get('acodec') == 'mp4a.40.2' and within(v.get('height'), height)
            and within(v.get('width'), {144: 256, 240: 432, 360: 640}[height])
            and within(v.get('fps'), 30) and within(v.get('tbr'), rate)
            and (len(formats) == 1 or (within(a.get('tbr'), 128) and v['tbr'] + a['tbr'] <= rate))
            and all(f.get('protocol') in ('http', 'https') for f in formats))


def resolver_command(options, url: str, height=240) -> list[str]:
    selector = (f"best[height<={height}][fps<=30][vcodec^=avc1.42][acodec=mp4a.40.2]/"
                f"bestvideo[height<={height}][fps<=30][vcodec^=avc1.42]+bestaudio[acodec=mp4a.40.2]/"
                "bestvideo[height<=720]+bestaudio/best[height<=720][vcodec!=none][acodec!=none]")
    command = [options.yt_dlp, "--ignore-config", "--no-playlist", "--no-warnings",
               "--socket-timeout", "15", "--retries", "1", "--no-progress", "--skip-download",
               "--use-extractors", "youtube", "--encoding", "utf-8"]
    if options.js_runtime:
        command += ["--js-runtimes", options.js_runtime]
    fields = "%(.{url,vcodec,acodec,height,width,fps,tbr,protocol,http_headers,requested_formats})j"
    return command + ["-f", selector, "--print", fields, "--", url]


def search_command(options, query, limit):
    return [options.yt_dlp, "--ignore-config", "--no-warnings", "--flat-playlist", "--skip-download",
            "--socket-timeout", "12", "--extractor-retries", "0", "--encoding", "utf-8",
            "--print", "%(.{id,title,channel,uploader,duration})j", "--", f"ytsearch{limit}:{query}"]


class BridgeServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, options):
        self.options = options
        self.busy = threading.Lock()
        self.stopping = threading.Event()
        self.active_lock = threading.Lock()
        self.active: set[subprocess.Popen] = set()
        self.search_cache = RecentCache(4)
        self.stream_cache = RecentCache(2)
        super().__init__(address, Handler)

    def start_process(self, args):
        with self.active_lock:
            if self.stopping.is_set():
                raise BridgeError("El puente se está cerrando")
            process = launch(args)
            self.active.add(process)
        return process

    def stop_process(self, process):
        if process is not None:
            # Exactly one caller owns cleanup, even during concurrent shutdown.
            with self.active_lock:
                if process not in self.active:
                    return
                self.active.remove(process)
            stop_tree(process)

    def stop_children(self):
        self.stopping.set()
        with self.active_lock:
            children = list(self.active)
        for child in children:
            self.stop_process(child)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"  # EOF-framed MPEG-TS; VLC need not buffer to a size.
    server_version = "TubeLivianoBridge/0.6.0"

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, fmt, *args):
        # Never log signed media URLs, query parameters, or access tokens.
        pass

    def answer(self, status, message):
        content = message.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def disconnected(self):
        if self.server.stopping.is_set():
            return True
        try:
            readable, _, _ = select.select([self.connection], [], [], 0)
            return bool(readable) and self.connection.recv(1, socket.MSG_PEEK) == b""
        except (OSError, ValueError):
            return True

    def extract(self, command, max_bytes):
        process = self.server.start_process(command)
        tail = bytearray()
        errors = threading.Thread(target=drain_stderr, args=(process.stderr, tail), daemon=True)
        errors.start()
        stopped = threading.Event()
        output = queue.Queue(maxsize=4)
        reader = threading.Thread(target=pipe_reader, args=(process.stdout, output, stopped), daemon=True)
        reader.start()
        data = bytearray()
        deadline = time.monotonic() + 50
        try:
            while True:
                if self.disconnected():
                    raise ConnectionAbortedError("Cliente desconectado")
                if time.monotonic() > deadline:
                    raise BridgeError("yt-dlp excedió 50 s. Reintente o actualice el motor del puente.")
                try:
                    chunk = output.get(timeout=0.2)
                except queue.Empty:
                    continue
                if chunk is None:
                    break
                data.extend(chunk)
                if len(data) > max_bytes:
                    raise BridgeError("La respuesta de yt-dlp superó el límite")
            try:
                result = process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                raise BridgeError("yt-dlp no terminó después de resolver")
            if result:
                suffix = " (HTTP 429)" if b"429" in tail else ""
                raise BridgeError("YouTube no permitió resolver el video" + suffix +
                                  ". Actualice yt-dlp; puede requerir verificación en la PC puente.")
            return data.decode("utf-8")
        finally:
            stopped.set()
            self.server.stop_process(process)
            reader.join(timeout=2)
            errors.join(timeout=2)

    def resolve(self, url, height):
        opts = self.server.options
        if opts.test_file:
            return [str(Path(opts.test_file).resolve())], False, [{}]
        try:
            info = json.loads(self.extract(resolver_command(opts, url, height), 256 * 1024))
            formats = info.get("requested_formats") or [info]
            urls = [f["url"] for f in formats]
            if not 1 <= len(urls) <= 2 or any(
                not isinstance(u, str) or not u.startswith(("https://", "http://"))
                or any(ord(c) <= 32 for c in u) for u in urls
            ):
                raise ValueError
            return urls, compatible(formats, height), [media_headers(info, item) for item in formats]
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise BridgeError("El motor devolvió datos de formato inválidos") from exc

    def search(self, query):
        term = query.get("q", [""])[0].strip()
        limit = query.get("limit", ["12"])[0]
        if not term or len(term) > 2048 or any(ord(c) < 32 for c in term) or limit not in ("6", "12"):
            return self.answer(400, "Consulta o límite inválido")
        key = (term, limit)
        fresh = query.get("fresh", ["0"])[0] == "1"
        if not fresh:
            hit = self.server.search_cache.get(key)
            if hit is not None:
                return self.answer(200, hit)
        if not self.server.busy.acquire(blocking=False):
            return self.answer(503, "El puente está ocupado")
        try:
            if fresh:
                self.server.search_cache.remove(key)
            result = self.extract(search_command(self.server.options, term, int(limit)), 128 * 1024)
            if result.strip():
                self.server.search_cache.put(key, result)
            self.answer(200, result)
        except (BridgeError, FileNotFoundError, UnicodeError):
            self.answer(502, "Falló la búsqueda en el puente")
        finally:
            self.server.busy.release()

    def do_GET(self):
        try:
            self.get_request()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError):
            pass

    def get_request(self):
        parsed = urlsplit(self.path)
        query = parse_qs(parsed.query)
        opts = self.server.options
        if opts.token:
            token = query.get("token", [""])[0]
            if self.headers.get("Authorization", "").startswith("Bearer "):
                token = self.headers["Authorization"][7:]
            if not hmac.compare_digest(token.encode(), opts.token.encode()):
                return self.answer(401, "Token del puente incorrecto")
        if parsed.path == "/health":
            return self.answer(200, json.dumps({"app": "TubeLiviano", "version": "0.6.0",
                                               "heights": list(HEIGHTS), "busy": self.server.busy.locked()}))
        if parsed.path == "/search":
            return self.search(query)
        if parsed.path != "/play":
            return self.answer(404, "Use /play?url=URL_YOUTUBE&height=240")
        url = query.get("url", [""])[0]
        try:
            height = int(query.get("height", ["240"])[0])
        except ValueError:
            height = 0
        if height not in HEIGHTS:
            return self.answer(400, "Perfil permitido: 144, 240 o 360")
        if not youtube_url(url):
            return self.answer(400, "Se requiere una URL HTTP(S) de YouTube")
        if not self.server.busy.acquire(blocking=False):
            return self.answer(503, "El puente está ocupado. Cancele el otro video y reintente.")
        key = (url, height)
        fresh = query.get("fresh", ["0"])[0] == "1"
        try:
            if fresh:
                self.server.stream_cache.remove(key)
            hit = None if opts.test_file or fresh else self.server.stream_cache.get(key)
            if hit is not None:
                try:
                    complete = self.stream(hit[0], hit[1], height, cached=True, headers=hit[2])
                    if not complete:
                        self.server.stream_cache.remove(key)
                    return
                except BridgeDenied:
                    self.server.stream_cache.remove(key)
                    raise
                except BridgeError:
                    # No HTTP headers were sent; retry once with fresh URLs.
                    self.server.stream_cache.remove(key)
                    if self.disconnected():
                        return
            stamp = time.monotonic()
            sources, copy, headers = self.resolve(url, height)
            def remember():
                if not opts.test_file:
                    self.server.stream_cache.put(key, (tuple(sources), copy, tuple(headers)), created=stamp)
            complete = self.stream(sources, copy, height, on_first=remember, headers=headers)
            if not complete:
                self.server.stream_cache.remove(key)
        except (BridgeError, FileNotFoundError) as exc:
            self.answer(502, str(exc))
        finally:
            self.server.busy.release()
            self.close_connection = True

    def stream(self, sources, copy, height, cached=False, on_first=None, headers=None):
        """Only failures before sending headers permit a fresh retry."""
        process = None
        stopped = threading.Event()
        reader = errors = None
        headers_sent = False
        try:
            process = self.server.start_process(ffmpeg_command(self.server.options.ffmpeg, sources, height, copy=copy, headers=headers))
            output = queue.Queue(maxsize=4)
            tail = bytearray()
            reader = threading.Thread(target=pipe_reader, args=(process.stdout, output, stopped), daemon=True)
            errors = threading.Thread(target=drain_stderr, args=(process.stderr, tail), daemon=True)
            reader.start()
            errors.start()
            last_data = time.monotonic()
            deadline = last_data + 4 * 3600
            while True:
                if self.disconnected():
                    raise ConnectionAbortedError("Cliente desconectado")
                wait_limit = 6 if cached and not headers_sent else 30
                if time.monotonic() - last_data > wait_limit or time.monotonic() > deadline:
                    raise BridgeError("FFmpeg no produjo datos o excedió el límite de 4 horas")
                try:
                    chunk = output.get(timeout=0.2)
                except queue.Empty:
                    continue
                if chunk is None:
                    try:
                        code = process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        if not headers_sent:
                            raise BridgeError("FFmpeg no terminó después de cerrar la salida")
                        return False
                    errors.join(timeout=1)
                    if not headers_sent:
                        if media_denied(tail):
                            raise BridgeDenied("El servidor de medios denegó el acceso (HTTP 403/429).")
                        raise BridgeError("FFmpeg no produjo imagen. Compruebe libx264/AAC y la fuente.")
                    return code == 0
                first = not headers_sent
                if first:
                    self.send_response(200)
                    self.send_header("Content-Type", "video/mp2t")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Connection", "close")
                    self.send_header("X-TubeLiviano-Profile", str(height))
                    self.send_header("X-TubeLiviano-Video", "copy" if copy else "transcode")
                    self.end_headers()
                    headers_sent = True
                self.wfile.write(chunk)
                self.wfile.flush()
                if first and on_first:
                    on_first()
                last_data = time.monotonic()
        except BridgeError:
            if not headers_sent:
                raise
            return False
        finally:
            stopped.set()
            self.server.stop_process(process)
            if reader:
                reader.join(timeout=2)
            if errors:
                errors.join(timeout=2)


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--host", default="127.0.0.1", help="IP local; use su IP LAN para permitir la netbook")
    result.add_argument("--port", type=int, default=8787)
    result.add_argument("--yt-dlp", default="yt-dlp", help="Ruta al motor de la PC puente")
    result.add_argument("--js-runtime", help="Runtime de yt-dlp, por ejemplo quickjs:C:\\TubeLiviano\\runtimes\\qjs.exe; omitido usa el predeterminado de yt-dlp")
    result.add_argument("--ffmpeg", default="ffmpeg")
    result.add_argument("--token", default="", help="Token opcional para una LAN compartida")
    result.add_argument("--test-file", help="Solo pruebas offline: reemplaza YouTube por este clip local")
    return result


def main():
    options = parser().parse_args()
    if options.test_file and not Path(options.test_file).is_file():
        raise SystemExit("--test-file no existe")
    server = BridgeServer((options.host, options.port), options)
    print(f"TubeLiviano puente 0.6.0 en {options.host}:{server.server_port}", flush=True)
    if options.host not in ("127.0.0.1", "localhost", "::1"):
        print("Acceso LAN activado: no reenvíe este puerto a Internet. Configure el firewall local.", flush=True)
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop_children()
        server.server_close()


if __name__ == "__main__":
    main()
