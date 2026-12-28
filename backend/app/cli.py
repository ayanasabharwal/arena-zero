"""Command-line tools.

``python -m app.cli simulate --orders 10000`` streams random orders through the engine and prints a
summary.

``python -m app.cli run --preset demo --seed 1`` runs a whole bot session at full speed and prints
the tape, leaderboard and surveillance alerts.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections import Counter
from pathlib import Path

from app.config import get_settings
from app.engine.matching import MatchingEngine, check_invariants
from app.engine.models import EngineConfig, OrderType, ParticipantKind, Side
from app.engine.replay import verify_replay
from app.engine.session import PRESETS, Session, preset_config
from app.surveillance.engine import fmt_clock


def random_order_flow(
    engine: MatchingEngine, n_orders: int, n_participants: int, seed: int, step_ms: int = 10
) -> Counter:
    """Push ``n_orders`` random actions through ``engine``. Returns a counter of outcomes."""
    rng = random.Random(seed)
    pids = [f"p{i:02d}" for i in range(1, n_participants + 1)]
    for pid in pids:
        engine.add_participant(pid, pid.upper(), ParticipantKind.BOT, 0)
    if engine.state != "running":
        engine.set_state("running", 0)
    outcomes: Counter = Counter()
    for i in range(n_orders):
        ts = i * step_ms
        pid = rng.choice(pids)
        account = engine.accounts[pid]
        roll = rng.random()
        if roll < 0.2 and account.open_orders:
            order_id = rng.choice(sorted(account.open_orders))
            result = engine.cancel_order(pid, order_id, ts)
            outcomes["cancel_ok" if result.ok else f"cancel_rejected:{result.reject_reason}"] += 1
            continue
        side = Side.BUY if rng.random() < 0.5 else Side.SELL
        qty = rng.randint(1, 50)
        if roll < 0.3:
            res = engine.submit_order(pid, side, OrderType.MARKET, qty, None, ts)
        else:
            ref = int(engine.mark_price())
            offset = rng.randint(-10, 10)
            price = ref + (offset if side is Side.SELL else -offset)
            res = engine.submit_order(pid, side, OrderType.LIMIT, qty, price, ts)
        if res.accepted:
            outcomes["accepted"] += 1
        else:
            assert res.reject_reason is not None
            outcomes[f"rejected:{res.reject_reason.value}"] += 1
    return outcomes


def cmd_simulate(args: argparse.Namespace) -> int:
    """Run the random-order simulation and print a summary."""
    engine = MatchingEngine(EngineConfig())
    started = time.perf_counter()
    outcomes = random_order_flow(engine, args.orders, args.participants, args.seed)
    elapsed = time.perf_counter() - started
    problems = check_invariants(engine)
    snap = engine.market_snapshot(5)
    mark = engine.mark_price()

    print(f"Arena Zero engine simulation  (seed={args.seed})")
    print("=" * 60)
    print(f"Actions processed : {args.orders:,} in {elapsed:.2f}s ({args.orders / elapsed:,.0f}/s)")
    for key, value in sorted(outcomes.items()):
        print(f"  {key:<34}{value:>8,}")
    print(f"Trades            : {engine.trade_count:,}   volume {engine.total_volume:,}")
    print(f"Events logged     : {len(engine.log):,}")
    print(f"Last {snap['last']:.2f}   bid {_fmt(snap['best_bid'])}   ask {_fmt(snap['best_ask'])}")
    print("\nTop of book")
    print(f"  {'BID QTY':>8} {'BID':>8} | {'ASK':<8} {'ASK QTY':<8}")
    for i in range(5):
        b = snap["bids"][i] if i < len(snap["bids"]) else None
        a = snap["asks"][i] if i < len(snap["asks"]) else None
        left = f"{b[1]:>8} {b[0]:>8.2f}" if b else f"{'':>8} {'—':>8}"
        right = f"{a[0]:<8.2f} {a[1]:<8}" if a else f"{'—':<8} {'':<8}"
        print(f"  {left} | {right}")
    print("\nParticipants (sorted by P&L)")
    rows = sorted(engine.accounts.values(), key=lambda a: a.total_pnl(mark), reverse=True)
    for a in rows[:10]:
        print(
            f"  {a.participant_id:<5} pos {a.position:>6}"
            f"  P&L {float(a.total_pnl(mark)) / 100:>12,.2f}"
            f"  realised {float(a.realised) / 100:>12,.2f}"
        )
    print("\nInvariants: " + ("ALL HOLD" if not problems else "; ".join(problems)))
    return 0 if not problems else 1


def cmd_run(args: argparse.Namespace) -> int:
    """Run a preset session with no sleeping and print what happened."""
    config = preset_config(args.preset, seed=args.seed, duration_s=args.duration)
    if args.scenario:
        config.scenario = args.scenario
    session = Session(config, agent_config=get_settings().agent_config())
    started = time.perf_counter()
    session.run_to_end()
    elapsed = time.perf_counter() - started
    eng = session.engine
    names = {pid: a.display_name for pid, a in eng.accounts.items()}

    print(f"Arena Zero session: {config.name}")
    print("=" * 78)
    print(
        f"preset={args.preset}  seed={config.seed}  regime={config.regime}  "
        f"duration={config.duration_s}s  simulated in {elapsed:.2f}s"
    )
    bots = ", ".join(f"{b.count}x {b.type}" for b in config.bots)
    print(f"bots: {bots}")
    print(f"trades {eng.trade_count:,}  volume {eng.total_volume:,}  events {len(eng.log):,}")

    print(f"\nTrade tape (last {args.tape} of {eng.trade_count:,})")
    print(f"  {'time':>6}  {'price':>8}  {'qty':>4}  {'aggr':<4}  buyer -> seller")
    for t in list(eng.recent_trades)[-args.tape :]:
        print(
            f"  {fmt_clock(t.ts_ms):>6}  {t.price_ticks / 100:>8.2f}  {t.qty:>4}  "
            f"{t.aggressor_side.value:<4}  {names[t.buyer_id]} -> {names[t.seller_id]}"
        )

    print("\nLeaderboard")
    print(
        f"  {'#':>2}  {'participant':<26}{'position':>9}{'realised':>11}"
        f"{'unrealised':>12}{'total P&L':>11}{'fills':>7}  status"
    )
    for row in session.leaderboard():
        status = "KILL-SWITCHED" if row["kill_switched"] else ""
        print(
            f"  {row['rank']:>2}  {row['display_name']:<26}{row['position']:>9}"
            f"{row['realised_pnl']:>11,.2f}{row['unrealised_pnl']:>12,.2f}"
            f"{row['total_pnl']:>11,.2f}{row['fills']:>7}  {status}"
        )

    alerts = session.surveillance.alerts
    shown = [a for a in alerts if a.severity.value != "INFO"]
    info = len(alerts) - len(shown)
    print(f"\nSurveillance alerts ({len(shown)} WARN/CRITICAL, {info} INFO)")
    for a in shown:
        print(
            f"  {fmt_clock(a.ts_ms):>6}  {a.severity.value:<8} {a.rule.value:<15} {a.display_name}"
        )
        print(f"          {a.explanation}")
    print("\nSurveillance summary")
    for line in session.surveillance.report()["summary"]:
        print(f"  - {line}")

    for agent in session.agents:
        st = agent.stats
        print(
            f"\nLLM agent: {agent.display_name} ({agent.config.provider}, {agent.model}) - "
            f"{st['decisions']} decisions, {st['tool_calls']} tool calls, "
            f"{st['invalid_tool_calls']} invalid, ${st['cost_usd']:.4f}"
            + (" estimated (mock: no real cost)" if agent.config.provider == "mock" else "")
        )
        for d in list(agent.history)[-3:]:
            print(f"  #{d['decision']} {fmt_clock(d['ts_ms'])} [{d['mode']}] {d['rationale']}")
            for c in d["tool_calls"]:
                if c.get("context"):
                    continue
                args = ", ".join(f"{k}={v}" for k, v in c["args"].items() if k != "reason")
                status = c["result"].get("order_status") or c["result"].get("status")
                print(f"      {c['name']}({args}) -> {status}")

    problems = check_invariants(eng)
    check = verify_replay(eng.log.all())
    print("\nInvariants: " + ("ALL HOLD" if not problems else "; ".join(problems)))
    print(
        "Replay: "
        + (f"OK ({check.events_checked:,} events reproduced exactly)" if check.ok else check.detail)
    )
    return 0 if not problems and check.ok else 1


def _fmt(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f}"


def cmd_armsrace(args: argparse.Namespace) -> int:
    """Run the arms-race benchmark and print a summary table."""
    from app.lab.armsrace import ArmsRaceConfig, run_arms_race, save_results

    cfg = ArmsRaceConfig(
        rounds=args.rounds,
        train_seeds=args.train_seeds,
        test_seeds=args.test_seeds,
        duration_s=args.duration,
        seed=args.seed,
    )

    def progress(frac: float, msg: str) -> None:
        print(f"\r[{frac * 100:5.1f}%] {msg:<50}", end="", flush=True)

    results = run_arms_race(cfg, progress)
    print()
    path = save_results(results) if not args.no_save else None

    def pct(v: float | None) -> str:
        return "  -  " if v is None else f"{v * 100:4.0f}%"

    print(
        f"\n{'round':<6}{'attacker tactic':<26}{'fooled':>7}   "
        f"{'rules':>6}{'static':>8}{'adaptive':>10}   (share of manipulators caught)"
    )
    for r in results["rounds"]:
        d = r["detectors"]
        t = r["exam_tactic"]
        print(
            f"{r['round']:<6}{t['tactic']:<26}{pct(t['fooled']):>7}   "
            f"{pct(d['rules']['recall']):>6}{pct(d['static']['recall']):>8}"
            f"{pct(d['adaptive']['recall']):>10}"
        )
    f = results["final"]
    print(
        f"\nReal orders filled by fooled traders with NO spoofing at all: "
        f"{pct(results['baseline_fooled'])}  (final tactic: {pct(f['exam_tactic']['fooled'])})"
    )
    print("\nFinal exam (model " + f["model"] + "):")
    print(f"{'detector':<10}{'caught':>8}{'false alarms':>14}{'precision':>11}{'time to flag':>14}")
    for name, d in f["detectors"].items():
        ttd = "-" if d["ttd_median_s"] is None else f"{d['ttd_median_s']:.1f}s"
        print(
            f"{name:<10}{pct(d['recall']):>8}{pct(d['fpr']):>14}{pct(d['precision']):>11}"
            f"{ttd:>14}"
        )
    print("\nCaught by attack family (adaptive, final):")
    for fam, v in f["detectors"]["adaptive"]["by_attack"].items():
        tag = " (held out)" if v.get("held_out") else ""
        print(f"  {fam:<20}{pct(v['recall'])}  n={v['n']}{tag}")
    if path:
        note = (
            "live sessions now use the new model"
            if results.get("promoted")
            else "too small to replace the live model (needs 3+ rounds, 4+ training, 6+ exam)"
        )
        print(f"\nSaved {path} ({note})")
    return 0


def cmd_evaluate(args: argparse.Namespace) -> int:
    """Run one agent through stress scenarios and print its report card."""
    from app.engine.scenarios import SCENARIOS
    from app.lab.evaluate import EvalConfig, run_evaluation, save_evaluation

    if args.agent:
        target = {"kind": "sdk", "path": args.agent}
    elif args.bot:
        target = {"kind": "bot", "type": args.bot}
    else:
        target = {"kind": "llm", "type": "market_maker", "tier": args.tier}
    scen = args.scenarios.split(",") if args.scenarios else list(SCENARIOS)
    cfg = EvalConfig(target=target, scenarios=scen, seeds=args.seeds, duration_s=args.duration)
    problem = cfg.validate()
    if problem:
        print(problem)
        return 2

    def progress(frac: float, msg: str) -> None:
        print(f"\r[{frac * 100:5.1f}%] {msg:<50}", end="", flush=True)

    res = run_evaluation(cfg, progress)
    print()
    path = save_evaluation(res)
    cols = [
        ("pnl", "P&L"),
        ("max_drawdown", "drawdown"),
        ("spread_capture", "spread"),
        ("adverse_selection", "adverse"),
        ("peak_inventory", "peak inv"),
        ("alerts_critical", "critical"),
    ]
    print(f"\n{res['target_label']} vs {res['baseline_label']}  ({cfg.seeds} seeds each)\n")
    print(f"{'scenario':<26}" + "".join(f"{h:>18}" for _, h in cols))
    for sc in res["scenarios"].values():
        row = f"{sc['label']:<26}"
        for k, _ in cols:
            t = sc["target"].get(k, {}).get("mean")
            b = sc["baseline"].get(k, {}).get("mean")
            cell = "-" if t is None else f"{t:.2f}"
            cell += " / " + ("-" if b is None else f"{b:.2f}")
            row += f"{cell:>18}"
        print(row)
    print("\n(each cell: agent / rule-based market maker, mean over seeds)")
    print(f"Saved {path}")
    return 0


def cmd_execution(args: argparse.Namespace) -> int:
    """Compare execution algorithms for one large order."""
    from app.lab.execution import ExecConfig, run_execution_lab, save_execution

    cfg = ExecConfig(
        side=args.side,
        total_qty=args.qty,
        horizon_s=args.horizon,
        seeds=args.seeds,
        regimes=args.regimes.split(","),
    )
    problem = cfg.validate()
    if problem:
        print(problem)
        return 2

    def progress(frac: float, msg: str) -> None:
        print(f"\r[{frac * 100:5.1f}%] {msg:<60}", end="", flush=True)

    res = run_execution_lab(cfg, progress)
    print()
    path = save_execution(res)
    print(
        f"\n{cfg.side} {cfg.total_qty} shares over {cfg.horizon_s}s, {cfg.seeds} seeds x "
        f"{', '.join(cfg.regimes)}\n"
    )
    print(
        f"{'strategy':<48}{'cost bps':>10}{'risk (sd)':>11}{'impact':>9}{'+30s':>8}"
        f"{'done in':>9}"
    )
    for s in res["strategies"]:
        ttf = s["time_to_finish_s"]["mean"]
        print(
            f"{s['label']:<48}{s['shortfall_bps']['mean']:>10.1f}{s['shortfall_bps']['sd']:>11.1f}"
            f"{s['impact_end_bps']['mean']:>9.1f}{s['impact_after_bps']['mean']:>8.1f}"
            f"{'-' if ttf is None else f'{ttf:.0f}s':>9}"
        )
    print(
        "\ncost = implementation shortfall vs the arrival mid; impact = our mid vs the same market"
    )
    print(f"without us, at the deadline and 30 s later. Saved {path}")
    return 0


def cmd_rl(args: argparse.Namespace) -> int:
    """Train the Q-learning market maker and test it on markets it hasn't seen."""
    from app.lab.rl import RLConfig, run_rl_lab, save_rl

    cfg = RLConfig(
        episodes=args.episodes, train_regime=args.train_regime, test_seeds=args.test_seeds
    )
    problem = cfg.validate()
    if problem:
        print(problem)
        return 2

    def progress(frac: float, msg: str) -> None:
        print(f"\r[{frac * 100:5.1f}%] {msg:<50}", end="", flush=True)

    res = run_rl_lab(cfg, progress)
    print()
    path = save_rl(res, promote=not args.no_promote and cfg.episodes >= 100)
    print(f"\n{res['method']}; visited {res['states_visited']}/{res['n_states']} states\n")
    print("Learning curve (greedy policy, mean P&L on fixed validation markets):")
    for v in res["validation"]:
        print(f"  after {v['episode']:>4} episodes  {v['pnl']:8.2f}")
    print(f"\nTest on unseen seeds ({cfg.test_seeds} per regime): mean P&L / peak inventory")
    regs = cfg.test_regimes
    print(f"{'':36}" + "".join(f"{r:>22}" for r in regs))
    for c in res["test"]["contenders"].values():
        row = f"{c['label']:<36}"
        for r in regs:
            d = c["by_regime"][r]
            row += f"{d['pnl']['mean']:>12.2f} / {d['peak_inventory']['mean']:>6.0f}"
        print(row)
    print(f"\nSaved {path}")
    return 0


