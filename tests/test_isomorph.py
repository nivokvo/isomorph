"""Тесты isomorph на фейковых decide/claude/websearch (tests/fakes). Запуск: python3 -m unittest discover -s tests"""
import json, os, shutil, subprocess, sys, tempfile, time, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CLI = ROOT / "src" / "isomorph"
FAKES = HERE / "fakes"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.log = self.tmp / "calls.jsonl"
        self.env = dict(os.environ, ISOMORPH_DECIDE=str(FAKES / "decide"), ISOMORPH_CLAUDE=str(FAKES / "claude"),
                        ISOMORPH_WEBSEARCH=str(FAKES / "websearch"), ISOMORPH_CACHE=str(self.tmp / "cache"),
                        ISOMORPH_CATALOG=str(self.tmp / "catalog.jsonl"), FAKE_LOG=str(self.log),
                        ISOMORPH_CURL=str(FAKES / "curl"), FAKE_PDF=str(self.make_pdf()))

    def make_pdf(self):
        """Минимальный PDF: 30 строк, строки 7 и 21 с GOOD."""
        lines = [("GOOD mechanism: ack only after the receiver commits." if i in (7, 21) else f"filler line {i} about unrelated history.") for i in range(30)]
        lines = [l + " " + l + " " + l for l in lines]
        ops = "BT /F1 8 Tf 20 800 Td 10 TL " + " ".join(f"({l}) Tj T*" for l in lines) + " ET"
        objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 2000 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
                f"<< /Length {len(ops)} >>\nstream\n{ops}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
        out, offs = "%PDF-1.4\n", []
        for i, o in enumerate(objs):
            offs.append(len(out)); out += f"{i+1} 0 obj\n{o}\nendobj\n"
        x = len(out)
        out += f"xref\n0 {len(objs)+1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offs)
        out += f"trailer\n<< /Size {len(objs)+1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n"
        p = self.tmp / "fixture.pdf"; p.write_bytes(out.encode("latin-1")); return p

    def run_cli(self, *args, ok=True):
        if args and args[0] == "run":  # окно токенов в тестах снято; тест окна задаёт его своим --set (последний выигрывает)
            args = (*args, "--set", "decide_tpm=100000000") if "decide_tpm=10" not in args else args
        r = subprocess.run([sys.executable, str(CLI), *args], env=self.env, capture_output=True, text=True, timeout=120)
        if ok:
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def calls(self, tool=None):
        if not self.log.exists():
            return []
        rows = [json.loads(l) for l in self.log.read_text().splitlines()]
        return [r for r in rows if tool is None or r["tool"] == tool]

    def out(self, name="t"):
        return self.tmp / "out" / name


class TestFrame(Base):
    def test_frame_from_description_then_cached(self):
        self.run_cli("run", "почта подчатов", "--out", str(self.out()), "--until", "frame")
        fr = json.loads((self.out() / "frame.json").read_text())
        self.assertEqual([f["id"] for f in fr["functions"]], ["f1", "f2"])
        self.assertTrue(fr["brief"])
        self.assertEqual(len(self.calls("claude")), 1)
        self.run_cli("run", "почта подчатов", "--out", str(self.out("t2")), "--until", "frame")
        self.assertEqual(len(self.calls("claude")), 1, "повтор должен идти из кэша")

    def test_frame_limit_n(self):
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "frame", "-n", "1")
        fr = json.loads((self.out() / "frame.json").read_text())
        self.assertEqual(len(fr["functions"]), 1)

    def test_functions_file_skips_claude(self):
        ff = self.tmp / "fn.txt"
        ff.write_text("доставить письмо один раз\nузнать о прочтении\n")
        self.run_cli("run", "почта", "--functions", str(ff), "--out", str(self.out()), "--until", "frame")
        fr = json.loads((self.out() / "frame.json").read_text())
        self.assertEqual([f["function"] for f in fr["functions"]], ["доставить письмо один раз", "узнать о прочтении"])
        self.assertEqual(self.calls("claude"), [])

    def test_frame_reads_file_target_with_line_numbers(self):
        tgt = self.tmp / "sys.py"
        tgt.write_text("def mail_take():\n    os.remove(box)\n")
        self.run_cli("run", str(tgt), "--focus", "почта", "--out", str(self.out()), "--until", "frame")
        prompt_chars = self.calls("claude")[0]["chars"]
        self.assertGreater(prompt_chars, 0)
        self.assertTrue(json.loads((self.out() / "config.json").read_text())["thresholds"])


