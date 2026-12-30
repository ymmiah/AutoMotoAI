"""Command line for Mewlith v5 "Agent".

    python -m mewlith                 # interactive AGENT chat (tools + approvals)
    python -m mewlith --plain         # v4-style plain chat (no tools)
    python -m mewlith do "goal"       # one-shot agent task
    python -m mewlith serve           # web UI + API + routines on http://127.0.0.1:8765
    python -m mewlith routines add NAME --every 1h --prompt "..."   (or --cron "0 8 * * 1-5")
    python -m mewlith routines list | remove NAME | run NAME
    python -m mewlith memory [list | add "fact" | forget ID]
    python -m mewlith skills | tools | apps
    python -m mewlith mcp [catalog | enable ID | disable ID]
    python -m mewlith open            # open the running web UI with a fresh one-time sign-in link
    python -m mewlith --workspace ~/code/proj do "fix the failing test"   (folder must be in allowed roots)
    python -m mewlith status          # which AIs are configured + vision matrix
    python -m mewlith ask "question" [--image shot.png] [--prefer groq]
    python -m mewlith recommend "read this receipt"
"""

from __future__ import annotations

import argparse
import base64
import mimetypes
import sys
import time
from pathlib import Path

from mewlith import __version__, brand, config


def _console():
    try:
        from rich.console import Console

        return Console()
    except ImportError:  # pragma: no cover
        return None


def _print(console, text: str, style: str | None = None) -> None:
    if console:
        console.print(text, style=style, highlight=False, markup=False)
    else:
        print(text)


def _image_part(path: str) -> dict:
    p = Path(path).expanduser()
    mime = mimetypes.guess_type(p.name)[0] or "image/png"
    data = base64.b64encode(p.read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}}


def cmd_status(_args) -> int:
    from mewlith.router import status

    console = _console()
    st = status()
    if console:
        from rich.table import Table

        t = Table(title=f"{brand.name()} v{__version__} — mode: {st['mode']}")
        for col in ("Provider", "Key", "Vision", "Free", "Text model", "Vision model"):
            t.add_column(col)
        from mewlith import keyless

        for p in st["providers"]:
            # Anonymous public providers deliberately have no environment key.
            # They are not configured until explicit consent is given; never
            # index an empty key list or imply they can be used without consent.
            if p.get("configured"):
                key_state = "✅"
            elif p.get("local"):
                key_state = "— local, off"
            elif keyless.is_keyless(p.get("id")) or p.get("id") == keyless.AUTO_ID:
                key_state = "— consent required"
            elif p.get("env_keys"):
                key_state = f"— {p['env_keys'][0]}"
            else:
                key_state = "— not ready"
            t.add_row(p["label"], key_state,
                      "👁 yes" if p["supports_vision"] else "no", "yes" if p["free_tier"] else "paid",
                      p["text_model"], p["vision_model"] or "—")
        console.print(t)
    else:
        for p in st["providers"]:
            print(p["id"], p["configured"], p["supports_vision"], p["text_model"])
    from mewlith import home

    files = ", ".join(config.LOADED_ENV_FILES) or "none (only environment variables)"
    print(f"Settings read from: {files}\nData folder: {home.base()}", flush=True)  # plain print: paths never wrap
    if not any(p["configured"] for p in st["providers"]):
        _print(console, f"No keys yet: set e.g. NVIDIA_API_KEY as an environment variable or put it in "
                        f"{config._data_env_file()} (or a .env in this folder). See docs/INSTALL.md.", "yellow")
        return 1
    return 0


def cmd_doctor(args) -> int:
    """Send a 1-token request to every model Mewlith may use with your keys; list what answers."""
    from mewlith import doctor

    console = _console()
    _print(console, "Testing your keys: one tiny (1-token) request per model...", "dim")
    rep = doctor.run(only=args.provider)
    if not rep["configured"]:
        _print(console, "No provider keys found - nothing to test. See docs/START.md.", "yellow")
        return 1
    icons = {"ok": "✅ answers", "busy": "⏳ rate-limited (works)", "missing": "✗ 404 not available",
             "key": "✗ key rejected", "error": "✗ error"}
    for p in rep["providers"]:
        if console:
            from rich.table import Table

            t = Table(title=f"{p['label']} - key {'OK' if p['key_ok'] else 'REJECTED' if p['key_ok'] is False else '?'}")
            for col in ("Model", "Used for", "Result", "ms"):
                t.add_column(col)
            for r in p["models"]:
                res = icons.get(r["state"], r["state"]) + (f" ({r['status']})" if r["status"] and not r["ok"] else "")
                t.add_row(r["model"], ", ".join(r["roles"]), res, str(r["ms"]))
            console.print(t)
        else:
            for r in p["models"]:
                print(p["id"], r["model"], r["state"], r["status"] or "", ",".join(r["roles"]))
    if rep["hints"]:
        _print(console, "\nSuggestions:", "bold")
        for h in rep["hints"]:
            print(f"  - {h}", flush=True)
    return 0 if any(p["working"] for p in rep["providers"]) else 2


