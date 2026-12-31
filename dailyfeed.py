import argparse
import ast
import html
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from docx import Document
from docx.shared import Inches, Pt, RGBColor
from google import genai
from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
TOPIC_FILE = ROOT / "topic.txt"
LOG_DIR = ROOT / "logs"
LOG_DIR.mkdir(exist_ok=True)
logging.basicConfig(
    filename=LOG_DIR / f"dailyfeed_{date.today():%Y-%m-%d}.log",
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)


def resolve_topic(topic_arg=None, interactive=None):
    if topic_arg is not None:
        topic = topic_arg.strip()
    else:
        should_prompt = sys.stdin.isatty() if interactive is None else interactive
        if should_prompt:
            topic = input("What topic should this post cover? ").strip()
        else:
            if not TOPIC_FILE.is_file():
                raise FileNotFoundError(
                    f"Scheduled runs need a topic in {TOPIC_FILE}. "
                    "Copy topic.txt.example to topic.txt and edit it."
                )
            topic = TOPIC_FILE.read_text(encoding="utf-8").strip()

    if not topic:
        raise ValueError("A non-empty topic is required.")
    return topic


def load_config():
    with CONFIG_PATH.open(encoding="utf-8") as handle:
        return json.load(handle)


def clean_text(value):
    value = html.unescape(value or "")
    value = re.sub(r"<[^>]*>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def child_text(element, name):
    child = next((node for node in element if node.tag.rsplit("}", 1)[-1] == name), None)
    if child is None:
        return ""
    return clean_text(" ".join(child.itertext()))


def parse_published(value):
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def parse_feed(xml_data, feed_name, feed_url):
    root = ET.fromstring(xml_data)
    entries = []
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1] not in ("item", "entry"):
            continue
        title = child_text(element, "title")
        link = child_text(element, "link")
        if not link:
            link_node = next(
                (node for node in element if node.tag.rsplit("}", 1)[-1] == "link"),
                None,
            )
            if link_node is not None:
                link = link_node.attrib.get("href", "")
        summary = child_text(element, "description") or child_text(element, "summary")
        published_text = child_text(element, "pubDate") or child_text(element, "published")
        if title and link:
            entries.append({
                "feed": feed_name,
                "feed_url": feed_url,
                "title": title,
                "url": link,
                "summary": summary[:2500],
                "published": parse_published(published_text),
            })
    return entries


def fetch_url(url, timeout):
    request = Request(url, headers={"User-Agent": "DailyFeed/1.0 (RSS reader)"})
    with urlopen(request, timeout=timeout) as response:
        return response.read()


def gather_sources(config):
    cutoff = datetime.now(timezone.utc) - timedelta(
        days=int(config.get("max_source_age_days", 21))
    )
    keywords = [word.lower() for word in config["topic_keywords"]]
    all_items = []
    feed_errors = []
    timeout = int(config.get("request_timeout_seconds", 30))

    for feed in config["feeds"]:
        try:
            items = parse_feed(fetch_url(feed["url"], timeout), feed["name"], feed["url"])
            for item in items:
                if item["published"] is None or item["published"] < cutoff:
                    continue
                searchable = f'{item["title"]} {item["summary"]}'.lower()
                score = sum(1 for keyword in keywords if keyword in searchable)
                if score:
                    item["relevance_score"] = score
                    all_items.append(item)
            logging.info("Feed %s returned %d recent relevant entries", feed["name"], len(items))
        except (HTTPError, URLError, TimeoutError, ET.ParseError, OSError, ValueError) as exc:
            feed_errors.append(f'{feed["name"]}: {exc}')
            logging.exception("Feed failed: %s", feed["name"])

    if not all_items:
        details = "; ".join(feed_errors) if feed_errors else "No recent relevant entries."
        raise RuntimeError(f"No current relevant source entries found. {details}")

    unique = {}
    for item in all_items:
        unique.setdefault(item["url"], item)
    selected = sorted(
        unique.values(),
        key=lambda item: (item["relevance_score"], item["published"]),
        reverse=True,
    )
    return selected[:int(config.get("max_feed_items", 25))], feed_errors