class TestTriage(Base):
    def test_triage_batches_and_filters(self):
        (self.tmp / "catalog.jsonl").write_text(json.dumps({"title": "GOOD Catalog TCP", "kind": "book", "mechanism": "retransmit until ack"}) + "\n"
                                                + json.dumps({"title": "GOOD Book of delivery (2nd ed.)", "author": "X. Writer", "kind": "book"}) + "\n"
                                                + json.dumps({"title": "Catalog noise", "kind": "paper", "mechanisms": ["журнал с повтором", "перепроверка условия"],
                                                              "open_url": "https://ex.com/ostep", "chapters": [{"n": "42", "name": "Crash"}]}) + "\n")
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "triage")
        tri = json.loads((self.out() / "triage.json").read_text())
        kept = {(c["fid"], c["title"]) for c in tri if c["keep"]}
        self.assertIn(("f1", "GOOD Book of delivery"), kept)
        passed = {(c["fid"], c["title"]) for c in tri if c["pass"]}
        self.assertIn(("f1", "GOOD Catalog TCP"), passed, "каталог тоже идёт в карточки")
        self.assertNotIn(("f1", "Bad source"), kept)
        self.assertNotIn(("f1", "GOOD ALREADY Mailbox"), kept, "уже есть в системе -> отсев")
        dec = self.calls("decide")
        self.assertEqual(len(dec), 2, "одна пачка decide на функцию")
        self.assertEqual(dec[0]["nq"], 4 * 16, "4 вопроса на источник: 6 сгенерированных + 2 из каталога + 8 контрольных")
        self.assertEqual(sum(c["title"].startswith("GOOD Book of delivery") for c in tri if c["fid"] == "f1"), 1, "дубль из каталога склеен")
        noise = [c for c in tri if c["title"] == "Catalog noise"][0]
        self.assertIn("журнал с повтором", noise["mechanism"])
        self.assertEqual(noise["url"], "https://ex.com/ostep")
        self.assertIn("42", noise["chapter"])
        ctrl = [c for c in tri if c.get("control")]
        self.assertEqual(len(ctrl), 16, "8 контрольных на пачку")
        self.assertFalse(any(c["keep"] for c in ctrl))

    def test_controls_invalidate_run(self):
        self.env["FAKE_ALL_YES"] = "1"
        r = self.run_cli("run", "почта", "--out", str(self.out()), "--until", "locate", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("контрол", r.stderr)
        self.assertFalse((self.out() / "locate.json").exists(), "на негодном фильтре дальше не идём")

    def test_one_near_control_does_not_stop_run(self):
        """20.12: «борщ» оказался почти аналогией ТЗ (0,28). Одна близкая контрольная не рвёт прогон, решает медиана пула."""
        self.env["FAKE_NEAR"] = "борщ"
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "locate")
        self.assertTrue((self.out() / "locate.json").exists())

    def test_transfer_question_names_function(self):
        self.env["FAKE_DUMP_Q"] = str(self.tmp / "q.txt")
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "triage")
        self.assertIn("доставить письмо адресату ровно один раз", (self.tmp / "q.txt").read_text())

    def test_far_slots_keep_far_analogy(self):
        for far, expect in ((0, False), (1, True)):
            out = self.out(f"far{far}")
            self.run_cli("run", "почта", "--out", str(out), "--until", "triage", "--set", "top_per_function=3", "--set", f"far_slots={far}")
            kept = {c["title"] for c in json.loads((out / "triage.json").read_text()) if c["keep"] and c["fid"] == "f1"}
            self.assertEqual("GOOD Nature ants" in kept, expect, (far, kept))
            self.assertEqual(len(kept), 3)

    def test_top_k_per_function(self):
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "triage", "--set", "top_per_function=1",
                     "--set", "thresholds.already_max=1")
        tri = json.loads((self.out() / "triage.json").read_text())
        self.assertEqual(sum(1 for c in tri if c["keep"] and c["fid"] == "f1"), 1)

    def test_decide_backoff_on_429(self):
        fail = self.tmp / "fail"
        fail.write_text("2")
        self.env["FAKE_DECIDE_FAIL"] = str(fail)
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "triage", "--set", "backoff_s=0.05")
        cost = json.loads((self.out() / "cost.json").read_text())
        self.assertEqual(cost["decide_retries"], 2)
        self.assertEqual(cost["decide_calls"], 2)

    def test_token_rate_limit_waits(self):
        t = time.time()
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "triage",
                     "--set", "decide_tpm=10", "--set", "rate_window_s=1.5")
        self.assertGreater(time.time() - t, 1.4, "второй вызов должен ждать окна")


    def test_no_gemini_falls_back_to_claude(self):
        del self.env["ISOMORPH_DECIDE"]
        self.env.pop("GEMINI_API_KEY", None)
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "triage")
        tri = json.loads((self.out() / "triage.json").read_text())
        kept = {c["title"] for c in tri if c["keep"]}
        self.assertEqual(kept, {"GOOD Book of delivery", "GOOD Paper A", "GOOD Paper B", "GOOD Nature ants", "GOOD Read receipts"})
        self.assertEqual(self.calls("decide"), [])
        models = [c["args"][c["args"].index("--model") + 1] for c in self.calls("claude")]
        self.assertEqual(models.count("haiku"), 2, "пачка на функцию через haiku")
        cost = json.loads((self.out() / "cost.json").read_text())
        self.assertEqual(cost["decide_backend"], "claude:haiku")

    def test_no_user_paths_in_src(self):
        self.assertNotIn("/Users/", (ROOT / "src" / "isomorph").read_text())


