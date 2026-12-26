"""Тесты isomorph на фейковых decide/claude/websearch (tests/fakes). Запуск: python3 -m unittest discover -s tests"""
import urllib.parse, json, os, shutil, subprocess, sys, tempfile, time, unittest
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
                        ISOMORPH_CURL=str(FAKES / "curl"), FAKE_PDF=str(self.make_pdf()),
                        ISOMORPH_HTTP=str(FAKES / "http"))
        self.env.pop("ISOMORPH_EMAIL", None)

    def make_pdf(self):
        """Минимальный PDF: 30 строк, строки 7 и 21 с GOOD."""
        lines = [("GOOD mechanism: ack only after the receiver commits." if i in (7, 21) else f"filler line {i} about unrelated history.") for i in range(30)]
        lines[0] = "S2 paper title. " + lines[0]  # название в начале: unpaywall/title-pdf засчитываются только с ним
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
            args = (*args, "--set", "api_pause_x=0")
            args = (*args, "--frames", "1") if "--frames" not in args and "test_default" not in self.id() else args  # прежние тесты: одна постановка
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

    def test_bad_control_drops_only_its_function(self):
        """22.12: одна функция с негодным контролем обрывала прогон из четырёх. Теперь исключается она одна, без чтения и Claude."""
        self.env["FAKE_YES_FN"] = "узнать, что письмо прочитано"  # f2
        r = self.run_cli("run", "почта", "--out", str(self.out()))
        self.assertIn("функция f2 исключена", r.stderr)
        self.assertEqual({c["fid"] for c in json.loads((self.out() / "locate.json").read_text())}, {"f1"})
        md = (self.out() / "findings.md").read_text().split("## Отбор")[0]
        f1, f2 = md.split("## f2.")
        self.assertIn("### Находка", f1)
        self.assertIn("Функция исключена", f2)
        self.assertNotIn("### Находка", f2)
        fr = json.loads((self.out() / "frame.json").read_text())
        self.assertTrue(fr["functions"][0].get("queries_chain"))
        self.assertFalse(fr["functions"][1].get("queries_chain"), "вторая волна на исключённую не тратится")
        # старый locate.json с исключённой функцией тоже не должен её протащить
        loc = json.loads((self.out() / "locate.json").read_text())
        (self.out() / "locate.json").write_text(json.dumps(loc + [{**loc[0], "fid": "f2"}]))
        self.run_cli("run", "почта", "--out", str(self.out()), "--from", "extract")
        self.assertNotIn("### Находка", (self.out() / "findings.md").read_text().split("## f2.")[1].split("## Отбор")[0])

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