def build_prompt(sources, topic):
    source_lines = []
    for index, source in enumerate(sources, start=1):
        published = source["published"].date().isoformat()
        source_lines.append(
            f'[S{index}] {source["title"]} | {source["feed"]} | {published}\n'
            f'URL: {source["url"]}\nSummary: {source["summary"]}'
        )
    sources_text = "\n\n".join(source_lines)
    return f"""Create one technically accurate, practical tutorial focused on this requested topic: {topic}

Use the provided source entries as the only evidence for claims about what is new or recently announced. Do not imply you read full articles. If sources only provide a short summary, keep announcement claims narrow and explain technical concepts separately. Cite evidence inline as [S1], [S2], etc., and do not cite unrelated entries.

Return ONLY one valid JSON object with exactly these keys:
{{
  "title": "specific, accurate title",
  "subtitle": "one-sentence reader benefit",
  "topic_rationale": "why this topic is timely, with source IDs",
  "sections": [{{"heading": "section heading", "body": "2-4 concise paragraphs; use [S#] citations for source-backed claims"}}],
  "code_supported": true,
  "python_code": "a small, safe, self-contained illustrative Python example; no credentials, network calls, destructive file operations, or fabricated API details",
  "code_explanation": "what the example demonstrates and its limits",
  "visual_steps": [{{"label": "short step", "detail": "short explanation"}}],
  "hashtags": ["#DataEngineering", "#AI"]
}}

Requirements:
- Write an original article suitable for a professional LinkedIn post, but do not claim it was posted.
- The requested topic must support a meaningful sample program or code snippet that illustrates the article's core idea, avoids secrets and external side effects, and uses only Python's standard library.
- If no meaningful code example can be provided for the requested topic, set "code_supported" to false and leave "python_code" empty. Do not substitute unrelated toy code.
- If code_supported is false, keep the topic rationale brief and explain why the topic is unsuitable for a code-backed post.
- Keep the sample concise enough for a post; do not make unsupported promises or invent benchmarks, release features, or citations.
- Provide 3 to 5 visual_steps, each with a label of at most 5 words and detail of at most 12 words.
- Return 3 to 6 hashtags.

Recent source entries:
{sources_text}
"""


def validate_python_example(source):
    if not isinstance(source, str) or not source.strip():
        raise ValueError("The topic needs a non-empty Python example.")
    parsed = ast.parse(source)
    statements = [
        node for node in parsed.body
        if not isinstance(node, (ast.Import, ast.ImportFrom))
        and not (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        )
    ]
    if not statements:
        raise ValueError("The Python example must contain more than imports or comments.")


def interaction_output_text(response):
    if getattr(response, "status", None) != "completed":
        raise RuntimeError(
            f"Gemini interaction did not complete (status: {getattr(response, 'status', 'unknown')})."
        )
    output = getattr(response, "output_text", "")
    if not isinstance(output, str):
        raise RuntimeError("Gemini interaction returned no text output.")
    return output.strip()


def call_gemini(config, sources, topic):
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is not set. Add it as a Windows user environment variable, "
            "open a new terminal, and retry."
        )
    client = genai.Client(api_key=api_key)
    response = client.interactions.create(
        model=config.get("model", "gemini-helium"),
        input=build_prompt(sources, topic),
        system_instruction=(
            "You are a careful data engineering educator. Separate sourced facts from "
            "general explanation, cite provided source IDs, and never fabricate."
        ),
    )
    output = interaction_output_text(response)
    if not output:
        raise RuntimeError("Gemini returned no text output.")
    try:
        article = json.loads(output)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Gemini output was not valid JSON: {exc}") from exc
    required = (
        "title",
        "subtitle",
        "sections",
        "code_supported",
        "python_code",
        "code_explanation",
        "visual_steps",
        "hashtags",
    )
    missing = [key for key in required if key not in article]
    if missing:
        raise ValueError(f"Gemini response is missing required fields: {', '.join(missing)}")
    if article["code_supported"] is not True:
        raise ValueError(
            "The requested topic cannot be supported with a meaningful code example; "
            "nothing was saved or pushed."
        )
    if not isinstance(article["sections"], list) or not article["sections"]:
        raise ValueError("Gemini returned no article sections.")
    if not isinstance(article["code_explanation"], str) or not article["code_explanation"].strip():
        raise ValueError("Gemini returned no explanation for its code example.")
    if not 3 <= len(article["visual_steps"]) <= 5:
        raise ValueError("Gemini must return between 3 and 5 visual steps.")
    if not re.search(r"\[S\d+\]", json.dumps(article)):
        raise ValueError("Generated content contains no source citation.")
    validate_python_example(article["python_code"])
    return article


def slugify(value):
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:70].rstrip("-") or "data-topic"