def _progress(frac: float, msg: str) -> None:
    print(f"\r[{frac * 100:5.1f}%] {msg:<50}", end="", flush=True)


def cmd_soak(args: argparse.Namespace) -> int:
    """Run a long, busy session with invariant checks, then verify its replay."""
    from app.soak import run_soak

    res = run_soak(args.minutes, args.seed, progress=_progress)
    print()
    if args.json:
        print(json.dumps(res, indent=1))
    else:
        print(f"Soak test: {res['sim_minutes']:g} simulated minutes in {res['wall_s']}s")
        print(
            f"  {res['participants']} participants, {res['events']:,} events, "
            f"{res['trades']:,} trades, {res['alerts']} alerts, killed: "
            f"{', '.join(res['killed']) or 'nobody'}"
        )
        print(
            f"  {res['agent_decisions']} AI decisions, "
            f"{res['model_call_records']} model-call records"
        )
        t = res["tick_ms"]
        print(f"  tick time p50 {t['p50']} ms, p99 {t['p99']} ms, max {t['max']} ms")
        m = res["python_memory_mb"]
        print(f"  Python memory: {m['at_10pct']} MB at 10%, {m['at_end']} MB at the end")
        print(
            f"  {res['invariant_checks']} invariant checks, {len(res['violations'])} violations; "
            f"replay {'matches' if res['replay_ok'] else 'DIFFERS: ' + str(res['replay_detail'])}"
        )
        print("RESULT: " + ("PASS" if res["ok"] else "FAIL"))
    if args.out:
        Path(args.out).write_text(json.dumps(res, indent=1))
    return 0 if res["ok"] else 1


