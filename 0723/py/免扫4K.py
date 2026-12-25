# -*- coding: utf-8 -*-
"""
免扫4K.py — 22 站聚合 · 五免登引擎

结构：HTTP 层(urllib,零硬依赖) → 免登引擎(UC/夸克/小飞机/蓝奏/移动云盘)
     → 站点适配器(22站) → Spider(胶囊/全站搜索/详情展开/播放)
胶囊 = 玩偶/木偶/多多/欧歌/二小/虎斑/快映/花卷/卡卡/即刻/指南/双星/
       爱盼/觅盘/趣盘/盘搜/盘搜2/盘搜3/大盘搜/皮搜/小云搜/花园
搜索一次搜全部站，结果角标带站名；详情展开免登线路，播放现取直链。
影探4K层同原版：详情合并影探4K线+网盘补位，测速排序、预热换链、播放缓存。
夸克游客直链单连接限速，默认走本地并发代理抗限速，失败回退裸直链。
ext 可选：{"uc_cookie":"","quark_cookie":"","accel":0}，accel=0 关代理。
"""
import base64
import gzip
import html as _html
import http.cookiejar
import json
import os
import re
import threading
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait, as_completed
import difflib
from urllib.parse import quote, unquote, urlencode

sys.path.append('..')
try:
    from base.spider import Spider as _Base
except Exception:
    class _Base:
        def init(self, extend=""):
            pass

MOBILE_UA = ("Mozilla/5.0 (Linux; Android 11; M2007J3SC Build/RKQ1.200826.002; wv) "
             "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/77.0.3865.120 "
             "MQQBrowser/6.2 TBS/045714 Mobile Safari/537.36")
PC_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
         "uc-cloud-drive/2.5.20 Chrome/100.0.4896.160 Electron/18.3.5.4-b478491100 "
         "Safari/537.36 Channel/pckk_other_ch")
TV_UA = ("Mozilla/5.0 (Linux; U; Android 12; zh-cn; V2238A Build/V417IR) "
         "AppleWebKit/533.1 (KHTML, like Gecko) Mobile Safari/533.1")
DART_UA = "Dart/2.19(dart:io)"
VIDEO_EXT = ('.mp4', '.mkv', '.ts', '.iso', '.rmvb', '.avi', '.mov', '.mpeg', '.mpg',
             '.wmv', '.3gp', '.asf', '.m4v', '.flv', '.vob', '.strm', '.tp', '.f4v',
             '.webm', '.m2ts', '.ogv')

def _is_video_name(name):
    return str(name or "").lower().endswith(VIDEO_EXT)

PAN_RES = [
    ("UC", re.compile(r"https?://drive\.uc\.cn/s/[0-9a-zA-Z]+(?:\?pwd=\w+)?")),
    ("夸克", re.compile(r"https?://pan\.quark\.cn/s/[0-9a-zA-Z]+(?:\?pwd=\w+)?")),
    ("百度", re.compile(r"https?://pan\.baidu\.com/s/[0-9a-zA-Z_\-]+(?:\?pwd=\w+)?")),
    ("迅雷", re.compile(r"https?://pan\.xunlei\.com/s/[\w\-]+")),
    ("天翼", re.compile(r"https?://cloud\.189\.cn/(?:t/|web/share\?code=)[\w]+")),
    ("阿里", re.compile(r"https?://(?:www\.)?(?:aliyundrive|alipan)\.com/s/[\w]+")),
    ("移动", re.compile(r"https?://caiyun\.139\.com/[\w/]+")),
    ("小飞机", re.compile(r"https?://share\.feijipan\.com/s/[A-Za-z0-9]+")),
    ("蓝奏", re.compile(r"https?://[a-z0-9.\-]*lanzou[a-z]*\.(?:com|net|org|cn)/[^\s\"'<>]+")),
    ("移动云盘", re.compile(r"https?://yun\.139\.com/shareweb/#?/?w?/i/[A-Za-z0-9]+")),
]
FREE_KINDS = ("UC", "夸克", "小飞机", "蓝奏", "移动云盘")

# ---------------- HTTP 层：urllib 会话（requests 兼容子集） ----------------
class _Resp:
    def __init__(self, status, headers, body, url=""):
        self.status_code = status
        self.headers = headers or {}
        self.content = body or b""
        self.url = url
        self.encoding = "utf-8"

    @property
    def text(self):
        return self.content.decode(self.encoding or "utf-8", "ignore")

    def json(self):
        return json.loads(self.text)

    def iter_content(self, n=32768):
        for i in range(0, len(self.content), n):
            yield self.content[i:i + n]

    def close(self):
        pass

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

class _Session:
    """带 cookie 的 urllib 会话；接口对齐 requests 的 get/post/head 子集。"""

    def __init__(self):
        self.headers = {}
        self.cookies = http.cookiejar.CookieJar()
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookies))
        self._opener_nr = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cookies), _NoRedirect())

    def _req(self, method, url, headers=None, params=None, data=None, json_body=None,
             timeout=10, allow_redirects=True, stream=False):
        if isinstance(timeout, (tuple, list)):
            timeout = timeout[-1]
        if params:
            url += ("&" if "?" in url else "?") + urlencode(params, doseq=True)
        h = dict(self.headers)
        h.update(headers or {})
        body = None
        if json_body is not None:
            body = json.dumps(json_body).encode()
            h.setdefault("Content-Type", "application/json; charset=utf-8")
        elif data is not None:
            if isinstance(data, dict):
                body = urlencode(data).encode()
                h.setdefault("Content-Type", "application/x-www-form-urlencoded")
            elif isinstance(data, str):
                body = data.encode()
            else:
                body = data
        h.setdefault("Accept-Encoding", "gzip")
        req = urllib.request.Request(url, data=body, headers=h, method=method)
        opener = self._opener if allow_redirects else self._opener_nr
        try:
            with opener.open(req, timeout=timeout) as r:
                raw = r.read()
                status, hdrs, final = r.status, dict(r.headers.items()), r.geturl()
        except urllib.error.HTTPError as e:
            raw = e.read() if e.fp else b""
            status, hdrs, final = e.code, dict(e.headers.items()) if e.headers else {}, url
        if (hdrs.get("Content-Encoding") or hdrs.get("content-encoding") or "") == "gzip" and raw:
            try:
                raw = gzip.decompress(raw)
            except Exception:
                pass
        return _Resp(status, hdrs, raw, final)

    def get(self, url, **kw):
        return self._req("GET", url, **kw)

    def post(self, url, json=None, **kw):
        return self._req("POST", url, json_body=json, **kw)

    def head(self, url, **kw):
        kw.setdefault("allow_redirects", True)
        return self._req("HEAD", url, **kw)

class _RequestsShim:
    Session = _Session

    def get(self, url, **kw):
        return _Session().get(url, **kw)

    def post(self, url, **kw):
        return _Session().post(url, **kw)

try:
    import requests  # 有则用真 requests（连接池/重试更稳）
except Exception:
    requests = _RequestsShim()

try:
    from bs4 import BeautifulSoup
except Exception:
    BeautifulSoup = None

def make_session(ua=MOBILE_UA):
    s = requests.Session()
    try:
        s.headers.update({"User-Agent": ua})
    except Exception:
        pass
    return s

def http_get(session, url, timeout=8, headers=None, binary=False):
    r = session.get(url, timeout=timeout, headers=headers or {})
    r.encoding = "utf-8"
    return r.content if binary else r.text

def _strip_tags(s):
    return _html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()

def _attr(tag, name):
    q = chr(34) + chr(39)
    m = re.search(re.escape(name) + r"\s*=\s*[" + q + r"]([^" + q + r"]*)[" + q + "]", tag or "", re.I)
    return _html.unescape(m.group(1)) if m else ""

# ---------------- 免登引擎：UC / 夸克 ----------------
class UCDrive:
    PC_API = "https://pc-api.uc.cn/1/clouddrive"
    OPEN_API = "https://open-api-drive.uc.cn"
    SHARE_RE = re.compile(r"https?://drive\.uc\.cn/s/([0-9a-zA-Z]+)(?:\?pwd=(\w+))?")

    def __init__(self, cookie=""):
        self.cookie = cookie
        self._stoken_cache = {}
        self._machine_code = None

    def _headers_common(self):
        return {"Referer": "https://drive.uc.cn", "Cookie": self.cookie or "", "User-Agent": PC_UA}

    def _headers_anon(self):
        return {"User-Agent": PC_UA, "Accept-Encoding": "identity", "Referer": "https://drive.uc.cn"}

    def _post_json(self, url, body, headers=None, timeout=20):
        hdrs = {"User-Agent": PC_UA, "Content-Type": "application/json; charset=utf-8"}
        if headers:
            hdrs.update(headers)
        resp = requests.post(url, json=body, headers=hdrs, timeout=timeout)
        resp.encoding = "utf-8"
        return resp.text

    def share_token(self, pwd_id, passcode=""):
        url = f"{self.PC_API}/share/sharepage/token?__t={int(time.time() * 1000)}"
        body = {"pwd_id": pwd_id, "passcode": passcode or ""}
        text = self._post_json(url, body, self._headers_common())
        data = json.loads(text)
        stoken = (data.get("data") or {}).get("stoken", "")
        if stoken:
            self._stoken_cache[pwd_id] = stoken
        return data, stoken

    def _get_stoken(self, pwd_id, passcode=""):
        if pwd_id in self._stoken_cache:
            return self._stoken_cache[pwd_id]
        _, stoken = self.share_token(pwd_id, passcode)
        return stoken

    def list_videos(self, share_url, passcode="", limit=0):
        m = self.SHARE_RE.search(share_url or "")
        if not m:
            return []
        pwd_id, url_pwd = m.group(1), m.group(2)
        pc = passcode or url_pwd or ""
        try:
            stoken = self._get_stoken(pwd_id, pc)
        except Exception:
            return []
        if not stoken:
            return []
        out = []
        self._walk(pwd_id, stoken, "0", out, depth=0, limit=limit)
        return out

    def _walk(self, pwd_id, stoken, pdir_fid, out, depth, limit=0):
        if depth > 12 or (limit and len(out) >= limit):
            return
        page = 1
        while True:
            url = (f"{self.PC_API}/share/sharepage/detail?pr=UCBrowser&fr=pc"
                   f"&pwd_id={pwd_id}&stoken={quote(stoken)}&pdir_fid={pdir_fid}"
                   f"&force=0&_page={page}&_size=50&_sort=file_type:asc,file_name:asc")
            r = requests.get(url, headers=self._headers_common(), timeout=10)
            r.encoding = "utf-8"
            data = r.json()
            items = (data.get("data") or {}).get("list") or []
            if not items:
                break
            for it in items:
                if it.get("dir"):
                    self._walk(pwd_id, stoken, it.get("fid", "0"), out, depth + 1, limit)
                elif it.get("file") and (it.get("category") in (1, 2)
                                         or _is_video_name(it.get("file_name"))):
                    out.append({"fid": it.get("fid", ""),
                                "file_name": it.get("file_name", "未命名"),
                                "size": it.get("size", 0),
                                "share_fid_token": it.get("share_fid_token", ""),
                                "pwd_id": pwd_id, "stoken": stoken})
                if limit and len(out) >= limit:
                    return
            if len(items) < 50:
                break
            page += 1

    def download_url_anon(self, pwd_id, fid, fid_token):
        try:
            stoken = self._get_stoken(pwd_id) or ""
        except Exception:
            stoken = ""
        body = {"fids": [fid], "fids_token": [fid_token], "pwd_id": pwd_id,
                "stoken": stoken, "speedup_session": ""}
        url = f"{self.PC_API}/file/download?pr=UCBrowser&fr=wechat"
        text = self._post_json(url, body, self._headers_anon())
        data = json.loads(text)
        arr = data.get("data") or []
        if not arr:
            return ""
        return arr[0].get("download_url", "") or ""

    def play_anonymous(self, pwd_id, fid, fid_token):
        dl = self.download_url_anon(pwd_id, fid, fid_token)
        if not dl:
            return {"parse": 0, "url": "", "header": self._headers_anon()}
        return {"parse": 0, "url": dl,
                "header": {"User-Agent": PC_UA, "Accept-Encoding": "identity", "Referer": dl + "\\"}}

    def stream_alive(self, dl, timeout=6):
        if not dl:
            return False
        try:
            r = requests.get(dl, headers={"User-Agent": PC_UA, "Accept-Encoding": "identity",
                                          "Referer": dl + "\\", "Range": "bytes=0-0"},
                             stream=True, timeout=timeout)
            ok = r.status_code in (200, 206)
            r.close()
            return ok
        except Exception:
            return False

class QuarkDrive:
    PC_API = "https://drive-pc.quark.cn/1/clouddrive"
    SHARE_RE = re.compile(r"https?://pan\.quark\.cn/s/([0-9a-zA-Z]+)(?:\?pwd=(\w+))?")
    DL_PR = "pc"

    def __init__(self, cookie=""):
        self.cookie = cookie
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": PC_UA})
        self._stoken_cache = {}

    def _headers(self):
        h = {"Referer": "https://pan.quark.cn", "User-Agent": PC_UA}
        if self.cookie:
            h["Cookie"] = self.cookie
        return h

    def cookie_header(self):
        parts = []
        ck = getattr(self.session, "cookies", None)
        try:
            if isinstance(ck, dict):
                parts += ["%s=%s" % (k, v) for k, v in ck.items()]
            else:
                for c in ck:
                    parts.append("%s=%s" % (c.name, c.value))
        except Exception:
            pass
        if self.cookie:
            parts.append(self.cookie)
        return "; ".join(parts)

    def _post_json(self, url, body, headers=None, timeout=20):
        hdrs = {"User-Agent": PC_UA, "Content-Type": "application/json; charset=utf-8"}
        if headers:
            hdrs.update(headers)
        resp = self.session.post(url, json=body, headers=hdrs, timeout=timeout)
        resp.encoding = "utf-8"
        return resp.text

    def share_token(self, pwd_id, passcode=""):
        url = f"{self.PC_API}/share/sharepage/token?__t={int(time.time() * 1000)}"
        body = {"pwd_id": pwd_id, "passcode": passcode or ""}
        try:
            text = self._post_json(url, body, self._headers())
            data = json.loads(text)
        except Exception:
            return {}, ""
        stoken = (data.get("data") or {}).get("stoken", "")
        if stoken:
            self._stoken_cache[pwd_id] = stoken
        return data, stoken

    def _get_stoken(self, pwd_id, passcode=""):
        if pwd_id in self._stoken_cache:
            return self._stoken_cache[pwd_id]
        _, stoken = self.share_token(pwd_id, passcode)
        return stoken

    def list_videos(self, share_url, passcode="", limit=0):
        m = self.SHARE_RE.search(share_url or "")
        if not m:
            return []
        pwd_id, url_pwd = m.group(1), m.group(2)
        pc = passcode or url_pwd or ""
        try:
            stoken = self._get_stoken(pwd_id, pc)
        except Exception:
            return []
        if not stoken:
            return []
        out = []
        self._walk(pwd_id, stoken, "0", out, depth=0, limit=limit)
        return out

    def _walk(self, pwd_id, stoken, pdir_fid, out, depth, limit=0):
        if depth > 12 or (limit and len(out) >= limit):
            return
        page = 1
        while True:
            url = (f"{self.PC_API}/share/sharepage/detail?pr=ucpro&fr=pc"
                   f"&pwd_id={pwd_id}&stoken={quote(stoken)}&pdir_fid={pdir_fid}"
                   f"&force=0&_page={page}&_size=50&_sort=file_type:asc,file_name:asc")
            try:
                r = self.session.get(url, headers=self._headers(), timeout=10)
                r.encoding = "utf-8"
                data = r.json()
            except Exception:
                break
            items = (data.get("data") or {}).get("list") or []
            if not items:
                break
            for it in items:
                if it.get("dir"):
                    self._walk(pwd_id, stoken, it.get("fid", "0"), out, depth + 1, limit)
                elif it.get("file") and (it.get("category") in (1, 2)
                                         or _is_video_name(it.get("file_name"))):
                    out.append({"fid": it.get("fid", ""),
                                "file_name": it.get("file_name", "未命名"),
                                "size": it.get("size", 0),
                                "share_fid_token": it.get("share_fid_token", ""),
                                "pwd_id": pwd_id, "stoken": stoken})
                if limit and len(out) >= limit:
                    return
            if len(items) < 50:
                break
            page += 1

    def _warm_session(self, pwd_id, stoken):
        names = set()
        ck = getattr(self.session, "cookies", None)
        try:
            if isinstance(ck, dict):
                names = set(ck.keys())
            else:
                names = {c.name for c in ck}
        except Exception:
            pass
        if "__pugs" in names:
            return
        try:
            self._walk(pwd_id, stoken, "0", [], depth=0, limit=1)
        except Exception:
            pass

    def download_info(self, pwd_id, fid, fid_token):
        try:
            stoken = self._get_stoken(pwd_id) or ""
        except Exception:
            stoken = ""
        anonymous = not self.cookie
        if not anonymous:
            self._warm_session(pwd_id, stoken)
        body = {"fids": [fid], "fids_token": [fid_token], "pwd_id": pwd_id,
                "stoken": stoken, "speedup_session": ""}
        fr = "wechat" if anonymous else "pc"
        url = f"{self.PC_API}/file/download?pr={self.DL_PR}&fr={fr}"
        try:
            if anonymous:
                hdrs = self._headers()
                hdrs["Content-Type"] = "application/json; charset=utf-8"
                resp = requests.post(url, json=body, headers=hdrs, timeout=20)
                resp.encoding = "utf-8"
                text = resp.text
            else:
                text = self._post_json(url, body, self._headers())
            data = json.loads(text)
        except Exception:
            return {}
        arr = data.get("data") or []
        if not arr:
            return {}
        it = arr[0]
        return {"url": it.get("download_url", "") or "",
                "size": int(it.get("size") or 0),
                "name": it.get("file_name", "")}

    def download_url_anon(self, pwd_id, fid, fid_token):
        return self.download_info(pwd_id, fid, fid_token).get("url", "") or ""

    def play_anonymous(self, pwd_id, fid, fid_token):
        dl = self.download_url_anon(pwd_id, fid, fid_token)
        if not dl:
            return {"parse": 0, "url": "", "header": self._headers()}
        h = {"User-Agent": PC_UA, "Accept-Encoding": "identity", "Referer": "https://pan.quark.cn"}
        if self.cookie:
            ck = self.cookie_header()
            if ck:
                h["Cookie"] = ck
        return {"parse": 0, "url": dl, "header": h}

    def stream_alive(self, dl, timeout=6):
        if not dl:
            return False
        h = {"User-Agent": PC_UA, "Accept-Encoding": "identity",
             "Referer": "https://pan.quark.cn", "Range": "bytes=0-0"}
        if self.cookie:
            ck = self.cookie_header()
            if ck:
                h["Cookie"] = ck
        try:
            try:
                getter = self.session if self.cookie else requests
                r = getter.get(dl, headers=h, stream=True, timeout=timeout)
            except TypeError:
                r = getter.get(dl, headers=h, timeout=timeout)
            ok = r.status_code in (200, 206)
            try:
                r.close()
            except Exception:
                pass
            return ok
        except Exception:
            return False

