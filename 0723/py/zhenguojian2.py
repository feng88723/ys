# -*- coding: utf-8 -*-
# 真果鉴2（kuoluoss/zhenguojian 未并入站源版）——影视壳 / TVBox Python 爬虫源
#
# 上一份 zhenguojian.py 并入了红果/黄剧/蓝果；本文件单独写其余四站：
# 黄豆、黄果剧场、黄果AI、黄果旧版。站源逻辑只读核查项目 Go 核心
# （native/core/provider_huangdou*.go、provider_huangguo.go、
# provider_legacy*.go、app_categories.go）后移植，未运行其代码，
# 不抄任何账号凭证；各站均为打开即实时调用，py 内无静态剧目清单。
#
# VM 实测（2026-12-21，助手出口）：
# - 黄果AI：分类/搜索/详情/播放全通。播放走站点加密通道
#   （ECDH P-256 + HKDF + AES-GCM，协议 dx150-edge-v1，照站点
#   公开 JS edge-api-crypto.js 实现），m3u8 直拉 200。
# - 黄果旧版：访客登录/分类/列表/详情/播放全通。协议参数运行时
#   从官网前端脚本提取，不写死；播放 m3u8 200。
# - 黄豆：tideember.cc 与备用 xqjurgek.top 助手出口均连不上
#   （连接被重置），代码按项目加密 API 逻辑写好，待真机验证；
#   VIP 集只有试看时明确报错，不拿试看冒充正片。
# - 黄果剧场：huangguoai.fit 助手出口时通时 403（Cloudflare），
#   分类实测出过 40 条、分类名可解析，详情/播放未稳定验到，
#   代码带重试，待真机验证。
# 海报：黄果AI AES 加密、黄果旧版前100字节 XOR、黄果剧场需 UA，
# 统一走本地图片代理解密后出图（2026-12-21 修复无图片）。
# 真机起播/切集待回报，VM 验证不当已能播。
from __future__ import annotations
import base64
import gzip
import hashlib
import hmac
import html as _html
import json
import os
import re
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urljoin, urlparse

import requests
try:
    import urllib3 as _urllib3
    _urllib3.disable_warnings()
except Exception:
    pass
try:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM as _AESGCM
except Exception:
    Cipher = algorithms = modes = None
    _AESGCM = None
try:
    from Crypto.Cipher import AES as _CryptoAES
except Exception:
    _CryptoAES = None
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

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/120 Safari/537.36")
_IOS_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) "
           "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.6 "
           "Mobile/15E148 Safari/604.1")
_SESS = requests.Session()


def _get(url, headers=None, timeout=20):
    h = {"User-Agent": _UA, "Accept-Language": "zh-CN,zh;q=0.9"}
    if headers:
        h.update(headers)
    return _SESS.get(url, headers=h, timeout=timeout)


def _item(vid, name, pic, remark):
    return {"vod_id": vid, "vod_name": name or "", "vod_pic": _pic_url(pic),
            "vod_remarks": remark or ""}



# ---------- 海报本地代理 ----------
# 黄果AI/黄果旧版海报是加密字节（AES-CBC / 前100字节XOR），黄果剧场
# 海报无浏览器 UA 返回 403，壳子直接加载 vod_pic 会空白。统一走本地
# 代理：拉取（带 UA/Referer）-> 解密 -> 以正常图片返回。
_PIC_STATE = {"port": 0, "cache": {}}
_PIC_AES_KEY = b"f5d965df75336270"
_PIC_AES_IV = b"97b60394abc2fbe1"
_PIC_XOR_KEY = b"2019ysapp7527"


