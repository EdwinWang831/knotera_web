<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="course-library-v2/assets/knotera/brand/lockup-dark.svg">
    <img src="course-library-v2/assets/knotera/brand/lockup.svg" alt="Knotera · Web &amp; API" width="214">
  </picture>
</p>

<p align="center"><strong>A textbook reader that remembers where you got stuck.</strong></p>

<p align="center">
  <a href="https://demo.knotera.cn/">Live demo</a> · <a href="https://knotera.cn/">Website</a> · <a href="LICENSE">License</a> · <a href="README.md">中文</a>
</p>

<p align="center">
  <img src="docs/images/reading.svg" width="100%" alt="Illustration comparing the supremum of x to the power 12 on [0, 1) and [0, 0.8].">
</p>

**Knotera is a two-page AI reader.** Keep the textbook open on the left. On the right, annotate a passage, ask a follow-up or change the parameters of a plot. This repository contains the web reader, the FastAPI backend and the guided demo.

## How close can x get to 1?

For any fixed x in `[0, 1)`, xⁿ tends to zero. Yet for every positive integer n, there is still an x in the interval with xⁿ = ½. What changes if we stop at 0.8?

<p align="center">
  <img width="49%" src="docs/images/interval-open.png" alt="Gallery screenshot showing the red part of the curve outside the error band on [0, 1).">
  <img width="49%" src="docs/images/interval-closed.png" alt="Gallery screenshot showing the whole curve inside the band on [0, 0.8].">
</p>

These screenshots show the same [interactive example](course-library-v2/assets/knotera/viz/samples.js) at n = 12 and ε = 0.2. Moving the right endpoint changes the supremum of the error from 1 to about 0.069.

## What comes from the book? What comes from the reader?

- **The book supplies the evidence.** Start with the selected passage and nearby pages in the same edition. Keyword search and optional embeddings find related passages. A citation gets a page and bounding box only when its source ID and a contiguous quotation match. That confirms the source. Checking the reasoning still takes a reader.
- **Feedback shapes the explanation.** In the [guided demo](https://demo.knotera.cn/), choose “带我走一遍”, then “还没懂” (still unclear). The next answer shows which learning records it used. Choose “弄懂了” (got it) to clear the open question. Learning records never count as citations.
- **A knot connects readings.** In the full library, write `[[一致收敛]]` in a note to connect the definition of uniform convergence to a counterexample in the slides and a problem in the exercise set. Renaming a knot preserves its old name as an alias.

## Run locally

Start at the repository root on macOS or Linux with Python 3.11 or 3.12. Both examples use simulated models by default and require no API keys. The sample content and interface are in Chinese.

```sh
cd course-library-v2
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
workdir="$(mktemp -d)" && \
  .venv/bin/python tools/local_server.py \
    --data "$workdir/library" --port 8797 --knots
```

1. Open the [interactive gallery](http://127.0.0.1:8797/course-library-v2/assets/knotera/viz/gallery.html#uniform-convergence). In the second plot, set n to 12 and switch intervals.
2. Open the [bookshelf](http://127.0.0.1:8797/course-library-v2/knotera.html#home). Choose **数学分析 → 结 → 一致收敛**. The iPad simulator can use this server too.

> **Use a fresh temporary directory.** Both scripts erase and recreate `--data` on startup. Keep the `mktemp` step to protect your own files. The library server also uses port 8798.

<details>
<summary>Run the guided five-page demo separately</summary>

From `course-library-v2`, run the following command and open [127.0.0.1:8796](http://127.0.0.1:8796/). This demo focuses on follow-up questions and feedback. Use the library server above for the gallery and knots.

```sh
workdir="$(mktemp -d)" && \
  .venv/bin/python tools/demo_server.py \
    --data "$workdir/sample" --port 8796
```

</details>

## Follow a question through the code

| Question | Starting points |
| --- | --- |
| How do we find and verify passages? | [Sources and citations](course-library-v2/classroom/book_qa.py) · [Semantic search](course-library-v2/classroom/semantic.py) · [Q&A contract](course-library-v2/docs/BOOK_QA.md) |
| What does the model see on a follow-up? | [Context](course-library-v2/classroom/memory.py) · [Routing](course-library-v2/classroom/routing.py) · [Visitor isolation](course-library-v2/classroom/demo.py) |
| Where do generated plots run? | [Generation](course-library-v2/classroom/visualize.py) · [Sandboxed iframe](course-library-v2/assets/knotera/viz/host.js) · [Drawing API](course-library-v2/assets/knotera/viz/REFERENCE.md) |
| How does a concept link documents? | [Knots](course-library-v2/classroom/knots.py) · [Link index](course-library-v2/classroom/link_engine.py) · [Tests](course-library-v2/tests/test_knots.py) |

### Reading regression tests

Run from `course-library-v2` with Node.js 22 and the Python environment above. [CI](.github/workflows/reading-regression.yml) runs the same script.

```sh
.venv/bin/python -m pip install pytest
.venv/bin/python tools/check_reading.py
```

<details>
<summary>Reader, website and deployment notes</summary>

- [Application overview](course-library-v2/README.md) · [Reader](course-library-v2/docs/KNOTERA.md) · [Documents](course-library-v2/docs/DOCUMENT_PROCESSING.md) · [Website](site/README.md)
- [Configuration](.env.example) · [Deployment](course-library-v2/deploy/README.md) · [Accounts](course-library-v2/docs/EMAIL_ACCOUNTS.md) · [Demo](course-library-v2/docs/DEMO.md)
- URLs, deployment paths and CI depend on the `course-library-v2` name. Keep local settings and logs out of Git.

</details>

## License and dependencies

Knotera code is licensed under [Apache 2.0](LICENSE). See [third-party notices](THIRD_PARTY_NOTICES.md) for bundled libraries, example materials and the separate terms for PyMuPDF.
