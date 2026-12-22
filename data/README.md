## Corpus and attribution

The 12 short campus documents in `handbook.json` are invented for this exercise. **No date, mark or policy describes an actual college.**

`python_docs.json` contains 798 API reference entries extracted from local CPython 3.12.16 source. They are individual module, class and function docstrings, not 798 separate manuals. The extraction tool selects public definitions, strips indentation, attaches titles and source-line links, and serialises them to JSON. The original wording is retained. The accompanying PSF licence and copyright notices are in [PYTHON_LICENSE.txt](PYTHON_LICENSE.txt). The original sources are at [CPython](https://github.com/python/cpython). All links are optional. Quotes in the interface link to the exact local chunks.

Use `python tools/build_corpus.py` only to replace this snapshot with one from your own CPython source tree. Counts, links and evaluation results may change. To add your own files without rebuilding the snapshot, use the instructions in the main README.
