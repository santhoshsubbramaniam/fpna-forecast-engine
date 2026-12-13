"""Salesforce CRM data source.

Pulls Opportunities (Salesforce's name for deals) from a Salesforce org through
its REST API and SOQL query language, and normalizes them into the same schema
the synthetic generator writes. The forecast, variance, memo, and dashboard then
run unchanged, so the only thing that differs is where the deals came from.

This is a real integration. Point it at a free Salesforce Developer Edition org,
seed it with synthetic Opportunities, and pull them back out:

    python -m src.sources.salesforce --seed 800   # create fake Opportunities
    python -m src.sources.salesforce --pull        # pull them into the CSV

Note: --seed adds Opportunities and --pull reads every Opportunity in the org,
so running --seed again stacks on top of the existing rows rather than replacing
them. Delete the old Opportunities first if you want a clean count.

Every deal created here is SYNTHETIC. Nothing real touches the org.

Credentials come from environment variables (never hard-coded, never committed).
Put them in a .env file at the project root (which is gitignored).

Preferred: OAuth 2.0 Client Credentials Flow via an External Client App (or a
Connected App) with the flow enabled and a Run As user. It is app-level and
server-to-server, so there is no interactive login and no MFA. Used when set:

    SF_INSTANCE_URL     org My Domain URL (https://<mydomain>.my.salesforce.com)
    SF_CONSUMER_KEY     the app's consumer key
    SF_CONSUMER_SECRET  the app's consumer secret

Fallback: the legacy username / password / security-token SOAP login, used only
if the OAuth values above are absent. Many newer orgs block this method, which
is why OAuth is preferred:

    SF_USERNAME         Developer Edition username (an email)
    SF_PASSWORD         your password
    SF_SECURITY_TOKEN   your security token (Settings > Reset My Security Token)
    SF_DOMAIN           optional: 'login' (default) or 'test' for a sandbox
"""

from __future__ import annotations

import os

import pandas as pd

import config

# Canonical schema, matching data/pipeline_deals.csv from the synthetic generator.
CANONICAL_COLUMNS = [
    "deal_id", "segment", "product", "region", "owner", "amount", "stage",
    "stage_probability", "created_date", "close_date", "is_closed", "is_won",
    "weighted_value", "close_month",
]

# Salesforce default sales-process stage names -> our canonical funnel stages.
# Unknown stages fall back by open/closed status and probability (see _canonical_stage).
SF_STAGE_TO_CANONICAL = {
    "Prospecting": "Prospecting",
    "Qualification": "Qualification",
    "Needs Analysis": "Qualification",
    "Id. Decision Makers": "Qualification",
    "Perception Analysis": "Proposal",
    "Value Proposition": "Proposal",
    "Proposal/Price Quote": "Proposal",
    "Negotiation/Review": "Negotiation",
    "Closed Won": "Closed Won",
    "Closed Lost": "Closed Lost",
}

# Our canonical stages -> a Salesforce default stage name, for seeding.
CANONICAL_TO_SF_STAGE = {
    "Prospecting": "Prospecting",
    "Qualification": "Qualification",
    "Proposal": "Proposal/Price Quote",
    "Negotiation": "Negotiation/Review",
    "Closed Won": "Closed Won",
    "Closed Lost": "Closed Lost",
}

# Segment inferred from deal size when the org has no segment field, using the
# midpoints between the segment ACV medians in config (120k / 36k / 9k).
_ENT_FLOOR = 78_000
_MM_FLOOR = 22_000


# ---------- credentials ----------