def _pic_is_image(data):
    return (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n"
            or data[:6] in (b"GIF87a", b"GIF89a")
            or (len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP")
            or (len(data) >= 12 and data[4:8] == b"ftyp"))


def _pic_content_type(data):
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return "application/octet-stream"


def _aes_cbc_decrypt_raw(blob, key, iv):
    # 无 cryptography/pycryptodome 时的纯 Python AES 解密兜底
    try:
        return _aes_cbc_decrypt(blob, key, iv)
    except Exception:
        pass
    sbox_inv = []
    p = q = 1
    sbox = [0] * 256
    while True:
        p = p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        x = q
        y = ((x << 1) | (x >> 7)) & 0xFF
        x ^= y
        y = ((y << 1) | (y >> 7)) & 0xFF
        x ^= y
        y = ((y << 1) | (y >> 7)) & 0xFF
        x ^= y
        y = ((y << 1) | (y >> 7)) & 0xFF
        sbox[p] = (x ^ y ^ 0x63) & 0xFF
        if p == 1:
            break
    sbox[0] = 0x63
    inv = [0] * 256
    for i, v in enumerate(sbox):
        inv[v] = i
    rcon = [1, 2, 4, 8, 16, 32, 64, 128, 27, 54]
    nk = len(key) // 4
    nr = nk + 6
    w = [list(key[i:i + 4]) for i in range(0, len(key), 4)]
    for i in range(nk, 4 * (nr + 1)):
        t = list(w[i - 1])
        if i % nk == 0:
            t = [sbox[t[1]] ^ rcon[i // nk - 1], sbox[t[2]], sbox[t[3]], sbox[t[0]]]
        elif nk > 6 and i % nk == 4:
            t = [sbox[x] for x in t]
        w.append([w[i - nk][j] ^ t[j] for j in range(4)])

    def xtime(a):
        return ((a << 1) ^ (0x1B if a & 0x80 else 0)) & 0xFF

    def mul(a, b):
        r = 0
        while b:
            if b & 1:
                r ^= a
            a = xtime(a)
            b >>= 1
        return r

    def decrypt_block(block):
        st = [[block[c * 4 + r] for c in range(4)] for r in range(4)]

        def add_rk(rnd):
            for c in range(4):
                for r in range(4):
                    st[r][c] ^= w[rnd * 4 + c][r]
        add_rk(nr)
        for rnd in range(nr - 1, 0, -1):
            for r in range(4):
                st[r] = st[r][-r:] + st[r][:-r] if r else st[r]
            for r in range(4):
                for c in range(4):
                    st[r][c] = inv[st[r][c]]
            add_rk(rnd)
            for c in range(4):
                col = [st[r][c] for r in range(4)]
                st[0][c] = mul(col[0], 14) ^ mul(col[1], 11) ^ mul(col[2], 13) ^ mul(col[3], 9)
                st[1][c] = mul(col[0], 9) ^ mul(col[1], 14) ^ mul(col[2], 11) ^ mul(col[3], 13)
                st[2][c] = mul(col[0], 13) ^ mul(col[1], 9) ^ mul(col[2], 14) ^ mul(col[3], 11)
                st[3][c] = mul(col[0], 11) ^ mul(col[1], 13) ^ mul(col[2], 9) ^ mul(col[3], 14)
        for r in range(4):
            st[r] = st[r][-r:] + st[r][:-r] if r else st[r]
        for r in range(4):
            for c in range(4):
                st[r][c] = inv[st[r][c]]
        add_rk(0)
        return bytes(st[r][c] for c in range(4) for r in range(4))

    out = b""
    prev = iv
    for i in range(0, len(blob) - 15, 16):
        blk = blob[i:i + 16]
        dec = decrypt_block(blk)
        out += bytes(a ^ b for a, b in zip(dec, prev))
        prev = blk
    if out and out[-1] <= 16:
        out = out[:-out[-1]]
    return out


def _pic_decode(data):
    if _pic_is_image(data):
        return data
    enc = data[16:] if data.startswith(b"Salted__") and len(data) > 16 else data
    try:
        plain = _aes_cbc_decrypt_raw(enc, _PIC_AES_KEY, _PIC_AES_IV)
        if _pic_is_image(plain):
            return plain
    except Exception:
        pass
    plain = bytearray(data)
    for i in range(min(100, len(plain))):
        plain[i] ^= _PIC_XOR_KEY[i % len(_PIC_XOR_KEY)]
    if _pic_is_image(bytes(plain)):
        return bytes(plain)
    return data


def _pic_fetch(url):
    cache = _PIC_STATE["cache"]
    if url in cache:
        return cache[url]
    # 不带 Referer：旧版图床带自身域名 Referer 反而 403
    r = _SESS.get(url, timeout=20, headers={
        "User-Agent": _UA,
        "Accept": "image/webp,image/jpeg,image/png,image/gif,*/*;q=0.5"})
    r.raise_for_status()
    data = _pic_decode(r.content)
    if len(cache) > 300:
        cache.clear()
    cache[url] = data
    return data


class _PicHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        try:
            qs = parse_qs(urlparse(self.path).query)
            url = unquote(qs.get("u", [""])[0])
            if not url.startswith("http"):
                raise ValueError("bad url")
            data = _pic_fetch(url)
            self.send_response(200)
            self.send_header("Content-Type", _pic_content_type(data))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "max-age=86400")
            self.end_headers()
            self.wfile.write(data)
        except Exception:
            try:
                self.send_response(502)
                self.end_headers()
            except Exception:
                pass


def _pic_url(url):
    url = str(url or "").strip()
    if not url:
        return ""
    if url.startswith("//"):
        url = "https:" + url
    if not url.startswith("http"):
        return url
    if not _PIC_STATE["port"]:
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", 0), _PicHandler)
            _PIC_STATE["port"] = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, daemon=True).start()
        except Exception:
            return url
    return "http://127.0.0.1:%d/pic?u=%s" % (_PIC_STATE["port"], quote(url, safe=""))


def _clean(s):
    return _html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def _attr(block, *names):
    for name in names:
        m = re.search(r"\b" + re.escape(name) + r"\s*=\s*[\"']([^\"']+)[\"']",
                      block or "", re.I | re.S)
        if m:
            return _html.unescape(m.group(1)).strip()
    return ""



# ---------- 纯 Python AES 兜底（壳子无 cryptography/pycryptodome 时） ----------
# 2026-12-25 修复：原版只有海报解密有纯 Python 兜底，黄豆/黄果旧版的
# CBC 加解密与黄果AI播放的 GCM 在无加密库环境直接报
# 'NoneType' object has no attribute 'new'，三站全挂。此处补齐
# AES 块加/解密 + CBC + GCM(GHASH)，有库时仍优先用库。
_AES_CACHE = {}


def _gmul_raw(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = ((a << 1) ^ (0x1B if a & 0x80 else 0)) & 0xFF
        b >>= 1
    return r


def _aes_tables():
    if "sbox" in _AES_CACHE:
        return _AES_CACHE["sbox"], _AES_CACHE["inv"]
    sbox = [0] * 256
    p = q = 1
    while True:
        p = p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)
        q ^= (q << 1) & 0xFF
        q ^= (q << 2) & 0xFF
        q ^= (q << 4) & 0xFF
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        x = q
        y = ((x << 1) | (x >> 7)) & 0xFF
        x ^= y
        y = ((y << 1) | (y >> 7)) & 0xFF
        x ^= y
        y = ((y << 1) | (y >> 7)) & 0xFF
        x ^= y
        y = ((y << 1) | (y >> 7)) & 0xFF
        sbox[p] = (x ^ y ^ 0x63) & 0xFF
        if p == 1:
            break
    sbox[0] = 0x63
    inv = [0] * 256
    for i, v in enumerate(sbox):
        inv[v] = i
    _AES_CACHE["sbox"], _AES_CACHE["inv"] = sbox, inv
    # MixColumns 查表，避免逐字节 GF 乘法循环（旧版大响应解密提速）
    for coef in (2, 3, 9, 11, 13, 14):
        _AES_CACHE[("mul", coef)] = [_gmul_raw(x, coef) for x in range(256)]
    return sbox, inv


def _aes_round_keys(key):
    ck = ("rk", key)
    if ck in _AES_CACHE:
        return _AES_CACHE[ck]
    sbox, _inv = _aes_tables()
    rcon = [1, 2, 4, 8, 16, 32, 64, 128, 27, 54, 108, 216, 171, 77]
    nk = len(key) // 4
    nr = nk + 6
    w = [list(key[i:i + 4]) for i in range(0, len(key), 4)]
    for i in range(nk, 4 * (nr + 1)):
        t = list(w[i - 1])
        if i % nk == 0:
            t = [sbox[t[1]] ^ rcon[i // nk - 1], sbox[t[2]],
                 sbox[t[3]], sbox[t[0]]]
        elif nk > 6 and i % nk == 4:
            t = [sbox[x] for x in t]
        w.append([w[i - nk][j] ^ t[j] for j in range(4)])
    _AES_CACHE[ck] = (w, nr)
    return w, nr


def _xtime(a):
    return ((a << 1) ^ (0x1B if a & 0x80 else 0)) & 0xFF


def _gmul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = _xtime(a)
        b >>= 1
    return r


def _aes_encrypt_block(block, key):
    sbox, _inv = _aes_tables()
    w, nr = _aes_round_keys(key)
    st = [[block[c * 4 + r] for c in range(4)] for r in range(4)]

    def add_rk(rnd):
        for c in range(4):
            for r in range(4):
                st[r][c] ^= w[rnd * 4 + c][r]
    add_rk(0)
    for rnd in range(1, nr + 1):
        for r in range(4):
            for c in range(4):
                st[r][c] = sbox[st[r][c]]
        for r in range(4):
            if r:
                st[r] = st[r][r:] + st[r][:r]
        if rnd < nr:
            m2 = _AES_CACHE[("mul", 2)]
            m3 = _AES_CACHE[("mul", 3)]
            for c in range(4):
                col = [st[r][c] for r in range(4)]
                st[0][c] = m2[col[0]] ^ m3[col[1]] ^ col[2] ^ col[3]
                st[1][c] = col[0] ^ m2[col[1]] ^ m3[col[2]] ^ col[3]
                st[2][c] = col[0] ^ col[1] ^ m2[col[2]] ^ m3[col[3]]
                st[3][c] = m3[col[0]] ^ col[1] ^ col[2] ^ m2[col[3]]
        add_rk(rnd)
    return bytes(st[r][c] for c in range(4) for r in range(4))


def _aes_decrypt_block(block, key):
    _sbox, inv = _aes_tables()
    w, nr = _aes_round_keys(key)
    st = [[block[c * 4 + r] for c in range(4)] for r in range(4)]

    def add_rk(rnd):
        for c in range(4):
            for r in range(4):
                st[r][c] ^= w[rnd * 4 + c][r]
    add_rk(nr)
    for rnd in range(nr - 1, 0, -1):
        for r in range(4):
            if r:
                st[r] = st[r][-r:] + st[r][:-r]
        for r in range(4):
            for c in range(4):
                st[r][c] = inv[st[r][c]]
        add_rk(rnd)
        m9 = _AES_CACHE[("mul", 9)]
        m11 = _AES_CACHE[("mul", 11)]
        m13 = _AES_CACHE[("mul", 13)]
        m14 = _AES_CACHE[("mul", 14)]
        for c in range(4):
            col = [st[r][c] for r in range(4)]
            st[0][c] = m14[col[0]] ^ m11[col[1]] ^ m13[col[2]] ^ m9[col[3]]
            st[1][c] = m9[col[0]] ^ m14[col[1]] ^ m11[col[2]] ^ m13[col[3]]
            st[2][c] = m13[col[0]] ^ m9[col[1]] ^ m14[col[2]] ^ m11[col[3]]
            st[3][c] = m11[col[0]] ^ m13[col[1]] ^ m9[col[2]] ^ m14[col[3]]
    for r in range(4):
        if r:
            st[r] = st[r][-r:] + st[r][:-r]
    for r in range(4):
        for c in range(4):
            st[r][c] = inv[st[r][c]]
    add_rk(0)
    return bytes(st[r][c] for c in range(4) for r in range(4))


def _pure_cbc_encrypt(data, key, iv):
    out, prev = b"", iv
    for i in range(0, len(data), 16):
        blk = bytes(a ^ b for a, b in zip(data[i:i + 16], prev))
        prev = _aes_encrypt_block(blk, key)
        out += prev
    return out


def _pure_cbc_decrypt(blob, key, iv):
    out, prev = b"", iv
    for i in range(0, len(blob) - 15, 16):
        blk = blob[i:i + 16]
        dec = _aes_decrypt_block(blk, key)
        out += bytes(a ^ b for a, b in zip(dec, prev))
        prev = blk
    return out


def _ghash(h, aad, ct):
    def gf_mul(x, y):
        z, v = 0, y
        for i in range(128):
            if (x >> (127 - i)) & 1:
                z ^= v
            if v & 1:
                v = (v >> 1) ^ (0xE1000000000000000000000000000000)
            else:
                v >>= 1
        return z
    hint = int.from_bytes(h, "big")
    y = 0
    for data in (aad, ct):
        for i in range(0, len(data), 16):
            blk = data[i:i + 16]
            blk = blk + b"\x00" * (16 - len(blk))
            y = gf_mul(y ^ int.from_bytes(blk, "big"), hint)
    lens = (len(aad) * 8).to_bytes(8, "big") + (len(ct) * 8).to_bytes(8, "big")
    y = gf_mul(y ^ int.from_bytes(lens, "big"), hint)
    return y.to_bytes(16, "big")


def _gcm_crypt(key, iv, data):
    # iv 12 字节（本文件两处调用均为 12 字节 nonce）
    j0 = iv + b"\x00\x00\x00\x01"
    out = b""
    ctr = int.from_bytes(j0, "big")
    for i in range(0, len(data), 16):
        ctr = (ctr & ~0xFFFFFFFF) | (((ctr & 0xFFFFFFFF) + 1) & 0xFFFFFFFF)
        ks = _aes_encrypt_block(ctr.to_bytes(16, "big"), key)
        out += bytes(a ^ b for a, b in zip(data[i:i + 16], ks))
    return out, j0


def _pure_gcm_encrypt(key, iv, plain, aad):
    aad = aad or b""
    ct, j0 = _gcm_crypt(key, iv, plain)
    h = _aes_encrypt_block(b"\x00" * 16, key)
    s = _ghash(h, aad, ct)
    tag = bytes(a ^ b for a, b in zip(s, _aes_encrypt_block(j0, key)))
    return ct + tag


def _pure_gcm_decrypt(key, iv, blob, aad):
    aad = aad or b""
    ct, tag = blob[:-16], blob[-16:]
    h = _aes_encrypt_block(b"\x00" * 16, key)
    s = _ghash(h, aad, ct)
    j0 = iv + b"\x00\x00\x00\x01"
    expect = bytes(a ^ b for a, b in zip(s, _aes_encrypt_block(j0, key)))
    if not hmac.compare_digest(expect, tag):
        raise ValueError("GCM tag mismatch")
    plain, _j0 = _gcm_crypt(key, iv, ct)
    return plain


# ---------- AES 基础（cryptography / pycryptodome / 纯 Python 兜底） ----------
def _aes_cbc_encrypt(plain, key, iv):
    pad = 16 - len(plain) % 16
    data = plain + bytes([pad]) * pad
    if Cipher is not None:
        enc = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
        return enc.update(data) + enc.finalize()
    if _CryptoAES is not None:
        return _CryptoAES.new(key, _CryptoAES.MODE_CBC, iv).encrypt(data)
    return _pure_cbc_encrypt(data, key, iv)


def _aes_cbc_decrypt(blob, key, iv):
    if Cipher is not None:
        dec = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
        plain = dec.update(blob) + dec.finalize()
    elif _CryptoAES is not None:
        plain = _CryptoAES.new(key, _CryptoAES.MODE_CBC, iv).decrypt(blob)
    else:
        plain = _pure_cbc_decrypt(blob, key, iv)
    return plain[:-plain[-1]] if plain and plain[-1] <= 16 else plain


def _aes_gcm_encrypt(key, iv, plain, aad):
    if _AESGCM is not None:
        return _AESGCM(key).encrypt(iv, plain, aad)
    if _CryptoAES is not None:
        c = _CryptoAES.new(key, _CryptoAES.MODE_GCM, nonce=iv)
        c.update(aad)
        ct, tag = c.encrypt_and_digest(plain)
        return ct + tag
    return _pure_gcm_encrypt(key, iv, plain, aad)


def _aes_gcm_decrypt(key, iv, blob, aad):
    if _AESGCM is not None:
        return _AESGCM(key).decrypt(iv, blob, aad)
    if _CryptoAES is not None:
        c = _CryptoAES.new(key, _CryptoAES.MODE_GCM, nonce=iv)
        c.update(aad)
        return c.decrypt_and_verify(blob[:-16], blob[-16:])
    return _pure_gcm_decrypt(key, iv, blob, aad)


# ======================================================================
# 黄豆（tideember.cc，加密 API；助手出口不可达，待真机验证）
# ======================================================================
_HD_HOSTS = ["https://tideember.cc", "https://xqjurgek.top"]
_HD_PLATFORM_KEY = b"7961beb44246e3012ce228d6b5ced05a"
_HD_STATE = {"host": "", "sid": uuid.uuid4().hex}


def _hd_call(path, data):
    hosts = [_HD_STATE["host"]] if _HD_STATE["host"] else list(_HD_HOSTS)
    last = None
    for host in hosts:
        try:
            rid = str(uuid.uuid4())
            sid = _HD_STATE["sid"]
            key = hmac.new(_HD_PLATFORM_KEY,
                           bytes.fromhex(rid.replace("-", "")),
                           hashlib.sha256).digest()
            plain = json.dumps({"token": "", "deviceId": sid, "data": data}).encode()
            gz = gzip.compress(plain)
            iv = os.urandom(16)
            body = iv + _aes_cbc_encrypt(gz, key, iv)
            ts = str(int(time.time()))
            sign = hashlib.sha256(
                ("Dart|%s|%s|%s|%s" % (sid, rid, ts, path)).encode()
            ).hexdigest() + "-" + ts
            r = _SESS.post(host + "/api" + path, data=body, timeout=20, verify=False, headers={
                "User-Agent": _UA, "Origin": host, "Referer": host + "/home",
                "Content-Type": "application/octet-stream", "version": "2.0.0",
                "deviceType": "web", "requestId": rid, "sessionId": sid,
                "time": ts, "sign": sign})
            if r.status_code != 200:
                raise RuntimeError("黄豆 HTTP %d" % r.status_code)
            blob = r.content
            try:
                decoded = json.loads(blob)
            except Exception:
                plain = _aes_cbc_decrypt(blob[16:], key, blob[:16])
                if plain[:2] == b"\x1f\x8b":
                    plain = gzip.decompress(plain)
                decoded = json.loads(plain)
            if isinstance(decoded, dict):
                status = str(decoded.get("status") or "")
                if status and status != "y":
                    raise RuntimeError("黄豆接口拒绝请求: " + str(
                        decoded.get("msg") or decoded.get("message") or status))
            _HD_STATE["host"] = host
            return decoded
        except Exception as e:
            last = e
    raise last or RuntimeError("黄豆不可达")


def _hd_rows(decoded):
    if isinstance(decoded, list):
        return [x for x in decoded if isinstance(x, dict)]
    if isinstance(decoded, dict):
        for k in ("list", "items", "data"):
            rows = _hd_rows(decoded.get(k))
            if rows:
                return rows
    return []


def _hd_data(decoded):
    if isinstance(decoded, dict) and isinstance(decoded.get("data"), dict):
        return decoded["data"]
    return decoded if isinstance(decoded, dict) else {}


def _hd_item(x):
    sid = str(x.get("id") or x.get("drama_id") or "").removeprefix("rp_")
    if not sid:
        return None
    remark = x.get("update_label") or x.get("corner") or ""
    if not remark and x.get("episode_count"):
        remark = "全%s集" % x["episode_count"]
    return _item("hd::" + sid, x.get("name") or x.get("title"),
                 urljoin((_HD_STATE["host"] or _HD_HOSTS[0]) + "/",
                         x.get("img_y") or x.get("img_x") or x.get("img") or x.get("cover") or ""),
                 remark)


def _hd_page(page, query=""):
    data = {"page": str(page), "page_size": "30"}
    if query:
        data["keywords"] = query
    rows = _hd_rows(_hd_call("/drama/list", data))
    items = [it for it in (_hd_item(x) for x in rows) if it]
    return items, len(rows) >= 30


def _hd_detail(sid):
    d = _hd_data(_hd_call("/drama/detail", {"id": sid}))
    eps = _hd_rows(d.get("episodes"))
    count = int(d.get("episode_count") or d.get("free_episodes") or len(eps) or 0)
    if eps:
        out = []
        for i, e in enumerate(eps, 1):
            seq = int(e.get("seq") or e.get("episode") or e.get("ep") or i)
            out.append("第%d集$hdplay::%s::%d" % (seq, sid, seq))
    else:
        out = ["第%d集$hdplay::%s::%d" % (i, sid, i) for i in range(1, count + 1)]
    return {"vod_id": "hd::" + sid, "vod_name": d.get("name") or d.get("title") or sid,
            "vod_pic": _pic_url(urljoin((_HD_STATE["host"] or _HD_HOSTS[0]) + "/",
                                d.get("img_y") or d.get("img") or d.get("cover") or "")),
            "vod_remarks": "黄豆 全%d集" % count,
            "vod_content": d.get("description") or d.get("summary") or "",
            "vod_play_from": "黄豆", "vod_play_url": "#".join(out)}


def _hd_play(sid, seq):
    d = _hd_data(_hd_call("/drama/play", {"id": sid, "seq": str(seq)}))
    media = d.get("m3u8") or d.get("url") or d.get("play_url") or d.get("playUrl") or ""
    preview = d.get("preview_m3u8") or d.get("preview_url") or ""
    if str(d.get("is_preview")).lower() in ("true", "1", "y") or \
            (preview and media == preview) or "/preview." in media:
        raise RuntimeError("黄豆该集仅试看（VIP），未取得正片")
    host = _HD_STATE["host"] or _HD_HOSTS[0]
    if not media:
        media = "%s/api/drama/hls/%s/%d/play.m3u8?line=free" % (host, quote(sid), seq)
    media = urljoin(host + "/", media)
    return {"parse": 0, "url": media,
            "header": {"Referer": host + "/home", "User-Agent": _UA}}


# ======================================================================
# 黄果剧场（huangguoai.fit，HTML 解析；助手出口 403，待真机验证）
# ======================================================================
_HV_BASE = "https://huangguoai.fit"


def _hv_cards(page_html, base):
    items, seen = [], set()
    blocks = re.findall(r"(?is)<article\b[^>]*class=[\"'][^\"']*\bvideo-card\b[^\"']*[\"'][^>]*>.*?</article>",
                        page_html)
    for block in blocks:
        m = re.search(r"(?is)href=[\"']([^\"']*/(?:series|video)/([^\"'/?#]+)[^\"']*)[\"']", block)
        if not m:
            continue
        path = m.group(1)
        kind = "series" if "/series/" in path else "video"
        sid = kind + "/" + m.group(2)
        if sid in seen:
            continue
        seen.add(sid)
        title = _attr(block, "title", "alt", "aria-label") or _clean(block)[:60]
        cover = urljoin(base, _attr(block, "data-src", "data-original", "src"))
        items.append(_item("hv::" + sid, title, cover, "黄果剧场"))
    return items


def _hv_get(url):
    # huangguoai.fit 有 Cloudflare，助手出口时通时 403，重试几次
    last = None
    for _ in range(4):
        try:
            r = _get(url, {"Referer": _HV_BASE + "/"}, timeout=30)
            if r.status_code == 200 and len(r.content) > 1000:
                return r
            last = RuntimeError("黄果剧场 HTTP %d" % r.status_code)
        except Exception as e:
            last = e
        time.sleep(1)
    raise last or RuntimeError("黄果剧场不可达")


def _hv_page(page, category=""):
    url = "%s/videos?page=%d" % (_HV_BASE, page)
    if category:
        url += "&category=" + quote(category)
    r = _hv_get(url)
    items = _hv_cards(r.text, url)
    return items, len(items) >= 20


def _hv_categories():
    try:
        r = _get(_HV_BASE + "/videos", {"Referer": _HV_BASE + "/"}, timeout=30)
        cats, seen = [], set()
        for m in re.finditer(r"(?is)<a\b([^>]*)>(.*?)</a>", r.text):
            href = _attr("<a " + m.group(1) + ">", "href")
            mm = re.search(r"[?&]category=(\d+)", href)
            name = _clean(m.group(2))
            if mm and name and len(name) <= 24 and mm.group(1) not in seen:
                seen.add(mm.group(1))
                cats.append({"type_id": "hv:" + mm.group(1), "type_name": "剧场·" + name})
        return cats
    except Exception:
        return []


def _hv_data_hls(page_html, base):
    m = re.search(r"(?is)data-hls=[\"']([^\"']+)[\"']", page_html)
    return urljoin(base, _html.unescape(m.group(1))) if m else ""


def _hv_detail(sid):
    url = _HV_BASE + "/" + sid
    r = _hv_get(url)
    body = r.text
    title_m = re.search(r"(?is)<h1[^>]*>(.*?)</h1>", body) or \
        re.search(r"(?is)<title[^>]*>(.*?)</title>", body)
    title = _clean(title_m.group(1)) if title_m else "黄果剧场"
    desc_m = re.search(r"(?is)<meta\b[^>]*(?:name|property)=[\"'](?:description|og:description)[\"'][^>]*content=[\"']([^\"']+)[\"']", body)
    eps, seen = [], set()
    if sid.startswith("video/"):
        hls = _hv_data_hls(body, url)
        if hls:
            eps = ["第1集$" + hls]
    else:
        for m in re.finditer(r"(?is)href=[\"']([^\"']*/video/([^\"'/?#]+)[^\"']*)[\"']", body):
            code = m.group(2)
            if code in seen:
                continue
            seen.add(code)
            eps.append("第%d集$hvplay::video/%s" % (len(eps) + 1, code))
        if not eps:
            hls = _hv_data_hls(body, url)
            if hls:
                eps = ["第1集$" + hls]
    pic_m = re.search(r"(?is)<meta\b[^>]*(?:property|name)=[\"']og:image[\"'][^>]*content=[\"']([^\"']+)[\"']", body) or \
        re.search(r"(?is)<img\b[^>]*(?:data-src|src)=[\"']([^\"']*cover[^\"']*)[\"']", body)
    pic = urljoin(url, _html.unescape(pic_m.group(1))) if pic_m else ""
    return {"vod_id": "hv::" + sid, "vod_name": title, "vod_pic": _pic_url(pic),
            "vod_remarks": "黄果剧场 全%d集" % len(eps),
            "vod_content": _html.unescape(desc_m.group(1)) if desc_m else "",
            "vod_play_from": "黄果剧场", "vod_play_url": "#".join(eps)}


def _hv_play(sid):
    url = _HV_BASE + "/" + sid
    r = _hv_get(url)
    hls = _hv_data_hls(r.text, url)
    if not hls:
        raise RuntimeError("黄果剧场未返回播放地址")
    return {"parse": 0, "url": hls,
            "header": {"Referer": url, "User-Agent": _UA}}


# ======================================================================
# 黄果AI（huangguoai.com + 镜像；播放走加密通道，VM 已验全通）
# ======================================================================
_HGAI_HOSTS = ["https://huangguoai.com", "https://thu.agdkczeyx.cc",
               "https://ttvoij.ediayikma.cc", "https://thu.ediayikma.cc",
               "https://pku.ediayikma.cc", "https://fdu.ediayikma.cc"]
_HGAI_CATS = [("ai-duanju", "AI短剧"), ("ai-manju", "AI漫剧"),
              ("ai-huanlian", "AI换脸"), ("ai-mogai", "AI魔改")]
_HGAI_STATE = {"host": _HGAI_HOSTS[0], "session": None}


def _hgai_get(path, referer_path="/"):
    last = None
    hosts = [_HGAI_STATE["host"]] + [h for h in _HGAI_HOSTS if h != _HGAI_STATE["host"]]
    for host in hosts:
        try:
            r = _get(host + path, {"Referer": host + referer_path}, timeout=15)
            if r.status_code == 200 and len(r.content) > 50:
                _HGAI_STATE["host"] = host
                return r
            last = RuntimeError("HTTP %d" % r.status_code)
        except Exception as e:
            last = e
    raise last or RuntimeError("黄果AI不可达")


def _hgai_item(x):
    sid = str(x.get("id") or "")
    if not sid or not x.get("title"):
        return None
    eps = x.get("episode_count") or x.get("total_episodes")
    remark = ("全%s集" % eps) if eps else "黄果AI"
    return _item("hgai::" + sid, x.get("title"), x.get("cover"), remark)


def _hgai_page(slug, page):
    r = _hgai_get("/api/videos/category/%s?sort=hot&page=%d&size=24" % (slug, page),
                  "/" + slug + "/")
    items = [it for it in (_hgai_item(x) for x in
                           ((r.json().get("data") or {}).get("items") or [])) if it]
    return items, len(items) >= 24


def _hgai_search(query, page):
    if page > 1:
        return [], False
    r = _hgai_get("/api/search?q=" + quote(query))
    data = r.json().get("data") or {}
    rows = data.get("items") if isinstance(data, dict) else []
    items = [it for it in (_hgai_item(x) for x in (rows or [])) if it]
    return items, False


def _hgai_detail(sid):
    # 分类接口条目带集数；详情页 initialData 带标题/简介/集数兜底
    title, cover, desc, count = "", "", "", 0
    try:
        r = _hgai_get("/detail/%s/" % sid)
        m = re.search(r'id="videoInitialData"[^>]*>(.*?)</script>', r.text, re.S)
        if m:
            d = json.loads(_html.unescape(m.group(1)))
            title = d.get("title") or ""
            cover = d.get("coverSrc") or d.get("posterSrc") or ""
            desc = d.get("description") or ""
            eps = d.get("epPlaySrcs") or {}
            count = len(eps)
    except Exception:
        pass
    if not count:
        # 从分类/搜索条目补集数：查一页热门匹配 id
        for slug, _name in _HGAI_CATS:
            try:
                r = _hgai_get("/api/videos/category/%s?sort=hot&page=1&size=24" % slug,
                              "/" + slug + "/")
                for x in ((r.json().get("data") or {}).get("items") or []):
                    if str(x.get("id")) == sid:
                        title = title or x.get("title") or ""
                        cover = cover or x.get("cover") or ""
                        desc = desc or x.get("description") or ""
                        count = int(x.get("episode_count") or x.get("total_episodes") or 0)
                        break
            except Exception:
                continue
            if count:
                break
    if not count:
        count = 1
    eps = ["第%d集$hgaiplay::%s::%d" % (i, sid, i) for i in range(1, count + 1)]
    return {"vod_id": "hgai::" + sid, "vod_name": title or sid,
            "vod_pic": _pic_url(cover), "vod_remarks": "黄果AI 全%d集" % count,
            "vod_content": desc, "vod_play_from": "黄果AI",
            "vod_play_url": "#".join(eps)}


# --- 加密通道（dx150-edge-v1）：ECDH P-256 纯 Python + HKDF + AES-GCM ---
_P256_P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
_P256_A = _P256_P - 3
_P256_B = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
_P256_G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
           0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)
_P256_N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551


def _p256_add(p, q):
    if p is None:
        return q
    if q is None:
        return p
    x1, y1 = p
    x2, y2 = q
    if x1 == x2 and (y1 + y2) % _P256_P == 0:
        return None
    if p == q:
        lam = (3 * x1 * x1 + _P256_A) * pow(2 * y1, -1, _P256_P) % _P256_P
    else:
        lam = (y2 - y1) * pow(x2 - x1, -1, _P256_P) % _P256_P
    x3 = (lam * lam - x1 - x2) % _P256_P
    return x3, (lam * (x1 - x3) - y1) % _P256_P


def _p256_mul(k, point):
    result = None
    addend = point
    while k:
        if k & 1:
            result = _p256_add(result, addend)
        addend = _p256_add(addend, addend)
        k >>= 1
    return result


def _b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64u(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _hkdf(ikm, salt, info, length=32):
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    out, block, i = b"", b"", 1
    while len(out) < length:
        block = hmac.new(prk, block + info + bytes([i]), hashlib.sha256).digest()
        out += block
        i += 1
    return out[:length]


def _hgai_session(host):
    now = int(time.time())
    sess = _HGAI_STATE.get("session")
    if sess and sess["host"] == host and sess["expires"] > now + 5:
        return sess
    priv = int.from_bytes(os.urandom(32), "big") % (_P256_N - 1) + 1
    pub = _p256_mul(priv, _P256_G)
    pub_bytes = b"\x04" + pub[0].to_bytes(32, "big") + pub[1].to_bytes(32, "big")
    r = _SESS.post(host + "/api/playback/request", timeout=15,
                   headers={"User-Agent": _UA, "Referer": host + "/"},
                   json={"v": 1, "type": "hello", "client_pub": _b64u(pub_bytes)})
    r.raise_for_status()
    hello = r.json()
    server_pub = _unb64u(hello["server_pub"])
    point = (int.from_bytes(server_pub[1:33], "big"),
             int.from_bytes(server_pub[33:65], "big"))
    shared = _p256_mul(priv, point)[0].to_bytes(32, "big")
    info = "\n".join(["dx150-edge-v1", "playback", hello["site"],
                      hello["kid"], hello["sid"]])
    salt = _unb64u(hello["salt"])
    sess = {"host": host, "kid": hello["kid"], "sid": hello["sid"],
            "info": info, "seq": 0,
            "offset": hello["server_time"] - now,
            "expires": now + (hello["expires_at"] - hello["server_time"]),
            "req_key": _hkdf(shared, salt, (info + "\nreq").encode()),
            "res_key": _hkdf(shared, salt, (info + "\nres").encode())}
    _HGAI_STATE["session"] = sess
    return sess


def _hgai_play(sid, ep):
    last = None
    hosts = [_HGAI_STATE["host"]] + [h for h in _HGAI_HOSTS if h != _HGAI_STATE["host"]]
    for host in hosts:
        try:
            sess = _hgai_session(host)
            sess["seq"] += 1
            seq = sess["seq"]
            ts = int(time.time()) + sess["offset"]
            iv = seq.to_bytes(12, "big")
            packet = {"request": {"method": "POST",
                                  "path": "/api/videos/%s/episodes/%d/playback" % (sid, ep),
                                  "body": "", "content_type": ""}}
            aad = "\n".join([sess["info"], "req", str(seq), str(ts)]).encode()
            ct = _aes_gcm_encrypt(sess["req_key"], iv,
                                  json.dumps(packet).encode(), aad)
            r = _SESS.post(host + "/api/playback/request", timeout=15,
                           headers={"User-Agent": _UA,
                                    "Referer": host + "/detail/%s/" % sid},
                           json={"v": 1, "type": "call", "kid": sess["kid"],
                                 "sid": sess["sid"], "seq": seq, "ts": ts,
                                 "ciphertext": _b64u(ct)})
            r.raise_for_status()
            res = r.json()
            aad2 = "\n".join([sess["info"], "res", str(seq), str(ts)]).encode()
            plain = _aes_gcm_decrypt(sess["res_key"], iv,
                                     _unb64u(res["ciphertext"]), aad2)
            inner = json.loads(plain)
            if inner.get("status") != 200:
                raise RuntimeError("黄果AI播放接口 %s" % inner.get("status"))
            data = json.loads(base64.b64decode(inner["body"]))
            streams = (data.get("data") or {}).get("streams") or {}
            url = streams.get("main") or streams.get("hevc") or ""
            if not url:
                raise RuntimeError("黄果AI未返回播放地址")
            _HGAI_STATE["host"] = host
            return {"parse": 0, "url": url,
                    "header": {"Referer": host + "/", "User-Agent": _UA}}
        except Exception as e:
            last = e
            _HGAI_STATE["session"] = None
    raise last or RuntimeError("黄果AI播放失败")


# ======================================================================
# 黄果旧版（CloudFront API，访客登录；VM 已验全通）
# ======================================================================
_LG_FRONT = "https://d2pypzndaqisk.cloudfront.net"
_LG_APIS = ["https://dr6skssi3nxbk.cloudfront.net",
            "https://d18ka9rqpfd3lo.cloudfront.net",
            "https://d37n0wjehmw08f.cloudfront.net"]
_LG_CDN = "https://sjljsla.lkkwip.cn"
_LG_STATE = {"api": "", "token": "", "dev": "", "proto": None, "tabs": None}


def _lg_protocol():
    if _LG_STATE["proto"]:
        return _LG_STATE["proto"]
    page = _get(_LG_FRONT + "/", {"User-Agent": _IOS_UA}, timeout=20).text
    m = re.search(r'src="([^"]+/main-[^"]+\.js)"', page)
    if not m:
        raise RuntimeError("黄果旧版官网未提供接口脚本")
    js = _get(urljoin(_LG_FRONT + "/", m.group(1)),
              {"User-Agent": _IOS_UA}, timeout=25).text

    def val(name):
        mm = re.search(r'["\']' + name + r'["\']\s*[:,]\s*["\']([^"\']+)["\']', js)
        return mm.group(1) if mm else ""
    proto = (val("interfaceKey"), val("parameterKey"), val("parameterIv"))
    if len(proto[1]) != 16 or len(proto[2]) != 16 or not proto[0]:
        raise RuntimeError("黄果旧版官网协议已变化")
    _LG_STATE["proto"] = proto
    return proto


def _lg_decrypt(data_str, interface_key):
    o = base64.b64decode(data_str)
    head = o[:12]
    r = interface_key.encode() + head
    half = len(r) // 2
    s = hashlib.sha256(r).digest()[8:24]
    d = hashlib.sha256(s + r[:half]).digest()
    f = hashlib.sha256(r[half:] + s).digest()
    key = d[:8] + f[8:24] + d[24:]
    iv = f[:4] + d[12:20] + f[28:]
    return _aes_cbc_decrypt(o[12:], key, iv)


def _lg_request(method, path, params=None):
    ik, pk, piv = _lg_protocol()
    if not _LG_STATE["dev"]:
        _LG_STATE["dev"] = os.urandom(8).hex().upper() + str(int(time.time() * 1000))
    dev = _LG_STATE["dev"]
    xua = ("BuildID=com.abc.Butterfly;SysType=ios;DevID=%s;Ver=1.0.0;"
           "DevType=iPhone;DeviceBrand=APPLE;DeviceModel=iPhone;"
           "SystemName=iOS;SystemVersion=18.7;Terminal=1;IsH5=1;"
           "Sid=00000000000000000000000000000000" % dev)
    apis = [_LG_STATE["api"]] if _LG_STATE["api"] else list(_LG_APIS)
    last = None
    for api in apis:
        try:
            url = api + path
            body = None
            if params is not None:
                enc = base64.b64encode(_aes_cbc_encrypt(
                    json.dumps(params, separators=(",", ":")).encode(),
                    pk.encode(), piv.encode())).decode()
                if method == "GET":
                    url += "?data=" + quote(enc, safe="")
                else:
                    body = json.dumps({"data": enc})
            h = {"User-Agent": _IOS_UA, "Accept": "application/json",
                 "temp": "test", "X-User-Agent": xua,
                 "Origin": _LG_FRONT, "Referer": _LG_FRONT + "/"}
            if _LG_STATE["token"]:
                h["Authorization"] = _LG_STATE["token"]
            if body:
                h["Content-Type"] = "application/json"
            r = _SESS.request(method, url, data=body, headers=h, timeout=20)
            env = r.json()
            code = str(env.get("code") or "")
            if code not in ("", "200", "0"):
                raise RuntimeError("黄果旧版 API %s: %s" % (code, env.get("msg")))
            data = env.get("data")
            if env.get("hash") and isinstance(data, str):
                data = json.loads(_lg_decrypt(data, ik))
            _LG_STATE["api"] = api
            return data
        except Exception as e:
            last = e
            _LG_STATE["api"] = ""
    raise last or RuntimeError("黄果旧版不可达")


def _lg_ensure_login():
    if _LG_STATE["token"]:
        return
    _lg_protocol()
    if not _LG_STATE["dev"]:
        _LG_STATE["dev"] = os.urandom(8).hex().upper() + str(int(time.time() * 1000))
    data = _lg_request("POST", "/api/app/mine/login/h5",
                       {"devID": _LG_STATE["dev"], "sysType": "ios",
                        "isAppStore": False})
    token = (data or {}).get("token") or ""
    if not token:
        raise RuntimeError("黄果旧版访客登录未返回令牌")
    _LG_STATE["token"] = token


def _lg_api(method, path, params=None):
    _lg_ensure_login()
    try:
        return _lg_request(method, path, params)
    except RuntimeError as e:
        if "5005" in str(e):
            _LG_STATE["token"] = ""
            _lg_ensure_login()
            return _lg_request(method, path, params)
        raise


def _lg_tabs():
    if _LG_STATE["tabs"]:
        return _LG_STATE["tabs"]
    data = _lg_api("GET", "/api/app/playlet-tab/all")
    rows = data.get("list") if isinstance(data, dict) else data
    tabs = [(str(t.get("id")), t.get("name") or "") for t in (rows or [])
            if t.get("id")]
    _LG_STATE["tabs"] = tabs
    return tabs


def _lg_cover(value):
    addr = str(value or "").strip()
    if not addr:
        return ""
    if addr.startswith("//"):
        return "https:" + addr
    if addr.startswith("http"):
        return addr
    addr = addr.lstrip("/")
    if addr.startswith(("upload/", "upload_01/")):
        return "https://pic.zdmhyg.cn/" + addr
    return "https://zzzznnn.lkkwip.cn/" + addr


def _lg_item(x):
    sid = str(x.get("id") or "")
    if not sid:
        return None
    total = x.get("totalEpisode") or x.get("updateEpisode")
    return _item("lg2::" + sid, x.get("title") or x.get("name"),
                 _lg_cover(x.get("cover") or x.get("horizontalCover")),
                 ("全%s集" % total) if total else "黄果旧版")


def _lg_page(tab_id, page):
    data = _lg_api("GET", "/api/app/playlet/home/tab/" + quote(tab_id),
                   {"pageNumber": str(page), "pageSize": "30",
                    "tabSortType": "1"})
    rows = (data or {}).get("list") or []
    items = [it for it in (_lg_item(x) for x in rows) if it]
    return items, len(rows) >= 30


def _lg_detail(sid):
    d = _lg_api("GET", "/api/app/playlet/detail/" + quote(sid)) or {}
    chapters = d.get("chapters") or []
    if not chapters:
        chapters = _lg_api("GET", "/api/app/playlet-chapter/list/" + quote(sid)) or []
    eps = []
    for i, c in enumerate(chapters, 1):
        seq = int(c.get("currentEpisode") or i)
        vu = c.get("videoUrl") or c.get("url") or ""
        eps.append("第%d集$lg2play::%s" % (seq, quote(str(vu), safe="")))
    return {"vod_id": "lg2::" + sid, "vod_name": d.get("title") or d.get("name") or sid,
            "vod_pic": _pic_url(_lg_cover(d.get("cover") or d.get("horizontalCover"))),
            "vod_remarks": "黄果旧版 全%d集" % len(eps),
            "vod_content": d.get("summary") or d.get("desc") or "",
            "vod_play_from": "黄果旧版", "vod_play_url": "#".join(eps)}


def _lg_play(vu):
    _lg_ensure_login()
    if vu.startswith("http"):
        url = vu
    else:
        api = _LG_STATE["api"] or _LG_APIS[0]
        url = (api + "/api/app/vid/h5/m3u8/" + vu.strip("/") +
               "?token=" + quote(_LG_STATE["token"], safe="") +
               "&c=" + quote(_LG_CDN, safe=""))
    return {"parse": 0, "url": url,
            "header": {"Referer": _LG_FRONT + "/", "User-Agent": _IOS_UA}}


# ======================================================================
# Spider 入口
# ======================================================================
class Spider(_BaseSpider):
    def getName(self):
        return "真果鉴2"

    def init(self, extend=""):
        return None

    def _classes(self):
        classes = [{"type_id": "hgai:" + slug, "type_name": "黄果AI·" + name}
                   for slug, name in _HGAI_CATS]
        classes.append({"type_id": "hd:all", "type_name": "黄豆"})
        classes.append({"type_id": "hv:all", "type_name": "黄果剧场"})
        # 剧场子分类与旧版 tabs 并行拉，首页不再串行等两站
        box = {}

        def _hv():
            try:
                box["hv"] = _hv_categories()
            except Exception:
                box["hv"] = []

        def _lg():
            try:
                box["lg"] = _lg_tabs()
            except Exception:
                box["lg"] = None
        ts = [threading.Thread(target=_hv, daemon=True),
              threading.Thread(target=_lg, daemon=True)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(timeout=25)
        classes.extend(box.get("hv") or [])
        if box.get("lg"):
            for tid, name in box["lg"]:
                classes.append({"type_id": "lg2:" + tid,
                                "type_name": "旧版·" + re.sub(r"^[^\w]+", "", name)})
        else:
            classes.append({"type_id": "lg2:all", "type_name": "黄果旧版"})
        return classes

    def _home_list(self):
        try:
            items, _ = _hgai_page("ai-duanju", 1)
            return items[:30]
        except Exception:
            return []

    def homeContent(self, filter):
        return {"class": self._classes(), "list": self._home_list()}

    def homeVideoContent(self):
        return {"list": self._home_list()}

    def categoryContent(self, tid, pg, filter, extend):
        try:
            page = max(1, int(pg))
        except Exception:
            page = 1
        items, has_more = [], False
        try:
            if tid.startswith("hgai:"):
                items, has_more = _hgai_page(tid[5:], page)
            elif tid == "hd:all":
                items, has_more = _hd_page(page)
            elif tid == "hv:all":
                items, has_more = _hv_page(page)
            elif tid.startswith("hv:"):
                items, has_more = _hv_page(page, tid[3:])
            elif tid.startswith("lg2:"):
                tab = tid[4:]
                if tab == "all":
                    tab = _lg_tabs()[0][0]
                items, has_more = _lg_page(tab, page)
        except Exception:
            items, has_more = [], False
        return {"list": items, "page": page,
                "pagecount": page + 1 if has_more else page,
                "limit": len(items), "total": 9999 if has_more else len(items)}

    def detailContent(self, ids):
        out = []
        for vid in ids:
            try:
                if vid.startswith("hd::"):
                    out.append(_hd_detail(vid[4:]))
                elif vid.startswith("hv::"):
                    out.append(_hv_detail(vid[4:]))
                elif vid.startswith("hgai::"):
                    out.append(_hgai_detail(vid[6:]))
                elif vid.startswith("lg2::"):
                    out.append(_lg_detail(vid[5:]))
            except Exception:
                continue
        return {"list": out}

    def searchContent(self, key, quick, pg="1"):
        try:
            page = max(1, int(pg))
        except Exception:
            page = 1
        items, seen = [], set()

        def add(rows):
            for it in rows:
                if it["vod_id"] not in seen:
                    seen.add(it["vod_id"])
                    items.append(it)
        # 三站并行搜索，避免串行等死站拖慢（原串行实测 17 秒）
        box = {}

        def _s_hgai():
            try:
                box["hgai"] = _hgai_search(key, page)[0]
            except Exception:
                box["hgai"] = []

        def _s_hd():
            try:
                box["hd"] = _hd_page(page, key)[0]
            except Exception:
                box["hd"] = []

        def _s_lg():
            rows_all = []
            if page == 1:
                try:
                    tabs = _lg_tabs()
                    per = [[] for _ in tabs]

                    def _one(i, tid):
                        try:
                            rows, _ = _lg_page(tid, 1)
                            per[i] = [x for x in rows
                                      if key in (x["vod_name"] or "")]
                        except Exception:
                            per[i] = []
                    ts2 = [threading.Thread(target=_one, args=(i, tid),
                                            daemon=True)
                           for i, (tid, _n) in enumerate(tabs)]
                    for t in ts2:
                        t.start()
                    for t in ts2:
                        t.join(timeout=25)
                    for rows in per:
                        rows_all.extend(rows)
                except Exception:
                    pass
            box["lg"] = rows_all
        ts = [threading.Thread(target=f, daemon=True)
              for f in (_s_hgai, _s_hd, _s_lg)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(timeout=30)
        for k in ("hgai", "hd", "lg"):
            add(box.get(k) or [])
        return {"list": items, "page": page,
                "pagecount": page, "limit": len(items), "total": len(items)}

    def playerContent(self, flag, id, vipFlags):
        try:
            if id.startswith("hdplay::"):
                _p, sid, seq = id.split("::")
                return _hd_play(sid, int(seq))
            if id.startswith("hvplay::"):
                return _hv_play(id[8:])
            if id.startswith("hgaiplay::"):
                _p, sid, ep = id.split("::")
                return _hgai_play(sid, int(ep))
            if id.startswith("lg2play::"):
                from urllib.parse import unquote
                return _lg_play(unquote(id[9:]))
            if id.startswith("http"):
                return {"parse": 0, "url": id,
                        "header": {"User-Agent": _UA}}
        except Exception as e:
            return {"parse": 0, "url": "", "header": {},
                    "error": str(e)[:200]}
        return {"parse": 0, "url": "", "header": {}}