class TestLocate(Base):
    def test_locate_keeps_only_relevant_sections(self):
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "locate", "--set", "thresholds.already_max=1")
        loc = json.loads((self.out() / "locate.json").read_text())
        self.assertTrue(loc)
        for c in loc:
            self.assertTrue(c["excerpts"], c["title"])
            for e in c["excerpts"]:
                self.assertIn("GOOD", e["text"])
            self.assertLess(c["kept_chars"] * 3, c["fetched_chars"], "чтение сокращено хотя бы втрое")
        cost = json.loads((self.out() / "cost.json").read_text())
        self.assertGreater(cost["read_reduction_x"], 3)

    def test_pdf_is_downloaded_and_read(self):
        if not shutil.which("pdftotext"):
            self.skipTest("нет pdftotext")
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "locate")
        loc = {c["title"]: c for c in json.loads((self.out() / "locate.json").read_text())}
        pdf = [e for e in loc["GOOD Paper A"]["excerpts"] if e["url"].endswith(".pdf")]
        self.assertTrue(pdf, "текст PDF должен дойти до отбора разделов")
        self.assertIn("GOOD", pdf[0]["text"])

    def test_full_run_and_free_repeat(self):
        self.run_cli("run", "почта", "--out", str(self.out()))
        md = (self.out() / "findings.md").read_text()
        self.assertIn("Находка", md)
        self.assertIn("Отбор", md)
        n = len(self.calls())
        self.run_cli("run", "почта", "--out", str(self.out("t2")))
        self.assertEqual(len(self.calls()), n, "повтор: ни одного нового вызова")
        cost2 = json.loads((self.out("t2") / "cost.json").read_text())
        self.assertEqual(cost2["claude_calls"], 0)
        self.assertGreater(cost2["cache_hits"], 0)


if __name__ == "__main__":
    unittest.main()