# ---------------------------------------------------------------------------
# 本地并发流代理（夸克游客直链"单连接限速"的正解）
#
# ★ 实测依据（2026-11-10，同机同网络、同一沙箱出口）：
#   - 对照：阿里 OSS 公网文件 8.0MB/s、华为镜像 9.0MB/s、腾讯镜像 9.4MB/s
#   - 夸克直链单连接恒定 0.10MB/s（≈800Kbps），换 UA / 换 host / 改 sp / 免 Range 全都一样
#   - 夸克 1/4/8/16 并发 => 0.10 / 0.38 / 0.76 / 1.49 MB/s（线性叠加）
#   ⇒ 结论：夸克是【单连接】限速（游客非会员策略），多连接即可绕过；
#     这和"UC 那种速度"的差距不在网络，而在 UC 给的是转码流、夸克只给原片。
# ★ 架构对齐 jar 的本地服务：jar 也有 ?do=ali&type=video&site=quark&...&thread=%d&chunksize=%d&url=%s
# ★ 播放器访问 http://127.0.0.1:<port>/s/<sid>，代理用 N 条独立连接并发拉同一段、按序喂给播放器，
#   支持 Range / Content-Range（ExoPlayer 会带 Range）。
# ★ 匿名夸克默认自动启用；任何一步失败都回退裸直链。
# ---------------------------------------------------------------------------
class LocalStreamProxy:
    _inst = None

    @classmethod
    def instance(cls):
        if cls._inst is None:
            cls._inst = cls()
        return cls._inst

    def __init__(self):
        self._srv = None
        self._port = 0
        self._items = {}
        self._seq = 0
        self._lock = threading.Lock()
        self.thread = 96        # 新版调度器两部原盘多轮实测：96 比48快，128无稳定增益；可由 ext 覆盖
        self.block = 65536      # 小块降低顺序输出的队头等待；大块实测首开和卡顿反而更严重
        self.readahead = 8      # 预读窗口 = 线程数 × 8 块；96线程时约48MiB，吸收持续供流波动
        self.hedge_after = 1.5  # 最靠前的慢块超过 1.5 秒仍未完成，就由空闲连接补拉同一块
        self.max_rescue = 4     # 最多 4 个补拉请求同时进行；先到先用，避免慢连接拖住整条流
        self.cache = 64 * 1024 * 1024  # 跨 Range 请求保留未消费预读块；已写给播放器的块立即释放

    # ---------- 服务端 ----------
    def _ensure_server(self):
        if self._srv is not None:
            return True
        try:
            import http.server as _hs
            import socketserver as _ss
            outer = self

            class _Handler(_hs.BaseHTTPRequestHandler):
                protocol_version = "HTTP/1.1"

                def log_message(self, *a):
                    pass

                def do_HEAD(self):
                    self.do_GET()

                def do_GET(self):
                    outer._handle(self)

            class _Server(_ss.ThreadingMixIn, _hs.HTTPServer):
                daemon_threads = True
                allow_reuse_address = True

            self._srv = _Server(("127.0.0.1", 0), _Handler)
            self._port = self._srv.server_address[1]
            threading.Thread(target=self._srv.serve_forever,
                             kwargs={"poll_interval": 0.3}, daemon=True).start()
            return True
        except Exception:
            self._srv = None
            return False

    def base_url(self):
        return "http://127.0.0.1:%d" % self._port

    def register(self, url, headers=None, size=0, refresh=None):
        """refresh：可选回调 () -> (new_url, new_headers)；夸克匿名会话 cookie 会过期（CDN 412），
        拉块失败时靠它换一条新直链续命"""
        if not url or not self._ensure_server():
            return ""
        with self._lock:
            self._seq += 1
            sid = "%08x" % ((self._seq * 2654435761) & 0xFFFFFFFF)
            self._items[sid] = {"url": url, "headers": dict(headers or {}),
                                "size": int(size or 0), "refresh": refresh}
            if len(self._items) > 96:      # 只保留最近的，防长时间运行内存涨
                for k in list(self._items.keys())[:48]:
                    self._items.pop(k, None)
        return sid

    def _total_size(self, it):
        """上游总长：从 Range: bytes=0-0 的 Content-Range 里取"""
        if it.get("size"):
            return it["size"]
        try:
            h = dict(it["headers"])
            h["Range"] = "bytes=0-0"
            r = requests.get(it["url"], headers=h, stream=True, timeout=(8, 12))
            m = re.search(r"/(\d+)\s*$", r.headers.get("Content-Range") or "")
            if m:
                it["size"] = int(m.group(1))
            ct = r.headers.get("Content-Type")
            if ct:
                it["ctype"] = ct
            try:
                r.close()
            except Exception:
                pass
        except Exception:
            pass
        return it.get("size") or 0

    @staticmethod
    def _parse_range(hdr, total):
        start, end = 0, (total - 1 if total else 0)
        if hdr:
            m = re.search(r"bytes=(\d*)-(\d*)", hdr)
            if m:
                s, e = m.group(1), m.group(2)
                if s == "" and e:
                    n = int(e)
                    start = max(0, total - n)
                    end = total - 1
                else:
                    start = int(s or 0)
                    end = int(e) if e else (total - 1 if total else start)
        if total and end >= total:
            end = total - 1
        if end < start:
            end = start
        return start, end

    # ---------- 上游拉流 ----------
    def _maybe_refresh(self, it):
        """直链/cookie 失效时调用 refresh 回调换新的。并发拉块线程共用一把锁：
        一个线程刷新期间其余线程等它刷完直接用新链，避免 96 个线程同时回源刷新"""
        if not it.get("refresh"):
            return False
        lock = it.setdefault("_rlock", threading.Lock())
        with lock:
            if time.time() - it.get("_refreshed_at", 0) < 15:   # 刚刷新过（或别的线程刚试过）
                return bool(it.get("url"))
            it["_refreshed_at"] = time.time()
            try:
                url, headers = it["refresh"]() or ("", {})
                if url:
                    it["url"] = url
                    it["headers"] = dict(headers or {})
                    return True
            except Exception:
                pass
            return False

    def _fetch_block(self, sess, it, start, end):
        """精确拉取一个 Range 块；短读重拉，错位响应和错误页绝不写入视频。
        401/403/410/412 才刷新直链；429/503 做有界退避，避免几十条连接同时刷新重试。"""
        sh = int(it.get("shift") or 0)      # PNG 伪装头：上游取流整体右移 sh 字节
        want = end - start + 1
        expected = start + sh
        for attempt in range(3):
            try:
                h = dict(it["headers"])
                h["Range"] = "bytes=%d-%d" % (expected, end + sh)
                r = sess.get(it["url"], headers=h, stream=True, timeout=(10, 30))
                status = r.status_code
                if status in (429, 503):
                    try:
                        retry_after = int(r.headers.get("Retry-After") or 0)
                    except Exception:
                        retry_after = 0
                    try:
                        r.close()
                    except Exception:
                        pass
                    if attempt < 2:
                        time.sleep(min(5.0, max(0.5 * (attempt + 1), retry_after)))
                        continue
                    return b""
                if status != 206:
                    try:
                        r.close()
                    except Exception:
                        pass
                    if status in (401, 403, 410, 412) and self._maybe_refresh(it):
                        continue
                    return b""
                # 必须确认服务端确实从请求偏移开始返回；200 全文件或错误 Content-Range
                # 若直接写出，会造成 MKV/MP4 字节错位，表面能起播但后续必然损坏。
                cr = r.headers.get("Content-Range") or ""
                match = re.match(r"bytes\s+(\d+)-(\d+)/(\d+|\*)", cr, re.I)
                if not match or int(match.group(1)) != expected:
                    try:
                        r.close()
                    except Exception:
                        pass
                    return b""
                buf, got = [], 0
                for c in r.iter_content(65536):
                    if not c:
                        continue
                    buf.append(c)
                    got += len(c)
                    if got >= want:
                        break
                try:
                    r.close()
                except Exception:
                    pass
                if got >= want:
                    return b"".join(buf)[:want]
            except Exception:
                pass
        return b""

    def _sniff(self, it):
        """拉文件头 512 字节嗅探【真实】格式，结果缓存进 item。
        ★ 分享文件扩展名完全不可信（实测一个 29 集分享里同时存在：
          .mkv→MP4、.mp4/.mp3→MKV，以及 PNG 伪装头+MP4 和 PNG 伪装头+MKV 两种防和谐文件）；
          伪装头不剥掉，播放器按错位字节解封装，51 分钟的视频只显示 15 秒。
        产出 it["shift"]（上游取流右移字节数）和 it["ctype"]（真实 Content-Type）"""
        if "_sniffed" in it:
            return
        it["_sniffed"] = True
        head = b""
        try:
            head = self._fetch_range(it, 0, 511) or b""
        except Exception:
            pass
        it["shift"], it["ctype"] = self._sniff_head(head, it.get("url") or "")

    @staticmethod
    def _sniff_head(head, url):
        """在文件头前 48 字节内定位真实容器签名（伪装头会顶掉 offset 0），
        返回 (shift, ctype)：shift = 伪装头长度；靠前出现的签名优先"""
        shift, ctype = 0, ""
        if head:
            i = head.find(b"\x1a\x45\xdf\xa3", 0, 48)          # EBML → MKV
            j = head.find(b"ftyp", 0, 48)                     # MP4 box 类型（前 4 字节是 box size）
            if j >= 4 and not (8 <= int.from_bytes(head[j - 4:j], "big") <= 64):
                j = -1                                        # 伪 ftyp（box size 不合理）
            if i >= 0 and (j < 4 or i <= j - 4):
                shift, ctype = i, "video/x-matroska"
            elif j >= 4:
                shift = j - 4
                ctype = "video/quicktime" if head[j + 4:j + 6] == b"qt" else "video/mp4"
            elif head[:3] == b"FLV":
                ctype = "video/x-flv"
            elif len(head) >= 377 and head[0] == 0x47 and head[188] == 0x47 and head[376] == 0x47:
                ctype = "video/mp2t"
            elif head[:3] == b"ID3" or head[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
                ctype = "audio/mpeg"
        if not ctype:
            ctype = LocalStreamProxy._ext_mime(url)
        return shift, ctype

    @staticmethod
    def _ext_mime(url):
        """扩展名兜底（仅在 magic 嗅不出来时用）"""
        ext = os.path.splitext((url or "").split("?")[0].lower())[1]
        return {".mp4": "video/mp4", ".mkv": "video/x-matroska", ".flv": "video/x-flv",
                ".ts": "video/mp2t", ".m3u8": "application/vnd.apple.mpegurl",
                ".avi": "video/x-msvideo", ".mov": "video/quicktime"}.get(ext, "video/mp4")

    def _fetch_range(self, it, start, end):
        """单连接拉一段（探测用）"""
        sess = requests.Session()
        try:
            sess.trust_env = bool(os.environ.get("http_proxy") or os.environ.get("HTTP_PROXY"))
        except Exception:
            pass
        try:
            return self._fetch_block(sess, it, start, end)
        finally:
            try:
                sess.close()
            except Exception:
                pass

    @staticmethod
    def _cache_get(it, idx):
        """读取一个全局对齐块；缓存由同一分享文件的所有 Range 请求共享。"""
        lock = it.setdefault("_cache_lock", threading.Lock())
        cache = it.setdefault("_cache", {})
        with lock:
            data = cache.get(idx)
            if data is not None:
                cache.pop(idx, None)
                cache[idx] = data       # 最近使用，LRU 队尾
            return data

    def _cache_put(self, it, idx, data):
        """保存未消费预读块；即使播放器已断开也保留给下一次 Range 请求。"""
        if not data or idx < int(it.get("_played_upto") or 0):
            return             # 迟到的旧请求响应不得把已播放块重新塞回缓存
        lock = it.setdefault("_cache_lock", threading.Lock())
        cache = it.setdefault("_cache", {})
        limit = int(getattr(self, "cache", 64 * 1024 * 1024) or 0)
        if limit < len(data):
            return
        with lock:
            if idx in cache:
                return
            cache[idx] = data
            it["_cache_bytes"] = int(it.get("_cache_bytes") or 0) + len(data)
            while it["_cache_bytes"] > limit and len(cache) > 1:
                oldest = next(iter(cache))  # dict 保持插入顺序，淘汰最久未使用的块
                old = cache.pop(oldest)
                it["_cache_bytes"] -= len(old)

    @staticmethod
    def _cache_drop(it, idx):
        """只有完整写给播放器后才删除；断开时未消费数据仍可复用。"""
        lock = it.setdefault("_cache_lock", threading.Lock())
        cache = it.setdefault("_cache", {})
        with lock:
            data = cache.pop(idx, None)
            if data is not None:
                it["_cache_bytes"] = max(0, int(it.get("_cache_bytes") or 0) - len(data))
                it["_played_upto"] = max(int(it.get("_played_upto") or 0), idx + 1)

    def _pump(self, it, wfile, start, end):
        """共享队列动态取块 + 有序输出 + 慢块补拉 + 跨 Range 请求预读复用。

        所有任务按文件绝对位置对齐到 64KiB 全局块。Exo 播一段就断开时，未消费的
        预读块继续留在该文件的 LRU 缓存里；下一次从任意偏移续播可直接命中，不再重新下载。
        """
        W = max(1, min(int(self.thread or 96), 128))
        B = max(32768, int(self.block or 65536))
        prefetch = W * max(1, min(8, int(getattr(self, "readahead", 8) or 8)))
        hedge_after = max(0.8, float(getattr(self, "hedge_after", 1.5) or 1.5))
        max_rescue = max(1, min(8, int(getattr(self, "max_rescue", 4) or 4)))
        logical_total = max(0, self._total_size(it) - int(it.get("shift") or 0))
        first_block = start // B
        last_block = end // B
        nblocks = last_block - first_block + 1
        if nblocks <= 0 or logical_total <= 0:
            return
        cond = threading.Condition()
        done = {}                   # 当前请求的局部块号 -> 成功/失败
        active = {}                 # 局部块号 -> running / started / retried
        state = {"next": 0, "claim": 0, "stop": False, "client_gone": False,
                 "rescues": 0, "cond": cond}
        # 新 Range 请求到来时停止旧位置的后台预读；已经完成的块仍留在共享缓存。
        pump_lock = it.setdefault("_cache_lock", threading.Lock())
        with pump_lock:
            previous = it.get("_pump_state")
            it["_pump_state"] = state
            played_upto = int(it.get("_played_upto") or 0)
            # MKV/MP4 解封装会自动读文件尾索引再回到前面，并非用户拖动。
            # 回退读取必须重置旧高水位，否则当前新块会被 _cache_put 当成旧块拒收而断流。
            it["_played_upto"] = first_block if first_block < played_upto else played_upto
            cache = it.setdefault("_cache", {})
            for old_idx in [k for k in cache if k < it["_played_upto"]]:
                old = cache.pop(old_idx)
                it["_cache_bytes"] = max(0, int(it.get("_cache_bytes") or 0) - len(old))
        if previous is not None:
            with previous["cond"]:
                previous["stop"] = True
                previous["cond"].notify_all()

        def claim_task():
            """必须在 cond 内调用；返回 (局部块号, 是否补拉)，无任务返回 None。"""
            now = time.monotonic()
            while state["claim"] < nblocks and state["claim"] < state["next"] + prefetch:
                idx = state["claim"]
                state["claim"] += 1
                if self._cache_get(it, first_block + idx) is not None:
                    done[idx] = True
                    continue
                active[idx] = {"running": 1, "started": now, "retried": False}
                return idx, False
            if state["rescues"] < max_rescue:
                candidates = [idx for idx, meta in active.items()
                              if idx >= state["next"] and idx not in done
                              and not meta["retried"]
                              and now - meta["started"] >= hedge_after]
                if candidates:
                    idx = min(candidates)
                    meta = active[idx]
                    meta["retried"] = True
                    meta["running"] += 1
                    state["rescues"] += 1
                    return idx, True
            return None

        def worker():
            sess = None
            try:
                sess = requests.Session()
                sess.trust_env = bool(os.environ.get("http_proxy") or os.environ.get("HTTP_PROXY"))
            except Exception:
                sess = None
            try:
                while True:
                    task = None
                    with cond:
                        while not state["stop"]:
                            task = claim_task()
                            if task is not None:
                                break
                            if not active and (state["claim"] >= nblocks or
                                               (state["client_gone"] and
                                                state["claim"] >= state["next"] + prefetch)):
                                return
                            cond.wait(0.2)
                        if state["stop"] or task is None:
                            return
                    idx, rescued = task
                    global_idx = first_block + idx
                    s = global_idx * B
                    e = min(logical_total - 1, s + B - 1)
                    data = self._fetch_block(sess, it, s, e) if sess is not None else b""
                    if data:
                        self._cache_put(it, global_idx, data)
                    with cond:
                        if rescued:
                            state["rescues"] = max(0, state["rescues"] - 1)
                        meta = active.get(idx)
                        if meta is not None:
                            meta["running"] = max(0, meta["running"] - 1)
                        if idx not in done:
                            if data:
                                done[idx] = True        # 原请求与补拉谁先到就用谁
                                active.pop(idx, None)
                            elif meta is not None and meta["running"] <= 0:
                                done[idx] = False
                                active.pop(idx, None)
                        cond.notify_all()
            finally:
                try:
                    if sess is not None:
                        sess.close()
                except Exception:
                    pass

        for _ in range(min(W, nblocks)):
            threading.Thread(target=worker, daemon=True).start()
        try:
            while True:
                data = None
                with cond:
                    while state["next"] < nblocks and not state["stop"]:
                        data = self._cache_get(it, first_block + state["next"])
                        if data is not None or state["next"] in done:
                            break
                        cond.wait(0.3)
                    if state["stop"] or state["next"] >= nblocks:
                        break
                    idx = state["next"]
                    if data is None:
                        break               # 所有尝试失败，不能写入错位数据
                    state["next"] = idx + 1
                    cond.notify_all()
                global_idx = first_block + idx
                block_start = global_idx * B
                out_start = max(start, block_start)
                out_end = min(end, block_start + len(data) - 1)
                if out_end < out_start:
                    break
                wfile.write(data[out_start - block_start:out_end - block_start + 1])
                wfile.flush()
                self._cache_drop(it, global_idx)
        except Exception:
            pass
        finally:
            with cond:
                if state["next"] >= nblocks:
                    state["stop"] = True
                else:
                    # 播放器断开不等于任务作废：在原地继续补齐当前有界预读窗口，
                    # 供下一次 Range 直接命中；新请求/拖动会由上面的 previous.stop 取消。
                    state["client_gone"] = True
                cond.notify_all()

    # ---------- 请求处理 ----------
    def _handle(self, handler):
        try:
            path = handler.path.split("?")[0].strip("/")
            parts = path.split("/")
            if len(parts) != 2 or parts[0] not in ("s", "probe"):
                handler.send_response(404)
                handler.send_header("Content-Length", "0")
                handler.end_headers()
                return
            mode, sid = parts
            with self._lock:
                it = self._items.get(sid)
            if not it:
                handler.send_response(404)
                handler.send_header("Content-Length", "0")
                handler.end_headers()
                return
            if mode == "probe":      # 连通性自检（只拉 256B，验证上游+代理都通；大了白等起播）
                body = self._fetch_range(it, 0, 255)
                handler.send_response(200 if body else 502)
                handler.send_header("Content-Type", "application/octet-stream")
                handler.send_header("Content-Length", str(len(body)))
                handler.end_headers()
                if body:
                    handler.wfile.write(body)
                return
            self._sniff(it)      # 真实格式 + PNG 伪装头偏移（扩展名不可信）
            total = self._total_size(it) - int(it.get("shift") or 0)
            if total <= 0:
                handler.send_response(502)
                handler.send_header("Content-Length", "0")
                handler.end_headers()
                return
            start, end = self._parse_range(handler.headers.get("Range"), total)
            length = end - start + 1
            has_range = bool(handler.headers.get("Range"))
            handler.send_response(206 if has_range else 200)
            handler.send_header("Content-Type", it.get("ctype") or self._ext_mime(it.get("url") or ""))
            handler.send_header("Accept-Ranges", "bytes")
            handler.send_header("Content-Length", str(length))
            if has_range:
                handler.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, total))
            handler.end_headers()
            self._pump(it, handler.wfile, start, end)
        except Exception:
            try:
                handler.send_response(500)
                handler.send_header("Content-Length", "0")
                handler.end_headers()
            except Exception:
                pass

# ---------------- 免登引擎：小飞机 / 蓝奏 / 移动云盘（含纯Python AES） ----------------
def _xtime(a):
    a <<= 1
    if a & 0x100:
        a = (a ^ 0x11b) & 0xFF
    return a

