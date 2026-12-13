"""Pluggable data sources for the pipeline.

Each source produces the same canonical deals schema (the columns the synthetic
generator writes to data/pipeline_deals.csv), so everything downstream (forecast,
variance, memo, dashboard) runs unchanged no matter where the deals came from.
"""
