# Documentation

| Document | Read it when you want to… |
|----------|---------------------------|
| [Usage guide](USAGE.md) | run the tool: every command-line flag, reading the results, customization, monitoring and the full list of limitations. |
| [Report guide](REPORT_GUIDE.md) | understand a report: what each section shows, how to read it, and what to do next. Starts with a reading order and a glossary. |
| [Methodology](METHODOLOGY.md) | know exactly how scores, verdicts, the DCF and position sizes are calculated. |
| [Example output](examples/) | see a real brief and full report without running anything. |
| [Changelog](../CHANGELOG.md) | see what changed between versions and why. |

The [project README](../README.md) covers installation and the most common commands.

## Keeping the data current

Two hand-maintained files drive accuracy:

- **`data/ticker_map.yaml`** maps contract awardees to public tickers. Check Section 8
  (Coverage Gap) of a live report for large awards that went unmatched, and add them.
- **`data/mock_fundamentals.json`** holds DoD %, government %, backlog and moat for 46
  companies. Run `python3 main.py --audit-curated` every few months. It compares each
  entry with the company's latest 10-K and prints the source sentence for anything that
  differs. Update the values the filing states, note the source in `data_notes`, and set
  `curated_as_of` to the date you checked. Reports flag entries older than 180 days.

## Images

`images/terminal-ranking.svg` is the terminal output of the live run in
[examples/](examples/), rendered with [rich](https://github.com/Textualize/rich).
`images/sample-brief.png` is a screenshot of that run's `--brief` report.
`images/architecture.svg` is rendered from `images/architecture.mmd` with
[Mermaid](https://mermaid.js.org); edit the `.mmd` file and re-export to change it.