def _mul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = _xtime(a)
        b >>= 1
    return r

def _expand_key(key):
    nk = len(key) // 4
    nr = nk + 6
    w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
    for i in range(nk, 4 * (nr + 1)):
        t = list(w[i - 1])
        if i % nk == 0:
            t = t[1:] + t[:1]
            t = [_SBOX[x] for x in t]
            t[0] ^= _RCON[i // nk - 1]
        elif nk > 6 and i % nk == 4:
            t = [_SBOX[x] for x in t]
        w.append([w[i - nk][j] ^ t[j] for j in range(4)])
    return w, nr

def _encrypt_block(block, w, nr):
    s = [list(block[i::4]) for i in range(4)]
    for c in range(4):
        for r in range(4):
            s[r][c] ^= w[c][r]
    for rnd in range(1, nr + 1):
        for r in range(4):
            for c in range(4):
                s[r][c] = _SBOX[s[r][c]]
        for r in range(1, 4):
            s[r] = s[r][r:] + s[r][:r]        # 正向 ShiftRows: 左旋 r
        if rnd != nr:
            for c in range(4):
                a = [s[r][c] for r in range(4)]
                s[0][c] = _mul(a[0],2) ^ _mul(a[1],3) ^ a[2] ^ a[3]
                s[1][c] = a[0] ^ _mul(a[1],2) ^ _mul(a[2],3) ^ a[3]
                s[2][c] = a[0] ^ a[1] ^ _mul(a[2],2) ^ _mul(a[3],3)
                s[3][c] = _mul(a[0],3) ^ a[1] ^ a[2] ^ _mul(a[3],2)
        for c in range(4):
            for r in range(4):
                s[r][c] ^= w[4 * rnd + c][r]
    out = bytearray(16)
    for c in range(4):
        for r in range(4):
            out[4 * c + r] = s[r][c]
    return bytes(out)

def _decrypt_block(block, w, nr):
    s = [list(block[i::4]) for i in range(4)]
    for c in range(4):
        for r in range(4):
            s[r][c] ^= w[4 * nr + c][r]
    for rnd in range(nr - 1, -1, -1):
        for r in range(1, 4):
            s[r] = s[r][-r:] + s[r][:-r]
        for r in range(4):
            for c in range(4):
                s[r][c] = _INV_SBOX[s[r][c]]
        for c in range(4):
            for r in range(4):
                s[r][c] ^= w[4 * rnd + c][r]
        if rnd:
            for c in range(4):
                a = [s[r][c] for r in range(4)]
                s[0][c] = _mul(a[0],14) ^ _mul(a[1],11) ^ _mul(a[2],13) ^ _mul(a[3],9)
                s[1][c] = _mul(a[0],9)  ^ _mul(a[1],14) ^ _mul(a[2],11) ^ _mul(a[3],13)
                s[2][c] = _mul(a[0],13) ^ _mul(a[1],9)  ^ _mul(a[2],14) ^ _mul(a[3],11)
                s[3][c] = _mul(a[0],11) ^ _mul(a[1],13) ^ _mul(a[2],9) ^ _mul(a[3],14)
    out = bytearray(16)
    for c in range(4):
        for r in range(4):
            out[4 * c + r] = s[r][c]
    return bytes(out)

class _AESEngine(object):
    MODE_ECB = 1
    MODE_CBC = 2

    def __init__(self, key, mode, iv=None):
        if isinstance(key, str):
            key = key.encode('utf-8')
        self.mode = mode
        self.iv = iv or b'\x00' * 16
        if isinstance(self.iv, str):
            self.iv = self.iv.encode('utf-8')
        self.w, self.nr = _expand_key(key)

    def encrypt(self, data):
        if isinstance(data, str):
            data = data.encode('utf-8')
        if self.mode == _AESEngine.MODE_ECB:
            out = bytearray()
            for i in range(0, len(data), 16):
                out += _encrypt_block(data[i:i + 16], self.w, self.nr)
            return bytes(out)
        out = bytearray()
        prev = self.iv
        for i in range(0, len(data), 16):
            blk = bytes(a ^ b for a, b in zip(data[i:i + 16], prev))
            enc = _encrypt_block(blk, self.w, self.nr)
            out += enc
            prev = enc
        return bytes(out)

    def decrypt(self, data):
        if isinstance(data, str):
            data = data.encode('utf-8')
        if self.mode == _AESEngine.MODE_ECB:
            out = bytearray()
            for i in range(0, len(data), 16):
                out += _decrypt_block(data[i:i + 16], self.w, self.nr)
            return bytes(out)
        out = bytearray()
        prev = self.iv
        for i in range(0, len(data), 16):
            blk = data[i:i + 16]
            dec = _decrypt_block(blk, self.w, self.nr)
            out += bytes(a ^ b for a, b in zip(dec, prev))
            prev = blk
        return bytes(out)

class AES(object):
    MODE_ECB = _AESEngine.MODE_ECB
    MODE_CBC = _AESEngine.MODE_CBC
    block_size = 16

    def __init__(self, key, mode, iv=None):
        self._e = _AESEngine(key, mode, iv)

    @classmethod
    def new(cls, key, mode, iv=None):
        return cls(key, mode, iv)

    def encrypt(self, data):
        return self._e.encrypt(data)

    def decrypt(self, data):
        return self._e.decrypt(data)

try:
    from Crypto.Cipher import AES as AES  # noqa: F811  有 pycryptodome 就用 C 实现（快 10 倍+）
except Exception:
    pass

def _aes_ecb_encrypt_hex(key, text):
    raw = text.encode("utf-8") if isinstance(text, str) else text
    n = 16 - len(raw) % 16
    raw = raw + bytes([n]) * n
    ct = AES.new(key, AES.MODE_ECB).encrypt(raw)
    return ct.hex().upper()

def _aes_cbc_encrypt_b64(key, iv, raw):
    n = 16 - len(raw) % 16
    raw = raw + bytes([n]) * n
    ct = AES.new(key, AES.MODE_CBC, iv).encrypt(raw)
    import base64 as _b64
    return _b64.b64encode(iv + ct).decode()

def _aes_cbc_decrypt_b64(key, text):
    import base64 as _b64
    blob = _b64.b64decode(text.strip())
    pt = AES.new(key, AES.MODE_CBC, blob[:16]).decrypt(blob[16:])
    n = pt[-1]
    if 1 <= n <= 16 and pt[-n:] == bytes([n]) * n:
        pt = pt[:-n]
    return pt.decode("utf-8", "replace")

class FeijipanDrive:
    SHARE_RE = re.compile(r"https?://share\.feijipan\.com/s/([A-Za-z0-9]+)")
    API = "https://api.feijipan.com/"
    KEY = b"dingHao-disk-app"

    _HEADERS = {
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
        "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
                   "image/avif,image/webp,image/apng,*/*;q=0.8"),
        "Accept-Encoding": "gzip, deflate, br, zstd",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "sec-ch-ua": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "same-site",
        "Sec-Fetch-User": "?1",
        "Upgrade-Insecure-Requests": "1",
    }

    def __init__(self):
        self._sess = requests.Session()
        self._sess.trust_env = False
        try:
            self._sess.headers.update(self._HEADERS)
        except Exception:
            pass

    @staticmethod
    def _uuid():
        import random as _r
        import string as _s
        alpha = _s.ascii_letters + _s.digits + "-_"
        return "".join(_r.choice(alpha) for _ in range(20))

    def _common(self, share_id, uuid_=None, code=None):
        import time as _t
        uuid_ = uuid_ or self._uuid()
        p = {"devType": 6, "devModel": "Chrome", "uuid": uuid_,
             "extra": 2, "timestamp": _aes_ecb_encrypt_hex(self.KEY, str(int(_t.time() * 1000)))}
        if share_id:
            p["shareId"] = share_id
        if code:
            p["code"] = code
        p["type"] = 0
        p["offset"] = 1
        p["limit"] = 110
        p["referer"] = ""
        return uuid_, p

    def list_videos(self, share_url, limit=0, code=None, timeout=20):
        m = self.SHARE_RE.search(share_url or "")
        if not m:
            return []
        share_id = m.group(1)
        try:
            uuid_, p = self._common(share_id, code=code)
            url = self.API + "ws/recommend/list?" + "&".join(
                "%s=%s" % (k, quote(str(v), safe="")) for k, v in p.items())
            h = dict(self._HEADERS)
            h["Referer"] = "https://share.feijipan.com/"
            h["Origin"] = "https://share.feijipan.com"
            h["appToken"] = ""
            r = self._sess.post(url, headers=h, timeout=timeout)
            data = r.json()
        except Exception:
            return []
        if not isinstance(data, dict) or str(data.get("status")) not in ("0", "None"):
            return []
        out = []
        for grp in (data.get("list") or []):
            for f in (grp.get("fileList") or []):
                out.append({"file_name": f.get("fileName") or f.get("fileId"),
                            "fid": f.get("fileId"), "size": f.get("fileSize"),
                            "link_id": share_id, "uuid": uuid_})
                if limit and len(out) >= limit:
                    return out
        return out

    def play(self, fid, link_id, uuid_=None, timeout=20):
        import time as _t
        uuid_ = uuid_ or self._uuid()
        ms = int(_t.time() * 1000)
        params = {
            "downloadId": _aes_ecb_encrypt_hex(self.KEY, "%s|" % fid),
            "enable": 1, "devType": 6, "uuid": uuid_,
            "timestamp": _aes_ecb_encrypt_hex(self.KEY, str(ms)),
            "auth": _aes_ecb_encrypt_hex(self.KEY, "%s|%s" % (fid, ms)),
            "shareId": link_id,
        }
        url = self.API + "ws/file/redirect?" + "&".join(
            "%s=%s" % (k, quote(str(v), safe="")) for k, v in params.items())
        h = dict(self._HEADERS)
        h["Referer"] = "https://share.feijipan.com/s/" + str(link_id)
        h["appToken"] = ""
        try:
            r = self._sess.get(url, headers=h, timeout=timeout, allow_redirects=False)
        except Exception:
            return {"parse": 0, "msg": "小飞机直链获取失败"}
        if r.status_code in (301, 302, 303, 307, 308):
            _h1 = getattr(r, "headers", {}) or {}
            loc = _h1.get("Location") or _h1.get("location") or ""
            if loc:
                return {"parse": 0, "url": loc, "header": {"User-Agent": self._HEADERS["User-Agent"]}}
        return {"parse": 0, "msg": "小飞机直链获取失败（分享可能已失效或需登录）"}

_LZ_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.39 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.39")
BROWSER_HEADERS = {
    "User-Agent": _LZ_UA,
    "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
               "image/avif,image/webp,*/*;q=0.8"),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
}

_LZ_ACW_BOX = [6, 28, 34, 31, 33, 18, 30, 23, 9, 8, 19, 38, 17, 24, 0, 5, 32, 21, 10, 22,
            25, 14, 15, 3, 16, 27, 13, 35, 2, 29, 11, 26, 4, 36, 1, 39, 37, 7, 20, 12]
_LZ_ACW_MASK = "3000176000856006061501533003690027800375"

