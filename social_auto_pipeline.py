#!/usr/bin/env python3
"""
your-name.AI Social Auto-Pipeline
================================
Generates LinkedIn + X post pairs from a topic/ICP/pillar input or from
the content calendar, then pushes drafts to Buffer Ideas for approval.

Usage:
  Single post:  python social_auto_pipeline.py --topic "60% response time cut" --icp PM --pillar auto_story
  From calendar: python social_auto_pipeline.py --batch --week 1
  Today's post:  python social_auto_pipeline.py --today
  Review queue:  python social_auto_pipeline.py --status

Outputs:
  - 05_APPROVAL_QUEUE/[DATE]/[DATE]_linkedin_draft.md
  - 05_APPROVAL_QUEUE/[DATE]/[DATE]_x_draft.md
  - 05_APPROVAL_QUEUE/[DATE]/STATUS.txt
  - (optional) Pushes to Buffer Ideas via API if BUFFER_TOKEN is set

Environment variables:
  ANTHROPIC_API_KEY  — required for generation
  BUFFER_TOKEN       — optional, enables Buffer Ideas push
  BUFFER_ORG_ID      — optional, your Buffer organization ID
"""

import os
import json
import argparse
import logging
import re
from datetime import datetime, date
from pathlib import Path

# ── Try importing Anthropic SDK ──────────────────────────────────────────────
try:
    import anthropic
    ANTHROPIC_AVAILABLE = True
except ImportError:
    ANTHROPIC_AVAILABLE = False
    print("⚠  anthropic package not installed. Run: pip install anthropic --break-system-packages")

# ── Try importing requests for Buffer API ────────────────────────────────────
try:
    import requests
    REQUESTS_AVAILABLE = True
except ImportError:
    REQUESTS_AVAILABLE = False

# ── Paths ─────────────────────────────────────────────────────────────────────
BASE = Path(__file__).parent.parent  # AGI BUSINESS/CONTENT ENGINE/
APPROVAL_QUEUE = BASE / "05_APPROVAL_QUEUE"
SCRIPTS_DIR    = BASE / "02_SCRIPTS"
CALENDAR_PATH  = BASE.parent / "your-name_AI_CONTENT_CALENDAR.md"
LOG_PATH       = BASE / "SCRIPTS" / "social_pipeline.log"

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_PATH, mode="a"),
    ],
)
log = logging.getLogger("social_pipeline")

# ─────────────────────────────────────────────────────────────────────────────
# BRAND CONSTANTS
# ─────────────────────────────────────────────────────────────────────────────

BRAND_CONTEXT = """
BRAND: your-name.ai — "Automate Smarter. Scale Faster."
AUTHOR PERSONA: your-name — AI Business Architect. Property & finance business owner.
Sold a property management company, now helps PMs, Mortgage Brokers, and RE Syndicators
automate operations and grow without hiring.

STYLE: Direct. Story-first. Outcome-obsessed. Short sentences. First person. No jargon.
Sounds like a smart operator talking to a peer — not a consultant, not a marketer.

TONE MARKERS:
- Real numbers. No vague claims. No "significantly" or "greatly".
- Specific time + place in openings ("It was a Tuesday.")
- No corporate language. No buzzwords.
- Quiet confidence. No hype. No exclamation marks.
- Outcome first, explanation second.

JARGON BLACKLIST — NEVER USE:
leverage, synthesize, cognitive overhead, front-load, operational efficiency,
seamlessly, streamline, structured brief, systematically, robust, utilize, implement,
game-changer, paradigm, cutting-edge, empower, innovative, holistic, transformative,
unlock, harness, pivot, scalable solution, value proposition, synergy, ecosystem.

ICP PROFILES:
- PM  = Property Management Owner | 35-55, 5-50 employees, $500K-$5M revenue
         Pain: maintenance tickets, tenant churn, late-night calls, manual processes
         Numbers that land: response time (hours→minutes), churn %, cost per ticket

- MB  = Mortgage Broker | 30-50, 1-20 LOs, $300K-$3M revenue
         Pain: lead follow-up speed, compliance docs, rate-lock windows, pipeline chaos
         Numbers that land: days to close, pull-through rate, lead-to-app conversion %

- SY  = Real Estate Syndicator/Operator | GP, $2M-$100M+ AUM
         Pain: LP communication, deal sourcing volume, underwriting speed
         Numbers that land: deals underwritten/week, LP response rate, raise timeline

- All = Universal — lead with outcome (time saved, revenue added, headcount avoided)
        Keep it finance/real-estate adjacent. Real numbers. Universal pain.
"""

