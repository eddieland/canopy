"""The artifacts contract, as code: what every store of artifacts serves, whichever store it is (DESIGN §38).

The package's README is the contract in words. Here are its eight tools (`tools`), what each returns (`results`), its
bounds (`limits`), its refusals (`refusals`), and a version's text and the anchors found in it (`text`). canopy's local
store serves them over stdio; Louvre, the hosted one, imports them from the released package, so the two serve one
definition and neither keeps a copy. `anchors.json` holds cases every reader of a page's text answers alike, in
whatever language it is written.

Nothing here knows a store: it imports none of the local one's modules, and calls a store through `tools.Store` alone.
A change here is a change for both stores, and for every skill and reader written against them.
"""
