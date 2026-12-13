"""Central configuration for the AI FP&A Pipeline-to-Forecast engine.

All data in this project is SYNTHETIC and generated locally. No real company,
customer, deal, or financial data is used anywhere.
"""

import os

# Reproducibility
RANDOM_SEED = 42

# The "as of" date the synthetic world is anchored to, so regenerating the
# data is fully reproducible instead of drifting with the calendar.
ASOF_DATE = "2026-12-01"

# How much synthetic sales history to generate, and how far ahead the
# revenue forecast looks.
HISTORY_MONTHS = 12
HORIZON_MONTHS = 6

# Number of deals in the synthetic CRM pipeline.
N_DEALS = 800

# Customer segments and their relative share of deal volume.
SEGMENTS = {
    "Enterprise": 0.20,
    "Mid-Market": 0.35,
    "SMB": 0.45,
}

# Typical annual contract value (ACV) by segment, as (median, sigma) for a
# lognormal draw. Enterprise deals are larger and more variable.
SEGMENT_ACV = {
    "Enterprise": (120_000, 0.55),
    "Mid-Market": (36_000, 0.50),
    "SMB": (9_000, 0.45),
}

# Product lines and regions, for mix analysis in later slices.
PRODUCTS = ["Core Platform", "Analytics", "Automation"]
REGIONS = ["North America", "EMEA", "APAC"]
REGION_WEIGHTS = [0.50, 0.30, 0.20]

# CRM pipeline stages mapped to win probability. This probability is the
# core driver the forecast engine will use to weight each open deal.
STAGES = {
    "Prospecting": 0.10,
    "Qualification": 0.25,
    "Proposal": 0.45,
    "Negotiation": 0.70,
    "Closed Won": 1.00,
    "Closed Lost": 0.00,
}

# The stages a deal can sit in while still open, and how open deals are
# distributed across them (most sit early in the funnel).
OPEN_STAGES = ["Prospecting", "Qualification", "Proposal", "Negotiation"]
OPEN_STAGE_WEIGHTS = [0.35, 0.30, 0.20, 0.15]

# Expected-close windows (days from today) for open deals, by stage. Later
# stages are expected to close sooner.
CLOSE_WINDOWS = {
    "Prospecting": (45, 180),
    "Qualification": (30, 120),
    "Proposal": (15, 75),
    "Negotiation": (5, 45),
}

# Of the deals that have already resolved, the share that were won.
BASE_WIN_RATE = 0.25

# Budget / plan assumptions (slice 3). The plan is built from the full
# closed-won run-rate, grown by a stretch target applied to volume (deal
# count); planned average deal size is held at the historical baseline, so
# any price variance comes from how actual deal sizes land versus plan.
PLAN_GROWTH_TARGET = 0.15   # planned volume lift over historical run-rate
BUDGET_TRAILING_MONTHS = 6  # months of actuals measured against the plan

# Synthetic sales reps who own deals.
REPS = [
    "A. Rivera",
    "B. Chen",
    "C. Okafor",
    "D. Novak",
    "E. Haddad",
    "F. Lindqvist",
    "G. Mori",
    "H. Patel",
]

# Paths
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
OUTPUTS_DIR = os.path.join(BASE_DIR, "outputs")
PIPELINE_CSV = os.path.join(DATA_DIR, "pipeline_deals.csv")