LINKEDIN_FORMULA = """
your-name POST FORMULA — follow this EXACTLY:

HOOK      → 1-2 lines. Opens with: a specific number, a time/day, a blunt outcome,
             or a named moment. NO questions. NO vague claims. Forces the read.
             Example: "We cut 3 hours of daily admin down to 11 minutes. No new hires."

BRIDGE    → 1 sentence only. What was happening or why this matters.
             Example: "Here's the system — and why most operators are still doing it manually."

REAL THING → 3-5 short paragraphs. Story mode. NO bullets. NO lists. NO sub-headers.
              Tell the WHAT and HOW. Real numbers throughout. Each paragraph: 2-4 sentences.
              Use white space — short paragraphs read faster.

LANDING   → 1 final sentence. Quiet reframe. No CTA. No emoji. No question.
             Example: "The tool isn't the work. Knowing what to stop doing first is."

POST LENGTH: 150-300 words total.
FORMAT: Plain text. No markdown. No asterisks. No bullet symbols.
        Line breaks between sections.
"""

X_FORMULA = """
X/TWITTER POST RULES:

Single tweet (≤280 chars):
- Take the sharpest line from the LinkedIn post — hook or landing.
- Add 1 specific number if space allows.
- No hashtags in body. No emojis unless story calls for one.

Short thread (4-6 tweets, use when story needs steps):
- Tweet 1: Hook. The outcome or blunt moment. No "thread:" language.
- Tweet 2: Setup — what was broken before.
- Tweet 3: What was built / the method.
- Tweet 4: The result with specific numbers.
- Tweet 5: The reframe / takeaway.
- Tweet 6 (optional): Soft CTA — "Reply X if you want the breakdown" or "Save this."

Thread rules:
- No hashtags on tweets 1-4. Max 1 tag on final tweet if CTA.
- No links except in final tweet.
- Each tweet must work standalone.
- Format each as: "Tweet 1/" then the text.
"""

# ─────────────────────────────────────────────────────────────────────────────
# GENERATION
# ─────────────────────────────────────────────────────────────────────────────

def generate_linkedin_post(topic: str, icp: str, pillar: str,
                            hook_seed: str = "", client=None) -> str:
    """Generate a LinkedIn post using your-name Post Formula via Claude API."""
    if not ANTHROPIC_AVAILABLE or client is None:
        return _fallback_template("linkedin", topic, icp, pillar)

    pillar_notes = {
        "auto_story":      "Frame as: I built this → here's what happened. Include the before state (broken manual process) and the after state (automated result).",
        "roi_case_study":  "Frame as: Client or internal result. Lead with the number. Break down the 3-5 steps that got there. End with the takeaway.",
        "contrarian":      "Frame as: everyone believes X. Here's why that's costing them [specific outcome]. Your take should be grounded in a real observation, not pure opinion.",
        "behind_build":    "Frame as: what we actually built this week. Specific tool, specific decision, specific result. Behind-the-scenes — no polished PR voice.",
        "tool_review":     "Frame as: I tested [tool] for 30 days. Here's the honest breakdown — what works, what doesn't, and who it's actually for.",
    }
    pillar_note = pillar_notes.get(pillar, "")

    hook_note = f"\nHOOK SEED (use this to anchor the opening):\n{hook_seed}" if hook_seed else ""

    prompt = f"""You are writing a LinkedIn post for your-name — AI Business Architect.

{BRAND_CONTEXT}

{LINKEDIN_FORMULA}

CONTENT BRIEF:
- Topic: {topic}
- Target ICP: {icp} (see ICP profiles above — use their language, pain points, and numbers)
- Pillar: {pillar}
- Pillar direction: {pillar_note}
{hook_note}

Write ONLY the post body. No title. No metadata. No instructions.
Start directly with the HOOK line. End with the LANDING sentence.
Plain text only. No markdown formatting symbols."""

    try:
        message = client.messages.create(
            model="claude-opus-4-5-20251101",
            max_tokens=800,
            messages=[{"role": "user", "content": prompt}]
        )
        return message.content[0].text.strip()
    except Exception as e:
        log.error(f"Claude API error (LinkedIn): {e}")
        return _fallback_template("linkedin", topic, icp, pillar)