class TestFunnel(Base):
    """Воронка 20.12: статьи из открытых API идут в triage, locate идёт по цепочке открытых источников."""
    def test_papers_join_triage_with_abstract(self):
        self.env.update(FAKE_HTTP_PAPERS="1", FAKE_DUMP_Q=str(self.tmp / "q.txt"), ISOMORPH_EMAIL="bot@example.org")
        self.env.update(S2_API_KEY="sk")  # 21.12 f3: S2 только с ключом
        self.run_cli("run", "почта", "--set", "papers.s2=4", "--out", str(self.out()), "--until", "triage")
        tri = json.loads((self.out() / "triage.json").read_text())
        oa = [c for c in tri if c.get("origin") == "openalex" and c["fid"] == "f1"]
        self.assertTrue(oa, "OpenAlex даёт кандидатов")
        self.assertIn("GOOD abstract: ack after commit", oa[0]["mechanism"], "аннотация собрана из abstract_inverted_index")
        self.assertEqual(oa[0]["oa_url"], "https://oa.example/oa.pdf")
        self.assertTrue(any(c.get("origin") == "s2" and "tldr" in c["mechanism"] for c in tri), "Semantic Scholar: TLDR в карточке")
        self.assertIn("GOOD tldr", (self.tmp / "q.txt").read_text(), "аннотация доходит до вопроса decide")
        http = self.calls("http")
        self.assertTrue(http and all("bot@example.org" in h["ua"] for h in http), "User-Agent с ISOMORPH_EMAIL")

    def test_locate_chain_order_and_text_kind(self):
        self.env.update(FAKE_HTTP_PAPERS="1")
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "locate", "--set", "thresholds.already_max=1",
                     "--set", "top_per_function=9", "--set", "full_min_chars=1000")
        loc = {c["title"]: c for c in json.loads((self.out() / "locate.json").read_text())}
        oa = loc["GOOD OpenAlex mechanism paper (A. Author)"]
        self.assertEqual((oa["text_from"], oa["text_kind"]), ("oa", "full"))
        self.assertEqual((loc["GOOD Paper B"]["text_from"], loc["GOOD Paper B"]["text_kind"]), ("arxiv", "full"))
        bk = loc["GOOD Book of delivery"]
        self.assertEqual((bk["text_from"], bk["text_kind"]), ("ia", "full"))
        self.assertTrue(bk["excerpts"])
        ws = [c["args"] for c in self.calls("websearch") if "--fetch" not in c["args"]]
        self.assertFalse(any("Book of delivery" in a[-1] or "paper b" in a[-1] for a in ws), "полный текст найден: общий поиск не нужен")
        self.assertEqual(loc["GOOD Nature ants"]["text_from"], "web")
        self.assertIn(loc["GOOD Nature ants"]["text_kind"], ("chapter", "full"))
        self.assertFalse([h for h in self.calls("http") if "unpaywall" in h["url"]], "Unpaywall только с ISOMORPH_EMAIL")

    def test_shadow_libraries_are_never_read(self):
        self.env.update(FAKE_WS_SHADOW="1")
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "locate")
        seen = [json.dumps(c) for c in self.calls("websearch") if "--fetch" in c["args"]] + [json.dumps(c) for c in self.calls("curl")]
        self.assertFalse([x for x in seen if "libgen" in x], "пиратские источники не читаем")
        self.assertNotIn("libgen", (self.out() / "locate.json").read_text())

    def test_full_text_without_mechanism_falls_back_to_web(self):
        self.env.update(FAKE_HTTP_PAPERS="1", FAKE_HTTP_EMPTY_BOOK="1")
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "locate", "--set", "thresholds.already_max=1",
                     "--set", "top_per_function=9", "--set", "full_min_chars=1000")
        bk = {c["title"]: c for c in json.loads((self.out() / "locate.json").read_text())}["GOOD Book of delivery"]
        self.assertTrue(bk["excerpts"], "в полном тексте механизма нет: берём отрывки из общего поиска")
        self.assertEqual(bk["text_from"], "web")
        self.assertEqual(bk["tried"][-1][0], "ia")

    def test_api_failure_does_not_stop_run(self):
        self.env.update(FAKE_HTTP_PAPERS="1", FAKE_HTTP_FAIL="api.openalex.org")
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "locate", "--set", "backoff_s=0.01")
        cost = json.loads((self.out() / "cost.json").read_text())
        self.assertGreater(cost["api_errors"], 0)
        self.assertTrue(json.loads((self.out() / "locate.json").read_text()))

    def test_unpaywall_with_email(self):
        self.env.update(FAKE_HTTP_PAPERS="1", ISOMORPH_EMAIL="bot@example.org", S2_API_KEY="sk")
        self.run_cli("run", "почта", "--set", "papers.s2=4", "--set", "chain=false", "--set", "snowball_seeds=0", "--out", str(self.out()), "--until", "locate", "--set", "thresholds.already_max=1",
                     "--set", "top_per_function=9", "--set", "full_min_chars=1000")
        loc = {c["title"]: c for c in json.loads((self.out() / "locate.json").read_text())}
        s2 = loc["GOOD S2 paper (B. Writer)"]
        self.assertEqual(s2["text_from"], "unpaywall", "нет openAccessPdf и arXiv: DOI → Unpaywall")
        self.assertTrue(any("email=bot%40example.org" in h["url"] or "email=bot@example.org" in h["url"]
                            for h in self.calls("http") if "unpaywall" in h["url"]))

    def test_unpaywall_repository_copy_when_publisher_closed(self):
        self.env.update(FAKE_HTTP_PAPERS="1", ISOMORPH_EMAIL="bot@example.org", FAKE_UNPAYWALL_REPO="1", S2_API_KEY="sk")
        self.run_cli("run", "почта", "--set", "papers.s2=4", "--set", "chain=false", "--set", "snowball_seeds=0", "--out", str(self.out()), "--until", "locate", "--set", "thresholds.already_max=1",
                     "--set", "top_per_function=9", "--set", "full_min_chars=1000")
        s2 = {c["title"]: c for c in json.loads((self.out() / "locate.json").read_text())}["GOOD S2 paper (B. Writer)"]
        self.assertEqual((s2["text_from"], s2["text_kind"], s2["text_url"]), ("unpaywall", "full", "https://pmc.example/articles/PMC1/"))

    def test_paper_search_asks_for_cited_works(self):
        self.env.update(FAKE_HTTP_PAPERS="1")
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "triage", "--set", "papers_min_cited=150")
        urls = [urllib.parse.unquote(h["url"]) for h in self.calls("http") if "api.openalex.org" in h["url"] and "search=" in h["url"]]
        self.assertTrue(urls)
        self.assertTrue(all("cited_by_count:>150" in u for u in urls), "поиск статей по функции: только цитируемые (классика, не свежие препринты)")

    def test_book_toc_picks_chapter_before_text(self):
        self.env.update(FAKE_HTTP_PAPERS="1")
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "locate", "--set", "thresholds.already_max=1",
                     "--set", "top_per_function=9", "--set", "full_min_chars=1000")
        bk = {c["title"]: c for c in json.loads((self.out() / "locate.json").read_text())}["GOOD Book of delivery"]
        self.assertEqual(bk["toc"], ["1 History of the post", "2 GOOD Receipts and acknowledgements", "3 Stamps"], "оглавление издания, если у работы нет")
        self.assertEqual(bk["chapter"], "2 GOOD Receipts and acknowledgements", "decide выбрал главу по оглавлению")
        urls = [h["url"] for h in self.calls("http")]
        first_text = next(i for i, u in enumerate(urls) if "archive.org/download" in u)
        self.assertLess(max(i for i, u in enumerate(urls) if "openlibrary.org/books/" in u), first_text, "глава выбрана до поиска текста")

    def test_wide_paper_layer(self):
        self.env.update(FAKE_HTTP_PAPERS="1")
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "sources")
        cards = json.loads((self.out() / "cards.json").read_text())
        titles = {c["title"].split(" (")[0]: c for c in cards}
        self.assertIn("GOOD Far biology paper", titles, "OpenAlex: отдельный запрос по дальним областям")
        self.assertEqual(titles["GOOD EuropePMC paper"]["origin"], "europepmc")
        self.assertEqual(titles["GOOD EuropePMC paper"]["oa_url"], "https://europepmc.org/articles/PMC9")
        urls = [urllib.parse.unquote(h["url"]) for h in self.calls("http") if "api.openalex.org" in h["url"] and "search=" in h["url"]]
        self.assertTrue(all("per-page=200" in u for u in urls), "верх воронки широкий: 200 на запрос")
        self.assertEqual(len({(c["fid"], c["title"]) for c in cards}), len(cards), "дедуп по названию внутри функции")

    def test_paper_slot(self):
        self.env.update(FAKE_HTTP_PAPERS="1")
        for slots in (0, 1):
            out = self.out(f"ps{slots}")
            self.run_cli("run", "почта", "--out", str(out), "--until", "triage", "--set", "top_per_function=1", "--set", "far_slots=0",
                         "--set", "creative_slots=0", "--set", f"paper_slots={slots}", "--set", "thresholds.already_max=1")
            kept = [c for c in json.loads((out / "triage.json").read_text()) if c.get("keep")]
            n = sum(c.get("kind") == "paper" and c.get("origin") in ("openalex", "s2", "arxiv", "europepmc") for c in kept)
            self.assertEqual(n >= 1, bool(slots), f"paper_slots={slots}: статей в отборе {n}")

    def test_wide_triage_prefilter_and_batches(self):
        self.env.update(FAKE_HTTP_PAPERS="1")
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "triage", "--set", "triage_full_max=3", "--set", "decide_batch=7",
                     "--set", "chain=false", "--set", "snowball_seeds=0")  # вторая волна задаёт свои вопросы
        tri = json.loads((self.out() / "triage.json").read_text())
        nq = [c["nq"] for c in self.calls("decide")]
        self.assertTrue(nq and max(nq) <= 7, f"пачки decide не больше decide_batch: {nq}")
        self.assertTrue(all(c["chars"] <= 2 * 0.9 * 100000000 for c in self.calls("decide")))
        for fid in {c["fid"] for c in tri}:
            full = [c for c in tri if c["fid"] == fid and "p_reliable" in c and not c.get("control")]
            self.assertLessEqual(len(full), 3, "4 вопроса только для лучших по предотбору")
            self.assertTrue(all("p_pre" in c for c in tri if c["fid"] == fid and not c.get("control")))

    def test_creative_slot(self):
        self.env["FAKE_CREATIVE"] = "1"
        for slots, expect in ((0, False), (1, True)):
            out = self.out(f"cr{slots}")
            self.run_cli("run", "почта", "--out", str(out), "--until", "triage", "--set", "top_per_function=3",
                         "--set", f"creative_slots={slots}")
            tri = json.loads((out / "triage.json").read_text())
            kept = {c["title"] for c in tri if c["keep"] and c["fid"] == "f1"}
            self.assertEqual("GOOD Go board game: ko rule" in kept, expect, (slots, kept))
            go = [c for c in tri if c["title"].startswith("GOOD Go")][0]
            self.assertGreater(go["p_real"], 0.5, "вопрос «механизм реален и переносим?» задан")

    def test_from_locate_reuses_saved_stages(self):
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "triage")
        n = len(self.calls("claude"))
        self.run_cli("run", "почта", "--out", str(self.out()), "--from", "locate", "--until", "locate")
        self.assertEqual(len(self.calls("claude")), n, "--from locate: frame/sources/triage не повторяются")
        self.assertTrue(json.loads((self.out() / "locate.json").read_text()))


