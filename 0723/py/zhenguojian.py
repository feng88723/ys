# -*- coding: utf-8 -*-
# 真果鉴（kuoluoss/zhenguojian 多站源 + 红果骨架版）——影视壳 / TVBox Python 爬虫源
#
# 线路来源：N3urda/hongguoTV（安卓 TV 红果短剧客户端，Kotlin，
# GPL-3.0，https://github.com/N3urda/hongguoTV）。核实其线路
# 就是红果 App 接口（fqnovel：api5-normal-sinfonlinea/b.fqnovel.com、
# reading/bookapi/bookmall、search/tab、novel/player/
# multi_video_model、directory/all_items、distribution/category/
# landpage、commentapi 等），与已有红果源同源，无独有可搬的
# 免登录线路；其独有扫码登录/收藏/云端历史/预约需账号，
# 本源不做、不抄任何凭证。
# 骨架：红果糖果版 hongguo_candy.py（官方榜单/题材分类/
# 三通道搜索/thl-sign 签名/匿名注册轮换/CENC 解密/本地
# Range 流服务/弹幕/剧评），GPL-3.0。
# 本版补多季默认带：seriesPack album 各季 + 基名搜索兜底
# 多季识别另学 zfdang/hongguo-open-player（AGPL-3.0，桌面播放器
# 前端 parseSeasonInfo/fetchRelatedSeasons，只读核查未运行其代码）：
# 季号模式扩到第X期/辑、Season/S X、括号数字、两=2；基名搜索补
# 第二页；同季多版本按精确剧名+集数择优；各季线路严格升序排列
# 展示、点季线直接换季（壳子线路区即换季入口），全季连播跨季
# 自动接播为本源在壳子线路模型下的等价实现。
# （剥完结篇/番外篇后缀、标点归一、缺失季定向探测），
# 详情每季一条线 + 全季连播线（连播不进 vod_flags，
# 短剧页签按季切换、普通详情页连播照常）。
# 打开即实时调用：分类/搜索/详情/播放/弹幕/剧评全部在运行时
# 实时请求上述 fqnovel 接口（与 hongguoTV 同款线路入口域名），
# py 里不静态抄死任何剧目/集数/播放地址清单；hongguoTV 仓库
# 本身也无可运行时拉取的线路配置文件（接口域名写在 Kotlin
# 代码里），故域名作线路入口、数据全实时。匿名设备首次运行
# 自动注册并落盘复用，播放空结果自动换设备重试。
# 本文件不含任何账号凭证或写死的设备 ID。
from __future__ import annotations
import base64
import binascii
import bisect
import hashlib
import json
import os
import random
import re
import struct
import tempfile
import concurrent.futures
import gzip
import uuid
import threading
import time
from collections.abc import Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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

# ======================================================================
# 红果 v5 播放签名（thl-sign portableSign 移植，内联单文件，无外部依赖）
# 产出 x-khronos / x-helios / x-medusa；常量表 zlib+base64 内嵌
# ======================================================================

_CONSTS_B64 = (
    "eNrcvWvPLrl1pvdXhP15Y6aKZPGgj3MwxsjMxJAmSADDCHgqqeFWt9K925Ex8H/PdfGVLNkjt+EY8MSRjd7vU1VPPVUk173um1xr"
    "8b9/6l//4tvvvvryy199+ul///T9/PbX+9NPP/1sz2//an+3109+/cP4+qv5k7+96idf+vh6f/9vf72/+9UPX/qXr7795vuffPvN"
    "13/9b37yX7/9ya/7/Mv+C742v/3m/eoXP3x3Lvj8E26xv5n7M8d/9atvv/m333/1i29+8qv+ZX/3Vf/680/W/isu+Mn33G//5Nvv"
    "fjL55f3NF859/28+ff40v/r1L/d3f/bdt+9X/PSnn/75f//E2e/++md/1XnW6zdhhFEmF/76u29/8V3/1a/2787cd3rmxZm/3H/9"
    "H3/z6/7N9zzOz2f/un93zo8xnrVL4Irvz9E//eb7L9/9MH3qP7hHGd792/H9/u6v9vrP3377lz/8+r/ZDr+75n3n27jk69+f+vkv"
    "e3gyZ2tt8736GjvPvutVR0w9xj7rM9ues8S1Uu330994r/e6R4jv1Xp7d+999b+97f/2zVf/1w/73/31F9uAe/NE3331i6++6V+f"
    "V1t7/S/7rz39H3/T55dPP+VFNm3y+476DzQ3z/8n3337q//1t9/802++spl/bsvTsOHz9Tl+vv+C5vhh/PyXX71f/sh3/ncGwj7f"
    "sC/q5zt+zp8L33w+3+fr4XP7HD7f9+f0+f5885+HG/7qq7W+3v/+269/+NU3f/ajz/R37//7R3q/+u77L//lq9+c83/K+/6GZige"
    "P03w5bvO+/8f3373uzf//q+/+fLL/eWr+V/5pb/6XcPl9Adn/sfWOsP95z+M77989eUHH/A/+TOfnhja9e62n5teyi8fSuplXzGt"
    "mEupqY/UQixzXXd85po5hhlDeFcc+9ohh9TTXfZc7X7uXt43pzdfJV69lrel9OyZ6e3w1vysEEZueaa71jekea03llGe575Gi+3N"
    "Y4Z351oj/xmzzhLCXe/Rr7HGVWer5R7PNVu/80h57173XuEaPQ1GWtoX4/VOua4x9ns9vcXNf1ZZjNRcW828wv2u1l7MI9TS6zWf"
    "lhYDctxt5FDaO1Z5rnLN8YQ9wvM8Mz15x7ZLja0+sZa0w3vRHH1eI6eSwqqz39dOo7TZHm5dR01x7rRXyqnnXsJez1Wvds8WdhmR"
    "x173vvlP6G+nQe9817fHlZ+33bnwquFNfMz9iTTg3Vp56oOJ5TXelkt4XztlTJp6hNW3kBDjlbC0q95PKnmEfsd3clGkeR9ets/+"
    "7juUdF0h1afd4dPffP4fQWeG+sdB53n6j4AO7xrresaPg85DG/1joLP+QdB5ZpzlfmmPxFO2Gfa8ZinjYbS8Dw3IuPK97zft2gMt"
    "nfa9GZGBdu21/UuCzo19Y+X/FNBJv0MYsOY+6FNFn8SdLvEIHPpngc7vH+mPgk79lwGdWFugyeOOOV15xdJDuq8L67lCv0K9EhZ2"
    "V8bzDD22xuCfbd1xzYS5PqPnsp8rhBLrc+2x5t2DX8Dq3rDajnO0q406U+4Bf4MFrtXidZWNseVnMCx6rXfvDVCZJenGsBe9Zs13"
    "mbFcd5gdAEm5vYvHyWFvoGWnUMLcNV/z6vvZnZHaRrhWfa8QwUEsK7/xve+LGz4F0MzpWWm/b30LDveeAwucI7xPyKkWRugbebkN"
    "Bj4R2L1HWjwCXx05YupAMD+N2bbrrjx0u2MO7+BWTxM3Rh9XZJS3vsfTYymTG+Wx06zrHRuQyjWNRTPOt8acW5m1pSc9L2AZUrv7"
    "3DTRxEAAnJdXxB2UMFZYb965gOiA5sa+Zl53f2jI5161tXxV8POue9ApBZ+/xv3WC8QLobUIERitzrVy0bHM9SSwCwhbc/5x0BnX"
    "Hwed/LQfAZ0W+vMCgT8OOrnUfxR09j8IOtcK7yx5XjVXQLfyxvTXXrw8KF3vmwFTefF2O5KvVod+Dc8B4tPm618SdLTv+58GOmDN"
    "47cewOb+AJv0W7CR/TRw6L7/GaDz+0f6nwk6eHV8O4Si1AaXqFeZ83ohJi2+wMmGZ7SBLT3xucsFp4C0xnVdsaT2hLF7mCncmH64"
    "0tUhuIAYCDFCzqP0a11zSqBSjQNkeWMr2OEDH9ox9FXXvuYdr1JyyvxIiLCXJ4KB+KXr2q0X7POBNN0wKYxr5MWwjjcPDCtrUOb8"
    "Yp3P3BOaDcDVkHKObTRgYYT6QHvgGXO9M/UFS8KL992e/lQAFi+Yylo45/Lk6+aVM6D2NgC1jrI29EbcgQW9Cd2Qbx76CSvNMnCp"
    "Kd61FHCMQQ8fgYoBaWEgQTqjPuKBnyUTGi9cq8EH+Qckfq99Q4sq5GsFCN8KA/LFLcGEJ93hjvXODbtv4FAt4HocuU7A7b7rBVLv"
    "+0rvbHTYA3DSIHPDW/hazaXlDuQD9akC4eEewHyI/coZTsBrtApJ48XGQ5NDAJ4/Cjor/gNMB7L1I6BT2wvdnO3HQaeU8o+CzvsP"
    "y6sEY1sXYNugkRJLvMR9MxLzHveaMGnoc9EP8Rddt+KEaQLZu+V8/QvLq/hPBZ16MCd+EB1pjaqqiT7lg+rkf668iv9fAB30Lv54"
    "YIVz4KqhPIXxDqV482LYw9YrXRx2TZM+1nHH655qqDuFtvCXDKLJoH8jAJRhCSm9MpcX04baYl2w2jSgVOV68o3Jw+3zDdSNPhtM"
    "GaqlRApDH4+x1X0hfXDrgM+d4vPizvBpPU4YGSCAc8PYdkmwpwXodAQbcBdqQLDU8CBJImJtvOtByGHcICcMY9xoL6jEBSaFhogE"
    "YOK7KjoQuwxgHVALHEDQbtzjHhNjDfO++o10W4Attg7z0dsvSFafJTKSoRcwCQTlg1pD9G1UGJR/g8OtwZYwslDKgty8IFaiiQoa"
    "53nRncioesf4dGTqXeob8cy91AtWVWWgC9I12igv9AUaiY5FMiIlupyldgnkc6Hj9ryfVnZqGV4JAJZnvTfSNb8DzcZhtC/kAGVZ"
    "WuUheAFU7AilP/vT3zAAf/11/+a30zvnz08/vbDBH778+ocv/+6rL//t259/+8N3c/OnM1XXp58mtP/NiPv8KXz6aWTcxU8/vdvn"
    "T4lT/PN8+qlGnD9GceFc/Bux7bf3vn/83te5d/m493PuHa5z7+f6uHf5uHf7uHf6w3uHH7/3fe59fdw7f9z7/rj3/XHveu4dr497"
    "P3947/jj9w7n3vfHvcvHvcPHvcPHvdvHve9z7/qHt04/fut4bh0+bl0/bh0/bh3PrfP10STp3Lr94a2fH791OreOH7duHz2ZP26d"
    "Pm59f9z6+WiR6w/vnX/83s+5d/q4d/i4d/m49/Nx7/Bx7/xx7/sP711+/N753Pv5uHf8uHf9GIH1497x497l497hb/7mL/7m86cv"
    "v/zqu3UG+vf76z2/CKr336Ljb/1nuvD8ABKg/3fOfCDm9Zv9jgth4dzl7N98+81XnP0TMRyY/vnX337Rkj79LHL6T2qq/6cO/Gfh"
    "Pv/VZf/sPkdu/erP4jl+l09/8fdvdhzF7293rr6fc5dw/s7+9zm/8uTzK3+CXPvtH/Xij9/5ln/39bfzL//0GxrzDxzUEdvPmeMr"
    "OLr0Of/u8p99+8M368O3/PzL/vX3/6V/mb/8nSP5/RXnHKNNQ+xff32HeviBrudn6M7v/+y7b3GAf+uAQK29zpPQTP+pf//Lv/ss"
    "iWf5mMy8dbt/8Xe+8Z/3N7/48ktc4L//XRP91k0mR8zvuzL9/a4MOV4AYBGP/lhXtjl7vN/0r74r7chCA36wivSvsCvD3+3K8j90"
    "ZUVIJDRL++Nd2ScSCaX9/xOrtCuLQvdfYVc+f7cr/z6O6l+RjRGG9A+Y5YgQltrrv/q+1BjL549W/INpzX+9Zonu+ft2mRquEp6b"
    "/gGIhaW3kfM/3pc/y/94P9Iz/4R+jNff78e/7b6c/in9GI5Fapl6y//XNpn+5/Vjluh/jcD8rn/9s2//79NU129q6Xv3ZyH8ylzZ"
    "ScrrN+V9Ux17jvQ+6arlHITyuB6Wy5XHWM86B+93ozXGjUzbMdTfHuwhqpau/iIS33AOonnecscbGbbLPfo5GGOsj3MooTyuo52D"
    "73vde+VnpZ5QlR+P1Bffm7WGOuu1Py7MIaF07vCmfeV3//Yx1zVAltWTk8T261k2/w/9S+eNwdY///SU8SJLxyhtjSuHty0El2vD"
    "qSDf6lqpvA0l7BpZH5ujHBtx7LchgxGJq1xp7GumZ4dYVklPuNHFHL3mDm9oMI41bwRtfcfb2jsRlXO8mTevyNmnIt/4zrO3+o82"
    "qAjwGEsNNz4MBflwHtmKtAwoQ76xz/XV61t1KfKO+eKxs5/WaAhJtJ1z3plHddJNeHVB8Sox5DY7vXZ1Dt55pUGPF+Tf20cKfELr"
    "95KQzqV3PtH2o5c+uFKRuPLiSq7nqNevEJ7oibmeiXQOcyUVcXxif57JUY7RpZOjHolpzeX1fM/rW3gzrV13vBgUgZ4a/V1I/1Fv"
    "tOrmX5R22IyZOZDUtXPFCnfmyjkP926Z1nTubaSn3wlZPF4Edc6Xo7blbuNzZXryRaOU9Hp9v71+Qt8nHuZJY7aHHrrGnG9clW88"
    "qbmQ4DTralxZsYA5+MY8119ezw+GvS/uS4vXft+h1acz3O+9keC0Od0aroux3X3S7Qpv9fo7eL2TnrlWjOxhEN3vFScdF/a13gtr"
    "vGZ8+bI/wZMvNX9DvIfd9xX5WTr7puPf5prOmwOfeIf24iVG5R6ZT/Ver4vVHHOQMDxer+co148RrptBnOfdGu2xcr8aYucFBXbM"
    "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"
)
# -*- coding: utf-8 -*-
"""红果 v5 播放签名（thl-thl_sign portableSign 纯 Python 移植）。

产出 x-khronos / x-helios / x-medusa。
"""

import base64
import hashlib
import json
import struct
import time
import zlib

M32 = 0xFFFFFFFF
M64 = 0xFFFFFFFFFFFFFFFF

_CACHE = {}


def _C():
    if not _CACHE:
        _CACHE.update(json.loads(zlib.decompress(base64.b64decode(_CONSTS_B64))))
    return _CACHE


def _md5(b):
    return hashlib.md5(b).digest()


def _thl_sm3(b):
    try:
        return hashlib.new("sm3", b).digest()
    except Exception:
        return _sm3_pure(b)


_thl_SM3_IV = [0x7380166F, 0x4914B2B9, 0x172442D7, 0xDA8A0600,
           0xA96F30BC, 0x163138AA, 0xE38DEE4D, 0xB0FB0E4E]


def _rl32(x, n):
    n &= 31
    x &= M32
    return ((x << n) | (x >> ((32 - n) & 31))) & M32


def _sm3_pure(data):
    def p1(x):
        return x ^ _rl32(x, 15) ^ _rl32(x, 23)

    def p0(x):
        return x ^ _rl32(x, 9) ^ _rl32(x, 17)

    msg = bytearray(data)
    bl = len(msg) * 8
    msg.append(0x80)
    while len(msg) % 64 != 56:
        msg.append(0)
    msg += struct.pack(">Q", bl)
    v = list(_thl_SM3_IV)
    for off in range(0, len(msg), 64):
        w = list(struct.unpack(">16I", bytes(msg[off:off + 64])))
        for j in range(16, 68):
            w.append((p1(w[j - 16] ^ w[j - 9] ^ _rl32(w[j - 3], 15))
                      ^ _rl32(w[j - 13], 7) ^ w[j - 6]) & M32)
        w1 = [(w[j] ^ w[j + 4]) & M32 for j in range(64)]
        a, b, c, d, e, f, g, h = v
        for j in range(64):
            if j < 16:
                ff, gg, t = a ^ b ^ c, e ^ f ^ g, 0x79CC4519
            else:
                ff = (a & b) | (a & c) | (b & c)
                gg = (e & f) | ((~e & M32) & g)
                t = 0x7A879D8A
            ss1 = _rl32((( _rl32(a, 12) + e + _rl32(t, j % 32)) & M32), 7)
            ss2 = ss1 ^ _rl32(a, 12)
            tt1 = (ff + d + ss2 + w1[j]) & M32
            tt2 = (gg + h + ss1 + w[j]) & M32
            d, c, b, a = c, _rl32(b, 9), a, tt1
            h, g, f, e = g, _rl32(f, 19), e, p0(tt2)
        v = [(x ^ y) & M32 for x, y in zip(v, [a, b, c, d, e, f, g, h])]
    return struct.pack(">8I", *v)


def _M(v):
    return v & M32


def _re(x, n):
    return _rl32(x, n)


def _ne(x, n):
    n &= 31
    x &= M32
    return ((x >> n) | (x << ((32 - n) & 31))) & M32


def _ror32(x, n):
    return _ne(x, n)


def _le32(v):
    return struct.pack("<I", v & M32)


def _be32(v):
    return struct.pack(">I", v & M32)


def _word64(value):
    t = str(value)
    if t.lower().startswith("0x"):
        h = t[2:].rjust(16, "0")
        return [int(h[:8], 16) & M32, int(h[8:], 16) & M32]
    if not t.isdigit():
        raise ValueError("V5_INTEGER")
    hi = lo = 0
    for ch in t:
        nxt = lo * 10 + int(ch)
        hi = hi * 10 + nxt // 4294967296
        if hi > M32:
            raise ValueError("V5_INTEGER_RANGE")
        lo = nxt & M32
    return [hi & M32, lo]


def _word_number(w):
    return ((w[0] & M32) << 32) | (w[1] & M32)


def _word_xor(a, b):
    return [(a[0] ^ b[0]) & M32, (a[1] ^ b[1]) & M32]


def _word_byte(w, shift):
    return (_word_number(w) >> shift) & 255


def _word_equals(a, b):
    if a is None or b is None:
        return False
    la = list(a) if isinstance(a, (bytes, bytearray)) else list(a)
    lb = list(b) if isinstance(b, (bytes, bytearray)) else list(b)
    return la == lb


def _ror_word(w, n):
    """64 位循环右移（对应 JS ft）：高低字联动，不是各自 32 位旋转。"""
    hi, lo = w[0] & M32, w[1] & M32
    k = n & 63
    if k >= 32:
        hi, lo = lo, hi
        k -= 32
    if k == 0:
        return [hi, lo]
    return [((hi >> k) | ((lo << (32 - k)) & M32)) & M32,
            ((lo >> k) | ((hi << (32 - k)) & M32)) & M32]


def _big_read(b, off, little=False):
    chunk = b[off:off + 8]
    if len(chunk) < 8:
        chunk = chunk + bytes(8 - len(chunk))
    if little:
        return [int.from_bytes(chunk[0:4], "little"), int.from_bytes(chunk[4:8], "little")]
    return [int.from_bytes(chunk[0:4], "big"), int.from_bytes(chunk[4:8], "big")]


def _encode_word_varint(value):
    hi, lo = value[0] & M32, value[1] & M32
    out = bytearray()
    while hi or lo > 127:
        out.append((lo & 127) | 128)
        lo = ((lo >> 7) | (hi << 25)) & M32
        hi = (hi >> 7) & M32
    out.append(lo & 255)
    return bytes(out)


def _read_word_varint(data, state):
    hi = lo = 0
    shift = 0
    while True:
        if state["o"] >= len(data):
            raise ValueError("V5_PROTO_TRUNCATED")
        byte = data[state["o"]]
        state["o"] += 1
        if shift < 32:
            lo = (lo | ((byte & 127) << shift)) & M32
        else:
            hi = (hi | ((byte & 127) << (shift - 32))) & M32
        if not (byte & 128):
            break
        shift += 7
    return [hi, lo]


def _profile_varint(v):
    return _encode_word_varint(_word64(v))


def _profile_integer(field, value):
    t = str(value)
    neg = t.startswith("-")
    n = _word64(t[1:] if neg else t)
    hi = ((n[0] << 1) | (n[1] >> 31)) & M32
    lo = (n[1] << 1) & M32
    if neg and (n[0] or n[1]):
        if not lo:
            hi = (hi - 1) & M32
        lo = (lo - 1) & M32
    return _profile_varint(field * 8) + _encode_word_varint([hi, lo])


def _profile_bytes(field, value):
    d = value.encode() if isinstance(value, str) else bytes(value)
    return _profile_varint(field * 8 + 2) + _profile_varint(len(d)) + d


def _raw_checksum(data, seed=0, count=None):
    e = seed & M32
    n = len(data) if count is None else count
    for i in range(n):
        if i & 1:
            t = (e >> 5) ^ e
            v = ~(data[i] | ((e << 11) & M32))
        else:
            t = (e >> 3) ^ e
            v = data[i] ^ ((e << 7) & M32)
        e = (v ^ t) & M32
    return e


def _decode_fields(data):
    st = {"o": 0}
    fields = {}
    while st["o"] < len(data):
        tag = _word_number(_read_word_varint(data, st))
        field, wire = tag >> 3, tag & 7
        if wire == 0:
            fields[field] = _read_word_varint(data, st)
        elif wire == 2:
            ln = _word_number(_read_word_varint(data, st))
            if ln > len(data) - st["o"]:
                raise ValueError("V5_PROTO_LENGTH")
            fields[field] = data[st["o"]:st["o"] + ln]
            st["o"] += ln
        else:
            raise ValueError("V5_PROTO_WIRE")
    return fields


def _Ce(r, e):
    t = _M(r)
    for n in range(len(e)):
        if (n & 1) == 0:
            t = _M((t >> 4) ^ t ^ ((t << 6) & M32) ^ e[n])
        else:
            t = _M(~((t >> 7) ^ t ^ (e[n] | ((t << 12) & M32))))
    return t


def _Zi(r, e):
    t = r + _le32(e) + r
    n = _thl_sm3(t)
    i = (e >> 16) & 255
    o = ((i << 11) | ((e >> 24) & M32)) ^ (i >> 5) ^ i
    o = (~o) & M32
    return [n, _le32(o)]


def _Xi(r, e):
    n = len(r)
    t = bytearray(n)
    for a in range(n):
        c = (a * 4) & 28
        s = e[c]
        u = e[c + 1]
        f = (((r[a] << 4) | (r[a] >> 4)) & 255) + s
        f = (~f) ^ u
        f = (((f & 255) << 3) | ((f & 255) >> 5)) & 255
        f = (f + u) & 255
        f = (f ^ s) & 255
        t[n - a - 1] = (~f) & 255
    nn = t[n - 1] ^ t[n - 2]
    ii = t[0]
    t[0] = ((~nn) + ii) & 255
    t[1] = ((t[0] ^ t[n - 1] ^ 254) + t[1]) & 255
    t[2] = (t[2] + (((nn - ii) ^ (((t[1] << 3) | (t[1] >> 5)) & 255)) ^ 2)) & 255
    for a in range(n - 4):
        c = ((((t[a + 2] << 3) | (t[a + 2] >> 5)) & 255) ^ t[a + 1] ^ (a + 3))
        t[a + 3] = ((~c) + t[a + 3]) & 255
    t[n - 1] = (t[n - 1] ^ t[n - 2]) & 255
    o = 0
    for a in range(n - 1):
        o += t[a + 1]
    t[0] = ((t[0] ^ t[1]) + o) & 255
    return bytes(t)


def _ut(r, e, t, n, i, o, a, c):
    if r == 0:
        s = (t & n) | ((~t & M32) & i)
    elif r == 1:
        s = (t & i) | (n & (~i & M32))
    elif r == 2:
        s = t ^ n ^ i
    else:
        s = n ^ (t | (~i & M32))
    return _M(t + _rl32(_M(e + s + o + c), a))


