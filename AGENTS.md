# For agents

**To price something**, read [docs/agents.md](docs/agents.md): commands, JSON results, exit codes, the browser interface.
The same page is at <https://kovalev-org.github.io/jlc-quoter/agents.md>, and everything in one file is at
<https://kovalev-org.github.io/jlc-quoter/llms-full.txt>.

```sh
uvx --from git+https://github.com/kovalev-org/jlc-quoter@patched jlcq print bracket.stl --json
```

**To change the code**, read [CONTRIBUTING.md](CONTRIBUTING.md). In short:

- Run the tests before and after: `uv run pytest -q` and `node --test tests/browser.test.mjs`. They price every recorded
  quote in `observations/`, so a wrong rate shows up as a failing test.
- A price that isn't in `observations/` is a guess. Don't add or change a rate without a recorded quote that shows it.
- Where JLCPCB's form gives no price, call `refuse()` with the reason. Never estimate a number in its place.
- Don't sign in to JLCPCB, order, fill a cart, or send its staff anything. Uploading a file to see the automatic price is
  fine, one request at a time with pauses.
- Keep names, order numbers, addresses and customers' files out of recorded data.