class _LzNoRedirect(__import__("urllib.request", fromlist=["x"]).HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

import http.cookiejar as _hcj
_LZ_JAR = _hcj.CookieJar()

def _lz_mk_opener(follow=True):
    import urllib.request
    ctx = __import__("ssl").create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = __import__("ssl").CERT_NONE
    ops = [urllib.request.HTTPSHandler(context=ctx),
           urllib.request.HTTPCookieProcessor(_LZ_JAR)]
    if not follow:
        ops.append(_LzNoRedirect)
    return urllib.request.build_opener(*ops)

_LZ_OPENER = _lz_mk_opener(True)
_LZ_OPENER_NR = _lz_mk_opener(False)

def _lz_req(url, headers=None, data=None, follow=True, timeout=20):
    import urllib.request, urllib.parse, urllib.error
    h = dict(BROWSER_HEADERS)
    if headers:
        h.update(headers)
    body = None
    if isinstance(data, dict):
        body = urllib.parse.urlencode(data).encode()
        h["Content-Type"] = "application/x-www-form-urlencoded"
    elif isinstance(data, str):
        body = data.encode()
    req = urllib.request.Request(url, headers=h, data=body,
                                 method="POST" if body is not None else "GET")
    op = _LZ_OPENER if follow else _LZ_OPENER_NR
    try:
        r = op.open(req, timeout=timeout)
        st = r.status
        hh = {k.lower(): v for k, v in r.headers.items()}
        bb = r.read()
    except urllib.error.HTTPError as e:
        st = e.code
        hh = {k.lower(): v for k, v in e.headers.items()}
        bb = e.read()
    except Exception as e:
        return -1, {}, ("%s: %s" % (type(e).__name__, e)).encode()
    if bb[:2] == b"\x1f\x8b":
        import zlib
        try:
            bb = zlib.decompressobj(31).decompress(bb)
        except Exception:
            pass
    return st, hh, bb

def _lz_acw(arg1):
    box = bytearray(len(arg1))
    for i, j in enumerate(_LZ_ACW_BOX):
        if len(box) > j:
            box[j] = ord(arg1[i])
    h1 = box.decode("latin-1")
    out = []
    for i in range(0, min(len(h1), len(_LZ_ACW_MASK)) - 1, 2):
        try:
            v1 = int(h1[i:i + 2], 16)
            v2 = int(_LZ_ACW_MASK[i:i + 2], 16)
        except ValueError:
            break
        out.append("%02x" % (v1 ^ v2))
    return "".join(out)

def _lz_get_html(url, referer=None, timeout=20):
    hdr = {}
    if referer:
        hdr["Referer"] = referer
    st, h, b = _lz_req(url, hdr, follow=True, timeout=timeout)
    t = b.decode("utf-8", "replace")
    for _ in range(8):
        m = re.search(r"arg1='([0-9A-Z]+)'", t)
        if not m:
            break
        val = _lz_acw(m.group(1))
        import http.cookiejar
        dom = url.split("/")[2]
        ck = http.cookiejar.Cookie(version=0, name="acw_sc__v2", value=val,
                                   port=None, port_specified=False,
                                   domain=dom, domain_specified=True,
                                   domain_initial_dot=False, path="/",
                                   path_specified=True, secure=False,
                                   expires=None, discard=False, comment=None,
                                   comment_url=None, rest={"HttpOnly": None},
                                   rfc2109=False)
        _LZ_JAR.set_cookie(ck)
        st, h, b = _lz_req(url, hdr, follow=True, timeout=timeout)
        t = b.decode("utf-8", "replace")
    return st, h, t

def _lz_split_share(url):
    url = (url or "").strip()
    m = re.match(r"^(https?://[^/]+)/(.*)$", url)
    if not m:
        raise ValueError("不是蓝奏云链接: %s" % url)
    host = m.group(1)
    path = m.group(2).split("?", 1)[0].split("#", 1)[0].strip("/")
    return host, path

def _lz_first(t, pat, default=None):
    m = re.search(pat, t)
    return m.group(1) if m else default

def _lz_list_files(share_url, pwd=None, timeout=20):
    host, sid = _lz_split_share(share_url)
    root = host + "/"
    st, h, t = _lz_get_html(host + "/" + sid, referer=root, timeout=timeout)
    info = {"host": host, "share_id": sid, "http": st, "files": [], "need_pwd": False}
    if "取消分享" in t or "来晚啦" in t:
        info["err"] = "分享已失效"
        return False, info

    if "filemoreajax.php" in t or "pwdload" in t or "passwddiv" in t:
        vardefs = dict(re.findall(r"var\s+(\w+)\s*=\s*'([^']*)'", t))
        fid = _lz_first(t, r"file=(\d+)")
        uid = _lz_first(t, r"'uid'\s*:\s*'([^']*)'")
        puid = _lz_first(t, r"'puid'\s*:\s*'([^']*)'")
        tvar = _lz_first(t, r"'t'\s*:\s*(\w+)")
        kvar = _lz_first(t, r"'k'\s*:\s*(\w+)")
        ts = vardefs.get(tvar or "", "")
        k = vardefs.get(kvar or "", "")
        name = _lz_first(t, r"var\s+in7q1h\s*=\s*'([^']*)'")
        if not fid:
            info["err"] = "解析提取码页失败（fid 未找到）"
            return False, info
        if pwd is None:
            info["need_pwd"] = True
            info["err"] = "需要提取码"
            info["fname"] = name
            return False, info
        data = {"lx": 2, "fid": fid, "uid": uid or "", "puid": puid or "",
                "pg": 1, "rep": 0, "t": ts or "", "k": k or "",
                "up": 1, "ls": 1, "pwd": pwd}
        st2, h2, b2 = _lz_req("%s/filemoreajax.php?file=%s" % (host, fid),
                           {"Referer": host + "/" + sid, "Origin": host,
                            "X-Requested-With": "XMLHttpRequest",
                            "Accept": "application/json, text/javascript, */*; q=0.01"},
                           data=data, timeout=timeout)
        try:
            j = json.loads(b2.decode("utf-8", "replace"))
        except Exception:
            info["err"] = "filemoreajax 返回非 JSON: %s" % b2[:160].decode("utf-8", "replace")
            return False, info
        info["zt"] = j.get("zt")
        if str(j.get("zt")) == "3":
            info["err"] = "提取码不正确"
            return False, info
        if str(j.get("zt")) not in ("1", "6"):
            info["err"] = "filemoreajax zt=%s info=%s" % (j.get("zt"), j.get("info"))
            return False, info
        files = []
        for it in (j.get("text") or []):
            files.append({"id": it.get("id"), "name": it.get("name_all"),
                          "size": it.get("size"), "time": it.get("time"),
                          "icon": it.get("icon")})
        if not files:
            info["err"] = "没有文件"
            return False, info
        info["files"] = files
        return True, info

    if "<iframe" in t:
        ttl = _lz_first(t, r"<title>(.*?)</title>", "") or ""
        size = _lz_first(t, r"大小\W*([0-9.]+\s*[BKMG]+)", "")
        info["files"] = [{"id": sid, "name": ttl.replace(" - 蓝奏云", "").strip(),
                          "size": size, "time": "", "icon": ""}]
        return True, info

    subs = re.findall(r'(?:folderlink|mbxfolder).+?href="/([^"]+)"', t)
    if subs:
        info["folder"] = True
        info["subs"] = subs
        return True, info

    info["err"] = "未识别的页面结构（len=%d）" % len(t)
    return False, info

def _lz_file_url(host, file_id, timeout=20):
    st, h, t = _lz_get_html("%s/%s" % (host, file_id), referer=host + "/", timeout=timeout)
    m = re.search(r'<iframe[^>]*src="([^"]+)"', t)
    if not m:
        return False, {"err": "文件页没有 iframe", "http": st}
    src = m.group(1)
    st2, h2, t2 = _lz_get_html(host + src, referer="%s/%s" % (host, file_id), timeout=timeout)
    ajaxdata = _lz_first(t2, r"var\s+ajaxdata\s*=\s*'([^']*)'")
    wp_sign = _lz_first(t2, r"var\s+wp_sign\s*=\s*'([^']*)'")
    kdns = _lz_first(t2, r"var\s+kdns\s*=\s*(\d+)", "0")
    d1 = _lz_first(t2, r"var\s+domain1\s*=\s*'([^']*)'")
    d2 = _lz_first(t2, r"var\s+domain2\s*=\s*'([^']*)'")
    if not ajaxdata or not wp_sign:
        return False, {"err": "iframe 页参数缺失", "head": t2[:200]}
    if not d1 and not d2:
        mx = re.search(r"url\s*:\s*'(/ajaxfiles\.php\?file=\d+)'", t2)
        if mx:
            d1 = host + mx.group(1)
    last_err = None
    for dom_ajax in [x for x in (d1, d2) if x]:
        data = {"action": "downprocess", "websignkey": ajaxdata, "signs": ajaxdata,
                "sign": wp_sign, "websign": "", "kd": kdns, "ves": 1}
        st3, h3, b3 = _lz_req(dom_ajax, {"Referer": "%s/%s" % (host, file_id),
                                       "Origin": host,
                                       "X-Requested-With": "XMLHttpRequest",
                                       "Accept": "application/json, text/javascript, */*; q=0.01"},
                           data=data, timeout=timeout)
        try:
            j = json.loads(b3.decode("utf-8", "replace"))
        except Exception:
            last_err = b3[:160].decode("utf-8", "replace")
            continue
        if str(j.get("zt")) != "1":
            last_err = json.dumps(j, ensure_ascii=False)[:200]
            continue
        dom = j.get("dom") or ""
        url = j.get("url") or ""
        dl = "%s/file/%s" % (dom.rstrip("/"), url.lstrip("/"))
        dl_headers = {"Referer": "%s/%s" % (host, file_id),
                      "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"}
        st4, h4, b4 = _lz_req(dl, dl_headers, follow=False, timeout=timeout)
        for _ in range(8):
            m = re.search(r"arg1='([0-9A-Z]+)'", b4.decode("utf-8", "replace"))
            if not m:
                break
            val = _lz_acw(m.group(1))
            import http.cookiejar
            dhost = dl.split("/")[2]
            ck = http.cookiejar.Cookie(version=0, name="acw_sc__v2", value=val,
                                       port=None, port_specified=False,
                                       domain=dhost, domain_specified=True,
                                       domain_initial_dot=False, path="/",
                                       path_specified=True, secure=False,
                                       expires=None, discard=False, comment=None,
                                       comment_url=None, rest={"HttpOnly": None},
                                       rfc2109=False)
            _LZ_JAR.set_cookie(ck)
            st4, h4, b4 = _lz_req(dl, dl_headers, follow=False, timeout=timeout)
        loc = h4.get("location", "")
        if loc:
            return True, {"url": loc, "http": st4}
        t4 = b4.decode("utf-8", "replace")
        if "down_r" in t4 and "ajax.php" in t4:
            mf = re.search(r"'file'\s*:\s*'([^']+)'", t4)
            msig = re.search(r"'sign'\s*:\s*'([^']+)'", t4)
            mel = re.search(r"down_r\((\d+)\)", t4)
            if mf and msig:
                aurl = dl.split("?")[0].rstrip("/") + "/ajax.php"
                st5, h5, b5 = _lz_req(aurl, {"Referer": dl,
                                             "X-Requested-With": "XMLHttpRequest"},
                                      data={"file": mf.group(1),
                                            "el": mel.group(1) if mel else "2",
                                            "sign": msig.group(1)}, timeout=timeout)
                try:
                    j3 = json.loads(b5.decode("utf-8", "replace"))
                except Exception:
                    j3 = {}
                if str(j3.get("zt")) == "1" and j3.get("url"):
                    return True, {"url": j3["url"], "http": st5}
                last_err = "验证页 ajax 失败: %s" % b5[:160].decode("utf-8", "replace")
                continue
        try:
            j2 = json.loads(t4)
        except Exception:
            j2 = {}
        if isinstance(j2, dict) and j2.get("url"):
            return True, {"url": j2["url"], "http": st4}
        last_err = "download page http=%s body=%s" % (st4, b4[:160].decode("utf-8", "replace"))
    return False, {"err": last_err or "全部域名失败"}

class LanzouDrive:
    SHARE_RE = re.compile(r"https?://([a-z0-9.\-]*lanzou[a-z]*\.(?:com|net|org|cn))/([^/\s\"'<>]+)")

    def __init__(self):
        self._sess = requests.Session()
        self._sess.trust_env = False

    def list_videos(self, share_url, limit=0, code=None, timeout=20):
        if not code:
            m = re.search(r"[?&]pwd=([A-Za-z0-9]+)", share_url or "")
            if m:
                code = m.group(1)
        ok, info = _lz_list_files(share_url, pwd=code, timeout=timeout)
        if not ok:
            return []
        out = []
        for f in (info.get("files") or []):
            out.append({"file_name": f.get("name"), "fid": f.get("id"),
                        "size": f.get("size"), "host": info.get("host"),
                        "share_id": info.get("share_id")})
            if limit and len(out) >= limit:
                break
        return out

    def play(self, fid, host, share_id=None, timeout=20):
        ok, u = _lz_file_url(host, fid, timeout=timeout)
        if ok and u.get("url"):
            return {"parse": 0, "url": u["url"]}
        return {"parse": 0, "msg": u.get("err") or "蓝奏直链获取失败"}

class YidongDrive:
    SHARE_RE = re.compile(r"yun\.139\.com/shareweb/#?/?w?/i/([A-Za-z0-9]+)")
    BASE = "https://share-kd-njs.yun.139.com/yun-share"
    KEY = b"PVGDwmcvfs1uV3d1"
    _HEADERS = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0",
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/json;charset=UTF-8",
        "X-Deviceinfo": ("||9|12.27.0|firefox|140.0|12b780037221ab547c682223327dc9cd"
                         "||linux unknow|1920X526|zh-CN|||"),
        "hcy-cool-flag": "1", "CMS-DEVICE": "default", "x-m4c-caller": "PC",
        "X-Yun-Api-Version": "v1",
        "Origin": "https://yun.139.com", "Referer": "https://yun.139.com/",
    }

    def __init__(self):
        self._sess = requests.Session()
        self._sess.trust_env = False

    def _post(self, path, payload, timeout=25):
        import os as _os
        import json as _json
        raw = _json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        iv = _os.urandom(16)
        body = _aes_cbc_encrypt_b64(self.KEY, iv, raw).encode()
        last = None
        for _ in range(3):
            try:
                r = self._sess.post(self.BASE + path, data=body, headers=self._HEADERS, timeout=timeout)
                txt = getattr(r, "text", "") or ""
                try:
                    return True, _json.loads(_aes_cbc_decrypt_b64(self.KEY, txt))
                except Exception:
                    return False, {"raw": txt[:200]}
            except Exception as e:
                last = e
        return False, {"raw": "%s: %s" % (type(last).__name__, last)}

    def _general(self, link_id):
        return self._post("/richlifeApp/devapp/IOutLink/getOutLinkGeneral",
                           {"getOutLinkGeneralReq": {"linkID": link_id, "account": "", "pCaID": "root"}})

    def _list(self, link_id, p_ca_id="", timeout=25, passwd=""):
        req = {"account": "", "linkID": link_id, "pCaID": p_ca_id or "root"}
        if passwd:                      # 带提取码的分享：passwd 字段传码（实测字段名就是 passwd）
            req["passwd"] = passwd
        return self._post("/richlifeApp/devapp/IOutLink/getOutLinkInfoV6",
                           {"getOutLinkInfoReq": req}, timeout=timeout)

    def _content(self, link_id, content_id, timeout=25):
        return self._post("/richlifeApp/devapp/IOutLink/getContentInfoFromOutLink",
                           {"getContentInfoFromOutLinkReq": {"account": "", "linkID": link_id,
                                                             "contentId": content_id}}, timeout=timeout)

    @staticmethod
    def _ok(d):
        return isinstance(d, dict) and str(d.get("resultCode")) == "0"

    def list_videos(self, share_url, limit=0, code=None, depth=4, timeout=25):
        m = self.SHARE_RE.search(share_url or "")
        if not m:
            return []
        if not code:
            mp = re.search(r"[?&]pwd=([A-Za-z0-9]+)", share_url or "")
            if mp:
                code = mp.group(1)
        link_id = m.group(1)
        out, files, frontier = [], [], [""]
        for _ in range(max(1, depth)):           # 最多下钻 depth 层
            nxt = []
            for pid in frontier:
                ok, d = self._list(link_id, pid, timeout=timeout, passwd=code or "")
                if not ok or not self._ok(d):
                    continue
                data = d.get("data") or {}
                for c in (data.get("caLst") or []):
                    out.append(c)
                for f in (data.get("coLst") or []):
                    files.append(f)
                if limit and len(files) >= limit:
                    break
                nxt += [c.get("caID") for c in (data.get("caLst") or [])[:3] if c.get("caID")]
            if limit and len(files) >= limit:
                break
            if not nxt:
                break
            frontier = nxt[:8]
        res = []
        for f in files:
            res.append({"file_name": f.get("coName") or f.get("coID"),
                        "fid": f.get("coID"), "size": f.get("coSize"),
                        "link_id": link_id, "suffix": f.get("coSuffix")})
            if limit and len(res) >= limit:
                break
        return res

    def _force_hq(self, url, timeout=15):
        u = str(url or "")
        if ".m3u8" not in u:
            return u
        try:
            r = self._sess.get(u, headers={"User-Agent": self._HEADERS["User-Agent"],
                                           "Referer": "https://yun.139.com/"}, timeout=timeout)
            txt = r.text or ""
        except Exception:
            return u
        if "#EXT-X-STREAM-INF" not in txt:
            return u                       # 不是主清单，直接播
        best, best_area = None, -1
        lines = [l.strip() for l in txt.splitlines() if l.strip()]
        for i, l in enumerate(lines):
            if l.startswith("#EXT-X-STREAM-INF"):
                mres = re.search(r"RESOLUTION=(\d+)x(\d+)", l)
                if i + 1 < len(lines) and not lines[i + 1].startswith("#"):
                    w = int(mres.group(1)) if mres else 0
                    h = int(mres.group(2)) if mres else 0
                    if w * h > best_area:
                        best_area, best = w * h, lines[i + 1]
        if not best:
            return u
        from urllib.parse import urljoin
        child = urljoin(u, best)
        if "?" not in best and "?" in u:   # 子清单相对路径不带 query 时带上主清单时效 sign
            child += "?" + u.split("?", 1)[1]
        return child

    def play(self, fid, link_id, code=None, timeout=25):
        ok, d = self._content(link_id, fid, timeout=timeout)
        if not ok or not self._ok(d):
            return {"parse": 0, "msg": "移动云盘直链获取失败（分享可能已失效）"}
        ci = (d.get("data") or {}).get("contentInfo") or {}
        url = ci.get("presentHURL") or ci.get("presentURL") or ci.get("presentLURL")
        if not url:
            return {"parse": 0, "msg": "移动云盘未返回播放地址（可能非视频或需登录）"}
        url = self._force_hq(url)
        return {"parse": 0, "url": url, "header": {"User-Agent": self._HEADERS["User-Agent"]}}

# ---------------- 站点表与筛选 ----------------
SITES = [
    {"id": "玩偶",  "name": "玩偶", "type": "wogg",
     "site": ["https://www.wogg.net", "https://wogg.xxooo.cf", "https://woggpan.xxooo.cf"]},
    {"id": "木偶",  "name": "木偶", "type": "webshare",
     "site": ["https://123.666291.xyz", "https://666.666291.xyz",
              "https://www.muou.site", "https://www.muou.asia"]},
    {"id": "多多",  "name": "多多", "type": "webshare",
     "site": ["https://tv.yydsys.top", "https://tv.yydsys.cc", "https://tv.214521.xyz"]},
    {"id": "欧歌",  "name": "欧歌", "type": "webshare",
     "site": ["https://woog.nxog.eu.org", "https://woog.nxog.fun", "https://woog.430520.xyz"]},
    {"id": "二小",  "name": "二小", "type": "webshare",
     "site": ["https://www.2xiaopan.top", "https://2xiaopan.top",
              "https://www.erxiaozhan.top", "https://www.2xiaozhan.top", "https://wexwp.cc"]},
    {"id": "虎斑",  "name": "虎斑", "type": "webshare", "site": ["http://38.76.197.172:16969"]},
    {"id": "快映",  "name": "快映", "type": "webshare", "site": ["http://38.76.197.172:12521"]},
    {"id": "花卷",  "name": "花卷", "type": "webshare", "site": ["https://www.hjzhencai.top"]},
    {"id": "卡卡",  "name": "卡卡", "type": "kkpan", "site": ["https://www.kkpans.com"]},
    {"id": "即刻",  "name": "即刻", "type": "jike", "site": ["https://api.uuuka.com"]},
    {"id": "指南",  "name": "指南", "type": "zhinan", "site": ["https://4kxc.com"]},
    {"id": "双星",  "name": "双星", "type": "shuangxing", "site": ["https://1.star2.cn"]},
    {"id": "爱盼",  "name": "爱盼", "type": "aipan", "site": ["https://www.aipan.me"]},
    {"id": "觅盘",  "name": "觅盘", "type": "mipan", "site": ["https://www.mipan.so"]},
    {"id": "趣盘",  "name": "趣盘", "type": "qupan", "site": ["https://b.funletu.com"]},
    {"id": "盘搜",  "name": "盘搜", "type": "pansou", "site": ["https://pansou.noisework.cn"]},
    {"id": "盘搜2", "name": "盘搜2", "type": "pansou", "site": ["https://so.252035.xyz"]},
    {"id": "盘搜3", "name": "盘搜3", "type": "pansou", "site": ["https://pan.ailinux.de"]},
    {"id": "大盘搜", "name": "大盘搜", "type": "dapanso", "site": ["https://dapanso.com"]},
    {"id": "皮搜",  "name": "皮搜", "type": "psou", "site": ["https://psou.cc"]},
    {"id": "小云搜", "name": "小云搜", "type": "yunso", "site": ["https://www.yunso.net"]},
    {"id": "花园", "name": "花园", "type": "gardenmix",
     "site": ["https://api.animes.garden"],
     "dmhy_site": ["https://dmhy.fanacg.com", "https://share.dmhy.org"],
     "timeout": 12, "retry": 1,
     "cats": [{"n": "全部", "v": "all"}, {"n": "动画", "v": "g:动画"},
              {"n": "剧场版", "v": "g:剧场版"}, {"n": "剧集", "v": "g:剧集"},
              {"n": "综艺", "v": "g:综艺"}, {"n": "音乐", "v": "g:音乐"},
              {"n": "漫画", "v": "g:漫画"}, {"n": "游戏", "v": "g:游戏"},
              {"n": "特摄", "v": "g:特摄"},
              {"n": "动漫·动画", "v": "d:2"}, {"n": "动漫·漫画", "v": "d:3"},
              {"n": "动漫·音乐", "v": "d:4"}, {"n": "动漫·日剧", "v": "d:6"}]},
]

FILTERS_WEBSHARE = {
    "cateId": [{"n": "电影", "v": "1"}, {"n": "剧集", "v": "2"}, {"n": "综艺", "v": "3"},
               {"n": "动漫", "v": "4"}, {"n": "纪录片", "v": "5"}, {"n": "短剧", "v": "26"}],
    "class": [{"n": "全部", "v": ""}, {"n": "Netflix", "v": "Netflix"},
              {"n": "惊悚", "v": "惊悚"}, {"n": "悬疑", "v": "悬疑"}, {"n": "剧情", "v": "剧情"},
              {"n": "灾难", "v": "灾难"}, {"n": "冒险", "v": "冒险"}, {"n": "动作", "v": "动作"},
              {"n": "科幻", "v": "科幻"}, {"n": "喜剧", "v": "喜剧"}, {"n": "爱情", "v": "爱情"},
              {"n": "奇幻", "v": "奇幻"}, {"n": "恐怖", "v": "恐怖"}, {"n": "战争", "v": "战争"},
              {"n": "犯罪", "v": "犯罪"}, {"n": "动画", "v": "动画"}, {"n": "古装", "v": "古装"},
              {"n": "武侠", "v": "武侠"}, {"n": "权谋", "v": "权谋"}, {"n": "家庭", "v": "家庭"},
              {"n": "历史", "v": "历史"}, {"n": "传记", "v": "传记"}, {"n": "警匪", "v": "警匪"},
              {"n": "江湖", "v": "江湖"}, {"n": "职场", "v": "职场"}, {"n": "音乐", "v": "音乐"},
              {"n": "歌舞", "v": "歌舞"}, {"n": "运动", "v": "运动"}, {"n": "励志", "v": "励志"},
              {"n": "同xing", "v": "同xing"}, {"n": "换身", "v": "换身"}],
    "area": [{"n": "全部", "v": ""}, {"n": "大陆", "v": "大陆"}, {"n": "香港", "v": "香港"},
             {"n": "台湾", "v": "台湾"}, {"n": "美国", "v": "美国"}, {"n": "韩国", "v": "韩国"},
             {"n": "日本", "v": "日本"}, {"n": "英国", "v": "英国"}, {"n": "泰国", "v": "泰国"},
             {"n": "法国", "v": "法国"}, {"n": "印度", "v": "印度"}, {"n": "西班牙", "v": "西班牙"},
             {"n": "俄罗斯", "v": "俄罗斯"}, {"n": "加拿大", "v": "加拿大"},
             {"n": "澳大利亚", "v": "澳大利亚"}, {"n": "意大利", "v": "意大利"},
             {"n": "德国", "v": "德国"}, {"n": "其他", "v": "其他"}],
    "year": [{"n": "全部", "v": ""}] + [{"n": str(y), "v": str(y)} for y in range(2026, 1999, -1)],
    "by": [{"n": "最新", "v": "time"}, {"n": "最热", "v": "hits"}, {"n": "高分好评", "v": "score"}],
}

FILTERS_WOGG = {
    "cateId": [{"n": "电影", "v": "1"}, {"n": "剧集", "v": "2"},
               {"n": "综艺", "v": "3"}, {"n": "动漫", "v": "4"},
               {"n": "纪录片", "v": "5"}, {"n": "短剧", "v": "26"}],
    "class": [{"n": "全部", "v": ""}, {"n": "动作", "v": "动作"}, {"n": "喜剧", "v": "喜剧"},
              {"n": "爱情", "v": "爱情"}, {"n": "科幻", "v": "科幻"}, {"n": "恐怖", "v": "恐怖"},
              {"n": "剧情", "v": "剧情"}, {"n": "战争", "v": "战争"}, {"n": "警匪", "v": "警匪"},
              {"n": "犯罪", "v": "犯罪"}, {"n": "动画", "v": "动画"}, {"n": "奇幻", "v": "奇幻"},
              {"n": "武侠", "v": "武侠"}, {"n": "冒险", "v": "冒险"}, {"n": "枪战", "v": "枪战"},
              {"n": "悬疑", "v": "悬疑"}, {"n": "惊悚", "v": "惊悚"}, {"n": "经典", "v": "经典"},
              {"n": "青春", "v": "青春"}, {"n": "文艺", "v": "文艺"}, {"n": "古装", "v": "古装"},
              {"n": "历史", "v": "历史"}, {"n": "运动", "v": "运动"}, {"n": "纪录片", "v": "纪录片"}],
    "area": [{"n": "全部", "v": ""}, {"n": "大陆", "v": "大陆"}, {"n": "香港", "v": "香港"},
             {"n": "台湾", "v": "台湾"}, {"n": "美国", "v": "美国"}, {"n": "法国", "v": "法国"},
             {"n": "英国", "v": "英国"}, {"n": "日本", "v": "日本"}, {"n": "韩国", "v": "韩国"},
             {"n": "德国", "v": "德国"}, {"n": "泰国", "v": "泰国"}, {"n": "印度", "v": "印度"},
             {"n": "意大利", "v": "意大利"}, {"n": "西班牙", "v": "西班牙"},
             {"n": "加拿大", "v": "加拿大"}, {"n": "其他", "v": "其他"}],
    "year": [{"n": "全部", "v": ""}] + [{"n": str(y), "v": str(y)} for y in range(2026, 1999, -1)],
    "by": [{"n": "最新", "v": "time"}, {"n": "最热", "v": "hits"}, {"n": "高分好评", "v": "score"}],
}

# ---------------- 站点适配器 ----------------
def _abs(base, href):
    if not href:
        return ""
    if href.startswith("//"):
        return "https:" + href
    if href.startswith("/"):
        return base + href
    if href.startswith("http"):
        return href
    return base + "/" + href

PLAY2DETAIL_RE = re.compile(r"/(?:index\.php/)?vod/play/id/(\d+)[^\"']*")

