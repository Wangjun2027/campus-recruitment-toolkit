# -*- coding: utf-8 -*-
"""页面注入与静态部署目录生成。

只处理字符串/文件，不启动浏览器，也不读取 province config；参数由 crawler 传入，
这样同一套逻辑可以复制到其它省份或抽出公共包。
"""

import json
import logging
import os
import re
import shutil
from datetime import datetime

from .storage import _write_text

log = logging.getLogger("crawler")


def gen_html(rows, updated_at, template, per_page, coverage=None):
    data_js = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
    # 企业名里若出现 </script>（大小写都算）会提前闭合脚本块，把后面的 JSON 当 HTML 解析。
    # JSON 允许 \/ 转义，替换成 <\/script 既能保留原字符又不会终止 <script>。
    data_js = re.sub(r"</(script)", r"<\\/\1", data_js, flags=re.I)
    # U+2028 / U+2029 在旧浏览器里是字符串字面量的换行，转义后才安全
    data_js = data_js.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")

    coverage_js = json.dumps(coverage or [], ensure_ascii=False, separators=(",", ":"))
    coverage_js = re.sub(r"</(script)", r"<\\/\1", coverage_js, flags=re.I)
    coverage_js = coverage_js.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    # 先替换其它占位符、最后注入数据：否则抓来的标题里若恰好含 "__TODAY__"
    # 之类的字样，会被后续 replace 二次替换成日期。
    return (template
            .replace("__UPDATED_AT__", updated_at)
            .replace("__PER_PAGE__", str(per_page))
            .replace("__COVERAGE__", coverage_js)
            .replace("__DATA__", data_js))


def _ensure_dir(path):
    """创建目录；被同名文件占用时只告警，不让整个发布流程崩掉。"""
    try:
        os.makedirs(path, exist_ok=True)
        return True
    except OSError as e:
        log.warning(f"无法创建目录 {path}: {e}")
        return False


def build_dist(html, rows, updated_iso, dist_dir, site_url, base_dir):
    """把页面、外置 data.json、素材和 SEO 文件打包到 dist/，整个目录上传静态托管即可。

    这里不再 shutil.rmtree(dist)：Windows 上只要有一个文件被资源管理器预览 / 静态服务器
    占用，rmtree 就会抛异常，导致已经爬完的数据在最后一步报错；而且整目录删除会带走
    用户在 dist 里放的其它文件（CNAME、验证文件等）。改为按文件覆盖，多余旧文件保留。
    """
    if not _ensure_dir(dist_dir) or not _ensure_dir(os.path.join(dist_dir, "assets")):
        return

    _write_text(os.path.join(dist_dir, "index.html"), html)
    _write_text(os.path.join(dist_dir, "data.json"),
                json.dumps({"updated_at": updated_iso, "count": len(rows), "data": rows},
                           ensure_ascii=False, indent=2))

    src_img = os.path.join(base_dir, "assets", "xianyu.jpg")
    if os.path.exists(src_img):
        try:
            shutil.copy2(src_img, os.path.join(dist_dir, "assets", "xianyu.jpg"))
        except OSError as e:
            log.warning(f"复制页面素材失败（不影响数据）: {e}")

    site = (site_url or "").strip().rstrip("/")
    if site:
        _write_text(os.path.join(dist_dir, "robots.txt"),
                    f"User-agent: *\nAllow: /\nSitemap: {site}/sitemap.xml\n")
        _write_text(os.path.join(dist_dir, "sitemap.xml"),
                    '<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                    '  <url>\n'
                    f'    <loc>{site}/</loc>\n'
                    f'    <lastmod>{datetime.now().strftime("%Y-%m-%d")}</lastmod>\n'
                    '    <changefreq>daily</changefreq>\n'
                    '    <priority>1.0</priority>\n'
                    '  </url>\n'
                    '</urlset>\n')
    else:
        # 没填域名时不写 example.com 占位，也不留下过期的 sitemap
        _write_text(os.path.join(dist_dir, "robots.txt"),
                    "User-agent: *\nAllow: /\n")
        stale_sitemap = os.path.join(dist_dir, "sitemap.xml")
        if os.path.exists(stale_sitemap):
            try:
                os.remove(stale_sitemap)
            except OSError as e:
                log.warning(f"删除过期 sitemap.xml 失败: {e}")
    log.info(f"静态部署目录: {dist_dir}")
