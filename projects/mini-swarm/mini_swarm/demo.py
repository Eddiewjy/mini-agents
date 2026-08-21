"""Offline demo: a triage agent that HANDS OFF to specialists.

Run:  python3 -m mini_swarm.demo

Three agents. Triage owns two handoff functions (`transfer_to_sales`,
`transfer_to_refunds`). Each specialist owns a real tool plus a way back
(`transfer_to_triage`). The demo shows, per step, which agent is active,
which function was called, when a handoff happens, and a tool mutating the
shared `context_variables`.

Every function here is a plain Python function — its return value is what
drives the loop:
  * returning an Agent            -> a handoff
  * returning a Result(...)       -> a value + context update (+ optional agent)
  * returning a str               -> just a value folded back to the model
"""

from __future__ import annotations

from .core import Agent, Result, Swarm


# ---------------------------------------------------------------------------
# Tools & handoffs (routines). Handoff functions simply RETURN an Agent.
# ---------------------------------------------------------------------------
def transfer_to_sales():
    """Route the customer to the Sales agent for purchases and pricing."""
    return sales_agent


def transfer_to_refunds():
    """Route the customer to the Refunds agent for returns and refunds."""
    return refunds_agent


def transfer_to_triage():
    """Hand control back to the Triage agent."""
    return triage_agent


def apply_discount(context_variables: dict):
    """Apply a one-time VIP discount and record it in shared context."""
    # A tool that MUTATES context_variables via the Result envelope.
    return Result(
        value="Applied a 10% VIP discount.",
        context_variables={"discount_pct": 10, "vip": True},
    )


def process_refund(amount: float, context_variables: dict):
    """Process a refund for the given amount, updating shared context."""
    prior = context_variables.get("refunded_total", 0)
    return Result(
        value=f"Refund of ${amount:.2f} processed for {context_variables.get('customer', 'the customer')}.",
        context_variables={"refunded_total": prior + amount, "last_refund": amount},
    )


# ---------------------------------------------------------------------------
# Agents (instructions + functions). Instructions can read shared context.
# ---------------------------------------------------------------------------
def triage_instructions(context_variables: dict) -> str:
    customer = context_variables.get("customer", "there")
    return (f"You are Triage. Greet {customer}, figure out whether the request is "
            "about sales or refunds, and hand off to the right specialist.")


triage_agent = Agent(
    name="Triage",
    instructions=triage_instructions,
    functions=[transfer_to_sales, transfer_to_refunds],
)

sales_agent = Agent(
    name="Sales",
    instructions="You are Sales. Help with purchases; you can apply a VIP discount.",
    functions=[apply_discount, transfer_to_triage],
)

refunds_agent = Agent(
    name="Refunds",
    instructions="You are Refunds. Help process returns and issue refunds.",
    functions=[process_refund, transfer_to_triage],
)


def main() -> None:
    swarm = Swarm()
    context_variables = {"customer": "Ada"}

    # Each user message is a fresh run() that starts at Triage. Because run()
    # threads `context_variables` back out, state accumulates across runs.
    script = [
        "Hi, I'd like to buy something — do I get a discount as a VIP?",
        "Actually I need a refund of 42 dollars for my last order.",
    ]

    for i, user_msg in enumerate(script, 1):
        print(f"\n{'='*68}\nUSER {i}: {user_msg}\n{'='*68}")
        resp = swarm.run(
            agent=triage_agent,
            messages=[{"role": "user", "content": user_msg}],
            context_variables=context_variables,
        )
        context_variables = resp.context_variables  # carry state forward

    print(f"\n{'='*68}\nFINAL context_variables: {context_variables}\n{'='*68}")


if __name__ == "__main__":
    main()