def _to_detail_url(url):
    m = PLAY2DETAIL_RE.search(url or "")
    if not m:
        return url
    base = url.split("/index.php")[0].split("/vod/")[0]
    return f"{base}/index.php/vod/detail/id/{m.group(1)}.html"

def _extract_pans(text):
    found = {}
    for name, rx in PAN_RES:
        for m in rx.finditer(text or ""):
            u = m.group(0).rstrip("\\\"'.,;)")
            if u not in found.setdefault(name, []):
                found[name].append(u)
    return found

def maccms_categories(site):
    if site["type"] == "wogg":
        return FILTERS_WOGG["cateId"]
    return FILTERS_WEBSHARE["cateId"]

CAT_ALIASES = {
    "1":  ("电影", "影片"),
    "2":  ("剧集", "电视剧", "连续剧"),
    "3":  ("综艺", "娱乐"),
    "4":  ("动漫", "动画", "卡通"),
    "5":  ("纪录片", "纪录"),
    "26": ("短剧", "微短剧"),
}
_CAT_SKIP_PREFIX = ("更多", "全部", "查看", "首页")

def webshare_type_map(site):
    if "_typemap" in site:
        return site["_typemap"]
    tmap = None
    try:
        pass
        pairs = []
        for path in ("/", "/index.php/vod/show/id/1.html"):
            try:
                html = http_get(site["session"], site["url"] + path, timeout=8)
            except Exception:
                continue
            if BeautifulSoup is not None:
                soup = BeautifulSoup(html, "html.parser")
                for a in soup.select("a[href*='/vod/type/id/'], a[href*='/vod/show/id/']"):
                    m = re.search(r"/id/(\d+)", a.get("href", ""))
                    name = (a.get("title") or a.get_text(strip=True) or "").strip()
                    if m and name:
                        pairs.append((m.group(1), name))
            else:
                for m in re.finditer(r'<a[^>]*href="[^"]*/vod/(?:type|show)/id/(\d+)[^"]*"[^>]*>(.*?)</a>',
                                     html, re.S):
                    name = re.sub(r"<[^>]+>", "", m.group(2)).strip()
                    if name:
                        pairs.append((m.group(1), name))
            if pairs:
                break
        clean, seen = [], set()
        for rid, name in pairs:
            name = name.replace("\xa0", "").replace("&nbsp;", "").strip()
            if not name or name.startswith(_CAT_SKIP_PREFIX) or (rid, name) in seen:
                continue
            seen.add((rid, name))
            clean.append((rid, name))
        if clean:
            tmap = {}
            for std, aliases in CAT_ALIASES.items():
                for rid, name in clean:  # 页面顺序，首个命中优先
                    if any(a in name for a in aliases):
                        tmap.setdefault(std, rid)
                        break
            if not tmap:
                ids = {rid for rid, _ in clean}
                if {"1", "2", "3", "4"} <= ids:
                    tmap = {"1": "1", "2": "2", "3": "3", "4": "4"}
    except Exception:
        tmap = None
    site["_typemap"] = tmap
    return tmap

def resolve_webshare_cat(site, std_id):
    tmap = webshare_type_map(site)
    if tmap is None:
        return str(std_id)  # 探测失败，退回旧行为
    return tmap.get(str(std_id))

WOGG_FALLBACK_MAP = {"1": "1", "2": "2", "3": "4", "4": "3", "26": "6"}

def wogg_type_map(site):
    if "_woggmap" in site:
        return site["_woggmap"]
    tmap = None
    try:
        pass
        html = http_get(site["session"], site["url"] + "/", timeout=8)
        pairs = []
        if html:
            if BeautifulSoup is not None:
                soup = BeautifulSoup(html, "html.parser")
                for a in soup.select("a[href]"):
                    href = a.get("href", "") or ""
                    m = re.search(r"vodshow/(\d+)", href) or re.search(r"/vod/show/id/(\d+)", href)
                    if not m:
                        continue
                    name = (a.get("title") or a.get_text(strip=True) or "").strip()
                    if not name:
                        img = a.select_one("img")
                        if img is not None:
                            name = (img.get("alt") or "").strip()
                    if name:
                        pairs.append((m.group(1), name))
            else:
                for m in re.finditer(
                        r'<a[^>]*href="[^"]*?(?:vodshow/(\d+)|/vod/show/id/(\d+))[^"]*"[^>]*>(.*?)</a>',
                        html, re.S):
                    g = m.group(1) or m.group(2)
                    name = re.sub(r"<[^>]+>", "", m.group(3)).strip()
                    if g and name:
                        pairs.append((g, name))
        clean, seen = [], set()
        for rid, name in pairs:
            name = name.replace("\xa0", "").replace("&nbsp;", "").strip()
            if not name or name.startswith(_CAT_SKIP_PREFIX) or (rid, name) in seen:
                continue
            seen.add((rid, name))
            clean.append((rid, name))
        if clean:
            tmap = {}
            for std, aliases in CAT_ALIASES.items():
                for rid, name in clean:
                    if any(a in name for a in aliases):
                        tmap.setdefault(std, rid)
                        break
    except Exception:
        tmap = None
    site["_woggmap"] = tmap
    return tmap

def resolve_wogg_cat(site, std_id):
    tmap = wogg_type_map(site)
    if tmap is None:
        tmap = WOGG_FALLBACK_MAP
    return tmap.get(str(std_id))

def maccms_category_url(site, cat_id, pg, extend, index_php=False):
    extend = extend or {}
    cls = quote(extend.get("class", "") or "")
    area = quote(extend.get("area", "") or "")
    year = extend.get("year", "") or ""
    by = extend.get("by", "") or ""
    if site["type"] == "wogg":
        pre = "/index.php" if index_php else ""
        return f"{site['url']}{pre}/vodshow/{cat_id}-{area}-{by}-{cls}-----{pg}---{year}.html"
    if cls or area or year or by:
        u = f"{site['url']}/index.php/vod/show"
        if area:
            u += f"/area/{area}"
        if by:
            u += f"/by/{by}"
        if cls:
            u += f"/class/{cls}"
        u += f"/id/{cat_id}/page/{pg}"
        if year:
            u += f"/year/{year}"
        return u + ".html"
    return f"{site['url']}/index.php/vod/show/id/{cat_id}/page/{pg}.html"

def maccms_parse_list(site, html):
    vods, seen = [], set()
    for m in re.finditer(r'<a\b([^>]*)>(.*?)</a>', html or "", re.S | re.I):
        attrs, inner = m.group(1), m.group(2)
        href = _attr(attrs, "href")
        if not re.search(r"/vod/(?:detail|play)/|voddetail/|vodplay/", href):
            continue
        img_m = re.search(r"<img\b([^>]*)>", inner, re.I)
        img_attrs = img_m.group(1) if img_m else ""
        title = (_attr(attrs, "title") or _attr(img_attrs, "alt")
                 or _strip_tags(re.sub(r"<img\b[^>]*>", "", inner)))
        title = re.sub(r"\s+", " ", title).strip()
        if not title or len(title) < 1:
            continue
        vod_id = _to_detail_url(_abs(site["url"], href))
        if vod_id in seen:
            continue
        seen.add(vod_id)
        pic = (_attr(img_attrs, "data-src") or _attr(img_attrs, "data-original")
               or _attr(img_attrs, "src"))
        if not pic:
            # 部分模板封面 img 是 </a> 的兄弟节点，不在链接内
            tail_img = re.search(r"<img\b([^>]*)>", (html or "")[m.end():m.end() + 600], re.I)
            if tail_img:
                pic = (_attr(tail_img.group(1), "data-src")
                       or _attr(tail_img.group(1), "data-original")
                       or _attr(tail_img.group(1), "src"))
        tail = (html or "")[m.end():m.end() + 300]
        rm = re.search(r'class="[^"]*(?:module-item-text|module-item-note)[^"]*"[^>]*>([^<]+)<', tail)
        vods.append({"vod_id": vod_id, "vod_name": title[:80],
                     "vod_pic": _abs(site["url"], pic) if pic else "",
                     "vod_remarks": _strip_tags(rm.group(1)) if rm else ""})
    return vods[:90]

def maccms_category(site, tid, pg, extend):
    cat_id = (extend or {}).get("cateId") or maccms_categories(site)[0]["v"]
    if site["type"] == "webshare":
        cat_id = resolve_webshare_cat(site, cat_id)
        if cat_id is None:
            return []  # 该站没有这个分类（如木偶无短剧），不再错显其他内容
    elif site["type"] == "wogg":
        cat_id = resolve_wogg_cat(site, cat_id)
        if cat_id is None:
            return []  # 玩偶无此分类（探测失败退内置映射，缺=无，宁缺毋错）
    html = http_get(site["session"], maccms_category_url(site, cat_id, pg, extend or {}))
    vods = maccms_parse_list(site, html)
    if not vods and site["type"] == "wogg":
        html = http_get(site["session"], maccms_category_url(site, cat_id, pg, extend or {}, index_php=True))
        vods = maccms_parse_list(site, html)
    return vods

def maccms_search(site, key, pg):
    if site["type"] == "wogg":
        url = f"{site['url']}/vodsearch/-------------.html?wd={quote(key)}&submit="
    else:
        url = f"{site['url']}/index.php/vod/search/page/{pg}/wd/{quote(key)}.html"
    return maccms_parse_list(site, http_get(site["session"], url))

def maccms_detail_pans(site, detail_url):
    html = http_get(site["session"], _to_detail_url(detail_url), timeout=10)
    found = {}
    for u in re.findall(r'data-clipboard-text\s*=\s*["\']([^"\']+)["\']', html or ""):
        for name, rx in PAN_RES:
            if rx.search(u) and u not in found.setdefault(name, []):
                found[name].append(u)
    return (found or _extract_pans(html)), html

def kkpan_search(site, key, pg):
    url = f"{site['url']}/api/resources/public?page={pg}&limit=24&search={quote(key)}"
    data = json.loads(http_get(site["session"], url))
    return [{"vod_id": f"kk:{it.get('id')}",
             "vod_name": it.get("file_name", ""),
             "vod_pic": "",
             "vod_remarks": str(round((it.get("file_size") or 0) / 1073741824, 1)) + "G"}
            for it in (data.get("data") or [])]

def kkpan_category(site, tid, pg, extend):
    url = f"{site['url']}/api/resources/public?page={pg}&limit=24"
    data = json.loads(http_get(site["session"], url))
    return [{"vod_id": f"kk:{it.get('id')}",
             "vod_name": it.get("file_name", ""),
             "vod_pic": "",
             "vod_remarks": (it.get("created_at") or "")[:10]}
            for it in (data.get("data") or [])]

def kkpan_detail(site, real_id):
    rid = real_id.split(":", 1)[-1]
    data = json.loads(http_get(site["session"], f"{site['url']}/api/resources/public/{rid}"))
    d = data.get("data") or {}
    pans = {}
    link = d.get("share_link", "")
    if link:
        for name, rx in PAN_RES:
            if rx.search(link):
                pans[name] = [link]
    if not pans:
        pans = _extract_pans(json.dumps(d, ensure_ascii=False))
    return pans, d.get("description", "") or d.get("file_name", "")

_JK_STRIP_RE = re.compile(r"[\s\-_·:：,，.。!！?？'\"“”‘’()（）\[\]【】《》<>]+")

def _jk_norm(s):
    return _JK_STRIP_RE.sub("", str(s or "")).lower()

def jike_search(site, key, pg):
    data = json.loads(http_get(site["session"],
                               f"{site['url']}/api/search?keyword={quote(key)}&limit=50"))
    items = ((data.get("data") or {}).get("items")) or []
    vods = [{"vod_id": it.get("source_link", ""),
             "vod_name": re.sub(r"</?em>", "", it.get("title", "")),
             "vod_pic": "",
             "vod_remarks": it.get("update_time", "")[:16]}
            for it in items if it.get("source_link")]
    for v in vods:                                # 剧名入缓存，详情页显示用
        _cache_link_title(v["vod_id"], v["vod_name"])
    kw = _jk_norm(key)

    def score(v):
        t = _jk_norm(v["vod_name"])
        if kw and kw in t:
            return (0, len(t))          # 完整命中：最优先，短标题（更精确）在前
        cover = difflib.SequenceMatcher(None, kw, t).find_longest_match().size if kw else 0
        return (1, -cover)              # 部分命中：覆盖率高的在前

    vods.sort(key=score)
    return vods

PANSOU_KINDS = [
    ("UC",      re.compile(r"https?://drive\.uc\.cn/s/")),
    ("夸克",    re.compile(r"https?://pan\.quark\.cn/s/")),
    ("小飞机",  re.compile(r"https?://share\.feijipan\.com/s/")),
    ("蓝奏",    re.compile(r"https?://[a-z0-9.\-]*lanzou[a-z]*\.(?:com|net|org|cn)/")),
    ("移动云盘", re.compile(r"https?://yun\.139\.com/shareweb/")),
]

_DAPANSO_LINK = re.compile(r'href="(https?://(?:pan\.quark\.cn|drive\.uc\.cn|caiyun\.139\.com)/s?/[\w?=&\-]+)"')

def dapanso_search(site, key, pg):
    pg = int(pg or 1)
    try:
        t = http_get(site["session"],
                      f"{site['url']}/search?keyword={quote(key)}&page={pg}", timeout=12)
    except Exception:
        return []
    if not t:
        return []
    vods = []
    for c in re.split(r'<div class="item(?: |")', t)[1:]:
        m2 = re.search(r'class="title"[^>]*>((?:(?!</a>).)*)</a>', c)
        if not m2:
            continue
        title = re.sub(r'<[^>]+>', '', m2.group(1)).strip()[:40]
        if not title:
            continue
        links = list(dict.fromkeys(_DAPANSO_LINK.findall(c)))
        for u in links:
            kind = "夸克" if "quark" in u else ("UC" if "uc.cn" in u else "移动云盘")
            _cache_link_title(u, title)
            vods.append({"vod_id": u, "vod_name": title, "vod_pic": "",
                         "vod_remarks": kind + "免登"})
    return vods

def pansou_search(site, key, pg):
    data = json.loads(http_get(site["session"], f"{site['url']}/api/search?kw={quote(key)}"))
    mbt = ((data.get("data") or {}).get("merged_by_type")) or {}
    vods = []
    per_kind = {}
    for kind_list in mbt.values():
        for it in (kind_list or []):
            u = (it.get("url") or "").strip()
            if not u:
                continue
            kind = None
            for name, rx in PANSOU_KINDS:
                if rx.search(u):
                    kind = name
                    break
            if not kind:
                continue
            if per_kind.get(kind, 0) >= 30:      # 每类最多 30 条，避免详情页展开过慢
                continue
            pwd = (it.get("password") or "").strip()
            if pwd and "?" not in u:
                u = u + "?pwd=" + quote(pwd)
            per_kind[kind] = per_kind.get(kind, 0) + 1
            note = (it.get("note") or "").strip()
            _cache_link_title(u, note)           # 剧名入缓存，详情页显示用
            vods.append({"vod_id": u, "vod_name": note or u,
                         "vod_pic": "", "vod_remarks": kind + "免登"})
    return vods

FREE_KINDS = ("UC", "夸克", "小飞机", "蓝奏", "移动云盘")

def _free_kind(u):
    for name, rx in PAN_RES:
        if name in FREE_KINDS and rx.search(u or ""):
            return name
    return ""

_LINK_TITLES = {}

def _cache_link_title(url, name):
    name = re.sub(r"</?em>", "", str(name or "")).strip()
    if not url or not name or name.startswith("http"):
        return
    _LINK_TITLES[url] = name
    if len(_LINK_TITLES) > 600:          # 有界：先进先出，防无限增长
        _LINK_TITLES.pop(next(iter(_LINK_TITLES)))

def _guess_show_name(fname):
    base = re.sub(r"\.[a-zA-Z0-9]{2,4}$", "", (fname or "").strip())
    base = re.split(r"[(\[【]", base)[0]                                   # 砍括号尾巴
    base = re.split(r"(?i)[. _\-]s\d{1,2}(?:e\d{1,3})?\b", base)[0]        # 砍 .S01E01 尾巴
    base = re.split(r"(?i)[. _\-]e\d{1,3}\b", base)[0]                     # 砍 .E06 尾巴
    base = re.split(r"第\s*\d{1,3}\s*[集期话回]", base)[0]
    base = re.split(r"(?i)\b(?:2160p|1080p|720p|[48]k|web[-. ]?dl|webrip|hdr|hevc|"
                    r"x26[45]|h\.?26[45]|aac|dts|ma\d|remux|blu[-. ]?ray)\b.*", base)[0]
    base = re.split(r"(?<!\d)(?:19|20)\d{2}(?!\d).*", base)[0]             # 砍年份及之后
    base = base.strip(" ._-—、")
    base = re.sub(r"^\d{1,3}[ ._\-、]+", "", base)                         # 砍开头的 "01 "
    base = re.sub(r"[ ._\-]\d{1,3}$", "", base)                            # 砍结尾的 " 01"
    base = base.strip(" ._-—、")
    return base if 2 <= len(base) <= 24 else ""

def _best_show_name(fnames):
    best = ""
    for fn in list(fnames or [])[:5]:
        g = _guess_show_name(fn)
        if not g:
            continue
        if not best:
            best = g
        elif re.search(r"[一-鿿]", g) and not re.search(r"[一-鿿]", best):
            best = g
        elif len(g) > len(best) and bool(re.search(r"[一-鿿]", g)) == bool(re.search(r"[一-鿿]", best)):
            best = g
    return best

def psou_search(site, key, pg):
    try:
        r = site["session"].post(f"{site['url']}/api/front/search_start",
                                 data={"title": key}, timeout=8)
        data = r.json()
    except Exception:
        return []
    items = ((data.get("data") or {}).get("local")) or []
    vods = []
    for it in items:
        u = (it.get("url") or "").strip()
        kind = _free_kind(u)
        if not kind:
            continue
        pwd = (it.get("code") or "").strip()
        if pwd and "?" not in u:
            u = u + "?pwd=" + quote(pwd)     # 提取码拼回链接，各引擎都认
        name = re.sub(r"</?em>", "", it.get("title") or "").strip()
        _cache_link_title(u, name)               # 剧名入缓存，详情页显示用
        vods.append({"vod_id": u, "vod_name": name or u, "vod_pic": "",
                     "vod_remarks": f"{kind}免登 {(it.get('datetime') or '')[:10]}".strip()})
    return vods

def yunso_search(site, key, pg):
    data = json.loads(http_get(site["session"],
                               f"{site['url']}/api/Core/search2?wd={quote(key)}"))
    html = (data.get("data") or "").replace("\\/", "/")
    vods, seen = [], set()
    from html import unescape as _unesc
    for m in re.finditer(r'<a\b[^>]*?url="([^"]+)"([^>]*)>(.*?)</a>', html, re.S):
        u = m.group(1).strip().rstrip("?&")
        kind = _free_kind(u)
        if not kind or u in seen:
            continue
        seen.add(u)
        pm = re.search(r'\bpa="([^"]*)"', m.group(2) or "")
        pwd = (pm.group(1).strip() if pm else "")
        if pwd and "?" not in u:
            u += "?pwd=" + quote(pwd)        # 提取码拼回链接，各引擎都认
        name = _unesc(re.sub(r"<[^>]+>", "", m.group(3))).strip()
        _cache_link_title(u, name)               # 剧名入缓存，详情页显示用
        vods.append({"vod_id": u, "vod_name": name or u,
                     "vod_pic": "", "vod_remarks": f"{kind}免登"})
        if len(vods) >= 40:
            break
    return vods

