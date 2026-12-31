import tempfile
import json
import os
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import dailyfeed


class DailyFeedTests(unittest.TestCase):
    def test_parses_rss_item_and_published_date(self):
        xml = b"""<?xml version="1.0"?>
        <rss><channel><item>
          <title>Data agents &amp; pipelines</title>
          <link>https://example.com/post</link>
          <pubDate>Tue, 29 Dec 2026 20:22:38 GMT</pubDate>
          <description><![CDATA[<p>A useful data engineering update.</p>]]></description>
        </item></channel></rss>"""

        parsed = dailyfeed.parse_feed(xml, "Example", "https://example.com/feed")

        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["title"], "Data agents & pipelines")
        self.assertEqual(parsed[0]["summary"], "A useful data engineering update.")
        self.assertEqual(
            parsed[0]["published"],
            datetime(2026, 12, 29, 20, 22, 38, tzinfo=timezone.utc),
        )

    def test_parses_atom_link_attribute(self):
        xml = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
          <title>Agentic data pipelines</title>
          <link href="https://example.com/atom-entry" />
          <published>2026-12-29T20:22:38Z</published>
          <summary>Agents applied to data operations.</summary>
        </entry></feed>"""

        parsed = dailyfeed.parse_feed(xml, "Atom", "https://example.com/feed")

        self.assertEqual(parsed[0]["url"], "https://example.com/atom-entry")
        self.assertIn("agents", parsed[0]["summary"].lower())

    def test_sample_python_is_syntax_checked_without_execution(self):
        source = "def transform(rows):\n    return [row for row in rows if row]\n"
        dailyfeed.validate_python_example(source)

    def test_rejects_empty_or_import_only_examples(self):
        for source in ("", "import json\n"):
            with self.subTest(source=source), self.assertRaises(ValueError):
                dailyfeed.validate_python_example(source)

    def test_topic_can_be_supplied_directly(self):
        self.assertEqual(
            dailyfeed.resolve_topic("  Idempotent batch processing  "),
            "Idempotent batch processing",
        )

    def test_prompt_uses_requested_topic(self):
        prompt = dailyfeed.build_prompt([], "Idempotent batch processing")

        self.assertIn("Idempotent batch processing", prompt)
        self.assertIn('"code_supported": true', prompt)

    def test_rejects_topic_without_code_support(self):
        response = SimpleNamespace(
            status="completed",
            output_text=json.dumps({
                "title": "Topic",
                "subtitle": "Benefit",
                "topic_rationale": "Not demonstrable.",
                "sections": [{"heading": "Intro", "body": "Details."}],
                "code_supported": False,
                "python_code": "",
                "code_explanation": "",
                "visual_steps": [
                    {"label": "One", "detail": "First."},
                    {"label": "Two", "detail": "Second."},
                    {"label": "Three", "detail": "Third."},
                ],
                "hashtags": ["#Data"],
            }),
        )
        client = SimpleNamespace(
            interactions=SimpleNamespace(create=Mock(return_value=response))
        )
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            with patch.object(dailyfeed.genai, "Client", return_value=client):
                with self.assertRaisesRegex(ValueError, "cannot be supported"):
                    dailyfeed.call_gemini({}, [], "A non-code topic")

    def test_manual_topic_prompt(self):
        with patch.object(dailyfeed.sys, "stdin", SimpleNamespace(isatty=lambda: True)):
            with patch("builtins.input", return_value="  Vector search  "):
                self.assertEqual(dailyfeed.resolve_topic(), "Vector search")

    def test_scheduled_topic_is_read_from_file(self):
        with tempfile.TemporaryDirectory() as folder:
            topic_file = Path(folder) / "topic.txt"
            topic_file.write_text("Lakehouse data quality\n", encoding="utf-8")
            with patch.object(dailyfeed, "TOPIC_FILE", topic_file):
                self.assertEqual(
                    dailyfeed.resolve_topic(interactive=False),
                    "Lakehouse data quality",
                )

    def test_extracts_text_from_completed_interaction(self):
        response = SimpleNamespace(
            status="completed",
            output_text='{"title": "Example"}',
        )

        self.assertEqual(
            dailyfeed.interaction_output_text(response),
            '{"title": "Example"}',
        )

    def test_rejects_incomplete_interaction(self):
        response = SimpleNamespace(status="in_progress", output_text="")

        with self.assertRaisesRegex(RuntimeError, "did not complete"):
            dailyfeed.interaction_output_text(response)

    def test_slug_is_safe_for_windows_paths(self):
        self.assertEqual(
            dailyfeed.slugify("AI: Data / Agents?"),
            "ai-data-agents",
        )


if __name__ == "__main__":
    unittest.main()
