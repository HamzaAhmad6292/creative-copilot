# Submission and recording checklist

The supplied assignment asks for code, README, an optional deployment URL, a recording of up to five minutes, and the candidate's latest joining date. Those personal/submission actions are separate from implementing the local app.

## Five-minute recording outline

1. Briefly explain the two evidence sources and the Python/LangGraph architecture.
2. Upload `samples/brand-guide.txt`, wait for Ready, and open a source excerpt after asking for the main rules.
3. Ask for the five highest-ROAS ads last month, then the lowest CPP among those five. Mention the fixed reference date.
4. Ask whether the five highest-CTR hooks follow the guide; show specific rule citations. Ask about discounts to show abstention.
5. Open a trace, inspect plan/tool/LLM spans, token usage, latency and cost. Explain one trade-off and one limitation.

Start with live Gemini configured and run `python scripts/check_provider.py` using the virtualenv beforehand. Do not display `.env`, API key pages or shell history containing credentials. Demo mode must be clearly identified if used.

## Handoff

- Run `python scripts/start.py --check`, then the live evaluation separately.
- Review `docs/VERIFICATION.md` and the current evaluation reports.
- Provide a public Git repository or a source ZIP excluding `.env`, `.venv`, node_modules, runtime data, traces and credentials.
- Include the recording link and your own joining date/notice period in the reply to the original email.
- Check the original receipt time yourself; the assignment's deadline is measured from that email. The repository alone does not establish that time.
- Repository: https://github.com/HamzaAhmad6292/creative-copilot. Email submission and live hosting are separate steps.
