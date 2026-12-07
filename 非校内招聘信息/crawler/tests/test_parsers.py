"""真实页面快照回归：锁住 5 个站点解析器里仍可访问的 4 条主路径。

fixtures 来源（2026-11-22 抓取，均为公开页面）：
- csu-campus.html：https://career.csu.edu.cn/campus
- csu-detail.html：https://career.csu.edu.cn/campus/view/id/573694（只有正文、无职位表）
- hust-list.html：https://job.hust.edu.cn/zpxx123123/index.htm
- hust-detail.html：https://job.hust.edu.cn/zpinfo1/2470000.htm（正文 + 职位表）

未覆盖：`parse_whu_detail`（xsjy.whu.edu.cn 对非浏览器请求 403）、`parse_csu_jobs`
（旧域名 job.csu.edu.cn 已下线，另用结构片段锁解析规则，见末尾用例）。
"""

from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

import crawl
from crawl import (
    SOURCES,
    cailifang_content,
    parse_campus_list,
    parse_cailifang_detail,
    parse_csu_jobs,
    parse_hust_detail,
    parse_hust_list,
    parse_whu_detail,
    bysjy_record,
    refine_jobs,
)


FIXTURES = Path(__file__).with_name("fixtures")


def fixture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


class TestCailifangParsers(unittest.TestCase):
    def test_campus_list(self):
        items = parse_campus_list(
            cailifang_content(fixture("csu-campus.html")),
            "https://career.csu.edu.cn",
        )
        self.assertEqual(len(items), 20)
        self.assertEqual(items[0]["id"], "573694")
        self.assertEqual(items[0]["title"], "有色金属类招聘信息汇总")
        self.assertEqual(items[0]["date"], "2026-11-22")
        self.assertEqual(items[0]["city"], "其他")
        self.assertEqual(items[-1]["id"], "591497")

    def test_detail_without_job_table_falls_back_to_body(self):
        detail = parse_cailifang_detail(
            fixture("csu-detail.html"),
            "https://career.csu.edu.cn/campus/view/id/573694",
        )
        self.assertEqual(detail["title"], "有色金属类招聘信息汇总")
        self.assertEqual(detail["date"], "2026-11-22")
        self.assertIn("广铝集团有限公司", detail["body"])
        self.assertEqual(len(detail["jobs"]), 1)
        self.assertEqual(detail["jobs"][0]["keywords"], "公告")

    def test_sources_use_live_csu_domain(self):
        # 旧域名 job.csu.edu.cn 已不可解析；代码里不能再写回去。
        for entries in SOURCES.values():
            for src in entries:
                self.assertNotIn("job.csu.edu.cn", src.get("base", ""))


class TestHustParsers(unittest.TestCase):
    def test_list(self):
        items = parse_hust_list(fixture("hust-list.html"), "https://job.hust.edu.cn")
        self.assertEqual(len(items), 19)
        self.assertEqual(items[0]["url"], "https://job.hust.edu.cn/zpinfo1/2470000.htm")
        self.assertEqual(items[0]["title"], "长江证券2027届校园招聘")
        self.assertEqual(items[0]["date"], "2026-11-20")
        self.assertEqual(items[-1]["date"], "2026-11-18")

    def test_detail_with_job_table(self):
        detail = parse_hust_detail(
            fixture("hust-detail.html"),
            "https://job.hust.edu.cn/zpinfo1/2470000.htm",
        )
        self.assertEqual(detail["title"], "长江证券2027届校园招聘")
        self.assertIn("长江证券2027届校园招聘简章", detail["body"])
        self.assertEqual(len(detail["jobs"]), 1)
        job = detail["jobs"][0]
        self.assertEqual(job["title"], "管理培训生")
        self.assertEqual(job["degree"], "硕士")
        self.assertEqual(job["headcount"], "50")
        self.assertIn("金融学", job["majors"])