def jike_category(site, tid, pg, extend):
    data = json.loads(http_get(site["session"], f"{site['url']}/api/contents/?page={pg}"))
    items = ((data.get("data") or {}).get("items")) or []
    vods = [{"vod_id": it.get("source_link", ""),
             "vod_name": re.sub(r"</?em>", "", it.get("title", "")),
             "vod_pic": "",
             "vod_remarks": it.get("update_time", "")[:16]}
            for it in items if it.get("source_link")]
    for v in vods:                                # 剧名入缓存，详情页显示用
        _cache_link_title(v["vod_id"], v["vod_name"])
    return vods

def qupan_search(site, key, pg):
    body = {"keyword": key, "categoryid": 0, "filetypeid": 1, "courseid": 1,
            "page": pg, "pageSize": 15, "sortBy": "sort", "order": "desc", "offset": 0}
    r = site["session"].post(f"{site['url']}/search", json=body, timeout=8,
                             headers={"Origin": "https://b.funletu.com",
                                      "Referer": "https://b.funletu.com/search"})
    data = r.json()
    if data.get("code") != 200:
        return []
    vods = []
    for it in ((data.get("data") or {}).get("list") or []):
        u = it.get("url", "")
        if not u:
            continue
        title = re.sub(r"</?em>", "", it.get("title", ""))
        _cache_link_title(u, title)              # 剧名入缓存，详情页显示用
        vods.append({"vod_id": u,
                     "vod_name": title,
                     "vod_pic": "",
                     "vod_remarks": it.get("updatetime", "")})
    return vods

def aipan_search(site, key, pg):
    data = json.loads(http_get(site["session"], f"{site['url']}/api/movies/search?q={quote(key)}"))
    return [{"vod_id": f"ap:{m.get('id')}",
             "vod_name": m.get("title", ""),
             "vod_pic": m.get("cover", ""),
             "vod_remarks": m.get("subtitle", "") or str(m.get("rate", ""))}
            for m in (data.get("movies") or [])]

def aipan_category(site, tid, pg, extend):
    data = json.loads(http_get(site["session"],
                               f"{site['url']}/api/movies/list?page={pg}&pageSize=30"))
    items = data.get("movies") or (data.get("data") or {}).get("movies") or []
    return [{"vod_id": f"ap:{m.get('id')}",
             "vod_name": m.get("title", ""),
             "vod_pic": m.get("cover", ""),
             "vod_remarks": str(m.get("rate", ""))}
            for m in items]

def aipan_detail(site, real_id):
    rid = real_id.split(":", 1)[-1]
    data = json.loads(http_get(site["session"], f"{site['url']}/api/movies/detail/{rid}"))
    pans = {}
    for pl in (data.get("panLinks") or []):
        u = pl.get("url") or pl.get("link") or ""
        if u:
            for name, rx in PAN_RES:
                if rx.search(u):
                    pans.setdefault(name, [])
                    if u not in pans[name]:
                        pans[name].append(u)
    if not pans:
        pans = _extract_pans(json.dumps(data, ensure_ascii=False))
    return pans, data.get("synopsis", "")

def _mipan_token(site):
    if site.get("_token"):
        return site["_token"]
    try:
        r = site["session"].get(f"{site['url']}/api/token", timeout=5)
        d = r.json()
        site["_token"] = d.get("token") or (d.get("data") or {}).get("token", "")
    except Exception:
        site["_token"] = ""
    return site["_token"]

def mipan_search(site, key, pg):
    token = _mipan_token(site)
    if not token:
        return []
    r = site["session"].post(f"{site['url']}/api/search",
                             json={"kw": key, "page": pg},
                             headers={"x-mipan-token": token}, timeout=8)
    data = r.json()
    d = data.get("data") or {}
    if isinstance(d, list):  # 旧版扁平列表兜底
        pairs = [(None, it) for it in d]
    else:
        mbt = d.get("merged_by_type") or {}
        pairs = [(typ, it) for typ, arr in mbt.items() for it in (arr or [])]
    vods, seen = [], set()
    for typ, it in pairs:
        if not isinstance(it, dict):
            continue
        raw = it.get("url") or it.get("link") or ""
        pwd = it.get("password") or ""
        u, pan = "", ""
        for name, rx in PAN_RES:
            m = rx.search(raw)
            if m:
                u, pan = m.group(0), name
                break
        if pan not in ("UC", "夸克", "小飞机", "蓝奏", "移动云盘"):
            continue  # 其余网盘需登录转存，免登播不了，不出
        if pwd and "?pwd=" not in u:
            u += f"?pwd={pwd}"  # 提取码并进链接，下游各引擎解析/验播都认
        if u in seen:
            continue
        seen.add(u)
        title = re.sub(r"</?em>", "", it.get("note") or it.get("title") or it.get("name") or "")
        _cache_link_title(u, title)              # 剧名入缓存，详情页显示用
        vods.append({"vod_id": u, "vod_name": title.strip() or u, "vod_pic": "",
                     "vod_remarks": (it.get("datetime") or it.get("time") or "")[:16]})
        if len(vods) >= 30:
            break
    return vods

ZHINAN_CATS = [{"n": "最新", "v": "zuixin"}, {"n": "电影", "v": "dianying"},
               {"n": "剧集", "v": "juji"}, {"n": "TOP250", "v": "top250"}]

def zhinan_category(site, tid, pg, extend):
    cat = (extend or {}).get("cateId") or "zuixin"
    url = f"{site['url']}/books/{cat}" + (f"/page/{pg}" if pg > 1 else "")
    html = http_get(site["session"], url)
    return _wp_parse(site, html)

def zhinan_search(site, key, pg):
    html = http_get(site["session"], f"{site['url']}/?s={quote(key)}" + (f"&paged={pg}" if pg > 1 else ""))
    return _wp_parse(site, html)

def _wp_parse(site, html):
    vods, seen = [], set()
    for m in re.finditer(r'<a\b([^>]*)>(.*?)</a>', html or "", re.S | re.I):
        href = _attr(m.group(1), "href")
        if not re.search(r"/book[^/]*/\d+[^/]*\.html$|/books?/\d+", href):
            continue
        img_m = re.search(r"<img\b([^>]*)>", m.group(2), re.I)
        ia = img_m.group(1) if img_m else ""
        title = _attr(m.group(1), "title") or _attr(ia, "alt") or _strip_tags(m.group(2))
        title = re.sub(r"\s+", " ", title).strip()
        if len(title) < 2:
            continue
        vod_id = _abs(site["url"], href)
        if vod_id in seen:
            continue
        seen.add(vod_id)
        vods.append({"vod_id": vod_id, "vod_name": title[:80],
                     "vod_pic": _attr(ia, "src") or _attr(ia, "data-src"),
                     "vod_remarks": ""})
    return vods

_G_TAG = re.compile(r"^(?:\d{4}|\d{1,4}[-~]\d{1,4}|\d{1,3}|\d+[-]\d+|S\d{2}E\d{2,3}|E\d{1,3}|"
                    r"AVC|HEVC|AAC|FLAC|GB|BIG5|CHS|CHT|JPN|ENG|WEBRip|BDRip|WEBDL|"
                    r"1080P|720P|2160P|480P|4K|2K|HDR|60FPS|国语|粤语|简体|繁体|简繁|双语|内嵌|外挂|"
                    r"字幕|生肉|熟肉|CH|JP|全集|合集|完结|连载|番剧|国漫|日漫|剧场版|动画|漫画|"
                    r"特摄|日剧|美剧|剧集|综艺|音乐|游戏|其他|TV|OVA|OAD|SP|Movie|NCOP|NCED)$", re.I)
_G_GRP = re.compile(r"(?:字幕社|字幕组|制作组|压制组|Raw|Sub|Fansub|\d{4}(?:春|夏|秋|冬)(?:季|新)(?:日剧|日漫|新番|档))", re.I)
_G_EP = re.compile(r"^(?:第?\s*\d{1,4}\s*[话集期回]|E[Pp]?\d{1,3})$")

def _garden_clean_title(title):
    if not title:
        return ""
    plain = re.split(r"\[[^\]]*\]|【[^】]*】", title)
    plain = [p.strip(" -_·|/｜\t") for p in plain if p.strip(" -_·|/｜\t")]
    if plain:
        cand = plain[0]
        cand = re.sub(r"[\s\-·]*(?:19|20)\d{2}$", "", cand).strip()
        cand = re.sub(r"\s*第?\s*\d{1,4}\s*[话話集期回卷]\s*$", "", cand).strip()
        cand = re.split(r"\s*[/｜]\s*", cand)[0].strip()
        if len(cand) >= 2 and not _G_EP.match(cand):
            return cand[:36]
    segs = re.findall(r"【([^】]{1,40})】", title) + re.findall(r"\[([^\[\]]{1,40})\]", title)[1:]
    for s in segs:
        s = s.strip()
        if not s or _G_TAG.match(s) or _G_GRP.search(s) or _G_EP.match(s):
            continue
        if re.fullmatch(r"[A-Za-z0-9 \-]+", s) and plain:
            continue
        return s[:36]
    t = title.strip()
    t = re.sub(r"^(?:\[[^\]]*\]|【[^】]*】)\s*", "", t).strip()
    if t:
        t2 = re.split(r"\s*[/｜]\s*", t)[0].strip()
        if len(t2) >= 2 and not _G_EP.match(t2):
            return t2[:36]
    return re.sub(r"^[【\[]|[]】]$", "", title.strip())[:36]

_G_POSTER_CACHE = {}

def _al_cover(name):
    try:
        r = requests.post("https://graphql.anilist.co", timeout=6,
                          json={"query": 'query($s:String){Page(perPage:1){media(search:$s,type:ANIME){coverImage{large}}}}',
                                "variables": {"s": name}},
                          headers={"User-Agent": MOBILE_UA, "Content-Type": "application/json"})
        med = r.json()["data"]["Page"]["media"]
        if med:
            u = (med[0].get("coverImage") or {}).get("large") or ""
            if u.startswith("http"):
                return u
    except Exception:
        pass
    return ""

def _kitsu_cover(name):
    try:
        r = requests.get("https://kitsu.io/api/edge/anime", timeout=6,
                         params={"filter[text]": name, "page[limit]": 1},
                         headers={"User-Agent": MOBILE_UA, "Accept": "application/vnd.api+json"})
        d = r.json().get("data") or []
        if d:
            u = ((d[0].get("attributes") or {}).get("posterImage") or {}).get("large") or ""
            if u.startswith("http"):
                return u
    except Exception:
        pass
    return ""

def _bgm_cover(name):
    try:
        r = requests.post("https://api.bgm.tv/v0/search/subject?page=1&limit=3", timeout=3,
                          json={"keyword": name, "filter": {"type": 2}},
                          headers={"User-Agent": MOBILE_UA, "Content-Type": "application/json"})
        items = r.json().get("data") or []
        if items:
            img = items[0].get("images") or {}
            u = img.get("large") or img.get("common") or ""
            if u.startswith("http"):
                return u
    except Exception:
        pass
    return ""

def _garden_poster(name):
    if not name:
        return ""
    key = str(name).strip()
    if key in _G_POSTER_CACHE:
        return _G_POSTER_CACHE[key]
    cands = [key]
    key = re.sub(r"\s*第?\s*\d{1,4}\s*[话話集期回卷]\s*$", "", key).strip() or key
    st = re.sub(r"\s*(?:第\s*\d+\s*[季部]|Season\s*\d+|S\d{1,2})\s*$", "", key).strip()
    if st and st != key:
        cands.append(st)
    pic = ""
    for cand in cands:
        for fn in (_al_cover, _kitsu_cover, _bgm_cover):
            pic = fn(cand)
            if pic:
                break
        if pic:
            break
    _G_POSTER_CACHE[key] = pic        # 未命中也缓存（负缓存 30 分钟内不重查）
    return pic

def _garden_get(site, path, timeout=8):
    try:
        txt = http_get(site["session"], site["url"] + path, timeout=timeout,
                       headers={"Accept": "application/json"})
        if txt:
            return json.loads(txt)
    except Exception:
        pass
    return None

def _garden_vods(data, poster=""):
    vods = []
    if not data or not isinstance(data, dict):
        return vods
    for it in (data.get("resources") or []):
        fansub = ((it.get("fansub") or {}).get("name") or "")
        sz = (it.get("size") or 0) / 1073741824
        full = it.get("title") or ""
        clean = _garden_clean_title(full)
        remark = "%s | %s | %.1fGB" % (fansub or "压制组", it.get("type") or "动画", sz)
        pro = it.get("provider") or "dmhy"
        pid = it.get("providerId") or it.get("id")
        vods.append({"vod_id": "g:%s:%s" % (pro, pid),
                     "vod_name": clean or full[:24],
                     "vod_pic": poster, "vod_remarks": remark})
    return vods

def garden_search(site, key, pg):
    pg = int(pg or 1)
    data = _garden_get(site, f"/resources?search={quote(key)}&pageSize=30&page={pg}")
    poster = _garden_poster(key) if (data or {}).get("resources") else ""
    return _garden_vods(data or {}, poster)

def garden_category(site, tid, pg, extend):
    pg = int(pg or 1)
    cat = (extend or {}).get("cateId") or ""
    q = f"/resources?pageSize=30&page={pg}"
    if cat and cat != "all" and re.fullmatch(r"[\u4e00-\u9fff]{2,4}", str(cat)):
        q += "&type=" + quote(cat)
    data = _garden_get(site, q)
    vods = _garden_vods(data or {})
    if vods:
        names = [v["vod_name"] for v in vods]
        try:
            ex = ThreadPoolExecutor(max_workers=6)
            futs = {ex.submit(_garden_poster, n): n for n in dict.fromkeys(names)}
            try:
                done, _ = wait(list(futs), timeout=6)
            finally:
                ex.shutdown(wait=False)
            pics = {futs[f]: f.result() for f in done if f.done() and not f.cancelled()}
            for v in vods:
                v["vod_pic"] = pics.get(v["vod_name"]) or ""
        except Exception:
            pass
    return vods

def garden_detail(site, real_id):
    parts = str(real_id).split(":")
    if len(parts) < 3:
        return {}, "", ""
    data = _garden_get(site, f"/detail/{parts[1]}/{parts[2]}")
    if not data:
        return {}, "", ""
    res = data.get("resource") or {}
    title = res.get("title") or ""
    fansub = ((res.get("fansub") or {}).get("name") or "")
    sz = (res.get("size") or 0) / 1073741824
    content = "%s | %.1fGB\n%s" % (fansub or "压制组", sz, title)
    pans = _extract_pans(json.dumps(data, ensure_ascii=False))
    return pans, _garden_clean_title(title) or title, content

def _dmhy_parse(site, html, poster=""):
    vods = []
    for m in re.finditer(r'<a\b([^>]*href=["\']([^"\']*/topics/view/[^"\']*)["\'][^>]*)>(.*?)</a>',
                         html or "", re.S | re.I):
        title = _strip_tags(m.group(3))
        if not title:
            continue
        href = m.group(2)
        url = href if href.startswith("http") else site["url"] + href
        vods.append({"vod_id": url, "vod_name": _garden_clean_title(title) or title[:24],
                     "vod_pic": poster, "vod_remarks": "动漫花园"})
    return vods[:40]

def dmhy_search(site, key, pg):
    html = http_get(site["session"], f"{site['url']}/topics/list?keyword={quote(key)}&page={pg}", timeout=15)
    poster = _garden_poster(key) if html else ""    # 同剧整页共用一张（复用花园缓存）
    return _dmhy_parse(site, html, poster)

def dmhy_category(site, tid, pg, extend):
    cat = (extend or {}).get("cateId") or ""
    if cat and cat != "all":
        url = f"{site['url']}/topics/list/sort_id/{cat}/page/{pg}"
    else:
        url = f"{site['url']}/topics/list?page={pg}"
    html = http_get(site["session"], url, timeout=15)
    return _dmhy_parse(site, html)

def dmhy_detail(site, real_id):
    html = http_get(site["session"], real_id, timeout=15)
    if not html:
        return {}, "", ""
    hm = re.search(r"<h[13][^>]*>(.*?)</h[13]>", html, re.S | re.I)
    title = _strip_tags(hm.group(1)) if hm else ""
    pans = _extract_pans(html)
    return pans, _garden_clean_title(title) or title, title

def _mix_dmhy_site(site):
    sub = site.get("_dmhy_sub")
    if not sub:
        sub = {"id": site["id"], "type": "dmhy", "site": site.get("dmhy_site") or [],
               "session": site["session"]}
        sub.setdefault('url', (sub['site'] or [''])[0])
        site["_dmhy_sub"] = sub
    return sub

def gardenmix_search(site, key, pg):
    out = []
    def _dmhy():
        try:
            vs = dmhy_search(_mix_dmhy_site(site), key, pg)
            for v in vs or []:
                v["vod_id"] = "dmhy::" + str(v.get("vod_id", ""))
                v["vod_remarks"] = "动漫花园 " + (v.get("vod_remarks") or "")
            return vs or []
        except Exception:
            return []
    with ThreadPoolExecutor(max_workers=2) as ex:
        f1 = ex.submit(garden_search, site, key, pg)
        f2 = ex.submit(_dmhy)
        try:
            out += f1.result() or []
        except Exception:
            pass
        out += f2.result()
    return out

def gardenmix_category(site, tid, pg, extend):
    ext = dict(extend or {})
    cat = ext.get("cateId") or ""
    if cat.startswith("d:"):
        ext["cateId"] = cat[2:]
        vs = dmhy_category(_mix_dmhy_site(site), tid, pg, ext)
        for v in vs or []:
            v["vod_id"] = "dmhy::" + str(v.get("vod_id", ""))
            v["vod_remarks"] = "动漫花园 " + (v.get("vod_remarks") or "")
        return vs or []
    if cat.startswith("g:"):
        ext["cateId"] = cat[2:]
    return garden_category(site, tid, pg, ext)

def shuangxing_search(site, key, pg):
    html = http_get(site["session"], f"{site['url']}/search/?keyword={quote(key)}&page={pg}")
    return _html_link_parse(site, html)

def shuangxing_category(site, tid, pg, extend):
    html = http_get(site["session"], f"{site['url']}/?page={pg}")
    return _html_link_parse(site, html)

def _html_link_parse(site, html):
    vods, seen = [], set()
    for m in re.finditer(r'<a\b([^>]*)>(.*?)</a>', html or "", re.S | re.I):
        href = _attr(m.group(1), "href")
        if not href or href.startswith(("javascript", "#", "mailto")):
            continue
        img_m = re.search(r"<img\b([^>]*)>", m.group(2), re.I)
        ia = img_m.group(1) if img_m else ""
        title = _strip_tags(m.group(2)) or _attr(ia, "alt") or _attr(m.group(1), "title")
        title = re.sub(r"\s+", " ", title).strip()
        if len(title) < 4:
            continue
        full = _abs(site["url"], href)
        if full in seen or full.rstrip("/") == site["url"]:
            continue
        seen.add(full)
        vods.append({"vod_id": full, "vod_name": title[:80],
                     "vod_pic": _attr(ia, "src") or _attr(ia, "data-src"),
                     "vod_remarks": ""})
    return vods[:60]

def page_detail_pans(site, page_url):
    html = http_get(site["session"], page_url, timeout=15)
    text = html
    text = re.sub(r"(https?://[^\s\"'<>]+)[\s\S]{0,30}?提取码[\s:：]*([a-zA-Z0-9]{4})",
                  lambda mm: mm.group(1) + "?pwd=" + mm.group(2), text)
    return _extract_pans(text), html

# ---------------- Spider：胶囊 / 全站搜索 / 详情展开 / 播放 ----------------
# 选集码 = 前缀 + base64url(json)，前缀区分引擎：U=UC Q=夸克 F=小飞机 L=蓝奏 Y=移动
_EP_PREFIX = {"UC": "U", "夸克": "Q", "小飞机": "F", "蓝奏": "L", "移动云盘": "Y"}
_LINK_TYPES = ("jike", "qupan", "mipan", "pansou", "dapanso", "psou", "yunso")
_CAT_FN = {}
_SEARCH_FN = {}

