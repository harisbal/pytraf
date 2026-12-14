# Python API reference

Links and nodes are known by your ids (integers or strings) everywhere; arrays are in the order of
`Network.link_ids` and `Network.node_ids`. See [Ids](../guide/python.md#ids).

## Classes

::: pytraf.Network

::: pytraf.Demand

::: pytraf.TrafficClass

## Turn rules

Values for the `turns` dict of `Network.from_tables`: a number of minutes, or one of these.

::: pytraf.BANNED

::: pytraf.Delay

## Results

`assign` returns an `AssignResult`, which groups what it holds into the objects below.

::: pytraf.AssignResult

::: pytraf.results.LinkResults
    options:
      inherited_members: true

::: pytraf.results.TurnResults
    options:
      inherited_members: true

::: pytraf.results.ClassFlows

::: pytraf.results.PathResults

::: pytraf.results.UnroutedDemand

::: pytraf.results.Diagnostics

::: pytraf.results.WarmStartInfo

## Options

::: pytraf.Order

::: pytraf.Unreachable

## Functions

::: pytraf.assign

::: pytraf.fetch_tntp

::: pytraf.TntpData
