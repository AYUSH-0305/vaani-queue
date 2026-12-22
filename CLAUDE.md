# Working rules

## Autonomy
- I'm asleep. Work end to end without waiting for me. When a choice is open, pick the simplest
  sound option and record it in DECISIONS.md (choice, alternatives, reason).
- If this folder already has work in it, read it and PROGRESS.md first, then continue. Don't restart.
- Keep PROGRESS.md current: done, next, blocked. A new session must be able to resume from it.
- If something needs me (key, login, device), log it under "Needs Ayushman", skip it, carry on.

## Engineering
- Plan first in PLAN.md: scope, architecture, data model, milestones, what is out of scope.
- Build a thin working slice end to end, then widen it. Every milestone must run.
- Check current library docs before using an API. Pin dependencies.
- Types everywhere, linting and formatting on, small modules, clear names. No dead code, no
  placeholder features, no "TODO: implement". Comments explain why, not what.
- Test behaviour and failure paths. Never weaken or skip a test to make it pass.
- Use the skills, subagents and MCP servers available when they fit: frontend-design for any UI,
  a code review pass before finishing, browser or screenshot tools to look at the UI.

## Honesty (hard rule)
- Never invent or estimate a number. Every metric in the docs comes from a command in this repo,
  with raw output saved under results/. If it wasn't run, write "not measured".
- List real limitations in the README.

## Cost and safety
- Total cost is Rs 0. No paid services, cards or upgrades.
- Secrets only in .env (gitignored), with a .env.example. Scan for secrets before every push.
- Work only inside this folder. Never delete files outside it.

## Design
- Before any UI code, write DESIGN.md: who uses it, the one job of each screen, colour tokens,
  type scale, spacing, and one distinctive idea that comes from the subject.
- Avoid the generic AI look: purple gradients, glassmorphism, emoji icons, identical card grids,
  oversized rounded corners, vague marketing copy.
- Design loading, empty, error and long-content states. Meet WCAG AA contrast, support keyboard
  use and visible focus, respect reduced motion.
- Screenshot every screen at mobile and desktop sizes, critique it, fix it, screenshot again.

## Git
- Small logical commits with clear messages. Real dates only. Use my GitHub no-reply email.
- Create a public GitHub repo with `gh`, push at each milestone, and get CI green.

## Finish with these files
- README.md: what it is, screenshot, architecture diagram (Mermaid), quick start, results, limits.
- LEARN.md: teach me this project from zero. Plain-language overview, a walk through one request,
  every important file, the 5 hardest decisions, and 20 interview questions with answers.
- RESUME_FACTS.md: each claim I can make, its exact number, the command that proves it, and the
  file it lives in. Add a "do not claim" list.

## Definition of done
A fresh clone works using only the README, all tests pass, CI is green, screenshots are current,
and the three files above are complete.