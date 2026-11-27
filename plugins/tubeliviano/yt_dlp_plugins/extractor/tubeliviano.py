"""TubeLiviano's bounded stdin worker, loaded by yt-dlp's public plugin API.

The packaged interpreter stays alive briefly after search, then exits after
resolve. No media is downloaded and no private PyInstaller API is used. MIT.
"""
import itertools
import json
import os
import queue
import sys
import threading

from yt_dlp.extractor.common import InfoExtractor

MAX_REQUEST = 65536
MAX_OUTPUT = 1024 * 1024
IDLE_SECONDS = 15


def frame(kind, value):
    data = value.encode('utf-8')
    if len(data) > MAX_OUTPUT or b'\0' in data:
        raise ValueError('respuesta demasiado grande o invalida')
    output = sys.stdout.buffer
    output.write(('TLW1 %s %d\n' % (kind, len(data))).encode('ascii'))
    output.write(data + b'\n')
    output.flush()


def read_one(result):
    try:
        result.put(sys.stdin.buffer.readline(MAX_REQUEST + 1))
    except Exception as error:
        result.put(error)


class SignatureCache:
    """Persist only validated signature index lists, never code, URLs or tokens."""
    enabled = True

    def __init__(self, root):
        from yt_dlp.version import __version__
        self.root = root
        self.version = __version__

    def _access(self, section, key, value=None):
        if section != 'youtube-sigfuncs' or not isinstance(key, str) or len(key) > 256:
            return None
        try:
            import hashlib
            import sqlite3
        except ImportError:
            return None
        try:
            length = int(key.rsplit('-', 1)[-1])
            if not 1 <= length <= 256:
                return None
            digest = hashlib.sha256((self.version + ':' + key).encode()).digest()
            path = os.path.join(self.root, 'signatures.db')
            if value is None and not os.path.isfile(path):
                return None
            if value is not None:
                if not isinstance(value, list) or not 0 < len(value) <= length or any(
                        type(i) is not int or not 0 <= i < length for i in value):
                    return None
                os.makedirs(self.root, exist_ok=True)
            db = sqlite3.connect(path, timeout=0)
            try:
                if value is None:
                    row = db.execute('SELECT indices FROM sig WHERE slot=? AND id=? AND length(indices)<=256',
                                     (digest[0] % 32, digest)).fetchone()
                    if row and isinstance(row[0], bytes) and 0 < len(row[0]) <= length and max(row[0]) < length:
                        return list(row[0])
                else:
                    db.execute('PRAGMA max_page_count=32')
                    db.execute('CREATE TABLE IF NOT EXISTS sig(slot INTEGER PRIMARY KEY, id BLOB, indices BLOB)')
                    db.execute('INSERT OR REPLACE INTO sig VALUES(?,?,?)', (digest[0] % 32, digest, bytes(value)))
                    db.commit()
            finally:
                db.close()
        except (OSError, ValueError, sqlite3.Error):
            pass
        return None

    def load(self, section, key, dtype='json', default=None, *, min_ver=None):
        # The full yt-dlp version is part of the digest. min_ver still applies.
        if min_ver:
            from yt_dlp.utils import version_tuple
            if version_tuple(self.version) < version_tuple(min_ver):
                return default
        data = self._access(section, key) if dtype == 'json' else None
        return default if data is None else data

    def store(self, section, key, data, dtype='json'):
        if dtype == 'json' and data is not None:
            self._access(section, key, data)


class TubeLivianoWorkerIE(InfoExtractor):
    IE_NAME = 'tubeliviano:worker'
    _VALID_URL = r'tubeliviano:worker$'

    def _real_extract(self, url):
        sys.stdout.buffer.write(b'TLW1 READY\n')
        sys.stdout.buffer.flush()
        ydl = self._downloader
        original_cache = ydl.cache
        idle_seconds = IDLE_SECONDS
        while True:
            result = queue.Queue(maxsize=1)
            reader = threading.Thread(target=read_one, args=(result,), daemon=True)
            reader.start()
            try:
                line = result.get(timeout=idle_seconds)
            except queue.Empty:
                # A daemon may be blocked in stdin. Exit only the Python child;
                # the unmodified one-file parent performs its normal cleanup.
                os._exit(0)
            reader.join()
            if not line:
                break
            operation = None
            try:
                if isinstance(line, Exception):
                    raise line
                if len(line) > MAX_REQUEST or not line.endswith(b'\n'):
                    raise ValueError('peticion demasiado larga')
                request = json.loads(line.decode('utf-8'))
                operation = request.get('op')
                retain = request.get('retain', 0)
                if type(retain) is not int or not 0 <= retain <= 60:
                    raise ValueError('retención inválida')
                idle_seconds = max(IDLE_SECONDS, retain + 3)
                ydl.cache = (SignatureCache(os.path.join(os.getcwd(), 'cache'))
                             if request.get('sigcache') is True else original_cache)
                if operation == 'close':
                    break
                source = request.get('input')
                if not isinstance(source, str) or not source or '\0' in source:
                    raise ValueError('consulta o enlace invalido')
                if operation == 'search':
                    limit = request.get('limit')
                    if limit not in (6, 12) or len(source) > 2048:
                        raise ValueError('limite de busqueda invalido')
                    ydl.params['extract_flat'] = 'in_playlist'
                    info = ydl.extract_info('ytsearch%d:%s' % (limit, source), download=False)
                    entries = itertools.islice(info.get('entries') or [], limit)
                    payload = ''.join(json.dumps({key: item.get(key) for key in
                        ('id', 'title', 'channel', 'uploader', 'duration')},
                        ensure_ascii=True, separators=(',', ':')) + '\n'
                        for item in entries if item)
                elif operation == 'resolve':
                    height = request.get('height')
                    if height not in (144, 240, 360) or len(source) > 8192 or not source.startswith(('https://', 'http://')):
                        raise ValueError('perfil o enlace HTTP invalido')
                    selector = (
                        'best[height<=%d][fps<=30][vcodec^=avc1][acodec^=mp4a]/'
                        'bestvideo[height<=%d][fps<=30][vcodec^=avc1]+bestaudio[acodec^=mp4a]'
                    ) % (height, height)
                    ydl.params['extract_flat'] = False
                    ydl.params['check_formats'] = request.get('fallback') is True
                    ydl.params['format'] = selector
                    # YoutubeDL compiles its selector at construction time.
                    # Changing params alone would silently use its HD default.
                    ydl.format_selector = ydl.build_format_selector(selector)
                    info = ydl.extract_info(source, download=False)
                    formats = info.get('requested_formats') or [info]
                    urls = [item['url'] for item in formats]
                    if not 1 <= len(urls) <= 2 or any(not isinstance(item, str) or
                            not item.startswith(('http://', 'https://')) or len(item) >= 16384 or
                            any(ord(c) <= 32 or ord(c) == 127 for c in item) for item in urls):
                        raise ValueError('el motor no devolvio uno o dos streams HTTP validos')
                    payload = ''.join(item + '\n' for item in urls)
                else:
                    raise ValueError('operacion invalida')
                frame('OK', payload)
            except Exception as error:
                frame('ERROR', str(error)[:1800])
                break
            if operation == 'resolve' and not retain:
                break
        return self.playlist_result([], playlist_id='tubeliviano-worker')
