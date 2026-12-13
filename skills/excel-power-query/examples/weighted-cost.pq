let
    Base = #table(type table [Item = text], {{"A"}, {"B"}}),
    Rows = #table(type table [Item = nullable text, Units = nullable number, Total = nullable number],
        {{"A", 2, 20}, {"A", 3, 45}, {"A", 0, 999}, {"A", null, 80}, {"B", 1, null}, {"   ", 1, 999}, {null, 1, 999}}),
    Clean = Table.TransformColumns(Rows, {{"Item", each if _ = null then null else Text.Trim(_), type nullable text}}),
    Eligible = Table.SelectRows(Clean, each [Item] <> null and [Item] <> ""
        and [Units] <> null and [Units] > 0 and [Total] <> null),
    ByItem = Table.Group(Eligible, {"Item"},
        {{"UnitCost", each List.Sum([Total]) / List.Sum([Units]), type number}}),
    Joined = Table.NestedJoin(Base, {"Item"}, ByItem, {"Item"}, "Costs", JoinKind.LeftOuter),
    Result = Table.ExpandTableColumn(Joined, "Costs", {"UnitCost"}, {"UnitCost"}),
    A = Result{[Item = "A"]}[UnitCost],
    B = Result{[Item = "B"]}[UnitCost],
    Checked = if Table.RowCount(Result) = 2 and A = 13 and B = null
        then Result else error "Weighted-cost fixture failed"
in
    Checked