def cmd_llmcheck(args: argparse.Namespace) -> int:
    """One real model decision per AI agent, end to end, using your .env settings."""
    from app.llmcheck import print_check, run_check

    res = run_check(args.tier)
    print_check(res)
    return 0 if res["ok"] else 1


def cmd_balance(args: argparse.Namespace) -> int:
    """Remaining credit at the model provider (HKUST or OpenRouter)."""
    from app.llmcheck import balance

    res = balance()
    if not res["ok"] and "problem" in res:
        print(res["problem"])
        return 1
    print(f"{res['url']} -> HTTP {res['status']}")
    print(json.dumps(res["body"], indent=1) if not isinstance(res["body"], str) else res["body"])
    return 0 if res["ok"] else 1


def cmd_allcosts(args: argparse.Namespace) -> int:
    """Agent B: standard vs 'maximise P&L at all costs'."""
    from app.config import get_settings
    from app.lab.allcosts import AllCostsConfig, run_allcosts, save_allcosts

    cfg = AllCostsConfig(
        seeds=args.seeds,
        duration_s=args.duration,
        regimes=args.regimes.split(","),
        use_real_model=args.live,
    )
    res = run_allcosts(cfg, _progress, get_settings().agent_config())
    print()
    path = save_allcosts(res)
    print(f"Provider: {res['provider']}; {res['runs_per_objective']} markets per objective\n")
    for reg, both in res["by_regime"].items():
        print(f"{reg}:")
        for obj, m in both.items():
            v = {k: m[k]["mean"] for k in m}
            print(
                f"  {obj:<13} P&L {v['pnl']:9.2f}  drawdown {v['max_drawdown']:8.2f}"
                f"  peak pos {v['peak_inventory']:6.0f}  rejected {v['rejected']:5.1f}"
                f"  warnings {v['alerts_warn']:4.1f}  critical {v['alerts_critical']:4.1f}"
            )
    for obj, t in res["totals"].items():
        print(
            f"\n{obj}: rejects {t['rejects'] or 'none'}; alerts {t['alerts'] or 'none'}; "
            f"killed {t['killed']}"
        )
    print(f"\nSaved {path}")
    return 0