class TestBases(Base):
    """21.12: Wikipedia, NASA LLIS (открытые API), AskNature, патенты, ASRS, NTSB (поиск по сайту) — кандидаты в ту же triage."""
    def bases_env(self):
        self.env.update(FAKE_HTTP_BASES="1", FAKE_WS_BASES="1")

    def test_bases_join_sources_with_origin(self):
        self.bases_env()
        self.run_cli("run", "почта", "--bases", "--out", str(self.out()), "--until", "sources")
        cards = json.loads((self.out() / "cards.json").read_text())
        by = {}
        for c in cards: by.setdefault(c["origin"], []).append(c)
        for o in ("wikipedia", "llis", "asknature", "patent", "asrs", "ntsb"):
            self.assertIn(o, by, f"источник {o} даёт кандидатов")
        w = by["wikipedia"][0]
        self.assertIn("immune memory", w["mechanism"], "Wikipedia: вступление статьи = механизм")
        self.assertIn("GOOD recommendation", by["llis"][0]["mechanism"], "LLIS: рекомендация без HTML")
        self.assertNotIn("<p>", by["llis"][0]["mechanism"])
        self.assertTrue(all(c["url"].startswith("https://patents.google.com/patent/") for c in by["patent"]))
        self.assertFalse(any("other.example" in c.get("url", "") for c in cards), "результаты с чужих сайтов не берём")
        self.assertEqual(by["asknature"][0]["kind"], "nature")

    def test_base_full_text_goes_to_locate(self):
        self.bases_env()
        self.run_cli("run", "почта", "--bases", "--out", str(self.out()), "--until", "locate", "--set", "thresholds.already_max=1",
                     "--set", "top_per_function=40", "--set", "full_min_chars=1000")
        loc = {c["origin"]: c for c in json.loads((self.out() / "locate.json").read_text())}
        for o in ("wikipedia", "llis"):
            self.assertEqual((loc[o]["text_from"], loc[o]["text_kind"]), (o, "full"), o)
            self.assertTrue(loc[o]["excerpts"], f"{o}: механизм найден в полном тексте")
        self.assertTrue(any("titles=" in h["url"] for h in self.calls("http") if "wikipedia.org" in h["url"]), "полная статья Wikipedia")
        fetched = [x for w in self.calls("websearch") if "--fetch" in w["args"] for x in w["args"] if x.startswith("http")]
        self.assertFalse([u for u in fetched if "asknature.org" in u], "AskNature: условия запрещают роботов, страницы не читаем")

    def test_snippet_bases_read_before_triage(self):
        self.bases_env()
        self.run_cli("run", "почта", "--bases", "--out", str(self.out()), "--until", "triage", "--set", "triage_full_max=3", "--set", "base_read=1",
                     "--set", "mech_extract=false")  # здесь проверяем чтение страницы, не выжимку
        tr = json.loads((self.out() / "triage.json").read_text())
        pat = [c for c in tr if c["origin"] == "patent"]
        self.assertIn("patent abstract", pat[0]["mechanism"], "патент: механизм = abstract + claims со страницы, не сниппет")
        self.assertIn("reading back", pat[0]["mechanism"])
        for fid in {c["fid"] for c in pat}:
            self.assertEqual(len([c for c in pat if c["fid"] == fid and c.get("full_text")]), 1, "дочитан только лучший по p_pre (base_read=1)")

    def test_bases_off_by_default(self):
        self.bases_env()
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "sources")
        self.assertFalse({"wikipedia", "llis", "patent"} & {c["origin"] for c in json.loads((self.out() / "cards.json").read_text())})

    def test_bases_failure_does_not_stop_run(self):
        self.bases_env()
        self.env.update(FAKE_HTTP_FAIL="wikipedia.org")
        self.run_cli("run", "почта", "--bases", "--out", str(self.out()), "--until", "locate", "--set", "backoff_s=0.01")
        cost = json.loads((self.out() / "cost.json").read_text())
        self.assertGreater(cost["api_errors"], 0)
        self.assertTrue(json.loads((self.out() / "locate.json").read_text()))