def _load_dotenv() -> None:
    """Load KEY=VALUE lines from a project-root .env into the environment.

    Minimal and dependency-free; does not override variables already set.
    """
    path = os.path.join(config.BASE_DIR, ".env")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def _connect_client_credentials(key: str, secret: str):
    """OAuth 2.0 Client Credentials Flow: app-level, server-to-server, no user
    login and no MFA. Preferred on modern orgs that block the legacy SOAP login.
    """
    import requests
    from simple_salesforce import Salesforce

    instance_url = os.environ.get("SF_INSTANCE_URL")
    if not instance_url:
        raise SystemExit(
            "Set SF_INSTANCE_URL to your org's My Domain URL "
            "(https://<mydomain>.my.salesforce.com)."
        )
    token_url = instance_url.rstrip("/") + "/services/oauth2/token"
    resp = requests.post(
        token_url,
        data={"grant_type": "client_credentials", "client_id": key, "client_secret": secret},
        timeout=30,
    )
    if resp.status_code != 200:
        raise SystemExit(f"OAuth token request failed ({resp.status_code}): {resp.text[:400]}")
    data = resp.json()
    return Salesforce(instance_url=data.get("instance_url", instance_url), session_id=data["access_token"])


def _connect():
    try:
        from simple_salesforce import Salesforce
    except ImportError as exc:  # pragma: no cover - depends on optional install
        raise SystemExit(
            "simple-salesforce is not installed. Run:  pip install simple-salesforce"
        ) from exc

    _load_dotenv()

    # Preferred: OAuth 2.0 Client Credentials Flow via a Connected / External Client App.
    key = os.environ.get("SF_CONSUMER_KEY")
    secret = os.environ.get("SF_CONSUMER_SECRET")
    if key and secret:
        return _connect_client_credentials(key, secret)

    # Fallback: legacy username / password / security-token SOAP login.
    user = os.environ.get("SF_USERNAME")
    pwd = os.environ.get("SF_PASSWORD")
    token = os.environ.get("SF_SECURITY_TOKEN")
    domain = os.environ.get("SF_DOMAIN", "login")
    if not (user and pwd and token):
        raise SystemExit(
            "Missing Salesforce credentials. Set SF_CONSUMER_KEY + SF_CONSUMER_SECRET "
            "(+ SF_INSTANCE_URL) for OAuth, or SF_USERNAME + SF_PASSWORD + "
            "SF_SECURITY_TOKEN for the legacy login (see .env.example)."
        )
    return Salesforce(username=user, password=pwd, security_token=token, domain=domain)


# ---------- normalization ----------

def _segment_from_amount(amount: float) -> str:
    if amount >= _ENT_FLOOR:
        return "Enterprise"
    if amount >= _MM_FLOOR:
        return "Mid-Market"
    return "SMB"


def _canonical_stage(sf_stage: str, is_closed: bool, is_won: bool, probability) -> str:
    """Map a Salesforce StageName to our canonical funnel stage."""
    if sf_stage in SF_STAGE_TO_CANONICAL:
        return SF_STAGE_TO_CANONICAL[sf_stage]
    # Unknown stage name: fall back on the closed flags, then on probability.
    if is_closed:
        return "Closed Won" if is_won else "Closed Lost"
    try:
        p = float(probability) / 100.0
    except (TypeError, ValueError):
        p = 0.25
    # Nearest of our open-stage probabilities.
    best = min(config.OPEN_STAGES, key=lambda s: abs(config.STAGES[s] - p))
    return best


def _finalize(df: pd.DataFrame) -> pd.DataFrame:
    """Compute the derived columns exactly as the synthetic generator does."""
    df = df.copy()
    df["stage_probability"] = df["stage"].map(config.STAGES).astype(float)
    df["is_closed"] = df["stage"].isin(["Closed Won", "Closed Lost"])
    df["is_won"] = df["stage"] == "Closed Won"
    df["amount"] = df["amount"].round().astype(int)
    df["weighted_value"] = (df["amount"] * df["stage_probability"]).round().astype(int)
    df["created_date"] = pd.to_datetime(df["created_date"])
    df["close_date"] = pd.to_datetime(df["close_date"])
    df["close_month"] = df["close_date"].dt.to_period("M").astype(str)
    return df[CANONICAL_COLUMNS].sort_values("created_date").reset_index(drop=True)


