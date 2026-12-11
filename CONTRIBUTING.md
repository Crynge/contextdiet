# Contributing

Thanks for helping agents carry less luggage.

- Python 3.11+, **standard library only**. A token auditor that drags in a
  dependency tree would be missing its own point.
- Run the tests: `python3 -m unittest discover -s tests -v`
- New config shapes are very welcome — include a small fixture (in the test,
  via a temp directory) and say which client/version it came from. Never
  commit a real config: they contain API keys.
- Honesty rules, non-negotiable: estimates are labelled estimates, unmeasured
  servers get no invented number, and no finding claims a benchmark we did
  not measure. Secret values must never reach output — there are tests for
  this; keep them passing and add one for any new input format.
- Keep the CLI flag-driven. Defaults are conveniences, not assumptions.