def generate_x_post(linkedin_post: str, topic: str, icp: str, client=None) -> dict:
    """Generate X/Twitter post (single or thread) by distilling the LinkedIn post."""
    if not ANTHROPIC_AVAILABLE or client is None:
        return {"format": "single", "content": f"[X post for: {topic}]"}

    prompt = f"""You are writing an X/Twitter post for your-name — AI Business Architect.

{BRAND_CONTEXT}

{X_FORMULA}

SOURCE (LinkedIn post to distil from):
---
{linkedin_post}
---

TASK:
Decide whether a single tweet or short thread (4-6 tweets) serves this story better.
- If the sharpest line can stand alone under 280 chars → write a single tweet.
- If the story needs 3-4 steps to land → write a short thread.

Return your response in this exact format:

FORMAT: [Single Tweet / Short Thread]

CONTENT:
[post content — if thread, each tweet on its own line starting with "Tweet N/"]"""

    try:
        message = client.messages.create(
            model="claude-opus-4-5-20251101",
            max_tokens=400,
            messages=[{"role": "user", "content": prompt}]
        )
        raw = message.content[0].text.strip()
        fmt_match = re.search(r"FORMAT:\s*(.+)", raw)
        content_match = re.search(r"CONTENT:\s*([\s\S]+)", raw)
        fmt = fmt_match.group(1).strip() if fmt_match else "Single Tweet"
        content = content_match.group(1).strip() if content_match else raw
        return {"format": fmt, "content": content}
    except Exception as e:
        log.error(f"Claude API error (X post): {e}")
        return {"format": "single", "content": f"[X post for: {topic}]"}


def _fallback_template(post_type: str, topic: str, icp: str, pillar: str) -> str:
    """Return a placeholder template when Claude API is unavailable."""
    if post_type == "linkedin":
        return (
            f"[LINKEDIN DRAFT — NEEDS GENERATION]\n\n"
            f"Topic: {topic}\nICP: {icp}\nPillar: {pillar}\n\n"
            f"HOOK: [Specific result or moment — 1-2 lines]\n\n"
            f"BRIDGE: [One sentence — why this matters]\n\n"
            f"[3-5 paragraphs — story mode, no bullets, real numbers]\n\n"
            f"[Landing line — quiet reframe, no CTA]"
        )
    return f"[X POST — NEEDS GENERATION]\n\nTopic: {topic}\nICP: {icp}"

# ─────────────────────────────────────────────────────────────────────────────
# FILE OPERATIONS
# ─────────────────────────────────────────────────────────────────────────────

def save_to_approval_queue(post_date: str, topic: str, icp: str, pillar: str,
                            linkedin_post: str, x_post: dict) -> Path:
    """Save draft posts to 05_APPROVAL_QUEUE/[DATE]/ folder."""
    queue_dir = APPROVAL_QUEUE / post_date
    queue_dir.mkdir(parents=True, exist_ok=True)

    # ── LinkedIn draft ────────────────────────────────────────────────────────
    linkedin_file = queue_dir / f"{post_date}_linkedin_draft.md"
    word_count = len(linkedin_post.split())
    linkedin_file.write_text(
        f"# 💼 LinkedIn Draft — {topic}\n"
        f"**Date:** {post_date}\n"
        f"**ICP:** {icp}\n"
        f"**Pillar:** {pillar}\n"
        f"**Status:** ⬜ Pending Buffer Approval\n\n"
        f"---\n\n"
        f"{linkedin_post}\n\n"
        f"---\n\n"
        f"## Metadata\n"
        f"- Word count: {word_count}\n"
        f"- CTA: none (your-name Post Formula — no CTA in post body)\n"
        f"- Link placement: first comment after publish\n"
        f"- Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n",
        encoding="utf-8"
    )

    # ── X draft ───────────────────────────────────────────────────────────────
    x_file = queue_dir / f"{post_date}_x_draft.md"
    x_file.write_text(
        f"# 🐦 X Draft — {topic}\n"
        f"**Date:** {post_date}\n"
        f"**Format:** {x_post['format']}\n"
        f"**Status:** ⬜ Pending Buffer Approval\n\n"
        f"---\n\n"
        f"{x_post['content']}\n\n"
        f"---\n\n"
        f"## Notes\n"
        f"- No hashtags on hook tweet\n"
        f"- Links in final tweet only\n"
        f"- Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n",
        encoding="utf-8"
    )

    # ── STATUS.txt ─────────────────────────────────────────────────────────────
    status_file = queue_dir / "STATUS.txt"
    status_file.write_text(
        f"DATE: {post_date}\n"
        f"TOPIC: {topic}\n"
        f"ICP: {icp}\n"
        f"PILLAR: {pillar}\n\n"
        f"LINKEDIN_POST: ⬜ Pending Buffer Approval\n"
        f"X_POST: ⬜ Pending Buffer Approval\n\n"
        f"BUFFER_LINKEDIN_IDEA_ID: [to be filled after push]\n"
        f"BUFFER_X_IDEA_ID: [to be filled after push]\n\n"
        f"GENERATED: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
        f"STATUS: AWAITING APPROVAL\n",
        encoding="utf-8"
    )

    log.info(f"Saved to {queue_dir}")
    return queue_dir