def _dispatch():
    if _CAT_FN:
        return
    _CAT_FN.update({
        "webshare": maccms_category, "wogg": maccms_category,
        "kkpan": kkpan_category, "jike": jike_category,
        "aipan": aipan_category, "zhinan": zhinan_category,
        "shuangxing": shuangxing_category, "gardenmix": gardenmix_category,
    })
    _SEARCH_FN.update({
        "webshare": maccms_search, "wogg": maccms_search,
        "kkpan": kkpan_search, "jike": jike_search, "aipan": aipan_search,
        "qupan": qupan_search, "pansou": pansou_search,
        "dapanso": dapanso_search, "psou": psou_search, "yunso": yunso_search,
        "mipan": mipan_search, "zhinan": zhinan_search,
        "shuangxing": shuangxing_search, "gardenmix": gardenmix_search,
    })

def _ep_encode(kind, item):
    payload = {k: item.get(k, "") for k in
               ("fid", "pwd_id", "share_fid_token", "link_id", "host", "file_name")}
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    return _EP_PREFIX[kind] + "~" + base64.urlsafe_b64encode(raw).decode().rstrip("=")

def _ep_decode(play_id):
    kind = {v: k for k, v in _EP_PREFIX.items()}.get(play_id[:1])
    if not kind or play_id[1:2] != "~":
        return "", {}
    raw = play_id[2:]
    raw += "=" * (-len(raw) % 4)
    try:
        return kind, json.loads(base64.urlsafe_b64decode(raw).decode())
    except Exception:
        return "", {}

_CN_NUM = {"零":0,"一":1,"二":2,"两":2,"三":3,"四":4,"五":5,"六":6,"七":7,"八":8,"九":9}
def _cn2int(t):
    t=(t or "").strip()
    if not t: return None
    if t.isdigit(): return int(t)
    if "十" in t:
        a,_,b=t.partition("十")
        return (_CN_NUM.get(a,1) if a else 1)*10+(_CN_NUM.get(b,0) if b else 0)
    if "百" in t:
        a,_,b=t.partition("百")
        return (_CN_NUM.get(a,1) if a else 1)*100+(_cn2int(b) or 0)
    return _CN_NUM.get(t)

_EP_PATTERNS = [
    re.compile(r"[Ss](\d{1,2})[Ee](\d{1,3})"),
    re.compile(r"第\s*(\d{1,3}|[零一二两三四五六七八九十百]+)\s*[季部]"),
    re.compile(r"第\s*(\d{1,3}|[零一二两三四五六七八九十百]+)\s*[集期话回]"),
    re.compile(r"\b[Ee][Pp]?\s*0*(\d{1,3})\b"),
    re.compile(r"\[(\d{1,3})\]"),
    re.compile(r"(?:^|[\s._\-\(（【])0*(\d{1,3})(?:[\s._\-\)）】]|$)"),
]
def _ep_num(fname):
    """文件名 -> (季, 集)；解析不到集返回 (季, None)。"""
    base = re.sub(r"\.[a-zA-Z0-9]{2,4}$", "", fname or "")
    m = _EP_PATTERNS[0].search(base)
    if m:
        return int(m.group(1)), int(m.group(2))
    season = 1
    m = _EP_PATTERNS[1].search(base)
    if m:
        season = _cn2int(m.group(1)) or 1
        base = base[:m.start()] + " " + base[m.end():]
    for rx in _EP_PATTERNS[2:]:
        m = rx.search(base)
        if m:
            n = _cn2int(m.group(1))
            if n and 0 < n < 1000:
                return season, n
    return season, None

def _sort_eps(items):
    """按季/集排序；同集多文件（多画质/重复）只留最大的；无集号的排最后。"""
    best, rest, seen_fid = {}, [], set()
    for it in items or []:
        fid = it.get("fid") or it.get("link_id") or ""
        if fid and fid in seen_fid:
            continue
        if fid:
            seen_fid.add(fid)
        season, ep = _ep_num(it.get("file_name", ""))
        it["_season"], it["_ep"] = season, ep
        if ep is None:
            rest.append(it)
            continue
        key = (season, ep)
        cur = best.get(key)
        if cur is None or int(it.get("size") or 0) > int(cur.get("size") or 0):
            best[key] = it
    numbered = [best[k] for k in sorted(best)]
    rest.sort(key=lambda x: (x.get("file_name") or ""))
    # 无集号里与已编号同名的重复文件去掉
    names = {(x.get("file_name") or "") for x in numbered}
    rest = [x for x in rest if (x.get("file_name") or "") not in names]
    return numbered + rest

def _ep_name(fname, idx, size=0, season=1, ep=None):
    base = re.sub(r"\.[a-zA-Z0-9]{2,4}$", "", fname or "").strip()
    if ep is None:
        season, ep = _ep_num(fname)
    if ep is not None:
        name = ("S%02d" % season if season and season > 1 else "") + "第%02d集" % ep
    elif re.search(r"[一-鿿]", base) and len(base) <= 24:
        name = base
    else:
        name = base[:20] or ("第%02d集" % idx)
    q = re.search(r"2160p|1080p|720p|[48][Kk]", base, re.I)
    parts = []
    if q:
        parts.append("4K" if q.group(0).lower() == "2160p" else q.group(0))
    try:
        sz = int(size or 0)
    except Exception:
        sz = 0
    if sz >= 1073741824:
        parts.append("%.1fG" % (sz / 1073741824))
    elif sz > 0:
        parts.append("%.0fM" % (sz / 1048576))
    ext = re.search(r"\.([a-zA-Z0-9]{2,4})$", (fname or "").strip())
    if ext:
        parts.append(ext.group(1).upper())
    if parts:
        name += "·".join(parts)
    return name.replace("$", " ").replace("#", " ").strip()

