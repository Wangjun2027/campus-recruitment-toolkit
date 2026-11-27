# -*- coding: utf-8 -*-
"""docread 回归测试：附件收集、表格映射、登录墙识别、PDF 文本抽取。

运行：python -m unittest jobkit.tests.test_docread -v
"""
from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from jobkit import docread  # noqa: E402


class TestCollectMedia(unittest.TestCase):
    def test_pdf_and_image(self):
        html = """
        <html><body>
          <a href="/nav/校历.pdf">校历</a>
          <a href="/files/2027招聘简章.pdf">2027届校园招聘简章.pdf</a>
          <a href="/files/报名表.pdf">应聘报名表.pdf</a>
          <a href="/files/岗位表.xlsx">岗位表.xlsx</a>
          <div id="content1"><p>正文</p>
            <img src="/ueditor/poster.jpg">
            <img src="/static/logo.png">
          </div>
        </body></html>
        """
        media = docread.collect_media(html, "https://example.com/campus/view/id/1",
                                      content_html='<div id="content1"><img src="/ueditor/poster.jpg"></div>')
        self.assertEqual(media["pdf"], ["https://example.com/files/2027招聘简章.pdf"])
        self.assertEqual(media["images"], ["https://example.com/ueditor/poster.jpg"])

    def test_no_extension_attachment(self):
        html = '<a href="/attachment/download?id=9">附件：招聘岗位表</a>'
        media = docread.collect_media(html, "https://example.com/a")
        self.assertEqual(media["pdf"], ["https://example.com/attachment/download?id=9"])

    def test_skips_local_word_images(self):
        html = ('<p>正文<img src="file:///C:/Users/派派/AppData/Local/Temp/wps25.jpg"></p>'
                '<a href="file:///C:/Users/派派/Desktop/简章.pdf">招聘简章</a>')
        media = docread.collect_media(html, "https://example.com/a")
        self.assertEqual(media["pdf"], [])
        self.assertEqual(media["images"], [])


class TestTableJobs(unittest.TestCase):
    def test_basic_header(self):
        tables = [[
            ["招聘岗位名称", "招聘要求", "招聘数量"],
            ["管培生（研发）", "专业要求：生物医学、材料、机械电子；本科及以上", "8"],
            ["助理软件工程师", "专业要求：计算机、软件工程；本科及以上", "2"],
        ]]
        jobs = docread.jobs_from_tables(tables, "https://example.com/a.pdf")
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0]["title"], "管培生（研发）")
        self.assertEqual(jobs[0]["degree"], "本科")
        self.assertEqual(jobs[0]["headcount"], "8")
        self.assertIn("生物医学", jobs[0]["majors"])
        self.assertEqual(jobs[1]["majors"], ["计算机", "软件工程"])

    def test_cross_page_header(self):
        tables = [
            [["招聘岗位", "学历要求", "人数"],
             ["岗位A", "本科", "3"]],
            [["岗位B", "硕士", "1"],
             ["岗位C", "博士", "2"]],
        ]
        jobs = docread.jobs_from_tables(tables, "https://example.com/a.pdf")
        self.assertEqual([j["title"] for j in jobs], ["岗位A", "岗位B", "岗位C"])
        self.assertEqual(jobs[1]["degree"], "硕士")

    def test_pdf_cell_spacing(self):
        jobs = docread.jobs_from_tables(
            [[["招聘岗位", "专业要求", "学历要求"],
              ["地质勘查技术岗", "资源勘查工程 地质学 等相关专业 本科及以上", "本科及以上"]]],
            "https://example.com/a.pdf")
        self.assertEqual(jobs[0]["majors"], ["资源勘查工程", "地质学"])
        self.assertEqual(jobs[0]["degree"], "本科")


class TestPdfJobDescript(unittest.TestCase):
    def test_pdf_jobs_get_body_as_descript(self):
        detail = {"title": "某公司2027届校招", "body": "公告正文", "jobs": []}
        html = "<html><head><title>某公司2027届校招</title></head><body></body></html>"
        pdf_data = {"text": "简章正文", "jobs": [{"title": "岗位A", "descript": ""}]}
        with patch.object(docread, "collect_media",
                          return_value={"pdf": ["https://example.com/a.pdf"], "images": []}), \
                patch.object(docread, "_cache_get", return_value=None), \
                patch.object(docread, "read_pdf", return_value=pdf_data), \
                patch.object(docread, "_cache_put"):
            out, _, _ = docread.enrich_detail(
                detail, html, "https://example.com/a",
                fetch_bytes=lambda url, cap: b"%PDF-1.4",
            )
        self.assertEqual(len(out["jobs"]), 1)
        self.assertIn("公告正文", out["jobs"][0]["descript"])
        self.assertIn("简章正文", out["jobs"][0]["descript"])


class TestLoginWall(unittest.TestCase):
    def test_login_title(self):
        html = "<html><head><title>学生登录 - 湖北高校就业网络联盟</title></head><body></body></html>"
        self.assertTrue(docread.is_login_wall(html))

    def test_sso_title(self):
        html = "<html><head><title>统一身份认证平台</title></head><body></body></html>"
        self.assertTrue(docread.is_login_wall(html))

    def test_normal_page(self):
        html = ("<html><head><title>某某公司2027届校园招聘</title></head><body>"
                "<h5>职位列表</h5><p>招聘岗位：研发工程师</p></body></html>")
        self.assertFalse(docread.is_login_wall(html))

    def test_placeholder(self):
        html = "<html><head><title>才立方就业服务平台</title></head><body>版块升级中，请稍后</body></html>"
        self.assertTrue(docread.is_placeholder(html))


class TestPdfRoundtrip(unittest.TestCase):
    def test_text_pdf(self):
        try:
            import pymupdf
        except ImportError:
            self.skipTest("pymupdf 未安装")
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((72, 72), "2027 campus recruitment", fontsize=14)
        page.insert_text((72, 100), "Software Engineer", fontsize=12)
        raw = doc.tobytes()
        data = docread.read_pdf(raw)
        self.assertIn("Software Engineer", data["text"])
        self.assertFalse(data["ocr"])


if __name__ == "__main__":
    unittest.main()