def render_gif(path, title, steps):
    width, height = 1000, 560
    bg = "#101827"
    accent = "#53d6c2"
    white = "#f4f7fb"
    muted = "#bac6d8"
    try:
        title_font = ImageFont.truetype("C:\\Windows\\Fonts\\arialbd.ttf", 34)
        label_font = ImageFont.truetype("C:\\Windows\\Fonts\\arialbd.ttf", 24)
        body_font = ImageFont.truetype("C:\\Windows\\Fonts\\arial.ttf", 20)
    except OSError:
        title_font = label_font = body_font = ImageFont.load_default()

    frames = []
    normalized_steps = steps[:5]
    for active_index in range(len(normalized_steps)):
        image = Image.new("RGB", (width, height), bg)
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((36, 34, width - 36, height - 34), radius=24, fill="#19263a")
        draw.text((64, 58), title[:52], font=title_font, fill=white)
        draw.text((64, 112), "A short visual walkthrough", font=body_font, fill=muted)

        top = 170
        box_height = min(66, (height - top - 48) // len(normalized_steps))
        for index, step in enumerate(normalized_steps):
            y = top + index * box_height
            active = index == active_index
            fill = "#214b5a" if active else "#202e43"
            draw.rounded_rectangle(
                (72, y, width - 72, y + box_height - 10),
                radius=14,
                fill=fill,
                outline=accent if active else "#34445d",
                width=3 if active else 1,
            )
            label = clean_text(str(step.get("label", "")))[:46]
            detail = clean_text(str(step.get("detail", "")))[:80]
            draw.ellipse((92, y + 15, 126, y + 49), fill=accent if active else "#42536c")
            draw.text((101, y + 21), str(index + 1), font=body_font, fill=bg if active else white)
            draw.text((146, y + 10), label, font=label_font, fill=white)
            draw.text((146, y + 38), detail, font=body_font, fill=muted)
        frames.append(image)

    frames[0].save(
        path,
        save_all=True,
        append_images=frames[1:] + list(reversed(frames[:-1])),
        duration=1100,
        loop=0,
        optimize=True,
    )


def write_markdown(path, article, sources, created, topic):
    lines = [
        f'# {article["title"].strip()}',
        "",
        f'> {article["subtitle"].strip()}',
        "",
        f"*Prepared {created.isoformat()} | Requested topic: {topic}*",
        "",
        article.get("topic_rationale", "").strip(),
        "",
    ]
    for section in article["sections"]:
        heading = clean_text(str(section.get("heading", "")))
        body = str(section.get("body", "")).strip()
        if heading:
            lines.extend([f"## {heading}", ""])
        lines.extend([body, ""])
    lines.extend(["## Sample Python", "", "```python", article["python_code"].rstrip(), "```", ""])
    lines.extend(["## What the sample demonstrates", "", article["code_explanation"].strip(), ""])
    lines.extend(["## Sources", ""])
    for index, source in enumerate(sources, start=1):
        lines.append(
            f'- [S{index}] [{source["title"]}]({source["url"]}) — '
            f'{source["feed"]}, {source["published"].date().isoformat()}'
        )
    lines.extend(["", " ".join(article["hashtags"]), ""])
    path.write_text("\n".join(lines), encoding="utf-8")


def write_docx(path, article, sources, created, topic):
    document = Document()
    section = document.sections[0]
    section.top_margin = Inches(0.7)
    section.bottom_margin = Inches(0.7)
    normal = document.styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGBColor(35, 45, 60)

    document.add_heading(article["title"].strip(), level=0)
    subtitle = document.add_paragraph()
    subtitle.style = "Subtitle"
    subtitle.add_run(article["subtitle"].strip())
    meta = document.add_paragraph(f"Prepared {created.isoformat()} | Requested topic: {topic}")
    meta.runs[0].italic = True
    document.add_heading("Why this topic now", level=1)
    document.add_paragraph(article.get("topic_rationale", "").strip())

    for item in article["sections"]:
        heading = clean_text(str(item.get("heading", "")))
        if heading:
            document.add_heading(heading, level=1)
        for paragraph in re.split(r"\n\s*\n", str(item.get("body", "")).strip()):
            if paragraph.strip():
                document.add_paragraph(paragraph.strip())

    document.add_heading("Sample Python", level=1)
    code = document.add_paragraph()
    run = code.add_run(article["python_code"].rstrip())
    run.font.name = "Consolas"
    run.font.size = Pt(8.5)
    document.add_paragraph(article["code_explanation"].strip())

    document.add_heading("Sources", level=1)
    for index, source in enumerate(sources, start=1):
        document.add_paragraph(
            f'[S{index}] {source["title"]} — {source["feed"]}, '
            f'{source["published"].date().isoformat()}\n{source["url"]}'
        )
    document.add_paragraph(" ".join(article["hashtags"]))
    document.save(path)


def git(root, *args, check=True):
    candidates = [
        os.environ.get("GIT_EXE", ""),
        r"C:\Program Files\Git\cmd\git.exe",
        "git",
    ]
    executable = next((candidate for candidate in candidates if candidate and (
        Path(candidate).is_file() if os.path.isabs(candidate) else True
    )), None)
    if executable is None:
        raise FileNotFoundError("Git was not found. Install Git for Windows.")
    result = subprocess.run(
        [executable, "-C", str(root), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if check and result.returncode:
        message = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"git {' '.join(args)} failed: {message}")
    return result


def ensure_publish_ready(root):
    top = git(root, "rev-parse", "--show-toplevel").stdout.strip()
    if Path(top).resolve() != root.resolve():
        raise RuntimeError(f"Expected repository root {root}, got {top}")
    status = git(root, "status", "--porcelain").stdout.strip()
    if status:
        raise RuntimeError(
            "Repository has uncommitted changes. Commit or stash them before publishing."
        )
    branch = git(root, "branch", "--show-current").stdout.strip()
    if not branch:
        raise RuntimeError("Could not determine the current Git branch.")
    return branch


def publish(root, package_dir, remote):
    branch = git(root, "branch", "--show-current").stdout.strip()
    if not branch:
        raise RuntimeError("Could not determine the current Git branch.")
    relative_package = package_dir.relative_to(root).as_posix()
    changed = git(root, "status", "--porcelain", "--untracked-files=all").stdout.splitlines()
    unexpected = [
        line for line in changed
        if not line[3:].replace("\\", "/").startswith(relative_package + "/")
    ]
    if unexpected:
        raise RuntimeError(
            "Repository has changes outside this generated topic folder. "
            "Commit or stash them before publishing."
        )
    git(root, "add", "--", relative_package)
    staged = git(root, "diff", "--cached", "--name-only").stdout.splitlines()
    if not staged or any(not item.startswith(relative_package + "/") for item in staged):
        raise RuntimeError("Refusing to commit files outside the generated topic folder.")
    git(root, "commit", "-m", f"Add weekly data topic: {package_dir.name}")
    git(root, "push", remote, branch)


def run(publish_changes=True, topic=None):
    requested_topic = resolve_topic(topic)
    config = load_config()
    root = ROOT.resolve()
    branch = ensure_publish_ready(root) if publish_changes else None
    sources, feed_errors = gather_sources(config)
    if feed_errors:
        for error in feed_errors:
            logging.warning("Feed not used: %s", error)
    article = call_gemini(config, sources, requested_topic)

    created = date.today()
    content_root = root / config.get("output_directory", "content")
    content_root.mkdir(parents=True, exist_ok=True)
    topic_dir = content_root / (created.isoformat() + "-" + slugify(article["title"]))
    if topic_dir.exists():
        raise FileExistsError(f"Today's topic package already exists: {topic_dir}")

    staging_dir = Path(tempfile.mkdtemp(prefix=".dailyfeed-", dir=content_root))
    try:
        (staging_dir / "example.py").write_text(
            article["python_code"].rstrip() + "\n", encoding="utf-8"
        )
        ast.parse((staging_dir / "example.py").read_text(encoding="utf-8"))
        write_markdown(staging_dir / "article.md", article, sources, created, requested_topic)
        write_docx(staging_dir / "article.docx", article, sources, created, requested_topic)
        render_gif(staging_dir / "explainer.gif", article["title"], article["visual_steps"])
        source_records = [
            {
                "id": f"S{index}",
                "feed": item["feed"],
                "title": item["title"],
                "url": item["url"],
                "published": item["published"].isoformat(),
                "summary": item["summary"],
            }
            for index, item in enumerate(sources, start=1)
        ]
        (staging_dir / "sources.json").write_text(
            json.dumps(source_records, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        staging_dir.replace(topic_dir)
    except Exception:
        shutil.rmtree(staging_dir)
        raise

    if publish_changes:
        publish(root, topic_dir, config.get("push_remote", "origin"))
        logging.info("Published %s on branch %s", topic_dir, branch)
        print(f"Generated and pushed: {topic_dir}")
        print(f"Branch: {branch}")
    else:
        logging.info("Generated local preview at %s; publishing skipped", topic_dir)
        print(f"Generated local preview (not pushed): {topic_dir}")


if __name__ == "__main__":
    try:
        parser = argparse.ArgumentParser(description="Generate a cited weekly data topic.")
        parser.add_argument(
            "--no-push",
            action="store_true",
            help="Generate the topic package locally without committing or pushing.",
        )
        parser.add_argument(
            "--topic",
            help="Use this topic instead of prompting or reading topic.txt.",
        )
        arguments = parser.parse_args()
        run(publish_changes=not arguments.no_push, topic=arguments.topic)
    except Exception as exc:
        logging.exception("DailyFeed run failed")
        print(f"DailyFeed failed: {exc}", file=sys.stderr)
        sys.exit(1)
