"""The example card only reads fields the plan rows have."""

import re
from pathlib import Path

import yaml

CARD = Path(__file__).parents[2] / "examples" / "dashboards" / "heat-plan.yaml"
ROW_FIELDS = {
    "start", "end", "source", "reason", "buy", "sell", "outdoor_temp", "cop",
    "heat_pump_cost", "gas_boiler_cost", "sun", "battery_low", "cheaper", "cheaper_by",
}


def test_card_parses_and_uses_known_fields():
    card = yaml.safe_load(CARD.read_text())
    assert card["type"] == "custom:apexcharts-card"
    for series in card["series"]:
        assert series["entity"] == "sensor.heat_source_planner_plan"
        assert series["extend_to"] is False  # otherwise lines run flat past the data
        used = set(re.findall(r"\br\.(\w+)", series["data_generator"]))
        assert used <= ROW_FIELDS, used - ROW_FIELDS


def test_row_fields_match_the_sensor():
    from datetime import datetime, timedelta, timezone

    from custom_components.heat_source_planner.planner import Interval, Step
    from custom_components.heat_source_planner.sensor import plan_row

    t = datetime(2026, 11, 28, tzinfo=timezone.utc)
    row = plan_row(Step(Interval(t, t + timedelta(minutes=15), 1.0, 0.5, 5.0), None, None, "no_data"))
    assert set(row) == ROW_FIELDS