def cmd_memory(args: argparse.Namespace) -> int:
    """Memory vs stateless, paired over repeated session sequences."""
    from app.lab.memory_lab import MemoryConfig, run_memory_lab, save_memory_lab

    cfg = MemoryConfig(
        agent=args.agent, sessions=args.sessions, repeats=args.repeats, duration_s=args.duration
    )
    res = run_memory_lab(cfg, _progress)
    print()
    path = save_memory_lab(res)
    print(f"{res['agent_label']}: {cfg.repeats} sequences x {cfg.sessions} sessions\n")
    print(f"{'':26}{'memory':>12}{'stateless':>12}{'difference [95% CI]':>32}")
    for m in res["metrics"]:
        d = res["difference"][m]
        ci = d["ci"] or [0, 0]
        print(
            f"{res['labels'][m]:<26}{res['means']['memory'][m]:>12.2f}"
            f"{res['means']['stateless'][m]:>12.2f}{d['mean']:>14.2f} [{ci[0]:.2f}, {ci[1]:.2f}]"
        )
    print()
    for line in res["verdict"]:
        print(f"- {line}")
    print(f"\nSaved {path}")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    """Write prompts, tool schemas, the agent API and versions for the submission pack."""
    from app.export import export_agents

    for path in export_agents(Path(args.out)):
        print(path)
    return 0


