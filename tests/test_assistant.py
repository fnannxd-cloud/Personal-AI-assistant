import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import browser_tasks
import commands
import files as file_analyzer
import providers
import storage
from router import classify, route


class RouterTests(unittest.TestCase):
    def test_coding_routes_to_official_gpt_first(self):
        decision = route("اكتب كود بايثون يجمع الأرقام")
        self.assertEqual(decision.task_type, "coding")
        self.assertEqual(decision.provider, "openai")
        self.assertIn("بايثون", decision.optimized_prompt)

    def test_research_routes_to_gemini_first(self):
        decision = route("ابحث وقارن بين أفضل الهواتف مع مصادر")
        self.assertEqual(decision.task_type, "research")
        self.assertEqual(decision.provider, "gemini")

    def test_media_classification(self):
        self.assertEqual(classify("حلّل الصورة دي")[0], "media")

    def test_unknown_is_general(self):
        self.assertEqual(classify("عامل إيه النهاردة؟")[0], "general")


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = storage.connect(Path(self.tmp.name) / "test.db")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_memory_roundtrip(self):
        storage.remember("أفضل العربي", self.conn)
        self.assertEqual(storage.list_memory(self.conn)[0]["text"], "أفضل العربي")

    def test_temp_file_expires_permanent_stays(self):
        storage.register_file("old.png", "image", "", "temp", temp_days=-1, conn=self.conn)
        storage.register_file("keep.pdf", "file", "", "permanent", conn=self.conn)
        removed = storage.cleanup_expired(self.conn)
        self.assertEqual(removed, 1)
        names = [f["name"] for f in storage.list_files(self.conn)]
        self.assertEqual(names, ["keep.pdf"])


class BrowserTaskTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = storage.connect(Path(self.tmp.name) / "test.db")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_approval_flow_and_log(self):
        task_id = browser_tasks.create_task(
            "موقع تجريبي", "https://example.com", "دوّر على منتج واعرض سعره",
            account_label="حساب الشغل", conn=self.conn,
        )
        self.assertEqual(browser_tasks.get_task(task_id, self.conn)["status"],
                         "waiting_approval")
        browser_tasks.approve(task_id, self.conn)
        browser_tasks.set_status(task_id, "running", self.conn)
        browser_tasks.set_status(task_id, "paused_login", self.conn)
        task = browser_tasks.add_log(task_id, "مستني صاحب الحساب يكمّل التحقق.",
                                     self.conn)
        self.assertEqual(task["status"], "paused_login")
        self.assertTrue(any("التحقق" in entry["note"] for entry in task["log"]))

    def test_invalid_url_and_transition_rejected(self):
        with self.assertRaises(ValueError):
            browser_tasks.create_task("x", "not-a-url", "goal", conn=self.conn)
        task_id = browser_tasks.create_task(
            "x", "https://example.com", "goal", approval_required=False,
            conn=self.conn,
        )
        with self.assertRaises(ValueError):
            browser_tasks.set_status(task_id, "done", self.conn)


class ChatCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conn = storage.connect(Path(self.tmp.name) / "test.db")

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_connect_and_disconnect_api_from_chat(self):
        result = commands.execute_chat("اربط API لـ Gemini", self.conn)
        self.assertEqual(result["action"], "connect_api")
        self.assertEqual(commands.provider_statuses(self.conn)["gemini"],
                         "pending_secure")
        result = commands.execute_chat("افصل Gemini", self.conn)
        self.assertEqual(result["action"], "disconnect_api")
        self.assertEqual(commands.provider_statuses(self.conn)["gemini"],
                         "disconnected")

    def test_remember_and_route_from_chat(self):
        self.assertEqual(
            commands.execute_chat("افتكر إن أنا بحب الرد القصير", self.conn)["action"],
            "remember",
        )
        original = providers.call_provider
        providers.call_provider = lambda key, prompt, task="general": "إجابة تجريبية"
        try:
            result = commands.execute_chat("اكتب كود بايثون", self.conn)
        finally:
            providers.call_provider = original
        self.assertEqual(result["action"], "route_request")
        self.assertEqual(result["data"]["provider"], "openai")
        self.assertEqual(result["reply"], "إجابة تجريبية")

    def test_free_model_discovery_selection(self):
        catalog = ["paid/model", "kilo-auto/free", "qwen/qwen3-coder:free"]
        self.assertEqual(
            providers.select_model("kilo", "coding", catalog),
            "qwen/qwen3-coder:free",
        )
        self.assertFalse(providers.connected_providers()["kilo"])  # privacy: anonymous disabled


class FileAnalyzerTests(unittest.TestCase):
    def test_csv_and_json_and_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "data.csv"
            csv_path.write_text("name,price\nمنتج,10\n", encoding="utf-8")
            analysis = file_analyzer.analyze_file(csv_path)
            self.assertEqual(analysis["kind"], "csv")
            self.assertEqual(analysis["metadata"]["rows"], 1)

            json_path = Path(tmp) / "data.json"
            json_path.write_text('{"a": 1}', encoding="utf-8")
            self.assertEqual(file_analyzer.analyze_file(json_path)["kind"], "json")

            txt_path = Path(tmp) / "note.txt"
            txt_path.write_text("أهلا بالعالم", encoding="utf-8")
            self.assertIn("أهلا", file_analyzer.analyze_file(txt_path)["text_preview"])


if __name__ == "__main__":
    unittest.main()


class BrowserAgentTests(unittest.TestCase):
    def test_ai_chat_sites_blocked(self):
        import browser_agent
        task = browser_agent.BrowserTask(
            goal="ask model",
            steps=[browser_agent.Step("goto", "https://chatgpt.com/")],
        )
        with self.assertRaises(browser_agent.BlockedSite):
            task.validate()

    def test_submit_needs_approval(self):
        import browser_agent
        task = browser_agent.BrowserTask(
            goal="send form",
            steps=[browser_agent.Step("goto", "https://example.com"),
                   browser_agent.Step("submit", "إرسال")],
        )
        with self.assertRaises(browser_agent.ApprovalRequired):
            task.validate()
        task.approved_actions.add("submit")
        task.validate()

    def test_pause_detection(self):
        import browser_agent
        self.assertEqual(browser_agent.page_needs_user("Please solve captcha"), "captcha")
        self.assertEqual(browser_agent.page_needs_user("تسجيل الدخول"), "login")
        self.assertIsNone(browser_agent.page_needs_user("أهلا بحضرتك"))