def cmd_recommend(args) -> int:
    from mewlith.router import classify_task, recommend_provider

    task = classify_task(args.task)
    print(f"task={task} configured_pick={recommend_provider(args.task)} "
          f"overall_pick={recommend_provider(args.task, only_configured=False)}")
    return 0


def _handle_actions(console, actions) -> None:
    from mewlith.desktop import execute

    for a in actions:
        label = f"{a['tool']}({', '.join(f'{k}={v!r}' for k, v in a['args'].items())})"
        _print(console, f"\n⚙  Proposed [{a['risk']}]: {label}  — {a.get('why', '')}", "cyan")
        if a["risk"] == "safe":
            res = execute(a)
        else:
            if input("   Run it? [y/N] ").strip().lower() not in ("y", "yes"):
                _print(console, "   skipped", "dim")
                continue
            res = execute(a, confirmed=True)
        _print(console, f"   → {res.get('result') or res.get('error')}", "green" if res.get("ok") else "red")


def _reply(console, ans) -> None:
    from mewlith.agent import split_actions

    text, actions = split_actions(ans.text)
    if console:
        from rich.markdown import Markdown

        console.print(Markdown(text))
        hops = " → ".join(f"{t['provider']}{'' if t['ok'] else '✗'}" for t in ans.tried)
        console.print(f"[dim]{ans.provider} · {ans.model} · {ans.task} · {hops}[/dim]")
    else:
        print(text, f"\n[{ans.provider} · {ans.model}]")
    if actions:
        _handle_actions(console, actions)


def cmd_ask(args) -> int:
    from mewlith.agent import system_prompt
    from mewlith.router import AllProvidersFailed, NoProviderError, ask

    console = _console()
    content: list | str = args.question
    if args.image:
        try:
            content = [{"type": "text", "text": args.question}] + [_image_part(i) for i in args.image]
        except OSError as exc:
            _print(console, f"✗ {exc}", "red")
            return 2
    try:
        ans = ask([{"role": "user", "content": content}], prefer=args.prefer,
                  system=system_prompt(desktop=False))
    except (NoProviderError, AllProvidersFailed) as exc:
        _print(console, f"✗ {exc}", "red")
        return 2
    _reply(console, ans)
    return 0