def update_status(queue_dir: Path, linkedin_id: str = "", x_id: str = ""):
    """Update STATUS.txt with Buffer idea IDs after push."""
    status_file = queue_dir / "STATUS.txt"
    if not status_file.exists():
        return
    content = status_file.read_text(encoding="utf-8")
    if linkedin_id:
        content = content.replace(
            "BUFFER_LINKEDIN_IDEA_ID: [to be filled after push]",
            f"BUFFER_LINKEDIN_IDEA_ID: {linkedin_id}"
        )
        content = content.replace(
            "LINKEDIN_POST: ⬜ Pending Buffer Approval",
            "LINKEDIN_POST: ✅ In Buffer Ideas — Awaiting Approval"
        )
    if x_id:
        content = content.replace(
            "BUFFER_X_IDEA_ID: [to be filled after push]",
            f"BUFFER_X_IDEA_ID: {x_id}"
        )
        content = content.replace(
            "X_POST: ⬜ Pending Buffer Approval",
            "X_POST: ✅ In Buffer Ideas — Awaiting Approval"
        )
    if linkedin_id or x_id:
        content = content.replace(
            "STATUS: AWAITING APPROVAL",
            "STATUS: IN BUFFER IDEAS — AWAITING USER APPROVAL"
        )
    status_file.write_text(content, encoding="utf-8")

# ─────────────────────────────────────────────────────────────────────────────
# BUFFER API
# ─────────────────────────────────────────────────────────────────────────────

def push_to_buffer_ideas(title: str, text: str, note: str = "",
                          token: str = "", org_id: str = "") -> dict:
    """
    Push a post to Buffer Ideas via the Buffer API.

    Buffer's Ideas API endpoint (v1):
      POST https://api.bufferapp.com/1/ideas/create.json

    Returns dict with 'success', 'id', and 'error' keys.
    Falls back gracefully if Buffer token not configured.
    """
    if not token or not REQUESTS_AVAILABLE:
        log.warning("Buffer push skipped — BUFFER_TOKEN not set or requests not installed.")
        return {"success": False, "id": None, "error": "No token / requests unavailable"}

    # Buffer's Ideas API (confirm endpoint in Buffer docs for your plan)
    url = "https://api.bufferapp.com/1/ideas/create.json"
    payload = {
        "access_token": token,
        "text": text,
    }
    if org_id:
        payload["organization_id"] = org_id

    try:
        response = requests.post(url, data=payload, timeout=10)
        data = response.json()
        if response.status_code == 200 and data.get("success"):
            idea_id = data.get("id", "unknown")
            log.info(f"Buffer Idea created: {idea_id} — {title}")
            return {"success": True, "id": idea_id, "error": None}
        else:
            error = data.get("message", str(data))
            log.error(f"Buffer API error: {error}")
            return {"success": False, "id": None, "error": error}
    except Exception as e:
        log.error(f"Buffer request failed: {e}")
        return {"success": False, "id": None, "error": str(e)}

