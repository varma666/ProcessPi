from unittest.mock import patch

from processpi.equipment.heatexchangers.engine import HeatExchangerResults


def _sample_rows():
    return [
        {
            "row": 10,
            "label": "Fluid allocation",
            "unit": "",
            "shell_side": "Cold",
            "tube_side": "Hot",
        },
        {
            "row": 17,
            "label": "Temperature (In/Out)",
            "unit": "°C",
            "shell_side": "25 / 35",
            "tube_side": "120 / 80",
        },
    ]


def test_result_returns_reference_style_table():
    result = HeatExchangerResults({})

    with patch(
        "processpi.equipment.heatexchangers.engine.build_datasheet",
        return_value=_sample_rows(),
    ):
        table = result.result()

    # 3007fc1 removed the reference number column from the table; the row
    # numbers stay in result_rows(). Before:
    #   assert "Ref. No." in table
    assert "Ref. No." not in table
    header = next(line for line in table.splitlines() if "Description" in line)
    assert [cell.strip() for cell in header.strip("|").split("|")] == [
        "Description", "Unit", "Shell Side", "Tube Side"]
    # Each data row starts with its description, not with its row number.
    assert any(line.startswith("| Fluid allocation") for line in table.splitlines())
    assert any(line.startswith("| Temperature (In/Out)") for line in table.splitlines())
    assert "Description" in table
    assert "Shell Side" in table
    assert "Tube Side" in table
    assert "Temperature (In/Out)" in table
    assert "120 / 80" in table


def test_result_supports_github_table_format():
    result = HeatExchangerResults({})

    with patch(
        "processpi.equipment.heatexchangers.engine.build_datasheet",
        return_value=_sample_rows(),
    ):
        table = result.result(tablefmt="github")

    # 3007fc1: no reference number column, so the first column is the
    # description. Before:
    #   assert "| Ref. No. |" in table
    lines = table.splitlines()
    assert "Ref. No." not in table
    assert [cell.strip() for cell in lines[0].strip("|").split("|")] == [
        "Description", "Unit", "Shell Side", "Tube Side"]
    assert lines[1].startswith("|---")
    assert lines[2].startswith("| Fluid allocation")
    assert "|---" in table


def test_result_rows_preserves_structured_output():
    rows = _sample_rows()
    result = HeatExchangerResults({})

    with patch(
        "processpi.equipment.heatexchangers.engine.build_datasheet",
        return_value=rows,
    ):
        assert result.result_rows() == rows
