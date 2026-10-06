# -*- coding: utf-8 -*-
"""按代码查询证券名称（供前端"添加标的"自动填充）。

用法：python lookup.py <code>
输出：stdout 一行 JSON：{"code","name","type"} 或 {"error"}。

数据源（按顺序回退，均带浏览器 UA，避免东财实时接口被拒）：
- 腾讯行情 qt.gtimg.cn（股票 / ETF 通用，轻量稳定）
- 新浪行情 hq.sinajs.cn
"""

import json
import sys

import requests

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)


def _market_prefix(code):
    """沪市 5/6 开头为 sh，其余为 sz。"""
    return "sh" if code[:1] in ("5", "6") else "sz"


def _guess_type(code):
    """按代码推断类型（前端可再手动调整）。"""
    if code[:1] in ("5", "1", "2"):
        return "etf"
    return "stock"


def _parse_quoted(text):
    """从 `xxx="value";` 形式中取出引号内内容。"""
    start = text.find('="')
    if start < 0:
        return None
    end = text.find('"', start + 2)
    if end < 0:
        return None
    return text[start + 2:end]


def _lookup_tencent(code):
    url = f"https://qt.gtimg.cn/q={_market_prefix(code)}{code}"
    r = requests.get(url, headers={"User-Agent": UA}, timeout=10)
    r.encoding = "gbk"
    content = _parse_quoted(r.text)
    if not content:
        return None
    # 形如 1~贵州茅台~600519~...
    parts = content.split("~")
    name = parts[1].strip() if len(parts) > 1 else ""
    return name if name and name.lower() != "nan" else None


def _lookup_sina(code):
    url = f"https://hq.sinajs.cn/list={_market_prefix(code)}{code}"
    r = requests.get(
        url,
        headers={"User-Agent": UA, "Referer": "https://finance.sina.com.cn/"},
        timeout=10,
    )
    r.encoding = "gbk"
    content = _parse_quoted(r.text)
    if not content:
        return None
    # 形如 贵州茅台,1239.53,...
    name = content.split(",", 1)[0].strip()
    return name if name and name.lower() != "nan" else None


def lookup(code):
    errors = []
    for label, fn in (("腾讯", _lookup_tencent), ("新浪", _lookup_sina)):
        try:
            name = fn(code)
            if name:
                return name, _guess_type(code)
        except Exception as exc:  # noqa: BLE001 - 单个源失败继续尝试下一源
            errors.append(f"{label}: {exc}")
    if errors:
        raise RuntimeError("；".join(errors))
    return None


def main():
    if len(sys.argv) < 2:
        print(json.dumps({"error": "缺少代码参数"}, ensure_ascii=False))
        return 1
    code = sys.argv[1].strip()
    if not code.isdigit() or len(code) != 6:
        print(json.dumps({"error": "代码应为 6 位数字"}, ensure_ascii=False))
        return 1
    try:
        found = lookup(code)
    except Exception as exc:  # noqa: BLE001 - 网络/依赖异常统一报错
        print(json.dumps({"error": f"查询失败：{exc}"}, ensure_ascii=False))
        return 1
    if found:
        name, ttype = found
        print(json.dumps({"code": code, "name": name, "type": ttype}, ensure_ascii=False))
        return 0
    print(json.dumps({"error": f"未找到代码 {code} 对应的证券"}, ensure_ascii=False))
    return 1


if __name__ == "__main__":
    sys.exit(main())