# ─────────────────────────────────────────────────────────────────────────────
# CALENDAR READER
# ─────────────────────────────────────────────────────────────────────────────

WEEKDAY_MAP = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4,
    "mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4,
}

ICP_PILLARS_W1 = [
    ("How I automated maintenance triage and cut response time 60%", "PM", "auto_story"),
    ("The mortgage broker who closed 4 loans from a single AI workflow", "MB", "roi_case_study"),
    ("AI won't take your job. The broker who ignores it will take your clients.", "All", "contrarian"),
    ("We built a full LP update system in one afternoon", "SY", "behind_build"),
    ("Honest review: 30 days using AI for property management follow-up", "MB", "tool_review"),
]
ICP_PILLARS_W2 = [
    ("How I got my weekends back without hiring anyone", "PM", "auto_story"),
    ("The syndicator running a $12M fund with one VA and three AI tools", "SY", "roi_case_study"),
    ("Stop optimising for leads. Optimise for time.", "All", "contrarian"),
    ("What I built this week — and why I almost didn't ship it", "PM", "behind_build"),
    ("I tested 5 AI tools for mortgage pipeline management. Here's what actually works.", "MB", "auto_story"),
]
ICP_PILLARS_W3 = [
    ("From $0 to $180K in new revenue. No new hires. Here's the build.", "PM", "roi_case_study"),
    ("We underwrote 14 deals in 8 days. Here's the AI stack.", "SY", "roi_case_study"),
    ("The cheapest growth strategy no one in property management talks about.", "All", "contrarian"),
    ("The AI tool I use every day that costs $20 and saves 6 hours a week.", "All", "tool_review"),
    ("The system behind our mortgage broker's 30% conversion lift.", "MB", "behind_build"),
]
ICP_PILLARS_W4 = [
    ("I surveyed 187 property managers. Here's what they got wrong about AI.", "All", "contrarian"),
    ("The newsletter that built our pipeline — without a single paid ad.", "All", "auto_story"),
    ("LP communication was killing deal flow. We fixed it in two hours.", "SY", "roi_case_study"),
    ("Two years building in AI. What I know now that I wish I'd known then.", "All", "behind_build"),
    ("The last AI post I'll write this month. Make it count.", "All", "auto_story"),
]

WEEK_DATA = {1: ICP_PILLARS_W1, 2: ICP_PILLARS_W2, 3: ICP_PILLARS_W3, 4: ICP_PILLARS_W4}


def get_calendar_posts(week: int) -> list[dict]:
    """Return post definitions for a given week from the embedded calendar."""
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    data = WEEK_DATA.get(week, ICP_PILLARS_W1)
    posts = []
    for i, (topic, icp, pillar) in enumerate(data):
        posts.append({
            "day": days[i],
            "topic": topic,
            "icp": icp,
            "pillar": pillar,
            "hook_seed": "",
        })
    return posts

# ─────────────────────────────────────────────────────────────────────────────
# STATUS VIEWER
# ─────────────────────────────────────────────────────────────────────────────

def show_status():
    """Print status of all items in the approval queue."""
    if not APPROVAL_QUEUE.exists():
        print("📭 Approval queue is empty.")
        return

    entries = sorted(APPROVAL_QUEUE.iterdir(), reverse=True)
    if not entries:
        print("📭 Approval queue is empty.")
        return

    print("\n📋 APPROVAL QUEUE STATUS")
    print("━" * 60)
    for entry in entries:
        if entry.is_dir():
            status_file = entry / "STATUS.txt"
            if status_file.exists():
                content = status_file.read_text(encoding="utf-8")
                date_line = next((l for l in content.splitlines() if l.startswith("DATE:")), "")
                topic_line = next((l for l in content.splitlines() if l.startswith("TOPIC:")), "")
                status_line = next((l for l in content.splitlines() if l.startswith("STATUS:")), "")
                li_line = next((l for l in content.splitlines() if l.startswith("LINKEDIN_POST:")), "")
                x_line = next((l for l in content.splitlines() if l.startswith("X_POST:")), "")
                print(f"\n{date_line}  {topic_line}")
                print(f"  {li_line}")
                print(f"  {x_line}")
                print(f"  {status_line}")
    print("━" * 60)

