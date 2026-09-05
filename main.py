"""Regodit — AI Security Analyst. Entry point, PRISM-traced from the first step."""
from agent.interview import run_interview


def main() -> None:
    print("Regodit: building your vendor security questionnaire.")
    print("Docs are searched before you're asked anything; unknowns get asked once and remembered.\n")
    profile = run_interview()
    print("\n--- profile so far ---")
    for field, fact in profile["facts"].items():
        print(f"{field}: [{fact['status']}] {fact['value']}")


if __name__ == "__main__":
    main()
