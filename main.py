"""Trust But Verify — Regodit AI Security Analyst. Track B engine entry point."""
import argparse
import sys

from agent import corpus, profile_store as store
from agent.interview import run_interview


def scripted(answers: list[str]):
    """Non-interactive asker for tests and the rehearsed demo path."""
    queue = list(answers)

    def ask(prompt: str) -> str:
        print(prompt)
        reply = queue.pop(0) if queue else "unknown"
        print(f"    > {reply}")
        return reply

    return ask


def main() -> int:
    ap = argparse.ArgumentParser(description="Fill the Regodit vendor security questionnaire.")
    ap.add_argument("--only", nargs="*", help="question ids to run, e.g. --only 41 66")
    ap.add_argument("--limit", type=int, help="run only the first N questions")
    ap.add_argument("--offline", action="store_true", help="force deterministic offline grounding")
    ap.add_argument("--reset", action="store_true", help="start from an empty profile")
    ap.add_argument("--answers", nargs="*", help="scripted answers (non-interactive)")
    ap.add_argument("--status", action="store_true", help="print profile summary and exit")
    ap.add_argument("--as", dest="answered_by", metavar="WHO",
                    help="who is answering, e.g. --as 'Priyanka Choudhury, CBO/CPO'. "
                         "Recorded on every answer that person supplies, so a questionnaire "
                         "filled by several stakeholders shows who said what.")
    args = ap.parse_args()

    if args.status:
        profile = store.load()
        print(f"[corpus] {corpus.describe()}")
        for key, value in store.summary(profile).items():
            print(f"  {key:22s} {value}")
        for row in profile["conflicts"]:
            flag = "resolved" if row["resolved"] else "OPEN"
            print(f"  conflict Q{row['field']:>3s} [{flag}] {row['description'][:90]}")
        return 0

    if args.reset:
        store.save(store.empty())
        print("[profile] reset to empty")

    print("Regodit: building your vendor security questionnaire.")
    print("Docs are searched before you're asked anything; unknowns get asked once "
          "and remembered.\n")

    ask_fn = scripted(args.answers) if args.answers is not None else input
    if args.answered_by:
        print(f"[session] answers will be attributed to: {args.answered_by}\n")
    profile = run_interview(ask_fn=ask_fn, only=args.only,
                            force_offline=args.offline, limit=args.limit,
                            answered_by=args.answered_by)

    print("\n--- profile summary ---")
    for key, value in store.summary(profile).items():
        print(f"  {key:22s} {value}")
    return 0


def _run() -> int:
    try:
        return main()
    except KeyboardInterrupt:
        # Ctrl-C is how the demo is ended on purpose; a stack trace on the
        # projector looks like a crash.
        print("\n\n[stopped] Interview ended. Everything answered so far is saved.")
        return 0


if __name__ == "__main__":
    sys.exit(_run())