# ─────────────────────────────────────────────────────────────────────────────
# MAIN PIPELINE
# ─────────────────────────────────────────────────────────────────────────────

def run_single_post(topic: str, icp: str, pillar: str, hook_seed: str,
                     post_date: str, client=None,
                     buffer_token: str = "", buffer_org: str = "",
                     dry_run: bool = False):
    """Run the full pipeline for a single post pair."""
    print(f"\n🚀 Generating post for: {topic}")
    print(f"   ICP: {icp} | Pillar: {pillar}")

    # Generate
    linkedin = generate_linkedin_post(topic, icp, pillar, hook_seed, client)
    x_post   = generate_x_post(linkedin, topic, icp, client)

    # Preview
    print("\n" + "━" * 60)
    print(f"💼 LINKEDIN POST ({len(linkedin.split())} words)")
    print("━" * 60)
    print(linkedin)
    print("\n" + "━" * 60)
    print(f"🐦 X POST — {x_post['format']}")
    print("━" * 60)
    print(x_post["content"])
    print("━" * 60)

    if dry_run:
        print("\n✅ DRY RUN — posts not saved or pushed.")
        return

    # Save
    queue_dir = save_to_approval_queue(post_date, topic, icp, pillar, linkedin, x_post)

    # Push to Buffer
    li_result = push_to_buffer_ideas(
        title=f"{topic} — LinkedIn — {post_date}",
        text=linkedin,
        note=f"ICP: {icp} | Pillar: {pillar} | Add YouTube link as first comment after publish.",
        token=buffer_token,
        org_id=buffer_org,
    )
    x_result = push_to_buffer_ideas(
        title=f"{topic} — X — {post_date}",
        text=x_post["content"],
        note=f"ICP: {icp} | Format: {x_post['format']} | No hashtags on hook tweet.",
        token=buffer_token,
        org_id=buffer_org,
    )
    update_status(queue_dir,
                  linkedin_id=li_result.get("id") or "",
                  x_id=x_result.get("id") or "")

    # Report
    print(f"\n✅ Saved: {queue_dir}")
    if li_result["success"]:
        print(f"   Buffer LinkedIn Idea ID: {li_result['id']}")
    if x_result["success"]:
        print(f"   Buffer X Idea ID: {x_result['id']}")
    if not li_result["success"] and not x_result["success"]:
        print("   ℹ️  Buffer push skipped — review manually in 05_APPROVAL_QUEUE/")

    print(f"\nNEXT: Review in Buffer Ideas → approve → say 'schedule it' to run 07_auto-publisher")


def run_batch(week: int, client=None, buffer_token: str = "",
               buffer_org: str = "", dry_run: bool = False):
    """Generate posts for all 5 days in a given week."""
    posts = get_calendar_posts(week)
    today = date.today()
    week_themes = {1: "Systems Week", 2: "Time Freedom Week", 3: "Money Week", 4: "Audience Building Week"}
    print(f"\n📦 BATCH MODE — Week {week}: {week_themes.get(week, '')}")
    print(f"   Generating {len(posts)} post pairs...\n")

    results = []
    for i, post in enumerate(posts):
        post_date = today.strftime(f"%Y-%m-{today.day + i:02d}")  # approximate dates
        post_date = today.strftime("%Y-%m-%d")  # use today for all in dry run
        run_single_post(
            topic=post["topic"],
            icp=post["icp"],
            pillar=post["pillar"],
            hook_seed=post.get("hook_seed", ""),
            post_date=f"{today.strftime('%Y-%m')}-W{week}-{post['day'][:3].upper()}",
            client=client,
            buffer_token=buffer_token,
            buffer_org=buffer_org,
            dry_run=dry_run,
        )
        results.append(post)

    print(f"\n📦 BATCH COMPLETE — Week {week}")
    print("━" * 60)
    for r in results:
        print(f"  {r['day']}: {r['topic'][:55]}... [{r['icp']}]")
    print("━" * 60)
    print(f"\n✅ {len(results)} post pairs generated")
    print("   Review in Buffer Ideas → approve individually → schedule with 07_auto-publisher")