def cmd_chat(args) -> int:
    from mewlith.agent import system_prompt
    from mewlith.router import AllProvidersFailed, NoProviderError, ask

    console = _console()
    _print(console, f"{brand.name()} {__version__} · chat · AI: {args.prefer or config.ai_provider()}. "
                    "Type /image <path> to attach, /status, /exit.", "bold green")
    history: list[dict] = []
    pending_images: list[dict] = []
    while True:
        try:
            line = input("\nyou › ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            continue
        if line in ("/exit", "/quit", "exit", "quit"):
            return 0
        if line == "/status":
            cmd_status(args)
            continue
        if line.startswith("/image "):
            try:
                pending_images.append(_image_part(line[7:].strip()))
                _print(console, "📎 image attached — vision AI will be used for the next message", "cyan")
            except OSError as exc:
                _print(console, f"✗ {exc}", "red")
            continue
        content: list | str = line
        if pending_images:
            content = [{"type": "text", "text": line}] + pending_images
            pending_images = []
        history.append({"role": "user", "content": content})
        try:
            ans = ask(history[-20:], prefer=args.prefer, system=system_prompt(desktop=config.desktop_enabled()))
        except (NoProviderError, AllProvidersFailed) as exc:
            _print(console, f"✗ {exc}", "red")
            history.pop()
            if isinstance(exc, NoProviderError):
                return 2
            continue
        history.append({"role": "assistant", "content": ans.text})
        _reply(console, ans)


# -- v5 agent ----------------------------------------------------------------------
def _terminal_approver(console):
    def approve(call, decision) -> bool:
        from mewlith.loop import format_args, mask_args

        _print(console, f"   ⚠  {call['name']} {format_args(mask_args(call['args']), 300)}", "yellow")
        _print(console, f"      {decision.level}: {decision.reason}", "dim")
        try:
            ans = input("      Approve? [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            ans = ""
        return ans in ("y", "yes")
    return approve


def _event_printer(console):
    from mewlith.loop import format_args

    def on_event(ev) -> None:
        t = ev["type"]
        if t == "model" and ev.get("switched"):
            _print(console, f"   ↪ switched AI: {'; '.join(ev['switched'])} → {ev['provider']}", "dim")
        elif t == "plan" and ev.get("summary"):
            _print(console, f"   ✦ {ev['summary']}", "dim")
        elif t == "say" and ev.get("text"):
            _print(console, f"   💭 {ev['text'][:300]}", "dim")
        elif t == "tool_call":
            d = ev["decision"]
            mark = {"allow": "▶", "ask": "?", "deny": "⛔"}[d["action"]]
            label = ev.get("label") or ev["name"]
            _print(console, f"   {mark} {label}: {ev['name']} {format_args(ev['args'])}", "cyan")
        elif t == "tool_result":
            out = (ev.get("output") or "").strip().splitlines()
            first = out[0][:160] if out else ""
            more = f" (+{len(out) - 1} lines)" if len(out) > 1 else ""
            _print(console, f"     {'✓' if ev['ok'] else '✗'} {first}{more}", "green" if ev["ok"] else "red")
        elif t == "max_steps":
            _print(console, "   ⏹ step limit reached - summarising", "yellow")
    return on_event


def _agent(args, desktop: bool):
    from mewlith.loop import Agent

    extra = []
    if not getattr(args, "no_mcp", False):
        from mewlith import mcp

        extra, errors = mcp.connect_all()
        for e in errors:
            _print(_console(), f"MCP: {e}", "yellow")
    workspace = None
    if getattr(args, "workspace", None):
        from mewlith import sandbox

        try:
            workspace = str(sandbox.check_root(args.workspace))
        except sandbox.SandboxError as exc:
            raise SystemExit(f"--workspace: {exc}") from None
    return Agent(desktop=desktop, extra_tools=extra, client="cli", workspace=workspace)


def _show_final(console, res) -> None:
    if console:
        from rich.markdown import Markdown

        console.print(Markdown(res.text or "(no answer)"))
        console.print(f"[dim]{res.provider} · {res.model} · {res.steps} step(s) · {res.stopped}[/dim]")
    else:
        print(res.text, f"\n[{res.provider} · {res.model} · {res.steps} steps]")


def cmd_do(args) -> int:
    console = _console()
    content: list | str = args.goal
    if args.image:
        try:
            content = [{"type": "text", "text": args.goal}] + [_image_part(i) for i in args.image]
        except OSError as exc:
            _print(console, f"✗ {exc}", "red")
            return 2
    agent = _agent(args, desktop=config.desktop_enabled())
    res = agent.run([{"role": "user", "content": content}], approver=_terminal_approver(console),
                    on_event=_event_printer(console), prefer=args.prefer, max_steps=args.max_steps)
    _show_final(console, res)
    return 0 if res.stopped in ("done", "max_steps") else 2


def cmd_agent_chat(args) -> int:
    from mewlith import policy, sandbox

    console = _console()
    agent = _agent(args, desktop=config.desktop_enabled())
    _print(console, f"{brand.name()} {__version__} · {brand.agent()} agent ready. Tools: {len(agent.tools)} · "
                    f"sandbox: {sandbox.mode()} ({sandbox.root()}) · approvals: {policy.mode()}", "bold green")
    _print(console, "Ask me to do things. /image <path> attaches, /memory, /tools, /plain, /exit.", "dim")
    history: list[dict] = []
    pending_images: list[dict] = []
    while True:
        try:
            line = input("\nyou › ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            continue
        if line in ("/exit", "/quit", "exit", "quit"):
            return 0
        if line == "/plain":
            return cmd_chat(args)
        if line == "/status":
            cmd_status(args)
            continue
        if line == "/tools":
            from mewlith.tools import offered, text_manifest

            _print(console, text_manifest(offered(agent.tools)))
            continue
        if line == "/memory":
            for f in agent.memory.facts():
                _print(console, f"#{f['id']} {f['text']}")
            continue
        if line.startswith("/image "):
            try:
                pending_images.append(_image_part(line[7:].strip()))
                _print(console, "📎 image attached — a vision AI will be used", "cyan")
            except OSError as exc:
                _print(console, f"✗ {exc}", "red")
            continue
        content: list | str = line
        if pending_images:
            content = [{"type": "text", "text": line}] + pending_images
            pending_images = []
        history.append({"role": "user", "content": content})
        res = agent.run(history[-20:], approver=_terminal_approver(console), on_event=_event_printer(console),
                        prefer=args.prefer, max_steps=args.max_steps)
        _show_final(console, res)
        if res.stopped == "error":
            history.pop()
            if "No AI provider key" in res.text:
                return 2
            continue
        history.append({"role": "assistant", "content": res.text})


def cmd_routines(args) -> int:
    from mewlith import routines

    store = routines.RoutineStore()
    console = _console()
    if args.action == "add":
        if not args.name or not args.prompt or not (args.every or args.cron):
            _print(console, "usage: routines add NAME (--every 1h | --cron '0 8 * * *') --prompt '...'", "red")
            return 2
        sched = f"every {args.every}" if args.every else args.cron
        try:
            r = store.add(args.name, sched, args.prompt)
        except routines.ScheduleError as exc:
            _print(console, f"✗ {exc}", "red")
            return 2
        _print(console, f"✓ routine '{r.name}' ({r.schedule}) saved. It runs while `python -m mewlith serve` is up.", "green")
        return 0
    if args.action == "remove":
        ok = store.remove(args.name or "")
        _print(console, "✓ removed" if ok else "no such routine", "green" if ok else "red")
        return 0 if ok else 1
    if args.action == "run":
        r = store.load().get(args.name or "")
        if not r:
            _print(console, "no such routine", "red")
            return 1
        agent = _agent(args, desktop=False)
        line = routines.run_routine(r, lambda p: agent.run(p, on_event=_event_printer(console)).as_dict(), store)
        _print(console, f"[{line['status']}] {line['result']}")
        return 0
    rs = store.load()
    if not rs:
        _print(console, "No routines yet. Example: python -m mewlith routines add morning --cron '0 8 * * 1-5' "
                        "--prompt 'Search the web for news about NVIDIA NIM and summarise it in 5 bullets.'")
    for r in rs.values():
        last = time.strftime("%Y-%m-%d %H:%M", time.localtime(r.last_run)) if r.last_run else "never"
        _print(console, f"• {r.name}  [{r.schedule}]  last: {last} {r.last_status}\n    {r.prompt[:120]}")
    return 0


def cmd_memory(args) -> int:
    from mewlith.memory import Memory

    m = Memory()
    if args.action == "add" and args.text:
        print(m.remember(" ".join(args.text)))
    elif args.action == "forget" and args.text:
        try:
            memory_id = int(args.text[0])
        except ValueError:
            print(f"memory id must be a number, not {args.text[0]!r}")
            return 1
        print("forgotten" if m.forget(memory_id) else "no such memory")
    else:
        for f in m.facts():
            print(f"#{f['id']} {f['text']}")
        if not m.facts():
            print(f"(memory is empty - {m.path})")
    return 0


STATUS_MARK = {"live": "✅ live-tested", "unit": "🟡 unit-tested", "untested": "🔴 untested"}


def cmd_skills(_args) -> int:
    from mewlith import skills, tools

    names = set(tools.build(desktop=config.desktop_enabled()))
    for s in skills.discover().values():
        r = s.requirements(names)
        missing = [c["name"] for c in r["checks"] if not c["ok"] and not c["optional"]]
        optional = [c["name"] for c in r["checks"] if not c["ok"] and c["optional"]]
        ready = "ready" if r["ready"] else "needs " + ", ".join(missing or ["a connector"])
        extra = f" (optional, not set up: {', '.join(optional)})" if optional else ""
        print(f"• {s.name}{' (bundled)' if s.bundled else ''} [{r['category']}] - {ready} - "
              f"{STATUS_MARK.get(r['status'], r['status'])}{extra}\n    {s.description}")
    return 0


def cmd_apps(_args) -> int:
    from mewlith import apps

    for a in apps.listing():
        where = a.get("path") or "not found"
        print(f"• {a['id']:<12} {a['name']:<22} {STATUS_MARK.get(a['status'], a['status']):<16} {where}")
    return 0


def cmd_mcp(args) -> int:
    from mewlith import mcp_catalog

    if args.action == "enable" and args.id:
        try:
            entry = mcp_catalog.enable(args.id)
        except KeyError:
            print(f"unknown connector '{args.id}'")
            return 1
        print(f"enabled {args.id}: {entry.get('command')} {' '.join(entry.get('args', []))}")
        print("Restart `mewlith serve` (or Settings → Connectors → Reload) to connect.")
        return 0
    if args.action == "disable" and args.id:
        print("disabled" if mcp_catalog.disable(args.id) else "was not enabled")
        return 0
    for c in mcp_catalog.listing():
        miss = f"  needs env: {', '.join(c['missing_env'])}" if c["missing_env"] else ""
        print(f"{'●' if c['enabled'] else '○'} {c['id']:<14} {c['name']:<24} {c['transport']:<7}{miss}\n    {c['note']}")
    return 0


def cmd_open(_args) -> int:
    """Ask the running server for a fresh one-time link and open it (the token never appears in a URL you keep)."""
    import json
    import urllib.request
    import webbrowser

    from mewlith import home

    try:
        info = json.loads((home.home() / "session.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("No running Mewlith server found - start it with `mewlith serve`.")
        return 1
    if not isinstance(info, dict) or "url" not in info or "token" not in info:
        print("No running Mewlith server found - start it with `mewlith serve`.")
        return 1
    req = urllib.request.Request(info["url"].rstrip("/") + "/api/session/launch", method="POST", data=b"{}",
                                 headers={"X-Mewlith-Token": info["token"], "Content-Type": "application/json"})
    try:
        if not info["url"].startswith(("http://127.0.0.1:", "http://localhost:", "http://[::1]:")):
            raise OSError("session file URL is not a loopback address")
        with urllib.request.urlopen(req, timeout=5) as r:  # nosec B310 - loopback http URL checked above
            url = json.loads(r.read())["url"]
    except (OSError, KeyError, ValueError) as exc:
        print(f"Server not reachable at {info['url']}: {exc}")
        return 1
    if getattr(_args, "print_link", False):
        print(url)  # one-time link, valid 1 h, works once - for SSH / Docker / service setups without a browser
        return 0
    print(f"Opening {info['url']} …")
    if not webbrowser.open(url):
        print(f"No browser found here. Open this one-time link yourself (valid 1 h, works once):\n{url}")
    return 0


def cmd_tools(args) -> int:
    from mewlith.tools import build, offered, text_manifest

    print(text_manifest(offered(build(desktop=config.desktop_enabled()))))
    return 0


def cmd_local(args) -> int:
    """Offline AI: what fits this computer, what Ollama has, download / choose a model, Offline mode."""
    from mewlith import local_llm
    from mewlith import settings as settings_mod

    act = args.action
    if act == "pull":
        if not args.model:
            print("Which model? e.g. mewlith local pull qwen2.5:3b")
            return 2
        print(f"Downloading {args.model} with Ollama (this can take a few minutes)…", flush=True)
        st = local_llm.pull(args.model, wait=True)
        if st["state"] != "done":
            print(f"Download failed: {st.get('error')}")
            return 1
        settings_mod.update({"local_model": args.model})
        print(f"Done. Mewlith will now use {args.model} on this computer.")
        return 0
    if act == "use":
        if not args.model:
            print("Which model? e.g. mewlith local use qwen2.5:3b")
            return 2
        settings_mod.update({"local_model": args.model})
        print(f"Mewlith will use {args.model} through Ollama.")
        return 0
    if act in ("offline", "online"):
        settings_mod.update({"offline": act == "offline"})
        print("Offline mode is ON: only AI on this computer, no web tools." if act == "offline"
              else "Offline mode is OFF: online AI and web tools are back.")
        return 0
    if act == "off":
        settings_mod.update({"local_model": None, "offline": False})
        print("Ollama is no longer used (unless OLLAMA_MODEL is set).")
        return 0
    st = local_llm.status()
    o, rec = st["ollama"], st["recommend"]
    print(rec["why"])
    print(f"Ollama: {'running ' + str(o['version']) if o['running'] else 'not running (install from https://ollama.com/download)'}")
    if o["models"]:
        print("Downloaded: " + ", ".join(m["name"] for m in o["models"]))
    print("Models that fit:")
    for m in rec["models"]:
        print(f"  {'*' if m['recommended'] else ' '} {m['name']:<14} {m['download_gb']:>4} GB  {m['note']}")
    print(f"In use: {st['model'] if st['ollama_enabled'] else 'none'} · Offline mode: {'on' if st['offline'] else 'off'}"
          f" · context {st.get('context') or rec.get('context')} · thinking {st.get('think') or 'off'}")
    if st.get("substitution"):
        print(st["substitution"]["message"])
    if rec.get("upgrade"):
        print("Stronger option: " + rec["upgrade"]["note"])
    gguf = st.get("gguf") or {}
    if gguf.get("best"):
        runtime = (gguf.get("runtime") or {})
        state = "ready" if runtime.get("installed") else "downloads with the first model"
        print(f"Built-in engine ({state}): suggested model {gguf['best']}. No Ollama install is required.")
    if st["local_server"]:
        print(f"Local OpenAI-compatible server: {st['local_server']}")
    have = {m["name"] for m in o["models"]}
    if rec["best"] not in have and rec["best"] + ":latest" not in have:
        print(f"Next: mewlith local pull {rec['best']}")
    elif not st["ollama_enabled"]:
        print(f"Next: mewlith local use {rec['best']}")
    return 0


def cmd_serve(args) -> int:
    from mewlith import tenancy

    if getattr(args, "lan", False) and (getattr(args, "hosted", False) or tenancy.multiuser()):
        print("Phone pairing is available only for the local desktop server.")
        return 2
    if getattr(args, "hosted", False):
        import os

        os.environ["MEWLITH_MODE"] = "multiuser"
    from mewlith.server import run

    host = "0.0.0.0" if getattr(args, "lan", False) else args.host  # nosec B104 - opt-in, private clients only
    if getattr(args, "lan", False):
        from mewlith import lan_access
        lan_access.set_enabled(True)
        print("Phone access on: same Wi-Fi only, pairing required. Turn it off in Settings > Phone.")
    run(host=host, port=args.port, open_browser=not args.no_browser)
    return 0


def _admin_parser(sub) -> None:
    ad = sub.add_parser("admin", help="hosted mode: users, quotas, bonus time, invites, usage and audit log")
    asub = ad.add_subparsers(dest="admin_cmd")
    c = asub.add_parser("create", help="create a user (the first one becomes the admin)")
    c.add_argument("username")
    c.add_argument("--role", choices=["admin", "user"], default=None,
                   help="default: admin if there is no admin yet, otherwise user")
    c.add_argument("--password-env", metavar="VAR", help="read the password from this env var instead of a prompt")
    c.add_argument("--temporary", action="store_true",
                   help="this password is temporary; they must choose a new one at next sign-in")
    asub.add_parser("list", help="users with their usage this period")
    q = asub.add_parser("quota", help="set a user's allowance")
    q.add_argument("username")
    g = q.add_mutually_exclusive_group(required=True)
    g.add_argument("--minutes", type=float, help="minutes per period")
    g.add_argument("--unlimited", action="store_true")
    g.add_argument("--default", action="store_true", help="back to the default quota")
    q.add_argument("--requests", type=int, help="AI request cap per period (0 = none)")
    q.add_argument("--tokens", type=int, help="estimated token cap per period (0 = none)")
    b = asub.add_parser("bonus", help="give extra minutes (until the period ends, or for --days)")
    b.add_argument("username")
    b.add_argument("minutes", type=float)
    b.add_argument("--days", type=float)
    b.add_argument("--note", default="")
    for name, hlp in (("reset", "reset a user's usage for this period"), ("suspend", "suspend a user"),
                      ("unsuspend", "re-activate a user"), ("delete", "delete a user and their files"),
                      ("passwd", "set a temporary password (they must choose a new one at next sign-in)"),
                      ("reset-password", "set a temporary password (they choose a new one at next sign-in)")):
        x = asub.add_parser(name, help=hlp)
        x.add_argument("username")
        if name == "delete":
            x.add_argument("--yes", action="store_true")
        if name in ("passwd", "reset-password"):
            x.add_argument("--password-env", metavar="VAR")
    st = asub.add_parser("settings", help="show or change defaults")
    st.add_argument("--default-minutes", type=float)
    st.add_argument("--signup", choices=["open", "invite", "closed"])
    st.add_argument("--reset-hour", type=int, help="UTC hour the day starts (0-23)")
    st.add_argument("--period-days", type=int, help="1 = daily, 7 = weekly")
    st.add_argument("--request-cap", type=int)
    st.add_argument("--token-cap", type=int)
    st.add_argument("--storage-mb", type=float)
    st.add_argument("--max-tasks", type=int)
    iv = asub.add_parser("invite", help="create an invite code")
    iv.add_argument("--uses", type=int, default=1)
    iv.add_argument("--days", type=float, default=7)
    iv.add_argument("--label", default="")
    u = asub.add_parser("usage", help="usage log")
    u.add_argument("username", nargs="?")
    u.add_argument("--limit", type=int, default=50)
    a = asub.add_parser("audit", help="admin audit log")
    a.add_argument("--limit", type=int, default=50)


def _read_password(args, prompt: str = "Password: ") -> str:
    import getpass
    import os

    var = getattr(args, "password_env", None)
    if var:
        pw = os.environ.get(var, "")
        if not pw:
            raise SystemExit(f"{var} is empty")
        return pw
    pw = getpass.getpass(prompt)
    if pw != getpass.getpass("Again: "):
        raise SystemExit("passwords don't match")
    return pw


def cmd_admin(args) -> int:
    import datetime as _dt

    from mewlith import accounts

    actor = "cli"
    cmd = getattr(args, "admin_cmd", None)

    def need(name: str) -> accounts.User:
        u = accounts.find_user(name)
        if not u:
            raise SystemExit(f"no such user: {name}")
        return u

    def show(u: accounts.User) -> None:
        q = accounts.quota(u)
        allow = "unlimited" if q["unlimited"] else f"{q['used_minutes']:.1f}/{q['allowance_minutes']:g} min"
        bonus = f" (+{q['bonus_minutes']:g} bonus)" if q["bonus_minutes"] else ""
        print(f"{u.username:<20} {u.role:<6} {u.status:<10} {allow}{bonus}  requests {q['requests']}"
              f"{'/' + str(q['request_cap']) if q['request_cap'] else ''}"
              f"{'  BLOCKED: ' + q['reason'] if q['blocked'] and u.status == 'active' else ''}")

    try:
        if cmd == "create":
            role = args.role or ("admin" if accounts.admin_count() == 0 else "user")
            # The first admin typing a password at the prompt chose it. A password from the environment,
            # --temporary, or an account created for someone else is temporary.
            own_choice = (role == "admin" and accounts.admin_count() == 0
                          and not getattr(args, "password_env", None) and not getattr(args, "temporary", False))
            u = accounts.create_user(args.username, _read_password(args), role=role, actor=actor,
                                     must_change=not own_choice)
            print(f"created {u.role} '{u.username}'")
            if u.must_change_password:
                print("they must choose a new password the next time they sign in")
        elif cmd == "list" or cmd is None:
            users = accounts.list_users()
            if not users:
                print("no users yet - `mewlith admin create <you>`")
            for u in users:
                show(u)
            r = accounts.period_end()
            print(f"period resets {_dt.datetime.fromtimestamp(r, _dt.timezone.utc):%Y-%m-%d %H:%M} UTC")
        elif cmd == "quota":
            u = need(args.username)
            f: dict = {}
            if args.unlimited:
                f["unlimited"] = True
            elif args.default:
                f.update(unlimited=False, quota_minutes=None)
            else:
                f.update(unlimited=False, quota_minutes=args.minutes)
            if args.requests is not None:
                f["request_cap"] = args.requests
            if args.tokens is not None:
                f["token_cap"] = args.tokens
            show(accounts.update_user(u.id, actor, **f))
        elif cmd == "bonus":
            u = need(args.username)
            import time as _t

            accounts.add_bonus(u.id, args.minutes, actor, expires=_t.time() + args.days * 86400 if args.days else None,
                               note=args.note)
            show(need(args.username))
        elif cmd == "reset":
            u = need(args.username)
            accounts.reset_usage(u.id, actor)
            show(need(args.username))
        elif cmd in ("suspend", "unsuspend"):
            u = need(args.username)
            show(accounts.update_user(u.id, actor, status="suspended" if cmd == "suspend" else "active"))
        elif cmd == "delete":
            u = need(args.username)
            if not args.yes:
                raise SystemExit("add --yes to delete the user and all their files")
            accounts.delete_user(u.id, actor)
            print(f"deleted {u.username}")
        elif cmd in ("passwd", "reset-password"):
            u = need(args.username)
            accounts.set_password(u.id, _read_password(args, "New temporary password: "), actor, must_change=True)
            print("password changed; their sessions were signed out")
            print("they must choose a new password the next time they sign in")
        elif cmd == "settings":
            st = accounts.set_settings(actor, default_quota_minutes=args.default_minutes, signup=args.signup,
                                       reset_hour=args.reset_hour, period_days=args.period_days,
                                       default_request_cap=args.request_cap, default_token_cap=args.token_cap,
                                       storage_mb=args.storage_mb, max_tasks_per_user=args.max_tasks)
            for k, v in st.items():
                print(f"{k:<24} {v}")
        elif cmd == "invite":
            code = accounts.create_invite(actor, uses=args.uses, days=args.days, label=args.label)
            print(f"invite code (shown once): {code}")
        elif cmd == "usage":
            uid = need(args.username).id if args.username else None
            for r in accounts.usage_log(uid, args.limit):
                t = _dt.datetime.fromtimestamp(r["ts"], _dt.timezone.utc)
                print(f"{t:%Y-%m-%d %H:%M:%S}Z {r['user']:<16} {r['kind']:<6} {r['seconds']:>7.1f}s {r['detail']}")
        elif cmd == "audit":
            for r in accounts.audit_log(args.limit):
                t = _dt.datetime.fromtimestamp(r["ts"], _dt.timezone.utc)
                print(f"{t:%Y-%m-%d %H:%M:%S}Z {r['actor']:<12} {r['action']:<14} {r['target']} {r['detail']}")
    except accounts.AccountError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles/pipes may not be UTF-8: never crash on ✅ or →
        try:
            stream.reconfigure(errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog="mewlith", description=f"{brand.name()} {__version__}")
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("--prefer", help="provider id to try first (nim, gemini, groq, openrouter, openai, claude)")
    ap.add_argument("--plain", action="store_true", help="plain chat without tools (v4 behaviour)")
    ap.add_argument("--max-steps", type=int, default=None, help="agent step limit (default MEWLITH_MAX_STEPS or 12)")
    ap.add_argument("--no-mcp", action="store_true", help="don't start MCP servers from mcp.json")
    ap.add_argument("--workspace", help="work in this folder (must be listed in allowed roots)")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("chat", help="interactive agent chat (default)")
    d = sub.add_parser("do", help="one-shot agent task")
    d.add_argument("goal")
    d.add_argument("--image", action="append", help="attach an image (repeatable)")
    rt = sub.add_parser("routines", help="scheduled agent prompts")
    rt.add_argument("action", nargs="?", default="list", choices=["list", "add", "remove", "run"])
    rt.add_argument("name", nargs="?")
    rt.add_argument("--every", help="interval like 30m, 2h, 1d")
    rt.add_argument("--cron", help="5-field cron, e.g. '0 8 * * 1-5'")
    rt.add_argument("--prompt", help="what the agent should do")
    mm = sub.add_parser("memory", help="list / add / forget long-term memory")
    mm.add_argument("action", nargs="?", default="list", choices=["list", "add", "forget"])
    mm.add_argument("text", nargs="*")
    sub.add_parser("skills", help="list skills")
    sub.add_parser("tools", help="list agent tools and their safety level")
    sub.add_parser("apps", help="local apps Mewlith can drive and whether they're installed")
    mc = sub.add_parser("mcp", help="connector catalog (GitHub, Notion, Figma, Canva, Drive, OneDrive, …)")
    mc.add_argument("action", nargs="?", default="catalog", choices=["catalog", "enable", "disable"])
    mc.add_argument("id", nargs="?")
    op = sub.add_parser("open", help="open the running web UI (fresh one-time sign-in link)")
    op.add_argument("--print", dest="print_link", action="store_true",
                    help="print the link instead of opening a browser (SSH, Docker, services)")
    s = sub.add_parser("serve", help="local web UI + API")
    s.add_argument("--host", default=config.env("MEWLITH_HOST", "127.0.0.1"))
    s.add_argument("--port", type=int, default=int(config.env("MEWLITH_PORT") or config.env("PORT") or "8765"))
    s.add_argument("--no-browser", action="store_true")
    s.add_argument("--lan", action="store_true",
                   help="also listen on your private network so a paired phone browser can connect")
    s.add_argument("--hosted", action="store_true", help="multi-user mode with accounts and quotas "
                                                          "(same as MEWLITH_MODE=multiuser)")
    _admin_parser(sub)
    sub.add_parser("status", help="show providers and vision support")
    dr = sub.add_parser("doctor", help="test your keys: which models answer (1-token request each)")
    dr.add_argument("--provider", help="only this provider id, e.g. nim")
    a = sub.add_parser("ask", help="one-shot question")
    a.add_argument("question")
    a.add_argument("--image", action="append", help="attach an image (repeatable)")
    r = sub.add_parser("recommend", help="which AI would handle this task")
    r.add_argument("task")
    lo = sub.add_parser("local", help="offline AI with Ollama: what fits, download, use, offline on/off")
    lo.add_argument("action", nargs="?", default="status", choices=["status", "pull", "use", "offline", "online", "off"])
    lo.add_argument("model", nargs="?")
    args = ap.parse_args(argv)
    handlers = {"serve": cmd_serve, "status": cmd_status, "ask": cmd_ask, "recommend": cmd_recommend, "doctor": cmd_doctor,
                "do": cmd_do, "routines": cmd_routines, "memory": cmd_memory, "skills": cmd_skills,
                "tools": cmd_tools, "apps": cmd_apps, "mcp": cmd_mcp, "open": cmd_open,
                "admin": cmd_admin, "local": cmd_local}
    if args.cmd in handlers:
        return handlers[args.cmd](args)
    return cmd_chat(args) if args.plain else cmd_agent_chat(args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
