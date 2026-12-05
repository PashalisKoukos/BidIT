# BidIT Tests

The test suite uses Python's built-in `unittest` framework. Flask is already
required by the web application; no additional test package is needed.

Run all tests from the project root:

```bash
python -m unittest discover -s tests -v
```

The web tests replace TCP calls with controlled responses. The protocol tests
use local socket pairs, so they exercise the real COT/1 client handler without
opening a public listening port or depending on auction timing.