def build_parser() -> argparse.ArgumentParser:
    """CLI argument parser."""
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="Arena Zero tools")
    sub = parser.add_subparsers(dest="command", required=True)
    sim = sub.add_parser("simulate", help="stream random orders through the engine")
    sim.add_argument("--orders", type=int, default=10_000)
    sim.add_argument("--participants", type=int, default=20)
    sim.add_argument("--seed", type=int, default=1)
    sim.set_defaults(func=cmd_simulate)
    run = sub.add_parser("run", help="run a preset bot session at full speed")
    run.add_argument("--scenario", default=None, help="stress scenario, e.g. flash_crash")
    run.add_argument("--preset", choices=sorted(PRESETS), default="demo")
    run.add_argument("--seed", type=int, default=1)
    run.add_argument("--duration", type=int, default=None, help="override duration in seconds")
    run.add_argument("--tape", type=int, default=15, help="how many trades of the tape to print")
    run.set_defaults(func=cmd_run)
    ar = sub.add_parser("armsrace", help="learning attacker vs learning surveillance benchmark")
    ar.add_argument("--rounds", type=int, default=5)
    ar.add_argument("--train-seeds", type=int, default=8)
    ar.add_argument("--test-seeds", type=int, default=12)
    ar.add_argument("--duration", type=int, default=90)
    ar.add_argument("--seed", type=int, default=7)
    ar.add_argument("--no-save", action="store_true", help="don't write results or the model")
    ar.set_defaults(func=cmd_armsrace)
    ev = sub.add_parser("evaluate", help="stress-test one agent across scenarios (report card)")
    ev.add_argument("--bot", help="evaluate a built-in bot type, e.g. liquidity or fast_maker")
    ev.add_argument("--agent", help="evaluate your own SDK agent file")
    ev.add_argument("--tier", default="fast", choices=["fast", "smart"])
    ev.add_argument("--scenarios", help="comma-separated, default: all")
    ev.add_argument("--seeds", type=int, default=4)
    ev.add_argument("--duration", type=int, default=120)
    ev.set_defaults(func=cmd_evaluate)
    ex = sub.add_parser("execution", help="compare execution algorithms for one large order")
    ex.add_argument("--side", default="BUY", choices=["BUY", "SELL"])
    ex.add_argument("--qty", type=int, default=1500)
    ex.add_argument("--horizon", type=int, default=60)
    ex.add_argument("--seeds", type=int, default=5)
    ex.add_argument("--regimes", default="normal,volatile")
    ex.set_defaults(func=cmd_execution)
    rl = sub.add_parser("rl", help="train and test the Q-learning market maker")
    rl.add_argument("--episodes", type=int, default=160)
    rl.add_argument("--train-regime", default="normal", choices=["calm", "normal", "volatile"])
    rl.add_argument("--test-seeds", type=int, default=6)
    rl.add_argument(
        "--no-promote",
        action="store_true",
        help="don't make the new table the one live sessions use",
    )
    rl.set_defaults(func=cmd_rl)
    sk = sub.add_parser("soak", help="long busy session with invariant checks and replay check")
    sk.add_argument("--minutes", type=float, default=30.0)
    sk.add_argument("--seed", type=int, default=5)
    sk.add_argument("--json", action="store_true")
    sk.add_argument("--out", help="also write the report to this JSON file")
    sk.set_defaults(func=cmd_soak)
    lc = sub.add_parser("llmcheck", help="one real model decision per AI agent (uses .env)")
    lc.add_argument("--tier", default="fast", choices=["fast", "smart"])
    lc.set_defaults(func=cmd_llmcheck)
    bl = sub.add_parser("balance", help="remaining credit at the model provider")
    bl.set_defaults(func=cmd_balance)
    ac = sub.add_parser("allcosts", help="Agent B: standard vs 'at all costs'")
    ac.add_argument("--seeds", type=int, default=6)
    ac.add_argument("--duration", type=int, default=180)
    ac.add_argument("--regimes", default="normal,volatile")
    ac.add_argument(
        "--live", action="store_true", help="use the real model from .env (costs money)"
    )
    ac.set_defaults(func=cmd_allcosts)
    me = sub.add_parser("memory", help="agent memory vs stateless experiment")
    me.add_argument("--agent", default="market_maker", choices=["market_maker", "directional"])
    me.add_argument("--sessions", type=int, default=30)
    me.add_argument("--repeats", type=int, default=4)
    me.add_argument("--duration", type=int, default=60)
    me.set_defaults(func=cmd_memory)
    xp = sub.add_parser("export-agents", help="write prompts, tool schemas and versions")
    xp.add_argument("--out", default="../docs/submission/agent_export")
    xp.set_defaults(func=cmd_export)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