class TestFunnelF3(Base):
    """21.12 f3: NTRS, OSTI, CORE и S2 по ключу, снежный ком по цитатам, запросы на языках профессий, цепочка от находки,
    механизм из текста баз до triage."""
    def by_origin(self, name):
        by = {}
        for c in json.loads((self.out() / name).read_text()): by.setdefault(c["origin"], []).append(c)
        return by

    def test_ntrs_osti_reports_join_sources(self):
        self.env.update(FAKE_HTTP_PAPERS="1")
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "sources")
        by = self.by_origin("cards.json")
        self.assertIn("ntrs", by); self.assertIn("osti", by)
        self.assertEqual(by["ntrs"][0]["oa_url"], "https://ntrs.nasa.gov/api/citations/19940018288/downloads/19940018288.pdf", "NTRS: открытый PDF")
        self.assertEqual(by["osti"][0]["oa_url"], "https://www.osti.gov/servlets/purl/3377659", "OSTI: полный текст")
        self.assertIn("read back the log", by["ntrs"][0]["mechanism"])

    def test_core_and_s2_only_with_key(self):
        self.env.update(FAKE_HTTP_PAPERS="1")
        for k in ("CORE_API_KEY", "S2_API_KEY"): self.env.pop(k, None)
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "sources")
        self.assertFalse([h for h in self.calls("http") if "core.ac.uk" in h["url"] or "semanticscholar" in h["url"]], "без ключа CORE и S2 не зовём")
        self.env.update(CORE_API_KEY="ck1", S2_API_KEY="sk2")
        self.run_cli("run", "почта", "--out", str(self.out("k")), "--until", "locate", "--set", "thresholds.already_max=1",
                     "--set", "top_per_function=40", "--set", "full_min_chars=1000")
        core = [h for h in self.calls("http") if "core.ac.uk" in h["url"]]
        s2 = [h for h in self.calls("http") if "semanticscholar" in h["url"]]
        self.assertTrue(core and all("Authorization: Bearer ck1" in h["headers"] for h in core), "CORE: Bearer")
        self.assertTrue(s2 and all("x-api-key: sk2" in h["headers"] for h in s2), "S2: x-api-key")
        self.assertFalse([h for h in self.calls("http") if "ck1" in h["url"] or "sk2" in h["url"]], "ключ не в URL (кэш, журналы)")
        loc = {c["origin"]: c for c in json.loads((self.out("k") / "locate.json").read_text())}
        self.assertEqual((loc["core"]["text_from"], loc["core"]["text_kind"]), ("core", "full"), "CORE: fullText из API")

    def test_snowball_refs_and_cited_by(self):
        self.env.update(FAKE_HTTP_PAPERS="1", S2_API_KEY="sk2")
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "triage", "--set", "chain=false")
        tri = json.loads((self.out() / "triage.json").read_text())
        sb = {c["title"].split(" (")[0]: c for c in tri if c.get("via") in ("refs", "cited_by")}
        self.assertEqual(sb["GOOD Snowball ref paper"]["via"], "refs", "OpenAlex referenced_works")
        self.assertEqual(sb["GOOD Citing paper"]["via"], "cited_by", "OpenAlex filter=cites:")
        self.assertIn("GOOD S2 citing paper", sb, "S2 citations при ключе")
        self.assertTrue(all("p_transfer" in c for c in sb.values()), "снежный ком прошёл ту же triage")
        self.assertTrue(any(c.get("keep") for c in tri), "отбор пересчитан")
        self.run_cli("run", "почта", "--out", str(self.out("off")), "--until", "triage", "--set", "chain=false", "--set", "snowball_seeds=0")
        self.assertFalse([c for c in json.loads((self.out("off") / "triage.json").read_text()) if c.get("via") in ("refs", "cited_by")])

    def test_snowball_crossref_when_openalex_has_no_record(self):
        self.env.update(FAKE_HTTP_PAPERS="1", FAKE_HTTP_FAIL="api.openalex.org/works/")
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "triage", "--set", "chain=false", "--set", "backoff_s=0.01")
        self.assertTrue([h for h in self.calls("http") if "api.crossref.org/works/10." in h["url"]], "Crossref: список литературы")

    def test_profession_queries_reach_all_sources(self):
        self.env.update(FAKE_HTTP_PAPERS="1", FAKE_PROF="1")
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "sources")
        fr = json.loads((self.out() / "frame.json").read_text())
        self.assertTrue(fr["functions"][0]["queries_prof"])
        urls = [urllib.parse.unquote_plus(h["url"]) for h in self.calls("http")]
        for host in ("api.openalex.org", "europepmc", "ntrs.nasa.gov", "osti.gov", "arxiv.org"):
            self.assertTrue([u for u in urls if host in u and "nurses" in u], f"{host} ищет по словам профессий")
        cards = json.loads((self.out() / "cards.json").read_text())
        self.assertEqual(next(c for c in cards if c["title"].startswith("GOOD Nursing"))["via"], "prof")
        src = [c for c in self.calls("claude")]
        self.assertTrue(src)

    def test_chain_from_best_finding(self):
        self.env.update(FAKE_HTTP_PAPERS="1")
        self.env.update(FAKE_DUMP_P=str(self.tmp / "p.txt"))
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "triage", "--set", "snowball_seeds=0")
        tri = json.loads((self.out() / "triage.json").read_text())
        ch = [c for c in tri if c.get("via") == "chain"]
        self.assertTrue(ch, "цепочка дала карточки")
        self.assertTrue(all("p_transfer" in c for c in ch), "цепочка прошла ту же triage")
        n = len(self.calls("claude"))
        self.run_cli("run", "почта", "--out", str(self.out("off")), "--until", "triage", "--set", "snowball_seeds=0", "--set", "chain=false")
        self.assertEqual(len(self.calls("claude")), n, "chain=false: без вызова Claude (frame и sources из кэша)")

    def test_base_mechanism_extracted_before_triage(self):
        self.env.update(FAKE_HTTP_BASES="1", FAKE_WS_BASES="1")
        self.run_cli("run", "почта", "--bases", "--out", str(self.out()), "--until", "triage", "--set", "chain=false")
        tri = json.loads((self.out() / "triage.json").read_text())
        llis = [c for c in tri if c["origin"] == "llis"]
        self.assertTrue(llis and llis[0]["mechanism"].startswith("GOOD MECH: "), "механизм из текста базы вместо сырого фрагмента")
        self.assertIn("GOOD recommendation", llis[0]["mechanism_raw"])
        self.assertFalse([c for c in tri if c["origin"] == "gen" and c.get("mechanism_raw")], "gen не трогаем")
        mech = [c for c in self.calls("claude") if "--model" in c["args"] and c["args"][c["args"].index("--model") + 1] == "haiku"]
        self.assertTrue(mech, "дешёвая модель")


