# Third-party material

Everything in this repository is under CC0 1.0 (see `LICENSE`) except the one file below.

## `scripts/lib/axiom-dashboard.schema.json`

Axiom's published JSON schema for a dashboard document. It is stored here unchanged so the
validator can check a dashboard without opening a connection.

- **Source:** Axiom's documentation repository, <https://github.com/axiomhq/docs>, which
  generates the schema from Axiom's v2 API specification and publishes it at
  <https://axiom.co/docs/schemas/dashboard.json>. The repository holds the generator, not a
  stored copy of the schema, so the published address is where the file is taken from.
- **Fetched:** 2026-12-22. Compared again the same day with what that address serves: byte
  for byte the same.
- **License:** MIT, as that repository's `LICENSE` file reads on 2026-12-22.
- **To update it:** fetch the published address again, replace the file whole, run the
  tests, and change the date here. Do not edit the file by hand.

The license, in full:

```
MIT License

Copyright (c) 2024 Axiom, Inc.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