class TestWhuParser(unittest.TestCase):
    def test_detail_uses_position_list(self):
        item = {
            "id": "9001", "title": "武汉大学测试招聘", "date": "2026-11-21",
            "company": "测试单位", "url": "https://xsjy.whu.edu.cn/job/9001", "type": 1,
        }
        api_payload = {"object": {"recruitmentinfo": {
            "content": "<p>招聘简章正文</p>",
            "recruitmentPositionList": [{
                "id": "p1", "positionName": "数据分析师", "salaryMonth": "15-25K",
                "cityName": "武汉", "studentType": "本科", "majorName": "统计学、计算机科学与技术",
                "demandNumber": "3", "positionDescription": "<p>负责数据清洗</p>",
            }],
        }}}
        with patch.object(crawl, "whu_api", return_value=api_payload):
            detail = parse_whu_detail({"base": "https://xsjy.whu.edu.cn"}, item)
        self.assertEqual(detail["title"], "武汉大学测试招聘")
        self.assertEqual(detail["body"], "招聘简章正文")
        self.assertEqual(len(detail["jobs"]), 1)
        job = detail["jobs"][0]
        self.assertEqual(job["title"], "数据分析师")
        self.assertEqual(job["degree"], "本科")
        self.assertEqual(job["majors"], ["统计学", "计算机科学与技术"])

    def test_detail_without_positions_falls_back_to_announcement(self):
        item = {
            "id": "9002", "title": "武汉大学公告", "date": "2026-11-21",
            "company": "测试单位", "url": "https://xsjy.whu.edu.cn/job/9002", "type": 1,
        }
        api_payload = {"object": {"recruitmentinfo": {"content": "公告正文", "recruitmentPositionList": []}}}
        with patch.object(crawl, "whu_api", return_value=api_payload):
            detail = parse_whu_detail({"base": "https://xsjy.whu.edu.cn"}, item)
        self.assertEqual(len(detail["jobs"]), 1)
        self.assertEqual(detail["jobs"][0]["keywords"], "公告")
        self.assertEqual(detail["jobs"][0]["title"], "武汉大学公告")


class TestRefineJobs(unittest.TestCase):
    def test_pdf_table_jobs_are_not_replaced_by_body_regex(self):
        jobs = [
            {"title": "岗位A", "degree": "本科", "majors": ["计算机"], "headcount": "2"},
            {"title": "岗位B", "degree": "硕士", "majors": ["数学"], "headcount": "1"},
        ]
        body = (
            "职位名称：岗位A\n学历：本科\n专业：计算机\n人数：2\n"
            "职位名称：岗位B\n学历：硕士\n专业：数学\n人数：1\n"
            "职位名称：表头行\n学历：本科\n"
        )
        out = refine_jobs(jobs, body)
        self.assertEqual([j["title"] for j in out], ["岗位A", "岗位B"])
        self.assertEqual([j["headcount"] for j in out], ["2", "1"])


class TestDedupeRows(unittest.TestCase):
    def _row(self, jobs, body):
        return {
            "title": "同一公告", "date": "2026-11-20", "school": "武汉大学",
            "url": "https://xsjy.whu.edu.cn/show?recruitmentId=x",
            "body": body, "jobs": jobs,
        }

    def test_same_url_new_parse_wins_even_with_fewer_jobs(self):
        old = self._row([{"title": "岗位A"}, {"title": "公告占位"}], "旧正文")
        new = self._row([{"title": "岗位A", "degree": "本科"}], "旧正文\n【附件 PDF：简章】\n更完整的正文")
        out = crawl.dedupe_rows([old, new])
        self.assertEqual(len(out), 1)
        self.assertEqual([j["title"] for j in out[0]["jobs"]], ["岗位A"])
        self.assertIn("更完整的正文", out[0]["body"])

    def test_same_url_empty_new_detail_keeps_old(self):
        old = self._row([{"title": "岗位A"}], "旧正文")
        new = self._row([], "")
        out = crawl.dedupe_rows([old, new])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["jobs"], [{"title": "岗位A"}])
        self.assertEqual(out[0]["body"], "旧正文")