class Spider(_Base):
    SEARCH_TIMEOUT = 12

    def getName(self):
        return "免扫4K"

    def init(self, extend=""):
        if getattr(self, "_ready", False) and not extend:
            return
        try:
            ext = json.loads(extend) if isinstance(extend, str) and extend else (extend or {})
        except Exception:
            ext = {}
        if not isinstance(ext, dict):
            ext = {}
        _dispatch()
        self.uc = UCDrive(ext.get("uc_cookie", "") or ext.get("cookie", ""))
        self.quark = QuarkDrive(ext.get("quark_cookie", "") or ext.get("cookie", ""))
        self.fj = FeijipanDrive()
        self.lz = LanzouDrive()
        self.yd = YidongDrive()
        self.sites = {}
        for s in SITES:
            inst = dict(s)
            inst["session"] = make_session()
            inst["url"] = s["site"][0]
            self.sites[s["id"]] = inst
        self.accel_on = str(ext.get("accel", 1)) != "0"
        self._accel = LocalStreamProxy.instance()
        self._accel.thread = 96
        self._slow_cache = {}
        self._proxy_ok_at = 0
        self._k4_sess = make_session()
        self._k4_detail_cache = {}
        self._k4_play_cache = {}
        self._play_cache = {}
        self._ready = True

    # ---------- 基础 ----------
    def isVideoFormat(self, url):
        return str(url or "").lower().endswith(VIDEO_EXT)

    def manualVideoCheck(self):
        return False

    def _pic_wrap(self, pic, referer=""):
        # 同网盘聚合原版：封面原样直连，不走壳代理、不拼
        # @Referer/@User-Agent 后缀（Koreplay 不认该格式会空白，
        # 壳代理回包还会闪退 NanoHTTPD Status null，真机实测）。
        return (pic or "").strip()

    def localProxy(self, params):
        return []

    def destroy(self):
        pass

    @staticmethod
    def _dead(site):
        return time.time() < site.get("_dead_until", 0)

    @staticmethod
    def _parallel(items, fn, timeout):
        merged = []
        ex = ThreadPoolExecutor(max_workers=max(1, len(items)))
        try:
            futs = [ex.submit(fn, it) for it in items]
            done, _ = wait(futs, timeout=timeout)
            for f in done:
                try:
                    merged.extend(f.result() or [])
                except Exception:
                    pass
        finally:
            ex.shutdown(wait=False)
        return merged

    def _tag(self, v, sid, site=None):
        if v.get("vod_pic"):
            v["vod_pic"] = self._pic_wrap(
                v["vod_pic"], ((site or {}).get("url") or "") + "/")
        v["vod_id"] = "%s@%s" % (sid, v.get("vod_id", ""))
        v["vod_remarks"] = ("%s | %s" % (sid, v.get("vod_remarks", ""))).strip(" |")
        name = (v.get("vod_name") or "").strip()
        if name and not name.startswith("http") and "_t=" not in v["vod_id"]:
            if any(rx.search(v["vod_id"]) for _, rx in PAN_RES):
                v["vod_id"] += ("&" if "?" in v["vod_id"] else "?") + "_t=" + quote(name, safe="")


    # ---------- 榜单分类排（同网盘聚合原版：影探 nav 分类） ----------
    K4_HOSTS = ("http://fkcms.lyyytv.cn", "http://cms.lyyytv.cn")
    _k4_cls = (0, [])
    def _k4_api(self, path, params):
        from urllib.parse import urlencode
        q = urlencode(params or {})
        for host in self.K4_HOSTS:
            try:
                r = self._k4_sess.get("%s/api.php/app/%s?%s" % (host, path, q),
                    headers={"User-Agent": "okhttp/4.12.0",
                             "Accept-Encoding": "identity"}, timeout=12)
                if getattr(r, "status_code", 200) != 200:
                    continue
                d = r.json()
                if isinstance(d, dict) and str(d.get("code", "1")) in ("1", "200"):
                    return d
            except Exception:
                continue
        return {}
    def _k4_classes(self):
        ts, cached = type(self)._k4_cls
        if cached and time.time() - ts < 21600:
            return cached
        out, seen = [], set()
        for it in self._k4_api("nav", {"token": ""}).get("list") or []:
            tid, name = str(it.get("type_id", "")).strip(), str(it.get("type_name", "")).strip()
            if not tid or not name or tid in seen:
                continue
            if len(name) <= 2 and re.match(r"^[\u2460-\u2473\s]+$", name):
                continue
            if any(w in name for w in ("无损音乐", "音乐", "专辑", "MV")):
                continue
            seen.add(tid); out.append((tid, name))
        out = out[:30] or [("1", "最新电影")]
        type(self)._k4_cls = (time.time(), out)
        return out
    def _k4_vods(self, tid, pg, limit="18"):
        d = self._k4_api("video", {"tid": tid, "pg": str(pg), "limit": str(limit)})
        out = []
        for it in d.get("list") or []:
            name = (it.get("vod_name") or "").strip()
            if not name:
                continue
            out.append({"vod_id": "k4:" + str(it.get("vod_id", "")),
                        "vod_name": name,
                        "vod_pic": self._pic_wrap(it.get("vod_pic") or ""),
                        "vod_remarks": it.get("vod_remarks") or ""})
        return out, d

    # ---------- 首页：只用影探分类排，同网盘聚合原版 ----------
    # 网盘站点不进分类排，全部在搜索/详情里自动补位。
    def homeContent(self, filter):
        return {"class": [{"type_id": "k4_" + t, "type_name": n}
                          for t, n in self._k4_classes()],
                "filters": {}}

    def homeVideoContent(self):
        try:
            vods, _ = self._k4_vods("1", 1, "30")
        except Exception:
            vods = []
        return {"list": vods[:30]}

    # ---------- 分类：点胶囊看该站 ----------
    def _with_mirrors(self, site, fn):
        mirrors = site.get("site") or [site["url"]]
        start = mirrors.index(site["url"]) if site["url"] in mirrors else 0
        last = None
        for u in mirrors[start:] + mirrors[:start]:
            site["url"] = u
            try:
                return fn()
            except Exception as e:
                last = e
        raise last or RuntimeError("no mirror")

    def _category(self, site, tid, pg, extend):
        if self._dead(site):
            return []
        fn = _CAT_FN.get(site["type"])
        if not fn:
            return []
        try:
            vods = self._with_mirrors(
                site, lambda: fn(site, tid, int(pg or 1), extend or {})) or []
        except Exception:
            site["_dead_until"] = time.time() + 60
            return []
        for v in vods:
            self._tag(v, site["id"], site)
        return vods

    def categoryContent(self, tid, pg, filter, extend):
        if isinstance(extend, str):
            try:
                extend = json.loads(extend) if extend else {}
            except Exception:
                extend = {}
        if str(tid).startswith("k4_"):
            vods, d = self._k4_vods(str(tid)[3:] or "1", int(pg or 1))
            return {"list": vods, "page": int(pg or 1),
                    "pagecount": int(d.get("pagecount") or 999),
                    "limit": int(d.get("limit") or 18), "total": int(d.get("total") or 0)}
        site = self.sites.get(tid)
        if not site:
            return {"list": [], "page": int(pg or 1), "pagecount": 1, "limit": 90, "total": 0}
        vods = self._category(site, tid, pg, extend)
        return {"list": vods, "page": int(pg or 1), "pagecount": 999,
                "limit": 90, "total": 999999}

    # ---------- 搜索：一次搜全部 22 站 ----------
    def _search_one(self, site, key, pg):
        if self._dead(site):
            return []
        fn = _SEARCH_FN.get(site["type"])
        if not fn:
            return []
        try:
            vods = self._with_mirrors(
                site, lambda: fn(site, key, int(pg or 1))) or []
        except Exception:
            site["_dead_until"] = time.time() + 60
            return []
        for v in vods:
            self._tag(v, site["id"], site)
        return vods

    def searchContent(self, key, quick, pg="1"):
        out = []
        try:  # 影探命中快，排前面（同原版）
            d = self._k4_api("search", {"text": str(key or ""), "pg": str(pg or 1)})
            for it in d.get("list") or []:
                name = (it.get("vod_name") or "").strip()
                if name:
                    out.append({"vod_id": "k4:" + str(it.get("vod_id", "")),
                                "vod_name": name,
                                "vod_pic": self._pic_wrap(it.get("vod_pic") or ""),
                                "vod_remarks": it.get("vod_remarks") or ""})
        except Exception:
            pass
        out += self._parallel(list(self.sites.values()),
                              lambda s: self._search_one(s, key, pg),
                              self.SEARCH_TIMEOUT)
        return {"list": out, "page": int(pg or 1) if str(pg or "1").isdigit() else 1,
                "pagecount": 9999, "limit": max(1, len(out)), "total": len(out)}

    # ---------- 详情：提取盘链 → 展开免登线路 ----------
    def _detail_pans(self, site, real_id):
        t = site["type"]
        if t in ("webshare", "wogg"):
            pans, raw = maccms_detail_pans(site, real_id)
            hm = re.search(r"<h1[^>]*>(.*?)</h1>|<title[^>]*>(.*?)</title>", raw or "", re.S | re.I)
            title = _strip_tags((hm.group(1) or hm.group(2)) if hm else "")
            im = re.search(r'class="[^"]*(?:module-item-pic|video-cover)[^"]*"[^>]*>\s*<img\b([^>]*)>',
                           raw or "", re.I)
            pic = ""
            if im:
                pic = _attr(im.group(1), "data-src") or _attr(im.group(1), "src")
            return pans, title, pic, ""
        if t == "kkpan":
            pans, content = kkpan_detail(site, real_id)
            return pans, content, "", ""
        if t == "aipan":
            pans, content = aipan_detail(site, real_id)
            return pans, "", "", content
        if t == "gardenmix":
            if real_id.startswith("dmhy::"):
                pans, title, content = dmhy_detail(_mix_dmhy_site(site), real_id[6:])
            else:
                pans, title, content = garden_detail(site, real_id)
            return pans, title, _garden_poster(title) if title else "", content
        if t in _LINK_TYPES:
            pans = {}
            for name, rx in PAN_RES:
                if rx.search(real_id):
                    pans[name] = [real_id]
            return pans, _LINK_TITLES.get(real_id, ""), "", ""
        pans, raw = page_detail_pans(site, real_id)
        hm = re.search(r"<h[14][^>]*>(.*?)</h[14]>|<title[^>]*>(.*?)</title>", raw or "", re.S | re.I)
        title = _strip_tags((hm.group(1) or hm.group(2)) if hm else "")
        return pans, title, "", ""

    def _expand(self, kind, link):
        try:
            if kind == "UC":
                return self.uc.list_videos(link, limit=500) or []
            if kind == "夸克":
                return self.quark.list_videos(link, limit=500) or []
            if kind == "小飞机":
                return self.fj.list_videos(link, limit=200) or []
            if kind == "蓝奏":
                return self.lz.list_videos(link, limit=200) or []
            if kind == "移动云盘":
                return self.yd.list_videos(link, limit=200, depth=4) or []
        except Exception:
            return []
        return []

    def _build_vod(self, vod_id, title, pic, content, pans):
        # 同原版：串行展开（并行打这几家API会整片失败/限流，线路就缺/错），
        # 不限链接条数（原重写版每种只取4条，好线路会被截掉）。
        by_kind, first_names = {}, []
        for kind in FREE_KINDS:
            for link in pans.get(kind) or []:
                items = self._expand(kind, link)
                if not items and kind in ("小飞机", "蓝奏", "移动云盘"):
                    for _ in range(2):  # 这三家对高频敏感，失败重试（同原版）
                        time.sleep(0.8)
                        items = self._expand(kind, link)
                        if items:
                            break
                if items:
                    by_kind.setdefault(kind, []).append(items)
                    if not first_names:
                        first_names = [it.get("file_name", "") for it in items[:5]]
        play_from, play_url = [], []
        for kind in FREE_KINDS:
            groups = sorted(by_kind.get(kind, []), key=len, reverse=True)
            for i, items in enumerate(groups):
                items = _sort_eps(items)
                eps = ["%s$%s" % (_ep_name(it.get("file_name"), n + 1, it.get("size"),
                                            it.get("_season", 1), it.get("_ep")),
                                  _ep_encode(kind, it))
                       for n, it in enumerate(items)]
                label = {"UC": "UC无限", "夸克": "夸克无限",
                         "蓝奏": "蓝奏云"}.get(kind, kind)
                play_from.append("%s%d集#%d" % (label, len(eps), i + 1))
                play_url.append("#".join(eps))
        if not play_from:
            play_from = ["提示"]
            play_url = ["分享已失效或仅有百度等需登录网盘，请换一条$none"]
        if not title or title.startswith("http"):
            title = _best_show_name(first_names) or "网盘资源"
        return {"vod_id": vod_id, "vod_name": title, "vod_pic": self._pic_wrap(pic),
                "vod_content": content,
                "vod_play_from": "$$$".join(play_from),
                "vod_play_url": "$$$".join(play_url)}

    def _pan_detail(self, array):
        if not array:
            return {"list": []}
        vod_id = str(array[0])
        if vod_id.startswith("k4:"):
            return self._k4_detail(vod_id[3:])
        if "@" not in vod_id:
            pans = {}
            for name, rx in PAN_RES:
                if rx.search(vod_id):
                    pans[name] = [vod_id]
            if not pans:
                return {"list": [{"vod_id": vod_id, "vod_name": vod_id, "vod_pic": "",
                                  "vod_play_from": "直连$$$嗅探$$$解析",
                                  "vod_play_url": "播放$%s$$$播放$%s$$$播放$%s"
                                                  % (vod_id, vod_id, vod_id)}]}
            return {"list": [self._build_vod(vod_id, "", "", "", pans)]}
        if vod_id.startswith("k4@"):  # 旧版历史记录兼容：按剧名搜影探
            title = unquote(vod_id[3:])
            d = self._k4_api("search", {"text": title, "pg": "1"})
            for it in d.get("list") or []:
                if self._name_like(title, it.get("vod_name") or ""):
                    return self._k4_detail(str(it.get("vod_id")))
            return {"list": [{"vod_id": vod_id, "vod_name": title, "vod_pic": "",
                              "vod_play_from": "提示", "vod_play_url": "未搜到可用线路$none"}]}
        sid, real_id = vod_id.split("@", 1)
        m = re.search(r"[?&]_t=([^&]*)$", real_id)
        tagged = unquote(m.group(1)) if m else ""
        if m:
            real_id = real_id[:m.start()]
        site = self.sites.get(sid)
        if not site:
            return {"list": []}
        try:
            pans, title, pic, content = self._with_mirrors(
                site, lambda: self._detail_pans(site, real_id))
        except Exception:
            return {"list": []}
        if not pans:
            return {"list": [{"vod_id": vod_id, "vod_name": title or tagged or sid,
                              "vod_pic": pic, "vod_play_from": "提示",
                              "vod_play_url": "未找到网盘链接$none"}]}
        vod = self._build_vod(vod_id, title or tagged, pic, content, pans)
        extra = self._k4_groups_by_name(vod.get("vod_name") or "")
        if extra:  # 网盘详情补影探4K线，测速排序（同原版）
            groups = []
            froms = str(vod.get("vod_play_from") or "").split("$$$")
            urls = str(vod.get("vod_play_url") or "").split("$$$")
            for i, g in enumerate(urls):
                eps = [e for e in str(g).split("#") if "$" in e and not e.endswith("$none")]
                if eps:
                    groups.append(((froms[i] if i < len(froms) else "网盘").strip(), eps))
            ranked = self._rank_groups(groups + extra)
            if ranked:
                vod["vod_play_from"] = "$$$".join(x[1] for x in ranked)
                vod["vod_play_url"] = "$$$".join("#".join(x[2]) for x in ranked)
        return {"list": [vod]}

    # ---------- 播放：现取免登直链 ----------
    def _quark_fresh_link(self, pwd_id, fid, fid_token=""):
        """拿当前会话有效的夸克直链 => (url, headers, size)；token 失效自动重列分享换新。"""
        info = {}
        if fid_token:
            try:
                info = self.quark.download_info(pwd_id, fid, fid_token) or {}
            except Exception:
                info = {}
        if not info.get("url"):
            try:
                for x in self.quark.list_videos(
                        "https://pan.quark.cn/s/%s" % pwd_id, limit=300):
                    if x.get("fid") == fid:
                        info = self.quark.download_info(
                            pwd_id, fid, x["share_fid_token"]) or {}
                        break
            except Exception:
                pass
        dl = (info or {}).get("url") or ""
        if not dl:
            return "", {}, 0
        h = {"User-Agent": PC_UA, "Accept-Encoding": "identity",
             "Referer": "https://pan.quark.cn"}
        try:
            ck = self.quark.cookie_header()
        except Exception:
            ck = ""
        if ck:
            h["Cookie"] = ck
        return dl, h, int((info or {}).get("size") or 0)

    def _slow_link(self, url, headers, probe=98304, budget=0.35):
        """探直链是否被限速（96KB>0.35s 为慢），结果缓存30分钟防 CDN 命中误判。"""
        ent = self._slow_cache.get(url)
        if ent and time.time() - ent[1] < 1800:
            return ent[0]
        slow = True
        try:
            h = dict(headers)
            h["Range"] = "bytes=0-%d" % (probe - 1)
            t0 = time.time()
            r = requests.get(url, headers=h, stream=True, timeout=(6, 10))
            if r.status_code in (200, 206):
                got = 0
                for c in r.iter_content(32768):
                    if c:
                        got += len(c)
                    if got >= probe:
                        break
                slow = got > 0 and (time.time() - t0) > budget
            try:
                r.close()
            except Exception:
                pass
        except Exception:
            pass
        self._slow_cache[url] = (slow, time.time())
        return slow

    def _proxy_alive(self, sid, timeout=5):
        """代理自检不过就不给播放器代理地址；通过后5分钟内信任。"""
        if time.time() - getattr(self, "_proxy_ok_at", 0) < 300:
            return True
        if time.time() - getattr(self, "_proxy_fail_at", 0) < 60:
            return False
        try:
            sess = requests.Session()
            try:
                sess.trust_env = False
            except Exception:
                pass
            r = sess.get("%s/probe/%s" % (self._accel.base_url(), sid),
                         timeout=timeout, stream=True)
            ok = r.status_code == 200
            try:
                r.close()
            except Exception:
                pass
            if ok:
                self._proxy_ok_at = time.time()
            else:
                self._proxy_fail_at = time.time()
            return ok
        except Exception:
            self._proxy_fail_at = time.time()
            return False

    def _quark_play(self, it):
        """夸克播放：游客直链单连接限速，默认走本地并发代理；任何失败回退裸直链。"""
        pwd_id, fid = it.get("pwd_id", ""), it.get("fid", "")
        dl, headers, size = self._quark_fresh_link(
            pwd_id, fid, it.get("share_fid_token", ""))
        if not dl:
            return {"parse": 0, "msg": "夸克直链获取失败，请重试或换集"}
        direct = {"parse": 0, "url": dl, "header": headers}
        if not getattr(self, "accel_on", True):
            return direct
        try:
            if self.quark.cookie and not self._slow_link(dl, headers):
                return direct
            refresh = lambda: self._quark_fresh_link(pwd_id, fid)[:2]
            sid = self._accel.register(dl, headers, size, refresh=refresh)
            if not sid or not self._proxy_alive(sid):
                return direct
            return {"parse": 0,
                    "url": "%s/s/%s" % (self._accel.base_url(), sid),
                    "header": {"User-Agent": PC_UA}}
        except Exception:
            return direct


    # ---------- 影探4K层（同网盘聚合原版） ----------
    K4_PARSE_HOSTS = ("4kzj.lyyytv.cn", "yjy.lyyytv.cn", "fys.lyyytv.cn")
    K4_COMBOS = ((0, 10), (2, 16), (1, 12), (0, 9), (1, 9), (0, 8))
    K4_HOST_RE = re.compile(r"(?:^|\.)(?:ym4kjx|hd4kjx|sd4kjx|mm4kjx|mv4kjx|vk4kjx)\.lyyyt(?:v|w)\.cn$", re.I)
    K4_CLOUD_RE = re.compile(r"(?:cmecloud\.cn|pan\.wo\.cn|telecomjs\.com|189\.cn|yuntong\.pan|wo\.cn)$", re.I)

    @staticmethod
    def _name_like(a, b):
        def norm(x):
            x = re.sub(r"[\[\(（【].*?[\]\)）】]", "", str(x or ""))
            return re.sub(r"[^\w\u4e00-\u9fa5]", "", x).lower()
        x, y = norm(a), norm(b)
        if not x or not y:
            return False
        if x in y or y in x:
            return True
        try:
            return difflib.SequenceMatcher(None, x, y).ratio() > 0.62
        except Exception:
            return False

    def _k4_is_4k(self, url):
        u = str(url or "").strip()
        if not u.startswith("http"):
            return False
        host = (u.split("/")[2].split(":")[0] if "//" in u else "").lower()
        return bool(host and (self.K4_HOST_RE.search(host) or self.K4_CLOUD_RE.search(host)))

    def _k4_meta(self, vid):
        data = self._k4_api("video_detail", {"id": str(vid)})
        item = data.get("data")
        if not isinstance(item, dict):
            return None, []
        vod = {k: v for k, v in item.items() if k != "vod_url_with_player"}
        sources = []
        players = item.get("vod_url_with_player")
        if isinstance(players, list) and players:
            for p in players:
                if isinstance(p, dict) and p.get("url"):
                    sources.append((str(p.get("name") or p.get("code") or "").strip(),
                                    str(p.get("url"))))
        if not sources:
            froms = str(vod.get("vod_play_from") or "").split("$$$")
            gs = str(vod.get("vod_play_url") or "").split("$$$")
            for i, g in enumerate(gs):
                sources.append((froms[i] if i < len(froms) else "线路%d" % (i + 1), g))
        groups = []
        for name, group in sources:
            pairs = [p for p in str(group).split("#") if "$" in p]
            eps = []
            for pair in pairs:
                ep_name, ep_url = pair.split("$", 1)
                ep_url = ep_url.strip()
                if ep_url and self._k4_is_4k(ep_url):
                    eps.append("%s$k4:%s" % (ep_name.strip(), ep_url))
            if not eps or (len(pairs) > 1 and len(eps) == 1):
                continue
            nm = re.sub(r"[$#]", " ", name).strip() or "高码云"
            if "4K" not in nm.upper():
                nm = "4K·" + nm
            groups.append((nm, eps))
            if len(groups) >= 2:
                break
        return vod, groups

    def _k4_detail(self, vid):
        ck = "vod|" + str(vid)
        hit = self._k4_detail_cache.get(ck)
        if hit and time.time() - hit[0] < (hit[2] if len(hit) > 2 else 300):
            return {"list": [dict(hit[1])]}
        vod, groups = self._k4_meta(vid)
        if vod is None:
            return {"list": []}
        name = str(vod.get("vod_name") or "")
        budget = 3.0 if groups else 12.0
        pan_groups = []
        pool = ThreadPoolExecutor(max_workers=2)
        try:
            f_pan = pool.submit(self._pan_groups_by_name, name, 2, budget)
            f_warm = pool.submit(self._warm_k4, groups)
            try:
                pan_groups = f_pan.result(timeout=budget + 12) or []
            except Exception:
                pan_groups = []
            try:
                f_warm.result(timeout=1)
            except Exception:
                pass
        except Exception:
            pan_groups = []
        finally:
            pool.shutdown(wait=False)
        merged = list(groups) + list(pan_groups)
        ranked = self._rank_groups(merged)
        if not ranked and merged:
            ranked = [(0, g[0], g[1]) for g in merged]
        if ranked:
            vod["vod_play_from"] = "$$$".join(x[1] for x in ranked)
            vod["vod_play_url"] = "$$$".join("#".join(x[2]) for x in ranked)
        else:
            vod["vod_play_from"] = ""
            vod["vod_play_url"] = ""
            vod["vod_content"] = "⚠ 本片暂时没有可播线路：影探没给完整 4K 片源，网盘也没搜到同名资源。"
        self._k4_detail_cache[ck] = (time.time(), dict(vod), 600 if ranked else 120)
        return {"list": [vod]}

    def _warm_k4(self, groups):
        def one(g):
            try:
                pid = g[1][0].split("$", 1)[1] if g[1] else ""
                if pid:
                    self.playerContent("", pid, [])
            except Exception:
                pass
        if groups:
            try:
                with ThreadPoolExecutor(max_workers=min(3, len(groups))) as ex:
                    list(ex.map(one, groups))
            except Exception:
                pass

    def _k4_groups_by_name(self, name):
        if not name or len(name) < 2:
            return []
        try:
            data = self._k4_api("search", {"text": name, "pg": "1"})
        except Exception:
            return []
        for it in data.get("list") or []:
            if isinstance(it, dict) and self._name_like(name, it.get("vod_name") or ""):
                _, groups = self._k4_meta(str(it.get("vod_id")))
                if groups:
                    return groups[:2]
        return []

    def _pan_groups_by_name(self, name, limit=2, budget=4.0):
        if not name or len(name) < 2:
            return []
        key = "pan|" + name
        hit = self._k4_detail_cache.get(key)
        if hit and time.time() - hit[0] < (hit[2] if len(hit) > 2 else 900):
            return hit[1]
        vids = []
        try:
            def _one(site):
                try:
                    vs = self._search_one(site, name, "1") or []
                except Exception:
                    return []
                return [v for v in vs if isinstance(v, dict)]
            ex = ThreadPoolExecutor(max_workers=len(self.sites) or 1)
            futs = [ex.submit(_one, site) for site in list(self.sites.values())]
            try:
                for f in as_completed(futs, timeout=budget):
                    try:
                        for v in f.result() or []:
                            vid = v.get("vod_id")
                            if vid and vid not in vids and self._name_like(
                                    name, v.get("vod_name") or ""):
                                vids.append(vid)
                    except Exception:
                        pass
                    if len(vids) >= max(2, limit * 2):
                        break
            except Exception:
                pass
            ex.shutdown(wait=False)
        except Exception:
            return []
        fast_first = ("趣盘", "盘搜", "盘搜2", "盘搜3", "大盘搜", "小云搜", "皮搜",
                      "即刻", "觅盘", "爱盼", "欧歌", "多多")
        vids.sort(key=lambda v: 0 if str(v).split("@")[0] in fast_first else 1)
        vids = list(dict.fromkeys(vids))
        groups = []
        def one(vid):
            try:
                d = self._pan_detail([vid]) or {}
            except Exception:
                return None
            lst = d.get("list") or []
            if not lst:
                return None
            v = lst[0]
            froms = str(v.get("vod_play_from") or "").split("$$$")
            urls = str(v.get("vod_play_url") or "").split("$$$")
            sid = str(vid).split("@")[0]
            for i, g in enumerate(urls):
                eps = [e for e in str(g).split("#") if "$" in e and not e.endswith("$none")]
                if eps:
                    return ("%s·%s" % (sid, (froms[i] if i < len(froms) else "网盘").strip()), eps)
            return None
        def run(batch):
            got = []
            if batch:
                try:
                    with ThreadPoolExecutor(max_workers=min(limit, len(batch))) as ex:
                        for g in ex.map(one, batch[:limit]):
                            if g:
                                got.append(g)
                except Exception:
                    pass
            return got
        if vids:
            groups = run(vids[:limit])
            if not groups and len(vids) > limit:
                groups = run(vids[limit:limit * 2])
        self._k4_detail_cache[key] = (time.time(), groups, 900 if groups else 120)
        if len(self._k4_detail_cache) > 60:
            for k in list(self._k4_detail_cache.keys())[:30]:
                self._k4_detail_cache.pop(k, None)
        return groups

    def _rank_groups(self, groups):
        if not groups:
            return []
        def probe(g):
            label, eps = g
            pid = eps[0].split("$", 1)[1] if "$" in eps[0] else ""
            if not pid:
                return (99999, label, eps)
            t0 = time.time()
            try:
                p = self.playerContent("", pid, []) or {}
                if not str(p.get("url") or ""):
                    return (99999, label, eps)
                return (int((time.time() - t0) * 1000), label, eps)
            except Exception:
                return (99999, label, eps)
        uniq, seen = [], set()
        for g in groups:
            k = g[1][0].split("$", 1)[-1] if g[1] else ""
            sig = (g[0], len(g[1]), k[:80])
            if sig not in seen:
                seen.add(sig); uniq.append(g)
        res = []
        try:
            with ThreadPoolExecutor(max_workers=min(6, len(uniq))) as ex:
                for ms, label, eps in ex.map(probe, uniq):
                    if ms < 99999:
                        res.append((ms, label, eps))
        except Exception:
            return []
        res.sort(key=lambda x: x[0])
        out, seen_label = [], set()
        for ms, label, eps in res:
            if label not in seen_label:
                seen_label.add(label)
                out.append((ms, "%s %.1fs" % (label, ms / 1000.0), eps))
        return out

    def _k4_play(self, raw):
        raw = str(raw or "").strip()
        headers = {"User-Agent": MOBILE_UA, "Accept": "*/*"}
        if not raw.startswith("http"):
            return {"parse": 0, "url": "", "header": headers}
        hit = self._k4_play_cache.get(raw)
        if hit and time.time() - hit[0] < 300:
            return {"parse": 0, "url": hit[1], "header": headers}
        host = (raw.split("/")[2].split(":")[0] if "//" in raw else "").lower()
        url = raw if self.K4_CLOUD_RE.search(host) else self._k4_resolve(raw)
        if url:
            self._k4_play_cache[raw] = (time.time(), url)
            if len(self._k4_play_cache) > 200:
                for k in list(self._k4_play_cache.keys())[:100]:
                    self._k4_play_cache.pop(k, None)
        return {"parse": 0, "url": url or "", "header": headers}

    def _k4_resolve(self, raw):
        raw = re.sub(r"(lyyyt(?:v|w)\.cn/d/file/)[0-9a-fA-F]*([0-9a-fA-F]{32})(?:/[^?#]*)?",
                     r"\1\2/v.mp4", raw, count=1)
        quoted = quote(raw, safe="!'()*")
        for hi, pid in self.K4_COMBOS:
            target = "http://%s/api/index?appid=10001&videoUrl=%s&parsesId=%d" % (
                self.K4_PARSE_HOSTS[hi], quoted, pid)
            for rnd in range(2):
                if rnd:
                    time.sleep(0.3)
                try:
                    r = self._k4_sess.get(target, headers={
                        "User-Agent": "okhttp/4.12.0",
                        "Accept-Encoding": "identity"}, timeout=8)
                    got = self._k4_decode(r.text)
                    if got:
                        return got
                except Exception:
                    continue
        return ""

    @staticmethod
    def _k4_decode(body):
        text = str(body or "").strip()
        if text.startswith("{"):
            try:
                obj = json.loads(text)
                text = str(obj.get("url") or obj.get("playUrl") or "").strip()
            except Exception:
                return ""
        if not text.startswith("http"):
            return ""
        if text.startswith("https://baidu.con/"):
            rest = text[len("https://baidu.con/"):]
            if len(rest) <= 16:
                return ""
            key = rest[:16].encode()
            try:
                raw = re.sub(r"\s+", "", rest[16:])
                raw += "=" * (-len(raw) % 4)
                cipher = base64.b64decode(raw)
                plain = AES.new(key, AES.MODE_CBC, key).decrypt(cipher)
                if plain and 0 < plain[-1] <= 16:
                    plain = plain[:-plain[-1]]
                result = plain.decode("utf-8", "ignore").strip()
                return result if result.startswith("http") else ""
            except Exception:
                return ""
        return text

    def detailContent(self, array):
        return self._pan_detail(array)

    def playerContent(self, flag, play_id, vipFlags):
        play_id = str(play_id or "")
        hit = self._play_cache.get(play_id)
        if hit and time.time() - hit[0] < 120 and play_id:
            return dict(hit[1])
        rst = self._player_content(flag, play_id, vipFlags)
        if rst and rst.get("url") and play_id:
            self._play_cache[play_id] = (time.time(), dict(rst))
            if len(self._play_cache) > 200:
                for k in list(self._play_cache.keys())[:100]:
                    self._play_cache.pop(k, None)
        return rst

    def _player_content(self, flag, play_id, vipFlags):
        if play_id.startswith("k4:"):
            return self._k4_play(play_id[3:])
        if flag == "直连":
            return {"parse": 0, "url": play_id}
        if flag == "嗅探":
            return {"parse": 1, "url": play_id}
        if flag == "解析":
            return {"parse": 2, "jx": 1, "url": play_id}
        if play_id == "none" or not play_id:
            return {"parse": 0, "msg": "该分享已失效或为需登录网盘，请换线路"}
        if play_id.startswith("http"):
            for name, rx in PAN_RES:
                if name in FREE_KINDS and rx.search(play_id):
                    items = self._expand(name, play_id)
                    if items:
                        return self.playerContent(flag, _ep_encode(name, items[0]), vipFlags)
                    return {"parse": 0, "msg": "%s分享解析失败，请重试" % name}
            return {"parse": 0, "msg": "该网盘需登录，暂不支持免登播放"}
        kind, it = _ep_decode(play_id)
        if not kind:
            return {"parse": 0, "msg": "无法识别的播放地址"}
        try:
            if kind == "UC":
                rst = self.uc.play_anonymous(it["pwd_id"], it["fid"],
                                             it["share_fid_token"])
            elif kind == "夸克":
                rst = self._quark_play(it)
            elif kind == "小飞机":
                rst = self.fj.play(it["fid"], it["link_id"])
            elif kind == "蓝奏":
                rst = self.lz.play(it["fid"], it["host"])
            else:
                rst = self.yd.play(it["fid"], it["link_id"])
        except Exception as e:
            return {"parse": 0, "msg": "%s解析失败: %s" % (kind, e)}
        if rst and rst.get("url"):
            if re.search(r"\.iso(?:$|[?#])", it.get("file_name", ""), re.I):
                rst["format"] = "video/x-iso"
            return rst
        return {"parse": 0, "msg": (rst or {}).get("msg") or "%s直链获取失败，请重试或换集" % kind}
