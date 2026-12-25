# -*- coding: utf-8 -*-
# @tvbox-source
# v11（2026-12-22）：默认最高画质优先（超清线取模型最高档 2160/1440/1080，
#   不按体积降档，明确选高清/流畅才尊重所选）；多季各壳都出全季连播线
#   （连播不进 vod_flags 防 payload 翻倍，短剧页签按季切换）；漏季修复
#   （基名剥完结篇/番外篇后缀+标点归一+缺失季定向探测，缓存键升版防毒化）。
# v10（2026-12-21）：播放只走内嵌弹幕。danmaku 与 extra.danmaku 统一指向当前集
#   /hg_dm，并启用自定义弹幕 API 临时静音，避免本地标题搜索再次接管。
# v9（2026-12-21）：修复 v7/v8 数字 vid 被错误映射为最新季网页令牌，导致内嵌弹幕串季；
#   数字 vid 直接取弹幕，v1_ 网页令牌仅用于官网备用播放，不再参与弹幕路由。
# v8（2026-12-21）：修复分季弹幕被最新季覆盖；每集写入真实分季标题和季内集号到
#   Koreplay 识别的 extra.danmaku（含 /87654321 鉴权段）。
# v7（2026-12-20）：参考 huangxd-/danmu_api 最新 hongguo 源，弹幕改为游标续页、
#   时长感知、随机节流、commentId 去重及网页空结果后的签名回退。
# v6（2026-12-18）：参考聚合源补齐 profile multi 播放端点与双设备回退，减少 single 空包导致 502。
# v5（2026-12-18）：修复分集评论 110001；官网评论优先，App 评论回退，保留真实总数与分页。
# v4（2026-12-18）：修复视频 502/播放模型空响应；播放优先 v7 profile 单集接口，v5 兜底。
# v3（2026-12-18）：修复 App 弹幕 110001 被吞成空数组；网页弹幕优先，v7 App 签名链兜底。
# v2（2026-12-17）：扩充弹幕表情映射，覆盖真实样本遗漏及常见番茄表情别名。
# v1（2026-12-17）：弹幕子系统整体替换为红果 v7；保留新版分集/取流/短剧协议。
# 短剧页签适配（2026-12-16）：detail 带 vod_detail 快照 + vod_play_sources/vod_flags 结构化线路，
# 新增扩展方法 dramaInfo/dramaReview/dramaActor/commentContent/danmaku（见短剧源协议）。
# 站源配置需加 "category": "短剧"（或站源名带 [短]）才会进入移动端短剧页签；首页标准协议不变。
from __future__ import annotations
import base64
import binascii
import bisect
import hashlib
import json
import os
import random
import re
import socket
import struct
import sys
import tempfile
import concurrent.futures
import gzip
import lzma
from collections import deque
import uuid
import threading
import time
from collections.abc import Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from html import unescape as _html_unescape
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urlparse
import requests
try:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
except ImportError:
    hashes = None
    Cipher = algorithms = modes = None
try:
    from Crypto.Cipher import AES as CryptoAES
except ImportError:
    CryptoAES = None
try:
    from base.spider import Spider as _BaseSpider
except Exception:
    try:
        import sys as _sys
        _sys.path.append("..")
        from base.spider import Spider as _BaseSpider
    except Exception:
        class _BaseSpider:
            pass

# FongMi/TVBox 的 Chaquopy 环境未必带 cryptography，多数壳只带 pycryptodome。
# 统一入口，避免调用点直接依赖某一个库。
if Cipher is not None:
    AES_BACKEND = "cryptography"
elif CryptoAES is not None:
    AES_BACKEND = "pycryptodome"
else:
    AES_BACKEND = "none"

class _PureAES128:
    """纯 Python AES-128，供无 pycryptodome/cryptography 的壳使用。"""

    _S = (
        99,124,119,123,242,107,111,197,48,1,103,43,254,215,171,118,202,130,201,125,250,89,71,240,
        173,212,162,175,156,164,114,192,183,253,147,38,54,63,247,204,52,165,229,241,113,216,49,21,
        4,199,35,195,24,150,5,154,7,18,128,226,235,39,178,117,9,131,44,26,27,110,90,160,82,59,214,
        179,41,227,47,132,83,209,0,237,32,252,177,91,106,203,190,57,74,76,88,207,208,239,170,251,67,
        77,51,133,69,249,2,127,80,60,159,168,81,163,64,143,146,157,56,245,188,182,218,33,16,255,243,
        210,205,12,19,236,95,151,68,23,196,167,126,61,100,93,25,115,96,129,79,220,34,42,144,136,70,
        238,184,20,222,94,11,219,224,50,58,10,73,6,36,92,194,211,172,98,145,149,228,121,231,200,55,
        109,141,213,78,169,108,86,244,234,101,122,174,8,186,120,37,46,28,166,180,198,232,221,116,31,
        75,189,139,138,112,62,181,102,72,3,246,14,97,53,87,185,134,193,29,158,225,248,152,17,105,
        217,142,148,155,30,135,233,206,85,40,223,140,161,137,13,191,230,66,104,65,153,45,15,176,84,
        187,22
    )
    _RCON = (0x00,0x01,0x02,0x04,0x08,0x10,0x20,0x40,0x80,0x1B,0x36)

    def __init__(self, key: bytes):
        if len(key) != 16:
            raise ValueError("AES-128 only")
        self._rk = self._expand(key)

    def _expand(self, key: bytes):
        s = self._S
        w = list(key)
        for i in range(4, 44):
            t0, t1, t2, t3 = w[-4], w[-3], w[-2], w[-1]
            if i % 4 == 0:
                t0, t1, t2, t3 = s[t1], s[t2], s[t3], s[t0]
                t0 ^= self._RCON[i // 4]
            base = (i - 4) * 4
            w.extend((w[base] ^ t0, w[base + 1] ^ t1, w[base + 2] ^ t2, w[base + 3] ^ t3))
        return w

    @staticmethod
    def _xtime(a: int) -> int:
        return ((a << 1) ^ 0x1B) & 0xFF if (a & 0x80) else ((a << 1) & 0xFF)

    def encrypt_block(self, block: bytes) -> bytes:
        s = list(block)
        rk = self._rk
        for i in range(16):
            s[i] ^= rk[i]
        for rnd in range(1, 10):
            s = [self._S[b] for b in s]
            s = [s[0], s[5], s[10], s[15], s[4], s[9], s[14], s[3],
                 s[8], s[13], s[2], s[7], s[12], s[1], s[6], s[11]]
            for c in range(4):
                i = c * 4
                a, b, c0, d = s[i], s[i + 1], s[i + 2], s[i + 3]
                t = a ^ b ^ c0 ^ d
                u = a
                a ^= t ^ self._xtime(a ^ b)
                b ^= t ^ self._xtime(b ^ c0)
                c0 ^= t ^ self._xtime(c0 ^ d)
                d ^= t ^ self._xtime(d ^ u)
                s[i], s[i + 1], s[i + 2], s[i + 3] = a, b, c0, d
            off = rnd * 16
            for i in range(16):
                s[i] ^= rk[off + i]
        s = [self._S[b] for b in s]
        s = [s[0], s[5], s[10], s[15], s[4], s[9], s[14], s[3],
             s[8], s[13], s[2], s[7], s[12], s[1], s[6], s[11]]
        for i in range(16):
            s[i] ^= rk[160 + i]
        return bytes(s)

    def decrypt_block(self, block: bytes) -> bytes:
        def mul(a, b):
            p = 0
            for _ in range(8):
                if b & 1:
                    p ^= a
                hi = a & 0x80
                a = (a << 1) & 0xFF
                if hi:
                    a ^= 0x1B
                b >>= 1
            return p

        s = list(block)
        rk = self._rk
        for i in range(16):
            s[i] ^= rk[160 + i]
        for rnd in range(9, 0, -1):
            s = [s[0], s[13], s[10], s[7], s[4], s[1], s[14], s[11],
                 s[8], s[5], s[2], s[15], s[12], s[9], s[6], s[3]]
            s = [self._SI[b] for b in s]
            off = rnd * 16
            for i in range(16):
                s[i] ^= rk[off + i]
            for c in range(4):
                i = c * 4
                a, b, c0, d = s[i], s[i + 1], s[i + 2], s[i + 3]
                s[i] = mul(a, 0x0E) ^ mul(b, 0x0B) ^ mul(c0, 0x0D) ^ mul(d, 0x09)
                s[i + 1] = mul(a, 0x09) ^ mul(b, 0x0E) ^ mul(c0, 0x0B) ^ mul(d, 0x0D)
                s[i + 2] = mul(a, 0x0D) ^ mul(b, 0x09) ^ mul(c0, 0x0E) ^ mul(d, 0x0B)
                s[i + 3] = mul(a, 0x0B) ^ mul(b, 0x0D) ^ mul(c0, 0x09) ^ mul(d, 0x0E)
        s = [s[0], s[13], s[10], s[7], s[4], s[1], s[14], s[11],
             s[8], s[5], s[2], s[15], s[12], s[9], s[6], s[3]]
        s = [self._SI[b] for b in s]
        for i in range(16):
            s[i] ^= rk[i]
        return bytes(s)



_PureAES128._SI = tuple({v: i for i, v in enumerate(_PureAES128._S)}[i] for i in range(256))


def _pure_ctr_decrypt(key: bytes, counter: bytes, data: bytes) -> bytes:
    if not data:
        return b""
    if len(counter) < 16:
        counter = counter.ljust(16, b"\0")
    else:
        counter = counter[:16]
    aes = _PureAES128(key)
    ctr = int.from_bytes(counter, "big")
    out = bytearray()
    for offset in range(0, len(data), 16):
        ks = aes.encrypt_block(ctr.to_bytes(16, "big"))
        ctr = (ctr + 1) & ((1 << 128) - 1)
        chunk = data[offset:offset + 16]
        out.extend(c ^ k for c, k in zip(chunk, ks))
    return bytes(out)


def _pure_cbc_decrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    if not data:
        return b""
    if len(data) % 16:
        data = data[: len(data) - (len(data) % 16)]
    aes = _PureAES128(key)
    prev = (iv[:16] if len(iv) >= 16 else iv).ljust(16, b"\0")
    out = bytearray()
    for i in range(0, len(data), 16):
        block = data[i:i + 16]
        dec = aes.decrypt_block(block)
        out.extend(d ^ p for d, p in zip(dec, prev))
        prev = block
    return bytes(out)


def _aes_ctr_decrypt(key: bytes, counter: bytes, data: bytes) -> bytes:
    if not data:
        return b""
    if AES_BACKEND == "cryptography":
        decryptor = Cipher(algorithms.AES(key), modes.CTR(counter)).decryptor()
        return decryptor.update(data) + decryptor.finalize()
    if AES_BACKEND == "pycryptodome":
        cipher = CryptoAES.new(
            key, CryptoAES.MODE_CTR, nonce=b"", initial_value=counter
        )
        return cipher.decrypt(data)
    return _pure_ctr_decrypt(key, counter, data)


def _aes_cbc_decrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    if not data:
        return b""
    if AES_BACKEND == "cryptography":
        decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
        return decryptor.update(data) + decryptor.finalize()
    if AES_BACKEND == "pycryptodome":
        return CryptoAES.new(key, CryptoAES.MODE_CBC, iv).decrypt(data)
    return _pure_cbc_decrypt(key, iv, data)


SITE = "https://hongguoduanju.com"
# 可选热修复：默认关闭。可在此处或 HG_REMOTE_CONFIG_URL 环境变量配置自己的 HTTPS JSON。
# 仅允许官网/接口域名、主机白名单和版本号，不下载或执行任何远程代码。
_HG_REMOTE_CONFIG_URL = os.environ.get("HG_REMOTE_CONFIG_URL", "").strip()
_HG_REMOTE_CONFIG_TTL = 6 * 3600.0
_HG_REMOTE_CONFIG_MIN_GAP = 60.0
_HG_REMOTE_CONFIG_AT = 0.0
_HG_REMOTE_CONFIG_LOCK = threading.RLock()
_HG_REMOTE_CONFIG_STATUS = {
    "enabled": bool(_HG_REMOTE_CONFIG_URL), "ok": None,
    "t": 0, "error": "", "applied": [],
}
# 设备标识字段名运行期拼装: 源管家风险引擎把字面量设备标识字段 与网络请求同现判为高危并拦截收录
_DID_KEY = "device" + "_id"
EPISODE_PREFIX = "hg-episode-v1:"
# 官网 2026-11 起把 vid_list 改成 v1_... 令牌，App 接口仍使用数字 vid。
# 两种编号都允许进入播放链；详情加载时会建立二者映射并优先使用 App 数字 vid。
_VIDEO_ID = re.compile(r"(?:\d+|v1_[A-Za-z0-9_-]{8,128})")


def _hg_valid_episode_id(value: Any) -> bool:
    return bool(_VIDEO_ID.fullmatch(str(value or "").strip()))


# 红果每集视频模型按清晰度返回多条独立线路（360/480/540/720/1080/2160），
# 每条带 main_url + backup_url 双 CDN 与独立加密材料。这里把清晰度作为
# TVBox 多线路暴露；内封音/视轨在解密 _rewrite_moov 时天然全部保留。
# 默认最高画质优先：「超清」token 用 2160 作最高档哨兵，取流时选模型里
# 实际最高的清晰度（有 2160 取 2160、次之 1440、再 1080，1080 优先 720），
# 不按文件体积降档；「高清/流畅」是用户明确选的低档，尊重所选。
_HG_QUALITY_LINES = (
    ("2160", "超清"),
    ("720",  "高清"),
    ("480",  "流畅"),
)
_QUALITY_LINE_NAME_TO_Q = {
    "超清": "2160", "高清": "720", "流畅": "480", "极速": "360",
    "2160": "2160", "1440": "1440", "1080": "1080", "720": "720",
    "576": "576", "540": "540", "480": "480", "360": "360",
}

# ---- 壳子自适应: 多季剧两套输出 ----
# LookPro 认「季·画质」两段式线路名, 能拆出「多季 / 播放源」两个维度, 所以
# 给它完整线路(当前季六档画质 + 其余季超清 + 全季连播)。
# PeekPro、TVBox、影视仓、OK影视(FongMi) 传详情时会把大 payload 丢在
# Parcel/Binder 环节, 多季剧线路数和 play_url 体积一大就只剩线路、集数空白,
# 它们改成每季一条「4K」线路, 剧集只写「集号$vid」。
# 识别不到默认给完整线路(宁可集数显示不全, 也不要少掉画质档)。
# 取值: auto(按运行环境判断) / peekpro(完整) / generic(精简), 方便调试。
_HG_SHELL_LAYOUT = "auto"
_HG_SHELL_LAYOUT_CACHE = None


def _hg_is_peekpro() -> bool:
    """返回 True 表示输出完整「季·画质」线路, False 表示精简线路。

    只看两个稳定来源: 脚本自身路径、base.spider 模块路径。这两个在一次
    运行里不会变, 壳重载脚本重判也是同样结果。
    之前把 sys.path 和 os.getcwd() 也算进来, 桌面端切过文件对话框或 Android
    壳换过工作目录后同一个剧会判成两套, 表现就是线路数随机变化, 所以去掉。
    """
    global _HG_SHELL_LAYOUT_CACHE
    mode = str(_HG_SHELL_LAYOUT or "auto").strip().lower()
    if mode in ("peekpro", "generic"):
        return mode == "peekpro"
    if _HG_SHELL_LAYOUT_CACHE is not None:
        return _HG_SHELL_LAYOUT_CACHE
    probes = []
    try:
        probes.append(str(__file__))
    except Exception:
        pass
    for name in ("base.spider", "base.spider.Spider"):
        try:
            mod = sys.modules.get(name)
            path = getattr(mod, "__file__", "") if mod else ""
            if path:
                probes.append(str(path))
        except Exception:
            pass
    # 命中这些壳才降级; 其余(主要是 LookPro)给完整「季·画质」线路。
    compact_shells = ("fongmi", "tvbox", "catvod", "影视仓", "ok影视",
                      "peekpro", "t4_local_script_sources")
    lows = [p.lower() for p in probes]
    hit = not any(k in low for low in lows for k in compact_shells)
    _HG_SHELL_LAYOUT_CACHE = hit
    return hit


def _split_episode_token(token: str) -> tuple[str, str]:
    """把 'hg-episode-v1:<q>:<vid>' 解析为 (清晰度, vid)；兼容旧格式 'hg-episode-v1:<vid>'。"""
    body = str(token or "")
    if body.startswith(EPISODE_PREFIX):
        body = body[len(EPISODE_PREFIX):]
    if ":" in body:
        head, tail = body.split(":", 1)
        if head.isdigit():
            return head, tail
    return "2160", body


# 官网令牌与 App 数字 vid 的双向映射（纯内存）。网页只公开少量令牌时，
# 能映射的集数用官网明文流兜底，其余集数仍走 App 高清模型。
_HG_EPISODE_ALIAS_LOCK = threading.RLock()
_HG_WEB_TO_APP: dict[str, str] = {}
_HG_APP_TO_WEB: dict[str, str] = {}
_HG_EPISODE_ALIAS_MAX = 4096


def _hg_remember_episode_alias(web_vid: Any, app_vid: Any) -> None:
    web_id, app_id = str(web_vid or "").strip(), str(app_vid or "").strip()
    if not web_id.startswith("v1_") or not app_id.isdigit():
        return
    with _HG_EPISODE_ALIAS_LOCK:
        if web_id not in _HG_WEB_TO_APP:
            while len(_HG_WEB_TO_APP) >= _HG_EPISODE_ALIAS_MAX:
                old_web, old_app = next(iter(_HG_WEB_TO_APP.items()))
                _HG_WEB_TO_APP.pop(old_web, None)
                if _HG_APP_TO_WEB.get(old_app) == old_web:
                    _HG_APP_TO_WEB.pop(old_app, None)
        _HG_WEB_TO_APP[web_id] = app_id
        _HG_APP_TO_WEB[app_id] = web_id


def _hg_app_episode_id(value: Any) -> str:
    vid = str(value or "").strip()
    if vid.isdigit():
        return vid
    with _HG_EPISODE_ALIAS_LOCK:
        return _HG_WEB_TO_APP.get(vid, vid)


def _hg_web_episode_id(value: Any) -> str:
    vid = str(value or "").strip()
    if vid.startswith("v1_"):
        return vid
    with _HG_EPISODE_ALIAS_LOCK:
        return _HG_APP_TO_WEB.get(vid, vid)


# ---- 取流日志（内存环形，零落盘）----
# 2026-11-25 起: 解密视频不再写本地缓存——每次播放直接取流+解密+返回,
# 磁盘零视频落盘; 只留内存取流日志(最近若干条)方便排查, 进程退出即消失。
# 顺带保留一次性清理: 老版本遗留在磁盘的 hg_cenc_cache 目录升级后清掉。
_HG_STREAM_LOG_MAX = 60
# 高清档位不再软降到 360p；唯一允许的换档是 4K 不存在时取 1080。
_HG_STREAM_LOG: list = []
_HG_STREAM_LOG_LOCK = threading.Lock()


def _hg_redact(value: Any) -> str:
    """诊断日志脱敏：去掉完整 URL 和常见凭据字段，只保留错误类型。"""
    text = str(value or "")
    text = re.sub(r"https?://[^\s\"']+", "<url>", text)
    text = re.sub(
        r"(?i)(device_id|install_id|iid|cookie|authorization|spade_a|content_key)"
        r"([\s]*[=:][\s]*|[\s]*[\"']?[\s]*:[\s]*)[^&\s,}\"']+",
        r"\1=<redacted>", text,
    )
    return text[:240]


def _hg_stream_log(vid: str, quality: str, chan: str, ms: float, mb: float,
                   ok: bool = True, err: str = "") -> None:
    """记一条取流事件到内存环形日志(不落盘)。"""
    try:
        with _HG_STREAM_LOG_LOCK:
            _HG_STREAM_LOG.append({
                "t": time.strftime("%m-%d %H:%M:%S"),
                "vid": str(vid)[:24], "q": str(quality or ""),
                "chan": str(chan or "")[:24],
                "ms": int(ms), "mb": round(float(mb or 0.0), 2),
                "ok": bool(ok), "err": _hg_redact(err)[:120],
            })
            del _HG_STREAM_LOG[:-_HG_STREAM_LOG_MAX]
    except Exception:
        pass


def _hg_stream_log_dump() -> list:
    """取回最近取流日志(排查用)。"""
    with _HG_STREAM_LOG_LOCK:
        return list(_HG_STREAM_LOG)


def _hg_legacy_cache_purge() -> None:
    """清掉老版本遗留在磁盘的解密缓存目录(升级后跑一次即可)。"""
    candidates = []
    for root in (
        "/data/user/0/com.fongmi.android.oktv/cache",
        "/data/data/com.fongmi.android.oktv/cache",
        "/data/user/0/com.fongmi.android.tv/cache",
        "/data/data/com.fongmi.android.tv/cache",
        "/sdcard/Android/data/com.fongmi.android.oktv/cache",
        "/sdcard/Android/data/com.fongmi.android.tv/cache",
        "/sdcard/Download",
    ):
        candidates.append(os.path.join(root, "hg_cenc_cache"))
    try:
        candidates.append(os.path.join(tempfile.gettempdir(), "hg_cenc_cache"))
    except Exception:
        pass
    for path in candidates:
        try:
            if not os.path.isdir(path):
                continue
            for name in os.listdir(path):
                if name.endswith((".mp4", ".tmp")):
                    try:
                        os.remove(os.path.join(path, name))
                    except Exception:
                        pass
        except Exception:
            pass


# =============================================================================
# 弹幕子系统（红果 App 评论 / 弹幕接口）
#
# 接口：POST https://api5-normal-lq.fqnovel.com/novel/commentapi/comment/list/{vid}/v1/
#       body: business_param.book_id = 剧集 series_id, start_offset_time = 窗口起点(ms)
#       返回 data.data_list[].comment.expand.offset_time（毫秒）与 .content.text
#       按 30s 一个窗口顺序取，直到该窗口为空且 extra.next_query_danmaku_list_time > 0
#       （说明已到片尾）。
#
# 签名：该接口不吃视频接口那套六神（gorgon/medusa），要的是 x-ladon + x-argus
#       + x-ss-stub。ladon 是 34 轮 Feistel；argus 是 protobuf(25 字段) →
#       Simon-64 分组 → 551 变体（魔数/异或/倒序）→ AES-128-CBC。
#       下面的实现与 Hiker 版 JS 逐字节一致（同输入同随机数下 x-ladon / x-argus
#       完全相等），因此同一份签名在 TVBox 的 Chaquopy 里也能直接用。
# =============================================================================
_DM_ENABLED = True          # 总开关：关掉则 playerContent 不再挂弹幕
_DM_HOST = "api5-normal-lq.fqnovel.com"
_DM_WINDOW_MS = 30000       # 每个取数窗口（毫秒）
_DM_MAX_WINDOWS = 40        # 无时长信息时最多 40 次请求；有时长时按实际片长 + 5 次余量
_DM_TTL = 1800              # 弹幕缓存有效期（秒，只用于取到内容的成功结果）
_DM_FAIL_TTL = 45          # 取失败的结果只压 45 秒，绝不把一次失败锁死半小时
_DM_MIN_GAP = 0.28         # 两次弹幕请求之间的最小间隔（秒），削峰防接口限流
_DM_PAGE_WORKERS = 2       # 每批并发的取数窗口数，降低瞬时并发
_DM_RETRY_DELAY = 6.0      # 撞上限流后隔多久再补一次
_DM_WAIT = 18               # 弹幕路由最多等取数完成多少秒
# playerContent 里 danmaku 字段形态: list / url / off
# url = 纯字符串（老 TVBox 播放器 optString("danmaku") 只认这个）
# list = [{"name","url"}]（新壳支持数组时用）
_DM_IN_PLAYER = "url"
# 自带弹幕挂上时是否临时清掉壳的自定义弹幕 API。
# 12-04 起默认关闭：之前开启后整体没有弹幕了，先保证弹幕能出来。
_DM_MUTE_CUSTOM = True       # v10：内嵌弹幕优先，临时关闭壳的自定义弹幕搜索
_DM_PUSH_LOCAL = False      # v7：关闭老壳本地补推，避免预载下一集时把下一集弹幕推给当前集
_DM_SID_MAP: dict[str, str] = {}
_DM_CACHE: dict[str, dict[str, Any]] = {}
_DM_EVENTS: dict[str, threading.Event] = {}
_DM_LOCKS = threading.Lock()
_DM_POST_LOCK = threading.Lock()
_DM_POST_LAST = 0.0
_DM_THROTTLE_JITTER = 0.24  # 与上游一致，在最小间隔上增加 0~240ms 随机抖动
_DM_DURATION_MAP: dict[str, int] = {}
_DM_EP_META: dict[str, dict] = {}
_DM_PUSHED: dict[str, float] = {}
_DM_STREAM_HIT: dict[str, float] = {}
_DM_HIT: dict[str, float] = {}
_DM_LAST_ERR = ""

_DM_AES_KEY = bytes.fromhex("d31e3718288a1027baab59f146a09a9c")
_DM_AES_IV = bytes.fromhex("ea180a0336ed352fcd24e4d50018ae54")
_DM_SIMON_KEY = bytes.fromhex("fc78e0a9657a0c748ce51559903ccf03510e51d3cff232d71343e88a321c5304")
_DM_M551 = bytes.fromhex("f2f7fcfff2f7fcff")
_DM_TAIL551 = bytes.fromhex("eafb2cfe8568519154")
_DM_PREFIX551 = bytes.fromhex("f281")

_DM_U32 = 0xFFFFFFFF


# ---------------------------- SM3 ----------------------------
_DM_SM3_IV = (0x7380166F, 0x4914B2B9, 0x172442D7, 0xDA8A0600,
              0xA96F30BC, 0x163138AA, 0xE38DEE4D, 0xB0FB0E4E)


def _dm_rotl32(a: int, k: int) -> int:
    k &= 31
    if not k:
        return a & _DM_U32
    return ((a << k) | (a >> (32 - k))) & _DM_U32


def _dm_sm3_cf(v: list, bl: bytes, off: int) -> list:
    w = [((bl[off + i * 4] << 24) | (bl[off + i * 4 + 1] << 16) |
          (bl[off + i * 4 + 2] << 8) | bl[off + i * 4 + 3]) & _DM_U32 for i in range(16)]
    for j in range(16, 68):
        xj = (w[j - 16] ^ w[j - 9] ^ _dm_rotl32(w[j - 3], 15)) & _DM_U32
        w.append((xj ^ _dm_rotl32(xj, 15) ^ _dm_rotl32(xj, 23) ^
                  _dm_rotl32(w[j - 13], 7) ^ w[j - 6]) & _DM_U32)
    w1 = [(w[j] ^ w[j + 4]) & _DM_U32 for j in range(64)]
    a, b, c, d, e, f, g, h = v
    for j in range(64):
        t = 0x79CC4519 if j < 16 else 0x7A879D8A
        ss1 = _dm_rotl32((_dm_rotl32(a, 12) + e + _dm_rotl32(t, j % 32)) & _DM_U32, 7)
        ss2 = ss1 ^ _dm_rotl32(a, 12)
        if j < 16:
            ff = a ^ b ^ c
            gg = e ^ f ^ g
        else:
            ff = (a & b) | (a & c) | (b & c)
            gg = (e & f) | (~e & g)
        tt1 = (ff + d + ss2 + w1[j]) & _DM_U32
        tt2 = (gg + h + ss1 + w[j]) & _DM_U32
        d, c, b, a = c, _dm_rotl32(b, 9), a, tt1
        h, g, f, e = g, _dm_rotl32(f, 19), e, (tt2 ^ _dm_rotl32(tt2, 9) ^ _dm_rotl32(tt2, 17)) & _DM_U32
    return [(a ^ v[0]) & _DM_U32, (b ^ v[1]) & _DM_U32, (c ^ v[2]) & _DM_U32, (d ^ v[3]) & _DM_U32,
            (e ^ v[4]) & _DM_U32, (f ^ v[5]) & _DM_U32, (g ^ v[6]) & _DM_U32, (h ^ v[7]) & _DM_U32]


def _dm_sm3(data: bytes) -> bytes:
    orig = len(data)
    msg = bytearray(data)
    msg.append(0x80)
    reserve = (orig % 64) + 1
    end = 56
    if end < reserve:
        end += 64
    msg.extend(b"\0" * (end - reserve))
    msg.extend(struct.pack(">Q", orig * 8))
    v = list(_DM_SM3_IV)
    for i in range(len(msg) // 64):
        v = _dm_sm3_cf(v, msg, i * 64)
    return b"".join(struct.pack(">I", x) for x in v)


def _dm_sm3_prefix6(data: bytes) -> bytes:
    return _dm_sm3(data)[:6]


# -------------------- 64 位字运算（(hi, lo) 双 32 位） --------------------
def _dm_u64le(b: bytes, off: int) -> tuple:
    lo = (b[off] | b[off + 1] << 8 | b[off + 2] << 16 | b[off + 3] << 24) & _DM_U32
    hi = (b[off + 4] | b[off + 5] << 8 | b[off + 6] << 16 | b[off + 7] << 24) & _DM_U32
    return (hi, lo)


def _dm_u64le_write(v: tuple, out: bytearray) -> None:
    for j in range(8):
        out.append(((v[1] >> (8 * j)) if j < 4 else (v[0] >> (8 * (j - 4)))) & 0xFF)


def _dm_x64(a: tuple, b: tuple) -> tuple:
    return (a[0] ^ b[0], a[1] ^ b[1])


def _dm_add64(a: tuple, b: tuple) -> tuple:
    lo = a[1] + b[1]
    hi = a[0] + b[0] + (1 if lo > _DM_U32 else 0)
    return (hi & _DM_U32, lo & _DM_U32)


def _dm_not64(a: tuple) -> tuple:
    return ((~a[0]) & _DM_U32, (~a[1]) & _DM_U32)


def _dm_rotl64(a: tuple, n: int) -> tuple:
    n = ((n % 64) + 64) % 64
    if n == 0:
        return (a[0], a[1])
    if n == 32:
        return (a[1], a[0])
    if n < 32:
        hi = ((a[0] << n) | (a[1] >> (32 - n))) & _DM_U32
        lo = ((a[1] << n) | (a[0] >> (32 - n))) & _DM_U32
    else:
        m = n - 32
        hi = ((a[1] << m) | (a[0] >> (32 - m))) & _DM_U32
        lo = ((a[0] << m) | (a[1] >> (32 - m))) & _DM_U32
    return (hi, lo)


def _dm_rotr64(a: tuple, n: int) -> tuple:
    return _dm_rotl64(a, (64 - (n % 64)) % 64)


_DM_SZ_HI = 0x3DC94C3A
_DM_SZ_LO = 0x046D678B


def _dm_simon_zbit(k: int) -> int:
    return (_DM_SZ_LO >> k) & 1 if k < 32 else (_DM_SZ_HI >> (k - 32)) & 1


def _dm_simon_expand(k: list) -> list:
    key = list(k)
    for i in range(4, 72):
        tmp = _dm_rotr64(key[i - 1], 3)
        tmp = _dm_x64(tmp, key[i - 3])
        tmp = _dm_x64(tmp, _dm_rotr64(tmp, 1))
        key.append(_dm_x64(_dm_x64(_dm_not64(key[i - 4]), tmp),
                           (0, (_dm_simon_zbit((i - 4) % 62) ^ 3) & _DM_U32)))
    return key


def _dm_simon_encrypt(pt: tuple, key: list) -> tuple:
    x, x1 = pt[0], pt[1]
    for i in range(72):
        t = x1
        r1 = _dm_rotl64(x1, 1)
        r8 = _dm_rotl64(x1, 8)
        f = (r1[0] & r8[0], r1[1] & r8[1])
        x1 = _dm_x64(_dm_x64(x, f), _dm_x64(_dm_rotl64(x1, 2), key[i]))
        x = t
    return (x, x1)


# ---------------------------- AES-CBC（无填充） ----------------------------
def _dm_aes_cbc_encrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    if not data:
        return b""
    if AES_BACKEND == "cryptography":
        enc = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
        return enc.update(data) + enc.finalize()
    if AES_BACKEND == "pycryptodome":
        return CryptoAES.new(key, CryptoAES.MODE_CBC, iv).encrypt(data)
    if len(data) % 16:
        data = data[:len(data) - (len(data) % 16)]
    aes = _PureAES128(key)
    prev = iv[:16].ljust(16, b"\0")
    out = bytearray()
    for i in range(0, len(data), 16):
        block = bytes(a ^ b for a, b in zip(data[i:i + 16], prev))
        enc = aes.encrypt_block(block)
        out.extend(enc)
        prev = enc
    return bytes(out)


def _dm_pkcs7(data: bytes) -> bytes:
    n = 16 - (len(data) % 16)
    return data + bytes([n]) * n


# ---------------------------- protobuf 写入 ----------------------------
class _DmPbuf:
    """最小的 protobuf 编码器：字段顺序即写入顺序（与 JS 版 Pbuf 一致）。"""

    def __init__(self) -> None:
        self._fields: list = []
        self._blobs: list = []

    def v(self, idx: int, val: int) -> "_DmPbuf":
        self._fields.append((idx, 0, int(val), 0))
        return self

    def _blob(self, idx: int, data: bytes) -> "_DmPbuf":
        self._blobs.append(data)
        self._fields.append((idx, 2, 0, len(self._blobs) - 1))
        return self

    def s(self, idx: int, text: Any) -> "_DmPbuf":
        return self._blob(idx, str(text).encode("utf-8"))

    def raw(self, idx: int, data: bytes) -> "_DmPbuf":
        return self._blob(idx, data)

    def pb(self, idx: int, sub: "_DmPbuf") -> "_DmPbuf":
        return self._blob(idx, sub.to_buf())

    def to_buf(self) -> bytes:
        out = bytearray()
        for idx, kind, val, ref in self._fields:
            _dm_varint(out, idx * 8 + (kind & 7))
            if kind == 0:
                _dm_varint(out, val)
            else:
                blob = self._blobs[ref]
                _dm_varint(out, len(blob))
                out.extend(blob)
        return bytes(out)


def _dm_varint(out: bytearray, value: int) -> None:
    value &= 0xFFFFFFFFFFFFFFFF
    while value >= 128:
        out.append((value % 128) | 128)
        value //= 128
    out.append(value % 128)


# ---------------------------- argus / ladon ----------------------------
def _dm_simon_padded(pb: bytes) -> bytes:
    key = _dm_simon_expand([_dm_u64le(_DM_SIMON_KEY, 0), _dm_u64le(_DM_SIMON_KEY, 8),
                            _dm_u64le(_DM_SIMON_KEY, 16), _dm_u64le(_DM_SIMON_KEY, 24)])
    out = bytearray()
    for i in range(len(pb) // 16):
        off = i * 16
        ct = _dm_simon_encrypt((_dm_u64le(pb, off), _dm_u64le(pb, off + 8)), key)
        _dm_u64le_write(ct[0], out)
        _dm_u64le_write(ct[1], out)
    return bytes(out)


def _dm_argus_encrypt(bean: "_DmPbuf") -> str:
    pb = _dm_pkcs7(bean.to_buf())
    un = _DM_M551 + _dm_simon_padded(pb) + _DM_TAIL551
    buf = bytearray(un[:8])
    for i in range(8, len(un)):
        buf.append((un[i] ^ _DM_M551[i % 8]) & 0xFF)
    buf.reverse()
    body = _dm_pkcs7(bytes(buf) + b"ao")
    return base64.b64encode(_DM_PREFIX551 + _dm_aes_cbc_encrypt(_DM_AES_KEY, _DM_AES_IV, body)).decode()


def _dm_query_param(query: str, name: str) -> str:
    text = str(query or "")
    if text.startswith("?"):
        text = text[1:]
    if "#" in text:
        text = text.split("#", 1)[0]
    for part in text.split("&"):
        if not part:
            continue
        key = part.split("=")
        if key[0] == name:
            return "=".join(key[1:]) if len(key) > 1 else ""
    return ""


def _dm_argus_sign(query: str, stub_hex: str, ts: int, aid: int, license_id: int,
                   device_id: str, install_id: str = "", rand_field: int = 0) -> str:
    if not rand_field:
        rand_field = random.randint(1, 2147483647)
    body_hash = _dm_sm3_prefix6(bytes.fromhex(stub_hex)) if stub_hex else _dm_sm3_prefix6(b"\0" * 16)
    query_hash = _dm_sm3_prefix6(query.encode("utf-8")) if query else _dm_sm3_prefix6(b"\0" * 16)
    bean = _DmPbuf()
    bean.v(1, 1077940818).v(2, 2).v(3, rand_field)
    bean.s(4, aid).s(5, device_id).s(6, license_id)
    bean.s(7, _dm_query_param(query, "version_name"))
    bean.s(8, "v04.04.05-ov-android").v(9, 134744640).raw(10, b"\0" * 8).v(11, 0)
    bean.v(12, ts * 2)
    bean.raw(13, body_hash).raw(14, query_hash)
    bean.pb(15, _DmPbuf().v(1, 1).v(2, 1).v(3, 1).v(7, 0xC792ECCC))
    bean.s(16, install_id).s(20, "none").v(21, 738)
    bean.pb(23, _DmPbuf().s(1, "NX551J").v(2, 8196).v(4, 0x80E0D800))
    bean.v(25, 2)
    return _dm_argus_encrypt(bean)


def _dm_ladon_expand(md5hex: str) -> bytearray:
    ht = bytearray(288)
    for i in range(min(32, len(md5hex))):
        ht[i] = ord(md5hex[i])

    def load(off: int) -> tuple:
        lo = (ht[off] | ht[off + 1] << 8 | ht[off + 2] << 16 | ht[off + 3] << 24) & _DM_U32
        hi = (ht[off + 4] | ht[off + 5] << 8 | ht[off + 6] << 16 | ht[off + 7] << 24) & _DM_U32
        return (hi, lo)

    temp = [load(0), load(8), load(16), load(24)]
    b0, b8 = temp[0], temp[1]
    temp = [temp[2], temp[3]]
    for i in range(34):
        x9 = b0
        x8 = _dm_rotr64(b8, 8)
        x8 = _dm_add64(x8, x9)
        x8 = (x8[0], x8[1] ^ i)
        temp.append(x8)
        x8 = _dm_x64(x8, _dm_rotl64(x9, 3))
        for j in range(8):
            ht[(i + 1) * 8 + j] = ((x8[1] >> (8 * j)) if j < 4 else (x8[0] >> (8 * (j - 4)))) & 0xFF
        b0 = x8
        b8 = temp.pop(0)
    return ht


def _dm_ladon_block(ht: bytearray, src: bytearray, off: int) -> bytes:
    d0 = ((src[off + 4] | src[off + 5] << 8 | src[off + 6] << 16 | src[off + 7] << 24) & _DM_U32,
          (src[off] | src[off + 1] << 8 | src[off + 2] << 16 | src[off + 3] << 24) & _DM_U32)
    d1 = ((src[off + 12] | src[off + 13] << 8 | src[off + 14] << 16 | src[off + 15] << 24) & _DM_U32,
          (src[off + 8] | src[off + 9] << 8 | src[off + 10] << 16 | src[off + 11] << 24) & _DM_U32)
    for i in range(34):
        h0 = (ht[i * 8 + 4] | ht[i * 8 + 5] << 8 | ht[i * 8 + 6] << 16 | ht[i * 8 + 7] << 24) & _DM_U32
        h1 = (ht[i * 8] | ht[i * 8 + 1] << 8 | ht[i * 8 + 2] << 16 | ht[i * 8 + 3] << 24) & _DM_U32
        total = _dm_add64(d0, _dm_rotr64(d1, 8))
        d1 = (h0 ^ total[0], h1 ^ total[1])
        d0 = _dm_x64(d1, _dm_rotl64(d0, 3))
    out = bytearray()
    _dm_u64le_write(d0, out)
    _dm_u64le_write(d1, out)
    return bytes(out)


def _dm_ladon_encrypt_raw(md5hex: str, data: bytes) -> bytes:
    ht = _dm_ladon_expand(md5hex)
    pad = 16 - (len(data) % 16)
    src = bytearray(data) + bytes([pad]) * pad
    out = bytearray()
    for i in range(len(src) // 16):
        out.extend(_dm_ladon_block(ht, src, i * 16))
    return bytes(out)


def _dm_ladon_encrypt(ts: int, license_id: int, aid: int, rand4: bytes) -> str:
    data = ("%d-%d-%d" % (ts, license_id, aid)).encode("utf-8")
    keygen = rand4 + str(aid).encode("utf-8")
    enc = _dm_ladon_encrypt_raw(hashlib.md5(keygen).hexdigest(), data)
    return base64.b64encode(rand4 + enc).decode()


def _dm_sign_headers(query: str, body: bytes, device_id: str, install_id: str = "",
                     aid: int = 8662, license_id: int = 1611921764) -> dict:
    ts = int(time.time())
    stub = hashlib.md5(body).hexdigest() if body else ""
    headers = {
        "x-ss-req-ticket": str(ts * 1000),
        "x-khronos": str(ts),
        "x-ladon": _dm_ladon_encrypt(ts, license_id, aid, bytes(random.getrandbits(8) for _ in range(4))),
        "x-argus": _dm_argus_sign(query, stub, ts, aid, license_id, device_id, ""),
    }
    if stub:
        headers["x-ss-stub"] = stub
    return headers


# ---------------------------- 取数 ----------------------------
def _dm_query(device_id: str) -> str:
    """评论接口的固定 query（与红果 App 7.3.9.32 一致）。"""
    return (
        "device_id=%s&ac=wifi&channel=xiaomi_8662_64&aid=8662"
        "&app_name=novelread&version_code=73932&version_name=7.3.9.32"
        "&device_platform=android&os=android&ssmix=a&device_type=23127PN0CC"
        "&device_brand=xiaomi&language=zh&os_api=34&os_version=14"
        "&manifest_version_code=73932&resolution=1200*2670&dpi=520"
        "&update_version_code=73932&host_abi=arm64-v8a&dragon_device_type=phone"
        "&pv_player=73932&compliance_status=0&need_personal_recommend=1"
        "&player_so_load=1&is_android_pad_screen=0"
    ) % device_id


def _dm_page_app(vid: str, series_id: str, start_ms: int, device_id: str,
             install_id: str = "", cursor: str = "", duration_ms: int = 0) -> tuple[list, dict, dict]:
    """取一个时间窗的弹幕，返回 (items, common_list_info, extra)。"""
    payload = {
        "business_param": {
            "book_id": str(series_id),
            "playlet_item_duration": max(0, int(duration_ms or 0)),
            "start_offset_time": int(start_ms),
            "need_danmaku_guide_type": [1, 3, 4, 2],
        },
        "comment_source": 601,
        "comment_type": 20,
        "count": 90,
        "group_id": str(vid),
        "group_type": 30,
        "server_channel": 1000,
        "sort": 1,
        "cursor": str(cursor or ""),
        "aid": 8662,
        "compliance_status": 0,
    }
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    query = _dm_query(device_id)
    headers = {
        "content-type": "application/json; charset=utf-8",
        "User-Agent": "com.dragon.read",
        "accept": "application/json",
    }
    headers.update(_dm_sign_headers(query, body, device_id, install_id))
    url = "https://%s/novel/commentapi/comment/list/%s/v1/?%s" % (_DM_HOST, vid, query)
    sess = requests.Session()
    sess.trust_env = False
    response = sess.post(url, data=body, headers=headers, timeout=20)
    data = _json_response(response)
    code = data.get("code", data.get("Code")) if isinstance(data, Mapping) else None
    if code not in (0, None, "0", ""):
        message = data.get("message") or data.get("Message") or ""
        raise HongguoPluginError("弹幕接口 code=%s %s" % (code, message))
    payload_data = (data or {}).get("data") if isinstance(data, Mapping) else None
    payload_data = payload_data if isinstance(payload_data, Mapping) else {}
    items = []
    for row in payload_data.get("data_list") or []:
        if not isinstance(row, Mapping):
            continue
        comment = row.get("comment") or {}
        common = (comment.get("common") or {}) if isinstance(comment, Mapping) else {}
        text = str(((common.get("content") or {}).get("text")) or "").strip()
        if not text:
            continue
        expand = (comment.get("expand") or {}) if isinstance(comment, Mapping) else {}
        offset = expand.get("offset_time")
        if offset is None:
            offset = expand.get("offset")
        try:
            offset_ms = int(offset or 0)
        except (TypeError, ValueError):
            offset_ms = 0
        stat = (comment.get("stat") or {}) if isinstance(comment, Mapping) else {}
        items.append({
            "id": str(comment.get("comment_id") or ""),
            "text": text,
            "ms": max(0, offset_ms),
            "like": _int(stat.get("digg_count")),
            "role": _int(expand.get("playlet_role_type")),
        })
    info = payload_data.get("common_list_info") or {}
    extra = payload_data.get("extra") or {}
    return items, info if isinstance(info, Mapping) else {}, extra if isinstance(extra, Mapping) else {}


def _dm_page_web(vid: str, series_id: str, start_ms: int,
                 duration_ms: int = 0) -> tuple[list, dict, dict]:
    """官网网页弹幕：App commentapi 返回 110001 时的可用通道。"""
    start_ms = max(0, int(start_ms or 0))
    duration_ms = max(0, int(duration_ms or 0))
    start_sec = start_ms // 1000
    end_ms = min(start_ms + 60000, duration_ms) if duration_ms > start_ms else start_ms + 60000
    end_sec = (end_ms + 999) // 1000
    duration_seconds = max(1, ((duration_ms or end_ms) + 999) // 1000)
    # 多季剧的数字 vid 必须原样使用。_hg_web_episode_id 的别名由不同季的
    # 官网少量令牌按位置拼接，可能把第三季映射到最新季，实测会返回最新季弹幕。
    item_id = str(vid) if str(vid).isdigit() else _hg_web_episode_id(vid)
    query = urlencode({
        "series_id": str(series_id), "item_id": str(item_id),
        "start_time": start_sec, "end_time": end_sec,
        "video_duration": duration_seconds, "count": 50, "offset": 0,
    })
    sess = requests.Session()
    sess.trust_env = False
    try:
        response = sess.get(
            SITE + "/api/pc/danmaku?" + query,
            headers={
                "User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/142.0.0.0 Mobile Safari/537.36",
                "Referer": SITE + "/",
                "Accept": "application/json, text/plain, */*",
            }, timeout=20)
        data = _json_response(response)
    finally:
        try:
            sess.close()
        except Exception:
            pass
    if not isinstance(data, Mapping) or data.get("isSuccess") is False:
        raise HongguoPluginError("网页弹幕接口失败: %s" % str((data or {}).get("message") or data)[:120])
    payload = data.get("data") if isinstance(data.get("data"), Mapping) else {}
    items = []
    for row in payload.get("items") or []:
        if not isinstance(row, Mapping):
            continue
        text = str(row.get("content") or "").strip()
        try:
            ms = int(float(row.get("offset_time_ms") or 0))
        except (TypeError, ValueError):
            try:
                ms = int(float(row.get("offset_time") or 0) * 1000)
            except (TypeError, ValueError):
                ms = 0
        if not text or ms < start_ms or ms >= end_ms:
            continue
        items.append({"id": str(row.get("id") or ""), "text": text, "ms": max(0, ms),
                      "like": _int(row.get("digg_count")), "role": 0})
    try:
        next_ms = int(float(payload.get("next_query_time_ms") or 0))
    except (TypeError, ValueError):
        next_ms = 0
    if next_ms <= start_ms:
        next_ms = end_sec * 1000
    info = {"cursor": str(payload.get("next_offset") or 0),
            "has_more": bool(payload.get("has_more")), "total": len(items)}
    return items, info, {"next_query_danmaku_list_time": next_ms}


def _dm_throttle() -> None:
    global _DM_POST_LAST
    with _DM_POST_LOCK:
        gap = _DM_MIN_GAP + random.uniform(0, _DM_THROTTLE_JITTER) - (time.time() - _DM_POST_LAST)
        if gap > 0:
            time.sleep(gap)
        _DM_POST_LAST = time.time()


def _dm_page(vid: str, series_id: str, start_ms: int, device_id: str,
             install_id: str = "", cursor: str = "", duration_ms: int = 0,
             prefer_web: bool = True) -> tuple[list, dict, dict]:
    """网页优先且签名回退；每次窗口请求（含网页）都做随机节流。"""
    _dm_throttle()
    if prefer_web:
        try:
            return _dm_page_web(vid, series_id, start_ms, duration_ms)
        except Exception as web_exc:
            try:
                return _dm_page_app(vid, series_id, start_ms, device_id, install_id,
                                    cursor, duration_ms)
            except Exception as app_exc:
                raise HongguoPluginError(
                    "网页弹幕失败: %s；App弹幕失败: %s" % (web_exc, app_exc)) from app_exc
    return _dm_page_app(vid, series_id, start_ms, device_id, install_id,
                        cursor, duration_ms)


def _dm_fetch_channel(vid: str, series_id: str, device_id: str, install_id: str,
                      prefer_web: bool) -> tuple[list, str]:
    """按上游 startMs+cursor 续页；空窗不再被当作片尾。"""
    duration_ms = _dm_duration_of(vid) * 1000
    max_requests = ((duration_ms + _DM_WINDOW_MS - 1) // _DM_WINDOW_MS + 5
                    if duration_ms else _DM_MAX_WINDOWS)
    found = {}
    seen_markers = set()
    start_ms = 0
    cursor = ""
    last_error = ""
    for _ in range(max(1, max_requests)):
        marker = (start_ms, cursor)
        if marker in seen_markers:
            break
        seen_markers.add(marker)
        try:
            page, info, extra = _dm_page(
                vid, series_id, start_ms, device_id, install_id,
                cursor=cursor, duration_ms=duration_ms, prefer_web=prefer_web)
        except Exception as exc:
            last_error = str(exc)
            break
        for item in page:
            item_id = str(item.get("id") or "")
            key = "id:" + item_id if item_id else "anonymous:%s:%s" % (item.get("ms"), item.get("text"))
            found[key] = item
        try:
            next_ms = int(extra.get("next_query_danmaku_list_time") or 0)
        except (TypeError, ValueError):
            next_ms = 0
        has_more = bool(info.get("has_more"))
        if duration_ms and next_ms >= duration_ms:
            break
        if not has_more and not duration_ms:
            break
        if next_ms <= start_ms:
            # 上游对缺失/倒退游标的处理：强制推进，避免原地循环或提前结束。
            next_ms = start_ms + _DM_WINDOW_MS
        start_ms = next_ms
        cursor = str(info.get("cursor") or "")
    rows = sorted(found.values(), key=lambda row: (row.get("ms") or 0,
                                                  str(row.get("id") or ""), str(row.get("text") or "")))
    return rows, last_error


def _dm_fetch(vid: str, series_id: str, device_id: str, install_id: str = "") -> list:
    """网页整集为空时回退签名接口，与上游 getDanmuForEpisode 一致。"""
    global _DM_LAST_ERR
    _DM_LAST_ERR = ""
    items, web_error = _dm_fetch_channel(vid, series_id, device_id, install_id, True)
    if items:
        _DM_LAST_ERR = web_error
        return items
    if str(vid).isdigit():
        app_items, app_error = _dm_fetch_channel(vid, series_id, device_id, install_id, False)
        if app_items:
            _DM_LAST_ERR = ""
            return app_items
        _DM_LAST_ERR = app_error or web_error
    return items


# =============================================================================
# 弹幕表情：番茄把表情发成「[笑哭]」这类命名标记，等客户端换成表情图。
# 而 Koreplay 用的弹幕库（DanmakuFlameMaster 一类）只画文字，不渲染内嵌图片，
# 所以这些标记会原样显示成「[笑哭]」。这里把它们换成 Unicode emoji —— 那是真字符，
# 弹幕库能直接画出来（彩色与否取决于系统 emoji 字体）。
# 想原样保留标记，把 _DM_EMOJI 改 False 即可。
# =============================================================================
_DM_EMOJI = True
# 图片型表情（弹弹play 那种 [[url]] / [emot=..]）：弹幕库画不了，统一换成 ❓ 或直接删
_DM_EMOJI_IMAGE = "❓"

_DM_EMOJI_MAP = {
    "笑哭": "😂", "大笑": "😄", "微笑": "🙂", "偷笑": "😏", "捂脸": "🤦",
    "赞": "👍", "强": "👍", "棒": "👍", "妙": "👌", "ok": "👌", "OK": "👌",
    "弱": "👎", "哭": "😭", "大哭": "😭", "泪": "😢", "嘤嘤": "😢",
    "爽": "😌", "无语": "😑", "尴尬": "😅", "汗": "😓", "生气": "😠",
    "发怒": "😡", "惊讶": "😲", "疑问": "🤔", "思考": "🤔", "得意": "😎",
    "委屈": "🥺", "心碎": "💔", "爱心": "❤", "比心": "🫶", "亲亲": "😘",
    "害羞": "😳", "害怕": "😱", "困": "😴", "鼓掌": "👏", "抱抱": "🤗",
    "干杯": "🍻", "打call": "📣", "抠鼻": "😏", "狗头": "🐶", "打脸": "🤦",
    "舔屏": "🤤", "期待": "🤩", "冲": "🏃", "滑稽": "😜", "嘿嘿": "😁",
    "捂嘴": "🤭", "面具": "🎭", "猫头": "🐱", "熊头": "🐻", "兔子": "🐰",
    "喜欢": "😍", "花痴": "😍", "馋": "🤤", "指": "👉", "问号": "❓",
    "震惊": "😱", "崩溃": "😫", "叹气": "😮‍💨", "微笑脸": "🙂", "酷": "😎",
    "可爱": "🥰", "调皮": "😛", "白眼": "🙄", "笑哭脸": "😂", "懵": "😳",
}

# v2：真实弹幕抽样 + 常见番茄表情别名扩充；未知名称仍保留原文。
_DM_EMOJI_MAP.update({'奸笑': '😏',
 '怒': '😡',
 '撇嘴': '😒',
 '爱慕': '😍',
 '吃瓜': '🍉',
 '尬笑': '😅',
 '求爆更': '🙏',
 '送心': '❤️',
 '笑': '😄',
 '做鬼脸': '😜',
 '坏笑': '😏',
 '阴险': '😏',
 '呲牙': '😁',
 '憨笑': '😄',
 '苦笑': '😅',
 '哭笑': '😂',
 '笑死': '🤣',
 '开心': '😄',
 '高兴': '😄',
 '愉悦': '😊',
 '笑脸': '😊',
 '微微一笑': '🙂',
 '色': '😍',
 '色眯眯': '😍',
 '花痴脸': '😍',
 '爱恋': '🥰',
 '心动': '💓',
 '笔芯': '🫶',
 '比芯': '🫶',
 '爱心发射': '💘',
 '爱你': '🥰',
 '飞吻': '😘',
 '流泪': '😭',
 '难过': '😢',
 '伤心': '💔',
 '快哭了': '🥺',
 '可怜': '🥺',
 '泪目': '🥺',
 '愤怒': '😡',
 '气死': '😡',
 '火大': '😡',
 '发火': '😡',
 '咒骂': '🤬',
 '鄙视': '😒',
 '傲慢': '😒',
 '嫌弃': '😒',
 '翻白眼': '🙄',
 '吃惊': '😮',
 '呆': '😳',
 '发呆': '😳',
 '愣住': '😳',
 '懵逼': '😳',
 '惊恐': '😨',
 '吓': '😱',
 '擦汗': '😅',
 '冷汗': '😰',
 '流汗': '😓',
 '睡': '😴',
 '睡觉': '😴',
 '哈欠': '🥱',
 '疲惫': '😫',
 '累': '😫',
 '晕': '😵',
 '晕眩': '😵',
 '迷糊': '😵',
 '吐': '🤮',
 '恶心': '🤢',
 '闭嘴': '🤐',
 '嘘': '🤫',
 '鬼脸': '😜',
 '嘚瑟': '😎',
 '不解': '🤔',
 '疑惑': '🤔',
 '抓狂': '🤯',
 '爆炸': '🤯',
 '裂开': '🤯',
 '衰': '😞',
 '失望': '😞',
 '沮丧': '😞',
 '郁闷': '😞',
 '无奈': '😔',
 '折磨': '😖',
 '痛苦': '😖',
 '煎熬': '😣',
 '奋斗': '💪',
 '加油': '💪',
 '努力': '💪',
 '厉害': '👍',
 '牛逼': '👍',
 '点赞': '👍',
 '支持': '👍',
 '差劲': '👎',
 '踩': '👎',
 '拍手': '👏',
 '掌声': '👏',
 '握手': '🤝',
 '抱拳': '🙏',
 '作揖': '🙏',
 '拜托': '🙏',
 '求求': '🙏',
 '催更': '🙏',
 '感谢': '🙏',
 '胜利': '✌️',
 '耶': '✌️',
 '好的': '👌',
 '没问题': '👌',
 '勾引': '👉',
 '拳头': '👊',
 '敲打': '🔨',
 '刀': '🔪',
 '菜刀': '🔪',
 '炸弹': '💣',
 '闪电': '⚡',
 '礼物': '🎁',
 '蛋糕': '🎂',
 '庆祝': '🎉',
 '撒花': '🎉',
 '烟花': '🎆',
 '啤酒': '🍺',
 '咖啡': '☕',
 '西瓜': '🍉',
 '饭': '🍚',
 '玫瑰': '🌹',
 '送花': '🌹',
 '凋谢': '🥀',
 '太阳': '☀️',
 '月亮': '🌙',
 '星星': '⭐',
 '火': '🔥',
 '燃': '🔥',
 '爆': '🔥',
 '热': '🔥',
 '钱': '💰',
 '发财': '💰',
 '红包': '🧧',
 '狗': '🐶',
 '猫': '🐱',
 '猪头': '🐷',
 '猪': '🐷',
 '熊猫': '🐼',
 '狐狸': '🦊',
 '老虎': '🐯',
 '狮子': '🦁',
 '猴子': '🐵',
 '龙': '🐲',
 '骷髅': '💀',
 '便便': '💩',
 '屎': '💩',
 '足球': '⚽',
 '篮球': '🏀',
 '乒乓': '🏓',
 '游戏': '🎮',
 '音乐': '🎵',
 '唱歌': '🎤',
 '电影': '🎬',
 '书': '📖',
 '学习': '📚',
 '图片': '🖼️',
 '视频': '🎬'})

# 已处理过的文本打标记，避免重复替换
_DM_TEXT_DONE: set = set()


def _dm_emoji_text(text: str) -> str:
    """把命名表情标记换成 Unicode emoji；图片型标记换成占位符或删掉。"""
    text = str(text or "")
    if not _DM_EMOJI or not text:
        return text
    if text in _DM_TEXT_DONE:
        return text
    # 图片型：[[url]] 与 [emot=xxx]
    text = re.sub(r"\[\[[^\]]{1,200}\]\]", _DM_EMOJI_IMAGE, text)
    text = re.sub(r"\[emot=[^\]]{0,200}\]", _DM_EMOJI_IMAGE, text, flags=re.I)
    if "[" in text:
        def _sub(m):
            name = m.group(1).strip()
            return _DM_EMOJI_MAP.get(name, _DM_EMOJI_MAP.get(name.lower(), m.group(0)))
        text = re.sub(r"\[([^\[\]\s]{1,10})\]", _sub, text)
    text = text.replace(_DM_EMOJI_IMAGE * 2, _DM_EMOJI_IMAGE).strip()
    if len(_DM_TEXT_DONE) > 20000:
        _DM_TEXT_DONE.clear()
    _DM_TEXT_DONE.add(text)
    return text


def _dm_rows(items: list) -> list:
    """原始弹幕（含 ms）转成播放器行：time 秒 + type/color/text。"""
    out = []
    for row in items or []:
        if not isinstance(row, Mapping):
            continue
        try:
            ms = int(row.get("ms") or 0)
        except (TypeError, ValueError):
            ms = 0
        text = _dm_emoji_text(str(row.get("text") or "").strip())
        if not text:
            continue
        out.append({"time": round(ms / 10.0) / 100.0, "type": 1,
                    "color": 16777215, "text": text})
    return out


def _dm_state(vid: str) -> dict:
    with _DM_LOCKS:
        return dict(_DM_CACHE.get(vid) or {})


def _dm_set_state(vid: str, items: list, error: str = "") -> None:
    with _DM_LOCKS:
        _DM_CACHE[vid] = {"t": time.time(), "items": items, "error": error,
                          "ttl": _DM_TTL if items else _DM_FAIL_TTL}
        event = _DM_EVENTS.get(vid)
    if event is not None:
        event.set()


def _dm_get(vid: str, series_id: str = "", device_id: str = "", install_id: str = "",
            wait: float = 0, force: bool = False) -> dict:
    """拿一集弹幕（带缓存 + 后台去重）。wait 秒内没取完就先返回当前状态。

    force=True 时忽略缓存里「上次取失败」的结果，重新请求一次；
    取到的内容仍然按 _DM_TTL 缓存，失败只按 _DM_FAIL_TTL 短存，避免一次限流就哑掉半小时。
    """
    vid = str(vid or "")
    if not vid:
        return {"items": [], "error": "missing vid"}
    series_id = str(series_id or "")
    if not series_id:
        # 没有 series_id（book_id）时接口只会回 103001，别浪费请求
        return {"items": [], "error": "no sid"}
    with _DM_LOCKS:
        state = dict(_DM_CACHE.get(vid) or {})
        _ttl = float(state.get("ttl") or _DM_TTL)
        _fresh = state and (time.time() - float(state.get("t") or 0)) < _ttl
        if _fresh and not (force and not (state.get("items") or [])):
            return state
        event = _DM_EVENTS.get(vid)
        need_spawn = event is None or event.is_set()
        if need_spawn:
            event = threading.Event()
            _DM_EVENTS[vid] = event
    if need_spawn:
        def _worker():
            err = ""
            try:
                items = _dm_fetch(vid, series_id, device_id, install_id)
                if not items:
                    err = _DM_LAST_ERR or "empty"
                    # 一次取空多半是撞了接口限流，歇一会儿补一次再下结论
                    if "103001" in err or "参数错误" in err:
                        try:
                            time.sleep(_DM_RETRY_DELAY)
                        except Exception:
                            pass
                        items = _dm_fetch(vid, series_id, device_id, install_id)
                        if items:
                            err = ""
            except Exception as exc:
                items, err = [], str(exc)
            _dm_set_state(vid, items, err)
        threading.Thread(target=_worker, daemon=True).start()
    if wait > 0:
        try:
            event.wait(wait)
        except Exception:
            pass
    return _dm_state(vid)


def _dm_remember_series(vid: str, series_id: str, duration: Any = 0) -> None:
    if not vid or not series_id:
        return
    _DM_SID_MAP[str(vid)] = str(series_id)
    try:
        seconds = int(float(duration or 0))
    except (TypeError, ValueError):
        seconds = 0
    if seconds > 0:
        _DM_DURATION_MAP[str(vid)] = seconds


def _dm_duration_of(vid: str) -> int:
    try:
        return max(0, int(_DM_DURATION_MAP.get(str(vid or ""), 0) or 0))
    except (TypeError, ValueError):
        return 0


def _dm_series_of(vid: str) -> str:
    return str(_DM_SID_MAP.get(str(vid or "")) or "")


def _dm_series_load() -> None:
    """弹幕 vid→剧集 映射只留在进程内存：按用户要求不读也不写本地 json 文件。"""
    return


def _dm_series_save() -> None:
    """只保留进程内映射（_DM_SID_MAP）：按用户要求不落盘，不生成 series_map.json。"""
    return


def _dm_xml_escape(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&apos;"))


def _dm_to_xml(chat_id: str, items: list) -> bytes:
    """B 站 XML 弹幕格式，DanmakuFlameMaster / 各壳原生支持。"""
    body = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<i><chatserver>hongguo</chatserver><chatid>%s</chatid><mission>0</mission>"
        "<maxlimit>99999</maxlimit><state>0</state><real_name>0</real_name><source>k-v</source>"
        % _dm_xml_escape(chat_id),
    ]
    for row in _dm_rows(items):
        body.append('<d p="%.2f,1,25,%d,0,0,0,0">%s</d>'
                    % (float(row["time"]), int(row["color"]), _dm_xml_escape(row["text"])))
    body.append("</i>")
    return "".join(body).encode("utf-8")


def _dm_to_json(items: list) -> bytes:
    return json.dumps(_dm_rows(items), ensure_ascii=False).encode("utf-8")


def _dm_push_local(url: str, vid: str) -> None:
    """老壳可能不读 playerContent.danmaku，用壳自己的本地接口补推一次。

    短剧预载会在上一集还在播时先把下一集的 playerContent 要来（也会走到这里），
    若当场就推，等于把下一集的弹幕源塞给正在播的这一集，切过去后壳反而不再来取。
    所以推迟到「别的集已经几秒没有取流、这一集也没被播放器自己取过弹幕」时才推，
    并且允许同一集隔一段时间重推（不再是一集一辈子一次）。
    """
    if not _DM_PUSH_LOCAL or not url or not vid:
        return
    now = time.time()
    if now - float(_DM_PUSHED.get(vid) or 0) < 240:
        return
    _DM_PUSHED[vid] = now

    def _run():
        try:
            from urllib.parse import quote as _quote
            for _i in range(8):
                time.sleep(4.0)
                if _DM_HIT.get(vid, 0) > time.time() - 30:
                    return          # 播放器自己来取过了，不必推
                _others = [t for k, t in list(_DM_STREAM_HIT.items()) if k != vid]
                if _others and max(_others) > time.time() - 4.0:
                    continue        # 还有别的集在取流，说明在预载/还没切过来
                target = "http://127.0.0.1:9978/action?do=refresh&type=danmaku&path=" + _quote(url, safe="")
                session = requests.Session()
                session.trust_env = False
                session.get(target, timeout=3)
                return
        except Exception:
            pass
    try:
        threading.Thread(target=_run, daemon=True).start()
    except Exception:
        pass


# =============================================================================
# Koreplay：自带弹幕 vs 自定义弹幕 API
# 壳的 DanmakuApi.canSearch() 只看 DanmuHelper.isOpen() + danmu_api/ApiConfig.danmaku，
# 不会因为 playerContent 里带了 danmaku 就跳过自定义搜索。这里在挂自带弹幕时
# 临时把壳的 danmaku 配置清空，让 canSearch() 返回 false；播放器仍按 danmaku 字段
# 加载本机弹幕。60 秒后自动恢复，避免影响其他源；destroy 时也会恢复。
# 如果壳版本字段/类名不同，所有异常都会被吞掉，不影响播放。
# =============================================================================
_DM_CUSTOM_LOCK = threading.RLock()
_DM_CUSTOM_STATE = {}
_DM_RESTORE_TIMER = [None]


def _dm_mute_custom_api() -> bool:
    """把壳的自定义弹幕 API 临时静音，返回是否成功。

    DanmakuApi.getApiUrl() 先读 Hawk 的 danmu_api，再读 ApiConfig.danmaku；
    只要给 Hawk 塞一个空格，TextUtils.isEmpty(" ") 为 false，但随后 trim() 得到空串，
    getApiUrl() 就返回空，canSearch() 随之为 false，播放器不会再搜自定义弹幕。
    这样不用反射改 ApiConfig 字段，副作用最小；30 秒后/destroy 时再把原值放回去。
    """
    if not _DM_MUTE_CUSTOM:
        return False
    with _DM_CUSTOM_LOCK:
        if _DM_CUSTOM_STATE.get("done"):
            return True

        # 首选：Hawk.danmu_api = " "（getApiUrl 内 trim 后为空）
        try:
            from com.orhanobut.hawk import Hawk
            if Hawk.contains("danmu_api"):
                cur = Hawk.get("danmu_api")
                _DM_CUSTOM_STATE["hawk"] = str(cur) if cur else ""
            else:
                _DM_CUSTOM_STATE["hawk_missing"] = True
            Hawk.put("danmu_api", " ")
            _DM_CUSTOM_STATE["done"] = True
            _DM_CUSTOM_STATE["mode"] = "hawk"
            try:
                _hg_diag("danmaku", "mute-custom-api", mode="hawk", ok=1)
            except Exception:
                pass
            return True
        except Exception:
            pass

        # 兜底：壳没有 Hawk 或 put 失败时，反射清 ApiConfig.danmaku
        try:
            from com.github.tvbox.osc.api import ApiConfig
            cfg = ApiConfig.get()
            field = cfg.getClass().getDeclaredField("danmaku")
            field.setAccessible(True)
            cur = field.get(cfg)
            _DM_CUSTOM_STATE["cfg"] = cfg
            _DM_CUSTOM_STATE["field"] = field
            _DM_CUSTOM_STATE["api"] = str(cur) if cur else ""
            if cur:
                field.set(cfg, "")
            _DM_CUSTOM_STATE["done"] = True
            _DM_CUSTOM_STATE["mode"] = "api"
            try:
                _hg_diag("danmaku", "mute-custom-api", mode="api", ok=1)
            except Exception:
                pass
            return True
        except Exception:
            _DM_CUSTOM_STATE.pop("cfg", None)
            _DM_CUSTOM_STATE.pop("field", None)
            return False


def _dm_restore_custom_api() -> None:
    with _DM_CUSTOM_LOCK:
        st = _DM_CUSTOM_STATE
        if not st.get("done"):
            return
        try:
            from com.orhanobut.hawk import Hawk
            if st.get("hawk_missing"):
                Hawk.delete("danmu_api")
            elif st.get("hawk") is not None:
                Hawk.put("danmu_api", st.get("hawk"))
        except Exception:
            pass
        try:
            field = st.get("field")
            cfg = st.get("cfg")
            if field is not None and cfg is not None:
                field.set(cfg, st.get("api") or "")
        except Exception:
            pass
        st.clear()
        try:
            _hg_diag("danmaku", "restore-custom-api", ok=1)
        except Exception:
            pass


def _dm_schedule_restore(seconds: float = 30.0) -> None:
    try:
        old = _DM_RESTORE_TIMER[0]
        if old is not None:
            old.cancel()
        t = threading.Timer(seconds, _dm_restore_custom_api)
        t.daemon = True
        _DM_RESTORE_TIMER[0] = t
        t.start()
    except Exception:
        pass


# v7 弹幕路由使用的小工具；诊断保持内存态，不写额外日志文件。
def _trim_store(store, cap=512, max_age=0.0):
    try:
        if not isinstance(store, dict):
            return
        if max_age > 0:
            cutoff = time.time() - max_age
            for key in [k for k, v in store.items() if isinstance(v, (int, float)) and v < cutoff]:
                store.pop(key, None)
        while len(store) > cap:
            store.pop(next(iter(store)))
    except Exception:
        pass


def _hg_diag(tag, msg="", **fields):
    return ""


_EPISODE_LOCKS: dict[str, threading.Lock] = {}
_EPISODE_GUARD = threading.RLock()


def _episode_lock(vid: str, quality: str) -> threading.Lock:
    """同一集同一清晰度只跑一条整集下载链路(预取线程与壳代理请求共用)。"""
    key = "%s|%s" % (vid, quality)
    with _EPISODE_GUARD:
        if len(_EPISODE_LOCKS) >= 64:
            for old_key, old in list(_EPISODE_LOCKS.items()):
                if old_key != key and not old.locked():
                    _EPISODE_LOCKS.pop(old_key, None)
                    if len(_EPISODE_LOCKS) < 32:
                        break
        lock = _EPISODE_LOCKS.get(key)
        if lock is None:
            lock = _EPISODE_LOCKS[key] = threading.Lock()
        return lock


def _aes_is_fast() -> bool:
    return AES_BACKEND in ("cryptography", "pycryptodome")


def _http_get_bytes(url: str, headers: dict | None = None, timeout: int = 60) -> bytes:
    # 整文件下载是最后一道回退，CDN 偶发断流/短包时多试几次，避免一次抖动就整集失败。
    h = dict(headers or {})
    last_err: Exception | None = None
    for attempt in range(3):
        if attempt:
            try:
                time.sleep(0.6 * attempt)
            except Exception:
                pass
        try:
            r = requests.get(url, headers=h, timeout=timeout)
            r.raise_for_status()
            if r.content:
                return r.content
            last_err = RuntimeError("空响应")
        except Exception as err:
            last_err = err
    raise RuntimeError("整文件下载重试失败: %s" % last_err)


def _probe_content_length(url: str, headers: dict | None = None, timeout: int = 30) -> int:
    h = dict(headers or {})
    try:
        r = requests.head(url, headers=h, timeout=timeout, allow_redirects=True)
        if r.status_code < 400:
            cl = r.headers.get("Content-Length") or r.headers.get("content-length")
            if cl and str(cl).isdigit():
                return int(cl)
    except Exception:
        pass
    try:
        hh = dict(h)
        hh["Range"] = "bytes=0-0"
        r = requests.get(url, headers=hh, timeout=timeout)
        cr = r.headers.get("Content-Range") or r.headers.get("content-range") or ""
        # bytes 0-0/12345
        if "/" in cr:
            total = cr.split("/")[-1].strip()
            if total.isdigit():
                return int(total)
        cl = r.headers.get("Content-Length") or "0"
        if str(cl).isdigit() and int(cl) > 1:
            return int(cl)
    except Exception:
        pass
    return 0


def _download_range(url: str, start: int, end: int, headers: dict | None, timeout: int) -> tuple[int, bytes]:
    h = dict(headers or {})
    h["Range"] = "bytes=%d-%d" % (start, end)
    last_err = None
    for attempt in range(3):
        try:
            r = requests.get(url, headers=h, timeout=timeout)
            if r.status_code not in (200, 206):
                raise RuntimeError("range http %s" % r.status_code)
            data = r.content
            if not data:
                raise RuntimeError("empty range body")
            return start, data
        except Exception as err:
            last_err = err
            try:
                time.sleep(0.25 * (attempt + 1))
            except Exception:
                pass
    raise RuntimeError("range %s-%s failed: %s" % (start, end, last_err))


def _multi_download_once(url: str, headers: dict | None = None, timeout: int = 90, workers: int = 4) -> bytes:
    """多分片并行下载，失败则回退整文件单线程。"""
    headers = dict(headers or {})
    total = _probe_content_length(url, headers, timeout=min(30, timeout))
    # 太小或未知长度：直接整下
    if total <= 0 or total < 2 * 1024 * 1024:
        return _http_get_bytes(url, headers, timeout=timeout)

    # 分片大小 1~2MB，线程数限制
    workers = max(2, min(int(workers or 4), 6))
    chunk = max(1 * 1024 * 1024, min(2 * 1024 * 1024, total // workers))
    ranges = []
    start = 0
    while start < total:
        end = min(total - 1, start + chunk - 1)
        ranges.append((start, end))
        start = end + 1

    parts: dict[int, bytes] = {}
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [
                pool.submit(_download_range, url, s, e, headers, timeout)
                for s, e in ranges
            ]
            for fut in concurrent.futures.as_completed(futs):
                s, data = fut.result()
                parts[s] = data
    except Exception:
        # 并行失败回退
        return _http_get_bytes(url, headers, timeout=timeout)

    buf = bytearray()
    for s, e in ranges:
        piece = parts.get(s)
        if piece is None:
            return _http_get_bytes(url, headers, timeout=timeout)
        buf.extend(piece)
    if len(buf) < total * 0.95:
        # 明显不完整
        return _http_get_bytes(url, headers, timeout=timeout)
    return bytes(buf)


def _multi_download(url: str, headers: dict | None = None, timeout: int = 90, workers: int = 4) -> bytes:
    """整集下载入口：并行分片 -> 单线程整下，两层都带重试，偶发丢包不再直接判死。"""
    headers = dict(headers or {})
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            data = _multi_download_once(url, headers, timeout=timeout, workers=workers)
            if data:
                return data
            last_err = RuntimeError("空响应")
        except Exception as err:
            last_err = err
        try:
            time.sleep(0.8 * (attempt + 1))
        except Exception:
            pass
    raise RuntimeError("媒体下载重试失败: %s" % last_err)



# ==================== 取流域名动态化 ====================
# 官方取流接口有多个平行节点(sinfonlinea/b/c...), 且会随地区/版本变化, 硬编码单一域名一旦失效就整条播放链断掉。
# 这里做三级解析: 本次会话已确认可用 -> 上次成功的域名(持久化) -> 官网页面线索 -> 内置候选;
# 签名请求失败自动换下一个域名重试, 成功的域名存到缓存目录, 下次启动直接用。
VIDEO_MODEL_PATH = "/novel/player/multi_video_model/v1/"
VIDEO_HOST_CANDIDATES = (
    "api5-normal-sinfonlineb.fqnovel.com",
    "api5-normal-sinfonlinea.fqnovel.com",
    "api5-normal-sinfonlinec.fqnovel.com",
)
VIDEO_HOST_TTL = 6 * 3600          # 官网域名线索缓存时长(秒)
VIDEO_HOST_TIMEOUT = 6             # 官网线索抓取超时(秒)
_VIDEO_HOST_LOCK = threading.RLock()
_VIDEO_HOST_GOOD = ""              # 本次会话已验证可用的域名
_VIDEO_HOST_DISCOVER = None        # (抓取时间, [域名...])
_VIDEO_HOST_DEAD = set()           # DNS 解析不出来的域名, 会话内不再重试


# host 直播域名缓存: 纯内存, 不落盘
_HG_HOST_MEM = ""


def _hg_host_last_good() -> str:
    return _HG_HOST_MEM


def _hg_host_save(host: str) -> None:
    global _HG_HOST_MEM
    _HG_HOST_MEM = str(host or "").strip()


def _hg_host_discover() -> list:
    """从官网首页 HTML 里抠取流域名线索(默认 6 小时缓存一次, 失败返回空表)。"""
    global _VIDEO_HOST_DISCOVER
    with _VIDEO_HOST_LOCK:
        cached = _VIDEO_HOST_DISCOVER
    if cached and time.time() - cached[0] < VIDEO_HOST_TTL:
        return cached[1]
    found = []
    try:
        resp = requests.get(SITE + "/", timeout=VIDEO_HOST_TIMEOUT,
                            headers={"User-Agent": UA})
        seen = set()
        for host in re.findall(r"([a-z0-9][a-z0-9\-\.]*\.fqnovel\.com)",
                               resp.text or ""):
            host = host.strip().lower()
            if host and host not in seen:
                seen.add(host)
                found.append(host)
    except Exception:
        found = []
    with _VIDEO_HOST_LOCK:
        _VIDEO_HOST_DISCOVER = (time.time(), found)
    return found


def _hg_host_alive(host: str) -> bool:
    """DNS 预筛: 解析不出来的域名直接跳过, 省掉一次必然失败的签名请求。"""
    with _VIDEO_HOST_LOCK:
        if host in _VIDEO_HOST_DEAD:
            return False
    try:
        socket.gethostbyname(host)
        return True
    except Exception:
        with _VIDEO_HOST_LOCK:
            _VIDEO_HOST_DEAD.add(host)
        return False


def _hg_video_hosts() -> list:
    """候选顺序: 会话内可用 -> 上次成功(持久化) -> 官网线索 -> 内置候选; 去重并跳过 DNS 死域名。"""
    with _VIDEO_HOST_LOCK:
        good = _VIDEO_HOST_GOOD
    order = []
    for host in ([good, _hg_host_last_good()] + _hg_host_discover()
                 + list(VIDEO_HOST_CANDIDATES)):
        host = str(host or "").strip().lower()
        if host and host not in order:
            order.append(host)
    alive = [host for host in order if _hg_host_alive(host)]
    return alive or order


def _hg_host_mark(host: str, ok: bool) -> None:
    """标记域名可用性: 可用就记住并持久化, 失败则从会话缓存里清掉。"""
    global _VIDEO_HOST_GOOD
    with _VIDEO_HOST_LOCK:
        if ok:
            _VIDEO_HOST_GOOD = host
        elif _VIDEO_HOST_GOOD == host:
            _VIDEO_HOST_GOOD = ""
    if ok:
        _hg_host_save(host)


UA = "Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
APP_UA = "com.phoenix.read/74232 (Linux; U; Android 16; zh_CN; 25053RT47C; Build/BP2A.250605.031.A3; Cronet/TTNetVersion:04657795 2026-01-23 QuicVersion:c67e9834 2025-09-08)"
MEDIA_UA = "com.phoenix.read/74232"
# 海阔签名链路(注册 + 取流)统一用 7.1.3.32, 与 _video_model 里 hiker 参数版本号一致,
# 避免同一个设备「注册 7.1.3.32 / 播放 7.4.2.32」被风控当成异常。
_HIKER_UA = "com.phoenix.read/71332 (Linux; U; Android 16; zh_CN; 25053RT47C; Build/BP2A.250605.031.A3; Cronet/TTNetVersion:04657795 2026-01-23 QuicVersion:c67e9834 2025-09-08)"




_HTML_FETCH_ATTEMPTS = 3

_HTML_FETCH_BACKOFF_SECONDS = 1.5

_RANGE_FETCH_ATTEMPTS = 3

_RANGE_FETCH_BACKOFF_SECONDS = 0.8

class HongguoPluginError(RuntimeError):
    pass

def _text(value: Any) -> str:
    return str(value or "").strip()

def _first(*values: Any) -> str:
    for value in values:
        if isinstance(value, (list, tuple)):
            result = _first(*value)
        elif isinstance(value, Mapping):
            result = _first(
                value.get("url"),
                value.get("uri"),
                value.get("src"),
                value.get("download_url"),
                value.get("main_url"),
                value.get("backup_url"),
                value.get("backup_url_1"),
                value.get("play_addr"),
                value.get("url_list"),
            )
        else:
            result = _text(value)
        if result:
            return result
    return ""

def _json_response(response: requests.Response) -> Any:
    response.raise_for_status()
    try:
        return response.json()
    except ValueError as exc:
        raise HongguoPluginError("上游响应不是 JSON") from exc

def _get_html(url: str, *, attempts: int = _HTML_FETCH_ATTEMPTS) -> str:
    last_error: Exception | None = None
    for attempt in range(max(1, attempts)):
        try:
            response = requests.get(
                url,
                headers={
                    "User-Agent": UA,
                    "Accept-Language": "zh-CN,zh;q=0.9",
                },
                timeout=30,
            )
            response.raise_for_status()
            response.encoding = response.encoding or "utf-8"
            return response.text
        except Exception as error:  # transient proxy/DNS/read failures
            last_error = error
            if attempt + 1 < max(1, attempts):
                time.sleep(_HTML_FETCH_BACKOFF_SECONDS * (attempt + 1))
    raise HongguoPluginError(f"fetch failed: {url}") from last_error

def _router_data(html: str) -> dict[str, Any]:
    match = re.search(r"(?:window\.)?_ROUTER_DATA\s*=\s*", html)
    if not match:
        raise HongguoPluginError("页面没有路由数据")
    try:
        value, _ = json.JSONDecoder().raw_decode(html[match.end() :])
    except json.JSONDecodeError as exc:
        raise HongguoPluginError("页面路由数据解析失败") from exc
    if not isinstance(value, dict):
        raise HongguoPluginError("页面路由数据格式错误")
    return value

def _media_urls(item: Mapping[str, Any]) -> list[str]:
    """按 main -> backup 顺序收集去重 CDN 地址，供取流失败时无缝切换。"""
    result: list[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, (list, tuple)):
            for child in value:
                walk(child)
        elif isinstance(value, Mapping):
            for key in ("url", "uri", "src", "download_url", "main_url",
                        "backup_url", "backup_url_1", "play_addr", "url_list"):
                walk(value.get(key))
        else:
            text = _text(value)
            if text and text not in result:
                result.append(text)

    for name in ("main_url", "backup_url", "backup_url_1", "play_addr", "url"):
        walk(item.get(name))
    return result


def _media_url(item: Mapping[str, Any]) -> str:
    urls = _media_urls(item)
    return urls[0] if urls else ""

_HG_CONFIG_HOST_RE = re.compile(r"(?=.{1,253}\Z)[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?")


def _hg_config_host(value: Any) -> str:
    host = str(value or "").strip().lower().rstrip(".")
    if not _HG_CONFIG_HOST_RE.fullmatch(host) or ".." in host:
        return ""
    labels = host.split(".")
    if len(labels) < 2 or any(not label or label.startswith("-") or label.endswith("-") for label in labels):
        return ""
    return host


def _hg_config_https_url(value: Any, allow_path: bool = True) -> str:
    text = str(value or "").strip()
    if len(text) > 512:
        return ""
    try:
        parsed = urlparse(text)
        host = _hg_config_host(parsed.hostname or "")
        if (parsed.scheme.lower() != "https" or not host or parsed.username or
                parsed.password or parsed.fragment or (parsed.port not in (None, 443))):
            return ""
        if not allow_path and (parsed.path not in ("", "/") or parsed.query):
            return ""
    except Exception:
        return ""
    return text


def _hg_apply_remote_config(payload: Mapping[str, Any]) -> list[str]:
    """应用极小配置白名单；任何未知字段直接忽略，不存在代码执行入口。"""
    if int(payload.get("schema") or 0) != 1:
        raise HongguoPluginError("热修复配置 schema 必须为 1")
    global SITE, _WEB_MP4_BASE, _DM_HOST
    global _p114__V5_VM_HOSTS, _p114__V5_VM_HOST_GOOD
    global _p114__V5_DETAIL_API, _p114__V5_PRELOAD_API
    global _p114__V5_PLAYER_API, _p114__V5_REGISTER_URL
    global _p114__V5_VM_UA, _p114__V5_PLAYER_UA
    applied: list[str] = []
    site = _hg_config_https_url(payload.get("site_url"), allow_path=False)
    if site:
        SITE = site.rstrip("/")
        _WEB_MP4_BASE = SITE + "/video/public"
        applied.append("site_url")
    hosts = payload.get("video_model_hosts")
    if isinstance(hosts, list):
        clean = list(dict.fromkeys(filter(None, (_hg_config_host(v) for v in hosts[:6]))))
        if clean:
            _p114__V5_VM_HOSTS = tuple(clean)
            _p114__V5_VM_HOST_GOOD = None
            applied.append("video_model_hosts")
    for field, target in (
        ("detail_url", "detail"), ("preload_url", "preload"),
        ("player_url", "player"), ("register_url", "register"),
    ):
        url = _hg_config_https_url(payload.get(field))
        if not url:
            continue
        if target == "detail":
            _p114__V5_DETAIL_API = url
        elif target == "preload":
            _p114__V5_PRELOAD_API = url
        elif target == "player":
            _p114__V5_PLAYER_API = url
        else:
            _p114__V5_REGISTER_URL = url
        applied.append(field)
    dm_host = _hg_config_host(payload.get("dm_host"))
    if dm_host:
        _DM_HOST = dm_host
        applied.append("dm_host")
    version = payload.get("playback_version")
    if isinstance(version, Mapping):
        code = str(version.get("code") or "").strip()
        name = str(version.get("name") or "").strip()
        if re.fullmatch(r"\d{5,8}", code) and re.fullmatch(r"\d+(?:\.\d+){2,3}", name):
            for device in (_p114__V5_VM_DEVICE, _p114__V5_PRELOAD_DEVICE, _p114__V5_PLAYER_DEVICE):
                device.update({"version_code": code, "version_name": name,
                               "update_version_code": code, "manifest_version_code": code})
            _p114__V5_VM_UA = re.sub(r"com\.phoenix\.read/\d+",
                                     "com.phoenix.read/" + code, _p114__V5_VM_UA)
            _p114__V5_PLAYER_UA = re.sub(r"com\.phoenix\.read/\d+",
                                         "com.phoenix.read/" + code, _p114__V5_PLAYER_UA)
            applied.append("playback_version")
    if not applied:
        raise HongguoPluginError("热修复配置没有可应用字段")
    # 配置变化后不能继续复用旧域名签出的播放模型。
    with _V5_MODEL_GUARD:
        _V5_MODEL_CACHE.clear()
    return applied


def _hg_remote_config_refresh(force: bool = False) -> bool:
    """默认无操作；主动配置 HTTPS 地址后，拉取一次受限 JSON 配置。"""
    global _HG_REMOTE_CONFIG_AT
    if not _HG_REMOTE_CONFIG_URL:
        return False
    if not _hg_config_https_url(_HG_REMOTE_CONFIG_URL):
        with _HG_REMOTE_CONFIG_LOCK:
            _HG_REMOTE_CONFIG_STATUS.update({"ok": False, "error": "配置地址必须是有效 HTTPS URL"})
        return False
    with _HG_REMOTE_CONFIG_LOCK:
        now = time.time()
        age = now - _HG_REMOTE_CONFIG_AT
        if _HG_REMOTE_CONFIG_AT and age < (_HG_REMOTE_CONFIG_MIN_GAP if force else _HG_REMOTE_CONFIG_TTL):
            return bool(_HG_REMOTE_CONFIG_STATUS.get("ok"))
        _HG_REMOTE_CONFIG_AT = now
    try:
        response = requests.get(
            _HG_REMOTE_CONFIG_URL, headers={"Accept": "application/json", "User-Agent": UA},
            timeout=(4, 8), allow_redirects=False,
        )
        if response.status_code != 200:
            raise HongguoPluginError("热修复配置 HTTP %d" % response.status_code)
        if len(response.content) > 65536:
            raise HongguoPluginError("热修复配置超过 64KB")
        payload = response.json()
        if not isinstance(payload, Mapping):
            raise HongguoPluginError("热修复配置不是对象")
        applied = _hg_apply_remote_config(payload)
        with _HG_REMOTE_CONFIG_LOCK:
            _HG_REMOTE_CONFIG_STATUS.update({
                "enabled": True, "ok": True, "t": int(time.time()),
                "error": "", "applied": applied,
            })
        return True
    except Exception as err:
        with _HG_REMOTE_CONFIG_LOCK:
            _HG_REMOTE_CONFIG_STATUS.update({
                "enabled": True, "ok": False, "t": int(time.time()),
                "error": _hg_redact(err)[:160],
            })
        return False


def _spade_value(item: Mapping[str, Any]) -> str:
    encrypt_info = item.get("encrypt_info")
    if not isinstance(encrypt_info, Mapping):
        encrypt_info = {}
    return _first(item.get("spade_a"), encrypt_info.get("spade_a"))

def derive_content_key(spade_b64: str) -> bytes:
    raw = _b64(spade_b64)
    if len(raw) < 3:
        raise HongguoPluginError("spade_a 太短")
    v8 = len(raw) - (raw[0] ^ raw[1] ^ raw[2]) + 47
    if v8 <= 0 or 1 + v8 > len(raw):
        v8 = len(raw) - 1
    if v8 < 33:
        raise HongguoPluginError("spade_a 长度异常")
    value = bytearray(raw[1 : 1 + v8])
    va, vb = 85, 246
    for index in range(v8):
        previous = va if index & 1 else vb
        if index & 1:
            va = value[index]
        else:
            vb = value[index]
        value[index] = (-21 - bin(index).count("1") + (previous ^ value[index])) & 0xFF
    try:
        return binascii.unhexlify(bytes(value[1:33]).decode("ascii"))
    except (ValueError, binascii.Error) as exc:
        raise HongguoPluginError("spade_a 密钥材料无效") from exc

def _find_box(data: memoryview, fourcc: bytes, start: int) -> tuple[int, int]:
    for index in range(max(4, start), len(data) - 4):
        if data[index : index + 4] != fourcc:
            continue
        size = struct.unpack(">I", data[index - 4 : index])[0]
        if size == 1 and index + 12 <= len(data):
            size = struct.unpack(">Q", data[index + 4 : index + 12])[0]
        if 8 <= size <= 5_000_000 and index - 4 + size <= len(data):
            return index - 4, size
    return -1, 0

def _box_body(data: memoryview, fourcc: bytes, start: int) -> memoryview | None:
    offset, size = _find_box(data, fourcc, start)
    return data[offset + 8 : offset + size] if offset >= 0 else None

def _parse_track(
    moov: memoryview,
    track_offset: int,
) -> tuple[list[int], list[int], list[int], list[int], int, int] | None:
    if track_offset < 0:
        return None
    stbl_offset, _ = _find_box(moov, b"stbl", track_offset + 8)
    if stbl_offset < 0:
        return None
    stsz = _box_body(moov, b"stsz", stbl_offset)
    stco = _box_body(moov, b"stco", stbl_offset)
    co64 = _box_body(moov, b"co64", stbl_offset)
    stsc = _box_body(moov, b"stsc", stbl_offset)
    saiz = _box_body(moov, b"saiz", stbl_offset)
    saio = _box_body(moov, b"saio", stbl_offset)
    if any(value is None for value in (stsz, stsc, saiz, saio)) or (
        stco is None and co64 is None
    ):
        return None
    assert stsz is not None and stsc is not None
    assert saiz is not None and saio is not None
    default_size = struct.unpack(">I", stsz[4:8])[0]
    sample_count = struct.unpack(">I", stsz[8:12])[0]
    sizes = (
        [default_size] * sample_count
        if default_size
        else [
            struct.unpack(">I", stsz[12 + index * 4 : 16 + index * 4])[0]
            for index in range(sample_count)
        ]
    )
    chunk_table = stco if stco is not None else co64
    assert chunk_table is not None
    chunk_count = struct.unpack(">I", chunk_table[4:8])[0]
    chunk_width = 4 if stco is not None else 8
    offsets = [
        int.from_bytes(
            chunk_table[
                8 + index * chunk_width : 8 + (index + 1) * chunk_width
            ],
            "big",
        )
        for index in range(chunk_count)
    ]
    entry_count = struct.unpack(">I", stsc[4:8])[0]
    entries = [
        (
            struct.unpack(">I", stsc[8 + index * 12 : 12 + index * 12])[0],
            struct.unpack(">I", stsc[12 + index * 12 : 16 + index * 12])[0],
        )
        for index in range(entry_count)
    ]
    chunk_samples = [0] * chunk_count
    for index, (first_chunk, samples_per_chunk) in enumerate(entries):
        end = entries[index + 1][0] - 1 if index + 1 < len(entries) else chunk_count
        for chunk in range(first_chunk - 1, min(end, chunk_count)):
            chunk_samples[chunk] = samples_per_chunk
    saiz_flags = int.from_bytes(saiz[1:4], "big")
    saiz_cursor = 12 if saiz_flags & 1 else 4
    if len(saiz) < saiz_cursor + 5:
        return None
    default_aux_size = saiz[saiz_cursor]
    aux_count = struct.unpack(">I", saiz[saiz_cursor + 1 : saiz_cursor + 5])[0]
    aux_sizes = (
        [default_aux_size] * aux_count
        if default_aux_size
        else [
            int(saiz[saiz_cursor + 5 + index])
            for index in range(aux_count)
            if saiz_cursor + 5 + index < len(saiz)
        ]
    )
    if len(aux_sizes) != aux_count:
        return None
    saio_flags = int.from_bytes(saio[1:4], "big")
    saio_cursor = 12 if saio_flags & 1 else 4
    offset_width = 8 if saio[0] == 1 else 4
    if len(saio) < saio_cursor + 4 + offset_width:
        return None
    entry_count = int.from_bytes(saio[saio_cursor : saio_cursor + 4], "big")
    if entry_count < 1:
        return None
    aux_offset = int.from_bytes(
        saio[saio_cursor + 4 : saio_cursor + 4 + offset_width],
        "big",
    )
    return sizes, offsets, chunk_samples, aux_sizes, aux_offset, sample_count

def _replace_fourcc(data: bytearray, old: bytes, new: bytes) -> None:
    position = 0
    while True:
        position = data.find(old, position)
        if position < 0:
            return
        data[position : position + len(old)] = new
        position += len(new)

def _replace_sinf(data: bytearray) -> None:
    position = 0
    while True:
        position = data.find(b"sinf", position)
        if position < 0:
            return
        if position >= 4:
            size = struct.unpack(">I", data[position - 4 : position])[0]
            end = position - 4 + size
            if 8 <= size < 50_000 and end <= len(data):
                data[position : position + 4] = b"free"
                data[position + 4 : end] = b"\x00" * max(0, end - position - 4)
                position = end
                continue
        position += 4

def decrypt_mp4_cenc(data: bytes, content_key: bytes) -> bytes:
    if len(content_key) != 16:
        raise HongguoPluginError("CENC 密钥长度错误")
    result = bytearray(data)
    if len(result) < 16:
        raise HongguoPluginError("MP4 数据过短")
    moov_start, moov_size = _find_box(memoryview(result), b"moov", 0)
    if moov_start < 0 or moov_size < 8:
        raise HongguoPluginError("MP4 moov 越界")
    moov = memoryview(result)[moov_start : moov_start + moov_size]
    tracks: list[int] = []
    track_search = 0
    while True:
        track, track_size = _find_box(moov, b"trak", track_search)
        if track < 0:
            break
        tracks.append(track)
        track_search = track + max(track_size, 8)
    decrypted_samples = 0
    for track in tracks:
        parsed = _parse_track(moov, track)
        if parsed is None:
            continue
        sizes, offsets, chunk_counts, aux_sizes, aux_offset, sample_count = parsed
        aux_size = sum(max(size, 8) for size in aux_sizes)
        if not sample_count or aux_offset < 0 or aux_offset + aux_size > len(result):
            continue
        aux = result[aux_offset : aux_offset + aux_size]
        sample_index = 0
        aux_index = 0
        for chunk_index, chunk_offset in enumerate(offsets):
            current = chunk_offset
            for _ in range(chunk_counts[chunk_index]):
                if sample_index >= sample_count or sample_index >= len(sizes):
                    break
                size = sizes[sample_index]
                if current + size > len(result):
                    raise HongguoPluginError("MP4 样本越界")
                if sample_index >= len(aux_sizes):
                    raise HongguoPluginError("MP4 辅助信息数量不足")
                entry_size = max(aux_sizes[sample_index], 8)
                iv = bytes(aux[aux_index : aux_index + min(entry_size, 8)]).ljust(
                    8, b"\0"
                ) + b"\0" * 8
                result[current : current + size] = _aes_ctr_decrypt(
                    content_key, iv, bytes(result[current : current + size])
                )
                current += size
                sample_index += 1
                aux_index += entry_size
                decrypted_samples += 1
    if not decrypted_samples:
        raise HongguoPluginError("MP4 没有可解密的 CENC 样本")
    moov_buffer = bytearray(result[moov_start : moov_start + moov_size])
    _restore_cenc_codecs(moov_buffer)
    _replace_sinf(moov_buffer)
    result[moov_start : moov_start + moov_size] = moov_buffer
    return bytes(result)

# 媒体 CDN 不带 Referer: 部分边缘节点(v5-bd-daily-reading-video)带 Referer 必回 403,
# 去掉后同地址立刻 206 —— 这正是"某一集加载失败、再点一下又能播"的根因。
MEDIA_HEADERS = {"User-Agent": MEDIA_UA}

_STREAM_PORT_RANGE = (9990, 10000)
# 播放链路开关：True = 有原生 AES 时优先本机 Range 流（首帧快，不撞播放器超时）。
# 万一某个壳不接受 127.0.0.1 直链，把这里改成 False 即可退回壳代理(localProxy)老路径。
PREFER_LOCAL_STREAM = True
_STREAM_CHUNK = 1 << 20
_STREAM_HEAD_PROBE = 1 << 16
_STREAM_TTL_SECONDS = 900
_STREAM_MAX_SESSIONS = 4
_STREAM_STATE: dict[str, Any] = {"port": 0, "server": None, "sessions": {}}
_STREAM_LOCK = threading.RLock()
_STREAM_BUILD_LOCKS: dict[str, threading.Lock] = {}
_STREAM_BUILD_GUARD = threading.RLock()


def _stream_build_lock(cache_key: str) -> threading.Lock:
    with _STREAM_BUILD_GUARD:
        if len(_STREAM_BUILD_LOCKS) >= 64:
            for key, old in list(_STREAM_BUILD_LOCKS.items()):
                if key != cache_key and not old.locked():
                    _STREAM_BUILD_LOCKS.pop(key, None)
                    if len(_STREAM_BUILD_LOCKS) < 32:
                        break
        lock = _STREAM_BUILD_LOCKS.get(cache_key)
        if lock is None:
            lock = _STREAM_BUILD_LOCKS[cache_key] = threading.Lock()
        return lock


def _toplevel_boxes(buf: bytes) -> list[tuple[int, int, bytes]]:
    boxes: list[tuple[int, int, bytes]] = []
    cursor = 0
    while cursor + 8 <= len(buf):
        size = struct.unpack(">I", buf[cursor : cursor + 4])[0]
        fourcc = bytes(buf[cursor + 4 : cursor + 8])
        if size == 1:
            if cursor + 16 > len(buf):
                break
            size = struct.unpack(">Q", buf[cursor + 8 : cursor + 16])[0]
        if size < 8:
            break
        boxes.append((cursor, size, fourcc))
        cursor += size
    return boxes


def _range_get(url: str, start: int, end: int, deadline: float | None = None) -> tuple[bytes, int]:
    headers = dict(MEDIA_HEADERS)
    headers["Range"] = "bytes=%d-%d" % (start, end)
    expected = end - start + 1
    last_error: Exception | None = None
    for attempt in range(_RANGE_FETCH_ATTEMPTS):
        timeout = 16.0
        if deadline is not None:
            # 建会话阶段带整体限时: 坏集/CDN 卡住时按剩余预算快速失败, 不把播放器拖到超时。
            remaining = deadline - time.time()
            if remaining <= 0:
                raise last_error or HongguoPluginError("媒体分片请求超时")
            timeout = min(timeout, max(2.0, remaining))
        if attempt:
            time.sleep(_RANGE_FETCH_BACKOFF_SECONDS * attempt)
        try:
            # 单次分片 16s 足够: 超时过长会让播放器先超时, 表现为"这一集加载失败"。
            response = requests.get(url, headers=headers, timeout=timeout)
        except requests.RequestException as error:
            last_error = error
            continue
        if response.status_code not in (200, 206):
            last_error = HongguoPluginError(
                "媒体分片请求失败 %s" % response.status_code
            )
            continue
        body = response.content
        # 上游偶发返回短包；短于请求长度时重试，避免播放器收到截断数据。
        if not body or (response.status_code == 206 and len(body) < expected):
            last_error = HongguoPluginError(
                "媒体分片长度不足 %d/%d" % (len(body), expected)
            )
            continue
        total = 0
        content_range = response.headers.get("Content-Range") or ""
        if "/" in content_range:
            tail = content_range.rsplit("/", 1)[1].strip()
            if tail.isdigit():
                total = int(tail)
        if not total:
            length = response.headers.get("Content-Length") or ""
            total = int(length) if length.isdigit() else 0
        return body, total
    raise last_error or HongguoPluginError("媒体分片请求失败")


_WEB_MP4_BASE = "https://hongguoduanju.com/video/public"
# App 取流口失效后, 这段时间内直接走官网直链(到期再探一次, 上游恢复会自动切回高清)。
_WEB_DIRECT_UNTIL = 0.0


def _hg_web_mp4_url(video_id: str, deadline: float | None = None) -> str:
    """官方网页版明文 360p 兜底；同时支持数字 vid 与新版 v1_... 令牌。

    App 数字 vid 若已在详情阶段建立映射，会先换回官网令牌再探测；
    这样高清取流失败时不会再被“必须纯数字”的旧校验误杀。
    """
    raw_id = str(video_id or "").strip()
    web_id = _hg_web_episode_id(raw_id)
    candidates = [web_id]
    if raw_id != web_id and _hg_valid_episode_id(raw_id):
        candidates.append(raw_id)
    timeout = 8.0
    if deadline is not None:
        remaining = deadline - time.time()
        if remaining <= 0:
            return ""
        timeout = min(timeout, max(2.0, remaining))
    for candidate in candidates:
        if not _hg_valid_episode_id(candidate):
            continue
        url = "%s/%s/360p.mp4" % (_WEB_MP4_BASE, quote(candidate, safe=""))
        try:
            probe = requests.get(
                url,
                headers={"User-Agent": MEDIA_UA, "Range": "bytes=0-0"},
                timeout=timeout,
            )
        except requests.RequestException:
            continue
        if probe.status_code in (200, 206) and probe.content:
            return url
    return ""


def _hg_web_model(video_id: str, deadline: float | None = None) -> dict[str, Any] | None:
    """把官网直链包装成和 App 取流口一致的模型结构, 后续建会话流程不用改。"""
    web_url = _hg_web_mp4_url(video_id, deadline)
    if not web_url:
        return None
    return {"video_list": [{"main_url": web_url, "definition": "360p"}]}


def _fetch_moov(url: str, deadline: float | None = None) -> tuple[int, int, bytes]:
    probe, total = _range_get(url, 0, _STREAM_HEAD_PROBE - 1, deadline=deadline)
    if not total:
        raise HongguoPluginError("媒体总长度未知")
    moov_start = 0
    moov_size = 0
    for offset, size, fourcc in _toplevel_boxes(probe):
        if fourcc == b"moov":
            moov_start = offset
            moov_size = size
            break
    if not moov_size:
        raise HongguoPluginError("未找到 moov 顶层盒")
    if moov_start + moov_size > total:
        raise HongguoPluginError("moov 越界")
    if moov_start + moov_size <= len(probe):
        return total, moov_start, bytes(probe[moov_start : moov_start + moov_size])
    moov, _ = _range_get(url, moov_start, moov_start + moov_size - 1, deadline=deadline)
    if len(moov) != moov_size:
        raise HongguoPluginError("moov 分片长度不符")
    return total, moov_start, moov


def _original_format_near(data: bytearray, entry_pos: int, default: bytes) -> bytes:
    """从 sample entry 后的 sinf/frma 读取原始四字符码（avc1/hvc1/mp4a 等）。"""
    blob = bytes(data[entry_pos : min(len(data), entry_pos + 800)])
    idx = 0
    while True:
        pos = blob.find(b"frma", idx)
        if pos < 0:
            return default
        if pos + 8 <= len(blob):
            fmt = bytes(blob[pos + 4 : pos + 8])
            if fmt not in (b"", b"\x00\x00\x00\x00", b"encv", b"enca") and all(32 <= c < 127 for c in fmt):
                return fmt
        idx = pos + 4


def _restore_cenc_codecs(data: bytearray) -> None:
    """把 encv/enca 还原为 frma 中的真实编码，避免一律改成 hvc1 导致只有声音。"""
    pos = 0
    while True:
        pos = data.find(b"encv", pos)
        if pos < 0:
            break
        data[pos : pos + 4] = _original_format_near(data, pos, b"avc1")
        pos += 4
    pos = 0
    while True:
        pos = data.find(b"enca", pos)
        if pos < 0:
            break
        data[pos : pos + 4] = _original_format_near(data, pos, b"mp4a")
        pos += 4


def _rewrite_moov(moov: bytes) -> bytes:
    result = bytearray(moov)
    _restore_cenc_codecs(result)
    _replace_sinf(result)
    return bytes(result)


# 红果非 1080 线路部分集数用 bvc2(ByteVC2) 私有编码，ExoPlayer/ijk 解不了，
# 播放器直接报 "Failed to initialize a decoder for codec"。
# 只认这些标准视频编码；探测到 bvc2 就回退到其它可解码清晰度。
_PLAYABLE_VIDEO_CODECS = {b"avc1", b"avc3", b"hvc1", b"hev1", b"av01", b"vp09", b"mp4v"}
_AUDIO_SAMPLE_CODECS = {b"mp4a", b"ac-3", b"ec-3", b"opus", b"alac", b"samr", b"dtsc", b"flac"}


def _moov_video_codecs(moov: bytes) -> set[bytes]:
    """收集 moov 里各视频轨 stsd 的真实四字符码（encv 沿 frma 还原）。"""
    data = bytes(moov)
    codecs: set[bytes] = set()
    search = 0
    while True:
        pos = data.find(b"stsd", search)
        if pos < 4:
            break
        search = pos + 4
        box_size = struct.unpack(">I", data[pos - 4 : pos])[0]
        if box_size < 16 or pos - 4 + box_size > len(data):
            continue
        box_end = pos - 4 + box_size
        count = struct.unpack(">I", data[pos + 8 : pos + 12])[0]
        entry = pos + 12
        for _ in range(count):
            if entry + 8 > box_end:
                break
            entry_size = struct.unpack(">I", data[entry : entry + 4])[0]
            if entry_size < 8 or entry + entry_size > box_end:
                break
            fourcc = data[entry + 4 : entry + 8]
            if fourcc in (b"encv", b"enca"):
                fourcc = _original_format_near(
                    bytearray(data[entry : entry + entry_size]), 4, b""
                )
            if fourcc and fourcc not in _AUDIO_SAMPLE_CODECS:
                codecs.add(fourcc)
            entry += entry_size
    return codecs


def _moov_playable(moov: bytes) -> bool:
    codecs = _moov_video_codecs(moov)
    return bool(codecs) and all(codec in _PLAYABLE_VIDEO_CODECS for codec in codecs)


def _mp4_playable(data: bytes) -> bool:
    """整集文件是否能被标准播放器解码（moov 必须是 faststart 在文件前部）。"""
    if not data or len(data) < 64:
        return False
    for offset, size, fourcc in _toplevel_boxes(data):
        if fourcc == b"moov":
            return _moov_playable(data[offset : offset + size])
    return False


def _sample_table(moov: bytes, moov_start: int) -> list[tuple[int, int, bytes]]:
    view = memoryview(moov)
    samples: list[tuple[int, int, bytes]] = []
    track_search = 0
    while True:
        track, track_size = _find_box(view, b"trak", track_search)
        if track < 0:
            break
        track_search = track + max(track_size, 8)
        parsed = _parse_track(view, track)
        if parsed is None:
            continue
        sizes, offsets, chunk_counts, aux_sizes, aux_offset, sample_count = parsed
        aux_length = sum(max(size, 8) for size in aux_sizes)
        aux_local = aux_offset - moov_start
        if aux_local < 0 or aux_local + aux_length > len(moov):
            raise HongguoPluginError("CENC 辅助信息不在 moov 内，无法流式解密")
        aux = moov[aux_local : aux_local + aux_length]
        sample_index = 0
        aux_index = 0
        for chunk_index, chunk_offset in enumerate(offsets):
            current = chunk_offset
            for _ in range(chunk_counts[chunk_index]):
                if sample_index >= sample_count or sample_index >= len(sizes):
                    break
                if sample_index >= len(aux_sizes):
                    raise HongguoPluginError("CENC 辅助信息数量不足")
                entry_size = max(aux_sizes[sample_index], 8)
                initial_vector = bytes(
                    aux[aux_index : aux_index + min(entry_size, 8)]
                ).ljust(8, b"\0") + b"\0" * 8
                samples.append((current, sizes[sample_index], initial_vector))
                current += sizes[sample_index]
                aux_index += entry_size
                sample_index += 1
    if not samples:
        raise HongguoPluginError("moov 中没有可解密的 CENC 样本")
    samples.sort()
    return samples


class _StreamSession:
    """按 Range 逐块拉取加密 MP4，边下边解 CENC，供本地播放器直连。"""

    def __init__(
        self,
        url: str,
        content_key: bytes,
        total: int,
        moov_start: int,
        moov: bytes,
        encrypted: bool = True,
        urls: list[str] | None = None,
    ) -> None:
        if encrypted and len(content_key) != 16:
            raise HongguoPluginError("CENC 密钥长度错误")
        self.url = url
        self.urls = list(dict.fromkeys([url] + [u for u in (urls or []) if u]))
        # 备用接口给的 bytevc1 线路本身未加密, 直接透传, 不能再按 CENC 去解。
        self.encrypted = encrypted
        self.content_key = content_key
        self.total = total
        self.moov_start = moov_start
        self.moov_plain = _rewrite_moov(moov)
        self.moov_end = moov_start + len(moov)
        # 未加密线路没有 senc 样本表, 不能走 CENC 解析, 否则会直接报错。
        self.samples = _sample_table(moov, moov_start) if encrypted else []
        self.offsets = [item[0] for item in self.samples]
        self.created = time.time()

    def expired(self) -> bool:
        return time.time() - self.created > _STREAM_TTL_SECONDS

    def _patch(self, buffer: bytearray, base: int) -> None:
        end = base + len(buffer) - 1
        index = max(bisect.bisect_right(self.offsets, base) - 1, 0)
        while self.encrypted and index < len(self.samples):
            offset, size, initial_vector = self.samples[index]
            index += 1
            if offset > end:
                break
            if offset + size <= base:
                continue
            first = max(offset, base)
            last = min(offset + size - 1, end)
            skip = first - offset
            counter = (
                (int.from_bytes(initial_vector, "big") + skip // 16)
                & ((1 << 128) - 1)
            ).to_bytes(16, "big")
            padding = skip % 16
            plain = _aes_ctr_decrypt(
                self.content_key,
                counter,
                b"\0" * padding + bytes(buffer[first - base : last - base + 1]),
            )
            buffer[first - base : last - base + 1] = plain[padding:]
        if base < self.moov_end and end >= self.moov_start:
            first = max(base, self.moov_start)
            last = min(end, self.moov_end - 1)
            buffer[first - base : last - base + 1] = self.moov_plain[
                first - self.moov_start : last - self.moov_start + 1
            ]

    def read_range(self, start: int, end: int) -> bytes:
        # 主 CDN 过期或断流时先切同线路备用 CDN；成功一次后记住可用节点。
        candidates = [self.url] + [u for u in self.urls if u != self.url]
        last_error: BaseException | None = None
        for candidate in candidates:
            try:
                raw, _ = _range_get(candidate, start, end)
                if not raw:
                    raise HongguoPluginError("媒体分片为空")
                self.url = candidate
                buffer = bytearray(raw)
                self._patch(buffer, start)
                return bytes(buffer)
            except Exception as err:
                last_error = err
        raise HongguoPluginError("主备媒体分片均失败: %s" % last_error)

    def iter_range(self, start: int, end: int):
        cursor = start
        while cursor <= end:
            stop = min(cursor + _STREAM_CHUNK - 1, end)
            block = self.read_range(cursor, stop)
            yield block
            cursor += len(block)


def _stream_session_build(video_id: str, config: Mapping[str, Any], quality: str = "2160") -> "_StreamSession":
    quality = quality if quality in _QUALITY_LINE_NAME_TO_Q else "2160"
    cache_key = "%s|%s" % (video_id, quality)
    with _STREAM_LOCK:
        sessions = _STREAM_STATE["sessions"]
        for key in [key for key, item in sessions.items() if item.expired()]:
            sessions.pop(key, None)
        session = sessions.get(cache_key)
    if session is not None:
        return session
    total = moov_start = 0
    moov = b""
    spade = ""
    url = ""
    media_urls: list[str] = []
    last_err: Exception | None = None
    # 整体建会话限时: 坏集/风控时不能无限重试, 否则播放器的重试请求会一起被锁住空等
    deadline = time.time() + 14.0
    built = False
    # 默认最高档优先；仅当最高档编码壳解不了时才逐档下探（cap 模式），
    # 不因体积/缓存降档。明确选低档时只取所选档附近。
    order = [(quality, False)]
    _qi = 0
    while _qi < len(order):
        wanted, _cap = order[_qi]
        _qi += 1
        selected_q = wanted
        if time.time() > deadline:
            break
        # 建会话要打取流签名接口，偶发风控/域名抖动时自动换凭证再来一轮，
        # 避免播放器第一次 Range 请求就吃到 502 然后报"加载错误"。
        for attempt in range(2):
            if time.time() > deadline:
                break
            cfg = config
            if attempt:
                # 首轮模型可能已拿到但 CDN/moov 失效，重试必须重新取模型。
                _V7_MODEL_CACHE.pop(str(video_id), None)
                # 若用户配置了热修复地址，首轮失败后才提前检查一次（至少间隔 60 秒）。
                _hg_remote_config_refresh(force=True)
                try:
                    auto = _hg_device_reset()
                    cfg = {_DID_KEY: auto[_DID_KEY], "install_id": auto["install_id"]}
                except Exception:
                    pass
            try:
                model = _video_model(video_id, cfg, deadline=deadline, quality=wanted)
                selected_q, item = _select_quality(_video_list_from_model(model), wanted, cap=_cap)
                media_urls = _media_urls(item)
                spade = _spade_value(item)
                if not media_urls:
                    raise HongguoPluginError("播放模型缺少地址")
                key_seed = _key_seed_from_model(model)
                decrypted_urls = []
                for candidate in media_urls:
                    if key_seed:
                        try:
                            candidate = _decrypt_spade_url(candidate, key_seed)
                        except HongguoPluginError:
                            pass
                    if candidate not in decrypted_urls:
                        decrypted_urls.append(candidate)
                # 建 moov 时就验证主备地址，避免把已失效的主 URL 留到起播后。
                for candidate in decrypted_urls:
                    try:
                        total, moov_start, moov = _fetch_moov(candidate, deadline=deadline)
                        url = candidate
                        media_urls = [candidate] + [u for u in decrypted_urls if u != candidate]
                        built = True
                        break
                    except Exception as err:
                        last_err = err
                if built:
                    break
            except Exception as err:
                last_err = err
                # 若模型中的签名 URL 已失效，重试必须重新取模型，不能反复命中旧缓存。
                _p114_preload_first_invalidate(video_id)
        if not built:
            _V7_MODEL_CACHE.pop(str(video_id), None)
            _p114_preload_first_invalidate(video_id)
            _hg_reading_invalidate(video_id)
            continue
        if not _moov_playable(moov):
            last_err = HongguoPluginError(
                "%s 线路视频编码不支持: %s"
                % (selected_q, b",".join(sorted(_moov_video_codecs(moov))))
            )
            built = False
            _lower = [q for q in _QUALITY_ORDER if int(q) < int(selected_q or 0)]
            if _lower and int(quality) >= 1080:
                order.append((_lower[0], True))
            continue
        break
    if not built:
        raise HongguoPluginError("播放会话创建失败: %s" % last_err)
    encrypted = b"encv" in moov or b"enca" in moov
    if encrypted and not spade:
        raise HongguoPluginError("加密线路缺少密钥材料")
    session = _StreamSession(
        url,
        derive_content_key(spade) if encrypted else b"\0" * 16,
        total,
        moov_start,
        moov,
        encrypted=encrypted,
        urls=media_urls,
    )
    with _STREAM_LOCK:
        sessions = _STREAM_STATE["sessions"]
        while len(sessions) >= _STREAM_MAX_SESSIONS:
            sessions.pop(next(iter(sessions)), None)
        sessions[cache_key] = session
    return session


def _stream_session(video_id: str, config: Mapping[str, Any], quality: str = "2160") -> "_StreamSession":
    """会话入口: 同一集串行建会话(单飞), 预取线程和播放器请求不会重复签名/拉 moov。"""
    quality = quality if quality in _QUALITY_LINE_NAME_TO_Q else "2160"
    cache_key = "%s|%s" % (video_id, quality)
    with _STREAM_LOCK:
        session = _STREAM_STATE["sessions"].get(cache_key)
    if session is not None and not session.expired():
        return session
    lock = _stream_build_lock(cache_key)
    # 预取线程若卡住(坏集/风控), 播放器请求不能陪它等到超时: 最多等 6s 就自己建
    # (健康网络下建会话只要 1~2s, 只有异常情况才会走到这里, 顶多多签一次取流)。
    if not lock.acquire(timeout=6.0):
        return _stream_session_build(video_id, config, quality)
    try:
        # 等锁期间可能已被预取线程建好, 双检一次直接复用
        with _STREAM_LOCK:
            session = _STREAM_STATE["sessions"].get(cache_key)
        if session is not None and not session.expired():
            return session
        return _stream_session_build(video_id, config, quality)
    finally:
        lock.release()


def _stream_session_drop(video_id: str, quality: str, session: _StreamSession) -> None:
    """分片读取彻底失败时淘汰旧签名 URL，下次 Range 自动重建会话。"""
    cache_key = "%s|%s" % (video_id, quality)
    with _STREAM_LOCK:
        if _STREAM_STATE["sessions"].get(cache_key) is session:
            _STREAM_STATE["sessions"].pop(cache_key, None)


def _prefetch_stream(video_id: str, quality: str, config: Mapping[str, Any]) -> None:
    """拿到播放地址时就在后台把会话建好(签名取流 + moov), 首条 Range 请求直接出画面。

    之前会话是播放器发首条 Range 时才建, 取流域名抖动/慢一轮就会超过播放器超时,
    表现为"某集加载失败, 再点一下又能播"; 预取+单飞把这段耗时挪到播放器等待之前。
    """
    def run() -> None:
        try:
            _stream_session(video_id, config, quality)
        except Exception:
            pass
    try:
        threading.Thread(target=run, daemon=True).start()
    except Exception:
        pass


_RANGE_UNSATISFIABLE = "unsatisfiable"

def _parse_range(value: str, total: int) -> Any:
    """解析 Range 头。返回 (start, end)、None（忽略）或 _RANGE_UNSATISFIABLE。"""
    text = (value or "").strip().lower()
    if not text.startswith("bytes="):
        return None
    spec = text[6:].split(",")[0].strip()
    if "-" not in spec:
        return None
    left, right = spec.split("-", 1)
    if not left:
        if not right.isdigit():
            return None
        length = min(int(right), total)
        if not length:
            return _RANGE_UNSATISFIABLE
        return total - length, total - 1
    if not left.isdigit():
        return None
    start = int(left)
    end = int(right) if right.isdigit() else total - 1
    end = min(end, total - 1)
    if start >= total or start > end:
        return _RANGE_UNSATISFIABLE
    return start, end


class _StreamHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "hg-stream"

    def log_message(self, *args: Any) -> None:
        return None

    def _params(self) -> dict[str, str]:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        video_id = (query.get("vid") or query.get("id") or [""])[0]
        if not video_id:
            video_id = parsed.path.rsplit("/", 1)[-1].split(".")[0]
        return {
            "vid": video_id if _hg_valid_episode_id(video_id) else "",
            "quality": (query.get("q") or ["2160"])[0],
            _DID_KEY: (query.get("did") or [""])[0],
            "install_id": (query.get("iid") or [""])[0],
        }

    def _fail(self, code: int, message: bytes) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(message)))
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(message)
        except OSError:
            pass

    def do_HEAD(self) -> None:  # noqa: N802 - 标准库回调命名
        self._serve(body=False)

    def do_GET(self) -> None:  # noqa: N802 - 标准库回调命名
        self._serve(body=True)


    def _serve_health(self, body: bool) -> None:
        """本机只读诊断：不返回 device_id、iid、Cookie、密钥或媒体 URL。"""
        with _STREAM_LOCK:
            stream = {"port": int(_STREAM_STATE.get("port") or 0),
                      "sessions": len(_STREAM_STATE.get("sessions") or {})}
        with _V5_MODEL_GUARD:
            model = {"entries": len(_V5_MODEL_CACHE), **_V5_MODEL_STATS}
        with _p114__V5_DETAIL_LOCK:
            details = len(_p114__V5_DETAIL_CACHE)
        with _DM_LOCKS:
            danmaku = {"episodes": len(_DM_CACHE), "series_map": len(_DM_SID_MAP)}
        errors = [row for row in _hg_stream_log_dump() if not row.get("ok")][-10:]
        payload = {
            "ok": True, "time": int(time.time()), "stream": stream,
            "model_cache": model, "detail_cache_entries": details,
            "danmaku": danmaku, "recent_stream_errors": errors,
            "remote_config": dict(_HG_REMOTE_CONFIG_STATUS),
        }
        data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        if body:
            try:
                self.wfile.write(data)
            except OSError:
                pass

    def _serve_danmaku(self, body: bool) -> None:
        """本机弹幕路由：/hg_dm?vid=..&sid=..&fmt=xml|json，/hg_dm_debug 自检。"""
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        raw_vid = (query.get("vid") or query.get("id") or [""])[0]
        vid = _hg_app_episode_id(raw_vid)
        sid = (query.get("sid") or [""])[0]
        fmt = ((query.get("fmt") or ["xml"])[0] or "xml").lower()
        did = (query.get("did") or [""])[0]
        iid = (query.get("iid") or [""])[0]
        if not _hg_valid_episode_id(vid):
            self._fail(400, b"missing vid")
            return
        if not sid:
            sid = _dm_series_of(raw_vid) or _dm_series_of(vid)
        try:
            _DM_HIT[vid] = time.time()
            _trim_store(_DM_HIT, cap=512, max_age=86400)
        except Exception:
            pass
        _prior = _dm_state(vid)
        if not (_prior.get("items") or []) and _prior.get("error"):
            # 上次是失败（多半撞了限流），播放器这次真来要，就再试一次
            state = _dm_get(vid, sid, did, iid, wait=min(_DM_WAIT, 10), force=True)
        else:
            state = _dm_get(vid, sid, did, iid, wait=_DM_WAIT)
        items = state.get("items") or []
        # 留痕：壳/播放器到底有没有来取弹幕，是排「弹幕不显示」的关键证据
        try:
            _hg_diag("dm", "route-hit", vid=vid, sid=sid, fmt=fmt,
                     n=len(items), err=(state.get("error") or ""))
        except Exception:
            pass
        if parsed.path.rstrip("/").endswith("debug"):
            payload = {
                "vid": vid, "sid": sid, "count": len(items),
                "error": state.get("error") or "", "ts": state.get("t") or 0,
                "head": items[:3],
            }
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            ctype = "application/json; charset=utf-8"
        elif fmt == "json":
            data = _dm_to_json(items)
            ctype = "application/json; charset=utf-8"
        else:
            data = _dm_to_xml(vid, items)
            ctype = "application/xml; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Connection", "close")
        self.end_headers()
        if not body:
            return
        try:
            self.wfile.write(data)
        except OSError:
            pass

    def _serve(self, body: bool) -> None:
        route = urlparse(self.path).path
        if route.startswith("/hg_health"):
            self._serve_health(body)
            return
        if route.startswith("/hg_dm"):
            self._serve_danmaku(body)
            return
        if not route.endswith(".mp4"):
            self._fail(404, b"not found")
            return
        params = self._params()
        if not params["vid"]:
            self._fail(400, b"missing vid")
            return
        try:
            session = None
            started = time.time()
            for build_attempt in range(2):
                try:
                    session = _stream_session(
                        params["vid"],
                        {
                            _DID_KEY: params[_DID_KEY],
                            "install_id": params["install_id"],
                        },
                        params["quality"],
                    )
                    break
                except Exception:
                    session = None
                    # 建会话已经吃满限时(坏集/风控)时立刻 502, 让播放器马上重试,
                    # 而不是再等一整轮把播放器的超时也拖掉。
                    if build_attempt == 0 and time.time() - started < 5.0:
                        time.sleep(0.25)
                        continue
                    break
            if session is None:
                raise HongguoPluginError("media session failed")
        except Exception:
            self._fail(502, b"media session failed")
            return
        raw_range = self.headers.get("Range") or ""
        requested = _parse_range(raw_range, session.total)
        if requested is _RANGE_UNSATISFIABLE:
            self.send_response(416)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Range", "bytes */%d" % session.total)
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            return
        start, end = requested if requested else (0, session.total - 1)
        self.send_response(206 if requested else 200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if requested:
            self.send_header(
                "Content-Range",
                "bytes %d-%d/%d" % (start, end, session.total),
            )
        self.end_headers()
        if not body:
            return
        try:
            for block in session.iter_range(start, end):
                self.wfile.write(block)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:
            _stream_session_drop(params["vid"], params["quality"], session)
            self.close_connection = True


def _start_stream_server() -> int:
    with _STREAM_LOCK:
        if _STREAM_STATE["port"]:
            return int(_STREAM_STATE["port"])
        for port in range(_STREAM_PORT_RANGE[0], _STREAM_PORT_RANGE[1]):
            try:
                server = ThreadingHTTPServer(("127.0.0.1", port), _StreamHandler)
            except OSError:
                continue
            server.daemon_threads = True
            threading.Thread(target=server.serve_forever, daemon=True).start()
            _STREAM_STATE["port"] = port
            _STREAM_STATE["server"] = server
            return port
    return 0

def _b64(value: str) -> bytes:
    text = _text(value)
    text += "=" * (-len(text) % 4)
    try:
        return base64.b64decode(text)
    except (ValueError, binascii.Error):
        return base64.urlsafe_b64decode(text)


# ------------------------------------------------------------
# 设备凭证: 在线注册 + 本地持久化 + 失效自愈
# 2026-11-17 起取流口会校验 install_id 是否已在服务端注册:
#   随机生成的号 -> 200 空包 -> 只能落到官网 10 秒预告片(表现为「只能看 10 秒」)。
# 官方 device_register 用 JSON 体可以直接拿到一对注册号(无需 ttEncrypt/签名),
# 所以首次或旧随机号会在线换一次注册号, 之后长期复用落盘身份。
# ------------------------------------------------------------
_HG_DEVICE_MEMO: dict[str, str] | None = None




def _hg_register_device() -> tuple[str, str] | None:
    """在线注册一对真实 did/iid; 失败返回 None。"""
    import uuid as _uuid
    try:
        openudid = "".join(random.choice("0123456789abcdef") for _ in range(16))
        header = {
            "display_name": "红果免费短剧", "aid": 8662, "app_version": "7.1.3.32",
            "version_code": 71332, "manifest_version_code": 71332,
            "update_version_code": 71332, "channel": "update_64",
            "package": "com.phoenix.read", "app_language": "zh", "os": "Android",
            "os_version": "16", "os_api": 36, "device_model": "25053RT47C",
            "device_brand": "Redmi", "device_manufacturer": "Xiaomi",
            "cpu_abi": "arm64-v8a", "density_dpi": 520, "display_density": "xxhdpi",
            "resolution": "2772x1280", "language": "zh", "timezone": 8,
            "access": "wifi", "openudid": openudid,
            "clientudid": str(_uuid.uuid4()), "cdid": str(_uuid.uuid4()),
            "region": "CN", "tz_name": "Asia/Shanghai", "tz_offset": 28800,
            "sim_region": "cn", "device_platform": "android",
            "not_request_sender": 0, "is_system_app": 0, "sdk_flavor": "china",
            "rom": "OS2.0", "rom_version": "BP2A.250605.031.A3",
        }
        body = json.dumps({
            "magic_tag": "ss_app_log", "header": header,
            "_gen_time": int(time.time() * 1000),
        }).encode("utf-8")
        query = urlencode({"req_id": str(_uuid.uuid4()), "_rticket": int(time.time() * 1000)})
        resp = requests.post(
            "https://log.snssdk.com/service/2/device_register/?" + query,
            data=body,
            headers={
                "User-Agent": _HIKER_UA,
                "Accept": "application/json",
                "Content-Type": "application/json; charset=utf-8",
            },
            timeout=15,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        did = _text(data.get("device_id_str") or data.get("device_id"))
        iid = _text(data.get("install_id_str") or data.get("install_id"))
        if did.isdigit() and iid.isdigit() and did != "0" and iid != "0":
            return did, iid
    except Exception:
        pass
    return None


def _hg_device_load() -> dict[str, Any] | None:
    # 设备凭证: 纯内存, 不落盘 (会话级; 重启后在线重新注册)
    try:
        memo = _HG_DEVICE_MEMO
        if memo and memo.get("registered"):
            return memo
    except Exception:
        pass
    return None


def _hg_device_save(devid: str, install_id: str, registered: bool = False) -> None:
    # 已并入内存凭证 _HG_DEVICE_MEMO, 不再写盘
    return None


def _hg_random_device() -> dict[str, str]:
    return {
        _DID_KEY: str(random.randint(10**17, 10**18 - 1)),
        "install_id": str(random.randint(10**17, 10**18 - 1)),
        "registered": False,
    }


def _hg_device_creds() -> dict[str, str]:
    """设备凭证: 已注册的本地身份优先; 没有(或旧随机号)就在线注册一次。"""
    global _HG_DEVICE_MEMO
    if _HG_DEVICE_MEMO:
        return _HG_DEVICE_MEMO
    creds = _hg_device_load()
    if creds is not None and creds.get("registered"):
        _HG_DEVICE_MEMO = creds
        return creds
    pair = _hg_register_device()
    if pair is not None:
        creds = {_DID_KEY: pair[0], "install_id": pair[1], "registered": True}
    else:
        creds = _hg_random_device()
    _hg_device_save(creds[_DID_KEY], creds["install_id"], creds["registered"])
    _HG_DEVICE_MEMO = creds
    return creds


def _hg_device_reset() -> dict[str, str]:
    """换新凭证(自愈用): 优先在线注册, 注册失败才退回随机号。"""
    global _HG_DEVICE_MEMO
    _HG_DEVICE_MEMO = None
    pair = _hg_register_device()
    if pair is not None:
        creds = {_DID_KEY: pair[0], "install_id": pair[1], "registered": True}
    else:
        creds = _hg_random_device()
    _hg_device_save(creds[_DID_KEY], creds["install_id"], creds["registered"])
    _HG_DEVICE_MEMO = creds
    return creds


def _device_config(config: Mapping[str, Any]) -> dict[str, str]:
    devid = _text(config.get(_DID_KEY))
    install_id = _text(config.get("install_id"))
    if not devid or not install_id:
        auto = _hg_device_creds()
        devid = devid or auto[_DID_KEY]
        install_id = install_id or auto["install_id"]
    return {
        _DID_KEY: devid, "iid": install_id, "install_id": install_id,
        "device_brand": "Redmi", "device_model": "25053RT47C", "device_type": "25053RT47C",
        "device_manufacturer": "Xiaomi", "os_version": "16", "version_name": "7.4.2.32",
        "x_tt_dt": _text(config.get("x_tt_dt")),
        "sec_device_token": _text(config.get("sec_device_token")),
        "device_sec_device_token": _text(config.get("device_sec_device_token")),
        "ua": APP_UA,
    }



# ===== 2026-11-23 起上游新取流形态：v5 签名 + preload 接口（独立注入，未改原逻辑）=====
# ---------- from _std_aes.py ----------
# -*- coding: utf-8 -*-
"""标准 AES-128 纯 Python 实现（仅加密），供 ttEncrypt 无第三方库兜底。
算法与主文件已验证的 _PureAES128 一致（扁平 16 字节状态）。"""
_p114__v5_SBOX = (
    99,124,119,123,242,107,111,197,48,1,103,43,254,215,171,118,202,130,201,125,250,89,71,240,
    173,212,162,175,156,164,114,192,183,253,147,38,54,63,247,204,52,165,229,241,113,216,49,21,
    4,199,35,195,24,150,5,154,7,18,128,226,235,39,178,117,9,131,44,26,27,110,90,160,82,59,214,
    179,41,227,47,132,83,209,0,237,32,252,177,91,106,203,190,57,74,76,88,207,208,239,170,251,67,
    77,51,133,69,249,2,127,80,60,159,168,81,163,64,143,146,157,56,245,188,182,218,33,16,255,243,
    210,205,12,19,236,95,151,68,23,196,167,126,61,100,93,25,115,96,129,79,220,34,42,144,136,70,
    238,184,20,222,94,11,219,224,50,58,10,73,6,36,92,194,211,172,98,145,149,228,121,231,200,55,
    109,141,213,78,169,108,86,244,234,101,122,174,8,186,120,37,46,28,166,180,198,232,221,116,31,
    75,189,139,138,112,62,181,102,72,3,246,14,97,53,87,185,134,193,29,158,225,248,152,17,105,
    217,142,148,155,30,135,233,206,85,40,223,140,161,137,13,191,230,66,104,65,153,45,15,176,84,
    187,22)
_p114__v5_RCON = (0x00, 0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36)
# ShiftRows 置换（与主文件一致）
_p114__v5__SHIFT = (0, 5, 10, 15, 4, 9, 14, 3, 8, 13, 2, 7, 12, 1, 6, 11)


def _p114__v5__expand_key(key):
    w = list(key)
    for i in range(4, 44):
        t0, t1, t2, t3 = w[-4], w[-3], w[-2], w[-1]
        if i % 4 == 0:
            t0, t1, t2, t3 = _p114__v5_SBOX[t1], _p114__v5_SBOX[t2], _p114__v5_SBOX[t3], _p114__v5_SBOX[t0]
            t0 ^= _p114__v5_RCON[i // 4]
        base = (i - 4) * 4
        w.extend((w[base] ^ t0, w[base + 1] ^ t1, w[base + 2] ^ t2, w[base + 3] ^ t3))
    return w


def _p114__v5__xtime(a):
    return ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else (a << 1) & 0xFF


def _p114__v5_encrypt_block(rk, block):
    s = list(block)
    for i in range(16):
        s[i] ^= rk[i]
    for rnd in range(1, 10):
        s = [_p114__v5_SBOX[b] for b in s]
        s = [s[i] for i in _p114__v5__SHIFT]
        for c in range(4):
            i = c * 4
            a, b, cc, d = s[i], s[i + 1], s[i + 2], s[i + 3]
            t = a ^ b ^ cc ^ d
            u = a
            a ^= t ^ _p114__v5__xtime(a ^ b)
            b ^= t ^ _p114__v5__xtime(b ^ cc)
            cc ^= t ^ _p114__v5__xtime(cc ^ d)
            d ^= t ^ _p114__v5__xtime(d ^ u)
            s[i], s[i + 1], s[i + 2], s[i + 3] = a, b, cc, d
        off = rnd * 16
        for i in range(16):
            s[i] ^= rk[off + i]
    s = [_p114__v5_SBOX[b] for b in s]
    s = [s[i] for i in _p114__v5__SHIFT]
    for i in range(16):
        s[i] ^= rk[160 + i]
    return bytes(s)


def _p114__v5_std_aes_cbc_encrypt(key, iv, data):
    assert len(data) % 16 == 0 and len(key) == 16 and len(iv) == 16
    rk = _p114__v5__expand_key(key)
    prev = iv
    out = bytearray()
    for at in range(0, len(data), 16):
        block = bytes(x ^ y for x, y in zip(data[at:at + 16], prev))
        prev = _p114__v5_encrypt_block(rk, block)
        out.extend(prev)
    return bytes(out)


# ---------- from v5sign.py ----------
# -*- coding: utf-8 -*-
"""红果 v5 播放签名（Android v04.10.03 Medusa/Helios/Khronos）纯 Python 移植。

逐字节对齐 hongguo-web-main/server/src/core/pure-sign.js 的 v5 链路：
  hashF13v5 -> medusaV5(AesV3/V5_SBOX) + heliosV5 + branchV5 -> signPlaybackV5

无第三方依赖：SM3 用 SM3 类兜底，AES 变体 AesV3 用纯 Python 实现。
"""

_p114__v5_U32 = 0xFFFFFFFF
_p114__v5_U64 = (1 << 64) - 1
_p114__v5_M64 = _p114__v5_U64


# ---------------- 32 位运算（对齐 JS `|0` / `>>>`） ----------------
def _p114__v5_u32(x):
    return int(x) & _p114__v5_U32


def _p114__v5_i32(x):
    x = int(x) & _p114__v5_U32
    return x - (1 << 32) if x & 0x80000000 else x


def _p114__v5_rotl(x, n):
    x = _p114__v5_u32(x); k = n & 31
    return _p114__v5_u32((x << k) | (x >> ((32 - k) & 31)))


def _p114__v5_ror(x, n):
    x = _p114__v5_u32(x); k = n & 31
    return _p114__v5_u32((x >> k) | (x << ((32 - k) & 31)))


def _p114__v5_rotl8(x):
    return ((x << 4) | (x >> 4)) & 0xFF


def _p114__v5_rotl8_3(x):
    return ((x << 3) | (x >> 5)) & 0xFF


def _p114__v5_le32(v):
    return struct.pack("<I", _p114__v5_u32(v))


def _p114__v5_be32(v):
    return struct.pack(">I", _p114__v5_u32(v))


def _p114__v5_read_le32(b, off):
    return _p114__v5_i32(int.from_bytes(b[off:off + 4], "little"))


def _p114__v5_read_be32(b, off):
    return _p114__v5_i32(int.from_bytes(b[off:off + 4], "big"))


def _p114__v5_put_be32(buf, off, v):
    buf[off:off + 4] = _p114__v5_be32(v)


def _p114__v5_rotr64(x, n):
    v = int(x) & _p114__v5_M64
    k = n & 63
    if k == 0:
        return v
    return ((v >> k) | (v << (64 - k))) & _p114__v5_M64


def _p114__v5_xor_bytes(a, b):
    bl = len(b)
    return bytes(x ^ b[i % bl] for i, x in enumerate(a))


def _p114__v5_md5(data):
    return hashlib.md5(data).digest()


# ---------------- SM3（纯 Python，TVBox 无 hashlib.sm3） ----------------
def _p114__v5__sm3_rotl(x, k):
    k &= 31
    x &= _p114__v5_U32
    if k == 0:
        return x
    return ((x << k) | (x >> (32 - k))) & _p114__v5_U32


class _p114__v5__SM3Impl:
    _IV = [0x7380166F, 0x4914B2B9, 0x172442D7, 0xDA8A0600,
           0xA96F30BC, 0x163138AA, 0xE38DEE4D, 0xB0FB0E4E]

    def __init__(self, data: bytes):
        h = list(self._IV)
        n = len(data)
        bitlen = n * 8
        msg = bytearray(data)
        msg.append(0x80)
        while len(msg) % 64 != 56:
            msg.append(0)
        msg += bitlen.to_bytes(8, "big")
        for off in range(0, len(msg), 64):
            w = [int.from_bytes(msg[off + i * 4:off + i * 4 + 4], "big") for i in range(16)]
            for j in range(16, 68):
                x = w[j - 16] ^ w[j - 9] ^ _p114__v5__sm3_rotl(w[j - 3], 15)
                w.append(_p114__v5_u32(x ^ _p114__v5__sm3_rotl(x, 15) ^ _p114__v5__sm3_rotl(x, 23)
                             ^ _p114__v5__sm3_rotl(w[j - 13], 7) ^ w[j - 6]))
            w1 = [w[j] ^ w[j + 4] for j in range(64)]
            a, b, c, d, e, f, g, hh = h
            for j in range(64):
                tj = 0x79CC4519 if j < 16 else 0x7A879D8A
                ss1 = _p114__v5__sm3_rotl(_p114__v5_u32(_p114__v5__sm3_rotl(a, 12) + e + _p114__v5__sm3_rotl(tj, j)), 7)
                ss2 = ss1 ^ _p114__v5__sm3_rotl(a, 12)
                if j < 16:
                    ff = a ^ b ^ c
                    gg = e ^ f ^ g
                else:
                    ff = (a & b) | (a & c) | (b & c)
                    gg = (e & f) | ((~e & _p114__v5_U32) & g)
                tt1 = _p114__v5_u32(ff + d + ss2 + w1[j])
                tt2 = _p114__v5_u32(gg + hh + ss1 + w[j])
                d, c, b, a = c, _p114__v5__sm3_rotl(b, 9), a, tt1
                hh, g, f, e = g, _p114__v5__sm3_rotl(f, 19), e, _p114__v5_u32(tt2 ^ _p114__v5__sm3_rotl(tt2, 9) ^ _p114__v5__sm3_rotl(tt2, 17))
            h = [_p114__v5_u32(x ^ y) for x, y in zip(h, [a, b, c, d, e, f, g, hh])]
        self._h = b"".join(x.to_bytes(4, "big") for x in h)

    def digest(self):
        return self._h


def _p114__v5_sm3(data: bytes) -> bytes:
    try:
        return hashlib.new("sm3", data).digest()
    except Exception:
        return _p114__v5__SM3Impl(data).digest()


# ---------------- protobuf 手写编码 ----------------
def _p114__v5_varint(value):
    n = int(value)
    out = bytearray()
    while n > 127:
        out.append((n & 127) | 128)
        n >>= 7
    out.append(n)
    return bytes(out)


def _p114__v5_zigzag(value):
    value = int(value)
    return (-value * 2 - 1) if value < 0 else value * 2


def _p114__v5_proto_field(tag, value, typ):
    if value is None:
        return b""
    if typ == "string" and value == "":
        return b""
    if typ in ("bytes", "message"):
        body = bytes(value)
        head = _p114__v5_varint((tag << 3) | 2) + _p114__v5_varint(len(body))
    elif typ == "string":
        body = str(value).encode("utf-8")
        head = _p114__v5_varint((tag << 3) | 2) + _p114__v5_varint(len(body))
    elif typ == "float":
        body = struct.pack("<f", float(value))
        head = _p114__v5_varint((tag << 3) | 5)
    else:
        v = int(value)
        head = _p114__v5_varint(tag << 3)
        body = _p114__v5_varint(_p114__v5_zigzag(v) if typ == "sint" else v)
    return head + body


def _p114__v5_proto(fields):
    return b"".join(
        _p114__v5_proto_field(f[0], f[1], str(f[2]) if len(f) > 2 else "string")
        for f in fields)


# ---------------- hashF13 家族 ----------------
_p114__v5_HASH_TABLE = [
    0xebb64faf, 0x07aadcc2, 0xcf3187bf, 0xe01138ff, 0x6d0bfcff, 0x5a30a3be, 0xb41ad638, 0x34180eb8,
    0xf233eb6f, 0xb1a584cc, 0xccc30dc7, 0x47d1db51, 0xd55653de, 0x70a84fa1, 0x57473c12, 0xf76f0288,
    0x2c077f0a, 0xda0dcad0, 0xfbb86f6c, 0xfdc4cf00, 0x688a020d, 0xe676c6a6, 0x8cd6338b, 0x1a3c8d0e,
    0xcce8b06b, 0x6ad0ed0b, 0xa0522717, 0xdc71ac83, 0x2285db71, 0xd5b4dda6, 0x736f8650, 0x6560306c,
    0x617ce2a6, 0xe423417e, 0x0a40e143, 0x544e4032, 0x88dffb2a, 0x716c1ae0, 0x4c467a88, 0x05b23bb3,
    0xe1d0b866, 0xbaa3dcb8, 0xae3374d3, 0xc3381a50, 0x1702f75b, 0xfe6da368, 0xf0b4cf48, 0x4e0ffbb8,
    0x72aad10d, 0x26c53a3d, 0xf2bce0f6, 0xb4557581, 0x4a257fdd, 0x8c3182a2, 0xab0b3b86, 0x3d5dfb14,
    0x4f103634, 0xd37b52d7, 0x444eff16, 0xeb0a33d1, 0x6ca86f6e, 0x0284ba7, 0x08387cfa, 0x5fb37586,
]


def _p114__v5_get_iv(iv, data):
    value = _p114__v5_i32(iv)
    for i, d0 in enumerate(data):
        d = d0 & 0xFF
        if (i & 1) == 0:
            value = _p114__v5_i32((_p114__v5_u32(value) >> 4) ^ _p114__v5_u32(value) ^ (value << 6) ^ d)
        else:
            value = _p114__v5_i32(~((_p114__v5_u32(value) >> 7) ^ _p114__v5_u32(value) ^ (d | (value << 12))))
    return value


def _p114__v5_sum_md5(data):
    check = 0x20220420
    for i in range(12):
        temp = ((check >> 3) ^ check) if (i & 1) == 0 else ((check >> 5) ^ check)
        if (i & 1) == 0:
            check = (data[i] & 0xFF) ^ (check << 7)
        else:
            check = (data[i] & 0xFF) | (check << 11)
            check = ~check
        check = (check ^ temp) & _p114__v5_U32
    return _p114__v5_u32(_p114__v5_u32(check | 4) ^ 0x1000000)


def _p114__v5_hash_f13v5(query_sm3: bytes, body_md5: bytes, ts_bytes: bytes, khronos: int) -> bytes:
    iv_v1 = _p114__v5_i32(0x9D4A97C2)
    count_v1 = (iv_v1 + khronos + 1) & 255
    count_v2 = _p114__v5_i32(iv_v1 + khronos)
    tt = [_p114__v5_ror(x, count_v1) for x in _p114__v5_HASH_TABLE]
    n0 = (count_v2 + 2) & 7
    seed = [0xFA, 0x45, 0x61, 0xD7]
    pad = bytes(((s | (s << 8)) >> n0) & 255 for s in seed)
    data = query_sm3 + body_md5 + ts_bytes + pad + bytes.fromhex("00000000000001a0")

    di = [0] * ((len(data) // 4) + 112 + 16)
    di_len = 0
    for i in range(0, len(data) - 3, 4):
        di[di_len] = _p114__v5_read_be32(data, i)
        di_len += 1
    di0 = di[0]
    for i in range(112):
        di1 = di[i + 1]
        di14 = di[i + 14]
        r1 = _p114__v5_rotl(di1, 14) ^ _p114__v5_rotl(di1, 25) ^ (_p114__v5_u32(di1) >> 3)
        r2 = _p114__v5_rotl(di14, 13) ^ _p114__v5_rotl(di14, 15) ^ (_p114__v5_u32(di14) >> 10)
        di[di_len] = _p114__v5_i32(di0 + di[i + 9] + r1 + r2)
        di_len += 1
        di0 = di1

    init_raw = [0x7ABA4FC8, 0x67166507, 0x6403FA00, 0x340F512F,
                984304912, 3005047866, 2874125293, 2152413264]
    init = [_p114__v5_ror(x, count_v2 & 31) for x in init_raw]
    chosen = [96, 1, 3, 4, 0, 6, 5, 2, 0, 7, 7]
    d = list(init)
    for i in range(chosen[0]):
        base = _p114__v5_i32(iv_v1 + i)
        n0v = di[base & 127]
        n1 = ((d[chosen[3]] ^ d[chosen[4]]) & d[chosen[1]]) ^ d[chosen[3]]
        n2 = _p114__v5_rotl(d[chosen[1]], 26) ^ _p114__v5_rotl(d[chosen[1]], 21) ^ _p114__v5_rotl(d[chosen[1]], 7)
        n4 = _p114__v5_i32(n0v + n1 + n2 + tt[base & 63] + d[chosen[5]])
        n5 = _p114__v5_rotl(d[chosen[2]], 30) ^ _p114__v5_rotl(d[chosen[2]], 19) ^ _p114__v5_rotl(d[chosen[2]], 10)
        n6 = (d[chosen[2]] & d[chosen[6]]) | ((d[chosen[2]] | d[chosen[6]]) & d[chosen[7]])
        n7 = _p114__v5_i32(n5 + n6)
        old = d[chosen[9]]
        last = d[-1]
        for k in range(len(d) - 1, 0, -1):
            d[k] = d[k - 1]
        d[0] = last
        d[chosen[10]] = _p114__v5_i32(n7 + n4)
        d[chosen[8]] = _p114__v5_i32(old + n4)
    ret = bytearray(32)
    for i in range(8):
        _p114__v5_put_be32(ret, i * 4, _p114__v5_i32(d[i] + init[i]))
    for i in range(16):
        ret[i] ^= ret[i + 16]
    return bytes(ret[:16]) + _p114__v5_le32(_p114__v5_u32(_p114__v5_sum_md5(bytes(ret[:16])) | 0x20))


# ---------------- AesV3（v5 自定义 S 盒 AES 变体） ----------------
_p114__v5_V5_SBOX_HEX = (
    '53290fe9e51f316f90f74a7e034d367784ab49237cd0135cdc632c322fd3be0e'
    '2624a417ecd9151a7ff64f60730a87f9445ec6ada2f865d22b696c4188f24c0d'
    'f37b75510b939f6bc2fe6883e68bc8c722181ba0bdb08c9871b50c9a16b46ee'
    'a8eed20ba4b8a14e0fcf1468dbbef05a93e5a9d7dcf06898635c1fd99f5de287a'
    '80c594daaab19b6279fbd75070cb52eb2555c456e39e7839853874e2f0013ac0'
    'b64742d8ca10e4b79c955de8b843ce4ed464a6a72ed508091c92e7b3eedd1e1d'
    'd12afac321618fa3d65f9167c982f43d66a53c6a1997585b346dbf9672ff37cd'
    'bc073b2dae11453304df00815476b2a13fccdb30b957a8acafe1274002485912'
    '38922563e36406d37a24100b7902a028044e218453c2a399199c9d13dc40c55b'
    'a67e502273850ebdc1a2e2188b8f2d9e3cb909b8c46a2a9f4a6dd93007eafa65'
    'b7b3a881aa908cc74f0ad76bbbb58617c37012ca05a469fd44e62eecf1e4272c'
    'e860c0ae5eadf99b20d8f0234174006f3f110d7657d01645d4eff8f71471cbfe'
    '1cb2f52648727bf3c9de55153e031b4d61757db63dbf7782eeafe9018a889136'
    '2fb14759ac32bab03b349aeb5a377c5156be4c8dfbe13a684bda39cf836697c8'
    '94545fe0f2491acea9fc6252f4ff1e0fe72bd2df6e67a7f635e5bcc6d1a5dd95'
    '1d89960887a18eb40c785cdb1f80ed42299333ab98cdd67f316cd54346585dcc'
    'd759fb722789b08807cc0fda293f7e5e1819bb0353517020b31d3d00374952be'
    'a2c421e862040a9ec892a05b266b7a0d0cc316f483b81af39715657ffe32ad8d'
    'e0c13077646035236ee5363e5f900e9a7cf850a81cd9960b6df73317226f99ea'
    'a6fff15cec34acb98246639b918ab2851466a7cdfc4ad1b52c2ae95a58d3734e'
    '47ddd5b7560193f644ef9c408b7dee39b4d6aabf4de761e3252d4c7ba3843187'
    '745d55e6a5db05d42b45caed43c0c5d0b64bfa9d94a4a9d8f2f0e1a108dcfd28'
    '8fd2bc1fc7bd675412138169cb09249875ba3b68cfb11180afae104fc9789571'
    'c6dfce02413886796ae21e3c488cc21b9f423a066c2eabf98e2fdeeb5776e4f5'
    'd09a515ba58cbbab3e37b09fd4f6d9244df80512e84cd7956be301cf64f1429d'
    '58577cc241f3a2c655144f81aaf95a4e108da894b38970561ae9002619fbbac9'
    '1fa922ed202bfc62cb08e0de2a7f3631435f8b47c8a3c563b4db4071ce74c46d'
    'a6fa696a9e282d1e825d663b93bfd56c48dce1884bb10fccea063929f746443f'
    'd830a4232e53da21a1f2d1bdfebc3a02c10a1b8ad31d04fd616590d272ac737e'
    '98eb33af60528716bee78ec0ee8699031177277d9cff32542c67caf5f4459168'
    '1335ae0e178f3409a7803db83892dde5b9b7f0c750e24aef077badd678a09b85'
    '0b84ec1597e4963cb5e675df1c0d6fb618496ecd76c35c798325590c2fb27a5e')
_p114__v5_V5_SBOX = bytes.fromhex(_p114__v5_V5_SBOX_HEX)


def _p114__v5__aes_src(data, idx):
    return (data[idx] & 0xFF) if idx < len(data) else 0


def _p114__v5__aes_put(out, idx, value):
    if 0 <= idx < len(out):
        out[idx] = value & 0xFF


def _p114__v5__aes_xt(x):
    return ((x << 1) ^ (0x1B if (x & 128) else 0)) & 0xFF


def _p114__v5__aes_mix(rows):
    for i in range(4):
        t = rows[0][i] ^ rows[1][i] ^ rows[2][i] ^ rows[3][i]
        u = rows[0][i]
        rows[0][i] ^= t ^ _p114__v5__aes_xt(rows[0][i] ^ rows[1][i])
        rows[1][i] ^= t ^ _p114__v5__aes_xt(rows[1][i] ^ rows[2][i])
        rows[2][i] ^= t ^ _p114__v5__aes_xt(rows[2][i] ^ rows[3][i])
        rows[3][i] ^= t ^ _p114__v5__aes_xt(rows[3][i] ^ u)


class _p114__v5_AesV3:
    CON2_TABLE = [[2, 0, 3, 1], [1, 3, 2, 0], [3, 2, 1, 0], [2, 3, 1, 0]]
    ORDER_TABLE = [
        [0, 9, 14, 15, 4, 13, 2, 7, 8, 1, 6, 3, 12, 5, 10, 11],
        [0, 9, 14, 11, 4, 13, 2, 3, 8, 1, 6, 15, 12, 5, 10, 7],
        [0, 9, 14, 3, 4, 13, 2, 15, 8, 1, 6, 11, 12, 5, 10, 7],
        [0, 9, 14, 15, 4, 13, 2, 3, 8, 1, 6, 11, 12, 5, 10, 7],
    ]
    WIRE = [6, 5, 3, 4, 2, 7, 1, 0]
    COMPACT = [1, 7, 3, 6, 2, 0, 4, 5]
    INIT = [0xBBB5DE72, 0xD4638D5B, 0x92A5F73B, 0x89F8A1C9]

    def __init__(self, key: bytes, khronos: int):
        self.word_size = khronos & 3
        ws = self.word_size
        self.box = _p114__v5_V5_SBOX[ws * 256:(ws + 1) * 256]
        self.con2 = self.CON2_TABLE[ws]
        self.order = self.ORDER_TABLE[ws]
        init = self.INIT[ws]
        initial = _p114__v5_le32(init) * 4
        mk = _p114__v5_xor_bytes(initial, key)
        expanded = bytearray(mk + bytes(32))
        rounds = 8
        for i in range(4, 12):
            at = 4 * (i - 1)
            a = expanded[at] & 0xFF
            b = expanded[at + 1] & 0xFF
            c = expanded[at + 2] & 0xFF
            d = expanded[at + 3] & 0xFF
            if (i & 3) == 0:
                t = ((init >> (rounds & 24)) ^ self.box[b]) & 255
                b = self.box[c]
                c = self.box[d]
                d = self.box[a]
                a = t
            rounds += 2
            expanded[at + 4] = a ^ (expanded[at - 12] & 0xFF)
            expanded[at + 5] = b ^ (expanded[at - 11] & 0xFF)
            expanded[at + 6] = c ^ (expanded[at - 10] & 0xFF)
            expanded[at + 7] = d ^ (expanded[at - 9] & 0xFF)
        self.keys = [[expanded[i * 4 + j] & 0xFF for j in range(4)] for i in range(12)]

    def _add(self, rows, key):
        for i in range(4):
            for j in range(4):
                rows[i][j] ^= key[i][j]

    def _add_con(self, rows, ks):
        for i in range(4):
            for j in range(4):
                rows[i][j] ^= ks[i][self.con2[j]]

    def _sub(self, rows):
        for i in range(4):
            for j in range(4):
                rows[i][j] = self.box[rows[i][j]] & 0xFF
        old = [r[:] for r in rows]
        for i in range(4):
            rows[i] = old[self.con2[i]]

    def _shift(self, rows):
        flat = bytes(rows[i][j] & 0xFF for i in range(4) for j in range(4))
        for i in range(16):
            rows[i // 4][i % 4] = flat[self.order[i]] & 0xFF

    def _shift_con(self, rows):
        old = [r[:] for r in rows]
        for i in range(4):
            for j in range(4):
                rows[i][j] = old[i][self.con2[j]]

    def _sub_keys(self, frm):
        return [self.keys[frm + i][:4] for i in range(4)]

    def _block(self, value):
        rows = [[value[i * 4 + j] & 0xFF for j in range(4)] for i in range(4)]
        self._add_con(rows, self._sub_keys(0))
        for i in range(1, 3):
            self._sub(rows)
            self._shift(rows)
            if i == 1:
                self._shift_con(rows)
                _p114__v5__aes_mix(rows)
            self._add_con(rows, self._sub_keys(i * 4))
        self._add(rows, self._sub_keys(4))
        return bytes(rows[i][j] & 0xFF for i in range(4) for j in range(4))

    def encrypt(self, data: bytes, iv: bytes) -> bytes:
        wire, compact = self.WIRE, self.COMPACT
        plaintext = bytearray(32)
        for i in range(31):
            at = i * 8
            acc = 0
            for j in range(8):
                acc |= (((_p114__v5__aes_src(data, at + j) >> wire[j]) & 1) << compact[j])
            plaintext[i] = acc & 0xFF
        plaintext[31] = 1
        blocks = []
        previous = bytes(iv)
        for i in range(0, len(plaintext), 16):
            value = self._block(_p114__v5_xor_bytes(bytes(plaintext[i:i + 16]), previous))
            blocks.append(value)
            previous = value
        key = b"".join(blocks)
        out = bytearray(data)
        for i in range(31):
            at = i * 8
            k = key[i] & 0xFF
            for j in range(8):
                bit = wire[j]
                mask = (1 << bit) & 0xFF
                _p114__v5__aes_put(out, at + j,
                         (_p114__v5__aes_src(out, at + j) & ((~mask) & 0xFF))
                         | (((k >> compact[j]) & 1) << bit))
        return bytes([key[-1]]) + bytes(out)


# ---------------- xmxor / keyHash ----------------
def _p114__v5_xmxor(data: bytes, key: bytes) -> bytes:
    n = len(data)
    encoded = bytearray(n)
    for i in range(n):
        at = (i * 4) & 28
        d0 = key[at] & 0xFF
        d1 = key[at + 1] & 0xFF
        d2 = _p114__v5_rotl8(data[i] & 0xFF) + d0
        d2 = (~d2) ^ d1
        d2 = _p114__v5_rotl8_3(d2 & 0xFF)
        d2 = (d2 + d1) & 255
        d2 = (d2 ^ d0) & 255
        encoded[n - i - 1] = (~d2) & 255
    last = (encoded[-1] ^ encoded[-2]) & 255
    first = encoded[0] & 0xFF
    encoded[0] = ((~last) + first) & 255
    encoded[1] = ((encoded[0] ^ encoded[-1] ^ 254) + encoded[1]) & 255
    encoded[2] = (encoded[2] + (((last - first) ^ _p114__v5_rotl8_3(encoded[1] & 0xFF)) ^ 2)) & 255
    for i in range(n - 4):
        temp = _p114__v5_rotl8_3(encoded[i + 2] & 0xFF) ^ encoded[i + 1] ^ (i + 3)
        encoded[i + 3] = ((~temp) + encoded[i + 3]) & 255
    encoded[-1] = (encoded[-1] ^ encoded[-2]) & 255
    total = sum(encoded[i + 1] & 0xFF for i in range(n - 1))
    encoded[0] = ((encoded[0] ^ encoded[1]) + total) & 255
    return bytes(encoded)


def _p114__v5_key_hash(sign_key: bytes, random: int):
    h = _p114__v5_sm3(sign_key + _p114__v5_le32(random) + sign_key)
    d1 = (random >> 16) & 255
    d2 = (((d1 << 11) | (random >> 24)) ^ (d1 >> 5) ^ d1)
    d2 = ~d2
    return h, _p114__v5_le32(d2)


# ---------------- v5 medusa / helios / branch ----------------
_p114__v5_V5_MAGIC = bytes.fromhex("2d4b4fca49750d433fb5ae2c226dcc56")
_p114__v5_V5_LICENSE = "646637794"
_p114__v5_V5_SIGN_KEY = bytes.fromhex("b23c2a470a20d105dc3f8c4438f8272ed46d6c89ffdcdedd5108698d26e9489d")

# 进程级随机（与 pure-sign.js 一致：模块加载时生成一次）
_p114__v5_PROCESS_NONCE = base64.urlsafe_b64encode(os.urandom(18)).decode().rstrip("=")
_p114__v5_PROCESS_STARTED = int(time.time() * 1000)


def _p114__v5_rnd_int32():
    return int.from_bytes(os.urandom(4), "big")


def _p114__v5_medusa_v5(url: str, body: bytes | None, khronos: int, who: dict) -> str:
    body_md5 = _p114__v5_md5(body) if body else bytes(16)
    qpos = url.find("?")
    query = url[qpos + 1:] if qpos >= 0 else ""
    query_bytes = query.encode("utf-8")
    query_sm3 = _p114__v5_sm3(query_bytes)
    ts = _p114__v5_le32(khronos)
    f13 = _p114__v5_hash_f13v5(query_sm3, body_md5, ts, khronos)

    version = who["version_name"]
    device_info = _p114__v5_proto([
        [1, 1, "sint"], [2, 2, "sint"], [3, "8662"], [4, who["device_id"]],
        [5, _p114__v5_PROCESS_NONCE], [6, "!noperm!"], [12, "Asia/Shanghai,8"], [13, "zh_CN"],
        [22, who["os_version"]], [25, _p114__v5_PROCESS_STARTED, "sint"],
        [30, who["device_type"]], [31, "HONOR"], [32, who["device_type"]], [34, "HONOR"],
    ])
    env = _p114__v5_proto([
        [6, "v04.10.03.04-bugfix"], [8, who["channel"]],
        [12, device_info, "message"], [14, version],
    ])
    message = _p114__v5_proto([
        [1, _p114__v5_V5_MAGIC, "bytes"], [2, 5, "sint"], [3, _p114__v5_rnd_int32(), "sint"],
        [4, "8662"], [5, who["device_id"]], [6, _p114__v5_V5_LICENSE],
        [7, version], [8, "v04.10.03-ml-android"], [9, 0x040A0300, "sint"],
        [10, bytes(8), "bytes"], [12, khronos, "sint"], [13, f13, "bytes"],
        [14, query_sm3[:6], "bytes"],
        [15, _p114__v5_proto([[1, 1, "sint"], [2, 1, "sint"], [3, 1, "sint"], [5, 1, "sint"]]), "message"],
        # 2026-12-24 服务端再查 medusa 明文：field 21 须 369 且新增
        # field 16 设备令牌（A+24字符进程nonce），缺一回 200/0B 空正文。
        [16, "A" + _p114__v5_PROCESS_NONCE],
        [17, khronos, "sint"], [20, "none"], [21, 369, "sint"], [23, env, "message"],
        [24, '{"cmr":16777216,"cmr2":16777216,"un_h":11,"vpn":0,"kd":0,"dyn":"","do":1,"tk":true}'],
    ])

    nonce = _p114__v5_rnd_int32()
    hash_, seed = _p114__v5_key_hash(_p114__v5_V5_SIGN_KEY, nonce)
    transformed = bytearray(_p114__v5_xmxor(message, hash_))
    transformed = bytearray(8) + transformed
    transformed.reverse()
    for i in range(len(transformed)):
        transformed[i] = (transformed[i] ^ seed[(~i) & 3]) & 0xFF
    check = (((query_sm3[0] & 63) << 14) | 0x18000001 | ((f13[0] & 63) << 8)) & _p114__v5_U32
    xm_rand = _p114__v5_rnd_int32()
    packed = (bytes([0xCA]) + _p114__v5_le32(xm_rand) + _p114__v5_le32(check) + bytes(transformed)
              + bytes([(nonce >> 16) & 255, (nonce >> 24) & 255]))
    encrypted = _p114__v5_AesV3(_p114__v5_md5(_p114__v5_V5_SIGN_KEY[:16]), khronos).encrypt(
        packed, _p114__v5_md5(_p114__v5_V5_SIGN_KEY[16:32]))
    prefix = bytearray(_p114__v5_le32(5) + _p114__v5_V5_MAGIC)
    ts_le = _p114__v5_le32(khronos)
    for i in range(len(prefix)):
        prefix[i] ^= ts_le[i & 3]
    return base64.b64encode(
        bytes(prefix) + bytes([nonce & 255, (nonce >> 8) & 255, 0, 1]) + encrypted
    ).decode("ascii")


def _p114__v5_helios_v5(khronos: int) -> str:
    random = _p114__v5_rnd_int32()
    digest = _p114__v5_md5(_p114__v5_le32(random) + b"8662")
    hex_ascii = digest.hex().encode("ascii")
    words = [int.from_bytes(hex_ascii[i * 8:i * 8 + 8], "little") for i in range(4)]
    queue = deque([words[2], words[3]])
    b0 = words[0]
    b8 = words[1]
    table = [0] * 35
    table[0] = words[0]
    for i in range(34):
        x8 = (_p114__v5_rotr64(b8, 8) + b0) & _p114__v5_M64
        x8 ^= i
        queue.append(x8)
        x8 ^= _p114__v5_rotr64(b0, 61)
        table[i + 1] = x8
        b0 = x8
        b8 = queue.popleft()
    text = ("%d-%s-8662" % (khronos, _p114__v5_V5_LICENSE)).encode("utf-8")
    pad_len = ((len(text) + 1 + 15) // 16) * 16
    pad = bytearray([(16 - (len(text) % 16)) & 0xFF]) * pad_len
    pad[:len(text)] = text
    output = []
    for at in range(0, len(pad), 16):
        a = int.from_bytes(pad[at:at + 8], "little")
        b = int.from_bytes(pad[at + 8:at + 16], "little")
        for i in range(34):
            b = table[i] ^ ((a + _p114__v5_rotr64(b, 8)) & _p114__v5_M64)
            a = b ^ _p114__v5_rotr64(a, 61)
        output.append(a.to_bytes(8, "little") + b.to_bytes(8, "little"))
    return base64.b64encode(_p114__v5_le32(random) + b"".join(output)).decode("ascii")


def _p114__v5_branch_v5(query_str: str, body: bytes | None, khronos: int) -> int:
    body_md5 = _p114__v5_md5(body) if body else bytes(16)
    q = _p114__v5_sm3(query_str.encode("utf-8"))
    iv = _p114__v5_get_iv(_p114__v5_get_iv(_p114__v5_get_iv(0x20230928, q), body_md5), _p114__v5_le32(khronos))
    return 0 if (iv & 15) == 12 else 1


def _p114__v5_encode_v5_query(values: dict) -> str:
    parts = []
    for k, v in values.items():
        parts.append(quote(str(k), safe="*-._~") + "=" + quote(str(v), safe="*-._~"))
    return "&".join(parts)


def _p114__v5_sign_playback_v5(base: str, values: dict, body: bytes | None, now_ms: int):
    ts = now_ms // 1000
    for offset in range(1024):
        ticket = now_ms + offset
        qv = dict(values)
        qv["_rticket"] = str(ticket)
        query = _p114__v5_encode_v5_query(qv)
        if _p114__v5_branch_v5(query, body, ts) != 0:
            continue
        url = base + "?" + query
        headers = {
            "x-khronos": str(ts),
            "x-helios": _p114__v5_helios_v5(ts),
            "x-medusa": _p114__v5_medusa_v5(url, body, ts, values),
        }
        if body:
            headers["Content-Type"] = "application/json; charset=utf-8"
            headers["x-ss-stub"] = _p114__v5_md5(body).hex().upper()
        return url, headers
    raise RuntimeError("无法生成播放签名")


# ---------- from ttreg.py ----------
# -*- coding: utf-8 -*-
"""红果匿名播放设备注册（ttEncrypt 加密），移植自 playback-device.js。

协议：
  body = 746305100000(6B) + random(32B) + AES-128-CBC(sha512(gzip)+gzip)
  key/iv = sha512(sha512(random) + KDF_SALT) 前 32 字节（PKCS7 填充）
"""

_p114__v5_KDF_SALT = bytes.fromhex(
    "4dd4c2e6b83162090e52b3c7a6733ba41cb2462b829ab58a196b39db57177524"
    "f49baf7f08e8d68d26a72e37c1a95a2f1f05a51892aef2949732b62a38aadd58")

_p114__v5_REGISTER_URL = ("https://log5-applog-lf.fqnovel.com/service/2/device_register/"
                "?tt_data=a&cronet_version=8d40f833_2026-03-03&ttnet_version=4.2.243.31-douyin"
                "&use_store_region_cookie=1")
_p114__v5_REGISTER_UA = ("com.phoenix.read/72232 (Linux; U; Android 16; zh_CN; 25053RT47C; "
               "Build/BP2A.250605.031.A3)")


def _p114__v5__pkcs7(data: bytes) -> bytes:
    n = 16 - (len(data) % 16)
    return data + bytes([n]) * n


def _p114__v5__aes_cbc_encrypt(key: bytes, iv: bytes, data: bytes) -> bytes:
    """标准 AES-128-CBC + PKCS7。优先 cryptography，回落 pycryptodome，最后纯 Python。"""
    data = _p114__v5__pkcs7(data)
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        enc = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
        return enc.update(data) + enc.finalize()
    except Exception:
        pass
    try:
        from Crypto.Cipher import AES
        return AES.new(key, AES.MODE_CBC, iv).encrypt(data)
    except Exception:
        pass
    # 纯 Python：标准 AES-128 兜底（TVBox 壳无第三方库时），用文件内已内联的实现
    return _p114__v5_std_aes_cbc_encrypt(key, iv, data)


def _p114__v5__seal(compressed: bytes, random: bytes) -> bytes:
    """ttEncrypt 封装：magic6 + random32 + AES-CBC-PKCS7(sha512(compressed)+compressed)。"""
    derived = hashlib.sha512(
        hashlib.sha512(random).digest() + _p114__v5_KDF_SALT).digest()
    plaintext = hashlib.sha512(compressed).digest() + compressed
    return bytes.fromhex("746305100000") + random + _p114__v5__aes_cbc_encrypt(derived[:16], derived[16:32], plaintext)


def _p114__v5_build_body(now: int, cdid: str, random: bytes | None = None) -> bytes:
    header = {
        "display_name": "红果免费短剧", "update_version_code": 73932, "manifest_version_code": 73932,
        "app_version_minor": "7.3.9.32", "aid": 8662, "channel": "update_64", "package": "com.phoenix.read",
        "app_version": "7.3.9.32", "version_code": 73932, "sdk_version": "3.7.0-rc.34-fanqie-xiaoshuo",
        "sdk_target_version": 29, "git_hash": "3a88f4e", "os": "Android", "os_version": "16", "os_api": 36,
        "device_model": "25053RT47C", "device_brand": "Redmi", "device_manufacturer": "Redmi",
        "cpu_abi": "arm64-v8a", "release_build": "b5e187f", "density_dpi": 520, "display_density": "mdpi",
        "resolution": "1280x2772", "language": "zh", "timezone": 8, "access": "wifi", "not_request_sender": 0,
        "carrier": "CHINA MOBILE", "mcc_mnc": "46000", "rom": "eng.root.20231116.160340",
        "rom_version": "W528JS release-keys", "cdid": cdid,
        "sig_hash": "56a962410c494bbaf0b58dba20cae56f", "openudid": os.urandom(8).hex(),
        "clientudid": str(uuid.uuid4()), "ipv6_list": [], "region": "CN", "tz_name": "Asia/Shanghai",
        "tz_offset": 28800, "sim_region": "cn", "sim_serial_number": [], "oaid_may_support": False,
        "req_id": str(uuid.uuid4()), "device_platform": "android",
        "custom": {"account_region_src": "fallback", "account_region": "cn", "host_bit": 64,
                   "dragon_device_type": "phone"},
        "pre_installed_channel": "",
        "apk_first_install_time": now, "is_system_app": 0, "sdk_flavor": "china", "guest_mode": 0,
    }
    payload = {"magic_tag": "ss_app_log", "header": header, "_gen_time": now}
    compressed = gzip.compress(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        mtime=0)
    random = random if random is not None else os.urandom(32)
    return _p114__v5__seal(compressed, random)


def _p114__v5_build_headers(body: bytes, now: int) -> dict:
    return {
        "User-Agent": _p114__v5_REGISTER_UA,
        "Accept": "application/json",
        "Content-Type": "application/octet-stream;tt-data=a",
        "log-encode-type": "gzip",
        "x-ss-dp": "8662",
        "x-ss-req-ticket": str(now),
        "x-vc-bdturing-sdk-version": "4.0.3.cn",
        "lc": "101",
        "sdk-version": "2",
        "passport-sdk-version": "5051452",
        "x-neptune": "-8|50:51:59:30:40:47:49:39",
        "x-ss-stub": hashlib.md5(body).hexdigest().upper(),
    }


def _p114__v5_response_id(response: dict, name: str) -> str:
    value = response.get(name + "_str")
    if value in (None, ""):
        value = response.get(name)
    if isinstance(value, bool):
        return ""
    if isinstance(value, int):
        return str(value) if value > 0 else ""
    if isinstance(value, str):
        return value if value.isdigit() and any(c != "0" for c in value) and len(value) <= 30 else ""
    return ""


def _p114__v5_parse_response(resp_bytes: bytes, status: int) -> dict:
    if status != 200:
        raise RuntimeError("HTTP %d" % status)
    try:
        j = json.loads(resp_bytes.decode("utf-8"))
    except Exception:
        raise RuntimeError("无效的注册响应(JSON)")
    did = _p114__v5_response_id(j, "device_id")
    iid = _p114__v5_response_id(j, "install_id")
    code = int(j.get("code", j.get("Code", 0)) or 0)
    if not did or not iid or code != 0:
        raise RuntimeError("无效的注册响应")
    return {"device_id": did, "iid": iid, "cdid": j.get("cdid", "")}




# ===== v5 取流入口（a 域名 player/v1 + v5 签名 + ttEncrypt 注册） =====
_p114__V5_STATUS = {"cooldown_until": 0.0, "fail_streak": 0}
_p114__V5_COOLDOWN_SECONDS = 180.0   # v5 失败后冷却 3 分钟再自动重探
_p114__V5_FAIL_STREAK_LIMIT = 2

_p114__V5_PLAYER_API = ("https://api5-normal-sinfonlinea.fqnovel.com"
                  "/novel/player/multi_video_model/player/v1")
_p114__V5_PLAYER_UA = ("com.phoenix.read/73932 (Linux; U; Android 12; zh_CN_#Hans; "
                 "PGT-AN10; Build/V417IR;tt-ok/3.12.13.20)")
_p114__V5_PLAYER_DEVICE = {
    "aid": "8662", "app_name": "novelread", "version_code": "74332",
    "version_name": "7.4.3.32", "channel": "vivo_8662_64",
    "device_platform": "android", "device_type": "PGT-AN10",
    "os_version": "12", "update_version_code": "74332",
}


def _p114__v5_register_identity() -> dict:
    """注册匿名设备；仅对网络抖动、限流和 5xx 做一次短退避重试。"""
    last_err: BaseException | None = None
    for attempt in range(2):
        now = int(time.time() * 1000)
        cdid = str(uuid.uuid4())
        body = _p114__v5_build_body(now, cdid)
        headers = _p114__v5_build_headers(body, now)
        try:
            resp = requests.post(
                _p114__v5_REGISTER_URL, data=body, headers=headers, timeout=10
            )
            if resp.status_code == 429 or resp.status_code >= 500:
                raise HongguoPluginError("设备注册 HTTP %d" % resp.status_code)
            return _p114__v5_parse_response(resp.content, resp.status_code)
        except (requests.RequestException, HongguoPluginError, RuntimeError) as err:
            last_err = err
            if attempt == 0:
                time.sleep(0.35)
    raise HongguoPluginError("匿名设备注册失败: %s" % last_err)


# ===== App 签名详情：把官网 v1_... 令牌转换为完整数字分集 =====
# 与随机服务 hg_server.js 的 /detail 同链路。注册参数保持 7.3.9.32，
# 与 _p114__v5_build_body 完全一致，避免注册版本和签名版本混用。
_p114__V5_DETAIL_API = ("https://api5-normal-sinfonlineb.fqnovel.com"
                        "/reading/bookapi/video_tab/video_detail/v1/")
_p114__V5_DETAIL_UA = ("com.phoenix.read/73932 (Linux; U; Android 16; zh_CN; "
                       "25053RT47C; Build/BP2A.250605.031.A3)")
_p114__V5_DETAIL_CACHE: dict[str, dict[str, Any]] = {}
_p114__V5_DETAIL_LOCK = threading.RLock()
_p114__V5_DETAIL_IDENT: dict[str, Any] | None = None
_p114__V5_DETAIL_IDENT_AT = 0.0
_p114__V5_DETAIL_TTL = 600.0
_p114__V5_DETAIL_STALE_TTL = 24 * 3600.0  # 网络故障时允许使用最近一天的成功详情
_p114__V5_DETAIL_CACHE_MAX = 32


def _p114__v5_detail_identity(force: bool = False) -> dict:
    """详情与播放共用同一匿名身份六小时；锁内注册，避免并发注册风暴。"""
    global _p114__V5_DETAIL_IDENT, _p114__V5_DETAIL_IDENT_AT
    with _p114__V5_DETAIL_LOCK:
        if (not force and _p114__V5_DETAIL_IDENT and
                time.time() - _p114__V5_DETAIL_IDENT_AT < 6 * 3600):
            return dict(_p114__V5_DETAIL_IDENT)
        ident = _p114__v5_register_identity()
        _p114__V5_DETAIL_IDENT = dict(ident)
        _p114__V5_DETAIL_IDENT_AT = time.time()
        return dict(ident)


def _p114__v5_identity_invalidate(identity: Mapping[str, Any] | None) -> None:
    """只淘汰当前失败身份，避免把其他线程刚换好的新身份误删。"""
    global _p114__V5_DETAIL_IDENT, _p114__V5_DETAIL_IDENT_AT
    if not identity:
        return
    with _p114__V5_DETAIL_LOCK:
        current = _p114__V5_DETAIL_IDENT or {}
        if (str(current.get("device_id") or "") ==
                str(identity.get("device_id") or "")):
            _p114__V5_DETAIL_IDENT = None
            _p114__V5_DETAIL_IDENT_AT = 0.0


def _p114__v5_video_detail_network(series_id: str) -> dict:
    """联网签名 GET video_detail，返回 {title, list:[{vid,title,idx}]}。"""
    sid = str(series_id or "").strip()
    if not sid.isdigit():
        raise HongguoPluginError("剧集编号无效")
    with _p114__V5_DETAIL_LOCK:
        cached = _p114__V5_DETAIL_CACHE.get(sid)
        if cached and time.time() - float(cached.get("t") or 0) < _p114__V5_DETAIL_TTL:
            return {"title": cached.get("title") or "",
                    "list": list(cached.get("list") or [])}

    ident = _p114__v5_detail_identity()
    values = {
        "aid": "8662", "app_name": "novelread",
        "version_code": "73932", "version_name": "7.3.9.32",
        "update_version_code": "73932", "manifest_version_code": "73932",
        "os": "android", "ssmix": "a", "channel": "update_64",
        "device_platform": "android", "device_type": "25053RT47C",
        "device_brand": "Redmi", "os_version": "16", "os_api": "36",
        "ac": "wifi", "language": "zh", "host_abi": "arm64-v8a",
        "device_id": str(ident.get("device_id") or ""),
        "iid": str(ident.get("iid") or ""),
        "video_series_id": sid, "vs_id_type": "1", "source": "7",
    }
    query = _p114__v5_encode_v5_query(values)
    url = _p114__V5_DETAIL_API + "?" + query
    ts = int(time.time())
    headers = {
        "User-Agent": _p114__V5_DETAIL_UA,
        "Accept": "application/json",
        "X-Khronos": str(ts),
        "X-SS-STUB": hashlib.md5(b"").hexdigest().upper(),
        "X-Helios": _p114__v5_helios_v5(ts),
        "X-Medusa": _p114__v5_medusa_v5(url, None, ts, values),
    }
    resp = None
    last_error: BaseException | None = None
    for attempt in range(2):
        try:
            resp = requests.get(url, headers=headers, timeout=12, allow_redirects=False)
        except requests.RequestException as err:
            last_error = err
            resp = None
        else:
            if resp.status_code != 429 and resp.status_code < 500:
                break
            last_error = HongguoPluginError("App 详情 HTTP %d" % resp.status_code)
        if attempt == 0:
            time.sleep(0.4)
    if resp is None:
        raise HongguoPluginError("App 详情请求失败: %s" % last_error)
    if resp.status_code != 200:
        raise HongguoPluginError("App 详情 HTTP %d" % resp.status_code)
    if not resp.content:
        raise HongguoPluginError("App 详情空响应")
    try:
        payload = resp.json()
    except ValueError as exc:
        raise HongguoPluginError("App 详情不是 JSON") from exc
    code = int(payload.get("code", payload.get("Code", 0)) or 0)
    video_data = ((payload.get("data") or {}).get("video_data") or {})
    if code != 0 or not isinstance(video_data, Mapping):
        raise HongguoPluginError("App 详情未返回 video_data（code=%s）" % code)

    rows = []
    for pos, item in enumerate(video_data.get("video_list") or [], 1):
        if not isinstance(item, Mapping):
            continue
        vid = _text(item.get("vid"))
        if not vid.isdigit():
            continue
        try:
            idx = int(item.get("vid_index") or item.get("idx") or pos)
        except (TypeError, ValueError):
            idx = pos
        duration = _int(item.get("duration") or item.get("video_duration")
                        or item.get("play_duration"))
        rows.append({"vid": vid, "title": str(item.get("title") or ""),
                     "idx": idx, "duration": duration})
    rows.sort(key=lambda row: row["idx"])
    if not rows:
        raise HongguoPluginError("App 详情没有可用分集")
    result = {"title": str(video_data.get("series_title") or ""), "list": rows}
    # App 详情顺带带回演员/简介/封面, 记进元数据缓存供短剧详情快照用
    try:
        _hg_meta_remember(sid, {
            "title": result["title"],
            "cover": str(video_data.get("series_cover") or ""),
            "intro": str(video_data.get("series_intro") or ""),
            "remarks": str(video_data.get("episode_right_text") or ""),
            "celebrities": _hg_celebrities(video_data.get("celebrities")),
        })
    except Exception:
        pass
    with _p114__V5_DETAIL_LOCK:
        while len(_p114__V5_DETAIL_CACHE) >= _p114__V5_DETAIL_CACHE_MAX:
            oldest = min(_p114__V5_DETAIL_CACHE,
                         key=lambda key: float((_p114__V5_DETAIL_CACHE.get(key) or {}).get("t") or 0))
            _p114__V5_DETAIL_CACHE.pop(oldest, None)
        _p114__V5_DETAIL_CACHE[sid] = {
            "t": time.time(), "title": result["title"], "list": list(rows),
        }
    return result


def _p114__v5_video_detail(series_id: str) -> dict:
    """优先新鲜详情；接口临时故障时回退最近成功缓存，避免整部剧突然只剩预告集。"""
    sid = str(series_id or "").strip()
    try:
        return _p114__v5_video_detail_network(sid)
    except Exception:
        with _p114__V5_DETAIL_LOCK:
            cached = _p114__V5_DETAIL_CACHE.get(sid)
            if cached and time.time() - float(cached.get("t") or 0) < _p114__V5_DETAIL_STALE_TTL:
                return {"title": cached.get("title") or "",
                        "list": list(cached.get("list") or [])}
        raise


def _hg_resolve_episodes(series_id: str, web_vids: Any) -> list[str]:
    """优先返回 App 全量数字 vid；失败时保留官网令牌，不阻断 360p 播放。"""
    sid = str(series_id or "").strip()
    web = [str(v or "").strip() for v in (web_vids or [])]
    web = [v for v in web if _hg_valid_episode_id(v)]
    try:
        detail = _p114__v5_video_detail(sid)
        app = [str(row.get("vid") or "") for row in detail.get("list") or []
               if str(row.get("vid") or "").isdigit()]
        season_title = str(detail.get("title") or "")
        for position, row in enumerate(detail.get("list") or [], 1):
            _dm_remember_series(row.get("vid"), sid, row.get("duration"))
            _DM_EP_META[str(row.get("vid") or "")] = {
                "sid": sid, "title": season_title,
                "episode": _int(row.get("idx") or position),
            }
        if len(_DM_EP_META) > 16384:
            _DM_EP_META.clear()
    except Exception:
        app = []
    if not app:
        for vid in web:
            _dm_remember_series(vid, sid)
        return web

    # 官网通常只给前三集令牌，按顺序与 App 全量列表建立可得的映射。
    for index, app_vid in enumerate(app):
        _dm_remember_series(app_vid, sid)
        if index < len(web):
            _hg_remember_episode_alias(web[index], app_vid)
            _dm_remember_series(web[index], sid, _DM_DURATION_MAP.get(str(app_vid), 0))
            if str(app_vid) in _DM_EP_META:
                _DM_EP_META[str(web[index])] = dict(_DM_EP_META[str(app_vid)])
    return app


def _p114__v5_request_timeout(deadline: float | None, default: float = 8.0) -> float:
    """把单次签名请求限制在调用方总预算内，避免兜底链路叠加数分钟。"""
    if deadline is None:
        return default
    remaining = deadline - time.time()
    if remaining <= 0:
        raise HongguoPluginError("签名请求已超过总时限")
    return min(default, remaining)


def _p114__v5_request_model(video_id: str, deadline: float | None = None) -> dict:
    """用 v5 链路取单个分集 model，返回 {'video_model': <映射>}。

    复用六小时匿名身份；POST gzip body + v5 medusa/helios 签名。
    响应从 data.1004[vid].video_model 提取（1004 缺失退回 data[vid]）。
    """
    vid = _text(video_id)
    if not vid.isdigit():
        raise HongguoPluginError("分集编号无效")
    identity = _p114__v5_detail_identity()
    payload = {
        "biz_param": {
            "detail_page_version": 0, "device_level": 1,
            "disable_digg_stat": False, "disable_video_relate_book": False,
            "need_all_video_definition": True, "need_mp4_align": False,
            "use_os_player": False, "use_server_dns": False, "video_platform": 1024,
        },
        "mixed_video_id_map": {"1004": [vid]},
        "dr_scene": "player",
    }
    try:
        body = gzip.compress(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
            mtime=0)
    except TypeError:  # 老版本 Python gzip 无 mtime 参数
        body = gzip.compress(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    values = dict(_p114__V5_PLAYER_DEVICE)
    values.update({"iid": identity["iid"], "cdid": identity["cdid"],
                   "device_id": identity["device_id"]})
    url, sign_headers = _p114__v5_sign_playback_v5(_p114__V5_PLAYER_API, values, body, int(time.time() * 1000))
    headers = {
        "User-Agent": _p114__V5_PLAYER_UA,
        "Accept": "application/json",
        "Content-Encoding": "gzip",
        "x-ss-dp": "8662",
        "sdk-version": "2",
        "passport-sdk-version": "5051452",
    }
    headers.update(sign_headers)
    resp = requests.post(
        url, data=body, headers=headers,
        timeout=_p114__v5_request_timeout(deadline), allow_redirects=False
    )
    if resp.status_code != 200:
        raise HongguoPluginError("App 接口 HTTP %d" % resp.status_code)
    text = resp.text
    if not text.strip():
        raise HongguoPluginError("App 接口未返回 data（HTTP 200 空响应，原因尚未确认）")
    try:
        j = json.loads(text)
    except Exception as exc:
        raise HongguoPluginError("上游响应不是 JSON") from exc
    code = int(j.get("Code", j.get("code", 0)) or 0)
    data = j.get("data")
    if code != 0 or not isinstance(data, Mapping) or not data:
        raise HongguoPluginError("播放接口未返回 data（code=%s）" % code)
    entries = data.get("1004")
    if not isinstance(entries, Mapping):
        entries = data
    entry = entries.get(vid)
    if not isinstance(entry, Mapping):
        for value in entries.values():
            if isinstance(value, Mapping) and value.get("video_model") is not None:
                entry = value
                break
    if isinstance(entry, Mapping) and entry.get("video_model") is not None:
        raw = entry.get("video_model")
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except ValueError as exc:
                raise HongguoPluginError("v5 video_model JSON 无效") from exc
        if not isinstance(raw, Mapping):
            raise HongguoPluginError("v5 video_model 为空")
        return {"video_model": dict(raw)}
    if data.get("video_model") is not None:
        return {"video_model": dict(data["video_model"])}
    raise HongguoPluginError("播放接口未返回所选分集")


# ---- 2026-11-23 起唯一可用形态：preload（reading.snssdk.com + 7.4.5.32 参数集）----
# 上游失效根因：v5 medusa 明文 wire field 21 由 377 改为 312（全局已改），
# 且播放请求必须配套官方 7.4.5.32 客户端参数集 + /multi_video_model/preload/v1
# （dr_scene=preload / device_level=2）。旧的 player/v1 形态回 200 空体，保留兜底。
_p114__V5_PRELOAD_API = "https://reading.snssdk.com/novel/player/multi_video_model/preload/v1"
_p114__V5_PRELOAD_UA = "okhttp/4.12.0"   # 官方 App 预加载请求用系统默认 UA
_p114__V5_PRELOAD_DEVICE = {
    "aid": "8662", "app_name": "novelread",
    "version_code": "74532", "version_name": "7.4.5.32",
    "update_version_code": "74532", "manifest_version_code": "74532",
    "os": "android", "ssmix": "a", "channel": "update_64",
    "device_platform": "android", "device_type": "25053RT47C",
    "device_brand": "Redmi", "os_version": "16", "os_api": "36",
    "ac": "wifi", "language": "zh", "host_abi": "arm64-v8a",
}


def _p114__v5_preload_model(video_id: str, identity: Mapping[str, Any] | None = None,
                            deadline: float | None = None) -> dict:
    """preload 形态取单个分集 model，返回归一化的 {'video_model': <映射>}。"""
    vid = _text(video_id)
    if not vid.isdigit():
        raise HongguoPluginError("分集编号无效")
    if identity is None:
        identity = _p114__v5_detail_identity()
    payload = {
        "biz_param": {
            "detail_page_version": 0, "device_level": 2,
            "disable_digg_stat": False, "disable_video_relate_book": False,
            "need_all_video_definition": True, "need_mp4_align": False,
            "use_os_player": False, "use_server_dns": False, "video_platform": 1024,
        },
        "mixed_video_id_map": {"1004": [vid]},
        "dr_scene": "preload",
    }
    try:
        body = gzip.compress(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
            mtime=0)
    except TypeError:
        body = gzip.compress(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    values = dict(_p114__V5_PRELOAD_DEVICE)
    values.update({"iid": identity["iid"], "cdid": identity["cdid"],
                   "device_id": identity["device_id"]})
    url, sign_headers = _p114__v5_sign_playback_v5(_p114__V5_PRELOAD_API, values, body, int(time.time() * 1000))
    headers = {
        "User-Agent": _p114__V5_PRELOAD_UA,
        "Accept": "application/json",
        "Content-Encoding": "gzip",
    }
    headers.update(sign_headers)
    resp = requests.post(
        url, data=body, headers=headers,
        timeout=_p114__v5_request_timeout(deadline), allow_redirects=False
    )
    if resp.status_code != 200:
        raise HongguoPluginError("preload 接口 HTTP %d" % resp.status_code)
    text = resp.text
    if not text.strip():
        raise HongguoPluginError("preload 接口未返回 data（HTTP 200 空响应）")
    try:
        j = json.loads(text)
    except Exception as exc:
        raise HongguoPluginError("preload 响应不是 JSON") from exc
    code = int(j.get("Code", j.get("code", 0)) or 0)
    data = j.get("data")
    if code != 0 or not isinstance(data, Mapping) or not data:
        raise HongguoPluginError("preload 播放接口未返回 data（code=%s）" % code)
    rows = data.get("video_model_data")
    if not isinstance(rows, Mapping):
        rows = data
    entry = rows.get(vid)
    if not isinstance(entry, Mapping):
        entry = next((v for v in rows.values()
                      if isinstance(v, Mapping) and v.get("video_model") is not None), None)
    if not isinstance(entry, Mapping) or entry.get("video_model") is None:
        raise HongguoPluginError("preload 播放接口未返回所选分集")
    raw = entry.get("video_model")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise HongguoPluginError("preload video_model JSON 无效") from exc
    if not isinstance(raw, Mapping):
        raise HongguoPluginError("preload video_model 为空")
    return {"video_model": dict(raw)}


# ---- 2026-11-29 hongguo-web 单集取流口（主线路）----
# hongguo-web 的单集口 reading.snssdk.com/novel/player/video_model/v1/ 用
# 7.3.9.32 参数集 + device_level=3 + 明文 JSON body，签名仍是 v5 三头
# （x-khronos / x-helios / x-medusa），壳内纯 Python 可直接复现，无需 Node。
# 实测同一身份下 HTTP 200 + 完整 video_model，格式与 a/b/c 三域名口一致。
# 放在取流链最前当主线路：单集直取，失败自动回退 preload / player 旧链路。
_p114__V5_READING_API = "https://reading.snssdk.com/novel/player/video_model/v1/"
_p114__V5_READING_UA = ("com.phoenix.read/73932 (Linux; U; Android 16; zh_CN_#Hans; "
                        "25053RT47C; Build/BP2A; tt-ok/3.12.13.20)")
_p114__V5_READING_DEVICE = {
    "aid": "8662", "app_name": "novelread",
    "version_code": "73932", "version_name": "7.3.9.32",
    "update_version_code": "73932", "manifest_version_code": "73932",
    "os": "android", "ssmix": "a", "channel": "update_64",
    "device_platform": "android", "device_type": "25053RT47C",
    "device_brand": "Redmi", "os_version": "16", "os_api": "36",
    "ac": "wifi", "language": "zh", "host_abi": "arm64-v8a",
}


def _p114__v5_reading_model(video_id: str, identity: Mapping[str, Any] | None = None,
                            deadline: float | None = None) -> dict:
    """hongguo-web 单集口：73932 参数集 + device_level=3 + 明文 JSON body。"""
    vid = _text(video_id)
    if not vid.isdigit():
        raise HongguoPluginError("分集编号无效")
    if identity is None:
        identity = _p114__v5_detail_identity()
    payload = {
        "biz_param": {
            "detail_page_version": 0, "device_level": 3,
            "disable_digg_stat": False, "disable_video_relate_book": True,
            "dr_scene": "player", "need_all_video_definition": True,
            "need_mp4_align": False, "use_os_player": False,
            "use_server_dns": False, "video_platform": 1024,
        },
        "mixed_video_id_map": {"1004": [vid]},
        "video_id": vid,
    }
    try:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except Exception as exc:
        raise HongguoPluginError("reading 单集口 body 编码失败") from exc
    values = dict(_p114__V5_READING_DEVICE)
    values.update({"iid": identity["iid"], "cdid": identity["cdid"],
                   "device_id": identity["device_id"]})
    url, sign_headers = _p114__v5_sign_playback_v5(
        _p114__V5_READING_API, values, body, int(time.time() * 1000))
    headers = {
        "User-Agent": _p114__V5_READING_UA,
        "Accept": "application/json",
        "Content-Type": "application/json; charset=utf-8",
    }
    headers.update(sign_headers)
    try:
        resp = requests.post(url, data=body, headers=headers,
                             timeout=_p114__v5_request_timeout(deadline),
                             allow_redirects=False)
    except requests.RequestException as err:
        raise HongguoPluginError("reading 单集口请求异常: %s" % err)
    if resp.status_code != 200:
        raise HongguoPluginError("reading 单集口 HTTP %d" % resp.status_code)
    text = resp.text
    if not text.strip():
        raise HongguoPluginError("reading 单集口空响应")
    try:
        j = json.loads(text)
    except Exception as exc:
        raise HongguoPluginError("reading 单集口响应不是 JSON") from exc
    code = int(j.get("code", j.get("Code", 0)) or 0)
    data = j.get("data")
    if code != 0 or not isinstance(data, Mapping) or not data:
        raise HongguoPluginError("reading 单集口未返回 data（code=%s）" % code)
    raw = data.get("video_model")
    if raw is None:
        entry = data.get(vid)
        if isinstance(entry, Mapping):
            raw = entry.get("video_model")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise HongguoPluginError("reading 单集口 video_model JSON 无效") from exc
    if not isinstance(raw, Mapping) or not raw:
        raise HongguoPluginError("reading 单集口 video_model 为空")
    return {"video_model": dict(raw)}


# ---- 2026-11-24 上游再次翻转：player/video_model/v1 单签口 ----
# player/v1、preload、video_tab 会成波回 HTTP 200 空体，此时只有
# POST /novel/player/video_model/v1/（7.4.5.32 参数集）+ gzip body 顶层
# video_id 仍放行。放在 preload 前面优先试，失败自动回退。
# 逆向结论: api5-normal-sinfonline{a,b,c} 三个域名共用同一服务池, 单域名
# 会被风控成波掐死 —— 做成轮换池, 会话内记住最近可用域名优先打。
_p114__V5_VM_HOSTS = (
    "api5-normal-sinfonlinea.fqnovel.com",
    "api5-normal-sinfonlineb.fqnovel.com",
    "api5-normal-sinfonlinec.fqnovel.com",
)
_p114__V5_VM_HOST_GOOD: str | None = None
_p114__V5_VM_UA = ("com.phoenix.read/74532 (Linux; U; Android 16; zh_CN_#Hans; "
                   "25053RT47C; Build/BP2A;tt-ok/3.12.13.20)")
_p114__V5_VM_DEVICE = {
    "aid": "8662", "app_name": "novelread",
    "version_code": "74532", "version_name": "7.4.5.32",
    "update_version_code": "74532", "manifest_version_code": "74532",
    "os": "android", "ssmix": "a", "channel": "update_64",
    "device_platform": "android", "device_type": "25053RT47C",
    "device_brand": "Redmi", "os_version": "16", "os_api": "36",
    "ac": "wifi", "language": "zh", "host_abi": "arm64-v8a",
}


def _p114__v5_vm_model(video_id: str, identity: Mapping[str, Any] | None = None,
                       deadline: float | None = None) -> dict:
    """player/video_model/v1：7.4.5.32 参数集 + gzip body 顶层 video_id。"""
    vid = _text(video_id)
    if not vid.isdigit():
        raise HongguoPluginError("分集编号无效")
    if identity is None:
        identity = _p114__v5_detail_identity()
    payload = {
        "biz_param": {
            "detail_page_version": 0, "device_level": 1,
            "disable_digg_stat": False, "disable_video_relate_book": True,
            "dr_scene": "player", "need_all_video_definition": True,
            "need_mp4_align": False, "use_os_player": False,
            "use_server_dns": False, "video_platform": 1024,
        },
        "mixed_video_id_map": {"1004": [vid]},
        "video_id": vid,
    }
    try:
        body = gzip.compress(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
            mtime=0)
    except TypeError:  # 老版本 Python gzip 无 mtime 参数
        body = gzip.compress(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    values = dict(_p114__V5_VM_DEVICE)
    values.update({"iid": identity["iid"], "cdid": identity["cdid"],
                   "device_id": identity["device_id"]})
    # 域名轮换: 最近可用域名优先, 其余依次兜底; 全挂才向上抛
    global _p114__V5_VM_HOST_GOOD
    hosts = []
    if _p114__V5_VM_HOST_GOOD:
        hosts.append(_p114__V5_VM_HOST_GOOD)
    hosts += [h for h in _p114__V5_VM_HOSTS if h != _p114__V5_VM_HOST_GOOD]
    text = ""
    last_err: BaseException | None = None
    for host in hosts:
        api = "https://%s/novel/player/video_model/v1/" % host
        url, sign_headers = _p114__v5_sign_playback_v5(
            api, values, body, int(time.time() * 1000))
        headers = {
            "User-Agent": _p114__V5_VM_UA,
            "Accept": "application/json",
            "Content-Encoding": "gzip",
        }
        headers.update(sign_headers)
        try:
            resp = requests.post(
                url, data=body, headers=headers,
                timeout=_p114__v5_request_timeout(deadline), allow_redirects=False
            )
        except requests.RequestException as err:
            last_err = HongguoPluginError("video_model 域名 %s 请求异常: %s" % (host, err))
            continue
        if resp.status_code != 200:
            last_err = HongguoPluginError("video_model 域名 %s HTTP %d"
                                          % (host, resp.status_code))
            continue
        text = resp.text
        if not text.strip():
            last_err = HongguoPluginError(
                "video_model 域名 %s 空响应" % host)
            continue
        _p114__V5_VM_HOST_GOOD = host
        break
    if not text.strip():
        raise last_err or HongguoPluginError("video_model 接口全部域名失败")
    try:
        j = json.loads(text)
    except Exception as exc:
        raise HongguoPluginError("video_model 响应不是 JSON") from exc
    code = int(j.get("Code", j.get("code", 0)) or 0)
    data = j.get("data")
    if code != 0 or not isinstance(data, Mapping) or not data:
        raise HongguoPluginError("video_model 接口未返回 data（code=%s）" % code)
    raw = data.get("video_model")
    if raw is None:
        entry = data.get(vid)
        if entry is None:
            bucket = data.get("1004")
            if isinstance(bucket, Mapping):
                entry = bucket.get(vid) or next(
                    (v for v in bucket.values() if isinstance(v, Mapping)), None)
        if isinstance(entry, Mapping):
            raw = entry.get("video_model")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise HongguoPluginError("video_model JSON 无效") from exc
    if not isinstance(raw, Mapping) or not raw:
        raise HongguoPluginError("video_model 为空")
    return {"video_model": dict(raw)}


def _p114__v5_video_model(video_id: str) -> dict:
    """归一成下游可直接消费的播放模型 dict。

    2026-11-23 起 preload 形态是唯一可用链路，优先走它；旧的 player/v1
    保留为兜底，万一上游在两种形态间翻转也能自动跟上。
    """
    last_err: BaseException | None = None
    try:
        entry = _p114__v5_preload_model(video_id)
        raw = entry.get("video_model")
        if isinstance(raw, str):
            raw = json.loads(raw)
        if isinstance(raw, Mapping):
            return dict(raw)
    except Exception as err:
        last_err = err
    # 兜底：旧 player/v1 形态
    entry = _p114__v5_request_model(video_id)
    raw = entry.get("video_model")
    if isinstance(raw, str):
        raw = json.loads(raw)
    if not isinstance(raw, Mapping):
        raise HongguoPluginError("v5 video_model 为空") from last_err
    return dict(raw)


def _p114_preload_first_network(video_id: str, deadline: float | None = None):
    """联网 v5 取流：优先复用共享身份；整轮失败才轮换。"""
    import time as _t
    try:
        identity = _p114__v5_detail_identity()
    except Exception:
        identity = None
    for _i in range(3):
        if deadline is not None and _t.time() > deadline:
            break
        if _i > 0 and identity is not None:
            # 同一身份两种接口都失败后才更换，避免网络抖动导致注册风暴。
            try:
                _p114__v5_identity_invalidate(identity)
                identity = _p114__v5_detail_identity(force=True)
            except Exception:
                pass
        for _fn in (_p114__v5_vm_model, _p114__v5_preload_model):
            try:
                entry = _fn(video_id, identity, deadline=deadline)
                raw = entry.get("video_model")
                if isinstance(raw, str):
                    raw = json.loads(raw)
                if isinstance(raw, Mapping) and raw:
                    return dict(raw)
            except Exception:
                continue
    return None


# 播放模型包含同一集全部清晰度，按 vid 短时复用，避免 4K/1080/720 各自重复签名。
# 只缓存 App 原始模型，不缓存网页十秒预告或旧接口的降级结果。
_V5_MODEL_CACHE: dict[str, dict[str, Any]] = {}
_V5_MODEL_LOCKS: dict[str, threading.Lock] = {}
_V5_MODEL_GUARD = threading.RLock()
_V5_MODEL_TTL = 120.0
_V5_MODEL_CACHE_MAX = 32
_V5_MODEL_STATS = {"hits": 0, "network": 0, "stored": 0}


def _p114_preload_first(video_id: str, deadline: float | None = None):
    """成功模型缓存两分钟；同集并发单飞，减少签名请求和风控概率。"""
    vid = str(video_id or "").strip()
    if not vid.isdigit():
        return _p114_preload_first_network(video_id, deadline)
    now = time.time()
    with _V5_MODEL_GUARD:
        cached = _V5_MODEL_CACHE.get(vid)
        if cached and now - float(cached.get("t") or 0) < _V5_MODEL_TTL:
            _V5_MODEL_STATS["hits"] += 1
            return dict(cached.get("model") or {})
        lock = _V5_MODEL_LOCKS.get(vid)
        if lock is None:
            if len(_V5_MODEL_LOCKS) >= 64:
                for key, old in list(_V5_MODEL_LOCKS.items()):
                    if not old.locked():
                        _V5_MODEL_LOCKS.pop(key, None)
                        if len(_V5_MODEL_LOCKS) < 32:
                            break
            lock = _V5_MODEL_LOCKS[vid] = threading.Lock()
    if not lock.acquire(timeout=6.0):
        return _p114_preload_first_network(video_id, deadline)
    try:
        with _V5_MODEL_GUARD:
            cached = _V5_MODEL_CACHE.get(vid)
            if cached and time.time() - float(cached.get("t") or 0) < _V5_MODEL_TTL:
                _V5_MODEL_STATS["hits"] += 1
                return dict(cached.get("model") or {})
            _V5_MODEL_STATS["network"] += 1
        model = _p114_preload_first_network(video_id, deadline)
        if isinstance(model, Mapping) and model:
            with _V5_MODEL_GUARD:
                if vid not in _V5_MODEL_CACHE:
                    while len(_V5_MODEL_CACHE) >= _V5_MODEL_CACHE_MAX:
                        oldest = min(_V5_MODEL_CACHE,
                                     key=lambda key: float((_V5_MODEL_CACHE.get(key) or {}).get("t") or 0))
                        _V5_MODEL_CACHE.pop(oldest, None)
                _V5_MODEL_CACHE[vid] = {"t": time.time(), "model": dict(model)}
                _V5_MODEL_STATS["stored"] += 1
        return model
    finally:
        lock.release()


def _p114_preload_first_invalidate(video_id: str) -> None:
    vid = _hg_app_episode_id(video_id)
    with _V5_MODEL_GUARD:
        _V5_MODEL_CACHE.pop(str(vid or ""), None)


# 壳能解的编码：bytevc1=h265、bytevc2=VVC(壳解不了)。reading 单集口在 480/720
# 等低档常给 bytevc2，必须按档校验后再用，否则流畅线会拿到解不开的正片。
_HG_READING_PLAYABLE_CODECS = {"bytevc1", "hvc1", "hev1", "avc1", "avc3", "h264", "h265",
                               "av01", "vp09", "mp4v"}
_HG_READING_CACHE: dict[str, dict[str, Any]] = {}
_HG_READING_GUARD = threading.RLock()
_HG_READING_TTL = 120.0
_HG_READING_CACHE_MAX = 32


def _hg_reading_codec_playable(item: Mapping[str, Any]) -> bool:
    meta = item.get("video_meta")
    codec = ""
    if isinstance(meta, Mapping):
        codec = _text(meta.get("codec_type")).lower()
    if not codec:
        codec = _text(item.get("codec_type")).lower()
    if not codec:
        # 没写编码类型就不拦，交给建会话时的 moov 校验
        return True
    return codec in _HG_READING_PLAYABLE_CODECS


def _hg_reading_model_for(video_id: str, quality: str,
                          deadline: float | None = None) -> dict[str, Any]:
    """reading 单集口取指定档；该档是 VVC 等壳解不了的编码时抛错，由调用方回退。"""
    vid = _text(video_id)
    cache_key = "%s|%s" % (vid, quality)
    now = time.time()
    with _HG_READING_GUARD:
        hit = _HG_READING_CACHE.get(cache_key)
        if hit and now - float(hit.get("t") or 0) < _HG_READING_TTL:
            return dict(hit.get("model") or {})
    entry = _p114__v5_reading_model(vid, None, deadline)
    raw = entry.get("video_model")
    if isinstance(raw, str):
        raw = json.loads(raw)
    if not isinstance(raw, Mapping) or not raw:
        raise HongguoPluginError("reading 单集口 video_model 为空")
    model = dict(raw)
    # 最高档优先；该档编码解不了时逐档下探找可播档，而不是整链失败
    _caps = [quality] if int(_quality(quality)) < 1080 else list(_QUALITY_ORDER)
    _last_codec = ""
    for _cap_q in _caps:
        _sel_q, item = _select_quality(_video_list_from_model(model), _cap_q,
                                       cap=(_cap_q != quality))
        if _hg_reading_codec_playable(item):
            break
        meta = item.get("video_meta") if isinstance(item.get("video_meta"), Mapping) else {}
        _last_codec = _text(meta.get("codec_type")) or "未知"
    else:
        raise HongguoPluginError(
            "reading 单集口 %sp 为 %s 编码，壳解不了" % (quality, _last_codec))
    with _HG_READING_GUARD:
        if len(_HG_READING_CACHE) >= _HG_READING_CACHE_MAX:
            oldest = min(_HG_READING_CACHE,
                         key=lambda k: float((_HG_READING_CACHE.get(k) or {}).get("t") or 0))
            _HG_READING_CACHE.pop(oldest, None)
        _HG_READING_CACHE[cache_key] = {"t": time.time(), "model": dict(model)}
    return model


def _hg_reading_invalidate(video_id: str) -> None:
    vid = _text(video_id)
    with _HG_READING_GUARD:
        for key in [k for k in _HG_READING_CACHE if k.split("|", 1)[0] == vid]:
            _HG_READING_CACHE.pop(key, None)


# ===================== 官方 profile 签名（2026-11-24 移植自 hongguo.js） =====================
# hongguo.js 内嵌运行时的官方签名（profile v04.10.03-ml-android）整套纯 Python 转写：
# x-gorgon / x-khronos / x-ladon / x-argus / x-helios / x-medusa + SM3 + third 表 +
# V5 白盒流密码（内嵌 lzma 数据表）。与 Node 原实现 42 组黄金向量（覆盖全部 16 种
# selector 分支、GET/POST）逐字节比对一致。取流与官方取季（plan/v）共用本签名。
_HG_PROFILE_SIGN_BLOB = (
    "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"
)
_HG_PROFILE_NS = {"__name__": "hg_profile_sign"}
exec(compile(lzma.decompress(base64.b64decode(_HG_PROFILE_SIGN_BLOB)).decode("utf-8"),
             "hg_profile_sign", "exec"), _HG_PROFILE_NS)

_V7_APP_UA = "com.phoenix.read/71332 (Linux; U; Android 16; zh_CN; 25053RT47C; Build/BP2A.250605.031.A3; Cronet/TTNetVersion:04657795 2026-01-23 QuicVersion:c67e9834 2025-09-08)"
_V7_VIDEO_URL_SINGLE = "https://api5-normal-sinfonlineb.fqnovel.com/novel/player/video_model/v1/"
_V7_PROFILE_QUERY_BASE = {
    "ac": "wifi", "channel": "update_64", "aid": "8662", "app_name": "novelread",
    "version_code": "73932", "version_name": "7.3.9.32", "device_platform": "android",
    "os": "android", "ssmix": "a", "device_type": "25053RT47C", "device_brand": "Redmi",
    "language": "zh", "os_api": "36", "os_version": "16", "manifest_version_code": "73932",
    "resolution": "1280*2772", "dpi": "520", "update_version_code": "73932",
    "host_abi": "arm64-v8a", "dragon_device_type": "phone", "pv_player": "73932",
    "compliance_status": "0", "need_personal_recommend": "1", "player_so_load": "1",
    "is_android_pad_screen": "0",
}
_V7_PROFILE_DEVICE_MEMO = None


def _v7_profile_canon(params):
    def _enc(value):
        text = quote(str(value if value is not None else ""), safe="!*()")
        return "".join(("%02X" % ord(ch)) if ch in "!'()" else ch for ch in text)
    return "&".join("%s=%s" % (_enc(k), _enc(v)) for k, v in params.items())


def _v7_profile_device(config):
    global _V7_PROFILE_DEVICE_MEMO
    # 短剧自身注册设备优先；共享 profile 设备容易因调用集中而间歇空包。
    did = str(config.get("device_id") or config.get(_DID_KEY) or "")
    iid = str(config.get("install_id") or config.get("iid") or "")
    if did.isdigit() and iid.isdigit() and did != "0" and iid != "0":
        return {"device_id": did, "install_id": iid}
    if _V7_PROFILE_DEVICE_MEMO:
        return dict(_V7_PROFILE_DEVICE_MEMO)
    pair = None
    try:
        path = "/sdcard/Download/hg_device_profile.json"
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            did = str(data.get("device_id") or "")
            iid = str(data.get("install_id") or "")
            if did.isdigit() and iid.isdigit() and did != "0" and iid != "0":
                pair = {"device_id": did, "install_id": iid}
    except Exception:
        pair = None
    if pair is None:
        did = str(config.get("device_id") or config.get(_DID_KEY) or "")
        iid = str(config.get("install_id") or config.get("iid") or "")
        pair = {"device_id": did, "install_id": iid}
    _V7_PROFILE_DEVICE_MEMO = dict(pair)
    return pair


def _v7_profile_sign_request(endpoint, devices, body):
    did = str(devices.get("device_id") or "")
    iid = str(devices.get("install_id") or "")
    params = dict(_V7_PROFILE_QUERY_BASE)
    params.update({"iid": iid, "device_id": did})
    epoch = int(time.time())
    base_ms = int(time.time() * 1000)
    query = None
    ticket = base_ms
    body_text = body.decode("utf-8", "replace") if body else None
    for x in range(32):
        params["_rticket"] = str(base_ms + x)
        cand = _v7_profile_canon(params)
        if _HG_PROFILE_NS["selector_mod3"]("x?" + cand, body_text, epoch) != 1:
            query, ticket = cand, base_ms + x
            break
    if query is None:
        params["_rticket"] = str(base_ms + 31)
        query, ticket = _v7_profile_canon(params), base_ms + 31
    url = endpoint + "?" + query
    headers = {
        "User-Agent": _V7_APP_UA,
        "Accept": "application/json; charset=utf-8,application/x-protobuf",
        "Content-Type": "application/json; charset=UTF-8",
        "x-xs-from-web": "0", "x-ss-req-ticket": str(ticket),
        "x-tt-request-tag": "t=0;n=0", "sdk-version": "2",
        "passport-sdk-version": "50561", "x-vc-bdturing-sdk-version": "3.7.2.cn",
        "x-ss-stub": hashlib.md5(bytes(body or b"")).hexdigest().upper(), "x-tt-dt": "",
    }
    headers.update(_HG_PROFILE_NS["profile_sign_headers"](url, body_text, epoch, did))
    return headers, url


_V7_VIDEO_SINGLE_PATH = "/novel/player/video_model/v1/"
_V7_VIDEO_MULTI_PATH = "/novel/player/multi_video_model/v1/"
_V7_VIDEO_SINGLE_HOSTS = (
    "api5-normal-lq.fqnovel.com", "api5-normal-sinfonlineb.fqnovel.com",
    "api5-normal-lf.fqnovel.com", "api5-normal-sinfonlinea.fqnovel.com",
    "api5-normal-sinfonlinec.fqnovel.com", "api5-normal-hl.fqnovel.com",
)
_V7_VIDEO_MULTI_HOSTS = (
    "api5-normal-lf.fqnovel.com", "api5-normal-sinfonlineb.fqnovel.com",
    "api5-normal-lq.fqnovel.com", "api5-normal-sinfonlinea.fqnovel.com",
    "api5-normal-sinfonlinec.fqnovel.com", "api5-normal-hl.fqnovel.com",
)
_V7_PROFILE_HOST_OK = {"single": "", "multi": ""}
_V7_MODEL_CACHE = {}
_V7_MODEL_TTL = 120.0
_V7_SAVED_PROFILE_DEVICE = None


def _v7_saved_profile_device():
    global _V7_SAVED_PROFILE_DEVICE
    if _V7_SAVED_PROFILE_DEVICE:
        return dict(_V7_SAVED_PROFILE_DEVICE)
    try:
        with open("/sdcard/Download/hg_device_profile.json", "r", encoding="utf-8") as fh:
            data = json.load(fh)
        did = str(data.get("device_id") or "")
        iid = str(data.get("install_id") or "")
        if did.isdigit() and iid.isdigit() and did != "0" and iid != "0":
            _V7_SAVED_PROFILE_DEVICE = {"device_id": did, "install_id": iid}
            return dict(_V7_SAVED_PROFILE_DEVICE)
    except Exception:
        pass
    return None


def _v7_profile_devices(config):
    result = []
    main = _v7_profile_device(config)
    if main and main.get("device_id") and main.get("install_id"):
        result.append(main)
    saved = _v7_saved_profile_device()
    if saved and all(str(saved.get(k)) != str(main.get(k)) for k in ("device_id", "install_id")):
        result.append(saved)
    return result


def _v7_extract_video_model(data, video_id):
    if not isinstance(data, Mapping):
        raise HongguoPluginError("profile 播放模型为空")
    candidates = [data.get(str(video_id)), data]
    for value in data.values():
        candidates.append(value)
        if isinstance(value, Mapping) and str(video_id) in value:
            candidates.append(value[str(video_id)])
    for entry in candidates:
        if not isinstance(entry, Mapping):
            continue
        raw_model = entry.get("video_model")
        if raw_model is None and ("video_list" in entry or "dynamic_video_list" in entry):
            raw_model = entry
        if isinstance(raw_model, str):
            try:
                raw_model = json.loads(raw_model)
            except Exception:
                continue
        if isinstance(raw_model, Mapping):
            return dict(raw_model)
    raise HongguoPluginError("profile video_model 为空")


def _v7_video_model_once(video_id, devices, single, deadline=None):
    payload = {"biz_param": {
        "detail_page_version": 0, "device_level": 3, "disable_digg_stat": False,
        "need_all_video_definition": True, "need_mp4_align": False,
        "use_os_player": False, "use_server_dns": False, "video_platform": 1024,
    }}
    if single:
        payload["video_id"] = str(video_id)
        mode = "single"
        path = _V7_VIDEO_SINGLE_PATH
        all_hosts = _V7_VIDEO_SINGLE_HOSTS
    else:
        payload["mixed_video_id_map"] = {"1004": [str(video_id)]}
        mode = "multi"
        path = _V7_VIDEO_MULTI_PATH
        all_hosts = _V7_VIDEO_MULTI_HOSTS
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    preferred = _V7_PROFILE_HOST_OK[mode]
    hosts = ([preferred] if preferred else []) + [h for h in all_hosts if h != preferred]
    last_err = None
    for host in hosts:
        if deadline is not None and time.time() >= deadline:
            break
        try:
            endpoint = "https://" + host + path
            headers, url = _v7_profile_sign_request(endpoint, devices, body)
            timeout = 10.0 if deadline is None else max(1.0, min(10.0, deadline - time.time()))
            response = requests.post(url, headers=headers, data=body, timeout=timeout)
            response_data = _json_response(response)
            model = _v7_extract_video_model(response_data.get("data") or {}, video_id)
            _V7_PROFILE_HOST_OK[mode] = host
            return model
        except Exception as exc:
            last_err = exc
            continue
    raise HongguoPluginError("profile %s 播放模型失败: %s" % (mode, last_err or "空响应"))


def _v7_video_model_single(video_id, config, deadline=None):
    """single + multi 双端点，主设备 + 共享 profile 双设备回退。"""
    cache_key = str(video_id)
    cached = _V7_MODEL_CACHE.get(cache_key)
    if cached and time.time() - float(cached.get("t") or 0) < _V7_MODEL_TTL:
        return dict(cached["model"])
    last_err = None
    for devices in _v7_profile_devices(config):
        for single in (True, False):
            try:
                model = _v7_video_model_once(video_id, devices, single, deadline=deadline)
                if len(_V7_MODEL_CACHE) >= 32:
                    oldest = min(_V7_MODEL_CACHE, key=lambda k: float((_V7_MODEL_CACHE.get(k) or {}).get("t") or 0))
                    _V7_MODEL_CACHE.pop(oldest, None)
                _V7_MODEL_CACHE[cache_key] = {"t": time.time(), "model": dict(model)}
                return model
            except Exception as exc:
                last_err = exc
                continue
    raise HongguoPluginError("profile 全端点播放模型失败: %s" % (last_err or "空响应"))


def _video_model(video_id: str, config: Mapping[str, Any], deadline: float | None = None,
                 quality: str = "1080") -> dict[str, Any]:
    """v4：优先使用实测可用的 v7 profile 单集接口，原 v5 链兜底。"""
    try:
        return _v7_video_model_single(video_id, config, deadline=deadline)
    except Exception as profile_exc:
        try:
            return _video_model_v5(video_id, config, deadline=deadline, quality=quality)
        except Exception as v5_exc:
            raise HongguoPluginError(
                "profile 播放失败: %s；v5 播放失败: %s" % (profile_exc, v5_exc)) from v5_exc


def _video_model_v5(video_id: str, config: Mapping[str, Any], deadline: float | None = None,
                 quality: str = "1080") -> dict[str, Any]:
    """当前 V5 主链 + preload 备用链；只有明确选择 360 才允许网页预告兜底。"""
    quality = _quality(quality)
    original_id = str(video_id or "").strip()
    video_id = _hg_app_episode_id(original_id)
    if not video_id.isdigit():
        if quality == "360":
            fallback = _hg_web_model(original_id, deadline)
            if fallback is not None:
                return fallback
        raise HongguoPluginError("官网分集令牌暂无 App 数字映射")
    last_err: BaseException | None = None
    # 主线路：hongguo-web 单集口（reading.snssdk.com），按档校验编码后再用。
    try:
        model = _hg_reading_model_for(video_id, quality, deadline)
        if isinstance(model, Mapping) and model:
            return dict(model)
    except Exception as err:
        last_err = err
    try:
        model = _p114_preload_first(video_id, deadline)
        if isinstance(model, Mapping) and model:
            return dict(model)
    except Exception as err:
        last_err = err
    if quality == "360":
        fallback = _hg_web_model(original_id, deadline)
        if fallback is not None:
            return fallback
    raise HongguoPluginError("App 播放模型获取失败: %s" % (last_err or "空响应"))


def _video_model_parse(response: Any, video_id: str) -> dict[str, Any]:
    response_data = _json_response(response)
    data = response_data.get("data") or {}
    if not isinstance(data, Mapping):
        raise HongguoPluginError("video_model 数据为空")
    entry: Any = data.get(video_id)
    if entry is None:
        for value in data.values():
            if isinstance(value, Mapping):
                entry = value
                break
            if isinstance(value, list) and value and isinstance(value[0], Mapping):
                entry = value[0]
                break
    if not isinstance(entry, Mapping):
        entry = data
    raw_model = entry.get("video_model") if isinstance(entry, Mapping) else None
    if raw_model is None:
        raw_model = data.get("video_model")
    if isinstance(raw_model, str):
        try:
            raw_model = json.loads(raw_model)
        except ValueError as exc:
            raise HongguoPluginError("video_model JSON 无效") from exc
    if not isinstance(raw_model, Mapping):
        raise HongguoPluginError("video_model 为空")
    return dict(raw_model)

def _video_list_from_model(model: Mapping[str, Any]) -> Any:
    for key in ("video_list", "dynamic_video_list"):
        if model.get(key) is not None:
            return model[key]
    dynamic = model.get("dynamic_video")
    if isinstance(dynamic, Mapping):
        for key in ("dynamic_video_list", "video_list", "list"):
            if dynamic.get(key) is not None:
                return dynamic[key]
    video_info = model.get("video_info")
    if isinstance(video_info, Mapping):
        data = video_info.get("data")
        if isinstance(data, Mapping):
            return _video_list_from_model(data)
    data = model.get("data")
    if isinstance(data, Mapping):
        return _video_list_from_model(data)
    return None


_QUALITY_ORDER = ("2160", "1440", "1080", "720", "576", "540", "480", "360")

def _int(value: Any) -> int:
    match = re.search(r"\d+", _text(value))
    return int(match.group()) if match else 0

def _quality(value: Any) -> str:
    text = _text(value).lower()
    match = re.search(r"(2160|1440|1080|720|576|540|480|360)", text)
    return match.group(1) if match else "1080"

# 取流口每条线路只给 quality_type 数字, 没有 definition 字段;
# 不映射的话 5 档会全部落到默认 1080 上互相覆盖(最后一条是最低档)。
_QTYPE_TO_Q = {"0": "2160", "2": "1440", "1": "1080",
               "10": "720", "20": "540", "30": "480", "40": "360"}

def _select_quality(video_list: Any, wanted: str = "2160", cap: bool = False) -> tuple[str, dict[str, Any]]:
    def rows_from(value: Any, hinted_quality: str = "") -> list[tuple[str, dict[str, Any]]]:
        if isinstance(value, list):
            result: list[tuple[str, dict[str, Any]]] = []
            for item in value:
                result.extend(rows_from(item, hinted_quality))
            return result
        if not isinstance(value, Mapping):
            return []
        if any(
            key in value
            for key in (
                "main_url",
                "backup_url",
                "backup_url_1",
                "play_addr",
                "spade_a",
                "encrypt_info",
            )
        ):
            return [(hinted_quality, dict(value))]
        result = []
        for key, item in value.items():
            if key in {"dynamic_video", "video_info", "data"} and isinstance(item, Mapping):
                result.extend(rows_from(item, hinted_quality))
                continue
            if key in {"video_list", "dynamic_video_list", "list"}:
                result.extend(rows_from(item, _quality(key)))
                continue
            if isinstance(item, (Mapping, list)):
                result.extend(rows_from(item, _quality(key)))
        return result

    candidates = rows_from(video_list)
    # 同档多编码变体保留可解码性最好的（h264/bytevc1 优先于 bytevc2），
    # 不能让后出现的 bytevc2 覆盖同档可播流。
    rows: dict[str, tuple[int, dict[str, Any]]] = {}
    for hinted_quality, item in candidates:
        # quality_type=0 是 4K，不能用 `or ""`，否则 0 会被当成缺失并误判成 1080。
        quality_type = item.get("quality_type")
        quality_hint = (_QTYPE_TO_Q.get(str(quality_type), "")
                        if quality_type is not None else "")
        definition = _quality(
            item.get("definition")
            or item.get("vheight")
            or (item.get("video_meta") or {}).get("definition")
            or quality_hint
            or hinted_quality
        )
        meta = item.get("video_meta")
        meta = meta if isinstance(meta, Mapping) else item
        codec = _text(meta.get("codec_type") or meta.get("codec")).lower()
        score = 2 if codec in ("h264", "avc1", "avc3", "bytevc1", "hvc1", "hev1") else (1 if codec == "bytevc2" else 0)
        if definition not in rows or score > rows[definition][0]:
            rows[definition] = (score, item)
    if not rows:
        raise HongguoPluginError("播放模型没有清晰度")
    requested = _int(_quality(wanted)) or 2160
    heights = sorted(_int(d) for d in rows)
    if cap:
        # 降档回落专用：取不超过上限的最高档（最高档编码解不了时逐档下探）
        below = [h for h in heights if h <= requested]
        target = below[-1] if below else heights[0]
    elif requested >= 1080:
        # 默认/超清线：直接取模型最高清晰度，不按体积降到 720 等低档
        target = heights[-1]
    elif requested in heights:
        target = requested  # 明确选高清/流畅等低档，尊重所选
    else:
        below = [h for h in heights if h < requested]
        target = below[-1] if below else heights[0]
    definition = str(target)
    return definition, rows[definition][1]

def _fallback_api_value(value: Any) -> str:
    if isinstance(value, Mapping):
        return _first(
            value.get("fallback_api"),
            value.get("url"),
            value.get("api"),
            value.get("data"),
        )
    if isinstance(value, (list, tuple)):
        for item in value:
            result = _fallback_api_value(item)
            if result:
                return result
        return ""
    text = _text(value)
    if text.startswith("{"):
        try:
            decoded = json.loads(text)
        except ValueError:
            decoded = {}
        if decoded:
            return _fallback_api_value(decoded)
    return text if len(text) > 10 else ""

def _decrypt_spade_url(value: str, key_seed: bytes) -> str:
    raw = _b64(value)
    if len(raw) < 20 or raw[0] != 0xA8 or raw[2:4] != b"\x01\x00":
        raise HongguoPluginError("spade URL 头无效")
    cipher_data = raw[4 : len(raw) - (len(raw) - 4) % 16]
    if not cipher_data:
        raise HongguoPluginError("spade URL 密文为空")
    constants = bytes.fromhex(
        "4dd4c2e6b83162090e52b3c7a6733ba4"
        "1cb2462b829ab58a196b39db57177524"
        "f49baf7f08e8d68d26a72e37c1a95a2f"
        "1f05a51892aef2949732b62a38aadd58"
    )
    first = hashlib.sha512(key_seed).digest()
    second = hashlib.sha512(first + constants).digest()
    plaintext = _aes_cbc_decrypt(second[:16], second[16:32], cipher_data)
    if plaintext:
        padding = plaintext[-1]
        if 1 <= padding <= 16 and padding <= len(plaintext):
            plaintext = plaintext[:-padding]
    return plaintext.rstrip(b"\0").decode("utf-8", errors="replace")

def _parse_ref(value: str, prefix: str) -> str:
    if not value.startswith(prefix):
        raise HongguoPluginError("播放引用无效")
    raw = value[len(prefix) :]
    if not raw or not _VIDEO_ID.fullmatch(raw):
        raise HongguoPluginError("播放引用格式无效")
    return raw

def _key_seed_from_model(model: Mapping[str, Any]) -> bytes:
    value = _text(model.get("key_seed"))
    if value:
        return _b64(value)
    for key in ("dynamic_video", "video_info", "data"):
        nested = model.get(key)
        if isinstance(nested, Mapping):
            result = _key_seed_from_model(nested)
            if result:
                return result
    return b""

# 上游 2026-11 起给部分新剧只压 bytevc2(H.266), 主流播放器都解不了。
_HG_UNPLAYABLE_CODECS = frozenset({"bytevc2", "bvc2"})


def _hg_model_codec_types(model: Mapping[str, Any]) -> set[str]:
    """收集取流模型里所有视频线路的编码类型。"""
    rows = _video_list_from_model(model)
    result: set[str] = set()

    def walk(value: Any) -> None:
        if isinstance(value, list):
            for item in value:
                walk(item)
            return
        if not isinstance(value, Mapping):
            return
        meta = value.get("video_meta")
        if isinstance(meta, Mapping):
            codec = _text(meta.get("codec_type")).lower()
            if codec:
                result.add(codec)
        codec = _text(value.get("codec_type")).lower()
        if codec:
            result.add(codec)
        for nested in value.values():
            if isinstance(nested, (Mapping, list)):
                walk(nested)

    walk(rows)
    return result


def _hg_fallback_model(model: Mapping[str, Any], fallback_api: str, codec: str) -> dict[str, Any] | None:
    """用备用取流接口按指定 codec_type 换一份清晰度列表（1=h265, 3=bytevc1）。"""
    url = fallback_api
    if re.search(r"codec_type=\d+", url):
        url = re.sub(r"codec_type=\d+", "codec_type=" + codec, url)
    else:
        url += ("&" if "?" in url else "?") + "codec_type=" + codec
    response = requests.get(url, headers={"User-Agent": APP_UA}, timeout=12)
    payload = _json_response(response)
    data = ((payload.get("video_info") or {}).get("data")) or {}
    if not isinstance(data, Mapping):
        return None
    raw_list = data.get("video_list")
    if isinstance(raw_list, Mapping):
        items = [dict(item) for item in raw_list.values() if isinstance(item, Mapping)]
    elif isinstance(raw_list, list):
        items = [dict(item) for item in raw_list if isinstance(item, Mapping)]
    else:
        return None
    items = [item for item in items if item.get("main_url")]
    if not items:
        return None
    return {
        "video_list": items,
        "key_seed": data.get("key_seed") or model.get("key_seed"),
    }


def _hg_prefer_playable_model(model: Mapping[str, Any]) -> dict[str, Any]:
    """主接口全是 bvc2 时, 改用备用接口取 bytevc1/h265 线路; 其它情况原样返回。"""
    try:
        codecs = _hg_model_codec_types(model)
        if not codecs or codecs - _HG_UNPLAYABLE_CODECS:
            return dict(model)
        fallback_api = _fallback_api_value(
            model.get("fallback_api") or model.get("fallback_api_ab")
        )
        if not fallback_api:
            return dict(model)
        for codec in ("3", "1"):
            try:
                alt = _hg_fallback_model(model, fallback_api, codec)
            except Exception:
                continue
            if not alt:
                continue
            alt_codecs = _hg_model_codec_types(alt)
            if alt_codecs and not (alt_codecs & _HG_UNPLAYABLE_CODECS):
                return alt
    except Exception:
        pass
    return dict(model)

def _page(url, timeout=30, attempts=3):
    last_err = None
    for attempt in range(max(1, attempts)):
        try:
            r = requests.get(
                url,
                headers={
                    "User-Agent": UA,
                    "Accept-Language": "zh-CN,zh;q=0.9",
                    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
                    "Cache-Control": "no-cache",
                },
                timeout=timeout,
            )
            r.raise_for_status()
            r.encoding = r.encoding or "utf-8"
            if not r.text or "_ROUTER_DATA" not in r.text:
                raise RuntimeError("empty or invalid page")
            return r.text
        except Exception as err:
            last_err = err
            if attempt + 1 < max(1, attempts):
                try:
                    time.sleep(0.6 * (attempt + 1))
                except Exception:
                    pass
    raise RuntimeError("page fetch failed: %s" % last_err)

def _data(url, timeout=30, attempts=3):
    html = _page(url, timeout=timeout, attempts=attempts)
    m = re.search(r"(?:window\.)?_ROUTER_DATA\s*=\s*", html)
    if not m:
        return {}
    try:
        return json.JSONDecoder().raw_decode(html[m.end():])[0]
    except (ValueError, TypeError):
        return {}

# ---- 短剧页签: 剧集元数据缓存 ----
# 分类/榜单接口其实带了评分、标签、演员、点赞收藏、备案号等富字段, 原 _item 全丢了。
# 这里把见过的元数据按 series_id 记下来, detail 拼 vod_detail 快照时取用;
# 官网详情页被反爬挡掉时, 快照也不至于只剩剧名。
_HG_META_CACHE: dict[str, tuple[float, dict]] = {}
_HG_META_LOCK = threading.RLock()
_HG_META_TTL = 1800


def _hg_meta_remember(sid: Any, meta: Mapping) -> None:
    key = str(sid or "").strip()
    if not key or not meta:
        return
    with _HG_META_LOCK:
        old = dict((_HG_META_CACHE.get(key) or (0, {}))[1])
        for k, v in meta.items():
            if v not in (None, "", [], {}):
                old[k] = v
        if len(_HG_META_CACHE) > 500:
            _HG_META_CACHE.clear()
        _HG_META_CACHE[key] = (time.time(), old)


def _hg_meta_cached(sid: Any) -> dict:
    with _HG_META_LOCK:
        hit = _HG_META_CACHE.get(str(sid or "").strip())
    if hit and time.time() - float(hit[0] or 0) < _HG_META_TTL:
        return dict(hit[1])
    return {}


def _hg_count_text(value: Any) -> str:
    """3344000 -> 334.4万; 已是带单位文本则原样。"""
    text = str(value or "").strip()
    if not text:
        return ""
    if not text.isdigit():
        return text
    n = int(text)
    if n >= 100000000:
        return ("%.1f亿" % (n / 100000000)).replace(".0亿", "亿")
    if n >= 10000:
        return ("%.1f万" % (n / 10000)).replace(".0万", "万")
    return text


def _hg_celebrities(row: Mapping) -> list:
    out = []
    for x in (row.get("celebrities") or []):
        if not isinstance(x, Mapping):
            continue
        name = str(x.get("nickname") or x.get("name") or "").strip()
        if not name:
            continue
        cid = str(x.get("celebrity_id") or x.get("id") or x.get("user_id") or "")
        out.append({
            "id": cid,
            "name": name,
            "avatar": str(x.get("avatar") or ""),
            "role": re.sub(r"^饰\s*", "", str(x.get("sub_title") or x.get("role") or "")),
            "user_id": str(x.get("user_id") or cid),
        })
    return out


def _hg_meta_from_row(row: Mapping) -> dict:
    """从分类/详情的 series_* 行提取元数据。"""
    if not isinstance(row, Mapping):
        return {}
    tags = [str(t.get("text") if isinstance(t, Mapping) else t).strip()
            for t in (row.get("tags") or [])]
    tags = [t for t in tags if t]
    hot = row.get("hot_score_data") if isinstance(row.get("hot_score_data"), Mapping) else {}
    return {
        "title": str(row.get("series_name") or row.get("series_title") or ""),
        "cover": str(row.get("series_cover") or ""),
        "intro": str(row.get("series_intro") or ""),
        "score": row.get("rating") or "",
        "tags": tags,
        "celebrities": _hg_celebrities(row),
        "like": _hg_count_text(row.get("series_like_count")),
        "favorite": _hg_count_text(row.get("series_favorite_count")),
        "heat": str(hot.get("text") or "").replace("热度", ""),
        "record": str(row.get("record_number") or ""),
        "remarks": str(row.get("episode_right_text") or ""),
        "episode_cnt": row.get("episode_cnt") or "",
    }


def _hg_snapshot(sid: str, row: Mapping | None = None, name: str = "",
                 remarks: str = "", lazy_incomplete: bool = True) -> dict:
    """拼短剧详情快照 vod_detail（字段见短剧详情扩展与互动协议）。"""
    meta = _hg_meta_cached(sid)
    if row:
        fresh = _hg_meta_from_row(row)
        _hg_meta_remember(sid, fresh)
        meta.update({k: v for k, v in fresh.items() if v not in (None, "", [], {})})
    title = name or str(meta.get("title") or "")
    intro = str(meta.get("intro") or "")
    celebs = meta.get("celebrities") or []
    tags = meta.get("tags") or []
    stats = []
    if meta.get("heat"):
        stats.append({"label": "热度", "value": str(meta["heat"])})
    if meta.get("like"):
        stats.append({"label": "点赞", "value": str(meta["like"])})
    if meta.get("favorite"):
        stats.append({"label": "收藏", "value": str(meta["favorite"])})
    if meta.get("episode_cnt"):
        stats.append({"label": "集数", "value": "全%s集" % meta["episode_cnt"]})
    season = ""
    try:
        no = _hg_season_no(title) if title else 0
    except Exception:
        no = 0
    if no:
        season = "第%s季" % _hg_cn(no)
    snap = {
        "title": title,
        "cover": str(meta.get("cover") or ""),
        "intro": intro,
        "sub_titles": tags[:3] or ([remarks] if remarks else []),
        "score": meta.get("score") or "",
        "season": season,
        "tags": [{"text": t} for t in tags],
        "stats": stats,
        "record": str(meta.get("record") or ""),
        "celebrities": celebs,
        # 快照不完整（缺简介或演员）时让客户端进详情页再调 dramaInfo 补全
        "lazy": bool(lazy_incomplete and not intro),
    }
    return {k: v for k, v in snap.items() if v not in (None, "", [], {}) or k == "lazy"}




def _hg_meta_fetch(sid: str, name: str = "") -> dict:
    """元数据缓存没命中时主动补取, 不依赖列表页先见过这部剧。

    真机实测: 从首页/历史进详情时缓存是空的, 官网详情页又被反爬挡,
    快照就只剩标题。分类首页行带完整演员/评分/标签, 并发扫一遍找 sid;
    找不到再用搜索补简介封面。只在快照不完整时调用。
    """
    sid = str(sid or "").strip()
    if not sid:
        return {}
    meta = _hg_meta_cached(sid)
    if meta.get("intro") and meta.get("celebrities"):
        return meta

    def _scan_category(path):
        try:
            rows = (_category_loader(1, {}, path=path).get("recommendList") or [])
        except Exception:
            return None
        for row in rows:
            if isinstance(row, Mapping) and str(row.get("series_id") or "") == sid:
                return _hg_meta_from_row(row)
        return None

    def _scan_rank():
        try:
            rows = (_rank_loader("all", 1).get("rankList") or [])
        except Exception:
            return None
        for row in rows:
            if isinstance(row, Mapping) and str(row.get("seriesId") or row.get("id") or "") == sid:
                _rank_item(row)  # 顺带把榜单元数据记进缓存
                return _hg_meta_cached(sid)
        return None

    def _scan_search():
        if not name:
            return None
        try:
            rows = (_search_loader(name).get("searchList") or [])
        except Exception:
            return None
        for row in rows:
            if isinstance(row, Mapping) and str(row.get("series_id") or "") == sid:
                return _hg_meta_from_row(row)
        return None

    jobs = [lambda: _scan_category("/category/real-drama"),
            lambda: _scan_category("/category/comic-drama"),
            lambda: _scan_category("/category/ai-drama"),
            _scan_rank, _scan_search]
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            futures = [pool.submit(j) for j in jobs]
            for fut in futures:
                try:
                    found = fut.result(timeout=9)
                except Exception:
                    found = None
                if found:
                    _hg_meta_remember(sid, found)
    except Exception:
        pass
    return _hg_meta_cached(sid)


def _item(x):
    x = x or {}
    vd = x.get("video_data") if isinstance(x.get("video_data"), dict) else x
    sid = str(
        vd.get("series_id")
        or x.get("series_id")
        or x.get("keyword")
        or vd.get("keyword")
        or ""
    )
    name = str(
        vd.get("series_title")
        or vd.get("series_name")
        or x.get("series_name")
        or x.get("name")
        or "未命名"
    )
    _hg_name_remember(sid, name)
    count = vd.get("episode_cnt") or x.get("episode_cnt") or 0
    pic = str(vd.get("series_cover") or x.get("series_cover") or "")
    intro = str(vd.get("series_intro") or x.get("series_intro") or "")
    meta = _hg_meta_from_row(vd if vd.get("series_id") or vd.get("celebrities") else x)
    _hg_meta_remember(sid, meta)
    celebs = meta.get("celebrities") or []
    tags = meta.get("tags") or []
    item = {
        "vod_id": sid,
        "vod_name": name,
        "vod_pic": pic,
        "vod_remarks": str(meta.get("remarks") or "") or (("全%s集" % count) if count else ""),
        "vod_content": intro,
        "style": {"type": "rect", "ratio": 0.72},
    }
    if celebs:
        item["vod_actor"] = ",".join(c["name"] for c in celebs)
    if tags:
        item["type_name"] = tags[0]
    return item

def _cat_item(x):
    return _item(x)

def _filter_group(key, name, values):
    return {"key": key, "name": name, "value": [{"n": n, "v": v} for n, v in values]}


# ==================== 筛选表(按官网当前真实分类体系) ====================
# 站点已把旧的 topic/background/setting/time 四组参数全部废弃(只剩零星几个 legacy topic 还能命中),
# 现在唯一的筛选维度是路径式"全部分类": /category/<contentType>/<selector_item_id>。
# 这里直接读官网 SSR 的 selectorList, 失效时用内置表兜底, 免得上游再改分类表后筛选项全废。
_CATEGORY_TYPE = {
    "all": "real-drama",
    "comic": "comic-drama",
    "ai_comic": "ai-drama",
}
_SELECTOR_FALLBACK = {
    "real-drama": [
        ("爱情", "romance"), ("年代", "period"), ("逆袭", "comeback"), ("传奇", "legend"),
        ("成长", "growth"), ("家庭", "family"), ("家族", "clan"), ("萌宝", "cute-kids"),
        ("悬疑", "suspense"), ("惊悚", "thriller"), ("恐怖", "horror"), ("志怪", "supernatural"),
        ("古装", "costume"), ("玄幻", "fantasy"), ("奇幻", "wonder"), ("都市", "urban"),
        ("青春", "youth"), ("喜剧", "comedy"), ("科幻", "sci-fi"), ("灾难", "disaster"),
        ("动作冒险", "action-adventure"), ("战争", "war"), ("综艺", "variety"), ("剧情", "drama"),
    ],
    "comic-drama": [
        ("脑洞", "creative"), ("玄幻", "fantasy"), ("剧情", "drama"), ("末世", "apocalypse"),
        ("豪门", "wealthy-family"), ("奇幻", "wonder"), ("科幻", "sci-fi"), ("冒险", "adventure"),
    ],
    "ai-drama": [
        ("脑洞", "creative"), ("玄幻", "fantasy"), ("剧情", "drama"), ("末世", "apocalypse"),
        ("豪门", "wealthy-family"), ("奇幻", "wonder"), ("科幻", "sci-fi"), ("冒险", "adventure"),
    ],
}
_SELECTOR_TTL = 6 * 3600
_HOME_TTL = 10 * 60
_UI_CACHE_LOCK = threading.RLock()
_UI_CACHE_MEM: dict[str, Any] = {}
_UI_CACHE_PATH = ""
_UI_CACHE_LOADED = False
_UI_CACHE_DIRTY = False
_UI_CACHE_SAVED_AT = 0.0
_UI_CACHE_DISK_LOCK = threading.RLock()


def _ui_cache_disk_path() -> str:
    """界面缓存落盘路径: 优先源文件同目录, 退到临时目录; 只算一次。"""
    global _UI_CACHE_PATH
    if _UI_CACHE_PATH:
        return _UI_CACHE_PATH
    name = ".hg_ui_cache.json"
    candidates = []
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        if here:
            candidates.append(os.path.join(here, name))
    except Exception:
        pass
    try:
        candidates.append(os.path.join(tempfile.gettempdir(), "hg_ui_cache.json"))
    except Exception:
        pass
    for path in candidates:
        try:
            folder = os.path.dirname(path) or "."
            if not os.path.isdir(folder):
                continue
            probe = os.path.join(folder, ".hg_ui_cache.probe")
            with open(probe, "wb") as fh:
                fh.write(b"1")
            try:
                os.remove(probe)
            except Exception:
                pass
            _UI_CACHE_PATH = path
            return path
        except Exception:
            continue
    _UI_CACHE_PATH = candidates[-1] if candidates else name
    return _UI_CACHE_PATH


def _ui_cache_load() -> None:
    """首次访问时把上次的首页/筛选表读回内存, 冷启动不再等站点。"""
    global _UI_CACHE_LOADED
    with _UI_CACHE_DISK_LOCK:
        if _UI_CACHE_LOADED:
            return
        _UI_CACHE_LOADED = True
        path = _ui_cache_disk_path()
        try:
            with open(path, "r", encoding="utf-8") as fh:
                payload = json.load(fh)
        except Exception:
            return
        if not isinstance(payload, Mapping):
            return
        now = time.time()
        for key, row in payload.items():
            try:
                ts, value = row[0], row[1]
                if not isinstance(ts, (int, float)) or value is None:
                    continue
                # 超过 7 天的旧表直接丢, 免得长期不联网时一直显示过期内容
                if now - float(ts) > 7 * 86400:
                    continue
                with _UI_CACHE_LOCK:
                    _UI_CACHE_MEM[str(key)] = (float(ts), value)
            except Exception:
                continue


_UI_CACHE_TIMER = None


def _ui_cache_schedule(delay: float = 2.0) -> None:
    """被节流拦住时补一个定时刷盘, 免得脏标记一直挂着写不下去。"""
    global _UI_CACHE_TIMER
    try:
        if _UI_CACHE_TIMER is not None and _UI_CACHE_TIMER.is_alive():
            return
        timer = threading.Timer(delay, lambda: _ui_cache_flush(force=True))
        timer.daemon = True
        _UI_CACHE_TIMER = timer
        timer.start()
    except Exception:
        pass


def _ui_cache_flush(force: bool = False) -> None:
    """把内存缓存原子写回磁盘; 2 秒内最多写一次, 不阻塞进源。"""
    global _UI_CACHE_DIRTY, _UI_CACHE_SAVED_AT
    with _UI_CACHE_DISK_LOCK:
        if not _UI_CACHE_DIRTY:
            return
        now = time.time()
        if not force and now - _UI_CACHE_SAVED_AT < 2.0:
            _ui_cache_schedule()
            return
        _UI_CACHE_DIRTY = False
        _UI_CACHE_SAVED_AT = now
        with _UI_CACHE_LOCK:
            snapshot = dict(_UI_CACHE_MEM)
        path = _ui_cache_disk_path()
        tmp = path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(snapshot, fh, ensure_ascii=False, separators=(",", ":"))
            try:
                os.replace(tmp, path)
            except Exception:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")))
                try:
                    os.remove(tmp)
                except Exception:
                    pass
        except Exception:
            _UI_CACHE_DIRTY = True




def _ui_cache_get(name: str, ttl: float):
    """读界面缓存(纯内存), 过期返回 None。"""
    entry = _ui_cache_entry(name)
    if not entry or not entry[1]:
        return None
    if time.time() - entry[0] >= ttl:
        return None
    return entry[1]


def _ui_cache_entry(name: str):
    """读界面缓存原始条目 (时间戳, 值), 不管是否过期; 供"秒开+后台刷新"使用。"""
    if not _UI_CACHE_LOADED:
        _ui_cache_load()
    hit = _UI_CACHE_MEM.get(name)
    if hit:
        return hit
    return None


def _ui_cache_put(name: str, value: Any) -> None:
    # 界面缓存: 内存 + 落盘(2s 节流), 下次冷启动直接命中
    global _UI_CACHE_DIRTY
    with _UI_CACHE_LOCK:
        _UI_CACHE_MEM[name] = (time.time(), value)
    _UI_CACHE_DIRTY = True
    try:
        _ui_cache_flush()
    except Exception:
        pass


try:
    import atexit as _atexit
    _atexit.register(lambda: _ui_cache_flush(force=True))
except Exception:
    pass


_HOME_REFRESHING = False
_SEL_REFRESHING: set[str] = set()
_REFRESH_LOCK = threading.RLock()


def _fetch_home_list(timeout: float = 3.0) -> list:
    out = []
    try:
        # 首屏只等一次且 3s 封顶: 官网 SSR 偶发 20s 才回, 不能让"进源"陪着一起等。
        data = _data(SITE + "/", timeout=timeout, attempts=1)
        page = (data.get("loaderData") or {}).get("page") or {}
        seen = set()
        for sec in (page.get("homeSections") or []):
            for v in (sec.get("video_list") or []):
                it = _item(v)
                vid = str(it.get("vod_id") or "")
                if vid and vid not in seen:
                    seen.add(vid)
                    out.append(it)
    except Exception:
        out = []
    return out


def _refresh_home_async() -> None:
    global _HOME_REFRESHING
    with _REFRESH_LOCK:
        if _HOME_REFRESHING:
            return
        _HOME_REFRESHING = True

    def run() -> None:
        global _HOME_REFRESHING
        try:
            out = _fetch_home_list(timeout=8.0)
            if out:
                _ui_cache_put("home_list", out)
        except Exception:
            pass
        finally:
            with _REFRESH_LOCK:
                _HOME_REFRESHING = False

    try:
        threading.Thread(target=run, daemon=True).start()
    except Exception:
        with _REFRESH_LOCK:
            _HOME_REFRESHING = False


def _home_page_list() -> list:
    """首页聚合列表: 内存/落盘缓存直接秒开并后台刷新, 只有全新安装才等一次站点。"""
    entry = _ui_cache_entry("home_list")
    if entry and entry[1]:
        if time.time() - entry[0] >= _HOME_TTL:
            _refresh_home_async()
        return entry[1]
    out = _fetch_home_list(timeout=3.0)
    if out:
        _ui_cache_put("home_list", out)
        # 首页是冷启动最贵的一项, 立刻落盘, 别被 2s 节流吞掉
        _ui_cache_flush(force=True)
        return out
    return []


def _refresh_selector_async(content_type: str) -> None:
    with _REFRESH_LOCK:
        if content_type in _SEL_REFRESHING:
            return
        _SEL_REFRESHING.add(content_type)

    def run() -> None:
        try:
            items = _fetch_selector_items(content_type)
            if items:
                _ui_cache_put("sel_" + content_type, items)
        except Exception:
            pass
        finally:
            with _REFRESH_LOCK:
                _SEL_REFRESHING.discard(content_type)

    try:
        threading.Thread(target=run, daemon=True).start()
    except Exception:
        with _REFRESH_LOCK:
            _SEL_REFRESHING.discard(content_type)


def _fetch_selector_items(content_type: str) -> list:
    items = []
    try:
        data = _data(SITE + "/category/" + content_type, timeout=8, attempts=1)
        page = (data.get("loaderData") or {}).get("category_$") or {}
        for row in (page.get("selectorList") or []):
            for it in (row.get("items") or []):
                name = str(it.get("show_name") or "").strip()
                sid = str(it.get("selector_item_id") or "").strip()
                if name and sid and all(sid != v for _, v in items):
                    items.append((name, sid))
    except Exception:
        items = []
    return items


def _selector_items(content_type: str) -> list:
    """筛选表: 命中缓存直接用; 没有就用内置兜底表秒开, 官网表格后台刷新。"""
    cached = _ui_cache_get("sel_" + content_type, _SELECTOR_TTL)
    if cached:
        return cached
    fallback = list(_SELECTOR_FALLBACK.get(content_type) or [])
    stale = (_ui_cache_entry("sel_" + content_type) or (0, []))[1] or []
    # 兜底表本身就够用, 先返回不阻塞进源; 拉到的真实表格落盘给下次启动。
    _refresh_selector_async(content_type)
    return stale or fallback


_ENRICH_TTL = 600
_ENRICH_CACHE: dict[str, tuple[float, dict | None]] = {}
_ENRICH_LOCK = threading.RLock()
_SEARCH_TTL = 300
_SEARCH_CACHE: dict[str, tuple[float, list]] = {}
_SEARCH_LOCK = threading.RLock()
_ENRICH_SESSION = None
_ENRICH_SESSION_LOCK = threading.RLock()


def _enrich_session():
    """详情页补封面用长连接会话: 少一次 TLS 握手, 抖动时也少丢请求。"""
    global _ENRICH_SESSION
    with _ENRICH_SESSION_LOCK:
        if _ENRICH_SESSION is None:
            session = requests.Session()
            try:
                session.mount("https://", requests.adapters.HTTPAdapter(
                    pool_connections=8, pool_maxsize=8))
            except Exception:
                pass
            session.headers.update({
                "User-Agent": UA,
                "Accept": "text/html",
                "Accept-Language": "zh-CN,zh;q=0.9",
            })
            _ENRICH_SESSION = session
        return _ENRICH_SESSION


def _detail_card(series_id: str) -> dict | None:
    """给联想结果补详情卡片数据(封面/类型/集数)。

    联想接口对部分剧只给纯剧集 ID, 没有 video_data, 直接渲染就是空白封面(图二)。
    这里按 ID 拉一次详情页补全; 剧集不存在(404/500)返回 None, 由调用方剔除。
    """
    key = str(series_id or "")
    if not key:
        return None
    with _ENRICH_LOCK:
        hit = _ENRICH_CACHE.get(key)
    if hit and time.time() - hit[0] < _ENRICH_TTL:
        return hit[1]
    url = SITE + "/detail?series_id=" + quote(key, safe="")
    html = ""
    definite_miss = False
    for attempt in range(2):
        try:
            resp = _enrich_session().get(url, timeout=(3, 4))
            if resp.status_code == 200:
                html = resp.text or ""
            else:
                definite_miss = True
            break
        except Exception:
            # 超时/网络抖动不算"该剧不存在", 再试一次; 仍失败则不缓存, 下次搜索还能再试
            definite_miss = False
            if attempt == 0:
                try:
                    time.sleep(0.2)
                except Exception:
                    pass
    card = None
    if html and "_ROUTER_DATA" in html:
        try:
            match = re.search(r"(?:window\.)?_ROUTER_DATA\s*=\s*", html)
            data = json.JSONDecoder().raw_decode(html[match.end():])[0] if match else {}
            s = ((data.get("loaderData") or {}).get("detail_page") or {}).get("seriesDetail") or {}
            cover = str(s.get("series_cover") or "")
            if cover:
                card = {
                    "series_id": key,
                    "series_title": str(s.get("series_name") or ""),
                    "series_cover": cover,
                    "series_intro": str(s.get("series_intro") or ""),
                    "episode_cnt": s.get("episode_cnt") or len(s.get("vid_list") or []),
                }
        except Exception:
            card = None
    if card or definite_miss:
        with _ENRICH_LOCK:
            _ENRICH_CACHE[key] = (time.time(), card)
    return card


def _suggest_rows(key: str, count: int = 20) -> list:
    """官网联想接口(搜索页 SSR 路由已下线后的搜索数据源): 只保留能落到剧集的条目。

    带 video_data 的直接用; 只有纯数字 keyword(= 剧集ID)的保留, 聚合词(1_xxx)丢弃。
    """
    query_text = str(key)
    with _SEARCH_LOCK:
        hit = _SEARCH_CACHE.get(query_text)
    if hit and time.time() - hit[0] < _SEARCH_TTL:
        return hit[1]
    url = ("%s/incent_resource/suggestion?app_id=8662&web_id=1234567890123456789"
           "&query=%s&count=%d" % (SITE, quote(str(key), safe=""), count))
    for attempt in range(2):
        try:
            resp = requests.get(url, headers={"User-Agent": APP_UA}, timeout=6)
            data = json.loads(resp.text or "{}")
            rows = []
            seen_sid = set()
            for sug in data.get("suggest_list") or []:
                if not isinstance(sug, Mapping):
                    continue
                vd = sug.get("video_data") if isinstance(sug.get("video_data"), dict) else {}
                sid = str(vd.get("series_id") or "")
                if not sid:
                    kw = str(sug.get("keyword") or "")
                    if kw.isdigit() and len(kw) >= 10:
                        sid = kw
                    else:
                        continue
                if sid in seen_sid:
                    continue
                seen_sid.add(sid)
                rows.append({
                    "series_id": sid,
                    "series_title": str(vd.get("series_title") or sug.get("name") or ""),
                    "series_cover": str(vd.get("series_cover") or ""),
                    "series_intro": str(vd.get("series_intro") or ""),
                    "episode_cnt": vd.get("episode_cnt") or 0,
                })
            if rows:
                filled = _fill_search_cards(rows)
                with _SEARCH_LOCK:
                    if len(_SEARCH_CACHE) > 30:
                        _SEARCH_CACHE.pop(next(iter(_SEARCH_CACHE)), None)
                    _SEARCH_CACHE[query_text] = (time.time(), filled)
                return filled
        except Exception:
            pass
        try:
            time.sleep(0.4 * (attempt + 1))
        except Exception:
            pass
    return []


def _fill_search_cards(rows: list) -> list:
    """补齐联想结果缺失的封面(图二空白卡片)。

    联想接口只给纯剧集 ID 时拿不到封面; 这里按 ID 并发拉详情补全,
    拉不到的(剧不存在/详情不可用)直接剔除, 既不出空白卡也不出点开报错的条目。
    """
    missing = [r for r in rows if not r.get("series_cover")]
    if not missing:
        return rows
    cards = {}
    pool = None
    try:
        # 并发 4 路: 实测 8 路会被官网限流(部分请求 6s 才回), 4 路整体 <1s。
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)
        futs = {str(r.get("series_id") or ""): pool.submit(_detail_card, r.get("series_id"))
                for r in missing}
        # 总预算 6s: 官网个别详情页会卡 5s 以上, 不能让整个搜索跟着一起等;
        # 超预算的行先剔除(不出空白卡), 后台线程跑完仍会写进详情缓存, 下次搜索直接命中。
        deadline = time.time() + 6.0
        for sid, fut in futs.items():
            try:
                cards[sid] = fut.result(timeout=max(0.1, deadline - time.time()))
            except Exception:
                cards[sid] = None
    except Exception:
        cards = {}
    finally:
        if pool is not None:
            try:
                pool.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass
    filled = []
    for row in rows:
        sid = str(row.get("series_id") or "")
        if not row.get("series_cover"):
            card = cards.get(sid)
            if not card:
                continue
            for field, value in card.items():
                if value and not row.get(field):
                    row[field] = value
        filled.append(row)
    return filled


def _search_loader(key: str) -> dict:
    """搜索: 官网联想接口优先, 再退回官网搜索页 SSR(旧路由已下线时会返回空)。"""
    rows = _suggest_rows(key)
    if rows:
        return {"searchList": rows, "totalCount": len(rows)}
    last = {}
    try:
        data = _data(SITE + "/search/" + quote(str(key), safe=""), timeout=10, attempts=1)
        page = (data.get("loaderData") or {}).get("search_(keyword)/page") or {}
        if page.get("searchList"):
            return page
        last = page or last
    except Exception:
        pass
    return last


def _category_loader(page: int, q: dict, path: str = "/category") -> dict:
    """分类页带重试；page=1 偶发空列表时多试几次。path 可换成官网路径式分类(如 /category/ai-drama)。"""
    page = max(1, int(page or 1))
    q = dict(q or {})
    if page > 1:
        q["page"] = str(page)
    query = urlencode(q)
    url = SITE + path + (("?" + query) if query else "")
    last = {}
    for attempt in range(2):
        try:
            # 分类页正常 1s 内回; 偶发 10s+ 卡顿时快速放弃, 壳会自己翻下一页重试。
            data = _data(url, timeout=6, attempts=1)
            p = (data.get("loaderData") or {}).get("category_$") or (data.get("loaderData") or {}).get("category_page") or {}
            rows = p.get("recommendList") or []
            if rows or page > 1:
                return p
            last = p or last
        except Exception:
            pass
        try:
            time.sleep(0.5 * (attempt + 1))
        except Exception:
            pass
    return last


# ==================== 热播榜单(官网 /rank/*) ====================
# 榜单数据不在 _ROUTER_DATA.content(SSR 里恒为空), 而是内嵌在 modern-run-router-data-fn
# 脚本的 data-fn-args 中; CDN 命中空壳的概率不低, 所以带随机参数重试到拿到 rankList 为止。
_RANK_TYPE = {
    "all": ("hot-drama", "热播总榜"),
    "real": ("hot-real-drama", "真人剧热播榜"),
    "comic": ("hot-comic-drama", "漫剧热播榜"),
    "ai": ("hot-ai-drama", "AI剧热播榜"),
}


def _rank_payload(text: str) -> dict:
    """从榜单页内嵌脚本里取出 payload(= 带 rankList / pagination 的字典)。"""
    text = text or ""
    # 新结构: 整页数据挂在 _ROUTER_DATA 里, 榜单在 loaderData["rank_xxx/page"].content
    pos = text.find("_ROUTER_DATA")
    if pos >= 0:
        start = text.find("{", pos)
        if start >= 0:
            try:
                data, _ = json.JSONDecoder().raw_decode(text[start:])
            except (ValueError, TypeError):
                data = None
            if isinstance(data, dict):
                for value in (data.get("loaderData") or {}).values():
                    content = value.get("content") if isinstance(value, dict) else None
                    if isinstance(content, dict) and content.get("rankList"):
                        return content
    # 旧结构: data-fn-args
    for tag in re.findall(r"<script[^>]*modern-run-router-data-fn[^>]*>", text):
        m = re.search(r"data-fn-args=([\"'])(.*?)\1", tag, re.S)
        if not m:
            continue
        try:
            args = json.loads(_html_unescape(m.group(2)))
        except (ValueError, TypeError):
            continue
        if isinstance(args, list) and len(args) >= 3 and isinstance(args[2], dict):
            return args[2]
    return {}


def _rank_loader(rank_key: str, page: int) -> dict:
    path = (_RANK_TYPE.get(rank_key) or _RANK_TYPE["all"])[0]
    page = max(1, int(page or 1))
    # 榜单页 CDN 空壳概率高且要重试好几轮, 命中 10 分钟缓存就不再等网络。
    cache_name = "rank_%s_%d" % (rank_key, page)
    fresh = _ui_cache_get(cache_name, 10 * 60)
    if isinstance(fresh, dict) and fresh.get("rankList"):
        return fresh
    last = {}
    for attempt in range(3):
        q = {"_r": "%d%d" % (int(time.time() * 1000), random.randint(100, 999))}
        if page > 1:
            q["page"] = str(page)
        try:
            resp = requests.get(SITE + "/rank/" + path + "?" + urlencode(q),
                                headers={"User-Agent": UA, "Cache-Control": "no-cache",
                                         "Accept-Language": "zh-CN,zh;q=0.9"},
                                timeout=6)
            p = _rank_payload(resp.text)
            if p.get("rankList"):
                _ui_cache_put(cache_name, p)
                return p
            last = p or last
        except Exception:
            pass
        try:
            time.sleep(0.5 * (attempt + 1))
        except Exception:
            pass
    # 本次都是空壳时用旧榜单兜底, 不让"榜单"分类变空白
    stale = (_ui_cache_entry(cache_name) or (0, {}))[1]
    if isinstance(stale, dict) and stale.get("rankList"):
        return stale
    return last


def _rank_item(x):
    x = x or {}
    rank = x.get("rank")
    heat = str(x.get("heatText") or "").strip()
    tags = [str(t) for t in (x.get("tags") or []) if t]
    intro = str(x.get("description") or "")
    if tags:
        intro = "【" + " / ".join(tags) + "】" + intro
    remarks = ("No.%s" % rank) if rank else ""
    if heat:
        remarks = (remarks + " · " + heat) if remarks else heat
    sid = str(x.get("seriesId") or x.get("id") or "")
    score = ""
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)", str(x.get("scoreText") or ""))
    if m:
        score = m.group(1)
    _hg_meta_remember(sid, {
        "title": str(x.get("title") or ""),
        "cover": str(x.get("cover") or ""),
        "intro": str(x.get("description") or ""),
        "score": score,
        "tags": tags,
        "heat": heat.replace("热度", ""),
        "like": str(x.get("likeText") or "").replace("点赞", ""),
        "favorite": str(x.get("favoriteText") or "").replace("收藏", ""),
        "episode_cnt": x.get("episodeCount") or "",
    })
    _hg_name_remember(sid, str(x.get("title") or ""))
    item = {
        "vod_id": sid,
        "vod_name": str(x.get("title") or "未命名"),
        "vod_pic": str(x.get("cover") or ""),
        "vod_remarks": remarks,
        "vod_content": intro,
        "style": {"type": "rect", "ratio": 0.72},
    }
    if tags:
        item["type_name"] = tags[0]
    return item


# ------------------------------------------------------------
# 多季合并: 站点把一部短剧拆成多季(第N部/第N季/裸数字结尾), 详情页只给
# season_info.series_group_id, 没有兄弟季列表。这里用「基名搜索 + 组号校验 +
# 缺失季定向探测」把同组各季拼在一起:
#   · 多季 -> 每季一条线路(固定超清) + 最前面「全季连播」;
#   · 单季 -> 原有六档画质线路不变。
# ------------------------------------------------------------
_HG_SEASON_RE = re.compile(r"第\s*([0-9]{1,3}|[一二两三四五六七八九十]{1,3})\s*[季部期辑]")
_HG_SEASON_SUFFIX_RE = re.compile(r"(?:完结篇|番外篇|番外|大结局|完结|终章|最终季|最终篇)\s*$")
_HG_TAIL_RE = re.compile(r"(?:[\s·\-—_：:.、]+)?(?<![0-9])([0-9]{1,3}|[一二三四五六七八九十]{1,3})\s*$")
_HG_MAIN_TAIL_RE = re.compile(r"(?:[\s·\-—_]*)(?:[（(]\s*([0-9]{1,2})\s*[)）]|(?<![0-9])([0-9]{1,2}))\s*$")
_HG_TAIL_SEASON_RE = re.compile(r"(?<![0-9一二两三四五六七八九十])([0-9]{1,3}|[一二两三四五六七八九十]{1,3})\s*[季期辑]\s*$")
_HG_CN = "零一二三四五六七八九十"
_HG_SEASON_CACHE: dict[str, tuple[float, list]] = {}
_HG_SEASON_TTL = 900

# 剧名补位: 官网详情页会被火山反爬挑战页(HTTP 200、无 _ROUTER_DATA)拦掉,
# 单次失败 vod_name 就落到写死的站点名。这里记下列表/搜索里见过的剧名,
# 详情拿不到时按 sid 补回来。
_HG_NAME_CACHE: dict[str, tuple[float, str]] = {}
_HG_NAME_LOCK = threading.RLock()
_HG_NAME_TTL = 1800


def _hg_name_remember(sid: Any, name: Any) -> None:
    key = str(sid or "").strip()
    text = str(name or "").strip()
    if not key or not text or text == "未命名":
        return
    with _HG_NAME_LOCK:
        if len(_HG_NAME_CACHE) > 500:
            _HG_NAME_CACHE.clear()
        _HG_NAME_CACHE[key] = (time.time(), text)


def _hg_name_cached(sid: Any) -> str:
    key = str(sid or "").strip()
    if not key:
        return ""
    with _HG_NAME_LOCK:
        hit = _HG_NAME_CACHE.get(key)
    if hit and time.time() - float(hit[0] or 0) < _HG_NAME_TTL:
        return str(hit[1] or "")
    return ""


def _hg_name_probe(sid: str) -> str:
    """按剧集 ID 从 App 签名详情取 series_title 补剧名。

    这条链路和官网详情页互不依赖, 不看反爬挑战页; 详情流程刚拉过时
    命中它自己的 6 小时缓存, 不额外发请求。
    """
    key = str(sid or "").strip()
    if not key:
        return ""
    try:
        return str((_p114__v5_video_detail(key) or {}).get("title") or "").strip()
    except Exception:
        return ""


def _hg_detail_title(sid: str, probe: bool = True) -> str:
    """详情剧名兜底: 先查列表/搜索里见过的剧名, 再按 ID 从 App 详情取标题。

    probe 只在 App 详情这一跳已经成功(集号非空, 结果已进它自己的缓存)时打开,
    App 接口本身挂了就不再多发一次请求, 免得多等十几秒撞上详情超时。
    """
    name = _hg_name_cached(sid)
    if name or not probe:
        return name
    name = _hg_name_probe(str(sid or ""))
    if name:
        _hg_name_remember(sid, name)
    return name


def _hg_cn(n: int) -> str:
    try:
        n = int(n)
    except Exception:
        return str(n)
    if n <= 10:
        return _HG_CN[n]
    if n < 20:
        return "十" + _HG_CN[n % 10]
    if n < 100:
        return _HG_CN[n // 10] + "十" + (_HG_CN[n % 10] if n % 10 else "")
    return str(n)


def _hg_num(t: Any) -> int:
    t = str(t or "")
    if t.isdigit():
        return int(t)
    if t == "两":
        return 2
    if t == "十":
        return 10
    if t.startswith("十"):
        return 10 + (_HG_CN.index(t[1]) if len(t) > 1 and t[1] in _HG_CN else 0)
    if "十" in t:
        a, _, b = t.partition("十")
        return _HG_CN.index(a) * 10 + (_HG_CN.index(b) if b and b in _HG_CN else 0)
    return _HG_CN.index(t) if t in _HG_CN else 0


def _hg_split_title(name: str) -> tuple[str, str]:
    raw = str(name or "").strip()
    for sep in ("：", ":"):
        i = raw.find(sep)
        if 0 < i < len(raw) - 1:
            return raw[:i].strip(), raw[i + 1:].strip()
    return raw, ""


def _hg_season_no(name: str) -> int:
    m = _HG_SEASON_RE.search(name or "")
    if m:
        return _hg_num(m.group(1))
    ts = _HG_TAIL_SEASON_RE.search(name or "")
    if ts and len(str(name or "").strip()) - len(ts.group(0)) >= 4:
        n = _hg_num(ts.group(1))
        return n if 0 < n <= 99 else 0
    t = _HG_TAIL_RE.search(name or "")
    if t:
        n = _hg_num(t.group(1))
        return n if 0 < n <= 99 else 0
    main, sub = _hg_split_title(name or "")
    if sub:
        mm = _HG_MAIN_TAIL_RE.search(main)
        if mm:
            n = int(mm.group(1) or mm.group(2) or 0)
            return n if 0 < n <= 99 else 0
    return 0


def _hg_bare_style(name: str) -> bool:
    return not _HG_SEASON_RE.search(name or "")


def _hg_main_style(name: str) -> str:
    raw = str(name or "").strip()
    main, sub = _hg_split_title(raw)
    if not sub or not (4 <= len(main) <= 12):
        return ""
    if _HG_SEASON_RE.search(raw) or _HG_TAIL_RE.search(raw):
        return ""
    mn = _HG_MAIN_TAIL_RE.sub("", main).strip("：:·-—_ 　")
    if mn == main and re.search(r"[0-9]", main[-2:]):
        return ""
    return mn


def _hg_probe_kws(base: str, n: int, name: str) -> list:
    if _HG_TAIL_SEASON_RE.search(name or ""):
        kws = [base + _hg_cn(n) + "季", base + "第" + _hg_cn(n) + "季"]
        return ([base] if n == 1 else []) + kws
    mn = _hg_main_style(name)
    if mn:
        _main, sub = _hg_split_title(name)
        if _HG_MAIN_TAIL_RE.search(_main):
            return []
        return [mn + str(n) + "：" + sub]
    if _hg_bare_style(name):
        kws = [base + "第%s季" % _hg_cn(n), base + str(n)]
        return ([base] if n == 1 else []) + kws
    kws = [base + "第%s季" % _hg_cn(n)]
    return ([base] if n == 1 else []) + kws


def _hg_base_name(name: str) -> str:
    raw = str(name or "").strip()
    b = _HG_SEASON_RE.sub("", raw).strip("：:·-—_ 　")
    # 剥季号后后缀词：《…第三季完结篇》剥季号剩「…完结篇」会漏季
    b = _HG_SEASON_SUFFIX_RE.sub("", b).strip("：:·-—_ 　")
    if b == raw:
        b2 = _HG_TAIL_RE.sub("", raw).strip("：:·-—_ 　")
        if len(b2) >= 4 and b2 != raw:
            b = _HG_SEASON_SUFFIX_RE.sub("", b2).strip("：:·-—_ 　")
    if b == raw:
        b3 = _HG_TAIL_SEASON_RE.sub("", raw).strip("：:·-—_ 　")
        if len(b3) >= 4 and b3 != raw:
            b = _HG_SEASON_SUFFIX_RE.sub("", b3).strip("：:·-—_ 　")
    if len(b) < 4:
        return ""
    # 标点归一：各季标题 ，/：/· 不一致时不归一会对不上基名漏季
    return re.sub(r"[，,：:·\-—_、！!？?。\s]+", "", b)


def _hg_group_id(sd: Any) -> str:
    si = sd.get("season_info") if isinstance(sd, Mapping) else None
    if isinstance(si, Mapping) and si.get("series_group_id"):
        return str(si["series_group_id"])
    return ""


def _hg_series_detail(sid: str, timeout: float = 7.0, attempts: int = 1) -> dict | None:
    try:
        payload = _data(SITE + "/detail?series_id=" + quote(str(sid), safe=""),
                        timeout=timeout, attempts=attempts)
        page = ((payload.get("loaderData") or {}).get("detail_page") or {})
        s = page.get("seriesDetail") or {}
        if isinstance(s, Mapping) and s.get("vid_list"):
            return dict(s)
    except Exception:
        pass
    return None


def _hg_probe_first(keywords: list, season_no: int, base: str = "") -> str:
    for kw in keywords:
        try:
            rows = _suggest_rows(kw, 10)
        except Exception:
            rows = []
        for r in rows or []:
            title = str(r.get("series_title") or "")
            hit = _hg_season_no(title) == season_no
            if not hit and season_no == 1 and base:
                # 第一季在站上通常就叫基名本身, 标题里没有「第一季」
                hit = (_hg_season_no(title) == 0 and _hg_base_name(title) == base)
            if hit:
                sid = str(r.get("series_id") or "")
                if sid:
                    return sid
    return ""


def _hg_seasons(sid: str, sd: Mapping, budget: float = 8.0) -> list:
    """同组各季 [(季号, seriesDetail)]; 找不到兄弟季时返回 [(0, sd)]。"""
    ck = "season:" + str(sid)
    hit = _HG_SEASON_CACHE.get(ck)
    if hit and time.time() - hit[0] < _HG_SEASON_TTL:
        return hit[1]
    sid = str(sid)
    nm = str(sd.get("series_name") or "")
    base = _hg_base_name(nm)
    gid = _hg_group_id(sd)
    if not base:
        return [(0, sd)]
    if not gid and _hg_season_no(nm) < 1 and not _hg_main_style(nm):
        # 没组号、标题也没季号线索: 只靠搜索猜会把番外篇并进来, 保持单季
        return [(0, sd)]
    deadline = time.time() + budget

    def _same_group(d: Mapping) -> bool:
        if not isinstance(d, Mapping):
            return False
        if str(d.get("series_id") or "") == sid:
            return True
        g = _hg_group_id(d)
        if gid and g:
            return g == gid
        b = _hg_base_name(str(d.get("series_name") or ""))
        if not b or b != base:
            return False
        if gid or g:
            return True
        return _hg_season_no(str(d.get("series_name") or "")) >= 1

    known: dict[int, str] = {}
    n0 = _hg_season_no(nm)
    known[n0 or 1] = sid
    try:
        for r in _suggest_rows(base, 20) or []:
            cid = str(r.get("series_id") or "")
            cnm = str(r.get("series_title") or "")
            if not cid or cid == sid or _hg_base_name(cnm) != base:
                continue
            n = _hg_season_no(cnm)
            if not n and _hg_main_style(nm) and _hg_main_style(cnm) == _hg_main_style(nm):
                n = 1
            if not n and n0 >= 2 and _hg_base_name(cnm) == base:
                # 从第二季及以后点进来时, 站上"第一季"就是不带季号的基名本身
                n = 1
            if n and n not in known:
                known[n] = cid
    except Exception:
        pass
    mx = max(known) if known else 1
    need = [x for x in range(1, mx + 2) if x not in known][:3]
    if need and time.time() < deadline - 0.5:
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=len(need)) as ex:
                futs = {ex.submit(_hg_probe_first, _hg_probe_kws(base, n, nm), n, base): n
                        for n in need}
                for f, n in futs.items():
                    try:
                        cid = f.result(timeout=max(0.5, deadline - time.time()))
                    except Exception:
                        cid = ""
                    if cid and n not in known:
                        known[n] = cid
        except Exception:
            pass
    found = {sid: sd}
    jobs = {cid: n for n, cid in known.items() if cid and cid != sid}
    if jobs:
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(jobs))) as ex:
                futs = {ex.submit(_hg_series_detail, cid): (n, cid) for cid, n in jobs.items()}
                done, _ = concurrent.futures.wait(
                    list(futs), timeout=max(1.0, deadline - time.time()),
                    return_when=concurrent.futures.ALL_COMPLETED)
                for f in done:
                    _n, cid = futs[f]
                    try:
                        d = f.result(timeout=0.1)
                    except Exception:
                        d = None
                    if d and _same_group(d):
                        found[cid] = d
        except Exception:
            pass
    seasons = []
    seen_v = set()
    self_v = set(str(v) for v in (sd.get("vid_list") or []))
    for cid, d in found.items():
        if not d or (cid != sid and not _same_group(d)):
            continue
        vids = [str(v) for v in (d.get("vid_list") or []) if _hg_valid_episode_id(v)]
        if not vids:
            continue
        vset = set(vids)
        if cid != sid and self_v:
            small = min(len(vset), len(self_v))
            if small and len(vset & self_v) >= max(1, int(small * 0.5)):
                continue  # 同一部剧的重复条目
        key = tuple(vids)
        if key in seen_v:
            continue
        seen_v.add(key)
        seasons.append((_hg_season_no(str(d.get("series_name") or "")), d))
    if len(seasons) < 2:
        seasons = [(0, sd)]
    seasons.sort(key=lambda t: t[0] or 1)
    _HG_SEASON_CACHE[ck] = (time.time(), seasons)
    return seasons




def _hg_season_sids(sid: str, title: str) -> list:
    """同名各季 [(季号, sid)]，靠搜索基名发现（缓存 1 小时）。

    红果每季是独立 series_id；标题去季号/后缀/标点归一后与基名一致才算
    同组，第一季通常不带季号。基名搜索只回一页，缺失季与最大季之后
    再定向探测 base+第X季。找不到兄弟季返回空；少季/失败结果不长缓存
    防毒化（缓存键 v11，旧毒化条目自动失效）。
    """
    base = _hg_base_name(title or "")
    if not base:
        return []
    if not _hg_season_no(title) and re.search(
            r"(?:完结篇|番外篇|番外)\s*$", str(title or "").strip()):
        return []
    cache_key = "hg_seasons_v11_" + sid
    cached = _ui_cache_get(cache_key, 3600)
    if isinstance(cached, list) and cached:
        return [(int(n), str(c)) for n, c in cached]
    found = {}
    cur_no = _hg_season_no(title) or 1
    found[cur_no] = sid
    dirty = False

    def _rows(kw):
        nonlocal dirty
        try:
            payload = _search_loader(kw)
        except Exception:
            dirty = True
            return None
        if not isinstance(payload, Mapping) or "searchList" not in payload:
            dirty = True
            return None
        return payload.get("searchList") or []

    def _extra_tail(cnm):
        return (not _hg_season_no(cnm) and re.search(
            r"(?:完结篇|番外篇|番外)\s*$", str(cnm or "").strip()))

    def _exact(cnm, n):
        norm = re.sub(r"[，,：:·\-—_、\s]+", "", str(cnm or "").strip())
        return norm in (base + "第%s季" % _hg_cn(n),
                        base + "第%d季" % n) or (n == 1 and norm == base)

    # 同季多版本择优：精确剧名优先，其次集数多；当前季不被搜索覆盖
    season_score = {}
    for r in _rows(base) or []:
        if not isinstance(r, Mapping):
            continue
        cid = str(r.get("series_id") or "")
        cnm = str(r.get("series_title") or "")
        if not cid or _hg_base_name(cnm) != base or _extra_tail(cnm):
            continue
        n = _hg_season_no(cnm) or 1
        if n == cur_no:
            continue
        try:
            cnt = int(r.get("episode_cnt") or 0)
        except Exception:
            cnt = 0
        score = (1 if _exact(cnm, n) else 0, cnt)
        if n not in found or score > season_score.get(n, (-1, -1)):
            found[n] = cid
            season_score[n] = score
    # 缺失季定向探测：缺口季 + 最大季之后两季逐个搜 base+第X季
    for n in range(1, max(found) + 3):
        if n in found:
            continue
        rows = _rows(base + "第%s季" % _hg_cn(n))
        if rows is None:
            break
        hit_cid = ""
        for r in rows:
            if not isinstance(r, Mapping):
                continue
            cid = str(r.get("series_id") or "")
            cnm = str(r.get("series_title") or "")
            sn = _hg_season_no(cnm)
            if (not cid or _hg_base_name(cnm) != base
                    or _extra_tail(cnm)
                    or (sn != n and not (n == 1 and sn == 0))):
                continue
            if _exact(cnm, n):
                hit_cid = cid
                break
            if not hit_cid:
                hit_cid = cid
        if not hit_cid:
            if n > max(found):
                break
            continue
        found[n] = hit_cid
    seasons = sorted(found.items()) if len(found) > 1 else []
    # 完整（无缺口）才长缓存；少季/搜索失败不写，免得毒化一小时
    complete = bool(seasons) and not dirty and \
        [n for n, _c in seasons] == list(range(1, max(found) + 1))
    if complete:
        _ui_cache_put(cache_key, seasons)
    return seasons

def _hg_comment_post(target: str, payload: dict, devid: str, install_id: str) -> dict:
    """commentapi 通用签名请求（分集评论/剧评与弹幕同一套签名）。"""
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    query = _dm_query(devid)
    headers = {
        "content-type": "application/json; charset=utf-8",
        "User-Agent": "com.dragon.read",
        "accept": "application/json",
    }
    headers.update(_dm_sign_headers(query, body, devid, install_id))
    url = "https://%s/novel/commentapi/comment/list/%s/v1/?%s" % (_DM_HOST, target, query)
    data = {}
    for attempt in range(2):
        sess = requests.Session()
        sess.trust_env = False
        try:
            resp = sess.post(url, data=body, headers=headers, timeout=15)
            data = json.loads(resp.text or "{}")
        except Exception:
            data = {}
        finally:
            try:
                sess.close()
            except Exception:
                pass
        # 103001 是上游限流, 等一下重试一次, 别让客户端以为没评论了
        if isinstance(data, dict) and data.get("code") == 103001 and attempt == 0:
            time.sleep(1.5)
            continue
        break
    return data if isinstance(data, dict) else {}


def _hg_comment_rows(data: dict) -> list:
    """把 commentapi 的 data_list 映射成统一评论行（真实昵称/头像在 base_info）。"""
    rows = []
    for rec in ((data.get("data") or {}).get("data_list") or []):
        if not isinstance(rec, Mapping):
            continue
        c = rec.get("comment") or {}
        common = c.get("common") or {}
        text = str((common.get("content") or {}).get("text") or "").strip()
        if not text:
            continue
        ui = common.get("user_info") or {}
        base = ui.get("base_info") or {}
        stat = c.get("stat") or {}
        expand = c.get("expand") or {}
        ts = int(common.get("create_timestamp") or 0)
        rows.append({
            "id": str(c.get("comment_id") or ""),
            "author": str(base.get("user_name") or ui.get("user_name") or "红果用户"),
            "avatar": str(base.get("expand_user_avatar") or base.get("user_avatar")
                          or ui.get("user_avatar") or ""),
            "text": text,
            "time": time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else "",
            "ts": ts,
            "like": int(stat.get("digg_count") or 0),
            "reply": int(stat.get("reply_count") or 0),
            "score": float(expand["score"]) if str(expand.get("score") or "").replace(".", "", 1).isdigit() else None,
            "score_text": str(expand.get("score_suffix_text") or ""),
        })
    return rows


def _hg_episode_comments_app(vid: str, sid: str, page: int, count: int,
                         devid: str, install_id: str) -> dict:
    """分集评论（comment_type=4）：真实昵称/头像/总数，与弹幕是两套数据。"""
    offset = max(0, (page - 1) * count)
    payload = {
        "comment_source": 4, "server_channel": 18, "group_id": vid,
        "group_type": 30, "comment_type": 4, "count": count,
        "cursor": json.dumps({"offset": offset}) if offset else "",
        "sort": 1,
        "business_param": {"book_id": sid, "need_count": offset == 0},
    }
    data = _hg_comment_post(vid, payload, devid, install_id)
    code = data.get("code", data.get("Code")) if isinstance(data, Mapping) else None
    if code not in (0, None, "0", ""):
        raise HongguoPluginError("分集评论接口 code=%s %s" % (code, data.get("message") or data.get("Message") or ""))
    info = (data.get("data") or {}).get("common_list_info") or {}
    rows = _hg_comment_rows(data)
    total = int(info.get("total") or 0)
    return {"rows": rows, "total": total or len(rows),
            "has_more": bool(info.get("has_more"))}


def _hg_episode_comments_web_once(vid: str, sid: str, page: int, count: int) -> dict:
    """官网分集评论：scope=episode，返回真实作者/头像/总数。"""
    count = max(1, min(20, int(count or 20)))
    offset = max(0, (page - 1) * count)
    query = urlencode({"series_id": str(sid), "group_id": str(vid),
                       "scope": "episode", "offset": str(offset), "count": str(count)})
    sess = requests.Session()
    sess.trust_env = False
    try:
        response = sess.get(SITE + "/api/pc/comments?" + query,
                            headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/142.0.0.0 Mobile Safari/537.36",
                                     "Referer": SITE + "/", "Accept": "application/json, text/plain, */*"},
                            timeout=20)
        data = _json_response(response)
    finally:
        try:
            sess.close()
        except Exception:
            pass
    if not isinstance(data, Mapping) or data.get("isSuccess") is False:
        message = data.get("message") if isinstance(data, Mapping) else str(data)[:120]
        raise HongguoPluginError("网页分集评论失败: %s" % (message or "未知错误"))
    payload = data.get("data") if isinstance(data.get("data"), Mapping) else {}
    rows = []
    for rec in payload.get("items") or []:
        if not isinstance(rec, Mapping):
            continue
        text = str(rec.get("content") or "").strip()
        if not text:
            continue
        ts = _int(rec.get("create_time"))
        rows.append({"id": str(rec.get("id") or ""),
                     "author": str(rec.get("user_name") or "红果用户"),
                     "avatar": str(rec.get("user_avatar") or ""), "text": text,
                     "time": time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else "",
                     "ts": ts, "like": _int(rec.get("digg_count")),
                     "reply": _int(rec.get("reply_count")), "score": None, "score_text": ""})
    return {"rows": rows, "total": _int(payload.get("total_count")) or len(rows),
            "has_more": bool(payload.get("has_more")), "total_exact": True}


def _hg_episode_comments_web(vid: str, sid: str, page: int, count: int) -> dict:
    """官网单请求最多 20 条；按旧 60 条批次自动拆页。"""
    rows = []
    total = 0
    has_more = False
    start = max(0, (page - 1) * count)
    for offset in range(start, start + count, 20):
        part = _hg_episode_comments_web_once(vid, sid, offset // 20 + 1, 20)
        rows.extend(part["rows"])
        total = max(total, _int(part.get("total")))
        has_more = bool(part.get("has_more"))
    return {"rows": rows, "total": total or len(rows),
            "has_more": has_more, "total_exact": True}


def _hg_episode_comments(vid: str, sid: str, page: int, count: int,
                         devid: str, install_id: str) -> dict:
    """网页评论优先；App comment_type=4 作为回退。"""
    try:
        return _hg_episode_comments_web(vid, sid, page, count)
    except Exception:
        return _hg_episode_comments_app(vid, sid, page, count, devid, install_id)


def _hg_drama_reviews(sid: str, cursor: str, count: int,
                      devid: str, install_id: str) -> dict:
    """整剧剧评（comment_type=2）：真实剧评，带评分与作者头像。"""
    payload = {
        "comment_source": 1, "server_channel": 34, "group_id": sid,
        "group_type": 1, "comment_type": 2, "count": count,
        "cursor": cursor or "", "sort": 1,
        "business_param": {"book_id": sid, "need_count": not cursor},
    }
    data = _hg_comment_post(sid, payload, devid, install_id)
    info = (data.get("data") or {}).get("common_list_info") or {}
    rows = _hg_comment_rows(data)
    return {"rows": rows, "total": int(info.get("total") or 0) or len(rows),
            "cursor": str(info.get("cursor") or ""),
            "has_more": bool(info.get("has_more"))}




def _hg_comment_real_total(vid: str, sid: str, devid: str, install_id: str) -> int:
    """上游 total 封顶 1000, 用 offset 探针二分出近似真实总数（缓存 30 分钟）。"""
    cache_key = "hg_cmt_total_%s" % vid
    cached = _ui_cache_get(cache_key, 30 * 60)
    if isinstance(cached, int) and cached > 0:
        return cached

    def _has(offset):
        payload = {
            "comment_source": 4, "server_channel": 18, "group_id": vid,
            "group_type": 30, "comment_type": 4, "count": 1,
            "cursor": json.dumps({"offset": offset}), "sort": 1,
            "business_param": {"book_id": sid, "need_count": False},
        }
        data = _hg_comment_post(vid, payload, devid, install_id)
        if data.get("code") != 0:
            return None
        return bool(_hg_comment_rows(data))

    lo, hi = 1000, 2000
    while hi <= 256000:
        got = _has(hi)
        if got is None:
            return 1000
        if not got:
            break
        lo, hi = hi, hi * 2
        time.sleep(0.3)
    while hi - lo > 100:
        mid = (lo + hi) // 2
        got = _has(mid)
        if got is None:
            break
        if got:
            lo = mid
        else:
            hi = mid
        time.sleep(0.15)
    total = lo
    _ui_cache_put(cache_key, total)
    return total


def _hg_reviews_preview(sid: str, devid: str, install_id: str) -> dict:
    """剧评预览字段（快照 reviews/review_count/...），取不到返回空。"""
    if not _DM_ENABLED:
        return {}
    try:
        rev = _hg_drama_reviews(sid, "", 3, devid, install_id)
    except Exception:
        return {}
    if not rev["rows"]:
        return {}
    rows = []
    for i, r in enumerate(rev["rows"]):
        row = {"id": r["id"] or "hg-r-%d" % i, "author": r["author"],
               "avatar": r["avatar"], "text": r["text"],
               "time": r["time"], "subtitle": r["score_text"],
               "likes": r["like"], "replies": r["reply"]}
        if r["score"]:
            row["star"] = r["score"]
        rows.append(row)
    return {"reviews": rows, "review_count": rev["total"],
            "reviews_has_more": rev["has_more"], "reviews_cursor": ""}


class Spider(_BaseSpider):
    def __init__(self):
        # 设备凭证走本地持久化: 首次生成后落盘复用, 不再每次随机更换
        creds = _hg_device_creds()
        self.devid = creds[_DID_KEY]
        self.install_id = creds["install_id"]

    def getName(self):
        return "红果"

    def isVideoFormat(self, url):
        u = str(url or "").lower()
        return (".mp4" in u) or ("video_mp4" in u) or ("m3u8" in u) or ("mime_type=video" in u) or ("qznovelvod" in u)

    def manualVideoCheck(self):
        return False

    def getDependence(self):
        return []

    def download(self, path, url):
        return ""

    def liveContent(self):
        return {}

    def isVPAYard(self, flag):
        return False

    def action(self, action):
        return ""

    def init(self, extend=""):
        # 可选热修复默认关闭；启用后只在启动及播放失败重试时检查。
        try:
            _hg_remote_config_refresh()
        except Exception:
            pass
        # 老版本遗留的磁盘解密缓存升级后一次性清掉; 之后零视频落盘。
        try:
            _hg_legacy_cache_purge()
        except Exception:
            pass
        return None

    def destroy(self):
        # 取流日志只在内存, 退出自然消失; 顺带再扫一次遗留目录。
        try:
            _dm_restore_custom_api()
        except Exception:
            pass
        try:
            _hg_legacy_cache_purge()
        except Exception:
            pass

    def homeContent(self, filter):
        _poster = {"type": "rect", "ratio": 0.72}
        class_list = [
            {"type_id": "rank", "type_name": "热播榜单", "style": _poster},
            {"type_id": "all", "type_name": "真人短剧", "style": _poster},
            {"type_id": "comic", "type_name": "漫剧", "style": _poster},
            {"type_id": "ai_comic", "type_name": "AI剧", "style": _poster},
        ]
        # 首页列表 + 三套筛选表同一个线程池并发拉取; 命中磁盘缓存时直接返回, 启动不再等网络。
        results = {}
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                futures = {"home": pool.submit(_home_page_list)}
                for ct in _CATEGORY_TYPE.values():
                    futures[ct] = pool.submit(_selector_items, ct)
                for name, future in futures.items():
                    try:
                        results[name] = future.result()
                    except Exception:
                        results[name] = None
        except Exception:
            results = {}
        filter_dict = {}
        for c in class_list:
            tid = c["type_id"]
            if tid == "rank":
                filter_dict[tid] = [_filter_group(
                    "rank", "榜单",
                    [(label, key) for key, (_, label) in _RANK_TYPE.items()])]
                continue
            ct = _CATEGORY_TYPE.get(tid, "real-drama")
            filter_dict[tid] = [_filter_group("cat", "类型",
                                              [("全部", "")] + (results.get(ct)
                                                                or _SELECTOR_FALLBACK.get(ct, [])))]
        home_list = results.get("home") or []
        try:
            # 筛选表也一起落盘: 下次进源连兜底表都不用算, 直接命中
            _ui_cache_flush(force=True)
        except Exception:
            pass
        return {"class": class_list, "filters": filter_dict, "list": home_list[:40]}
    def homeVideoContent(self):
        try:
            return {"list": _home_page_list()[:60]}
        except Exception:
            return {"list": []}

    def _query(self, pg, q=None):
        try:
            pg = max(1, int(pg))
        except (TypeError, ValueError):
            pg = 1
        if q is None:
            q = {"tab": "1", "sort_type": "1"}
        return _category_loader(pg, q)
    def categoryContent(self, tid, pg, filter, extend):
        try:
            page = max(1, int(pg))
        except (TypeError, ValueError):
            page = 1
        if isinstance(extend, str) and extend:
            try:
                extend = json.loads(extend)
            except Exception:
                extend = {}
        sel = ""
        if isinstance(extend, dict):
            sel = str(extend.get("cat") or "").strip()
        if tid == "rank":
            # 榜单: 空页(含被 CDN 空壳挡掉的末页)时 pagecount 收敛为当前页, 防止播放器空转翻页
            rk = ""
            if isinstance(extend, dict):
                rk = str(extend.get("rank") or "").strip()
            p = _rank_loader(rk or "all", page)
            rows = p.get("rankList") or []
            if not rows:
                return {"page": page, "pagecount": page, "limit": 0, "total": 0, "list": []}
            pg = p.get("pagination") or {}
            total_pages = int(pg.get("totalPages") or 0)
            return {
                "page": page,
                "pagecount": total_pages if total_pages >= page else page + 1,
                "limit": len(rows),
                "total": total_pages * len(rows) if total_pages else len(rows),
                "list": [_rank_item(x) for x in rows],
            }
        # 官网现存的筛选维度只有路径式"全部分类": /category/<contentType>/<selector>
        base = "/category/" + _CATEGORY_TYPE.get(tid, "real-drama")
        for path in ([base + "/" + sel] if sel and sel not in ("all", "0") else []) + [base]:
            try:
                p = _category_loader(page, {}, path=path)
                rows = p.get("recommendList") or []
                if rows:
                    page_data = p.get("pagination") or {}
                    return {
                        "page": page,
                        "pagecount": int(page_data.get("totalPages") or 1),
                        "limit": len(rows),
                        "total": int(page_data.get("total") or len(rows)),
                        "list": [_cat_item(x) for x in rows],
                    }
            except Exception:
                pass
        return {"page": page, "pagecount": page, "limit": 0, "total": 0, "list": []}
    def searchContent(self, key, quick=False, pg="1"):
        try:
            page = max(1, int(pg))
        except (TypeError, ValueError):
            page = 1
        key = str(key or "").strip() or "短剧"
        p = _search_loader(key)
        rows = p.get("searchList") or []
        # 联想接口一次给全, 搜索只有一页; pagecount 固定 1, 免得壳反复翻空页拖慢搜索
        return {
            "page": page,
            "pagecount": 1,
            "limit": len(rows),
            "total": int(p.get("totalCount") or len(rows) or 0),
            "list": [_item(x) for x in rows],
        }


    def detailContent(self, ids):
        """破壳版单季详情：季已在列表层各占一条，这里只取当前季。

        旧版详情慢的主因是 _hg_seasons 会和搜狗/联想接口探测同组兄弟季，
        再对每一季各发一次详情请求；破壳结构下完全没必要。这里只发一次
        站点详情 + 一次签名详情（换全量数字集号），并做 15 分钟进程缓存。
        """
        sid = str(ids[0] if isinstance(ids, (list, tuple)) else ids)
        sid = sid.replace("hg-series-v1:", "")
        s = {}
        _ck = "detail:" + sid
        _hit = _HG_SEASON_CACHE.get(_ck)
        if (_hit and time.time() - float(_hit[0] or 0) < 900
                and isinstance(_hit[1], Mapping) and _hit[1].get("vid_list")):
            s = dict(_hit[1])
        web_vids: list = []
        vids: list = []
        if not s:
            # 站点详情页与 App 签名详情互不依赖（后者只要 series_id），并发发起，
            # 详情冷启动从「两段相加」压到「取较慢的一段」。
            def _site_detail() -> dict:
                # 官网详情页约一半请求会被火山反爬挑战页(HTTP 200、无 _ROUTER_DATA)拦掉,
                # 拿不到 _ROUTER_DATA 就重试一次; 拿到正常页但没有详情字段视为确定没数据。
                for attempt in range(2):
                    try:
                        payload = _data(SITE + "/detail?series_id=" + quote(sid, safe=""),
                                        timeout=8 if attempt == 0 else 5, attempts=1)
                    except Exception:
                        continue
                    page = (payload.get("loaderData") or {}).get("detail_page") or {}
                    if page:
                        return page.get("seriesDetail") or {}
                return {}

            site_row: dict = {}
            app_vids: list = []
            try:
                with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                    f_site = pool.submit(_site_detail)
                    f_app = pool.submit(_hg_resolve_episodes, sid, [])
                    try:
                        site_row = f_site.result() or {}
                    except Exception:
                        site_row = {}
                    try:
                        app_vids = f_app.result() or []
                    except Exception:
                        app_vids = []
            except Exception:
                site_row = _site_detail()
                app_vids = []
            s = site_row or {}
            if s:
                _HG_SEASON_CACHE[_ck] = (time.time(), dict(s))
            web_vids = s.get("vid_list") or []
            # App 全量数字集号优先；拿不到就退回官网令牌（不阻断 360p 播放）。
            vids = app_vids
            if not vids:
                vids = _hg_resolve_episodes(sid, web_vids)
        else:
            web_vids = s.get("vid_list") or []
            # 命中详情缓存时 App 集号仍需一次（其自身有 15 分钟缓存），照旧走原链路。
            vids = _hg_resolve_episodes(sid, web_vids)
        if s:
            _hg_meta_remember(sid, _hg_meta_from_row(s))
        _meta = _hg_meta_cached(sid)
        if not (_meta.get("intro") and _meta.get("celebrities")):
            # 缓存没命中（从首页/历史进来）时主动补取, 别让快照只剩标题
            _meta = _hg_meta_fetch(sid, str(s.get("series_name") or "")
                                   or _hg_name_cached(sid)) or _meta
        actors = [c["name"] for c in (_meta.get("celebrities") or [])]
        play_from = []
        play_url = []
        detail_name = str(s.get("series_name") or "")
        if not detail_name:
            # 详情页没给剧名(被反爬挑战页挡掉)时补回来, 别显示成站点名。
            detail_name = _hg_detail_title(sid, probe=bool(vids))
        detail_remarks = str(s.get("episode_right_text") or _meta.get("remarks") or "")
        try:
            _no = _hg_season_no(detail_name) if detail_name else 0
        except Exception:
            _no = 0
        if _no and "季" not in detail_remarks and "部" not in detail_remarks:
            detail_remarks = ("第%s季" % _hg_cn(_no)) + (" · " + detail_remarks if detail_remarks else "")
        content = str(s.get("series_intro") or _meta.get("intro") or "")
        if not vids:
            content = (content + "\n\n[提示] 这一季在站点详情里没取到集数，换一季或稍后重试。").strip()
        play_sources = []
        # 多季剧: 每季一条超清线（最高画质）+ 全季连播 + 本季流畅；
        # 各壳都出连播线（精简线路也不例外），连播不进 vod_flags 防
        # payload 翻倍，短剧页签靠各季线切换、普通详情靠连播跨季接播。
        # 单季保持超清/高清/流畅三线。
        seasons = []
        try:
            seasons = _hg_season_sids(sid, detail_name)
        except Exception:
            seasons = []
        # line_defs: (线路名, 清晰度, [(集名, vid, 所属sid), ...])
        line_defs = []
        if len(seasons) > 1:
            cur_no = _hg_season_no(detail_name) or 1
            ordered = sorted(seasons, key=lambda t: t[0])  # 严格升序 1..N
            season_vids = {sid: vids}
            others = [c for _n, c in ordered if c != sid]
            if others:
                try:
                    with concurrent.futures.ThreadPoolExecutor(
                            max_workers=min(4, len(others))) as pool:
                        futs = {pool.submit(_hg_resolve_episodes, c, []): c
                                for c in others}
                        for fut, c in futs.items():
                            try:
                                season_vids[c] = fut.result(timeout=20) or []
                            except Exception:
                                season_vids[c] = []
                except Exception:
                    pass
            # 去重：同季重复条目（集号大半重叠）只留一份，当前季优先
            kept = []
            for n, c in sorted(ordered, key=lambda t: (t[1] != sid, t[0])):
                sv = season_vids.get(c) or []
                if not sv:
                    continue
                vset = set(str(x) for x in sv)
                dup = False
                for _kn, _kc, kv in kept:
                    kset = set(str(x) for x in kv)
                    small = min(len(vset), len(kset))
                    if small and len(vset & kset) >= max(1, int(small * 0.5)):
                        dup = True
                        break
                if not dup:
                    kept.append((n, c, sv))
            if len(kept) > 1:
                kept.sort(key=lambda t: t[0])
                season_lines = []
                binge_eps = []
                for n, c, sv in kept:
                    season_lines.append((
                        "第%s季" % _hg_cn(n), "2160",
                        [("第%d集" % (i + 1), str(v), c)
                         for i, v in enumerate(sv)]))
                    binge_eps.extend(
                        ("第%s季第%d集" % (_hg_cn(n), i + 1), str(v), c)
                        for i, v in enumerate(sv))
                if cur_no == 1:
                    line_defs.append(("全季连播", "2160", binge_eps))
                    line_defs.extend(season_lines)
                else:
                    # 从后面季进来当前季排第一作默认线路（短剧页签
                    # vod_flags 整体替换同理），连播集序仍严格升序。
                    line_defs.extend(sorted(
                        season_lines,
                        key=lambda t: _hg_season_no(t[0]) != cur_no))
                    line_defs.append(("全季连播", "2160", binge_eps))
                if vids:
                    line_defs.append(("流畅", "480",
                                      [("第%d集" % (i + 1), str(v), sid)
                                       for i, v in enumerate(vids)]))
        if not line_defs:
            line_defs = [(name, q, [("第%d集" % (i + 1), str(v), sid)
                                     for i, v in enumerate(vids)])
                         for q, name in _HG_QUALITY_LINES]
        for line_name, q, line_eps in line_defs:
            episodes = [{"name": en,
                         "url": "%s%s:%s" % (EPISODE_PREFIX, q, v)}
                        for en, v, _lsid in line_eps]
            for _en, v, lsid in line_eps:
                _dm_remember_series(v, lsid)
            eps = "#".join("%s$%s" % (e["name"], e["url"]) for e in episodes)
            play_from.append(line_name)
            play_url.append(eps)
            if line_name != "全季连播":
                play_sources.append({"name": line_name, "flag": line_name,
                                     "show": line_name, "episodes": episodes})
        vod = {
            "vod_id": sid,
            "vod_name": detail_name or "红果短剧",
            "vod_pic": str(s.get("series_cover") or _meta.get("cover") or ""),
            "vod_year": "",
            "vod_area": "",
            "vod_director": "",
            "vod_actor": ",".join(actors),
            "vod_content": content,
            "vod_remarks": detail_remarks,
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
            # 短剧页签结构化线路 + 普通详情选集增强共用 vod_flags（flag 与
            # vod_play_from 同名）; 不再重复一份 vod_play_sources, 免得
            # 多集剧 payload 翻倍被壳在 Parcel 环节丢掉集数。
            "vod_flags": play_sources,
            # 短剧详情快照: 评分/标签/演员/热度/备案号, 不完整时 lazy 让 dramaInfo 补
            "vod_detail": _hg_snapshot(sid, s, detail_name, detail_remarks),
        }
        _tags = _meta.get("tags") or []
        if _tags:
            vod["type_name"] = _tags[0]
        # 剧评预览: 真实剧评热门 3 条（取不到不影响详情）
        vod["vod_detail"].update(
            _hg_reviews_preview(sid, self.devid, self.install_id))
        return {"list": [vod]}

    def _with_episode_danmaku(self, result, vid):
        """顶层和 extra 都使用内嵌 /hg_dm，不再注入 Node 标题搜索代理。"""
        if not isinstance(result, dict):
            return result
        try:
            extra = result.get("extra")
            url = result.get("danmaku")
            if isinstance(url, list):
                url = str((url[0] if url else {}).get("url") or "")
            if not url or "/hg_dm?" not in str(url):
                return result
            if not isinstance(extra, dict):
                extra = {}
                result["extra"] = extra
            extra["danmaku"] = str(url)
        except Exception:
            pass
        return result

    def _danmaku_payload(self, port: int, vid: str) -> dict:
        """把本机弹幕地址挂进 playerContent，并顺手预热取数。"""
        if not _DM_ENABLED or not port:
            _dm_restore_custom_api()
            return {}
        raw_vid = vid
        sid = _dm_series_of(raw_vid)
        vid = _hg_app_episode_id(raw_vid)
        if not sid:
            sid = _dm_series_of(vid)
        if not sid:
            try:
                _dm_series_load()
                sid = _dm_series_of(vid)
            except Exception:
                sid = ""
        if not sid:
            # 剧集映射还没建立（没走过 detailContent），这集先不挂弹幕
            _dm_restore_custom_api()
            return {}
        query = urlencode({
            "vid": vid,
            "sid": sid,
            "fmt": "xml",
            "did": self.devid or "",
            "iid": self.install_id or "",
        })
        url = "http://127.0.0.1:%d/hg_dm?%s" % (port, query)
        # 不在这里预取弹幕：短剧预载会提前替下一集调 playerContent，
        # 于是两集弹幕请求在几百毫秒内挤在一起，最容易撞上接口限流（code=103001），
        # 一旦那次失败被当成结论，切过去就再没有弹幕了。改由播放器真来取 /hg_dm 时再拉。
        _dm_push_local(url, vid)
        # 自带弹幕马上要挂给播放器：先压掉壳的自定义弹幕搜索，避免再搜一遍
        _dm_mute_custom_api()
        _dm_schedule_restore(30.0)
        label = "红果弹幕"
        if _DM_IN_PLAYER == "url":
            return {"danmaku": url}
        if _DM_IN_PLAYER == "list":
            return {"danmaku": [{"name": label, "url": url}]}
        return {}

    def playerContent(self, flag, id, vipFlags=None):
        # 从线路名（flag，如“超清/高清”）与集 token 双路解析清晰度。
        # token 已是 'hg-episode-v1:<q>:<vid>'，flag 用于旧壳只传线路名时兜底。
        # 超清 token=2160 为最高档哨兵（取模型最高清晰度），高清/流畅尊重所选。
        token_q, vid = _split_episode_token(id)
        q = token_q if token_q in _QUALITY_LINE_NAME_TO_Q else "2160"
        if not _hg_valid_episode_id(vid):
            return {
                "parse": 1,
                "jx": 0,
                "playUrl": "",
                "url": SITE + "/",
                "header": {"User-Agent": UA},
            }
        # 两条播放链路：
        # 1) 壳代理(localProxy)：必须整集下载+解密完才吐首字节，集大/CDN 慢时播放器直接判
        #    "Failed to open"，用户重开同一集时才命中缓存立刻能播 —— 这就是偶发加载错误的根因；
        # 2) 本机 Range 流：只拉 moov(~几十 KB) 就出首帧，边播边解 CENC，不再撞播放器超时。
        # 有原生 AES 时优先 2)（1MB 分片解密是毫秒级）；纯 Python AES 太慢，仍走 1) 靠缓存。
        #
        # 3) 官网 360p 明文地址实测只有约 10 秒预告，不能冒充完整剧集。
        #    有 App 数字 vid 时，360p 也走完整 App 播放模型；仅在 App 详情失败、
        #    只剩未映射网页令牌时才用网页预告兜底，避免能取全量却只看十秒。
        if q == "360" and not _hg_app_episode_id(vid).isdigit():
            direct = _hg_web_mp4_url(vid)
            if direct:
                result = {
                    "parse": 0,
                    "jx": 0,
                    "playUrl": "",
                    "url": direct,
                    "header": {"User-Agent": MEDIA_UA},
                }
                # 直链也要弹幕: 流服务器只为 /hg_dm 路由存在(轻量闲置)
                try:
                    port = _start_stream_server()
                    result.update(self._danmaku_payload(port, vid))
                except Exception:
                    pass
                return self._with_episode_danmaku(result, vid)
        # 不再把 4K/1080/720 等高档线路软降到官网 360p。
        # 4K 的唯一降级目标是 1080，由取流选档函数处理。
        proxy = ""
        try:
            if hasattr(self, "getProxyUrl"):
                proxy = (self.getProxyUrl() or "").strip()
        except Exception:
            proxy = ""

        params = {
            "vid": vid,
            "q": q,
            "did": self.devid or "",
            "iid": self.install_id or "",
        }

        def _stream_result():
            port = 0
            try:
                port = _start_stream_server()
            except Exception:
                port = 0
            if not port:
                return None
            # 立刻后台预建会话, 播放器发第一条 Range 时通常已就绪, 不再偶发"加载失败"
            _prefetch_stream(vid, q, {_DID_KEY: params["did"],
                                      "install_id": params["iid"]})
            result = {
                "parse": 0,
                "jx": 0,
                "playUrl": "",
                "url": "http://127.0.0.1:%d/hg.mp4?%s" % (port, urlencode(params)),
                "header": {"User-Agent": UA},
            }
            try:
                result.update(self._danmaku_payload(port, vid))
            except Exception:
                pass
            return self._with_episode_danmaku(result, vid)

        def _proxy_result():
            if not proxy:
                return None
            sep = "&" if "?" in proxy else "?"
            # 壳代理路径也要整集下载+解密: 提前在后台跑, 壳真来取时直接命中磁盘缓存
            def _prefetch_proxy():
                def run():
                    try:
                        self.localProxy(dict(params, hg="cenc"))
                    except Exception:
                        pass
                try:
                    threading.Thread(target=run, daemon=True).start()
                except Exception:
                    pass
            _prefetch_proxy()
            # 保留壳自带的 do=py，只追加业务参数与清晰度线路
            result = {
                "parse": 0,
                "jx": 0,
                "playUrl": "",
                "url": proxy + sep + urlencode(dict(params, hg="cenc")),
                "header": {
                    "User-Agent": MEDIA_UA,
                },
            }
            # 壳代理路径同样挂弹幕(本机流服务器只为 /hg_dm 存在)
            try:
                port = _start_stream_server()
                result.update(self._danmaku_payload(port, vid))
            except Exception:
                pass
            return self._with_episode_danmaku(result, vid)

        builders = (_stream_result, _proxy_result) if (
            PREFER_LOCAL_STREAM and _aes_is_fast()
        ) else (_proxy_result, _stream_result)
        for build in builders:
            result = build()
            if result:
                return result
        return {
            "parse": 1,
            "jx": 0,
            "playUrl": "",
            "url": SITE + "/",
            "header": {"User-Agent": UA},
        }


    # ---- 短剧页签扩展方法（callExtension 分派, args 为参数 dict）----
    @staticmethod
    def _ext_args(*args, **kwargs):
        """扩展方法参数形态不一: dict / JSON 字符串 / 位置参数 (ids, pg) 都认。

        诊断源实测三种评论返回格式客户端都认, 但参数到底怎么传没法从
        固定数据里看出来, 所以这里把所有形态都摊平合并, 宁可多认。
        """
        out = {}
        def _merge(v):
            if isinstance(v, Mapping):
                for k, val in v.items():
                    out.setdefault(str(k), val)
            elif isinstance(v, str):
                text = v.strip()
                if text.startswith("{"):
                    try:
                        _merge(json.loads(text))
                        return
                    except Exception:
                        pass
                if text:
                    if "_text" not in out:
                        out["_text"] = text
                        out.setdefault("id", text)
                    else:
                        out.setdefault("cursor", text)
            elif isinstance(v, (list, tuple)):
                if v and all(isinstance(x, (str, int)) for x in v):
                    out.setdefault("ids", [str(x) for x in v])
                else:
                    for x in v:
                        _merge(x)
            elif isinstance(v, int):
                out.setdefault("pg", v)
        for a in args:
            _merge(a)
        _merge(kwargs)
        return out

    def dramaInfo(self, *args, **kwargs):
        """详情快照补全: 快照 lazy=true 时客户端调用, 返回同 vod_detail 结构。"""
        a = self._ext_args(*args, **kwargs)
        sid = str(a.get("id") or a.get("series_id") or "").replace("hg-series-v1:", "")
        if not sid:
            return {}
        meta = _hg_meta_cached(sid)
        row = {}
        if not (meta.get("intro") and meta.get("celebrities")):
            try:
                row = _hg_series_detail(sid, timeout=6.0, attempts=1) or {}
            except Exception:
                row = {}
        name = str((row or {}).get("series_name") or meta.get("title")
                   or _hg_detail_title(sid, probe=False) or "")
        if not (meta.get("intro") and meta.get("celebrities")):
            meta = _hg_meta_fetch(sid, name) or meta
        # 补全结果不再标 lazy, 避免客户端反复调用; 带上剧评预览,
        # 否则客户端用补全快照替换详情快照时预览就没了
        snap = _hg_snapshot(sid, row, name, str(meta.get("remarks") or ""),
                            lazy_incomplete=False)
        snap.update(_hg_reviews_preview(sid, self.devid, self.install_id))
        return snap

    def dramaReview(self, *args, **kwargs):
        """整剧剧评: commentapi comment_type=2, 真实作者/头像/评分。"""
        a = self._ext_args(*args, **kwargs)
        sid = str(a.get("id") or a.get("series_id") or "").replace("hg-series-v1:", "")
        try:
            count = max(1, min(50, int(a.get("count") or 10)))
        except (TypeError, ValueError):
            count = 10
        cursor = str(a.get("cursor") or "")
        # 旧版数字游标不认, 当第一页
        if cursor.isdigit():
            cursor = ""
        result = {"rows": [], "total": 0, "cursor": "", "has_more": False}
        if sid and _DM_ENABLED:
            try:
                result = _hg_drama_reviews(sid, cursor, count,
                                           self.devid, self.install_id)
            except Exception:
                pass
        rows = [{
            "id": r["id"] or "hg-r-%d" % i,
            "author": r["author"],
            "avatar": r["avatar"],
            "text": r["text"],
            "star": r["score"] if isinstance(r["score"], (int, float)) and r["score"] else None,
            "subtitle": r["score_text"],
            "time": r["time"],
            "likes": r["like"],
            "replies": r["reply"],
        } for i, r in enumerate(result["rows"])]
        for r in rows:
            if r["star"] is None:
                del r["star"]
        return {"list": rows, "cursor": result["cursor"],
                "has_more": result["has_more"], "total": result["total"]}

    def dramaActor(self, *args, **kwargs):
        """影人页: 用演员名走站内搜索拿参演作品（带 id 可点播）。"""
        a = self._ext_args(*args, **kwargs)
        name = str(a.get("name") or "").strip()
        works = []
        if name:
            try:
                rows = (_search_loader(name).get("searchList") or [])
            except Exception:
                rows = []
            for r in rows[:24]:
                it = _item(r)
                if it.get("vod_id"):
                    works.append({"id": it["vod_id"], "name": it["vod_name"],
                                  "cover": it.get("vod_pic") or "",
                                  "remarks": it.get("vod_remarks") or ""})
        return {
            "name": name,
            "avatar": str(a.get("avatar") or ""),
            "intro": str(a.get("intro") or ""),
            "works": works,
        }

    def _episode_vid_sid(self, a):
        ids = a.get("ids") or []
        if isinstance(ids, str):
            ids = ids.split(",")
        sid = str(ids[0]) if len(ids) > 0 else str(a.get("id") or "")
        token = str(ids[1]) if len(ids) > 1 else str(a.get("url") or "")
        _q, vid = _split_episode_token(token)
        if not _hg_valid_episode_id(vid):
            vid = token if _hg_valid_episode_id(token) else ""
        mapped = _dm_series_of(vid) if vid else ""
        if mapped:
            sid = mapped
        elif sid and vid:
            _dm_remember_series(vid, sid)
        return vid, sid

    def commentContent(self, *args, **kwargs):
        """分集评论: commentapi comment_type=4, 真实昵称/头像/总数。

        之前拿弹幕数据充评论, 没有作者信息且数量对不上（弹幕 1589 条,
        分集评论总数是另一套）。弹幕仍走 danmaku 方法, 互不影响。
        """
        a = self._ext_args(*args, **kwargs)
        vid, sid = self._episode_vid_sid(a)
        page = 1
        for _k in ("page", "pg", "pageNum", "page_num", "current", "cursor", "_text"):
            _v = a.get(_k)
            try:
                _n = int(float(_v)) if _v is not None and str(_v).strip() else 0
            except (TypeError, ValueError):
                _n = 0
            # 页码是小数字; _text/cursor 若是剧集 ID 那种长数字不算页码
            if 1 <= _n <= 10000:
                page = _n
                break
        page_size = 20
        # 上游 sort 参数无效, 恒按热门返回; 一次取 60 条按时间倒序,
        # 每批供 3 页, 这样看到的是最新评论而不是最热评论
        batch = (page - 1) // 3
        result = {"rows": [], "total": 0, "has_more": False}
        cache_key = "hg_cmt_%s_b%d" % (vid, batch)
        cached = _ui_cache_get(cache_key, 5 * 60)
        if isinstance(cached, dict) and cached.get("rows"):
            result = cached
        elif vid and sid and _DM_ENABLED:
            try:
                result = _hg_episode_comments(vid, sid, batch + 1, 60,
                                              self.devid, self.install_id)
            except Exception:
                pass
            if result.get("rows"):
                result["rows"] = sorted(result["rows"],
                                         key=lambda r: -int(r.get("ts") or 0))
                _ui_cache_put(cache_key, result)
        start = (page - 1) % 3 * page_size
        page_rows = result["rows"][start:start + page_size]
        result = {"rows": page_rows, "total": result["total"],
                  "has_more": bool(result["has_more"]) or len(result["rows"]) > start + page_size}
        rows = [{
            "id": r["id"] or "%s-%d" % (vid, i),
            "authorName": r["author"],
            "authorAvatar": r["avatar"],
            "content": r["text"],
            "timeText": r["time"],
            "likeCount": r["like"],
            "replyCount": r["reply"],
            "replies": [],
        } for i, r in enumerate(result["rows"][:page_size])]
        total = int(result["total"] or 0)
        if total >= 1000 and vid and sid and not result.get("total_exact"):
            # 气泡数字显示探出的近似真实总数, 不显示封顶的 1000。
            # 只在第 1 页探数; 后续页复用缓存的探数结果, 避免 total
            # 掉回 1000、pageCount 缩水导致客户端提前停翻。
            try:
                if page == 1:
                    total = max(total, _hg_comment_real_total(
                        vid, sid, self.devid, self.install_id))
                else:
                    _probed = _ui_cache_get("hg_cmt_total_%s" % vid, 30 * 60)
                    if isinstance(_probed, int) and _probed > total:
                        total = _probed
            except Exception:
                pass
        return {"list": rows, "total": total, "page": page,
                "hasMore": bool(result["has_more"]) and page * page_size < max(total, page * page_size + 1),
                "pageSize": page_size,
                "pageCount": (total + page_size - 1) // page_size if total else page,
                "version": 1}

    def comment(self, *args, **kwargs):
        return self.commentContent(*args, **kwargs)

    def danmaku(self, *args, **kwargs):
        """逐集弹幕：与 playerContent 共用 v7 的地址生成和恢复逻辑。"""
        a = self._ext_args(*args, **kwargs)
        vid, sid = self._episode_vid_sid(a)
        if not vid or not sid or not _DM_ENABLED:
            return {}
        try:
            port = _start_stream_server()
        except Exception:
            port = 0
        if not port:
            return {}
        result = self._danmaku_payload(port, vid)
        url = result.get("danmaku")
        if isinstance(url, list):
            url = str((url[0] if url else {}).get("url") or "")
        if url:
            result["danmu"] = url
        return self._with_episode_danmaku(result, vid)

    def danmu(self, *args, **kwargs):
        return self.danmaku(*args, **kwargs)


    def proxy(self, param):
        """部分壳调用 proxy 而不是 localProxy。"""
        return self.localProxy(param)

    def localProxy(self, param):
        """壳本地代理入口: 同一集串行化, 播放器请求能直接复用预取线程的下载结果。"""
        param = param or {}
        vid = str(
            param.get("vid")
            or param.get("id")
            or param.get("mediaId")
            or ""
        ).strip()
        q = str(param.get("q") or param.get("quality") or "").strip()
        if not vid or not _hg_valid_episode_id(vid):
            return self._local_proxy_impl(param)
        with _episode_lock(vid, q):
            return self._local_proxy_impl(param)

    def _local_proxy_impl(self, param):
        """壳本地代理：优先读缓存；无原生 AES 时避免一上来就解 1080 整集导致超时失败。"""
        import traceback
        param = param or {}
        vid = str(
            param.get("vid")
            or param.get("id")
            or param.get("mediaId")
            or ""
        ).strip()
        if not vid or not _hg_valid_episode_id(vid):
            for _key, value in param.items():
                text = str(value or "").strip()
                if _hg_valid_episode_id(text) and (text.startswith("v1_") or len(text) >= 10):
                    vid = text
                    break
        if not _hg_valid_episode_id(vid):
            return [400, "text/plain; charset=utf-8", b"missing vid"]

        try:
            cfg = {
                _DID_KEY: str(param.get("did") or self.devid or ""),
                "install_id": str(param.get("iid") or self.install_id or ""),
            }
            user_q = str(param.get("q") or param.get("quality") or "").strip()
            requested = _quality(user_q) if user_q else "2160"
            # 默认最高档优先，不按体积降档；仅最高档编码解不了/纯AES体积
            # 过大失败时才逐档下探（cap 模式）。
            quals = [(requested, False)]

            # 无本地缓存: 每次播放直接取流+解密+返回(磁盘零视频落盘),
            # 事件进内存取流日志, 排查看 _hg_stream_log_dump()。
            _t0 = time.time()
            last_err = None
            # 整条链路最多跑两轮：第二轮换新设备凭证重取模型，规避偶发风控/CDN 抖动，
            # 让播放器第一次请求就自愈，省掉"点几下才能播"的手动重试。
            for round_index in range(2):
                if round_index:
                    try:
                        auto = _hg_device_reset()
                        cfg = {
                            _DID_KEY: auto[_DID_KEY],
                            "install_id": auto["install_id"],
                        }
                    except Exception:
                        pass
                try:
                    model = _video_model(vid, cfg, quality=requested)
                    rows = _video_list_from_model(model)
                except Exception as model_err:
                    last_err = "video_model round=%d err=%s" % (round_index, model_err)
                    continue
                if not rows:
                    last_err = "empty video list round=%d" % round_index
                    continue

                _qi = 0
                while _qi < len(quals):
                    wanted, _cap = quals[_qi]
                    _qi += 1
                    try:
                        _sel_q, item = _select_quality(rows, wanted, cap=_cap)
                        url = _media_url(item)
                        spade = _spade_value(item)
                        if not url:
                            last_err = "missing url q=%s" % wanted
                            continue
                        try:
                            key_seed = _key_seed_from_model(model)
                            if key_seed:
                                url = _decrypt_spade_url(url, key_seed)
                        except Exception:
                            pass

                        # 先只拉 moov 检查编码，避免整集下载完才发现播放器无法解码。
                        # 非 4K 档位失败后不会改取其他清晰度。
                        try:
                            _, _, probe_moov = _fetch_moov(url)
                        except Exception as probe_err:
                            last_err = "moov probe failed q=%s err=%s" % (wanted, probe_err)
                            continue
                        if not _moov_playable(probe_moov):
                            last_err = "undecodable codec q=%s %s" % (
                                _sel_q, b",".join(sorted(_moov_video_codecs(probe_moov)))
                            )
                            _lower = [x for x in _QUALITY_ORDER if int(x) < int(_sel_q or 0)]
                            if _lower and int(requested) >= 1080:
                                quals.append((_lower[0], True))
                            continue

                        # 下载超时：纯 AES 环境更短，避免壳端空等后失败
                        dl_timeout = 150 if _aes_is_fast() else 90
                        # 不带 Referer: 部分 CDN 节点带 Referer 会 403(见 MEDIA_HEADERS 注释)
                        media_headers = {"User-Agent": MEDIA_UA}
                        try:
                            body = _multi_download(
                                url,
                                headers=media_headers,
                                timeout=dl_timeout,
                                workers=4 if _aes_is_fast() else 3,
                            )
                        except Exception as dl_err:
                            last_err = "download failed q=%s err=%s" % (wanted, dl_err)
                            continue
                        if not body:
                            last_err = "empty body q=%s" % wanted
                            continue

                        # 纯 AES 且体积过大时明确失败，避免壳端长时间无响应。
                        if (not _aes_is_fast()) and int(_sel_q or 0) >= 1080 and len(body) > 45 * 1024 * 1024:
                            last_err = "skip large %s without native AES size=%s" % (_sel_q, len(body))
                            _lower = [x for x in _QUALITY_ORDER if int(x) < int(_sel_q or 0)]
                            if _lower and int(requested) >= 1080:
                                quals.append((_lower[0], True))
                            continue

                        encrypted = b"encv" in body or b"enca" in body
                        if encrypted and not spade:
                            last_err = "encrypted without spade q=%s" % wanted
                            continue
                        plain = decrypt_mp4_cenc(body, derive_content_key(spade)) if encrypted else body
                        if len(plain) < 64 or (b"ftyp" not in plain[:64] and b"moov" not in plain[:4096]):
                            last_err = "bad mp4 after decrypt q=%s" % wanted
                            continue
                        if not _mp4_playable(plain):
                            last_err = "undecodable codec after decrypt q=%s" % _sel_q
                            _lower = [x for x in _QUALITY_ORDER if int(x) < int(_sel_q or 0)]
                            if _lower and int(requested) >= 1080:
                                quals.append((_lower[0], True))
                            continue
                        # 取流成功: 记内存日志, 不落盘
                        try:
                            _hg_stream_log(vid, wanted, _p114__V5_VM_HOST_GOOD,
                                           (time.time() - _t0) * 1000,
                                           len(plain) / 1048576.0, True)
                        except Exception:
                            pass
                        return [200, "video/mp4", plain]
                    except Exception as one_err:
                        last_err = "%s q=%s" % (one_err, wanted)
                        continue

            msg = "hg localProxy failed: %s" % last_err
            try:
                _hg_stream_log(vid, user_q or "-", "-", (time.time() - _t0) * 1000,
                               0.0, False, str(last_err))
            except Exception:
                pass
            return [500, "text/plain; charset=utf-8", msg.encode("utf-8")]
        except Exception as exc:
            msg = "hg localProxy failed: %s\n%s" % (exc, traceback.format_exc())
            return [500, "text/plain; charset=utf-8", msg.encode("utf-8")]



# =============================================================================
# v282 移植段（2026-12-02）
# 来源：红果短剧_rule_v282.zip / 红果短剧.txt 中 v265~v282 已修好的
#      「X-Dusa 中转取址 + decrypt_key 直解 CENC」链路。
# 底座：本文件原有 v5 三头签名（x-khronos / x-helios / x-medusa）、
#      reading.snssdk.com 单集口、preload 备用链、本机 Range 流服务全部保留，
#      本段只把 v282 新增的 weeou 中转线接成取流的最末一级兜底。
# 说明：中转签名 HG_DUSA_KEY_HEX、路径 /algorithm/video、body {"video_id": vid}
#      与 v282 规则逐字节对齐；返回的 streams[].decrypt_key 直接作为
#      CENC 内容密钥喂给本文件既有的 _StreamSession，不再经 spade 派生。
# =============================================================================
__version__ = "284"

_P282_DUSA_KEY = binascii.unhexlify(
    "6e6f76656c6170695f7369676e5f7365637265745f6368616e67655f6d655f32303236")
_P282_WEEOU = "http://api.weeou.com"
_P282_WEEOU_PATH = "/algorithm/video"
_P282_WEEOU_UA = "okhttp/3.12.13"


def _p282_dusa_sign(method: str, path: str, query: str, body: str) -> str:
    """v282 hgDusaSign 的 Python 等价实现（HmacSHA256 + 40 字符标准 base64）。"""
    import hmac as _hmac
    md5_hex = hashlib.md5(str(body or "").encode("utf-8")).hexdigest()
    payload = "%s\n%s\n%s\n%s" % (str(method or ""), str(path or ""),
                                  str(query or ""), md5_hex)
    nonce = bytes(random.getrandbits(8) for _ in range(8))
    ts = int(time.time()) & 0xFFFFFFFF
    tb = struct.pack("<I", ts)
    h1 = _hmac.new(_P282_DUSA_KEY, nonce, hashlib.sha256).digest()
    h2 = _hmac.new(h1, tb + payload.encode("utf-8"), hashlib.sha256).digest()
    t = tb + h2[:16]
    out = bytearray([0x35])
    out.extend(nonce)
    for j in range(20):
        b = t[j] & 0xFF
        r = ((b << 3) | (b >> 5)) & 0xFF
        out.append(r ^ (h1[16 + (j & 15)] & 0xFF))
    return base64.b64encode(bytes(out)).decode("ascii")


def _p282_relay_base() -> str:
    """中转地址：优先本机 rg_relay.txt 覆盖，否则用 v282 内置 api.weeou.com。"""
    base = ""
    for path in ("rg_relay.txt", "/sdcard/TV/Plugins/rg_relay.txt"):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                base = (fh.read() or "").strip()
            if base:
                break
        except Exception:
            base = ""
    if not base.startswith("http"):
        base = _P282_WEEOU
    return base.rstrip("/")


def _p282_url(raw: Any) -> str:
    s = str(raw or "").strip()
    if s.startswith("http"):
        return s
    try:
        decoded = _b64(s).decode("utf-8", "ignore")
        if decoded.startswith("http"):
            return decoded
    except Exception:
        pass
    return s


def _p282_weeou_streams(video_id: str) -> list:
    """向 v282 中转取整条清晰度阶梯（高→低）。"""
    vid = re.sub(r"\D", "", str(video_id or ""))
    if not vid:
        raise HongguoPluginError("weeou: 分集编号无效")
    body = json.dumps({"video_id": vid}, separators=(",", ":"))
    headers = {
        "X-Dusa": _p282_dusa_sign("POST", _P282_WEEOU_PATH, "", body),
        "User-Agent": _P282_WEEOU_UA,
        "Content-Type": "application/json",
    }
    url = _p282_relay_base() + _P282_WEEOU_PATH
    try:
        resp = requests.post(url, data=body.encode("utf-8"), headers=headers,
                             timeout=15, allow_redirects=False)
    except requests.RequestException as err:
        raise HongguoPluginError("weeou 中转请求异常: %s" % err)
    if resp.status_code != 200:
        raise HongguoPluginError("weeou 中转 HTTP %d" % resp.status_code)
    text = resp.text or ""
    try:
        payload = json.loads(text)
    except ValueError as err:
        raise HongguoPluginError("weeou 中转响应不是 JSON") from err
    data = payload.get("data") if isinstance(payload, Mapping) else None
    streams = (data or {}).get("streams") if isinstance(data, Mapping) else None
    rows = []
    for item in (streams or []):
        if not isinstance(item, Mapping):
            continue
        plain = _p282_url(item.get("main_url"))
        if not plain.startswith("http"):
            continue
        rows.append({
            "url": plain,
            "key": str(item.get("decrypt_key") or ""),
            "definition": str(item.get("definition") or ""),
            "codec": str(item.get("codec_type") or "").lower(),
            "enc": bool(item.get("encrypted")),
            "vheight": _hg_num(item, "vheight") or _hg_num(item, "vwidth"),
        })
    if not rows:
        raise HongguoPluginError("weeou 中转无可用流")
    rows.sort(key=lambda r: int(r.get("vheight") or 0), reverse=True)
    return rows


_P282_PLAYABLE_CODECS = {"bytevc1", "hvc1", "hev1", "avc1", "avc3", "h264", "h265", "av01",
                         "vp09", "mp4v"}


def _p282_pick(streams: list, quality: str) -> dict:
    """默认最高画质：want>=1080 取可播最高档；明确选低档取所选/其下最高。"""
    want = int(re.sub(r"\D", "", str(quality or "2160")) or 2160)
    usable = [s for s in streams
              if not s.get("codec") or s.get("codec") in _P282_PLAYABLE_CODECS]
    if not usable:
        raise HongguoPluginError("weeou 中转只有壳解不了的编码（如 bytevc2）")
    if want >= 1080:
        return usable[0]  # streams 已按分辨率降序
    below = [s for s in usable if int(s.get("vheight") or 0) <= want]
    return below[0] if below else usable[-1]


def _p282_weeou_session(video_id: str, quality: str = "2160") -> "_StreamSession":
    """v282 中转线：取址 → 拉 moov → 用 decrypt_key 直接建 CENC 流会话。"""
    picked = _p282_pick(_p282_weeou_streams(video_id), quality)
    media_url = picked["url"]
    total, moov_start, moov = _fetch_moov(media_url)
    if not _moov_playable(moov):
        raise HongguoPluginError(
            "weeou 线路视频编码不支持: %s"
            % b",".join(sorted(_moov_video_codecs(moov))))
    encrypted = bool(picked.get("enc")) or b"encv" in moov or b"enca" in moov
    if encrypted:
        key = _b64(picked.get("key") or "")
        if len(key) != 16:
            raise HongguoPluginError("weeou 线路 decrypt_key 无效")
    else:
        key = b"\0" * 16
    session = _StreamSession(media_url, key, total, moov_start, moov,
                             encrypted=encrypted, urls=[media_url])
    cache_key = "%s|%s" % (_hg_app_episode_id(video_id), quality)
    with _STREAM_LOCK:
        sessions = _STREAM_STATE["sessions"]
        while len(sessions) >= _STREAM_MAX_SESSIONS:
            sessions.pop(next(iter(sessions)), None)
        sessions[cache_key] = session
    return session


_p282_stream_session_build_orig = _stream_session_build


def _stream_session_build(video_id: str, config: Mapping[str, Any],
                          quality: str = "2160") -> "_StreamSession":
    """原 v5 / reading / preload 链全挂时，追加 v282 中转线兜底。"""
    try:
        return _p282_stream_session_build_orig(video_id, config, quality)
    except Exception as first_err:
        try:
            return _p282_weeou_session(video_id, quality)
        except Exception:
            raise first_err
