# Vendored XML schemas

`mdcs.alto` validates the ALTO and METS files it writes against these
schemas with `lxml`, offline: the `schemaLocation` URLs inside them are
resolved to the files here and never fetched. Each file is unmodified from
its source and keeps its own licence header.

| File | Source | Licence |
| --- | --- | --- |
| `alto-4-4.xsd` | https://www.loc.gov/standards/alto/v4/alto-4-4.xsd (also github.com/altoxml/schema, `v4/alto-4-4.xsd`) | CC BY-SA 4.0, as stated in the file |
| `alto-3-1.xsd` | https://www.loc.gov/standards/alto/v3/alto-3-1.xsd (also github.com/altoxml/schema, `v3/alto-3-1.xsd`) | Library of Congress / ALTO Editorial Board; no licence line in the file itself; the ALTO Editorial Board publishes the schema set under CC BY-SA 4.0 (see `alto-4-4.xsd`) |
| `mets.xsd` | https://www.loc.gov/standards/mets/mets.xsd (METS 1.12.1) | CC0 1.0, as stated in the file |
| `xlink.xsd` | https://www.loc.gov/standards/mets/xlink.xsd ("METS XLink Schema, v. 2, Nov. 15, 2004", the same file as https://www.loc.gov/standards/mods/xlink.xsd) — the three schemas above import it as `http://www.loc.gov/standards/xlink/xlink.xsd`, which no longer resolves at loc.gov. The W3C's own `xlink.xsd` does not define the `simpleLink` attribute group they use. | Library of Congress; no licence line in the file |

Fetched 2026-10-18.