class TestBysjyRecord(unittest.TestCase):
    def test_one_job_payload(self):
        row = {
            "company_name": "测试科技有限公司",
            "job_name": "前端开发工程师",
            "publish_time": "2026-11-20 09:00:00",
            "end_time": "2026-12-31",
            "salary": "10-15K",
            "city_name": "长沙",
            "degree_require": "本科",
            "about_major": "计算机科学与技术、软件工程",
            "job_number": 4,
            "is_practice": 0,
            "welfare": "五险一金",
            "keywords": "双休",
            "publish_id": 12345,
        }
        record = bysjy_record("https://ncdx.bysjy.com.cn", row)
        self.assertEqual(record["company"], "测试科技有限公司")
        self.assertEqual(record["title"], "测试科技有限公司｜前端开发工程师")
        self.assertEqual(record["date"], "2026-11-20")
        self.assertEqual(record["expired"], "2026-12-31")
        self.assertEqual(record["url"], "https://ncdx.bysjy.com.cn/detail/job?id=12345")
        job = record["jobs"][0]
        self.assertEqual(job["title"], "前端开发工程师")
        self.assertEqual(job["headcount"], "4")
        self.assertEqual(job["majors"], ["计算机科学与技术", "软件工程"])
        self.assertEqual(job["welfare"], "五险一金 双休")


class TestBuildIndex(unittest.TestCase):
    def test_smoke_with_minimal_province_data(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "湖南").mkdir()
            payload = {
                "updated_at": "2026-11-22T21:00:00",
                "data": [{
                    "title": "测试大学宣讲会",
                    "company": "测试公司",
                    "date": "2026-11-23",
                    "city": "长沙",
                    "body": "测试正文" * 10,
                    "jobs": [],
                    "url": "https://example.com/a",
                }],
            }
            (root / "湖南" / "jobs.json").write_text(
                json.dumps(payload, ensure_ascii=False), encoding="utf-8"
            )
            template = root / "template.html"
            template.write_text("<html><!--__DATA__--></html>", encoding="utf-8")
            with patch.object(crawl, "ROOT", str(root)), \
                 patch.object(crawl, "TEMPLATE_PATH", str(template)), \
                 patch.object(crawl, "PLACEHOLDER", "<!--__DATA__-->"):
                out = crawl.build_index({"cohort": "2027届", "cutoff": "2026-11-01"})
            self.assertTrue(Path(out).exists())
            html = Path(out).read_text(encoding="utf-8")
            self.assertIn("测试大学宣讲会", html)
            self.assertIn('"cohort":"2027届"', html)


class TestLegacyCsuJobs(unittest.TestCase):
    """旧域名已下线，用最小结构片段锁住 7 列解析规则，防止误删/改坏。"""

    HTML = """
    <html><body><table id="vTab1">
      <tr><td>职位编号</td><td>职位名称</td><td>需求专业</td><td>人数</td>
          <td>性质</td><td>薪资</td><td>操作</td></tr>
      <tr><td>J001</td>
          <td><a href="/job/view/id/123456" title="工艺工程师">工艺工程师</a></td>
          <td>材料科学与工程、机械设计制造及其自动化</td>
          <td>8</td><td>全职</td><td>12-18万/年</td><td>投递</td></tr>
    </table></body></html>
    """

    def test_seven_column_table(self):
        jobs = parse_csu_jobs(self.HTML, "https://job.csu.edu.cn/campus/view/id/1")
        self.assertEqual(len(jobs), 1)
        job = jobs[0]
        self.assertEqual(job["title"], "工艺工程师")
        self.assertEqual(job["headcount"], "8")
        self.assertEqual(job["keywords"], "全职")
        self.assertEqual(job["salary"], "12-18万/年")
        self.assertEqual(job["majors"], ["材料科学与工程", "机械设计制造及其自动化"])
        self.assertEqual(job["job_url"], "https://job.csu.edu.cn/job/view/id/123456")


if __name__ == "__main__":
    unittest.main()