def run_today(client=None, buffer_token: str = "", buffer_org: str = "", dry_run: bool = False):
    """Generate today's post based on day of week and current calendar week."""
    today = date.today()
    weekday = today.weekday()  # 0=Mon, 6=Sun

    if weekday > 4:
        print("ℹ️  Today is a weekend — no posting schedule. Run --batch to generate a full week.")
        return

    # Determine calendar week (cycle 1-4)
    week_num = ((today.isocalendar()[1] - 1) % 4) + 1
    posts = get_calendar_posts(week_num)
    post = posts[weekday]

    print(f"📅 Today is {today.strftime('%A, %Y-%m-%d')} — Calendar Week {week_num}")
    run_single_post(
        topic=post["topic"],
        icp=post["icp"],
        pillar=post["pillar"],
        hook_seed=post.get("hook_seed", ""),
        post_date=today.strftime("%Y-%m-%d"),
        client=client,
        buffer_token=buffer_token,
        buffer_org=buffer_org,
        dry_run=dry_run,
    )

# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────

PILLAR_CHOICES = ["auto_story", "roi_case_study", "contrarian", "behind_build", "tool_review"]
ICP_CHOICES    = ["PM", "MB", "SY", "All"]

def main():
    parser = argparse.ArgumentParser(
        description="your-name.AI Social Auto-Pipeline — Generate LinkedIn + X posts → Buffer Ideas",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python social_auto_pipeline.py --today
  python social_auto_pipeline.py --topic "We cut response time 60%" --icp PM --pillar auto_story
  python social_auto_pipeline.py --batch --week 1
  python social_auto_pipeline.py --status
  python social_auto_pipeline.py --today --dry-run
        """
    )

    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--today",  action="store_true", help="Generate today's post from calendar")
    mode.add_argument("--batch",  action="store_true", help="Generate all posts for a week")
    mode.add_argument("--topic",  type=str,            help="Generate a single post for this topic")
    mode.add_argument("--status", action="store_true", help="Show approval queue status")

    parser.add_argument("--icp",       choices=ICP_CHOICES,    default="All",        help="Target ICP (default: All)")
    parser.add_argument("--pillar",    choices=PILLAR_CHOICES,  default="auto_story", help="Content pillar")
    parser.add_argument("--hook-seed", type=str, default="",   help="Optional hook anchor (specific moment or stat)")
    parser.add_argument("--week",      type=int, default=1,    choices=[1,2,3,4],    help="Calendar week for batch mode (default: 1)")
    parser.add_argument("--date",      type=str, default="",   help="Post date override YYYY-MM-DD (default: today)")
    parser.add_argument("--dry-run",   action="store_true",    help="Generate + preview only, do not save or push")

    args = parser.parse_args()

    # ── Status check ──────────────────────────────────────────────────────────
    if args.status:
        show_status()
        return

    # ── API clients ───────────────────────────────────────────────────────────
    api_key      = os.getenv("ANTHROPIC_API_KEY", "")
    buffer_token = os.getenv("BUFFER_TOKEN", "")
    buffer_org   = os.getenv("BUFFER_ORG_ID", "")

    client = None
    if ANTHROPIC_AVAILABLE and api_key:
        client = anthropic.Anthropic(api_key=api_key)
        log.info("Claude API connected ✅")
    else:
        log.warning("ANTHROPIC_API_KEY not set — using fallback templates")

    if buffer_token:
        log.info("Buffer token found — will push to Buffer Ideas ✅")
    else:
        log.info("BUFFER_TOKEN not set — posts will be saved locally only")

    post_date = args.date if args.date else date.today().strftime("%Y-%m-%d")

    # ── Run selected mode ─────────────────────────────────────────────────────
    if args.today:
        run_today(client=client, buffer_token=buffer_token, buffer_org=buffer_org, dry_run=args.dry_run)

    elif args.batch:
        run_batch(week=args.week, client=client, buffer_token=buffer_token,
                  buffer_org=buffer_org, dry_run=args.dry_run)

    elif args.topic:
        run_single_post(
            topic=args.topic,
            icp=args.icp,
            pillar=args.pillar,
            hook_seed=args.hook_seed,
            post_date=post_date,
            client=client,
            buffer_token=buffer_token,
            buffer_org=buffer_org,
            dry_run=args.dry_run,
        )


if __name__ == "__main__":
    main()