def _public_md5_mi(r, e, t, n, Oi):
    i = [_ne(x, n) for x in Oi]
    o = [_ne(2044785403, e), _ne(3367314800, e), _ne(3955423437, e), _ne(2081443219, e)]
    a = (e + 6) & 255
    c = [_ne(431900774, a), _ne(3898181300, a), _ne(3785044590, a), _ne(1909577684, a)]
    s = [struct.unpack_from("<I", r, k * 4)[0] for k in range(16)]
    u, f, h, d = o
    rounds = [(0, [7,12,17,22]*4, 0), (1, [5,9,14,20]*4, 16), (2, [4,11,16,23]*4, 32), (3, [6,10,15,21]*4, 48)]
    for kind, shifts, off in rounds:
        for g in range(16):
            v = g & 3
            mm = s[t[off + g]]
            sh = shifts[g]
            cc = i[off + g]
            if v == 0:
                u = _ut(kind, u, f, h, d, mm, sh, cc)
            elif v == 1:
                d = _ut(kind, d, u, f, h, mm, sh, cc)
            elif v == 2:
                h = _ut(kind, h, d, u, f, mm, sh, cc)
            else:
                f = _ut(kind, f, h, d, u, mm, sh, cc)
    y = bytearray(16)
    struct.pack_into("<I", y, 0, _M(o[0] + u) ^ c[0])
    struct.pack_into("<I", y, 4, _M(o[1] + f) ^ c[1])
    struct.pack_into("<I", y, 8, _M(o[2] + h) ^ c[2])
    struct.pack_into("<I", y, 12, _M(o[3] + d) ^ c[3])
    return bytes(y) + _le32(_Nt(bytes(y)))


_ORDERS = [
    [8,1,12,11,9,6,0,4,13,7,3,2,10,5,14,15,8,3,6,14,11,9,15,5,0,1,10,13,7,4,2,12,13,3,11,1,14,11,4,12,6,8,5,7,2,9,15,10,13,7,15,3,12,0,6,5,5,1,4,11,2,14,9,10],
    [9,8,13,6,10,7,14,11,0,1,2,15,12,4,5,3,9,2,7,5,6,10,3,4,14,8,12,0,1,11,15,13,0,2,6,8,5,6,11,13,7,9,4,1,15,10,3,12,0,1,3,2,13,14,7,4,4,8,11,6,15,5,10,12],
    [10,11,7,14,9,12,2,13,3,6,15,5,0,8,1,4,10,15,12,1,14,9,4,8,2,11,0,3,6,13,5,7,3,15,14,11,1,14,13,7,12,10,8,6,5,9,4,0,3,6,4,15,7,2,12,8,8,11,13,14,5,1,9,0],
    [7,5,11,12,6,1,15,14,13,8,4,3,9,0,10,2,7,4,1,10,12,6,2,0,15,5,9,13,8,14,3,11,13,4,12,5,10,12,14,11,1,7,0,8,3,6,2,9,13,8,2,4,11,15,1,0,0,5,14,12,3,10,6,9],
    [5,8,3,6,4,2,0,12,10,7,15,9,13,11,1,14,5,15,2,1,6,4,14,11,0,8,13,10,7,12,9,3,10,15,6,8,1,6,12,3,2,5,11,7,9,4,14,13,10,7,14,15,3,0,2,11,11,8,12,6,9,1,4,13],
]

_MD5_ZI_C = [2560851803, 3874480130, 3239760911, 3714875250, 2728712785]
_MD5_ZI_SEED = [132, 150, 119, 157, 212, 21, 11, 248]


def _public_md5_zi(selector, q, b, ts, epoch, Oi):
    o = (selector & 13) * 86
    a = ((o >> 15) & 255) + ((o >> 8) & 255)
    c = _MD5_ZI_C[a]
    s = (c + epoch + 1) & 255
    u = _M(c + epoch)
    f = (u + 5) & 7
    d = bytes((y | (y << 8)) >> f & 255 for y in _MD5_ZI_SEED)
    x = q + b + ts + d + bytes.fromhex("a0010000")
    return _public_md5_mi(x, u, _ORDERS[a], s, Oi)


def _sha_rounds_a():
    return [
        [101,5,7,6,3,2,1,0,5,4,3],[96,0,6,7,5,3,2,1,5,4,4],[96,7,6,2,1,4,0,5,4,3,5],
        [99,3,6,2,4,5,1,0,0,7,6],[96,0,5,6,7,3,1,2,5,4,4],[100,2,0,3,5,4,6,7,2,1,5]]


def _sha_rounds_b():
    return [
        [100,4,0,2,5,6,1,3,0,7,7],[96,0,5,7,2,1,3,6,5,4,2],[94,3,7,0,1,2,5,6,5,4,3],
        [97,2,6,1,5,3,4,7,1,0,4],[96,1,3,4,0,6,2,5,0,7,7],[99,1,6,0,3,5,2,7,5,4,6]]


_SHA_K = [3954593711,128638146,3476129727,3759225087,1829502207,1513137086,3021657656,873991864,
          4063488879,2980414668,3435335111,1204935505,3579204574,1890078625,1464286226,4151247496,
          738688778,3658336976,4223168364,4257533696,1753874957,3866543782,2362848139,440175886,
          3437801579,1792077067,2689738519,3698437251,579197809,3585400230,1936688720,1700802668,
          1635574438,3827515774,172024131,1414414386,2296380202,1902910176,1279687304,95566771,
          3788552294,3131301048,2922607827,3275233872,386070363,4268598120,4038381384,1309670328,
          1923797261,650459709,4072464630,3025499521,1243971549,2352054946,2869640070,1029569300,
          1326462516,3548074711,1146027798,3943314385,1822977902,2640807,137919738,1605596550]

_SHA_U = [3997655695,4272070413,3565944766,3294847055,2638911426,3879464831]
_SHA_V = [2059030472,1729520903,1677982208,873419055,984304912,3005047866,2874125293,2152413264]
_SHA_SEED = [250, 69, 97, 215]


def _qi(a, b):
    n = min(len(a), len(b))
    return bytes(x ^ y for x, y in zip(a[:n], b[:n]))


def _public_sha(r, e, t, epoch, selector):
    a = selector // 3
    u = _SHA_U[a]
    f = (u + epoch + 1) & 255
    h = _M(u + epoch)
    x = [_ne(k, f) for k in _SHA_K]
    y = (h + 2) & 7
    F = bytes((k | (k << 8)) >> y & 255 for k in _SHA_SEED)
    l = r + e + t + F + bytes.fromhex("00000000000001a0")
    p = [int.from_bytes(l[k:k+4], "big") for k in range(0, len(l), 4)]
    g = p[0]
    for k in range(112):
        T = p[k+1]
        bb = p[k+14]
        A = _rl32(T,14) ^ _rl32(T,25) ^ (T >> 3)
        D = _rl32(bb,13) ^ _rl32(bb,15) ^ (bb >> 10)
        p.append(_M(g + p[k+9] + A + D))
        g = T
    v = [_ne(k, h & 31) for k in _SHA_V]
    U = _sha_rounds_b()[a]
    R = list(v)
    for k in range(U[0]):
        T = u + k
        bb = p[T & 127]
        A = ((R[U[3]] ^ R[U[4]]) & R[U[1]]) ^ R[U[3]]
        D = _rl32(R[U[1]],26) ^ _rl32(R[U[1]],21) ^ _rl32(R[U[1]],7)
        w = _M(bb + A + D + x[T & 63] + R[U[5]])
        H = _rl32(R[U[2]],30) ^ _rl32(R[U[2]],19) ^ _rl32(R[U[2]],10)
        O = (R[U[2]] & R[U[6]]) | ((R[U[2]] | R[U[6]]) & R[U[7]])
        P = _M(H + O)
        q = R[U[9]]
        R.insert(0, R.pop())
        R[U[10]] = _M(P + w)
        R[U[8]] = _M(q + w)
    L = bytearray(32)
    for k in range(8):
        struct.pack_into(">I", L, k*4, _M(R[k] + v[k]))
    L[0:16] = _qi(bytes(L[0:16]), bytes(L[16:32]))
    return bytes(L[0:16]) + _le32(_Nt(bytes(L[0:16])))


_NT_SEED = 539100192


def _Nt(r):
    e = _NT_SEED
    for t in range(12):
        n = ((e >> 3) ^ e) if (t & 1) == 0 else ((e >> 5) ^ e)
        if (t & 1) == 0:
            e = (r[t] ^ ((e << 7) & M32)) & M32
        else:
            e = (r[t] | ((e << 11) & M32)) & M32
            e = (~e) & M32
        e = (e ^ n) & M32
    return _M((e | 4) ^ 16777216)


def _third_head(selector, data, epoch):
    C = _C()
    profile = next(p for p in C["third"] if p["selector"] == selector)
    scalar = profile["publicScalar"]
    T = _tables()[selector]
    h = [_ror_word(_word64(epoch), (epoch + scalar - 1) & 63) for _ in range(8)]
    rc = [_ror_word(_word64(v), (epoch + scalar) & 63) for v in C["literalRows"]]

    padded = bytearray(data + bytes([128]) + bytes(43) + bytes(32))
    padded[126] = 1
    padded[127] = 160
    padded = bytes(padded)

    def transform(v):
        out = []
        for i in range(8):
            acc = [0, 0]
            for j in range(8):
                idx = _word_byte(v[(i - j) & 7], 56 - 8 * j)
                acc = _word_xor(acc, T[idx])
            out.append(acc)
        return out

    for index in range(2):
        block = [_big_read(padded, index * 64 + i * 8) for i in range(8)]
        if index:
            key = [h[i] for i in profile["paddedBlockKeyHashPermutation"]]
            state = list(key)
            state[profile["paddedBlockLengthXorCanonicalIndex"]] = _word_xor(
                state[profile["paddedBlockLengthXorCanonicalIndex"]], [0, 416])
        else:
            key = list(h)
            state = [_word_xor(key[i], block[profile["firstBlockInputPermutation"][i]])
                     for i in range(8)]
        for i in range(1, 11):
            key = transform(key)
            key[0] = _word_xor(key[0], rc[i])
            state = [_word_xor(v, key[j]) for j, v in enumerate(transform(state))]
        h = [_word_xor(_word_xor(h[i], state[i]), block[(i + 1) & 7]) for i in range(8)]

    packed = bytearray()
    for v in reversed(h):
        for s in (8, 24, 40, 48):
            packed.append(_word_byte(v, s))
    return bytes(packed[i] ^ packed[i + 16] for i in range(16))


def _tables():
    """返回 selector -> [256 个 word64]（每个 selector 一行 2048 字节）。"""
    C = _C()
    if "_tbl" not in C:
        cache = {}
        for selector, rows in C["tableData"]:
            raw = bytes.fromhex(rows[0])
            cache[selector] = [_big_read(raw, i * 8) for i in range(256)]
        C["_tbl"] = cache
    return C["_tbl"]


def _table_rows(selector):
    C = _C()
    key = "_rows_%d" % selector
    if key not in C:
        for sel, rows in C["tableData"]:
            if sel == selector:
                C[key] = [[_big_read(bytes.fromhex(text), i * 8) for i in range(256)]
                          for text in rows]
                break
    return C[key]


def _components(inputs):
    query_hex = inputs["queryHex"]
    body_hex = inputs["bodyHex"]
    epoch = inputs["epoch"]
    q = inputs.get("queryHashHex") or _thl_sm3(bytes.fromhex(query_hex)).hex()
    selector = inputs.get("selectorOverride")
    if selector is None:
        selector = _Ce(539167016, bytes.fromhex(q) + bytes.fromhex(body_hex) + _le32(epoch)) & 15

    if selector % 3 == 2:
        head = _public_md5_zi(selector, bytes.fromhex(q), bytes.fromhex(body_hex),
                              _le32(epoch), epoch, _C()["Oi"])[:16]
    elif selector % 3 == 0:
        head = _public_sha(bytes.fromhex(q), bytes.fromhex(body_hex), _le32(epoch), epoch, selector)[:16]
    else:
        head = _third_head(selector, bytes.fromhex(q) + bytes.fromhex(body_hex) + _le32(epoch), epoch)

    normal = inputs.get("normalJni", False)
    s = _raw_checksum(head, _NT_SEED, 12 if normal else 8)
    s = ((s | 4 | 32) ^ 16777216) & M32 if normal else ((s & ~4 & ~32) ^ 16777216) & M32
    digest = head + _le32(s)
    result = {"queryHashHex": q, "selector": selector, "mixedDigestHex": digest.hex()}

    material_hex = inputs.get("materialHex")
    if material_hex is not None:
        material = bytes.fromhex(material_hex)
        seed = _Zi(material, inputs["nonce"])
        result["prefixFlag"] = _raw_checksum(material) & 255
        result["streamSeedHex"] = seed[0].hex()
        result["streamKeyHex"] = seed[1].hex()
        if inputs.get("protoHex") is not None:
            result["xiHex"] = _Xi(bytes.fromhex(inputs["protoHex"]), seed[0]).hex()
    return result