def _records_to_frame(records: list[dict]) -> pd.DataFrame:
    rows = []
    for r in records:
        amount = float(r.get("Amount") or 0)
        is_closed = bool(r.get("IsClosed"))
        is_won = bool(r.get("IsWon"))
        stage = _canonical_stage(r.get("StageName") or "", is_closed, is_won, r.get("Probability"))
        owner = (r.get("Owner") or {}).get("Name") or "Unknown"
        rows.append(
            {
                "deal_id": r.get("Id"),
                "segment": _segment_from_amount(amount),
                "product": "Unspecified",
                "region": "Unspecified",
                "owner": owner,
                "amount": amount,
                "stage": stage,
                # Dates parsed in _finalize; store raw strings for now.
                "created_date": r.get("CreatedDate"),
                "close_date": r.get("CloseDate"),
            }
        )
    df = pd.DataFrame(rows)
    # Salesforce CreatedDate is tz-aware; drop the tz so it matches synthetic data.
    df["created_date"] = pd.to_datetime(df["created_date"], utc=True).dt.tz_localize(None)
    return _finalize(df)


# ---------- pull ----------

SOQL = (
    "SELECT Id, Name, Amount, StageName, Probability, CloseDate, CreatedDate, "
    "IsClosed, IsWon, Owner.Name FROM Opportunity"
)


def pull() -> pd.DataFrame:
    """Query all Opportunities from the org and return the canonical frame."""
    sf = _connect()
    result = sf.query_all(SOQL)
    records = result.get("records", [])
    if not records:
        raise SystemExit(
            "No Opportunities found in the org. Seed some first:  "
            "python -m src.sources.salesforce --seed 400"
        )
    return _records_to_frame(records)


def pull_to_csv() -> None:
    """Pull from Salesforce and write data/pipeline_deals.csv (used by the runner)."""
    df = pull()
    os.makedirs(config.DATA_DIR, exist_ok=True)
    df.to_csv(config.PIPELINE_CSV, index=False)
    _summarize(df)


# ---------- seed ----------

def seed(n: int) -> int:
    """Create n synthetic Opportunities in the org, reusing the generator.

    Returns the number created. Open deals get a future close date and no
    IsWon; closed deals get a past close date and the won/lost stage, so the
    org ends up looking like a real pipeline with history.
    """
    from .. import generate_pipeline

    base = generate_pipeline.build().head(n)
    sf = _connect()

    records = []
    for _, r in base.iterrows():
        records.append(
            {
                "Name": f"{r['segment']} {r['product']} ({r['deal_id']})",
                "StageName": CANONICAL_TO_SF_STAGE.get(r["stage"], "Prospecting"),
                "CloseDate": pd.to_datetime(r["close_date"]).strftime("%Y-%m-%d"),
                "Amount": int(r["amount"]),
            }
        )

    # Bulk insert is far faster than one call per deal.
    results = sf.bulk.Opportunity.insert(records, batch_size=200)
    created = sum(1 for res in results if res.get("success"))
    return created


# ---------- console ----------

def _summarize(df: pd.DataFrame) -> None:
    open_df = df[~df["is_closed"]]
    resolved = df[df["is_closed"]]
    won = int(df["is_won"].sum())
    lost = len(resolved) - won
    win_rate = won / max(won + lost, 1)
    print("Pulled Salesforce Opportunities into the canonical pipeline")
    print(f"  file:          {os.path.relpath(config.PIPELINE_CSV, config.BASE_DIR)}")
    print(f"  total deals:   {len(df):,}")
    print(f"  open deals:    {len(open_df):,}")
    print(f"  closed deals:  {len(resolved):,}  (won {won:,} / lost {lost:,}, win rate {win_rate:.0%})")
    print(f"  open pipeline: ${open_df['amount'].sum():,.0f} total")


# ---------- main ----------

def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Salesforce CRM data source (synthetic deals).")
    ap.add_argument("--pull", action="store_true", help="pull Opportunities into data/pipeline_deals.csv")
    ap.add_argument("--seed", type=int, metavar="N", help="create N synthetic Opportunities in the org")
    args = ap.parse_args()

    if args.seed:
        created = seed(args.seed)
        print(f"Created {created:,} synthetic Opportunities in the Salesforce org.")
    if args.pull:
        pull_to_csv()
    if not args.seed and not args.pull:
        ap.print_help()


if __name__ == "__main__":
    main()