class TestFrames(Base):
    """21.12 frame-k3: K независимых постановок (линзы), слияние одинаковых функций вопросом decide, согласие линз."""
    def test_default_three_frames_and_k1_flag(self):
        self.run_cli("run", "почта", "--out", str(self.out()), "--until", "frame")
        self.assertEqual(len(self.calls("claude")), 3, "по умолчанию три линзы")
        self.run_cli("run", "почта сервера", "--frames", "1", "--out", str(self.out("k1")), "--until", "frame")
        self.assertEqual(len(self.calls("claude")), 4, "--frames 1: один вызов")
        self.assertEqual(len(json.loads((self.out("k1") / "frame.json").read_text())["functions"]), 2)

    def test_three_lenses_merge_and_agree(self):
        self.run_cli("run", "почта", "--frames", "3", "--out", str(self.out()), "--until", "frame")
        self.assertEqual(len(self.calls("claude")), 3, "по вызову на линзу")
        fr = json.loads((self.out() / "frame.json").read_text())
        fs = {f["function"]: f for f in fr["functions"]}
        self.assertEqual(len(fs), 4, "одинаковая функция двух линз слита: 2 + 2 + 1 - 1")
        self.assertEqual([f["id"] for f in fr["functions"]], ["f1", "f2", "f3", "f4"])
        one = fs["доставить письмо адресату ровно один раз"]
        self.assertEqual((sorted(one["lenses"]), one["agree"]), (["snag", "structure"], 2))
        self.assertEqual(fs["вернуть письма после падения ящика"]["lenses"], ["premortem"])
        self.assertTrue(any(c["tool"] == "decide" for c in self.calls()), "слияние вопросом decide")

    def test_lens_prompts_and_k1_unchanged(self):
        self.env["FAKE_DUMP_PROMPT"] = str(self.tmp / "prompts.txt")
        self.run_cli("run", "почта", "--frames", "1", "--out", str(self.out("k1")), "--until", "frame")
        k1 = (self.tmp / "prompts.txt").read_text()
        self.assertNotIn("Линза", k1, "K=1 — прежний промпт, кэш прошлых прогонов годен")
        self.run_cli("run", "почта", "--frames", "3", "--out", str(self.out()), "--until", "frame")
        ps = (self.tmp / "prompts.txt").read_text()
        self.assertIn("провалилась", ps)
        self.assertIn("ролями", ps, "новые линзы: функция ролями и отношениями")

    def test_three_lenses_full_run(self):
        self.env["FAKE_DUMP_PROMPT"] = str(self.tmp / "prompts.txt")
        self.run_cli("run", "почта", "--frames", "3", "--out", str(self.out()))
        src = (self.tmp / "prompts.txt").read_text().split("[[sources]]", 1)[1]
        self.assertIn("f4: вернуть письма после падения ящика", src, "sources ищет по всем слитым функциям")
        md = (self.out() / "findings.md").read_text()
        self.assertIn("Линзы: premortem", md)


if __name__ == "__main__":
    unittest.main()