def _extract(data):
    C = _C()
    out = bytearray()
    for plane in C["algorithm"]["planes"]:
        bits = plane["outputBitToSourceBit"]
        for word in range(len(data) // 8):
            value = 0
            for d, s in bits.items():
                value |= ((data[word * 8 + s // 8] >> (s % 8)) & 1) << int(d)
            out.append(value & 255)
            if len(out) == 31:
                return bytes(out)
    return bytes(out)


def _embed(data, coded):
    C = _C()
    out = bytearray(data)
    index = 0
    for plane in C["algorithm"]["planes"]:
        bits = plane["outputBitToSourceBit"]
        for word in range(len(data) // 8):
            for d, s in bits.items():
                at = word * 8 + s // 8
                m = 1 << (s % 8)
                out[at] = (out[at] & ~m & 255) | (((coded[index] >> int(d)) & 1) * m)
            index += 1
            if index == 31:
                return bytes(out)
    return bytes(out)


def _expand(key, box, scalar):
    out = bytearray(48)
    for i in range(16):
        out[i] = (key[i] ^ ((scalar >> ((i % 4) * 8)) & 255)) & 255
    counter = 8
    for word in range(4, 12):
        prev = 4 * (word - 1)
        a, b, c, d = out[prev:prev + 4]
        if word % 4 == 0:
            a, b, c, d = (((scalar >> (counter & 24)) ^ box[b]) & 255,
                          box[c], box[d], box[a])
        counter += 2
        for i, v in enumerate((a, b, c, d)):
            out[prev + 4 + i] = (v ^ out[prev - 12 + i]) & 255
    return bytes(out)


def _toint(v):
    return int(v, 16) if isinstance(v, str) and v.lower().startswith("0x") else int(v)


def _block(data, key, profile):
    box = bytes.fromhex(profile["publicSubstitutionHex"])
    keys = _expand(key, box, _toint(profile["keyExpansionScalar"]))
    perm = profile["permutationDerivedFromOriginalInitialState"]
    middle = profile["middleColumnPermutationDerivedFromOriginalWriteStates"]
    shift = profile["subShiftDerivedFromOriginalWriteStates"]
    state = list(data)

    def add(start):
        for r in range(4):
            for c in range(4):
                state[r * 4 + c] ^= keys[(start + r) * 4 + perm[c]]

    add(0)
    for rnd in (1, 2):
        state = [box[state[i]] for i in shift]
        if rnd == 1:
            state = [state[(i // 4) * 4 + middle[i % 4]] for i in range(16)]

            def twice(v):
                return ((v << 1) ^ (27 if v & 128 else 0)) & 255

            for c in range(4):
                total = state[c] ^ state[4 + c] ^ state[8 + c] ^ state[12 + c]
                first = state[c]
                for r in range(3):
                    state[r * 4 + c] ^= total ^ twice(state[r * 4 + c] ^ state[(r + 1) * 4 + c])
                state[12 + c] ^= total ^ twice(state[12 + c] ^ first)
        add(rnd * 4)
    for r in range(4):
        for c in range(4):
            state[r * 4 + c] ^= keys[(4 + r) * 4 + c]
    return bytes(x & 255 for x in state)


def _cipher(data, key, iv, profile):
    pad = 16 - len(data) % 16
    inp = data + bytes([pad]) * pad
    out = []
    prev = iv
    for i in range(0, len(inp), 16):
        chunk = bytes(a ^ b for a, b in zip(inp[i:i + 16], prev))
        prev = _block(chunk, key, profile)
        out.append(prev)
    return b"".join(out)


def _packet(inp):
    C = _C()
    proto = bytes.fromhex(inp["protoHex"])
    material = bytes.fromhex(inp["materialHex"])
    randoms = inp["randoms"]
    epoch = inp["epoch"]
    fields = _decode_fields(proto)

    if not _word_equals(fields.get(2), _word64(10)) \
            or not _word_equals(fields.get(3), _word64(randoms[0] * 2)) \
            or not _word_equals(fields.get(12), _word64(epoch * 2)):
        raise ValueError("V5_INPUT_BINDING")

    digest = _components({"queryHex": inp["queryHex"], "bodyHex": inp["bodyHashHex"], "epoch": epoch})
    normal = False
    if digest["mixedDigestHex"] != fields[13].hex():
        normal = True
        digest = _components({"queryHex": inp["queryHex"], "bodyHex": inp["bodyHashHex"],
                              "epoch": epoch, "normalJni": True})
    if digest["mixedDigestHex"] != fields[13].hex() \
            or digest["queryHashHex"][:12] != fields[14].hex():
        raise ValueError("V5_DIGEST_BINDING")

    nonce = randoms[1]
    stream = _components({"queryHex": inp["queryHex"], "bodyHex": inp["bodyHashHex"],
                          "epoch": epoch, "normalJni": normal,
                          "protoHex": inp["protoHex"], "materialHex": inp["materialHex"],
                          "nonce": nonce})
    prefix = fields[10]
    seed = bytes.fromhex(stream["streamKeyHex"])
    body = bytearray(prefix + bytes.fromhex(stream["xiHex"]))
    body.reverse()
    for i in range(len(body)):
        body[i] ^= seed[(~i) & 3]

    q = bytes.fromhex(digest["queryHashHex"])
    d = bytes.fromhex(digest["mixedDigestHex"])
    flags = ((q[0] & 63) << 14) | 402653185 | ((d[0] & 63) << 8)
    head = bytearray(9)
    head[0] = stream["prefixFlag"]
    struct.pack_into("<I", head, 1, randoms[2] & M32)
    struct.pack_into("<I", head, 5, flags & M32)
    tail = _le32(nonce)

    data = bytes(head) + bytes(body) + tail[2:]
    extracted = _extract(data)
    if len(extracted) != 31:
        raise ValueError("V5_EXTRACTION_SIZE")

    profiles = C["algorithm"]["cipherProfiles"]
    coded = _cipher(extracted, _md5(material[0:16]), _md5(material[16:32]), profiles[epoch & 3])
    header = bytearray(bytes([5, 0, 0, 0]) + fields[1])
    for i in range(0, 20, 4):
        struct.pack_into("<I", header, i,
                         (struct.unpack_from("<I", header, i)[0] ^ epoch) & M32)
    meta = bytearray(4)
    struct.pack_into("<H", meta, 0, nonce & 65535)
    meta[3] = len(coded) - 31
    return base64.b64encode(bytes(header) + bytes(meta) + coded[31:] + _embed(data, coded)).decode()


def _helios(epoch, public_id):
    import random as _rnd
    e = _rnd.randrange(0, 4294967296)
    t = _le32(e) + b"8662"
    n = _md5(t)
    ascii_hex = n.hex().encode("ascii")
    o = [_big_read(ascii_hex, d * 8, True) for d in range(4)]
    a = [o[0]]
    c, s = o[0], o[1]
    q = [o[2], o[3]]
    for d in range(34):
        r = _ror_word(s, 8)
        carry = r[0] + c[0]
        x = [carry & M32, (r[1] + c[1] + (1 if carry > M32 else 0)) & M32]
        x = _word_xor(x, [d, 0])
        q.append(x)
        x = _word_xor(x, _ror_word(c, 61))
        a.append(x)
        c = x
        s = q.pop(0)
    u = ("%d-%s-8662" % (epoch, public_id.decode() if isinstance(public_id, bytes) else public_id)).encode()
    flen = ((len(u) + 1 + 15) // 16) * 16
    f = bytearray([(16 - len(u) % 16) & 255] * flen)
    f[0:len(u)] = u
    out = []
    for d in range(0, flen, 16):
        x = _big_read(bytes(f), d, True)
        y = _big_read(bytes(f), d + 8, True)
        for F in range(34):
            ry = _ror_word(y, 8)
            carry = x[0] + ry[0]
            s64 = [carry & M32, (x[1] + ry[1] + (1 if carry > M32 else 0)) & M32]
            y = _word_xor(a[F], s64)
            x = _word_xor(y, _ror_word(x, 61))
        blk = struct.pack("<I", x[0]) + struct.pack("<I", x[1]) + \
              struct.pack("<I", y[0]) + struct.pack("<I", y[1])
        out.append(blk)
    return base64.b64encode(_le32(e) + b"".join(out)).decode()


def _gorgon(query, body, epoch, rnd):
    i = _le32(67764992)
    o = (_md5(query)[0:4] + (_md5(body)[0:4] if body else bytes(4))
         + bytes(4) + i + _be32(epoch))
    a = [74, 64, 22, (rnd >> 8) & 255, 71, 108, 1, rnd & 255]
    c = bytearray(_rc4(list(o), a))
    for s in range(len(c)):
        u = ((c[s] >> 4) | (c[s] << 4)) & 255
        f = c[s + 1] if s + 1 < len(c) else c[0]
        c[s] = (~(_reverse_bits(((f ^ u) & 255)) ^ 20)) & 255
    return (bytes.fromhex("8404") + bytes([rnd & 255, (rnd >> 8) & 255, 64, 1]) + bytes(c)).hex()


def _rc4(data, key):
    t = list(range(256))
    n = 0
    for o in range(256):
        n = (n + t[o] + key[o % len(key)]) & 255
        t[o] = n
    i = 0
    n = 0
    out = bytearray()
    for o in data:
        i += 1
        a = t[i]
        n += a
        c = t[n & 255]
        t[i] = c
        out.append(o ^ t[(c + c) & 255])
    return bytes(out)


def _reverse_bits(v):
    r = 0
    for i in range(8):
        r = (r << 1) | ((v >> i) & 1)
    return r


# ===== 对外入口 =====
_CONFIG_ID = base64.b64decode("NjQ2NjM3Nzk0")
_CONFIG_MATERIAL = base64.b64decode("sjwqRwog0QXcP4xEOPgnLtRtbIn/3N7dUQhpjSbpSJ0=")
_SDK_VERSION = b"v04.10.03-ml-android"

_SEQUENCE = {"n": 0}
_PROCESS_NONCE = base64.urlsafe_b64encode(__import__("os").urandom(18)).decode().rstrip("=")
_PROCESS_STARTED = int(time.time() * 1000)


def _produce(url, body, epoch, device, randoms):
    query = url[url.index("?") + 1:]
    body_hash = _md5(body) if body else bytes(16)
    _SEQUENCE["n"] += 1
    counter = _SEQUENCE["n"]
    did = str(device.get("device_id") or "")
    if not __import__("re").match(r"^[1-9][0-9]{9,23}$", did):
        raise ValueError("LOCAL_PROFILE_DEVICE")

    digest = _components({"queryHex": query.encode().hex(),
                          "bodyHex": body_hash.hex(), "epoch": epoch})
    state = (_profile_integer(1, counter) + _profile_integer(2, 694367)
             + _profile_integer(3, 694367) + _profile_integer(5, 694367))
    proto = (_profile_bytes(1, bytes.fromhex("2d4b4fca49750d433fb5ae2c226dcc56"))
             + _profile_integer(2, 5)
             + _profile_integer(3, randoms[0])
             + _profile_bytes(4, "8662")
             + _profile_bytes(5, did)
             + _profile_bytes(6, _CONFIG_ID)
             + _profile_bytes(8, _SDK_VERSION)
             + _profile_integer(9, 67764992)
             + _profile_bytes(10, bytes(8))
             + _profile_integer(12, epoch)
             + _profile_bytes(13, bytes.fromhex(digest["mixedDigestHex"]))
             + _profile_bytes(14, bytes.fromhex(digest["queryHashHex"])[:6])
             + _profile_bytes(15, state)
             # 2026-12-24 服务端查 medusa：field16 设备令牌 + field21=369，缺一空正文
             + _profile_bytes(16, "A" + _PROCESS_NONCE)
             + _profile_integer(17, epoch)
             + _profile_integer(21, 369))
    return {
        "proto": proto,
        "signature": _packet({
            "protoHex": proto.hex(),
            "materialHex": _CONFIG_MATERIAL.hex(),
            "randoms": randoms,
            "queryHex": query.encode().hex(),
            "bodyHashHex": body_hash.hex(),
            "epoch": epoch,
        }),
    }


def thl_sign_playback_v5(base: str, values: dict, body: bytes | None, now_ms: int,
                     device: dict) -> dict:
    """v5 播放签名：抖动 _rticket 直到 branchV5==0（selector&15==12），再出签名头。

    branchV5 判定：(iv & 15) === 12 才算 branch 0；否则服务端回 HTTP 200 + 0 字节。
    """
    from urllib.parse import urlencode
    body_hash = _md5(body) if body else bytes(16)
    for offset in range(1024):
        ticket = now_ms + offset
        vals = dict(values)
        vals["_rticket"] = str(ticket)
        query = urlencode(vals)
        epoch = (now_ms + offset) // 1000
        sel = _components({"queryHex": query.encode().hex(),
                           "bodyHex": body_hash.hex(), "epoch": epoch})["selector"]
        if sel != 12:
            continue
        url = base + "?" + query
        headers = thl_sign(url, body, epoch, device)
        headers["_url"] = url
        headers["_epoch"] = str(epoch)
        return headers
    raise RuntimeError("无法生成播放签名")


def thl_sign(url: str, body: bytes | None, epoch: int, device: dict) -> dict:
    """生成播放签名头。"""
    import random as _rnd
    randoms = [_rnd.randrange(0, 2147483648) for _ in range(3)]
    p = _produce(url, body, epoch, device, randoms)
    return {
        "x-gorgon": _gorgon(p["proto"] and url[url.index("?") + 1:].encode(), body, epoch,
                            _rnd.randrange(0, 65536)),
        "x-khronos": str(epoch),
        "x-ladon": base64.b64encode(_be32(epoch)).decode(),
        "x-argus": base64.b64encode(_le32(epoch)).decode(),
        "x-helios": _helios(epoch, _CONFIG_ID),
        "x-medusa": p["signature"],
    }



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
EPISODE_PREFIX = "hg-episode-v1:"
# 红果每集视频模型按清晰度返回多条独立线路（360/480/540/720/1080），
# 每条带 main_url + backup_url 双 CDN 与独立加密材料。这里把清晰度作为
# TVBox 多线路暴露；内封音/视轨在解密 _rewrite_moov 时天然全部保留。
_HG_QUALITY_LINES = (
    ("1080", "超清"),
    ("720",  "高清"),
    ("540",  "标准"),
    ("480",  "流畅"),
    ("360",  "极速"),
)
_QUALITY_LINE_NAME_TO_Q = {
    "超清": "1080", "高清": "720", "标准": "540",
    "流畅": "480", "极速": "360", "1080": "1080", "720": "720",
    "540": "540", "480": "480", "360": "360",
}


def _split_episode_token(token: str) -> tuple[str, str, str]:
    """解析分集 token 为 (清晰度, vid, series_id)。

    新格式 'hg-episode-v1:<q>:<vid>:<sid>'（sid 供弹幕用）；
    兼容旧格式 '<q>:<vid>' 与 '<vid>'，此时 sid 为空。
    """
    body = str(token or "")
    if body.startswith(EPISODE_PREFIX):
        body = body[len(EPISODE_PREFIX):]
    parts = body.split(":")
    if len(parts) >= 2 and parts[0].isdigit():
        return parts[0], parts[1], parts[2] if len(parts) > 2 else ""
    return "1080", body, ""


def _valid_vid(vid: str) -> bool:
    """分集 id 合法性：站点真实格式为 'v1_<base64url>'（如 v1_r_HyKMpi7nPH0PJzmF4PO8rpdfM），
    历史/兜底形态也可能是 10~30 位纯数字。旧实现只认纯数字，把 v1_ 前缀全判非法导致无法播放。"""
    text = str(vid or "").strip()
    if not text or len(text) > 128:
        return False
    if text.isdigit():
        return len(text) >= 10
    return bool(re.fullmatch(r"[A-Za-z0-9_\-]{6,120}", text))

# 官网搜索 SSR 固定约 10 条且几乎不认 page；用多关键词轮换实现“翻页”
_AI_MANJU_KEYWORDS = [
    "AI漫剧", "AI动画", "AI短剧", "AI动漫", "漫剧AI", "二次元AI", "AI漫画", "动画短剧",
]


# ---- 本机解密缓存 + 自动清理 ----
_HG_CACHE_DIR = None
_HG_CACHE_MAX_FILES = 8          # 最多保留集数
_HG_CACHE_MAX_BYTES = 400 * 1024 * 1024  # 总容量约 400MB
_HG_CACHE_MAX_AGE = 6 * 3600     # 超过 6 小时自动删


def _hg_cache_dir() -> str:
    global _HG_CACHE_DIR
    if _HG_CACHE_DIR and os.path.isdir(_HG_CACHE_DIR):
        return _HG_CACHE_DIR
    candidates = []
    # 优先 App 可写缓存目录（OK影视 / FongMi 常见路径）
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
    try:
        candidates.append(os.path.join(os.getcwd(), "hg_cenc_cache"))
    except Exception:
        pass
    for path in candidates:
        try:
            os.makedirs(path, exist_ok=True)
            test = os.path.join(path, ".w")
            with open(test, "wb") as fh:
                fh.write(b"1")
            os.remove(test)
            _HG_CACHE_DIR = path
            return path
        except Exception:
            continue
    _HG_CACHE_DIR = tempfile.mkdtemp(prefix="hg_cenc_")
    return _HG_CACHE_DIR


def _hg_cache_path(vid: str, quality: str) -> str:
    safe = re.sub(r"[^0-9A-Za-z_-]", "", str(vid))[:40]
    q = re.sub(r"[^0-9A-Za-z]", "", str(quality or "q"))[:8]
    return os.path.join(_hg_cache_dir(), "%s_%s.mp4" % (safe, q))


def _hg_cache_list() -> list:
    root = _hg_cache_dir()
    files = []
    try:
        now = time.time()
        for name in os.listdir(root):
            if not name.endswith(".mp4"):
                continue
            fp = os.path.join(root, name)
            if not os.path.isfile(fp):
                continue
            try:
                st = os.stat(fp)
            except Exception:
                continue
            files.append({"path": fp, "size": st.st_size, "mtime": st.st_mtime, "age": now - st.st_mtime})
    except Exception:
        return []
    files.sort(key=lambda x: x["mtime"])  # 旧 -> 新
    return files


def _hg_cache_cleanup(force: bool = False) -> None:
    """按时间 + 数量 + 体积自动清理本机缓存。"""
    try:
        files = _hg_cache_list()
        if not files and not force:
            return
        # 1) 过期删除
        remain = []
        for item in files:
            if item["age"] > _HG_CACHE_MAX_AGE or item["size"] <= 0:
                try:
                    os.remove(item["path"])
                except Exception:
                    pass
            else:
                remain.append(item)
        # 2) 超量删除最旧
        total = sum(x["size"] for x in remain)
        while remain and (len(remain) > _HG_CACHE_MAX_FILES or total > _HG_CACHE_MAX_BYTES):
            old = remain.pop(0)
            try:
                os.remove(old["path"])
            except Exception:
                pass
            total -= old["size"]
        # 3) 清理残留 tmp
        root = _hg_cache_dir()
        for name in os.listdir(root):
            if name.endswith(".tmp") or name == ".w":
                try:
                    os.remove(os.path.join(root, name))
                except Exception:
                    pass
    except Exception:
        pass


def _hg_cache_clear_all() -> None:
    try:
        root = _hg_cache_dir()
        for name in os.listdir(root):
            fp = os.path.join(root, name)
            try:
                if os.path.isfile(fp):
                    os.remove(fp)
            except Exception:
                pass
    except Exception:
        pass


def _hg_cache_get(vid: str, quality: str) -> bytes | None:
    _hg_cache_cleanup(False)
    path = _hg_cache_path(vid, quality)
    try:
        if os.path.isfile(path) and os.path.getsize(path) > 64:
            # 读时刷新 mtime，避免刚播又被当过期删
            try:
                os.utime(path, None)
            except Exception:
                pass
            with open(path, "rb") as fh:
                return fh.read()
    except Exception:
        return None
    return None


def _hg_cache_put(vid: str, quality: str, data: bytes) -> None:
    if not data or len(data) < 64:
        return
    path = _hg_cache_path(vid, quality)
    try:
        _hg_cache_cleanup(False)
        tmp = path + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
        _hg_cache_cleanup(False)
    except Exception:
        try:
            if os.path.exists(path + ".tmp"):
                os.remove(path + ".tmp")
        except Exception:
            pass




def _aes_is_fast() -> bool:
    return AES_BACKEND in ("cryptography", "pycryptodome")


def _http_get_bytes(url: str, headers: dict | None = None, timeout: int = 60) -> bytes:
    h = dict(headers or {})
    r = requests.get(url, headers=h, timeout=timeout)
    r.raise_for_status()
    return r.content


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


def _multi_download(url: str, headers: dict | None = None, timeout: int = 90, workers: int = 4) -> bytes:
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



_MANJU_KEYWORDS = [
    "漫剧", "动漫短剧", "二次元", "漫画短剧", "国漫短剧", "日漫", "动态漫", "动画剧",
]

VIDEO_URL = "https://api5-normal-sinfonlineb.fqnovel.com/novel/player/multi_video_model/v1/"
VIDEO_TAB_URL = "https://api5-normal-sinfonlineb.fqnovel.com/reading/bookapi/video_tab/multi_video_model/v1/"
SERIES_DETAIL_URL = "https://reading.snssdk.com/novel/player/video_detail/v1/"

# App 接口域名（openhongguo protocol/app.go 实测值）：
# /reading/ 与 /novel/ 请求走 api5-normal-sinfonlinea，设备注册走
# log5-applog-lq。设备不再写死：首次运行匿名注册，见下方设备档案层。
API_ORIGIN = "https://api5-normal-sinfonlinea.fqnovel.com"
REGISTER_ORIGIN = "https://log5-applog-lq.fqnovel.com"
UA = "Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
APP_UA = "com.phoenix.read/71332 (Linux; U; Android 16; zh_CN; 25053RT47C; Build/BP2A.250605.031.A3; Cronet/TTNetVersion:04657795 2026-01-23 QuicVersion:c67e9834 2025-09-08)"
MEDIA_UA = "com.phoenix.read/71332"


# ======================================================================
# 匿名设备档案层（移植 openhongguo 的注册 / 自动换设备逻辑）
# 首次运行注册一台匿名设备并把档案存进缓存目录；之后复用。
# 播放返回空结果或设备被拒时换一台新设备重试（见 _video_model）。
# ======================================================================

_HG_PROFILE = None
_HG_PROFILE_LOCK = threading.Lock()
_HG_DEVICE_RESETS = 2  # 一次调用最多更换几台匿名设备（openhongguo 默认值）


def _profile_path() -> str:
    try:
        return os.path.join(_hg_cache_dir(), "hongguo_profile.json")
    except Exception:
        return os.path.join(tempfile.gettempdir(), "hongguo_profile.json")


def _tt_encrypt(data: bytes) -> bytes:
    """tt-data 封装：74 63 05 10 00 00 + 前缀 + AES-CBC(sha512(data)+data)。

    常量与算法来自 openhongguo internal/protocol/tt_encrypt.go，
    是注册包装的算法常量，不是设备凭证。
    """
    const = bytes.fromhex(
        "4dd4c2e6b83162090e52b3c7a6733ba41cb2462b829ab58a196b39db57177524"
        "f49baf7f08e8d68d26a72e37c1a95a2f1f05a51892aef2949732b62a38aadd58"
    )
    prefix = bytes.fromhex(
        "3176c9b6d71579d7e82179c9e7cbde787b54d541bad3b15f2e8fed92293fa25a"
    )
    key_iv = hashlib.sha512(hashlib.sha512(prefix).digest() + const).digest()
    plain = hashlib.sha512(data).digest() + data
    pad = 16 - (len(plain) % 16)
    plain += bytes([pad]) * pad
    if AES_BACKEND == "cryptography":
        enc = Cipher(algorithms.AES(key_iv[:16]), modes.CBC(key_iv[16:32])).encryptor()
        encrypted = enc.update(plain) + enc.finalize()
    elif AES_BACKEND == "pycryptodome":
        encrypted = CryptoAES.new(key_iv[:16], CryptoAES.MODE_CBC, key_iv[16:32]).encrypt(plain)
    else:
        encrypted = _aes_cbc_encrypt(plain, key_iv[:16], key_iv[16:32])
    return bytes([0x74, 0x63, 0x05, 0x10, 0x00, 0x00]) + prefix + encrypted


def _register_profile() -> dict:
    """注册一台新的匿名设备，返回档案 dict（不含账号凭证）。"""
    now_ms = int(time.time() * 1000)
    cdid = str(uuid.uuid4())
    req_id = str(uuid.uuid4())
    oaid = str(uuid.uuid4())
    openudid = os.urandom(8).hex()
    header = {
        "display_name": "红果免费短剧", "update_version_code": 73932,
        "manifest_version_code": 73932, "app_version_minor": "7.3.9.32",
        "aid": 8662, "channel": "update_64", "package": "com.phoenix.read",
        "app_version": "7.3.9.32", "version_code": 73932, "os": "Android",
        "os_version": "16", "os_api": 36, "device_model": "25053RT47C",
        "device_brand": "Redmi", "device_manufacturer": "Redmi",
        "cpu_abi": "arm64-v8a", "language": "zh", "timezone": 8,
        "access": "wifi", "region": "CN", "tz_name": "Asia/Shanghai",
        "tz_offset": 28800, "cdid": cdid, "openudid": openudid,
        "clientudid": cdid, "ipv6_list": [], "sim_serial_number": [],
        "oaid": {
            "req_id": oaid, "hw_id_version_code": "0", "take_ms": "6",
            "is_track_limited": "false", "query_times": "1", "id": oaid,
            "time": str(now_ms - 200),
        },
        "oaid_may_support": True, "req_id": req_id,
        "device_platform": "android", "guest_mode": 0, "is_system_app": 0,
        "sdk_flavor": "china", "device_id": "0", "install_id": "0",
    }
    plain = (
        '{"magic_tag":"ss_app_log","header":'
        + json.dumps(header, ensure_ascii=False, separators=(",", ":"))
        + ',"_gen_time":%d}' % now_ms
    ).encode("utf-8")
    body = _tt_encrypt(gzip.compress(plain, mtime=now_ms // 1000))
    headers = {
        "User-Agent": APP_UA,
        "Content-Type": "application/octet-stream;tt-data=a",
        "log-encode-type": "gzip", "sdk-version": "2",
        "passport-sdk-version": "5051452",
        "x-vc-bdturing-sdk-version": "4.0.3.cn", "x-ss-dp": "8662",
        "X-SS-STUB": hashlib.md5(body).hexdigest().upper(),
    }
    resp = requests.post(
        REGISTER_ORIGIN + "/service/2/device_register/",
        params={"req_id": req_id, "tt_data": "a"},
        headers=headers, data=body, timeout=30,
    )
    data = resp.json()
    device_id = str(data.get("device_id_str") or "")
    install_id = str(data.get("install_id_str") or "")
    if not device_id or device_id == "0" or not install_id or install_id == "0":
        raise HongguoPluginError("匿名设备注册未返回有效 id")
    cookies = {}
    try:
        cookies = resp.cookies.get_dict() or {}
    except Exception:
        cookies = {}
    return {
        "device_id": device_id, "install_id": install_id,
        "cdid": cdid, "openudid": openudid, "cookies": cookies,
    }


def _profile_valid(prof) -> bool:
    return bool(
        isinstance(prof, dict)
        and str(prof.get("device_id") or "").isdigit()
        and str(prof.get("device_id")) != "0"
        and str(prof.get("install_id") or "").isdigit()
        and str(prof.get("install_id")) != "0"
    )


def _save_profile(prof: dict) -> None:
    try:
        with open(_profile_path(), "w", encoding="utf-8") as fh:
            json.dump(prof, fh)
    except Exception:
        pass


def _ensure_profile(force_new: bool = False) -> dict:
    """取当前匿名设备档案：内存 → 缓存文件 → 新注册。"""
    global _HG_PROFILE
    with _HG_PROFILE_LOCK:
        if not force_new and _profile_valid(_HG_PROFILE):
            return _HG_PROFILE
        if not force_new:
            try:
                with open(_profile_path(), encoding="utf-8") as fh:
                    prof = json.load(fh)
                if _profile_valid(prof):
                    _HG_PROFILE = prof
                    return prof
            except Exception:
                pass
        prof = _register_profile()
        _HG_PROFILE = prof
        _save_profile(prof)
        return prof


def _reset_profile() -> dict:
    """丢弃当前设备、注册新设备（播放空结果 / 设备被拒时）。"""
    return _ensure_profile(force_new=True)


def _device_values(prof: dict) -> dict:
    """有序设备查询参数（顺序参与签名，与 openhongguo DeviceQueryPairs 一致）。"""
    return {
        "iid": prof["install_id"], "device_id": prof["device_id"],
        "ac": "wifi", "channel": "update_64", "aid": "8662",
        "app_name": "novelread", "cdid": prof.get("cdid") or _hg_cdid(),
        "version_code": "73932", "version_name": "7.3.9.32",
        "device_platform": "android", "os": "android", "ssmix": "a",
        "device_type": "25053RT47C", "device_brand": "Redmi",
        "language": "zh", "os_api": "36", "os_version": "16",
        "manifest_version_code": "73932", "resolution": "1280*2772",
        "dpi": "520", "update_version_code": "73932",
        "host_abi": "arm64-v8a", "dragon_device_type": "phone",
        "pv_player": "73932", "compliance_status": "0",
        "need_personal_recommend": "1", "player_so_load": "1",
        "is_android_pad_screen": "0",
        "openudid": prof.get("openudid") or ("0" * 16),
    }


def _signed_request(url, values, prof, body=None, extra_headers=None, timeout=30):
    """带 v5 签名头的 App 接口请求，返回解析后的 JSON dict（失败抛异常）。"""
    signed = thl_sign_playback_v5(
        url, values, body, int(time.time() * 1000),
        {"device_id": prof["device_id"]},
    )
    signed_url = signed.pop("_url")
    signed.pop("_epoch", None)
    headers = {
        "User-Agent": APP_UA,
        "Accept": "application/json; charset=utf-8",
        "x-ss-dp": "8662", "lc": "101",
        "x-khronos": signed["x-khronos"],
        "x-helios": signed["x-helios"],
        "x-medusa": signed["x-medusa"],
    }
    cookies = prof.get("cookies") or {}
    if cookies:
        headers["Cookie"] = "; ".join("%s=%s" % (k, v) for k, v in cookies.items())
    if extra_headers:
        headers.update(extra_headers)
    if body is None:
        resp = requests.get(signed_url, headers=headers, timeout=timeout)
    else:
        resp = requests.post(signed_url, headers=headers, data=body, timeout=timeout)
    if resp.status_code != 200:
        raise HongguoPluginError("App 接口 HTTP %d" % resp.status_code)
    if not resp.content:
        raise HongguoPluginError("App 接口返回空正文")
    return resp.json()


def _api_code_ok(data) -> bool:
    return isinstance(data, dict) and str(data.get("code")) in ("0", "None")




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

def _media_url(item: Mapping[str, Any]) -> str:
    return _first(
        item.get("main_url"),
        item.get("backup_url"),
        item.get("backup_url_1"),
        item.get("play_addr"),
        item.get("url"),
    )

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

MEDIA_HEADERS = {"User-Agent": MEDIA_UA, "Referer": "https://novel.snssdk.com/"}

_STREAM_PORT_RANGE = (10010, 10030)
_STREAM_CHUNK = 1 << 20
_STREAM_HEAD_PROBE = 1 << 16
_STREAM_TTL_SECONDS = 900
_STREAM_MAX_SESSIONS = 4
_STREAM_INFLIGHT_WAIT = 60
_STREAM_STATE: dict[str, Any] = {"port": 0, "server": None, "sessions": {}, "inflight": {}}
_STREAM_LOCK = threading.RLock()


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


def _range_get(url: str, start: int, end: int) -> tuple[bytes, int]:
    headers = dict(MEDIA_HEADERS)
    headers["Range"] = "bytes=%d-%d" % (start, end)
    expected = end - start + 1
    last_error: Exception | None = None
    for attempt in range(_RANGE_FETCH_ATTEMPTS):
        if attempt:
            time.sleep(_RANGE_FETCH_BACKOFF_SECONDS * attempt)
        try:
            response = requests.get(url, headers=headers, timeout=60)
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


def _fetch_moov(url: str) -> tuple[int, int, bytes]:
    probe, total = _range_get(url, 0, _STREAM_HEAD_PROBE - 1)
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
    moov, _ = _range_get(url, moov_start, moov_start + moov_size - 1)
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


def _drop_box(data: bytearray, name: bytes) -> None:
    """把指定 fourcc 的 box 整体改成 free 并清零内容（解密后必须移除加密标记）。"""
    pos = 0
    while True:
        pos = data.find(name, pos)
        if pos < 0:
            return
        if pos >= 4:
            size = struct.unpack(">I", data[pos - 4 : pos])[0]
            end = pos - 4 + size
            if 8 <= size <= len(data) and end <= len(data):
                data[pos : pos + 4] = b"free"
                for i in range(pos + 4, end):
                    data[i] = 0
                pos = end
                continue
        pos += 4


def _rewrite_moov(moov: bytes) -> bytes:
    result = bytearray(moov)
    _restore_cenc_codecs(result)
    _replace_sinf(result)
    # 样本已按 CTR 解密，senc/saiz/saio 与 tenc 必须移除，否则播放器仍按 CENC 解
    for box in (b"senc", b"tenc", b"saiz", b"saio"):
        _drop_box(result, box)
    return bytes(result)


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
    ) -> None:
        if len(content_key) != 16:
            raise HongguoPluginError("CENC 密钥长度错误")
        self.url = url
        self.content_key = content_key
        self.total = total
        self.moov_start = moov_start
        self.moov_plain = _rewrite_moov(moov)
        self.moov_end = moov_start + len(moov)
        self.samples = _sample_table(moov, moov_start)
        self.offsets = [item[0] for item in self.samples]
        self.created = time.time()

    def expired(self) -> bool:
        return time.time() - self.created > _STREAM_TTL_SECONDS

    def _patch(self, buffer: bytearray, base: int) -> None:
        end = base + len(buffer) - 1
        index = max(bisect.bisect_right(self.offsets, base) - 1, 0)
        while index < len(self.samples):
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
        raw, _ = _range_get(self.url, start, end)
        if not raw:
            raise HongguoPluginError("媒体分片为空")
        buffer = bytearray(raw)
        self._patch(buffer, start)
        return bytes(buffer)

    def iter_range(self, start: int, end: int):
        cursor = start
        while cursor <= end:
            stop = min(cursor + _STREAM_CHUNK - 1, end)
            block = self.read_range(cursor, stop)
            yield block
            cursor += len(block)


def _stream_session(video_id: str, config: Mapping[str, Any], quality: str = "1080") -> "_StreamSession":
    quality = quality if quality in _QUALITY_LINE_NAME_TO_Q else "1080"
    cache_key = "%s|%s" % (video_id, quality)
    with _STREAM_LOCK:
        sessions = _STREAM_STATE["sessions"]
        for key in [key for key, item in sessions.items() if item.expired()]:
            sessions.pop(key, None)
        session = sessions.get(cache_key)
    if session is not None:
        return session
    # 预热线程与播放器可能同时请求同一集；用 in-flight 事件去重，
    # 避免重复拉 video_model 与 moov（冷启动 3~18s，重复会叠加首字节延迟）。
    with _STREAM_LOCK:
        inflight = _STREAM_STATE.setdefault("inflight", {})
        event = inflight.get(cache_key)
        leader = event is None
        if leader:
            event = threading.Event()
            inflight[cache_key] = event
    if not leader:
        event.wait(_STREAM_INFLIGHT_WAIT)
        with _STREAM_LOCK:
            session = _STREAM_STATE["sessions"].get(cache_key)
        if session is not None:
            return session
    try:
        model = _video_model(video_id, config)
        _, item = _select_quality(_video_list_from_model(model), quality)
        url = _media_url(item)
        spade = _spade_value(item)
        if not url or not spade:
            raise HongguoPluginError("播放模型缺少地址或密钥材料")
        key_seed = _key_seed_from_model(model)
        if key_seed:
            try:
                url = _decrypt_spade_url(url, key_seed)
            except HongguoPluginError:
                pass
        total, moov_start, moov = _fetch_moov(url)
        session = _StreamSession(url, derive_content_key(spade), total, moov_start, moov)
        with _STREAM_LOCK:
            sessions = _STREAM_STATE["sessions"]
            while len(sessions) >= _STREAM_MAX_SESSIONS:
                sessions.pop(next(iter(sessions)), None)
            sessions[cache_key] = session
        return session
    finally:
        if leader:
            with _STREAM_LOCK:
                _STREAM_STATE.get("inflight", {}).pop(cache_key, None)
            event.set()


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
            "vid": video_id if _valid_vid(video_id) else "",
            "quality": (query.get("q") or ["1080"])[0],
            "device_id": (query.get("did") or [""])[0],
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

    def _serve(self, body: bool) -> None:
        route = urlparse(self.path).path
        if route.endswith("/danmaku.xml"):
            query = parse_qs(urlparse(self.path).query)
            sid = (query.get("sid") or [""])[0]
            vid = (query.get("vid") or [""])[0]
            try:
                dur = int((query.get("dur") or ["0"])[0])
            except ValueError:
                dur = 0
            if not sid or not _valid_vid(vid):
                self._fail(400, b"missing sid/vid")
                return
            try:
                xml = _danmaku_xml(sid, vid, dur).encode("utf-8")
            except Exception:
                xml = b'<?xml version="1.0" encoding="UTF-8"?><i></i>'
            self.send_response(200)
            self.send_header("Content-Type", "text/xml; charset=utf-8")
            self.send_header("Content-Length", str(len(xml)))
            self.send_header("Connection", "close")
            self.end_headers()
            if body:
                try:
                    self.wfile.write(xml)
                except OSError:
                    pass
            return
        if not route.endswith(".mp4"):
            self._fail(404, b"not found")
            return
        params = self._params()
        if not params["vid"]:
            self._fail(400, b"missing vid")
            return
        try:
            session = _stream_session(
                params["vid"],
                {
                    "device_id": params["device_id"],
                    "install_id": params["install_id"],
                },
                params["quality"],
            )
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

# ============================================================
# 番茄/红果 App 签名：ladon + argus（纯标准库实现）
# 算法来源：App 端 hongguo_lib.js（v187）反编译还原，
# 与 JS 版本逐字节对齐（SM3 / AES-CBC / SIMON64-128 / LADON）。
# ============================================================

_U32 = 0xFFFFFFFF
_U64 = 0xFFFFFFFFFFFFFFFF

_SM3_IV = [0x7380166F, 0x4914B2B9, 0x172442D7, 0xDA8A0600,
           0xA96F30BC, 0x163138AA, 0xE38DEE4D, 0xB0FB0E4E]


def _sm3_rotl(a, k):
    k &= 31
    return a & _U32 if k == 0 else (((a << k) | (a >> (32 - k))) & _U32)


def _sm3_cf(v, blk):
    w = [struct.unpack(">I", blk[i * 4:i * 4 + 4])[0] for i in range(16)]
    for j in range(16, 68):
        xj = w[j - 16] ^ w[j - 9] ^ _sm3_rotl(w[j - 3], 15)
        w.append((xj ^ _sm3_rotl(xj, 15) ^ _sm3_rotl(xj, 23)
                  ^ _sm3_rotl(w[j - 13], 7) ^ w[j - 6]) & _U32)
    w1 = [(w[j] ^ w[j + 4]) & _U32 for j in range(64)]
    a, b, c, d, e, f, g, h = v
    for j in range(64):
        t = 0x79CC4519 if j < 16 else 0x7A879D8A
        ss1 = _sm3_rotl((_sm3_rotl(a, 12) + e + _sm3_rotl(t, j % 32)) & _U32, 7)
        ss2 = ss1 ^ _sm3_rotl(a, 12)
        ff = (a ^ b ^ c) if j < 16 else ((a & b) | (a & c) | (b & c))
        gg = (e ^ f ^ g) if j < 16 else ((e & f) | (~e & g))
        tt1 = (ff + d + ss2 + w1[j]) & _U32
        tt2 = (gg + h + ss1 + w[j]) & _U32
        d, c, b, a = c, _sm3_rotl(b, 9), a, tt1
        h, g, f, e = g, _sm3_rotl(f, 19), e, (tt2 ^ _sm3_rotl(tt2, 9) ^ _sm3_rotl(tt2, 17)) & _U32
    return [(a ^ v[0]) & _U32, (b ^ v[1]) & _U32, (c ^ v[2]) & _U32, (d ^ v[3]) & _U32,
            (e ^ v[4]) & _U32, (f ^ v[5]) & _U32, (g ^ v[6]) & _U32, (h ^ v[7]) & _U32]


def _sm3(data: bytes) -> bytes:
    msg = bytearray(data)
    orig = len(msg)
    msg.append(0x80)
    while len(msg) % 64 != 56:
        msg.append(0)
    msg += struct.pack(">Q", (orig * 8) & _U64)
    v = list(_SM3_IV)
    for i in range(0, len(msg), 64):
        v = _sm3_cf(v, bytes(msg[i:i + 64]))
    return b"".join(struct.pack(">I", x) for x in v)


def _sm3_prefix6(data: bytes) -> bytes:
    return _sm3(data)[:6]


_AES_SBOX = None
_AES_RCON = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36]


def _aes_sbox():
    global _AES_SBOX
    if _AES_SBOX is not None:
        return _AES_SBOX
    p = q = 1
    box = [0] * 256
    while True:
        p = (p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)) & 0xFF
        q ^= (q << 1) & 0xFF
        q ^= (q << 2) & 0xFF
        q ^= (q << 4) & 0xFF
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        x = q ^ (((q << 1) | (q >> 7)) & 0xFF) ^ (((q << 2) | (q >> 6)) & 0xFF) \
            ^ (((q << 3) | (q >> 5)) & 0xFF) ^ (((q << 4) | (q >> 4)) & 0xFF)
        box[p] = x ^ 0x63
        if p == 1:
            break
    box[0] = 0x63
    _AES_SBOX = box
    return box


def _aes_xtime(a):
    a <<= 1
    return (a ^ 0x1B) & 0xFF if a & 0x100 else a


def _aes_expand(key: bytes):
    box = _aes_sbox()
    w = [list(key[i * 4:i * 4 + 4]) for i in range(4)]
    for i in range(4, 44):
        t = list(w[i - 1])
        if i % 4 == 0:
            t = t[1:] + t[:1]
            t = [box[b] for b in t]
            t[0] ^= _AES_RCON[i // 4 - 1]
        w.append([w[i - 4][j] ^ t[j] for j in range(4)])
    return w


def _aes_block(block: bytes, rk) -> bytes:
    box = _aes_sbox()
    s = [[block[r + 4 * c] for c in range(4)] for r in range(4)]

    def add_rk(rnd):
        for c in range(4):
            k = rk[rnd * 4 + c]
            for r in range(4):
                s[r][c] ^= k[r]

    add_rk(0)
    for rnd in range(1, 11):
        for r in range(4):
            for c in range(4):
                s[r][c] = box[s[r][c]]
        for r in range(1, 4):
            s[r] = s[r][r:] + s[r][:r]
        if rnd != 10:
            for c in range(4):
                a0, a1, a2, a3 = s[0][c], s[1][c], s[2][c], s[3][c]
                s[0][c] = _aes_xtime(a0) ^ (_aes_xtime(a1) ^ a1) ^ a2 ^ a3
                s[1][c] = a0 ^ _aes_xtime(a1) ^ (_aes_xtime(a2) ^ a2) ^ a3
                s[2][c] = a0 ^ a1 ^ _aes_xtime(a2) ^ (_aes_xtime(a3) ^ a3)
                s[3][c] = (_aes_xtime(a0) ^ a0) ^ a1 ^ a2 ^ _aes_xtime(a3)
        add_rk(rnd)
    out = bytearray(16)
    for c in range(4):
        for r in range(4):
            out[c * 4 + r] = s[r][c]
    return bytes(out)


def _aes_cbc_encrypt(data: bytes, key: bytes, iv: bytes) -> bytes:
    rk = _aes_expand(key)
    prev = iv
    out = bytearray()
    for i in range(0, len(data), 16):
        blk = bytes(x ^ y for x, y in zip(data[i:i + 16], prev))
        prev = _aes_block(blk, rk)
        out += prev
    return bytes(out)


def _pkcs7_pad(data: bytes) -> bytes:
    n = 16 - (len(data) % 16)
    return data + bytes([n]) * n


def _x64(a, b):
    return ((a[0] ^ b[0]) & _U32, (a[1] ^ b[1]) & _U32)


def _add64(a, b):
    lo = a[1] + b[1]
    hi = a[0] + b[0] + (1 if lo >= 4294967296 else 0)
    return (hi & _U32, lo & _U32)


def _not64(a):
    return ((~a[0]) & _U32, (~a[1]) & _U32)


def _rotl64(a, n):
    n = ((n % 64) + 64) % 64
    if n == 0:
        return (a[0], a[1])
    if n == 32:
        return (a[1], a[0])
    if n < 32:
        hi = ((a[0] << n) | (a[1] >> (32 - n))) & _U32
        lo = ((a[1] << n) | (a[0] >> (32 - n))) & _U32
    else:
        m = n - 32
        hi = ((a[1] << m) | (a[0] >> (32 - m))) & _U32
        lo = ((a[0] << m) | (a[1] >> (32 - m))) & _U32
    return (hi, lo)


def _rotr64(a, n):
    return _rotl64(a, (64 - (n % 64)) % 64)


def _u64le(bs, off):
    lo = bs[off] | (bs[off + 1] << 8) | (bs[off + 2] << 16) | (bs[off + 3] << 24)
    hi = bs[off + 4] | (bs[off + 5] << 8) | (bs[off + 6] << 16) | (bs[off + 7] << 24)
    return (hi & _U32, lo & _U32)


def _u64le_write(v, out):
    for j in range(8):
        out.append((v[1] >> (8 * j)) & 255 if j < 4 else (v[0] >> (8 * (j - 4))) & 255)


def _ladon_expand(md5hex: str) -> bytearray:
    ht = bytearray(288)
    for i in range(min(32, len(md5hex))):
        ht[i] = ord(md5hex[i]) & 255

    def load(off):
        lo = ht[off] | (ht[off + 1] << 8) | (ht[off + 2] << 16) | (ht[off + 3] << 24)
        hi = ht[off + 4] | (ht[off + 5] << 8) | (ht[off + 6] << 16) | (ht[off + 7] << 24)
        return (hi & _U32, lo & _U32)

    temp = [load(0), load(8), load(16), load(24)]
    b0, b8 = temp[0], temp[1]
    temp = [temp[2], temp[3]]
    for i in range(34):
        x9 = b0
        x8 = _rotr64(b8, 8)
        x8 = _add64(x8, x9)
        x8 = (x8[0], (x8[1] ^ i) & _U32)
        temp.append(x8)
        x8 = _x64(x8, _rotl64(x9, 3))
        for j in range(8):
            ht[(i + 1) * 8 + j] = (x8[1] >> (8 * j)) & 255 if j < 4 else (x8[0] >> (8 * (j - 4))) & 255
        b0 = x8
        b8 = temp.pop(0)
    return ht


def _ladon_block(ht, inp, off) -> bytes:
    d0 = ((inp[off + 4] | (inp[off + 5] << 8) | (inp[off + 6] << 16) | (inp[off + 7] << 24)) & _U32,
          (inp[off] | (inp[off + 1] << 8) | (inp[off + 2] << 16) | (inp[off + 3] << 24)) & _U32)
    d1 = ((inp[off + 12] | (inp[off + 13] << 8) | (inp[off + 14] << 16) | (inp[off + 15] << 24)) & _U32,
          (inp[off + 8] | (inp[off + 9] << 8) | (inp[off + 10] << 16) | (inp[off + 11] << 24)) & _U32)
    for i in range(34):
        h0 = (ht[i * 8 + 4] | (ht[i * 8 + 5] << 8) | (ht[i * 8 + 6] << 16) | (ht[i * 8 + 7] << 24)) & _U32
        h1 = (ht[i * 8] | (ht[i * 8 + 1] << 8) | (ht[i * 8 + 2] << 16) | (ht[i * 8 + 3] << 24)) & _U32
        s = _add64(d0, _rotr64(d1, 8))
        d1 = (h0 ^ s[0], h1 ^ s[1])
        d0 = _x64(d1, _rotl64(d0, 3))
    out = bytearray()
    _u64le_write(d0, out)
    _u64le_write(d1, out)
    return bytes(out)


def _ladon_encrypt_raw(md5hex: str, data: bytes) -> bytes:
    ht = _ladon_expand(md5hex)
    size = len(data)
    new_size = size + (16 - (size % 16))
    pad = new_size - size
    inp = bytearray(data) + bytes([pad]) * pad
    out = bytearray()
    for i in range(new_size // 16):
        out += _ladon_block(ht, inp, i * 16)
    return bytes(out)


def _ladon_encrypt(khronos: int, lc_id: int, aid: int, random4: bytes) -> str:
    data = ("%s-%s-%s" % (khronos, lc_id, aid)).encode("utf-8")
    keygen = bytes(random4) + str(aid).encode("utf-8")
    enc = _ladon_encrypt_raw(hashlib.md5(keygen).hexdigest(), data)
    return base64.b64encode(bytes(random4) + enc).decode("ascii")


_ARGUS_SIGN_KEY = bytes.fromhex("fc78e0a9657a0c748ce51559903ccf03510e51d3cff232d71343e88a321c5304")
_ARGUS_AES_KEY = bytes.fromhex("d31e3718288a1027baab59f146a09a9c")
_ARGUS_AES_IV = bytes.fromhex("ea180a0336ed352fcd24e4d50018ae54")
_SIMON_SZ_HI = 0x3DC94C3A
_SIMON_SZ_LO = 0x046D678B


def _simon_zbit(k):
    return (_SIMON_SZ_LO >> k) & 1 if k < 32 else (_SIMON_SZ_HI >> (k - 32)) & 1


def _simon_expand(w):
    key = list(w)
    for i in range(4, 72):
        tmp = _rotr64(key[i - 1], 3)
        tmp = _x64(tmp, key[i - 3])
        tmp = _x64(tmp, _rotr64(tmp, 1))
        key.append(_x64(_x64(_not64(key[i - 4]), tmp), (0, (_simon_zbit((i - 4) % 62) ^ 3) & _U32)))
    return key


def _simon_encrypt(pt, key):
    x, x1 = pt[0], pt[1]
    for i in range(72):
        t = x1
        r1 = _rotl64(x1, 1)
        r8 = _rotl64(x1, 8)
        f = ((r1[0] & r8[0]) & _U32, (r1[1] & r8[1]) & _U32)
        x1 = _x64(_x64(x, f), _x64(_rotl64(x1, 2), key[i]))
        x = t
    return (x, x1)


def _simon_enc_padded(pb: bytes) -> bytes:
    key = _simon_expand([_u64le(_ARGUS_SIGN_KEY, 0), _u64le(_ARGUS_SIGN_KEY, 8),
                         _u64le(_ARGUS_SIGN_KEY, 16), _u64le(_ARGUS_SIGN_KEY, 24)])
    out = bytearray()
    for i in range(len(pb) // 16):
        off = i * 16
        ct = _simon_encrypt((_u64le(pb, off), _u64le(pb, off + 8)), key)
        _u64le_write(ct[0], out)
        _u64le_write(ct[1], out)
    return bytes(out)


def _pb_varint(out, value):
    value = int(value) % 4294967296
    while value >= 128:
        out.append((value % 128) | 128)
        value //= 128
    out.append(value % 128)


class _Pbuf:
    def __init__(self):
        self.fields = []

    def v(self, idx, val):
        self.fields.append((idx, 0, int(val)))
        return self

    def raw(self, idx, bs):
        self.fields.append((idx, 2, bytes(bs)))
        return self

    def s(self, idx, text):
        return self.raw(idx, str(text).encode("utf-8"))

    def pb(self, idx, sub):
        return self.raw(idx, sub.to_buf())

    def to_buf(self) -> bytes:
        out = bytearray()
        for idx, typ, val in self.fields:
            _pb_varint(out, idx * 8 + (typ & 7))
            if typ == 0:
                _pb_varint(out, val)
            else:
                _pb_varint(out, len(val))
                out += val
        return bytes(out)


def _query_param(query: str, name: str) -> str:
    text = str(query or "")
    if text.startswith("?"):
        text = text[1:]
    hash_at = text.find("#")
    if hash_at >= 0:
        text = text[:hash_at]
    for part in text.split("&"):
        kv = part.split("=")
        if kv[0] == name:
            return "=".join(kv[1:]) if len(kv) > 1 else ""
    return ""


def _argus_body_hash(stub_hex: str) -> bytes:
    if stub_hex:
        return _sm3_prefix6(bytes.fromhex(stub_hex))
    return _sm3_prefix6(bytes(16))


def _argus_query_hash(query: str) -> bytes:
    if query:
        return _sm3_prefix6(str(query).encode("utf-8"))
    return _sm3_prefix6(bytes(16))


def _argus_encrypt551(bean: _Pbuf) -> str:
    magic = bytes.fromhex("f2f7fcfff2f7fcff")
    tail = bytes.fromhex("eafb2cfe8568519154")
    prefix = bytes.fromhex("f281")
    pb = _pkcs7_pad(bean.to_buf())
    un = magic + _simon_enc_padded(pb) + tail
    buf = bytearray(un[:8])
    for i in range(8, len(un)):
        buf.append((un[i] ^ magic[i % 8]) & 255)
    buf.reverse()
    body = bytes(buf) + b"ao"
    return base64.b64encode(prefix + _aes_cbc_encrypt(_pkcs7_pad(body), _ARGUS_AES_KEY, _ARGUS_AES_IV)).decode("ascii")


def _argus_get_sign(query_string: str, stub_hex: str, timestamp: int,
                    aid: int, license_id: int, device_id: str,
                    install_id: str, rand_field: int) -> str:
    rf = rand_field if rand_field else random.randint(1, 2147483647)
    bean = _Pbuf()
    bean.v(1, 1077940818).v(2, 2).v(3, rf).s(4, str(aid)).s(5, device_id or "")
    bean.s(6, str(license_id)).s(7, _query_param(query_string, "version_name"))
    bean.s(8, "v04.04.05-ov-android").v(9, 134744640).raw(10, bytes(8)).v(11, 0)
    bean.v(12, timestamp * 2)
    bean.raw(13, _argus_body_hash(stub_hex)).raw(14, _argus_query_hash(query_string))
    bean.pb(15, _Pbuf().v(1, 1).v(2, 1).v(3, 1).v(7, 0xC792ECCC))
    bean.s(16, install_id or "").s(20, "none").v(21, 738)
    bean.pb(23, _Pbuf().s(1, "NX551J").v(2, 8196).v(4, 0x80E0D800))
    bean.v(25, 2)
    return _argus_encrypt551(bean)


def _json_body_md5(data: Any, data_type: str | None = None) -> str:
    if not data:
        return ""
    if isinstance(data, str):
        raw = data.encode("utf-8")
    elif isinstance(data, bytes):
        raw = data
    elif data_type == "application/json; charset=UTF-8":
        raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    else:
        raw = urlencode(data).encode("utf-8")
    return hashlib.md5(raw).hexdigest().upper()


def _url_encode(value: Mapping[str, Any]) -> str:
    return urlencode(value).replace("+", "%20").replace("%2A", "*")


def _get_params_encrypturl(url: str, params: Mapping[str, Any], devices: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """拼装最终请求 URL。签名串必须与实际请求 query 完全一致，
    因此这里不做额外字段注入（ts/_rticket 会破坏 x-argus 校验）。"""
    result = dict(params)
    for key, value in devices.items():
        if key in result:
            result[key] = value
        elif key == "device_id" and "did" in result:
            result["did"] = value
    base, _, exist = url.partition("?")
    if exist:
        for part in exist.split("&"):
            if not part:
                continue
            kv = part.split("=", 1)
            if kv[0] not in result:
                result[kv[0]] = kv[1] if len(kv) > 1 else ""
    return base + "?" + _url_encode(result), result


def _core_sixgod(url: str, params: Mapping[str, Any], devices: Mapping[str, Any], data: Any, header: Mapping[str, Any]) -> tuple[dict[str, str], str]:
    """生成番茄系 App 签名头：x-ladon / x-argus / x-khronos / x-ss-stub。"""
    data_type = str(header.get("content-type", header.get("Content-Type", "")))
    encrypted_url, url_params = _get_params_encrypturl(url, params, devices)
    khronos = int(time.time())
    encoded_query = _url_encode(url_params)
    body_bytes = b""
    if data:
        if isinstance(data, bytes):
            body_bytes = data
        elif isinstance(data, str):
            body_bytes = data.encode("utf-8")
        elif data_type == "application/json; charset=UTF-8":
            body_bytes = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        else:
            body_bytes = urlencode(data).encode("utf-8")
    aid = int(devices.get("sign_aid") or 8662)
    license_id = int(devices.get("license_id") or 1611921764)
    stub = hashlib.md5(body_bytes).hexdigest() if body_bytes else ""
    signs = {
        "x-khronos": str(khronos),
        "x-ladon": _ladon_encrypt(khronos, license_id, aid,
                                  bytes(random.randint(0, 255) for _ in range(4))),
        "x-argus": _argus_get_sign(encoded_query, stub, khronos, aid, license_id,
                                   str(devices.get("device_id") or ""), "", 0),
    }
    if stub:
        signs["x-ss-stub"] = stub
    result_headers = {str(key).lower(): str(value) for key, value in header.items()}
    result_headers.update(signs)
    if devices.get("ua"):
        result_headers["user-agent"] = str(devices["ua"])
    return result_headers, encrypted_url

def _device_config(config: Mapping[str, Any]) -> dict[str, str]:
    device_id = _text(config.get("device_id"))
    install_id = _text(config.get("install_id"))
    if not device_id or not install_id:
        raise HongguoPluginError("缺少红果 device_id/install_id 配置")
    return {
        "device_id": device_id, "iid": install_id, "install_id": install_id,
        "device_brand": "Redmi", "device_model": "25053RT47C", "device_type": "25053RT47C",
        "device_manufacturer": "Xiaomi", "os_version": "16", "version_name": "7.3.9.32",
        "sign_aid": "8662", "license_id": "1611921764",
        "x_tt_dt": _text(config.get("x_tt_dt")),
        "sec_device_token": _text(config.get("sec_device_token")),
        "device_sec_device_token": _text(config.get("device_sec_device_token")),
        "ua": APP_UA,
    }

def _hg_ssl_context():
    import ssl
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _read_all(resp, chunk=65536):
    """分块读完整响应（video_detail 返回 ~200KB，单次 read() 易触发读超时）。"""
    parts = []
    while True:
        block = resp.read(chunk)
        if not block:
            break
        parts.append(block)
    return b"".join(parts)


def _get_json_direct(url, headers, timeout=90):
    """直连 GET（不复用连接池，避免 reading.snssdk.com 的 TLS 握手超时）。"""
    import http.client
    parsed = urlparse(url)
    conn = http.client.HTTPSConnection(parsed.netloc, timeout=timeout, context=_hg_ssl_context())
    try:
        conn.request("GET", parsed.path + ("?" + parsed.query if parsed.query else ""),
                     headers=dict(headers))
        resp = conn.getresponse()
        raw = _read_all(resp)
        if resp.status != 200:
            raise HongguoPluginError("App 接口 HTTP %d" % resp.status)
        if not raw:
            raise HongguoPluginError("App 接口返回空正文")
        return json.loads(raw.decode("utf-8", "ignore"))
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _post_json_direct(url, headers, body, timeout=90):
    """直连 POST（同上）。"""
    import http.client
    parsed = urlparse(url)
    conn = http.client.HTTPSConnection(parsed.netloc, timeout=timeout, context=_hg_ssl_context())
    try:
        conn.request("POST", parsed.path + ("?" + parsed.query if parsed.query else ""),
                     body=body, headers=dict(headers))
        resp = conn.getresponse()
        raw = _read_all(resp)
        if resp.status != 200:
            raise HongguoPluginError("App 接口 HTTP %d" % resp.status)
        if not raw:
            raise HongguoPluginError("App 接口返回空正文")
        return json.loads(raw.decode("utf-8", "ignore"))
    finally:
        try:
            conn.close()
        except Exception:
            pass



def _series_detail_app(series_id: str) -> dict:
    """App 详情接口 video_detail：元数据 + 纯数字分集 vid 列表。

    请求体与 openhongguo SeriesBody 一致。网页 vid_list 给的是 v1_
    加密 id，App 播放接口只认纯数字，用 v1_ 会 PARAM_INVALID。
    返回 {title, cover, intro, remarks, actors, episode_cnt, vids,
    durations}；失败抛异常，由调用方退回官网详情。
    """
    prof = _ensure_profile()
    body = json.dumps(
        {
            "series_id": str(series_id),
            "biz_param": {
                "caller_scene": "single_col", "detail_page_version": 0,
                "from_video_id": "", "need_all_video_definition": False,
                "need_mp4_align": False, "source": 4, "video_id_type": 1,
            },
        },
        separators=(",", ":"),
    ).encode("utf-8")
    data = _signed_request(
        API_ORIGIN + "/novel/player/video_detail/v1/",
        _device_values(prof), prof, body=body,
        extra_headers={"Content-Type": "application/json; charset=utf-8"},
        timeout=60,
    )
    if not _api_code_ok(data):
        raise HongguoPluginError("video_detail 拒绝: %s" % (data.get("message") or data.get("code")))
    vd = ((data.get("data") or {}).get("video_data")) or {}
    if not isinstance(vd, Mapping) or not vd:
        raise HongguoPluginError("video_detail 数据为空")
    items = vd.get("video_list") or []
    ordered = sorted(
        (it for it in items if isinstance(it, Mapping)),
        key=lambda it: int(it.get("vid_index") or 0),
    )
    vids = []
    durations = {}
    for it in ordered:
        vid = str(it.get("vid") or "").strip()
        if vid.isdigit():
            vids.append(vid)
            dur = it.get("duration")
            if isinstance(dur, (int, float)) and dur > 0:
                # duration 单位秒；弹幕接口要毫秒，多留 1 秒
                durations[vid] = int(dur * 1000) + 1000
    actors = []
    for key in ("celebrities", "actors", "actor_list"):
        for x in vd.get(key) or []:
            if isinstance(x, Mapping):
                name = str(x.get("nickname") or x.get("name") or "").strip()
                if name and name not in actors:
                    actors.append(name)
    tags = []
    for x in vd.get("abstract_tags") or vd.get("tags") or []:
        if isinstance(x, Mapping):
            name = str(x.get("name") or x.get("tag_name") or "").strip()
        else:
            name = str(x or "").strip()
        if name and name not in tags:
            tags.append(name)
    return {
        "title": str(vd.get("series_title") or vd.get("series_name") or vd.get("title") or ""),
        "cover": str(vd.get("series_cover") or vd.get("cover") or ""),
        "intro": str(vd.get("series_intro") or vd.get("intro") or vd.get("abstract") or ""),
        "remarks": str(vd.get("episode_right_text") or ""),
        "actors": actors,
        "tags": tags,
        "episode_cnt": vd.get("episode_cnt") or len(vids),
        "vids": vids,
        "durations": durations,
    }


def _series_videos(series_id: str, config: Mapping[str, Any] = None) -> list[str]:
    """兼容旧调用：只要分集 vid 列表。"""
    try:
        return _series_detail_app(series_id)["vids"]
    except Exception:
        return []


def _playback_model_v5(video_id: str, prof: dict) -> dict:
    """V5 播放接口 multi_video_model/player（openhongguo ResolvePlayback）。

    gzip body，device_level=1 避免服务端下发 bytevc2（ffmpeg/mpv
    解不了）；mixed_video_id_map 的 1004 是短剧内容类型。
    """
    plain = json.dumps(
        {
            "biz_param": {
                "detail_page_version": 0, "device_level": 1,
                "disable_digg_stat": False, "disable_video_relate_book": False,
                "need_all_video_definition": True, "need_mp4_align": False,
                "use_os_player": False, "use_server_dns": False,
                "video_platform": 1024,
            },
            "mixed_video_id_map": {"1004": [str(video_id)]},
            "dr_scene": "player",
        },
        separators=(",", ":"),
    ).encode("utf-8")
    body = gzip.compress(plain)
    data = _signed_request(
        API_ORIGIN + "/novel/player/multi_video_model/player/v1",
        _device_values(prof), prof, body=body,
        extra_headers={
            "Content-Type": "application/json; charset=utf-8",
            "Content-Encoding": "gzip",
            "Accept": "application/json; charset=utf-8,application/x-protobuf",
            "x-xs-from-web": "0",
        },
        timeout=60,
    )
    if not _api_code_ok(data):
        raise HongguoPluginError("playback v5 拒绝: %s" % (data.get("message") or data.get("code")))
    models = data.get("data") or {}
    if not isinstance(models, Mapping) or not models:
        raise HongguoPluginError("playback v5 数据为空")
    entry = models.get(str(video_id))
    if entry is None:
        entry = next(iter(models.values()))
    if isinstance(entry, Mapping):
        raw_model = entry.get("video_model") or entry
    else:
        raw_model = entry
    if isinstance(raw_model, str):
        raw_model = json.loads(raw_model)
    if not isinstance(raw_model, Mapping) or not raw_model:
        raise HongguoPluginError("playback v5 video_model 为空")
    return dict(raw_model)


def _playback_model_legacy(video_id: str, prof: dict) -> dict:
    """旧播放接口 video_tab/multi_video_model（签名 GET），V5 失败时兜底。"""
    values = _device_values(prof)
    values.update({
        "video_id": str(video_id), "video_id_type": "0",
        "device_level": "1", "need_all_video_definition": "1",
        "need_mp4_align": "0", "use_os_player": "0",
        "video_platform": "1024", "source": "0", "from_video_id": "",
    })
    data = _signed_request(VIDEO_TAB_URL, values, prof, timeout=60)
    if not _api_code_ok(data):
        raise HongguoPluginError("video_tab 拒绝: %s" % (data.get("message") or data.get("code")))
    models = ((data.get("data") or {}).get("video_model_data")) or {}
    if not isinstance(models, Mapping) or not models:
        raise HongguoPluginError("video_model_data 为空")
    entry = models.get(str(video_id))
    if entry is None:
        entry = next(iter(models.values()))
    if not isinstance(entry, Mapping):
        raise HongguoPluginError("video_tab 未返回本集")
    raw_model = entry.get("video_model")
    if isinstance(raw_model, str):
        raw_model = json.loads(raw_model)
    if not isinstance(raw_model, Mapping) or not raw_model:
        raise HongguoPluginError("video_model 为空")
    return dict(raw_model)


def _video_model(video_id: str, config: Mapping[str, Any] = None) -> dict[str, Any]:
    """取单集播放模型：V5 优先，旧接口兜底；空结果自动换设备重试。

    服务端自 2026-10-29 起基本只给每台匿名设备一次播放模型，之后
    返回空结果（openhongguo ErrAnonymousLimited）。这里按其逻辑：
    一次调用最多更换 _HG_DEVICE_RESETS 台设备。
    """
    last_err = None
    for attempt in range(_HG_DEVICE_RESETS + 1):
        prof = _ensure_profile() if attempt == 0 else _reset_profile()
        for route in (_playback_model_v5, _playback_model_legacy):
            try:
                model = route(video_id, prof)
                if _video_list_from_model(model):
                    return model
                last_err = HongguoPluginError("播放模型无可用码流")
            except Exception as exc:
                last_err = exc
    raise HongguoPluginError("取播放模型失败: %s" % last_err)


def _hg_cdid() -> str:
    """固定 cdid（设备指纹），首次随机生成后进程内复用。"""
    global _HG_CDID
    if not _HG_CDID:
        raw = bytearray(random.getrandbits(8) for _ in range(16))
        raw[6] = (raw[6] & 15) | 64
        raw[8] = (raw[8] & 63) | 128
        h = raw.hex()
        _HG_CDID = "-".join([h[0:8], h[8:12], h[12:16], h[16:20], h[20:]])
    return _HG_CDID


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

def _select_quality(video_list: Any, wanted: str = "1080") -> tuple[str, dict[str, Any]]:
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
    # 同一清晰度可能有多条编码变体：保留可解码性最好的那条，
    # 不能让后出现的 bytevc2 把同档 h264 覆盖掉。
    # bytevc2 是字节私有编码，mpv/ffmpeg 无对应解码器，一旦选中就只剩声音。
    rows: dict[str, tuple[int, dict[str, Any]]] = {}
    for hinted_quality, item in candidates:
        definition = _quality(
            item.get("definition")
            or item.get("vheight")
            or (item.get("video_meta") or {}).get("definition")
            or hinted_quality
        )
        meta = item.get("video_meta")
        meta = meta if isinstance(meta, Mapping) else item
        codec = _text(meta.get("codec_type") or meta.get("codec")).lower()
        score = 2 if codec in ("h264", "avc1", "bytevc1") else (1 if codec == "bytevc2" else 0)
        if definition not in rows or score > rows[definition][0]:
            rows[definition] = (score, item)
    if not rows:
        raise HongguoPluginError("播放模型没有清晰度")
    requested = _int(_quality(wanted)) or 1080
    heights = sorted(_int(d) for d in rows)
    if requested >= 1080:
        # 默认/超清线：直接取模型里最高的清晰度，不再按文件体积
        # 降到 720 等低档（旧逻辑 ≤24MB 优先会把大体积 1080 降档）。
        target = heights[-1]
    elif requested in heights:
        # 用户明确选了高清/标准/流畅/极速线：尊重所选档位。
        target = requested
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
def _page(url):
    last_err = None
    for attempt in range(3):
        try:
            r = requests.get(
                url,
                headers={
                    "User-Agent": UA,
                    "Accept-Language": "zh-CN,zh;q=0.9",
                    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
                    "Cache-Control": "no-cache",
                },
                timeout=30,
            )
            r.raise_for_status()
            r.encoding = r.encoding or "utf-8"
            if not r.text or "_ROUTER_DATA" not in r.text:
                raise RuntimeError("empty or invalid page")
            return r.text
        except Exception as err:
            last_err = err
            try:
                time.sleep(0.6 * (attempt + 1))
            except Exception:
                pass
    raise RuntimeError("page fetch failed: %s" % last_err)

def _data(url):
    html = _page(url)
    m = re.search(r"(?:window\.)?_ROUTER_DATA\s*=\s*", html)
    if not m:
        return {}
    try:
        return json.JSONDecoder().raw_decode(html[m.end():])[0]
    except (ValueError, TypeError):
        return {}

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
    count = vd.get("episode_cnt") or x.get("episode_cnt") or 0
    pic = str(vd.get("series_cover") or x.get("series_cover") or "")
    intro = str(vd.get("series_intro") or x.get("series_intro") or "")
    return {
        "vod_id": sid,
        "vod_name": name,
        "vod_pic": pic,
        "vod_remarks": ("全%s集" % count) if count else "",
        "vod_content": intro,
    }

def _cat_item(x):
    return _item(x)

def _filter_group(key, name, values):
    """values 为 (值, 显示名) 二元组；TVBox 规范 n=显示名, v=提交值。"""
    return {"key": key, "name": name, "value": [{"n": n, "v": v} for v, n in values]}


def _search_tab_rows(key: str, tab_type: int, page: int, prof: dict):
    """App 搜索单个 tab，返回 (rows, has_more)。tab_type=29 剧集 / 11 综合。"""
    values = _device_values(prof)
    values.update({
        "query": key,
        "tab_type": str(tab_type),
        "count": "20",
        "offset": str((page - 1) * 20),
        "use_correct": "true",
        "bookshelf_search_plan": "4",
        "search_source": "1",
        "tab_name": "feed",
        "bookstore_tab": "16",
        "user_is_login": "0",
    })
    if page > 1:
        # 翻页必须带上一页的 passback（=next_offset），否则服务端重复返回第一页。
        values["passback"] = str((page - 1) * 20)
    try:
        data = _signed_request(
            API_ORIGIN + "/reading/bookapi/search/tab/v", values, prof, timeout=25,
        )
    except Exception:
        return [], False
    if str(data.get("code")) not in ("0", "None"):
        return [], False
    tab = None
    for t in data.get("search_tabs") or []:
        if isinstance(t, dict) and t.get("tab_type") == tab_type:
            tab = t
            break
    if not tab:
        return [], False
    rows = []
    seen = set()
    for row in tab.get("data") or []:
        if not isinstance(row, dict):
            continue
        for v in row.get("video_data") or []:
            if not isinstance(v, dict):
                continue
            vd = v.get("video_detail") if isinstance(v.get("video_detail"), dict) else {}
            sid = str(v.get("series_id") or vd.get("series_id") or "")
            title = str(vd.get("series_title") or "").strip()
            if not sid or not title or sid in seen:
                continue
            seen.add(sid)
            rows.append({
                "series_id": sid,
                "series_title": title,
                "series_cover": str(vd.get("series_cover") or v.get("cover") or ""),
                "episode_cnt": vd.get("episode_cnt") or v.get("episode_cnt") or 0,
                "series_intro": str(vd.get("series_intro") or ""),
            })
    return rows, bool(tab.get("has_more"))


def _search_suggest(key: str) -> list:
    """官网联想接口 /incent_resource/suggestion（免签名、免登录）。

    2026-12-15 实测：有些剧只出现在联想/综合结果里、剧集 tab(29)
    搜不到（如《天幕开讲工业革命，教古人造火车》），故第一页合并此通道。
    只保留能落到剧集的条目：带 video_data 的直接用；keyword 为纯数字
    剧集 ID 的保留（可能缺封面，后面补）；聚合词（1_xxx / 10_xxx）丢弃。
    """
    url = (SITE + "/incent_resource/suggestion?app_id=8662&query="
           + quote(key, safe="") + "&count=20")
    for attempt in range(2):
        try:
            r = requests.get(
                url,
                headers={"User-Agent": UA, "Referer": SITE + "/"},
                timeout=8,
            )
            data = r.json() or {}
            rows = []
            seen = set()
            for sug in data.get("suggest_list") or []:
                if not isinstance(sug, dict):
                    continue
                vd = sug.get("video_data") if isinstance(sug.get("video_data"), dict) else {}
                sid = str(vd.get("series_id") or "")
                if not sid:
                    kw = str(sug.get("keyword") or "")
                    if kw.isdigit() and len(kw) >= 10:
                        sid = kw
                    else:
                        continue
                title = str(vd.get("series_title") or sug.get("name") or "").strip()
                if not title or sid in seen:
                    continue
                seen.add(sid)
                rows.append({
                    "series_id": sid,
                    "series_title": title,
                    "series_cover": str(vd.get("series_cover") or ""),
                    "episode_cnt": vd.get("episode_cnt") or 0,
                    "series_intro": str(vd.get("series_intro") or ""),
                })
            if rows:
                return rows
        except Exception:
            pass
        try:
            time.sleep(0.4 * (attempt + 1))
        except Exception:
            pass
    return []


def _norm_title(text: str) -> str:
    return re.sub(r'[\s：:，,。！!？?·・\-—_《》「」『』"\'“”‘’]', "", str(text or ""))


def _fill_missing_covers(rows: list, key: str) -> None:
    """给缺封面且剧名含搜索词的行补封面（最多 6 部，并发拉 App 详情）。"""
    nkey = _norm_title(key)
    targets = [r for r in rows
               if not r.get("series_cover") and nkey
               and nkey in _norm_title(r.get("series_title"))][:6]
    if not targets:
        return
    pool = None
    try:
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)
        futs = {r["series_id"]: pool.submit(_series_detail_app, r["series_id"])
                for r in targets}
        deadline = time.time() + 6.0
        for r in targets:
            try:
                meta = futs[r["series_id"]].result(
                    timeout=max(0.1, deadline - time.time())) or {}
            except Exception:
                meta = {}
            if meta.get("cover"):
                r["series_cover"] = meta["cover"]
            if meta.get("episode_cnt") and not r.get("episode_cnt"):
                r["episode_cnt"] = meta["episode_cnt"]
            if meta.get("intro") and not r.get("series_intro"):
                r["series_intro"] = meta["intro"]
    except Exception:
        pass
    finally:
        if pool is not None:
            try:
                pool.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass


def _search_app(key: str, page: int = 1) -> dict:
    """红果 App 搜索 /reading/bookapi/search/tab/v + 官网联想合并。

    2026-12-13 实测：官网 /api/search/result 已加 bdms 签名保护，无签名
    请求返回 444；App 接口复用匿名注册设备档案可正常返回。
    2026-12-15 实测：只查剧集 tab(29) 会漏检——《天幕开讲工业革命，
    教古人造火车》只出现在综合 tab(11) 和官网联想接口里，tab 29
    翻 4 页都没有。故第一页三通道合并（联想 + 综合 11 + 剧集 29），
    按 series_id 去重、字段互补，剧名精确匹配的置顶；第二页起仍走
    tab 29 的 passback 翻页。
    返回结构与官网接口一致（searchList/totalCount/totalPages），
    供 searchContent / _item 直接消费。
    """
    empty = {"searchList": [], "totalCount": 0, "totalPages": 1, "hasMore": False}
    key = str(key or "").strip()
    if not key:
        return empty
    try:
        page = max(1, int(page or 1))
    except (TypeError, ValueError):
        page = 1
    prof = _ensure_profile()
    if page > 1:
        rows, has_more = _search_tab_rows(key, 29, page, prof)
    else:
        # 三通道并发拉取，避免串行等待
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            fut_suggest = pool.submit(_search_suggest, key)
            fut_tab11 = pool.submit(_search_tab_rows, key, 11, 1, prof)
            fut_tab29 = pool.submit(_search_tab_rows, key, 29, 1, prof)
            try:
                suggest_rows = fut_suggest.result(timeout=15)
            except Exception:
                suggest_rows = []
            try:
                tab11_rows = fut_tab11.result(timeout=30)[0]
            except Exception:
                tab11_rows = []
            try:
                rows29, has_more = fut_tab29.result(timeout=30)
            except Exception:
                rows29, has_more = [], False
        merged = {}
        order = []
        for channel in (suggest_rows, tab11_rows, rows29):
            for row in channel:
                sid = row["series_id"]
                if sid not in merged:
                    merged[sid] = dict(row)
                    order.append(sid)
                else:
                    cur = merged[sid]
                    for field in ("series_cover", "episode_cnt", "series_intro"):
                        if not cur.get(field) and row.get(field):
                            cur[field] = row[field]
        rows = [merged[sid] for sid in order]
        _fill_missing_covers(rows, key)
        nkey = _norm_title(key)

        def _rank(row):
            title = _norm_title(row.get("series_title"))
            if title == nkey:
                return 0
            if nkey and title.startswith(nkey):
                return 1
            if nkey and nkey in title:
                return 2
            return 3

        rows = sorted(rows, key=_rank)  # 稳定排序，同档保持通道顺序
    if not rows:
        return empty
    return {
        "searchList": rows,
        "totalCount": len(rows),
        "totalPages": page + 1 if has_more else page,
        "hasMore": has_more,
    }


def _search_loader(key: str, page: int = 1) -> dict:
    """搜索：优先红果 App 接口，失败退回官网 /api/search/result 兜底。

    官网接口已被 bdms 签名保护（无签名返回 444），仅保留作兜底。
    """
    try:
        page = max(1, int(page or 1))
    except (TypeError, ValueError):
        page = 1
    app = _search_app(key, page)
    if app.get("searchList"):
        return app
    url = SITE + "/api/search/result?aid=8662&query=" + quote(str(key or ""), safe="")
    if page > 1:
        url += "&page=" + str(page)
    last = {}
    for attempt in range(3):
        try:
            r = requests.get(
                url,
                headers={
                    "User-Agent": UA,
                    "Accept": "application/json",
                    "Accept-Language": "zh-CN,zh;q=0.9",
                    "Referer": SITE + "/",
                },
                timeout=30,
            )
            r.raise_for_status()
            data = r.json() or {}
            if data.get("searchList"):
                return data
            last = data or last
        except Exception:
            pass
        try:
            time.sleep(0.6 * (attempt + 1))
        except Exception:
            pass
    return last


def _search_by_keywords(keywords, page: int) -> dict:
    """多关键词轮换：第 N 页用第 N 个关键词（循环），避免搜索无法翻页。"""
    page = max(1, int(page or 1))
    kws = [k for k in (keywords or []) if k]
    if not kws:
        kws = ["短剧"]
    key = kws[(page - 1) % len(kws)]
    p = _search_loader(key)
    rows = p.get("searchList") or []
    # 去重空 id
    out = []
    seen = set()
    for x in rows:
        it = _item(x)
        vid = str(it.get("vod_id") or "")
        if not vid or vid in seen:
            continue
        seen.add(vid)
        out.append(it)
    # 虚拟页数：关键词数；若站点有 totalCount 也参考
    total = int(p.get("totalCount") or 0)
    pagecount = max(len(kws), (total + 9) // 10 if total else len(kws))
    return {
        "page": page,
        "pagecount": max(1, pagecount),
        "limit": len(out),
        "total": total or len(out) * pagecount,
        "list": out,
    }


_SEL_CACHE = {}

def _selector_groups(ct):
    """取某内容域的二级分类（站点 selectorList），按域缓存。"""
    ct = str(ct or "").strip()
    if not ct:
        return []
    if ct in _SEL_CACHE:
        return _SEL_CACHE[ct]
    groups = []
    try:
        data = _data(SITE + "/category/" + ct)
        ld = data.get("loaderData") or {}
        page = {}
        for v in ld.values():
            if isinstance(v, dict) and "selectorList" in v:
                page = v
                break
        for row in (page.get("selectorList") or []):
            items = row.get("items") or []
            if not items:
                continue
            vals = [{"n": "全部", "v": ""}]
            for it in items:
                sid = str(it.get("selector_item_id") or "").strip()
                nm = str(it.get("show_name") or "").strip()
                if sid and nm:
                    vals.append({"n": nm, "v": sid})
            groups.append({"key": "cate", "name": str(row.get("row_name") or "分类"), "value": vals})
    except Exception:
        groups = []
    _SEL_CACHE[ct] = groups
    return groups

RANK_UA = "Googlebot/2.1 (+http://www.google.com/bot.html)"

def _rank_page(url):
    """榜单页：只对爬虫 UA 下发 rankList，普通 UA 返回空 content。"""
    last_err = None
    for attempt in range(3):
        try:
            r = requests.get(
                url,
                headers={
                    "User-Agent": RANK_UA,
                    "Accept-Language": "zh-CN,zh;q=0.9",
                    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
                },
                timeout=30,
            )
            r.raise_for_status()
            r.encoding = r.encoding or "utf-8"
            if not r.text or "_ROUTER_DATA" not in r.text:
                raise RuntimeError("empty or invalid page")
            return r.text
        except Exception as e:
            last_err = e
            time.sleep(0.6 * (attempt + 1))
    raise last_err

def _rank_item(x):
    x = x or {}
    cnt = x.get("episodeCount") or x.get("openEpisodeCount") or 0
    return {
        "vod_id": str(x.get("seriesId") or x.get("id") or ""),
        "vod_name": str(x.get("title") or "未命名"),
        "vod_pic": str(x.get("cover") or ""),
        "vod_remarks": ("全%s集" % cnt) if cnt else "",
        "vod_content": str(x.get("description") or ""),
    }

def _rank_loader(page):
    """短剧榜（混合流）: /rank/hot-drama?page=N。"""
    page = max(1, int(page or 1))
    path = SITE + "/rank/hot-drama"
    if page > 1:
        path += "?page=" + str(page)
    html = _rank_page(path)
    m = re.search(r"(?:window\.)?_ROUTER_DATA\s*=\s*", html)
    if not m:
        return {}
    try:
        data = json.JSONDecoder().raw_decode(html[m.end():])[0]
    except (ValueError, TypeError):
        return {}
    ld = data.get("loaderData") or {}
    for v in ld.values():
        if isinstance(v, dict) and "content" in v:
            return v.get("content") or {}
    return {}

def _category_loader(page, q):
    """分类页: /category/<ct>[/<cate>]?page=N。"""
    page = max(1, int(page or 1))
    q = dict(q or {})
    ct = str(q.get("ct") or "real-drama").strip() or "real-drama"
    cate = str(q.get("cate") or "").strip()
    path = SITE + "/category/" + ct + (("/" + cate) if cate else "")
    if page > 1:
        path += "?page=" + str(page)
    last = {}
    for attempt in range(3):
        try:
            data = _data(path)
            ld = data.get("loaderData") or {}
            p2 = {}
            for v in ld.values():
                if isinstance(v, dict) and ("recommendList" in v or "pagination" in v):
                    p2 = v
                    break
            rows = p2.get("recommendList") or []
            if rows or page > 1:
                return p2
            last = p2 or last
        except Exception:
            pass
        try:
            time.sleep(0.8 * (attempt + 1))
        except Exception:
            pass
    return last



# ======================================================================
# 发现频道 / 榜单 / 弹幕（移植 openhongguo Discover、ShortRank、Danmaku）
# ======================================================================

# 频道：type_id -> (名称, 请求 tab_type, 响应 tab_type, bottom_tab_type)
# tab 值来自 openhongguo protocol/channel.go 实测映射。
_DISCOVER_CHANNELS = {
    "recommend": ("推荐", "-1", 16, "7"),
    "real": ("真人剧", "39", 39, "7"),
    "comic": ("漫剧", "36", 36, "7"),
    "find": ("找剧", "8", 8, "0"),
}
# cell/change 续页游标缓存：type_id -> {page: continuation}
_DISCOVER_CURSORS = {}
_DISCOVER_LOCK = threading.Lock()
_SHORT_RANK_CELL = "7470092475068071998"


def _parse_catalog_cells(cells, out, seen):
    """递归解析 bookmall cell 里的短剧卡片（openhongguo appendCatalogCell）。"""
    for cell in cells or []:
        if not isinstance(cell, Mapping):
            continue
        vd = cell.get("video_data")
        if isinstance(vd, Mapping):
            vd = [vd]
        for v in vd or []:
            if not isinstance(v, Mapping):
                continue
            det = v.get("video_detail") or {}
            sid = str(v.get("series_id") or "")
            title = str(det.get("series_title") or v.get("title") or "")
            if sid and title and sid not in seen:
                seen.add(sid)
                out.append({
                    "series_id": sid, "series_title": title,
                    "series_cover": str(det.get("series_cover") or ""),
                    "series_intro": str(det.get("series_intro") or ""),
                    "episode_cnt": det.get("episode_cnt") or len(det.get("video_list") or []),
                })
        det = cell.get("video_detail") or {}
        for card in det.get("video_detail_list") or []:
            if not isinstance(card, Mapping):
                continue
            sid = str(card.get("series_id_str") or card.get("series_id") or "")
            title = str(card.get("series_title") or "")
            if sid and title and sid not in seen:
                seen.add(sid)
                out.append({
                    "series_id": sid, "series_title": title,
                    "series_cover": str(card.get("series_cover") or ""),
                    "series_intro": str(card.get("series_intro") or ""),
                    "episode_cnt": card.get("episode_cnt") or 0,
                })
        _parse_catalog_cells(cell.get("cell_data"), out, seen)
    return out


def _discover_first_page(channel_id: str):
    """书城 tab 预加载 + 第一个 cell/change 页。返回 (items, continuation)。"""
    _name, req_tab, resp_tab, bottom = _DISCOVER_CHANNELS[channel_id]
    prof = _ensure_profile()
    values = _device_values(prof)
    values.update({
        "tab_type": req_tab, "offset": "0", "client_req_type": "3",
        "bottom_tab_type": bottom, "bottom_tab_type_list": "7,0,1,2,3,4",
    })
    data = _signed_request(
        API_ORIGIN + "/reading/bookapi/bookmall/tab/v", values, prof, timeout=30,
    )
    if not _api_code_ok(data):
        raise HongguoPluginError("discover 拒绝: %s" % (data.get("message") or data.get("code")))
    tabs = ((data.get("data") or {}).get("tab_item")) or []
    items, seen, cont = [], set(), None
    for tab in tabs:
        if not isinstance(tab, Mapping) or tab.get("tab_type") != resp_tab:
            continue
        _parse_catalog_cells(tab.get("cell_data"), items, seen)
        # 无限流容器：带嵌套卡片的 cell；没有时退回第一个可用 cell（找剧）
        fallback = None
        for cell in tab.get("cell_data") or []:
            if not isinstance(cell, Mapping):
                continue
            cell_id = str(cell.get("cell_id_str") or "")
            show_type = cell.get("show_type")
            if not cell_id or not show_type or not tab.get("session_id"):
                continue
            cand = {
                "cell_id": cell_id, "session_id": str(tab.get("session_id")),
                "show_type": str(show_type), "tab_type": str(resp_tab),
                "client_template": str(tab.get("client_template") or ""),
                "offset": "0",
            }
            if cell.get("cell_data"):
                cont = cand
                break
            if fallback is None:
                fallback = cand
        if cont is None:
            cont = fallback
    if cont:
        more, cont = _cell_change_page(cont, seen)
        items.extend(more)
    return items, cont


def _cell_change_page(cont: dict, seen=None):
    """cell/change 续页一页。返回 (items, next_continuation 或 None)。"""
    prof = _ensure_profile()
    values = _device_values(prof)
    values.update({
        "cell_id": cont["cell_id"], "offset": cont.get("offset") or "0",
        "limit": "20", "change_type": "0", "tab_type": cont["tab_type"],
        "show_type": cont["show_type"], "client_req_type": "2",
        "session_id": cont["session_id"],
    })
    if cont.get("client_template") not in ("", "0", None):
        values["client_template"] = cont["client_template"]
    data = _signed_request(
        API_ORIGIN + "/reading/bookapi/bookmall/cell/change/v",
        values, prof, timeout=30,
    )
    if not _api_code_ok(data):
        raise HongguoPluginError("cell/change 拒绝: %s" % (data.get("message") or data.get("code")))
    payload = data.get("data") or {}
    items = _parse_catalog_cells([payload.get("cell_view") or {}], [], seen or set())
    next_cont = None
    next_offset = payload.get("next_offset")
    if payload.get("has_more") and isinstance(next_offset, int) and next_offset > 0 and items:
        next_cont = dict(cont)
        next_cont["offset"] = str(next_offset)
        if payload.get("session_id"):
            next_cont["session_id"] = str(payload["session_id"])
    return items, next_cont


def _discover_page(channel_id: str, page: int):
    """发现频道第 page 页（TVBox pg 映射到 cell/change 游标链）。"""
    page = max(1, int(page or 1))
    with _DISCOVER_LOCK:
        cursors = _DISCOVER_CURSORS.setdefault(channel_id, {})
    if page == 1:
        items, cont = _discover_first_page(channel_id)
        with _DISCOVER_LOCK:
            cursors.clear()
            if cont:
                cursors[2] = cont
        return items, bool(cont)
    # 游标链缺失时从第一页走起（有界，避免无限请求）
    current = 1
    with _DISCOVER_LOCK:
        cont = cursors.get(page)
    if cont is None:
        _items, cont = _discover_first_page(channel_id)
        with _DISCOVER_LOCK:
            cursors.clear()
            if cont:
                cursors[2] = cont
        current = 2
        while cont and current < page:
            _more, cont = _cell_change_page(cont)
            current += 1
            with _DISCOVER_LOCK:
                if cont:
                    cursors[current] = cont
        if cont is None:
            return [], False
    items, next_cont = _cell_change_page(cont)
    with _DISCOVER_LOCK:
        if next_cont:
            cursors[page + 1] = next_cont
    return items, bool(next_cont)


def _short_rank_page(page: int):
    """短剧热播榜：ShortRankCell 的 cell/change（openhongguo ShortRank）。

    content 默认 all（综合热播）；翻页带 offset +
    filter_ids（已展示 id，服务端跳过）+ session。
    """
    page = max(1, int(page or 1))
    prof = _ensure_profile()
    seen_ids = []
    session = ""
    offset = 0
    items = []
    for current in range(1, page + 1):
        values = _device_values(prof)
        values.update({
            "cell_id": _SHORT_RANK_CELL, "tab_type": "26",
            "selected_items": "all",
            "offset": str(offset), "limit": "0", "client_req_type": "2",
            "client_template": "2",
            "unlimited_selector_change_type": "1" if offset == 0 else "2",
        })
        if seen_ids:
            values["filter_ids"] = ",".join(seen_ids[-200:])
        if session:
            values["session_id"] = session
        values["user_is_login"] = "0"
        data = _signed_request(
            API_ORIGIN + "/reading/bookapi/bookmall/cell/change/v1/",
            values, prof, timeout=30,
        )
        if not _api_code_ok(data):
            raise HongguoPluginError("short rank 拒绝: %s" % (data.get("message") or data.get("code")))
        payload = data.get("data") or {}
        seen = set(seen_ids)
        items = _parse_catalog_cells([payload.get("cell_view") or {}], [], seen)
        seen_ids.extend(x["series_id"] for x in items)
        session = str(payload.get("session_id") or session)
        next_offset = payload.get("next_offset")
        has_more = bool(payload.get("has_more")) and isinstance(next_offset, int) and next_offset > offset
        if current == page:
            return items, has_more
        if not has_more:
            return [], False
        offset = next_offset
    return items, False


def _danmaku_xml(series_id: str, episode_id: str, duration_ms: int = 0) -> str:
    """拉一集全部弹幕窗口，拼 B 站 XML 格式（短剧页签 play.danmaku）。

    接口与请求体来自 openhongguo DanmakuBody：comment_type=20、
    comment_source=601、server_channel=1000，按播放时间窗口分页。
    """
    from xml.sax.saxutils import escape as _xml_escape

    prof = _ensure_profile()
    duration_ms = int(duration_ms or 0) or 60 * 60 * 1000
    start = 0
    cursor = ""
    rows = []
    for _window in range(40):
        body = json.dumps(
            {
                "aid": 8662, "comment_source": 601, "server_channel": 1000,
                "comment_type": 20, "compliance_status": 0, "count": 90,
                "cursor": cursor, "group_id": str(episode_id),
                "group_type": 30, "sort": 1,
                "business_param": {
                    "book_id": str(series_id), "start_offset_time": start,
                    "playlet_item_duration": duration_ms,
                    "need_danmaku_guide_type": [1, 3, 4, 2],
                },
            },
            separators=(",", ":"),
        ).encode("utf-8")
        data = _signed_request(
            API_ORIGIN + "/novel/commentapi/comment/list/%s/v1/" % episode_id,
            _device_values(prof), prof, body=body,
            extra_headers={"Content-Type": "application/json; charset=utf-8"},
            timeout=30,
        )
        if not _api_code_ok(data):
            break
        payload = data.get("data") or {}
        for row in payload.get("data_list") or []:
            comment = (row or {}).get("comment") or {}
            offset = ((comment.get("expand") or {}).get("offset_time"))
            text = str(((comment.get("common") or {}).get("content") or {}).get("text") or "").strip()
            if offset is None or not text or len(text) > 80:
                continue
            seconds = int(offset) / 1000.0
            if seconds <= 0:
                continue
            rows.append((seconds, text))
        info = payload.get("common_list_info") or {}
        extra = payload.get("extra") or {}
        next_start = extra.get("next_query_danmaku_list_time")
        if not info.get("has_more") or not isinstance(next_start, (int, float)):
            break
        if int(next_start) <= start or int(next_start) >= duration_ms:
            break
        start = int(next_start)
        cursor = str(info.get("cursor") or "")
    rows.sort(key=lambda x: x[0])
    parts = ['<?xml version="1.0" encoding="UTF-8"?><i>']
    for seconds, text in rows:
        parts.append(
            '<d p="%.2f,1,25,16777215">%s</d>' % (seconds, _xml_escape(text))
        )
    parts.append("</i>")
    return "".join(parts)


# ---------------------------------------------------------------------------
# 糖果（小果影视 / guoapp）红果模块逻辑移植
#
# 来源：jiaguoliang2022/guoapp 仓库 bundled-modules/hongguo
# （manifest.json runtime=js，main.js 约 5600 行，GPL-3.0）。
# 该模块是给糖果 App 引擎跑的同步 JS（module.exports +
# 宿主 host 桥：host.fetch/cacheGet/md5/aes 等），影视壳 py
# 环境没有 JS 引擎，无法运行时直接调用，故照其接口逻辑移植
# 到 Python，骨架/签名/解密/流服务复用 MyDouyin 逻辑版。
# 移植的糖果独有能力：
#   - 官方榜单：plan/v + cell/change，全部/真人/漫剧/AI
#     四组 28 个榜（推荐/热播/臻果/预约/新剧/热搜/追更/
#     必看/收藏），行指标取接口原文；
#   - 题材分类：new_category/landing 题材面板 + 题材列表；
#   - 分类目录：distribution/category/landpage（真人/漫剧/AI）；
#   - 多季：seriesPack album_info 拿同专辑各季；
#   - 剧评：commentapi 整剧剧评（comment_source=1，
#     server_channel=34），游标分页。
# 未移植：听书/小说（book- 音频）、账号登录、下载。
# ---------------------------------------------------------------------------

_CANDY_RANK_GROUPS = {
    "all": ("全部", {
        "ranklist_hot_sc": "推荐榜", "ranklist_hot_play_sc": "热播榜",
        "ranklist_prestige": "臻果榜", "ranklist_subscribe": "预约榜",
        "ranklist_new_rank_sc": "新剧榜", "ranklist_hot_search_sc": "热搜榜",
        "ranklist_chase_update": "追更榜", "ranklist_must_watch": "必看榜",
        "ranklist_followed": "收藏榜",
    }),
    "human": ("真人剧", {
        "human_hot_sc": "推荐榜", "human_hot_play": "热播榜",
        "human_new_rank": "新剧榜", "human_subscribe": "预约榜",
        "human_hot_search": "热搜榜", "human_must_watch": "必看榜",
        "human_followed": "收藏榜",
    }),
    "comic_series_rank": ("漫剧", {
        "comic_series_hot_rank": "推荐榜", "comic_series_hot_play": "热播榜",
        "comic_series_new_rank": "新剧榜", "comic_series_subscribe": "预约榜",
        "comic_series_hot_search": "热搜榜",
    }),
    "ai_playlet": ("AI剧", {
        "ai_playlet_hot_sc": "推荐榜", "ai_playlet_hot_play": "热播榜",
        "ai_playlet_new_rank": "新剧榜", "ai_playlet_subscribe": "预约榜",
        "ai_playlet_hot_search": "热搜榜", "ai_playlet_must_watch": "必看榜",
        "ai_playlet_followed": "收藏榜",
    }),
}
_CANDY_GENRES = {
    "short_play": ("真人剧", "default"),
    "comic_series": ("漫剧", "comic_series"),
    "ai_series": ("AI剧", "ai_series"),
}
_CANDY_RANK_CURSORS = {}
_CANDY_TAG_CACHE = {"at": 0, "items": []}
_CANDY_LOCK = threading.Lock()


def _candy_row_item(row, rank=0, metric=""):
    """糖果 dramaFromRow 的精简版：榜单/目录行 -> TVBox item。"""
    if not isinstance(row, Mapping):
        return None
    vd = row.get("video_data") if isinstance(row.get("video_data"), Mapping) and row.get("video_data") else row
    sid = str(vd.get("series_id_str") or vd.get("series_id")
              or row.get("series_id_str") or row.get("series_id") or "")
    if not sid.isdigit():
        return None
    title = str(vd.get("series_title") or vd.get("series_name") or vd.get("title")
                or row.get("series_name") or row.get("name") or "")
    if not title:
        return None
    count = vd.get("episode_cnt") or row.get("episode_cnt") or 0
    remark = str(vd.get("episode_right_text") or row.get("episode_right_text") or "")
    if metric:
        remark = metric
    elif not remark and count:
        remark = "共%s集" % count
    if rank:
        remark = ("第%d名 · %s" % (rank, remark)) if remark else "第%d名" % rank
    return {
        "vod_id": sid,
        "vod_name": title,
        "vod_pic": str(vd.get("series_cover") or vd.get("cover")
                       or row.get("series_cover") or row.get("cover") or ""),
        "vod_remarks": remark,
        "vod_content": str(vd.get("series_intro") or vd.get("video_desc")
                           or row.get("series_intro") or ""),
    }


def _candy_rank_metric(row):
    texts = []
    for it in row.get("secondary_info_list") or []:
        if isinstance(it, Mapping):
            t = str(it.get("content") or "")
            if t and t != "预告" and t not in texts:
                texts.append(t)
    return texts[0] if texts else ""


def _candy_rank_videos(cell):
    videos = []

    def visit(node):
        if not isinstance(node, Mapping):
            return
        vd = node.get("video_data")
        if isinstance(vd, Mapping):
            vd = [vd]
        for v in vd or []:
            if isinstance(v, Mapping):
                videos.append(v)
        for child in node.get("cell_data") or []:
            visit(child)

    visit(cell)
    return videos


def _candy_rank_params(group, sub):
    return {
        "scene": "10", "from": "video_ranklist", "bookstore_tab_type": "26",
        "selected_items": group, "sub_selected_items": sub,
        "panel_selected_items": "", "background_selected_items": "",
    }


def _candy_rank_first(group, sub):
    prof = _ensure_profile()
    values = _device_values(prof)
    values.update(_candy_rank_params(group, sub))
    data = _signed_request(API_ORIGIN + "/reading/bookapi/plan/v",
                           values, prof, timeout=30)
    if not _api_code_ok(data):
        raise HongguoPluginError("官方榜单拒绝: %s" % (data.get("message") or data.get("code")))
    cell = None
    for it in data.get("data") or []:
        if isinstance(it, Mapping) and it.get("cell_id_str") and isinstance(it.get("cell_data"), list):
            cell = it
            break
    if cell is None:
        raise HongguoPluginError("官方榜单未返回榜单数据")
    return {
        "videos": _candy_rank_videos(cell),
        "cell_id": str(cell.get("cell_id_str") or ""),
        "session_id": str(cell.get("session_id") or ""),
        "rank_version": str(cell.get("rank_version") or ""),
        "next_offset": cell.get("next_offset") or 0,
        "has_more": cell.get("has_more") is True,
    }


def _candy_rank_next(group, sub, ctx):
    prof = _ensure_profile()
    values = _device_values(prof)
    values.update(_candy_rank_params(group, sub))
    values.update({
        "tab_type": "26", "cell_id": ctx["cell_id"],
        "offset": str(ctx["next_offset"]), "session_id": ctx["session_id"],
        "rank_version": ctx["rank_version"], "limit": "40", "change_type": "1",
    })
    data = _signed_request(
        API_ORIGIN + "/reading/bookapi/bookmall/cell/change/v1/",
        values, prof, timeout=30)
    if not _api_code_ok(data):
        raise HongguoPluginError("官方榜单分页拒绝: %s" % (data.get("message") or data.get("code")))
    payload = data.get("data") or {}
    view = payload.get("cell_view")
    if not isinstance(view, Mapping):
        raise HongguoPluginError("官方榜单分页未返回数据")
    return {
        "videos": _candy_rank_videos(view),
        "cell_id": ctx["cell_id"],
        "session_id": str(payload.get("session_id") or ctx["session_id"]),
        "rank_version": str(payload.get("rank_version") or ctx["rank_version"]),
        "next_offset": payload.get("next_offset") or 0,
        "has_more": payload.get("has_more") is True,
    }


def _candy_ranking_page(group, sub, page):
    """糖果 officialRankingPage：plan/v 第一页 + cell/change 续页。"""
    page = max(1, int(page or 1))
    key = group + ":" + sub
    with _CANDY_LOCK:
        ctx = _CANDY_RANK_CURSORS.get(key)
    rank_base = 0
    cell = None
    if page > 1 and ctx and ctx.get("page") == page - 1 and ctx.get("has_more"):
        rank_base = ctx.get("rank_base") or 0
        cell = _candy_rank_next(group, sub, ctx)
    if cell is None:
        cell = _candy_rank_first(group, sub)
        for _cur in range(1, page):
            if not cell["has_more"] or not cell["next_offset"]:
                return [], False
            rank_base += len(cell["videos"])
            cell = _candy_rank_next(group, sub, cell)
    items, seen = [], set()
    for row in cell["videos"]:
        it = _candy_row_item(row, rank=rank_base + len(items) + 1,
                             metric=_candy_rank_metric(row))
        if it is None or it["vod_id"] in seen:
            continue
        seen.add(it["vod_id"])
        items.append(it)
    if not items:
        raise HongguoPluginError("官方榜单没有可展示的剧集")
    with _CANDY_LOCK:
        _CANDY_RANK_CURSORS[key] = dict(
            cell, page=page, rank_base=rank_base + len(items))
    return items, bool(cell["has_more"])


def _candy_catalog_page(genre_key, page):
    """糖果 appCatalog 单页版：landpage 目录（offset 分页）。"""
    name, scene = _CANDY_GENRES[genre_key]
    page = max(1, int(page or 1))
    offset = (page - 1) * 54
    prof = _ensure_profile()
    payload = {
        "req_scene": scene, "offset": offset, "limit": 54,
        "req_type": "only_content", "need_selector_panel": False,
        "client_req_type": 2 if offset > 0 else 3, "session_id": "",
        "filter_ids": "",
        "select_items": {
            "genre": [genre_key], "sort": ["online_time"], "gender": [],
            "category_dim_theme": [], "category_dim_role": [],
            "category_dim_epoch": [], "online_time": [],
            "creation_status": [],
        },
    }
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    data = _signed_request(
        API_ORIGIN + "/reading/distribution/category/landpage/v/",
        _device_values(prof), prof, body=body,
        extra_headers={"Content-Type": "application/json; charset=utf-8"},
        timeout=30)
    if not _api_code_ok(data):
        raise HongguoPluginError("分类目录拒绝: %s" % (data.get("message") or data.get("code")))
    payload_data = data.get("data") or {}
    rows = payload_data.get("video_data") or []
    items, seen = [], set()
    for row in rows:
        it = _candy_row_item(row)
        if it is None or it["vod_id"] in seen:
            continue
        seen.add(it["vod_id"])
        items.append(it)
    if not items:
        raise HongguoPluginError("分类目录为空")
    return items, payload_data.get("has_more") is True


def _candy_tag_categories():
    """糖果 fetchTagCategories：题材面板（缓存 30 分钟，失败返回旧/空）。"""
    now = time.time()
    with _CANDY_LOCK:
        if _CANDY_TAG_CACHE["items"] and now - _CANDY_TAG_CACHE["at"] < 1800:
            return list(_CANDY_TAG_CACHE["items"])
    prof = _ensure_profile()
    values = _device_values(prof)
    values.update({
        "genre_type": "130", "query_gender": "1", "category_type": "5",
        "page_version": "2", "source": "detail", "limit": "12",
        "offset": "0", "client_req_type": "3", "category_id": "5000",
        "selected_item_from_front_page": "5000",
        "is_merged_landing_page": "true", "category_new_page_715": "1",
    })
    data = _signed_request(
        API_ORIGIN + "/reading/bookapi/new_category/landing/v/",
        values, prof, timeout=30)
    if not _api_code_ok(data):
        raise HongguoPluginError("题材列表拒绝: %s" % (data.get("message") or data.get("code")))
    found, seen = [], set()
    selector = ((data.get("data") or {}).get("selector")) or {}
    for row in selector.get("rows") or []:
        if not isinstance(row, Mapping) or str(row.get("type")) != "dialog_bottom":
            continue
        for it in row.get("items") or []:
            if not isinstance(it, Mapping):
                continue
            cid = "tag:" + str(it.get("selector_item_id") or "")
            name = str(it.get("show_name") or "")
            if not name or cid in seen or not re.match(r"^tag:cate_[0-9]{1,9}$", cid):
                continue
            seen.add(cid)
            found.append({"type_id": cid, "type_name": name})
    if found:
        with _CANDY_LOCK:
            _CANDY_TAG_CACHE.update(at=now, items=found)
    return found


def _candy_tag_page(category, page):
    """糖果 tagPage：题材列表（offset 分页）。"""
    page = max(1, int(page or 1))
    offset = (page - 1) * 12
    prof = _ensure_profile()
    values = _device_values(prof)
    values.update({
        "genre_type": "130", "query_gender": "1", "category_type": "5",
        "page_version": "2", "source": "detail", "limit": "12",
        "offset": str(offset), "client_req_type": "2" if offset > 0 else "3",
        "category_id": "0",
        "selected_items": category[len("tag:"):],
        "selected_order": "new_sort_hot",
    })
    data = _signed_request(
        API_ORIGIN + "/reading/bookapi/new_category/landing/v/",
        values, prof, timeout=30)
    if not _api_code_ok(data):
        raise HongguoPluginError("题材列表拒绝: %s" % (data.get("message") or data.get("code")))
    payload = data.get("data") or {}
    items, seen = [], set()
    for row in payload.get("video_info") or []:
        it = _candy_row_item(row)
        if it is None or it["vod_id"] in seen:
            continue
        seen.add(it["vod_id"])
        items.append(it)
    if not items:
        raise HongguoPluginError("题材列表为空")
    return items, payload.get("has_more") is True


def _candy_seasons(series_id):
    """糖果 seasons：seriesPack album_info 拿同专辑各季 [(季号, 剧名, id)]。"""
    sid = str(series_id or "")
    if not sid.isdigit():
        return []
    prof = _ensure_profile()
    body = ('{"book_pack_channel":"inner_feed_detail","req_ids":[%s],'
            '"req_fields":["album_id","album_title","album_serial_count",'
            '"series_in_album_order","album_series_ids"]}' % sid).encode("utf-8")
    data = _signed_request(
        API_ORIGIN + "/reading/distribution/book_pack_fields/inner_feed_detail/v1/",
        _device_values(prof), prof, body=body,
        extra_headers={"Content-Type": "application/json; charset=utf-8"},
        timeout=30)
    if not _api_code_ok(data):
        return []
    album = (((data.get("data") or {}).get(sid) or {}).get("album_info")) or {}
    ids = [str(x) for x in (album.get("album_series_ids") or [])
           if str(x).isdigit()]
    if len(ids) < 2 or len(ids) > 60:
        return []
    # 批量补各季剧名（seasonPack 同接口多 id）
    names = {}
    try:
        body2 = ('{"book_pack_channel":"inner_feed_detail","req_ids":[%s],'
                 '"req_fields":["series_id","series_title","series_cover",'
                 '"episode_cnt"]}' % ",".join(ids)).encode("utf-8")
        data2 = _signed_request(
            API_ORIGIN + "/reading/distribution/book_pack_fields/inner_feed_detail/v1/",
            _device_values(prof), prof, body=body2,
            extra_headers={"Content-Type": "application/json; charset=utf-8"},
            timeout=30)
        for x in ids:
            row = (data2.get("data") or {}).get(x) or {}
            if isinstance(row, Mapping):
                base = row.get("base_info") if isinstance(row.get("base_info"), Mapping) else row
                names[x] = str(base.get("series_title") or base.get("series_name") or "")
    except Exception:
        pass
    return [(i + 1, names.get(x) or ("第%d季" % (i + 1)), x)
            for i, x in enumerate(ids)]


def _candy_reviews(series_id, cursor=""):
    """糖果 reviews：整剧剧评，游标分页。返回 (items, next_cursor, has_more)。"""
    sid = str(series_id or "").replace("hg-series-v1:", "")
    if not sid.isdigit():
        raise HongguoPluginError("该剧暂不支持剧评")
    prof = _ensure_profile()
    body = json.dumps({
        "comment_source": 1, "server_channel": 34, "group_id": sid,
        "group_type": 1, "comment_type": 2, "sort": 1, "count": 20,
        "cursor": str(cursor or ""), "aid": 8662, "compliance_status": 0,
        "business_param": {"book_id": sid, "need_count": not cursor},
    }, separators=(",", ":")).encode("utf-8")
    data = _signed_request(
        API_ORIGIN + "/novel/commentapi/comment/list/%s/v1/" % sid,
        _device_values(prof), prof, body=body,
        extra_headers={
            "Content-Type": "application/json; charset=utf-8",
            "Comment-Source": "1", "Server-Channel": "34",
        },
        timeout=30)
    if not _api_code_ok(data):
        raise HongguoPluginError("剧评拒绝: %s" % (data.get("message") or data.get("code")))
    payload = data.get("data") or {}
    items = []
    for row in payload.get("data_list") or []:
        comment = (row or {}).get("comment") or {}
        common = comment.get("common") or {}
        text = str(((common.get("content") or {}).get("text")) or "").strip()
        user = ((comment.get("user") or {}).get("base_info")) or {}
        author = str(user.get("user_name") or "")
        if not text and not author:
            continue
        expand = comment.get("expand") or {}
        items.append({
            "text": text,
            "author": author,
            "avatar": str(user.get("avatar") or ""),
            "score": str(expand.get("score") or ""),
            "likeCount": int((comment.get("stat") or {}).get("digg_count") or 0),
        })
    info = payload.get("common_list_info") or {}
    return items, str(info.get("cursor") or ""), bool(info.get("has_more"))



# ---------------------------------------------------------------------------
# 多季合并（默认带）：album 各季优先 + 基名搜索兜底
# 方法照 1216 红果多季修复版：基名剥完结篇/番外篇后缀 + 标点归一 +
# 缺失季定向探测；album（seriesPack）是站方同专辑列表，作主通道，
# 搜索发现作补漏，两边按季号合并、album 优先。
# ---------------------------------------------------------------------------
_HG_SEASON_RE = re.compile(r"第\s*([0-9]{1,3}|[一二两三四五六七八九十]{1,3})\s*[季部期辑]")
_HG_SEASON_EN_RE = re.compile(r"(?:Season|S)\s*([0-9]{1,3})\s*[）)】]?\s*$", re.I)
_HG_SEASON_BRACKET_RE = re.compile(r"[（(【]\s*([0-9]{1,3})\s*[）)】]\s*$")
_HG_TAIL_RE = re.compile(r"(?:[\s·\-—_：:.、]+)?(?<![0-9])([0-9]{1,3}|[一二三四五六七八九十]{1,3})\s*$")
_HG_MAIN_TAIL_RE = re.compile(r"(?:[\s·\-—_]*)(?:[（(]\s*([0-9]{1,2})\s*[)）]|(?<![0-9])([0-9]{1,2}))\s*$")
_HG_TAIL_SEASON_RE = re.compile(r"(?<![0-9一二两三四五六七八九十])([0-9]{1,3}|[一二两三四五六七八九十]{1,3})\s*[季期辑]\s*$")
_HG_SEASON_SUFFIX_RE = re.compile(r"(?:完结篇|番外篇|番外|大结局|完结|终章|最终季|最终篇)\s*$")
_HG_CN = "零一二三四五六七八九十"
_HG_TV_SEASON_CACHE = {}
_HG_TV_SEASON_LOCK = threading.Lock()


def _hg_cn(n):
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


def _hg_num(t):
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


def _hg_split_title(name):
    raw = str(name or "").strip()
    for sep in ("：", ":"):
        i = raw.find(sep)
        if 0 < i < len(raw) - 1:
            return raw[:i].strip(), raw[i + 1:].strip()
    return raw, ""


def _hg_season_no(name):
    m = _HG_SEASON_RE.search(name or "")
    if m:
        return _hg_num(m.group(1))
    en = _HG_SEASON_EN_RE.search(name or "")
    if en and len(str(name or "").strip()) - len(en.group(0)) >= 4:
        n = int(en.group(1))
        return n if 0 < n <= 99 else 0
    br = _HG_SEASON_BRACKET_RE.search(name or "")
    if br and len(str(name or "").strip()) - len(br.group(0)) >= 4:
        n = int(br.group(1))
        return n if 0 < n <= 99 else 0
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


def _hg_main_style(name):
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


def _hg_base_name(name):
    raw = str(name or "").strip()
    b = _HG_SEASON_RE.sub("", raw).strip("：:·-—_ 　")
    if b == raw:
        b = _HG_SEASON_EN_RE.sub("", raw).strip("：:·-—_ 　（(【")
    if b == raw:
        b = _HG_SEASON_BRACKET_RE.sub("", raw).strip("：:·-—_ 　")
    b = _HG_SEASON_SUFFIX_RE.sub("", b).strip("：:·-—_ 　")
    if b == raw:
        b2 = _HG_TAIL_RE.sub("", raw).strip("：:·-—_ 　")
        if len(b2) >= 4 and b2 != raw:
            b = b2
    if b == raw:
        b3 = _HG_TAIL_SEASON_RE.sub("", raw).strip("：:·-—_ 　")
        if len(b3) >= 4 and b3 != raw:
            b = b3
    if len(b) < 4:
        return ""
    return re.sub(r"[，,：:·\-—_、！!？?。\s]+", "", b)


def _hg_tv_season_sids(sid, title):
    """同剧各季 [(季号, sid)]；单季/找不到返回 []。

    album 主通道 + 基名搜索补漏（含缺失季定向探测）。
    完整结果缓存 1 小时；搜索通道失败（dirty）只短缓存，
    免得少季结果被长缓存毒化；单季负缓存 10 分钟。
    """
    sid = str(sid or "")
    cache_key = "hg_tv_seasons_v2_" + sid
    now = time.time()
    with _HG_TV_SEASON_LOCK:
        hit = _HG_TV_SEASON_CACHE.get(cache_key)
        if hit and now < hit[0]:
            return list(hit[1])
    base = _hg_base_name(title or "")
    if not base:
        return []
    if not _hg_season_no(title) and re.search(
            r"(?:完结篇|番外篇|番外)\s*$", str(title or "").strip()):
        return []
    cur_no = _hg_season_no(title) or 1
    found = {cur_no: sid}
    exact_flags = {cur_no: True}
    dirty = False

    # 主通道：seriesPack album 各季（站方同专辑列表）
    try:
        album = _candy_seasons(sid)
    except Exception:
        album = []
    if album and sid in [str(x[2]) for x in album]:
        parsed = []
        for idx, nm, cid in album:
            n = _hg_season_no(nm) or idx
            parsed.append((n, str(cid)))
        if len({n for n, _c in parsed}) == len(parsed):
            for n, cid in parsed:
                if n not in found:
                    found[n] = cid
                    exact_flags[n] = True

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

    def _exact(cnm, n):
        norm = re.sub(r"[，,：:·\-—_、\s]+", "", str(cnm or "").strip())
        return norm in (base + "第%s季" % _hg_cn(n),
                        base + "第%d季" % n) or (n == 1 and norm == base)

    def _extra_tail(cnm):
        return (not _hg_season_no(cnm) and re.search(
            r"(?:完结篇|番外篇|番外)\s*$", str(cnm or "").strip()))

    # 基名搜索第一页 + 第二页（学 hongguo-open-player：结果够多时
    # 再拉一页，季排不进第一页时不漏；本源另有定向探测兜底）
    base_rows = list(_rows(base) or [])
    if len(base_rows) >= 5:
        seen_row_ids = {str(r.get("series_id") or "") for r in base_rows
                        if isinstance(r, Mapping)}
        try:
            page2 = _search_loader(base, 2)
            for r in (page2.get("searchList") or []):
                if (isinstance(r, Mapping)
                        and str(r.get("series_id") or "") not in seen_row_ids):
                    base_rows.append(r)
        except Exception:
            dirty = True
    # 同季多版本择优（学 hongguo-open-player 排序择优）：精确剧名
    # 优先，其次集数多者优先；当前季与 album 已占的季不被搜索覆盖
    season_score = {}
    for r in base_rows:
        if not isinstance(r, Mapping):
            continue
        cid = str(r.get("series_id") or "")
        cnm = str(r.get("series_title") or "")
        if not cid or _hg_base_name(cnm) != base or _extra_tail(cnm):
            continue
        n = _hg_season_no(cnm) or 1
        if n == cur_no or (n in found and n not in season_score):
            continue
        try:
            cnt = int(r.get("episode_cnt") or 0)
        except Exception:
            cnt = 0
        score = (1 if _exact(cnm, n) else 0, cnt)
        if n not in found or score > season_score.get(n, (-1, -1)):
            found[n] = cid
            exact_flags[n] = bool(score[0])
            season_score[n] = score
    # 缺失季定向探测：基名搜索只回一页，后面的季可能排不进结果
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
    ttl = 600 if (dirty or not seasons) else 3600
    with _HG_TV_SEASON_LOCK:
        if len(_HG_TV_SEASON_CACHE) > 200:
            _HG_TV_SEASON_CACHE.clear()
        _HG_TV_SEASON_CACHE[cache_key] = (now + ttl, list(seasons))
    return seasons


# ===== 真果鉴多站源扩展（kuoluoss/zhenguojian，只读核查其 Go 站源核心）=====
# 项目为多站源短剧应用：红果/黄豆/黄剧/黄果剧场/黄果AI/黄果旧版/蓝果，
# 全部本地解析无自建服务器。本源实时调用：红果走上方 fqnovel 全功能；
# 黄剧走 api.huangju.net 访客授权 API；蓝果走 languo.ai HTML 解析
# （epPlaySrcs 直链）。黄豆(tideember.cc)/黄果剧场(huangguoai.fit)
# 助手出口不可达、黄果AI 播放需签名守卫，未并入，不编造。
import uuid as _zg_uuid
# 封面本地代理（2026-12-21 修复黄剧/蓝果无图片，同 zhenguojian2.py 同法）：
# 蓝果封面实测 200 但 binary/octet-stream 加密字节（AES-CBC，与
# zhenguojian2 黄果AI 同钥；列表 webp、详情 jpeg 均可解出真图片头），
# 且列表原解析先命中无图热搜行、详情 cover 为 HTML 转义字段，
# vod_pic 一直为空。统一走本地代理：带浏览器 UA 拉取 -> 解密 ->
# 以正常图片返回；明文图原样透传，拉取失败再带站点 Referer 重试
# （黄剧封面在本环境出口被挡未实测，代理对明文/加密/需 Referer
# 三种情况都覆盖）。红果封面明文 JPEG，不走代理、不改动。
_ZG_PIC_STATE = {"port": 0, "cache": {}}
_ZG_PIC_AES_KEY = b"f5d965df75336270"
_ZG_PIC_AES_IV = b"97b60394abc2fbe1"
_ZG_PIC_XOR_KEY = b"2019ysapp7527"
_ZG_PIC_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120 Safari/537.36")
def _zg_pic_is_image(data):
    return (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n"
            or data[:6] in (b"GIF87a", b"GIF89a")
            or (len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP")
            or (len(data) >= 12 and data[4:8] == b"ftyp"))
def _zg_pic_content_type(data):
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return "application/octet-stream"
def _zg_pic_decode(data):
    if _zg_pic_is_image(data):
        return data
    enc = data[16:] if data.startswith(b"Salted__") and len(data) > 16 else data
    try:
        plain = _aes_cbc_decrypt(_ZG_PIC_AES_KEY, _ZG_PIC_AES_IV, enc)
        if plain and plain[-1] <= 16:
            plain = plain[:-plain[-1]]
        if _zg_pic_is_image(plain):
            return plain
    except Exception:
        pass
    plain = bytearray(data)
    for i in range(min(100, len(plain))):
        plain[i] ^= _ZG_PIC_XOR_KEY[i % len(_ZG_PIC_XOR_KEY)]
    if _zg_pic_is_image(bytes(plain)):
        return bytes(plain)
    return data
def _zg_pic_fetch(url, referer=""):
    cache = _ZG_PIC_STATE["cache"]
    if url in cache:
        return cache[url]
    import requests as _rq
    headers = {"User-Agent": _ZG_PIC_UA,
               "Accept": "image/webp,image/jpeg,image/png,image/gif,*/*;q=0.5"}
    try:
        r = _rq.get(url, timeout=20, headers=headers)
        r.raise_for_status()
    except Exception:
        if not referer:
            raise
        # 个别图床无 Referer 403；也有图床带 Referer 反而 403，故先无后有
        r = _rq.get(url, timeout=20, headers=dict(headers, Referer=referer))
        r.raise_for_status()
    data = _zg_pic_decode(r.content)
    if len(cache) > 300:
        cache.clear()
    cache[url] = data
    return data
class _ZgPicHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def do_GET(self):
        try:
            qs = parse_qs(urlparse(self.path).query)
            url = qs.get("u", [""])[0]
            if not url.startswith("http"):
                raise ValueError("bad url")
            data = _zg_pic_fetch(url, qs.get("r", [""])[0])
            self.send_response(200)
            self.send_header("Content-Type", _zg_pic_content_type(data))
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
def _zg_pic_url(url, referer=""):
    url = str(url or "").strip().replace("&amp;", "&")
    if not url:
        return ""
    if url.startswith("//"):
        url = "https:" + url
    if not url.startswith("http"):
        return url
    if not _ZG_PIC_STATE["port"]:
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", 0), _ZgPicHandler)
            _ZG_PIC_STATE["port"] = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, daemon=True).start()
        except Exception:
            return url
    out = "http://127.0.0.1:%d/pic?u=%s" % (_ZG_PIC_STATE["port"], quote(url, safe=""))
    if referer:
        out += "&r=" + quote(referer, safe="")
    return out
_ZG_HJ_TOKEN = {"v": ""}
def _zg_hj(path, params=None):
    import requests as _rq
    h = {"User-Agent": "Mozilla/5.0 (Linux; Android 11; Pixel 5) AppleWebKit/537.36 Chrome/90.0.4430.91 Mobile Safari/537.36",
         "Referer": "https://huangju.net/", "Origin": "https://huangju.net", "Accept": "application/json"}
    if not _ZG_HJ_TOKEN["v"]:
        r = _rq.post("https://api.huangju.net/auth/guest", json={"deviceId": str(_zg_uuid.uuid4())}, headers=h, timeout=20)
        d = r.json(); _ZG_HJ_TOKEN["v"] = d.get("token") or (d.get("data") or {}).get("token") or ""
    h["Authorization"] = "Bearer " + _ZG_HJ_TOKEN["v"]
    r = _rq.get("https://api.huangju.net" + path, params=params, headers=h, timeout=25)
    if r.status_code == 401:
        _ZG_HJ_TOKEN["v"] = ""; return _zg_hj(path, params)
    d = r.json()
    return d.get("data", d) if isinstance(d, dict) else d
def _zg_item(vid, name, pic, remark):
    referer = "https://huangju.net/" if str(vid).startswith("hj::") else "https://languo.ai/"
    return {"vod_id": vid, "vod_name": name or "", "vod_pic": _zg_pic_url(pic, referer), "vod_remarks": remark or ""}
def _zg_huangju_page(page, query=""):
    params = {"page": page, "pageSize": 30}
    if query: params["q"] = query
    else: params["sort"] = "hot"
    d = _zg_hj("/dramas", params)
    items = [_zg_item("hj::%s-%s" % (x.get("slug"), x.get("id")), x.get("title"), x.get("coverUrl"),
             ("全%s集" % x.get("totalEpisodes")) if x.get("totalEpisodes") else "")
             for x in (d.get("items") or [])]
    return items, page * 30 < int(d.get("total") or 0)
def _zg_languo_page(page):
    import requests as _rq
    url = "https://languo.ai/duanju/" if page <= 1 else "https://languo.ai/duanju/%d/" % page
    html = _rq.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=25).text
    items, seen = [], set()
    for m in re.finditer(r'href="/video/(\d+)/"[^>]*>(.*?)</a>', html, re.S):
        vid, block = m.group(1), m.group(2)
        if vid in seen: continue
        # 页面前部是无图热搜行（ll-sp-row），先命中会把带图卡片去重掉，
        # 导致整页 vod_pic 为空；只收带 data-src 封面的卡片
        img = re.search(r'data-src="(https?://[^"]+)"', block)
        if not img: continue
        t = re.search(r"<strong>([^<]{1,120})</strong>", block) or re.search(r'alt="([^"]+)"', block) or re.search(r'title="([^"]+)"', block)
        if not t: continue
        seen.add(vid)
        items.append(_zg_item("lg::" + vid, t.group(1).strip(), img.group(1) if img else "", "蓝果"))
    return items, bool(items)
def _zg_languo_search(query):
    # 蓝果搜索走 /search/video/{词}/（2026-12-21 实测：表单
    # /search/?keyword= 服务端忽略关键词、回通用列表，不能用）。
    # 结果卡片与分类页同结构，但混有热门推荐卡片，只收标题含
    # 搜索词的带图卡片，防无关热门污染搜索结果。
    import requests as _rq
    kw = str(query or "").strip()
    if not kw:
        return []
    html = _rq.get("https://languo.ai/search/video/" + quote(kw, safe="") + "/",
                   headers={"User-Agent": "Mozilla/5.0"}, timeout=20).text
    items, seen = [], set()
    nkw = re.sub(r"\s+", "", kw)
    for m in re.finditer(r'href="/video/(\d+)/"[^>]*>(.*?)</a>', html, re.S):
        vid, block = m.group(1), m.group(2)
        if vid in seen:
            continue
        img = re.search(r'data-src="(https?://[^"]+)"', block)
        if not img:
            continue
        t = re.search(r"<strong>([^<]{1,120})</strong>", block) or re.search(r'alt="([^"]+)"', block) or re.search(r'title="([^"]+)"', block)
        if not t:
            continue
        title = t.group(1).strip()
        if nkw not in re.sub(r"\s+", "", title):
            continue
        seen.add(vid)
        items.append(_zg_item("lg::" + vid, title, img.group(1), "蓝果"))
    return items
def _zg_detail(vid):
    if vid.startswith("hj::"):
        d = _zg_hj("/dramas/" + vid[4:])
        eps = []
        for i, e in enumerate(d.get("episodes") or [], 1):
            if e.get("playable") is False: continue
            eps.append("第%d集$hjplay::%s" % (e.get("episodeNumber") or e.get("number") or i, e.get("id")))
        return {"vod_id": vid, "vod_name": d.get("title") or "", "vod_pic": _zg_pic_url(d.get("coverUrl"), "https://huangju.net/"),
                "vod_remarks": "黄剧", "vod_content": d.get("description") or d.get("synopsis") or "",
                "vod_play_from": "黄剧", "vod_play_url": "#".join(eps)}
    if vid.startswith("lg::"):
        import requests as _rq
        html = _rq.get("https://languo.ai/video/%s/" % vid[4:],
                       headers={"User-Agent": "Mozilla/5.0"}, timeout=25).text
        title = re.search(r'"title"\s*:\s*"([^"]{1,120})"', html)
        # 详情 cover 在 HTML 转义的 JSON 里（&#34;cover&#34;），且只是
        # 相对路径；og:image 的 expose 图床实测回空体不用，拼 pic 图床
        cover = re.search(r'&#34;cover&#34;:&#34;([^&]{0,300})&#34;', html) or re.search(r'"cover"\s*:\s*"([^"]{0,300})"', html)
        cover_url = cover.group(1).replace("\\/", "/") if cover else ""
        if cover_url.startswith("/"):
            cover_url = "https://pic.hfdqcn.cn" + cover_url
        srcs = {}
        m = re.search(r'"epPlaySrcs"\s*:\s*\{([^}]*)\}', html)
        if m:
            for n, u in re.findall(r'"(\d{1,4})"\s*:\s*"(https:[^"]+\.m3u8[^"]*)"', m.group(1)):
                srcs[int(n)] = u.replace("\\/", "/")
        eps = ["第%d集$%s" % (n, srcs[n]) for n in sorted(srcs)]
        return {"vod_id": vid, "vod_name": title.group(1) if title else "蓝果剧",
                "vod_pic": _zg_pic_url(cover_url, "https://languo.ai/"),
                "vod_remarks": "蓝果 全%d集" % len(eps), "vod_content": "",
                "vod_play_from": "蓝果", "vod_play_url": "#".join(eps)}
    return None
def _zg_play(eid):
    if eid.startswith("hjplay::"):
        d = _zg_hj("/play/" + eid[8:])
        return {"parse": 0, "url": d.get("url") or "",
                "header": {"Referer": "https://huangju.net/", "User-Agent": "Mozilla/5.0 (Linux; Android 11; Pixel 5) Chrome/90.0.4430.91 Mobile"}}
    return None


class Spider(_BaseSpider):
    # 设备走匿名注册档案（首次运行自动注册，见 _ensure_profile），
    # 不再依赖写死的注册设备；播放空结果时自动换设备重试。
    def __init__(self):
        self.device_id = ""
        self.install_id = ""
        self._durations = {}

    def _profile(self):
        prof = _ensure_profile()
        self.device_id = prof["device_id"]
        self.install_id = prof["install_id"]
        return prof

    def getName(self):
        return "真果鉴"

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
        try:
            _hg_cache_cleanup(False)
        except Exception:
            pass
        # 后台预注册匿名设备，首开不卡在注册请求上
        def _warm():
            try:
                self._profile()
            except Exception:
                pass
        try:
            threading.Thread(target=_warm, daemon=True).start()
        except Exception:
            pass
        return None

    def destroy(self):
        try:
            _hg_cache_cleanup(False)
        except Exception:
            pass

    # 分类：App 发现频道 + 热播榜 + AI剧（官网分类兜底保留筛选）
    # 糖果分类：推荐 + landpage 三 genre + 官方榜单精选 + 找剧，
    # 题材分类在 homeContent 动态追加（拉不到不显示）
    _CLASSES = [
        {"type_id": "recommend", "type_name": "推荐"},
        {"type_id": "candy:short_play", "type_name": "真人剧"},
        {"type_id": "candy:comic_series", "type_name": "漫剧"},
        {"type_id": "candy:ai_series", "type_name": "AI剧"},
        {"type_id": "rank:all:ranklist_hot_play_sc", "type_name": "热播榜"},
        {"type_id": "rank:all:ranklist_prestige", "type_name": "臻果榜"},
        {"type_id": "rank:all:ranklist_new_rank_sc", "type_name": "新剧榜"},
        {"type_id": "rank:all:ranklist_hot_search_sc", "type_name": "热搜榜"},
        {"type_id": "rank:human:human_hot_play", "type_name": "真人热播"},
        {"type_id": "rank:comic_series_rank:comic_series_hot_play", "type_name": "漫剧热播"},
        {"type_id": "rank:ai_playlet:ai_playlet_hot_play", "type_name": "AI热播"},
        {"type_id": "find", "type_name": "找剧"},
        {"type_id": "zg:huangju", "type_name": "黄剧"},
        {"type_id": "zg:languo", "type_name": "蓝果"},
    ]

    def _home_list(self):
        try:
            items, has_more = _discover_page("recommend", 1)
            out = [_item(x) for x in items]
            if has_more and len(out) < 20:
                # 首页多拉一页续页，条数更充实
                more, _ = _discover_page("recommend", 2)
                seen = {x["vod_id"] for x in out}
                out.extend(_item(x) for x in more if x["series_id"] not in seen)
            return out
        except Exception:
            pass
        # App 发现失败时退回官网首页 SSR
        try:
            data = _data(SITE + "/")
            page = (data.get("loaderData") or {}).get("page") or {}
            out, seen = [], set()
            for sec in (page.get("homeSections") or []):
                for v in (sec.get("video_list") or []):
                    it = _item(v)
                    vid = str(it.get("vod_id") or "")
                    if vid and vid not in seen:
                        seen.add(vid)
                        out.append(it)
            return out
        except Exception:
            return []

    def homeContent(self, filter):
        filter_dict = {
            c["type_id"]: (_selector_groups("ai-drama") if c["type_id"] == "ai-drama" else [])
            for c in self._CLASSES
        }
        classes = list(self._CLASSES)
        try:
            classes = classes + _candy_tag_categories()[:60]
        except Exception:
            pass
        return {
            "class": classes,
            "filters": filter_dict,
            "list": self._home_list()[:40],
        }

    def homeVideoContent(self):
        return {"list": self._home_list()[:60]}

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
        if not isinstance(extend, dict):
            extend = {}
        ct = str(tid or "").strip()
        if ct.startswith("zg:"):
            try:
                items, has_more = _zg_huangju_page(page) if ct == "zg:huangju" else _zg_languo_page(page)
            except Exception:
                items, has_more = [], False
            return {"page": page, "pagecount": page + 1 if has_more else page, "limit": len(items), "total": len(items), "list": items}
        # 糖果：官方榜单 / landpage 分类 / 题材
        if ct.startswith("rank:") or ct.startswith("candy:") or ct.startswith("tag:"):
            try:
                if ct.startswith("rank:"):
                    _p, group, sub = ct.split(":", 2)
                    items, has_more = _candy_ranking_page(group, sub, page)
                elif ct.startswith("candy:"):
                    items, has_more = _candy_catalog_page(ct.split(":", 1)[1], page)
                else:
                    items, has_more = _candy_tag_page(ct, page)
                return {
                    "page": page,
                    "pagecount": page + 1 if has_more else page,
                    "limit": len(items),
                    "total": len(items),
                    "list": items,
                }
            except Exception:
                if ct.startswith("rank:"):
                    ct = "rank"  # 榜单失败退回旧热播榜通道
                elif ct == "candy:comic_series":
                    ct = "comic"
                elif ct == "candy:ai_series":
                    ct = "ai-drama"
                elif ct == "candy:short_play":
                    ct = "real"
                else:
                    return {"page": page, "pagecount": page, "limit": 0,
                            "total": 0, "list": []}
        # App 发现频道 / 热播榜
        try:
            if ct in _DISCOVER_CHANNELS:
                items, has_more = _discover_page(ct, page)
                return {
                    "page": page,
                    "pagecount": page + 1 if has_more else page,
                    "limit": len(items),
                    "total": len(items),
                    "list": [_item(x) for x in items],
                }
            if ct == "rank":
                items, has_more = _short_rank_page(page)
                if items:
                    return {
                        "page": page,
                        "pagecount": page + 1 if has_more else page,
                        "limit": len(items),
                        "total": len(items),
                        "list": [_item(x) for x in items],
                    }
                raise HongguoPluginError("热播榜为空")
        except Exception:
            if ct in _DISCOVER_CHANNELS or ct == "rank":
                # App 通道失败时退回官网分类（真人/漫剧/榜单）
                fallback = {"recommend": "real-drama", "real": "real-drama",
                            "comic": "comic-drama", "find": "real-drama"}.get(ct)
                if ct == "rank":
                    p = _rank_loader(page)
                    rows = p.get("rankList") or []
                    page_data = p.get("pagination") or {}
                    return {
                        "page": page,
                        "pagecount": int(page_data.get("totalPages") or 1),
                        "limit": len(rows),
                        "total": int(page_data.get("total") or len(rows)),
                        "list": [_rank_item(x) for x in rows],
                    }
                ct = fallback or "real-drama"
            else:
                raise
        # AI剧 / 官网分类兜底（保留原筛选）
        if ct not in ("real-drama", "comic-drama", "ai-drama"):
            ct = "ai-drama" if ct == "ai-drama" else "real-drama"
        q = {"ct": ct, "cate": str(extend.get("cate") or "").strip()}
        p = _category_loader(page, q)
        rows = p.get("recommendList") or []
        page_data = p.get("pagination") or {}
        return {
            "page": page,
            "pagecount": int(page_data.get("totalPages") or 1),
            "limit": len(rows),
            "total": int(page_data.get("total") or len(rows)),
            "list": [_cat_item(x) for x in rows],
        }

    def searchContent(self, key, quick=False, pg="1"):
        try:
            page = max(1, int(pg))
        except (TypeError, ValueError):
            page = 1
        key = str(key or "").strip() or "短剧"
        try:
            p = _search_loader(key, page)
        except Exception:
            # 红果搜索挂了不拖死整页，黄剧/蓝果结果照样并入显示
            p = {}
        if not isinstance(p, dict):
            p = {}
        rows = p.get("searchList") or []
        out = [_item(x) for x in rows]
        # 黄剧/蓝果结果并入第一页：两者返回的已是 vod 格式
        # （hj::/lg:: id），直接接在红果结果后，不能再过 _item()
        # 洗一遍。旧写法把黄剧并进 p["list"]，但 _search_loader
        # 返回 searchList、无 list 键，且返回行也取 searchList，
        # 黄剧结果实际不显示；蓝果此前根本没并入搜索。
        hj_added, lg_added = [], []
        if page == 1:
            def _fetch_hj():
                try:
                    return list(_zg_huangju_page(1, query=key)[0] or [])[:10]
                except Exception:
                    return []
            def _fetch_lg():
                try:
                    return list(_zg_languo_search(key) or [])[:10]
                except Exception:
                    return []
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                fut_hj = pool.submit(_fetch_hj)
                fut_lg = pool.submit(_fetch_lg)
                hj_added = fut_hj.result()
                lg_added = fut_lg.result()
            out = out + hj_added + lg_added
        total = int(p.get("totalCount") or len(rows) or 0)
        pagecount = int(p.get("totalPages") or 0) or (max(1, (total + 9) // 10) if total else 1)
        return {
            "page": page,
            "pagecount": max(1, pagecount),
            "limit": len(out),
            "total": total + len(hj_added) + len(lg_added),
            "list": out,
        }


    def detailContent(self, ids):
        sid = str(ids[0] if isinstance(ids, (list, tuple)) else ids)
        if sid.startswith(("hj::", "lg::")):
            try:
                vod = _zg_detail(sid)
                return {"list": [vod]} if vod else {"list": []}
            except Exception:
                return {"list": []}
        sid = sid.replace("hg-series-v1:", "")
        meta = None
        try:
            meta = _series_detail_app(sid)
            if not meta.get("vids"):
                meta = None
        except Exception:
            meta = None
        if meta:
            vids = meta["vids"]
            self._durations.update(meta.get("durations") or {})
            name = meta.get("title") or ""
            pic = meta.get("cover") or ""
            intro = meta.get("intro") or ""
            remarks = meta.get("remarks") or (
                "全%s集" % meta["episode_cnt"] if meta.get("episode_cnt") else ""
            )
            actors = meta.get("actors") or []
            vod_class = ",".join(meta.get("tags") or [])
        else:
            # App 详情失败时退回官网详情页 SSR
            p = ((_data(SITE + "/detail?series_id=" + quote(sid, safe="")).get("loaderData") or {}).get("detail_page") or {})
            s = p.get("seriesDetail") or {}
            vids = _series_videos(sid)
            if not vids:
                vids = s.get("vid_list") or []
            actors = [str(x.get("nickname")) for x in (s.get("celebrities") or []) if isinstance(x, dict) and x.get("nickname")]
            name = str(s.get("series_name") or "")
            pic = str(s.get("series_cover") or "")
            intro = str(s.get("series_intro") or "")
            remarks = str(s.get("episode_right_text") or "")
            vod_class = ""
        # 多季默认带：每季一条线 + 全季连播 + 本季流畅；
        # 单季保持糖果版五档画质线不回归。
        seasons = []
        try:
            seasons = _hg_tv_season_sids(sid, name)
        except Exception:
            seasons = []
        line_defs = []  # (线路名, 清晰度, [(集名, token), ...])
        play_sources = []  # vod_flags（不放全季连播，防 payload 翻倍）
        multi_total = 0
        if len(seasons) > 1:
            cur_no = _hg_season_no(name) or 1
            # 各季严格升序排列展示（学 hongguo-open-player 系列全季排序）
            ordered = sorted(seasons, key=lambda t: t[0])
            season_vids = {sid: list(vids)}
            others = [c for _n, c in ordered if c != sid]
            if others:
                def _fetch_season(c):
                    m = _series_detail_app(c)
                    return c, (m.get("vids") or []), (m.get("durations") or {})
                try:
                    with concurrent.futures.ThreadPoolExecutor(
                            max_workers=min(4, len(others))) as pool:
                        futs = {pool.submit(_fetch_season, c): c for c in others}
                        for fut in concurrent.futures.as_completed(futs, timeout=25):
                            try:
                                c, sv, dur = fut.result(timeout=1)
                            except Exception:
                                continue
                            if sv:
                                season_vids[c] = sv
                                self._durations.update(dur)
                except Exception:
                    pass
            # 去重：同季重复条目（集号集相同/大半重叠）只留一份，当前季优先
            kept = []
            # 去重时当前季优先保留，展示顺序后面再按季号升序
            for n, c in sorted(ordered, key=lambda t: (t[1] != sid, t[0])):
                sv = season_vids.get(c) or []
                if not sv:
                    continue
                vset = set(sv)
                dup = False
                for _kn, _kc, kv in kept:
                    kset = set(kv)
                    small = min(len(vset), len(kset))
                    if small and len(vset & kset) >= max(1, int(small * 0.5)):
                        dup = True
                        break
                if not dup:
                    kept.append((n, c, sv))
            if len(kept) > 1:
                kept.sort(key=lambda t: t[0])  # 展示严格升序 1..N
                season_lines = []
                for n, c, sv in kept:
                    eps = [("第%d集" % (i + 1),
                            "%s1080:%s:%s" % (EPISODE_PREFIX, v, c))
                           for i, v in enumerate(sv)]
                    season_lines.append(("第%s季" % _hg_cn(n), eps))
                    multi_total += len(sv)
                binge_eps = []
                for (n, c, sv) in sorted(kept, key=lambda t: t[0]):
                    binge_eps.extend(
                        ("第%s季第%d集" % (_hg_cn(n), i + 1),
                         "%s1080:%s:%s" % (EPISODE_PREFIX, v, c))
                        for i, v in enumerate(sv))
                if cur_no == 1 and vids:
                    line_defs.append(("全季连播", binge_eps))
                    line_defs.extend(season_lines)
                else:
                    # 从后面季进来当前季排第一作默认线路（短剧页签
                    # vod_flags 整体替换同理），其余季升序，连播集序不变。
                    line_defs.extend(sorted(
                        season_lines,
                        key=lambda t: _hg_season_no(t[0]) != cur_no))
                    line_defs.append(("全季连播", binge_eps))
                if vids:
                    line_defs.append(("流畅", [
                        ("第%d集" % (i + 1),
                         "%s480:%s:%s" % (EPISODE_PREFIX, v, sid))
                        for i, v in enumerate(vids)]))
                for line_name, eps in line_defs:
                    if line_name == "全季连播":
                        continue
                    play_sources.append({
                        "name": line_name, "flag": line_name,
                        "show": line_name,
                        "episodes": [{"name": en, "url": tok}
                                     for en, tok in eps],
                    })
                base_title = _hg_base_name(name)
                season_text = "系列《%s》共%d季 · 全%d集（%s；点各季线路直接换季，全季连播可跨季自动接播）" % (
                    base_title or name, len(kept), multi_total,
                    "、".join("第%s季%d集" % (_hg_cn(n), len(sv))
                              for n, _c, sv in kept))
                intro = (season_text + "\n" + intro) if intro else season_text
                remarks = season_text
        if not line_defs:
            # 单季（或兄弟季全取不到）：原五档画质线
            for q, line_name in _HG_QUALITY_LINES:
                line_defs.append((line_name, [
                    ("第%d集" % (i + 1),
                     "%s%s:%s:%s" % (EPISODE_PREFIX, q, v, sid))
                    for i, v in enumerate(vids)]))
            play_sources = []
            try:
                album = _candy_seasons(sid)
                if album:
                    season_text = "共%d季：" % len(album) + "；".join(
                        "第%d季《%s》" % (n, t) for n, t, _i in album)
                    intro = (season_text + "\n" + intro) if intro else season_text
            except Exception:
                pass
        play_from = [ln for ln, _eps in line_defs]
        play_url = ["#".join("%s$%s" % (en, tok) for en, tok in eps)
                    for _ln, eps in line_defs]
        vod = {
            "vod_id": sid, "vod_name": name, "vod_pic": pic,
            "vod_year": "", "vod_area": "", "vod_director": "",
            "vod_actor": ",".join(actors), "vod_content": intro,
            "vod_remarks": remarks, "type_name": vod_class,
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
        }
        if play_sources:
            vod["vod_flags"] = play_sources
        return {"list": [vod]}
    def playerContent(self, flag, id, vipFlags=None):
        if str(id or "").startswith("hjplay::"):
            try:
                return _zg_play(str(id)) or {"parse": 0, "url": ""}
            except Exception:
                return {"parse": 0, "url": ""}
        if str(id or "").startswith("http"):
            return {"parse": 0, "url": str(id), "header": {"Referer": "https://languo.ai/", "User-Agent": "Mozilla/5.0"}}
        # 从线路名（flag，如“红果超清/红果高清”）与集 token 双路解析清晰度。
        # token 已是 'hg-episode-v1:<q>:<vid>'，flag 用于旧壳只传线路名时兜底。
        token_q, vid, series_id = _split_episode_token(id)
        line_q = "1080"
        for name_key, candidate_q in _QUALITY_LINE_NAME_TO_Q.items():
            if name_key in str(flag or ""):
                line_q = candidate_q
                break
        q = line_q if token_q == "1080" and str(flag) else token_q
        q = q if q in _QUALITY_LINE_NAME_TO_Q else "1080"
        # vid 是站点真实分集 id（形如 v1_xxxxxxxx），不是纯数字；
        # 旧实现用 isdigit() 校验会把全部合法分集拒成 parse:1（表现为无法播放）。
        if not _valid_vid(vid):
            return {
                "parse": 1,
                "jx": 0,
                "playUrl": "",
                "url": SITE + "/",
                "header": {"User-Agent": UA},
            }
        # 取流优先级：本机 Range 流服务 > 壳代理。
        # 壳代理（fongmi / OK影视 的 /proxy?do=py）实测会忽略 Range：对 bytes=0-1023
        # 也回 200 + 整片 + chunked，既无 Content-Range 也无 Accept-Ranges，且必须
        # 等整片下载 + CENC 解密完成后才吐首字节（单集 12~17MB，实测 8.7s / 16.3s，
        # 超过播放器默认 8s 读超时）。首集常因缓存或重试侥幸起播，切到第二集时播放器
        # 按新 URL 重新请求即超时失败，表现为“第 1 集能放、第 2 集不能放”。
        # 本机流服务支持 206 / Content-Range / Accept-Ranges，首字节约 1s，切集稳定。
        # 会话构建（取 video_model + 拉 moov）在冷启动时约 3~18s，若等到播放器连上来
        # 才建会话，响应头会被拖延到读超时。这里先异步预热会话，让播放器连接时命中缓存。
        def _warm_session():
            try:
                _stream_session(vid, {
                    "device_id": self.device_id or "",
                    "install_id": self.install_id or "",
                }, q)
            except Exception:
                pass
        try:
            threading.Thread(target=_warm_session, daemon=True).start()
        except Exception:
            pass
        try:
            port = _start_stream_server()
        except Exception:
            port = 0
        if port:
            query = urlencode(
                {
                    "vid": vid,
                    "q": q,
                    "did": self.device_id or "",
                    "iid": self.install_id or "",
                }
            )
            result = {
                "parse": 0,
                "jx": 0,
                "playUrl": "",
                "url": "http://127.0.0.1:%d/hg.mp4?%s" % (port, query),
                "header": {"User-Agent": UA},
            }
            if series_id:
                # 短剧页签协议：play.danmaku 给 XML 地址，省一次请求
                dm_query = urlencode({
                    "sid": series_id, "vid": vid,
                    "dur": self._durations.get(vid) or 0,
                })
                result["danmaku"] = "http://127.0.0.1:%d/danmaku.xml?%s" % (port, dm_query)
            return result
        # 回退：壳代理（保留壳自带的 do=py，不要覆盖 do）
        proxy = ""
        try:
            if hasattr(self, "getProxyUrl"):
                proxy = (self.getProxyUrl() or "").strip()
        except Exception:
            proxy = ""
        if proxy:
            sep = "&" if "?" in proxy else "?"
            url = proxy + sep + urlencode(
                {
                    "vid": vid,
                    "q": q,
                    "hg": "cenc",
                    "did": self.device_id or "",
                    "iid": self.install_id or "",
                }
            )
            return {
                "parse": 0,
                "jx": 0,
                "playUrl": "",
                "url": url,
                "header": {
                    "User-Agent": MEDIA_UA,
                    "Referer": "https://novel.snssdk.com/",
                },
            }
        return {
            "parse": 1,
            "jx": 0,
            "playUrl": "",
            "url": SITE + "/",
            "header": {"User-Agent": UA},
        }


    def danmaku(self, ids=None, id=None, url=None, **kwargs):
        """短剧页签弹幕扩展：返回 B 站 XML 文本。"""
        sid = ""
        episode_url = url or ""
        if isinstance(ids, (list, tuple)) and ids:
            sid = str(ids[0] or "")
            if len(ids) > 1:
                episode_url = str(ids[1] or episode_url)
        if not sid and id:
            sid = str(id)
        _q, vid, token_sid = _split_episode_token(episode_url)
        sid = sid or token_sid
        if not sid or not _valid_vid(vid):
            return ""
        try:
            return _danmaku_xml(sid, vid, self._durations.get(vid) or 0)
        except Exception:
            return ""

    def dramaReview(self, args=None, **kwargs):
        """短剧页签剧评扩展（糖果 reviews）：游标分页。"""
        args = args if isinstance(args, dict) else {}
        ids = args.get("ids") or kwargs.get("ids") or []
        sid = str(ids[0] if isinstance(ids, (list, tuple)) and ids
                  else args.get("id") or kwargs.get("id") or "")
        cursor = str(args.get("cursor") or kwargs.get("cursor") or "")
        items, next_cursor, has_more = _candy_reviews(sid, cursor)
        return {"list": items, "hasMore": has_more, "cursor": next_cursor}

    def proxy(self, param):
        """部分壳调用 proxy 而不是 localProxy。"""
        return self.localProxy(param)

    def localProxy(self, param):
        """壳本地代理：默认最高清晰度优先，失败才逐档回落。"""
        import traceback
        param = param or {}
        vid = str(
            param.get("vid")
            or param.get("id")
            or param.get("mediaId")
            or ""
        ).strip()
        if not _valid_vid(vid):
            for _key, value in param.items():
                text = str(value or "").strip()
                if _valid_vid(text):
                    vid = text
                    break
        if not _valid_vid(vid):
            return [400, "text/plain; charset=utf-8", b"missing vid"]

        try:
            cfg = {
                "device_id": str(param.get("did") or self.device_id or ""),
                "install_id": str(param.get("iid") or self.install_id or ""),
            }
            user_q = str(param.get("q") or param.get("quality") or "").strip()
            # 默认最高清晰度：无指定档位时 1080 优先（纯 Python AES
            # 也不先降 720）；用户明确选了某条线路则先该档，失败再回落。
            if user_q:
                order = [user_q, "1080", "720", "480", "360"]
            else:
                order = ["1080", "720", "480", "360"]
            # dedupe
            seen_q = set()
            quals = []
            for q in order:
                if q and q not in seen_q:
                    seen_q.add(q)
                    quals.append(q)

            # 缓存命中直接返回。只认首选档位缓存：默认只认 1080，
            # 不能因低档有缓存就降档返回；首选档失败后循环里再查回落档。
            primary = quals[:1]
            for q in primary:
                cached = _hg_cache_get(vid, q)
                if cached:
                    return [200, "video/mp4", cached]

            model = _video_model(vid, cfg)
            rows = _video_list_from_model(model)
            if not rows:
                return [500, "text/plain; charset=utf-8", b"empty video list"]

            last_err = None
            for wanted in quals:
                try:
                    # 再查一次该清晰度缓存（model 解析后）
                    cached = _hg_cache_get(vid, wanted)
                    if cached:
                        return [200, "video/mp4", cached]

                    _, item = _select_quality(rows, wanted)
                    url = _media_url(item)
                    spade = _spade_value(item)
                    if not url or not spade:
                        last_err = "missing url/spade q=%s" % wanted
                        continue
                    try:
                        key_seed = _key_seed_from_model(model)
                        if key_seed:
                            url = _decrypt_spade_url(url, key_seed)
                    except Exception:
                        pass

                    # 下载超时：纯 AES 环境更短，避免壳端空等后失败
                    dl_timeout = 150 if _aes_is_fast() else 90
                    media_headers = {
                        "User-Agent": MEDIA_UA,
                        "Referer": "https://novel.snssdk.com/",
                    }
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

                    plain = decrypt_mp4_cenc(body, derive_content_key(spade))
                    if len(plain) < 64 or (b"ftyp" not in plain[:64] and b"moov" not in plain[:4096]):
                        last_err = "bad mp4 after decrypt q=%s" % wanted
                        continue
                    try:
                        _hg_cache_put(vid, wanted, plain)
                    except Exception:
                        pass
                    return [200, "video/mp4", plain]
                except Exception as one_err:
                    last_err = "%s q=%s" % (one_err, wanted)
                    continue

            msg = "hg localProxy failed: %s" % last_err
            return [500, "text/plain; charset=utf-8", msg.encode("utf-8")]
        except Exception as exc:
            msg = "hg localProxy failed: %s\n%s" % (exc, traceback.format_exc())
            return [500, "text/plain; charset=utf-8", msg.encode("utf-8")]

