# AI Social Content Engine

A strict, brand-first social media auto-publisher built by [Your Name]. Unlike generic AI writers, this pipeline enforces a rigid posting formula (story-first, real numbers, no jargon) using Claude.

## What it does:
1. **Reads Your Calendar:** Uses an embedded 4-week rotating content calendar targeting specific ICPs (Ideal Customer Profiles).
2. **Generates Posts:** Uses Claude Opus to write native, high-performing LinkedIn posts and X/Twitter threads simultaneously.
3. **Buffer Integration:** Automatically pushes the generated drafts directly into Buffer Ideas for your final approval.
4. **Local Queue:** Saves Markdown versions locally in a clean, dated approval queue.

## Setup
- `pip install anthropic requests`
- Set your `ANTHROPIC_API_KEY`
- (Optional) Set your `BUFFER_TOKEN` and `BUFFER_ORG_ID` to enable Buffer Push.

## Usage
- Run today's post: `python social_auto_pipeline.py --today`
- Generate a batch for the week: `python social_auto_pipeline.py --batch --week 1`
